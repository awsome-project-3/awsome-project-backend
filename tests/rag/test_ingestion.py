"""3단계: register → upload → process → activate를 PostgreSQL + pgvector에서 검증한다."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.rag_config import Settings
from app.domains.rag.models import ChunkEmbedding, DocumentChunk, DocumentVersion, ProcessingRun
from app.domains.rag.pipeline.embedding import EmbeddingError, HashEmbedder
from app.domains.rag.pipeline.html_doc import clean_html
from app.domains.rag.pipeline.storage import LocalStorage, StorageError
from app.domains.rag.service import (
    DocumentInput,
    IngestionService,
    InvalidDocumentInput,
    RunInProgress,
    UploadFailed,
)
from tests.rag.fixtures import IAM_HTML

URL = "https://docs.aws.amazon.com/ko_kr/IAM/latest/UserGuide/best-practices.html"


class FlakyEmbedder(HashEmbedder):
    def __init__(self) -> None:
        super().__init__(dim=1024)
        self.fail = False

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.fail:
            raise EmbeddingError("bedrock ThrottlingException", transient=True)
        return super().embed(texts)


class BrokenStorage(LocalStorage):
    broken = True

    def put(self, key: str, data: bytes, content_type: str) -> None:
        if self.broken:
            raise StorageError("s3 put failed: AccessDenied")
        super().put(key, data, content_type)


@pytest.fixture
def embedder() -> FlakyEmbedder:
    return FlakyEmbedder()


@pytest.fixture
def svc(session_factory: sessionmaker[Session], settings: Settings, embedder: FlakyEmbedder) -> IngestionService:
    return IngestionService(session_factory, LocalStorage(settings.rag_local_storage_dir), embedder, settings)


def iam_input(ids: dict[str, int], section_order: int = 1) -> DocumentInput:
    return DocumentInput(
        course_id=ids["course_id"],
        chapter_id=ids["chapter1"],
        section_id=_section(ids, 1, section_order),
        document_type="LEARNING_MATERIAL",
        title="IAM 보안 모범 사례",
        source_type="AWS_DOC",
        source_url=URL,
    )




def _section(ids: dict[str, int], chapter_no: int, order: int) -> int:
    from app.db.session import get_session_factory

    with get_session_factory()() as s:
        return s.execute(
            text("SELECT s.id FROM sections s JOIN chapters c ON c.id=s.chapter_id WHERE c.course_id=:c AND c.chapter_no=:n AND s.sort_order=:o"),
            {"c": ids["course_id"], "n": chapter_no, "o": order},
        ).scalar_one()


def _section_of_chapter(chapter_id: int) -> int:
    from app.db.session import get_session_factory

    with get_session_factory()() as s:
        return s.execute(
            text("SELECT id FROM sections WHERE chapter_id=:c ORDER BY sort_order LIMIT 1"), {"c": chapter_id}
        ).scalar_one()


def iam_bytes(extra: str = "") -> bytes:
    return clean_html(IAM_HTML.replace("</h1>", f"</h1><p>{extra}</p>" if extra else "</h1>").encode(), URL)


def counts(sf: sessionmaker[Session], version_id: int) -> tuple[int, int, int]:
    with sf() as s:
        chunks = s.execute(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_version_id == version_id)).scalar_one()
        embs = s.execute(
            select(func.count()).select_from(ChunkEmbedding).join(DocumentChunk).where(DocumentChunk.document_version_id == version_id)
        ).scalar_one()
        runs = s.execute(select(func.count()).select_from(ProcessingRun).where(ProcessingRun.document_version_id == version_id)).scalar_one()
    return chunks, embs, runs


def version(sf: sessionmaker[Session], version_id: int) -> DocumentVersion:
    with sf() as s:
        v = s.get(DocumentVersion, version_id)
        assert v is not None
        return v


def active_count(sf: sessionmaker[Session], document_id: int) -> int:
    with sf() as s:
        return s.execute(
            select(func.count()).select_from(DocumentVersion).where(DocumentVersion.document_id == document_id, DocumentVersion.is_active)
        ).scalar_one()


def test_iam_end_to_end(svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session]) -> None:
    reg = svc.register_and_upload(iam_input(seeded), iam_bytes(), "best-practices.html", seeded["admin"], "text/html")
    assert reg.created and reg.status == "PENDING"
    assert reg.s3_key == f"raw/{seeded['course_id']}/chapter-1/{reg.document_id}/v1/best-practices.html"
    result = svc.process_object(reg.s3_key)
    assert result.result == "SUCCEEDED" and result.activated and result.chunk_count == 1
    v = version(session_factory, reg.version_id)
    assert (v.status, v.current_stage, v.is_active, v.error_stage) == ("SEARCHABLE", "INDEX", True, None)
    assert counts(session_factory, reg.version_id) == (1, 1, 1)


def test_same_file_twice_returns_existing_version(svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session]) -> None:
    a = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    svc.process_object(a.s3_key)
    b = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    assert not b.created and b.version_id == a.version_id and b.status == "SEARCHABLE"
    assert counts(session_factory, a.version_id) == (1, 1, 1)


def test_duplicate_s3_event_does_not_create_run(svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session]) -> None:
    reg = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    assert svc.process_object(reg.s3_key).result == "SUCCEEDED"
    assert svc.process_object(reg.s3_key).result == "SKIPPED"
    assert counts(session_factory, reg.version_id) == (1, 1, 1)


def test_reprocess_preserves_chunk_ids(svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session]) -> None:
    reg = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    svc.process_object(reg.s3_key)
    with session_factory() as s:
        before = s.execute(select(DocumentChunk.id).where(DocumentChunk.document_version_id == reg.version_id).order_by(DocumentChunk.id)).scalars().all()
    result = svc.reprocess(reg.version_id, seeded["admin"])
    assert result.result == "SUCCEEDED" and result.run_no == 2
    with session_factory() as s:
        after = s.execute(select(DocumentChunk.id).where(DocumentChunk.document_version_id == reg.version_id).order_by(DocumentChunk.id)).scalars().all()
    assert before == after
    assert counts(session_factory, reg.version_id) == (1, 1, 2)
    assert active_count(session_factory, reg.document_id) == 1


def test_new_version_failure_keeps_previous_active(
    svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session], embedder: FlakyEmbedder
) -> None:
    v1 = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    svc.process_object(v1.s3_key)
    v2 = svc.register_and_upload(iam_input(seeded), iam_bytes("개정된 문단"), "a.html", seeded["admin"], "text/html")
    assert v2.created and v2.version_no == 2 and v2.document_id == v1.document_id
    embedder.fail = True
    failed = svc.process_object(v2.s3_key)
    assert failed.result == "FAILED" and failed.stage == "EMBED"
    f = version(session_factory, v2.version_id)
    assert (f.status, f.error_stage, f.is_active) == ("FAILED", "EMBED", False)
    assert "ThrottlingException" in (f.error_summary or "")
    assert version(session_factory, v1.version_id).is_active
    assert counts(session_factory, v2.version_id) == (0, 0, 1)

    embedder.fail = False
    recovered = svc.reprocess(v2.version_id, seeded["admin"])
    assert recovered.result == "SUCCEEDED" and recovered.activated
    assert not version(session_factory, v1.version_id).is_active
    assert active_count(session_factory, v1.document_id) == 1
    assert counts(session_factory, v1.version_id)[0] == 1  # 과거 버전 청크(인용 대상) 보존


def test_late_old_version_does_not_override_newer(svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session]) -> None:
    v1 = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    v2 = svc.register_and_upload(iam_input(seeded), iam_bytes("새 내용"), "a.html", seeded["admin"], "text/html")
    assert svc.process_object(v2.s3_key).activated
    late = svc.process_object(v1.s3_key)
    assert late.result == "SUCCEEDED" and not late.activated
    assert version(session_factory, v1.version_id).status == "SEARCHABLE"
    assert version(session_factory, v2.version_id).is_active


def test_upload_failure_recorded_then_retried(
    session_factory: sessionmaker[Session], settings: Settings, seeded: dict[str, int], embedder: FlakyEmbedder
) -> None:
    storage = BrokenStorage(settings.rag_local_storage_dir)
    svc = IngestionService(session_factory, storage, embedder, settings)
    with pytest.raises(UploadFailed):
        svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    with session_factory() as s:
        v = s.execute(select(DocumentVersion)).scalar_one()
        run = s.execute(select(ProcessingRun)).scalar_one()
    assert (v.status, v.error_stage) == ("FAILED", "UPLOAD")
    assert (run.stage, run.result, run.trigger_type) == ("UPLOAD", "FAILED", "UPLOAD")
    storage.broken = False
    retry = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    assert retry.created and retry.version_id == v.id
    assert svc.process_object(retry.s3_key).result == "SUCCEEDED"


def test_scope_validation(svc: IngestionService, seeded: dict[str, int]) -> None:
    def doc(dtype: str, chapter: int | None, section: int | None) -> DocumentInput:
        return DocumentInput(
            course_id=seeded["course_id"], document_type=dtype, title="x", source_type="UPLOAD",
            chapter_id=chapter, section_id=section,  # type: ignore[arg-type]
        )

    other_section = _section_of_chapter(seeded["other_chapter_id"])
    wrong_course = doc("LEARNING_MATERIAL", seeded["other_chapter_id"], other_section)
    with pytest.raises(InvalidDocumentInput):
        svc.register_and_upload(wrong_course, b"x", "x.pdf", seeded["admin"], "application/pdf")
    # 팀 DDL: 공통 자료 포함 모든 자료에 chapter_id·section_id 필수
    for missing in (doc("LEARNING_MATERIAL", None, None), doc("EXAM_GUIDE", seeded["chapter1"], None)):
        with pytest.raises(InvalidDocumentInput):
            svc.register_and_upload(missing, b"x", "x.pdf", seeded["admin"], "application/pdf")
    wrong_section = doc("EXAM_GUIDE", seeded["chapter1"], _section(seeded, 2, 1))
    with pytest.raises(InvalidDocumentInput):
        svc.register_and_upload(wrong_section, b"x", "x.pdf", seeded["admin"], "application/pdf")


def test_concurrent_reprocess_rejected_and_stale_run_recovered(
    svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session], settings: Settings
) -> None:
    reg = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    svc.process_object(reg.s3_key)
    with session_factory.begin() as s:
        s.add(ProcessingRun(document_version_id=reg.version_id, run_no=2, trigger_type="REPROCESS", stage="EMBED", result="RUNNING"))
    with pytest.raises(RunInProgress):
        svc.reprocess(reg.version_id, seeded["admin"])
    with session_factory.begin() as s:
        s.execute(
            text("UPDATE processing_runs SET started_at=:t WHERE run_no=2"),
            {"t": datetime.now(UTC) - timedelta(seconds=settings.rag_run_timeout_seconds + 5)},
        )
    result = svc.reprocess(reg.version_id, seeded["admin"])
    assert result.result == "SUCCEEDED" and result.run_no == 3
    with session_factory() as s:
        stale = s.execute(select(ProcessingRun).where(ProcessingRun.run_no == 2)).scalar_one()
    assert stale.result == "FAILED" and "TIMEOUT" in (stale.error_summary or "")
    assert version(session_factory, reg.version_id).is_active  # 활성 버전은 그대로


def test_chunk_drift_on_reprocess_fails_without_touching_active(
    svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    reg = svc.register_and_upload(iam_input(seeded), iam_bytes(), "a.html", seeded["admin"], "text/html")
    svc.process_object(reg.s3_key)
    from app.domains.rag import service as service_module

    real = service_module.chunk_document

    def drifted(*args: object, **kwargs: object):  # noqa: ANN202
        chunks = real(*args, **kwargs)  # type: ignore[arg-type]
        chunks[0].content += " (경계 변경)"
        return chunks

    monkeypatch.setattr(service_module, "chunk_document", drifted)
    result = svc.reprocess(reg.version_id, seeded["admin"])
    assert result.result == "FAILED" and result.stage == "INDEX"
    v = version(session_factory, reg.version_id)
    assert v.is_active and v.status == "SEARCHABLE"
    assert counts(session_factory, reg.version_id)[:2] == (1, 1)


def test_common_pdfs_load(svc: IngestionService, seeded: dict[str, int], session_factory: sessionmaker[Session], pdf_path: Callable[[str], Path]) -> None:
    s11 = _section(seeded, 1, 1)
    guide = DocumentInput(
        course_id=seeded["course_id"], document_type="EXAM_GUIDE", title="시험 안내서", source_type="AWS_DOC",
        chapter_id=seeded["chapter1"], section_id=s11, source_url="https://docs.aws.amazon.com/g.pdf",
    )
    reg = svc.register_and_upload(guide, pdf_path("solutions-architect-associate-03.pdf").read_bytes(), "solutions-architect-associate-03.pdf", seeded["admin"], "application/pdf")
    assert reg.s3_key.startswith(f"raw/{seeded['course_id']}/common/")
    assert svc.process_object(reg.s3_key).result == "SUCCEEDED"
    sample = DocumentInput(
        course_id=seeded["course_id"], document_type="SAMPLE_QUESTION", title="샘플", source_type="AWS_DOC",
        chapter_id=seeded["chapter1"], section_id=s11,
    )
    name = "AWS-Certified-Solutions-Architect-Associate_Sample-Questions.pdf"
    reg2 = svc.register_and_upload(sample, pdf_path(name).read_bytes(), name, seeded["admin"], "application/pdf")
    assert svc.process_object(reg2.s3_key).chunk_count == 10
    again = svc.register_and_upload(sample, pdf_path(name).read_bytes(), name, seeded["admin"], "application/pdf")
    assert not again.created and again.document_id == reg2.document_id
