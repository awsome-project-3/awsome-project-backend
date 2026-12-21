"""수집 서비스: register → upload → claim → EXTRACT → CHUNK → EMBED → INDEX → activate.

로컬 CLI, FastAPI 관리자 API, Lambda 핸들러가 모두 이 클래스를 사용한다.
"""

import logging
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.core.rag_config import Settings
from app.core.exceptions import AppException
from app.domains.rag import repository as repo
from app.domains.rag.errors import RagErrorCode
from app.domains.rag.models import (
    DOCUMENT_TYPES,
    SOURCE_TYPES,
    ChunkEmbedding,
    Document,
    DocumentChunk,
    DocumentVersion,
    ProcessingRun,
)
from app.domains.rag.pipeline.chunking import (
    Chunk,
    ChunkSizing,
    ChunkValidationError,
    chunk_document,
)
from app.domains.rag.pipeline.embedding import Embedder, EmbeddingError
from app.domains.rag.pipeline.storage import ObjectStorage, StorageError
from app.domains.rag.pipeline.text import sha256_hex

log = logging.getLogger(__name__)

COMMON_TYPES = ("EXAM_GUIDE", "SAMPLE_QUESTION")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
_ERROR_MAX = 1000


class IngestionError(AppException):
    """수집·처리 예외. HTTP 응답은 공통 핸들러가 오류 코드의 고정 메시지로 만든다.

    `detail`은 요청마다 달라지는 사유다. CLI 출력과 로그에만 쓰고 API 응답에는 넣지 않는다.
    """

    default_error: RagErrorCode = RagErrorCode.RAG_INVALID_MANIFEST

    def __init__(self, detail: str, error: RagErrorCode | None = None) -> None:
        super().__init__(error or self.default_error)
        self.detail = detail

    @property
    def code(self) -> str:
        return self.error.name

    def __str__(self) -> str:
        return self.detail


class InvalidDocumentInput(IngestionError):
    """등록 입력 오류. 사유별 오류 코드를 함께 넘긴다."""


class VersionNotFound(IngestionError):
    default_error = RagErrorCode.RAG_VERSION_NOT_FOUND


class RunInProgress(IngestionError):
    default_error = RagErrorCode.RAG_RUN_IN_PROGRESS


class UploadFailed(IngestionError):
    default_error = RagErrorCode.RAG_UPLOAD_FAILED


class _StageError(Exception):
    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage


@dataclass
class DocumentInput:
    course_id: int
    document_type: str
    title: str
    source_type: str
    chapter_id: int
    section_id: int
    source_url: str | None = None


@dataclass
class RegisterResult:
    document_id: int
    version_id: int
    version_no: int
    s3_key: str
    status: str
    created: bool  # False: 같은 자료의 같은 해시 → 기존 버전 반환


@dataclass
class RunResult:
    version_id: int
    run_id: int | None
    run_no: int | None
    result: str  # SUCCEEDED | FAILED | SKIPPED
    stage: str | None = None
    chunk_count: int = 0
    activated: bool = False
    message: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def _short(message: str) -> str:
    return message if len(message) <= _ERROR_MAX else message[: _ERROR_MAX - 3] + "..."


def safe_file_name(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _SAFE_NAME.sub("_", base).strip("._") or "file"
    return cleaned[:200]


class IngestionService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        storage: ObjectStorage,
        embedder: Embedder,
        settings: Settings,
    ) -> None:
        self._sf = session_factory
        self._storage = storage
        self._embedder = embedder
        self._settings = settings
        self._sizing = ChunkSizing(  # 잘못된 값이면 서비스 생성 시점에 실패
            target_tokens=settings.rag_chunk_target_tokens,
            max_tokens=settings.rag_chunk_max_tokens,
            overlap_tokens=settings.rag_chunk_overlap_tokens,
            min_section_tokens=settings.rag_chunk_min_section_tokens,
        )

    # ------------------------------------------------------------------ 등록·업로드

    def _validate(self, session: Session, doc: DocumentInput) -> None:
        if doc.document_type not in DOCUMENT_TYPES:
            raise InvalidDocumentInput(f"document_type은 {DOCUMENT_TYPES} 중 하나여야 함", RagErrorCode.RAG_INVALID_DOCUMENT_TYPE)
        if doc.source_type not in SOURCE_TYPES:
            raise InvalidDocumentInput(f"source_type은 {SOURCE_TYPES} 중 하나여야 함", RagErrorCode.RAG_INVALID_SOURCE_TYPE)
        if not doc.title.strip():
            raise InvalidDocumentInput("title 필수", RagErrorCode.RAG_TITLE_REQUIRED)
        if not repo.course_exists(session, doc.course_id):
            raise InvalidDocumentInput(f"강의 {doc.course_id} 없음", RagErrorCode.RAG_COURSE_NOT_FOUND)
        # 팀 DDL: documents.chapter_id, section_id 모두 NOT NULL.
        # EXAM_GUIDE/SAMPLE_QUESTION도 저장 위치(관례상 1.1)는 필요하지만 검색은 강의 전체 범위다.
        if doc.chapter_id is None or doc.section_id is None:
            raise InvalidDocumentInput("chapter_id와 section_id 필수", RagErrorCode.RAG_INVALID_SCOPE)
        if not repo.chapter_in_course(session, doc.course_id, doc.chapter_id):
            raise InvalidDocumentInput(
                f"단원 {doc.chapter_id}은 강의 {doc.course_id}에 속하지 않음", RagErrorCode.RAG_INVALID_SCOPE
            )
        if not repo.section_in_chapter(session, doc.chapter_id, doc.section_id):
            raise InvalidDocumentInput(
                f"섹션 {doc.section_id}은 단원 {doc.chapter_id}에 속하지 않음", RagErrorCode.RAG_INVALID_SCOPE
            )
        if doc.source_url is not None and not doc.source_url.startswith("https://"):
            raise InvalidDocumentInput("source_url은 https여야 함", RagErrorCode.RAG_INVALID_SOURCE_URL)

    def _find_document(self, session: Session, doc: DocumentInput, file_name: str) -> Document | None:
        if doc.source_url:
            return repo.find_document_by_url(session, doc.course_id, doc.source_url)
        return repo.find_document_by_file(session, doc.document_type, doc.chapter_id, doc.section_id, file_name)

    def _s3_key(self, session: Session, document: Document, version_no: int, file_name: str) -> str:
        course_id, chapter_no = repo.chapter_course_and_no(session, document.chapter_id)
        scope = "common" if document.document_type in COMMON_TYPES else f"chapter-{chapter_no}"
        prefix = self._settings.rag_raw_prefix.strip("/")
        return f"{prefix}/{course_id}/{scope}/{document.id}/v{version_no}/{file_name}"

    def register_and_upload(
        self, doc: DocumentInput, data: bytes, file_name: str, actor_id: int, content_type: str
    ) -> RegisterResult:
        if not data:
            raise InvalidDocumentInput("파일이 비어 있음", RagErrorCode.RAG_FILE_EMPTY)
        if len(data) > self._settings.rag_max_upload_bytes:
            raise InvalidDocumentInput(
                f"파일 크기가 {self._settings.rag_max_upload_bytes} bytes를 초과함", RagErrorCode.RAG_FILE_TOO_LARGE
            )
        file_name = safe_file_name(file_name)
        checksum = sha256_hex(data)

        with self._sf.begin() as session:
            self._validate(session, doc)
            document = self._find_document(session, doc, file_name)
            if document is None:
                document = Document(
                    chapter_id=doc.chapter_id,
                    section_id=doc.section_id,
                    document_type=doc.document_type,
                    title=doc.title.strip(),
                    source_type=doc.source_type,
                    source_url=doc.source_url,
                    created_by=actor_id,
                )
                session.add(document)
                session.flush()
            elif (document.document_type, document.chapter_id, document.section_id) != (
                doc.document_type,
                doc.chapter_id,
                doc.section_id,
            ):
                raise InvalidDocumentInput(
                    f"문서 {document.id}는 이미 다른 유형 또는 범위로 등록됨", RagErrorCode.RAG_DOCUMENT_SCOPE_CONFLICT
                )
            document = repo.lock_document(session, document.id)

            existing = repo.get_version_with_checksum(session, document.id, checksum)
            if existing is not None and not (existing.status == "FAILED" and existing.error_stage == "UPLOAD"):
                return RegisterResult(
                    document.id, existing.id, existing.version_no, existing.s3_key, existing.status, created=False
                )
            if existing is not None:
                version = existing  # 업로드 실패 버전 재시도
                version.status, version.current_stage = "PENDING", "UPLOAD"
                version.error_stage = version.error_summary = None
            else:
                version_no = repo.next_version_no(session, document.id)
                version = DocumentVersion(
                    document_id=document.id,
                    version_no=version_no,
                    s3_key=self._s3_key(session, document, version_no, file_name),
                    file_name=file_name,
                    file_size=len(data),
                    checksum=checksum,
                    status="PENDING",
                    current_stage="UPLOAD",
                    is_active=False,
                )
                session.add(version)
            session.flush()
            result = RegisterResult(
                document.id, version.id, version.version_no, version.s3_key, "PENDING", created=True
            )
        # 커밋 후 업로드: S3 이벤트가 DB 행보다 먼저 도착하지 않게 한다.

        try:
            self._storage.put(result.s3_key, data, content_type)
        except StorageError as exc:
            with self._sf.begin() as session:
                version = repo.lock_version(session, result.version_id)
                assert version is not None
                version.status, version.error_stage = "FAILED", "UPLOAD"
                version.error_summary = _short(str(exc))
                session.add(
                    ProcessingRun(
                        document_version_id=version.id,
                        run_no=repo.next_run_no(session, version.id),
                        trigger_type="UPLOAD",
                        triggered_by=actor_id,
                        stage="UPLOAD",
                        result="FAILED",
                        error_summary=_short(str(exc)),
                        finished_at=_now(),
                    )
                )
            raise UploadFailed(str(exc)) from exc
        return result

    # ------------------------------------------------------------------ 실행 선점

    def _claim(self, version_id: int, trigger: str, actor_id: int | None) -> tuple[int, int] | None:
        """RUNNING run을 원자적으로 만든다. (run_id, run_no)를 반환하고, 중복 이벤트면 None을 반환한다."""
        with self._sf.begin() as session:
            version = repo.lock_version(session, version_id)
            if version is None:
                raise VersionNotFound(f"버전 {version_id} 없음")
            runs = repo.list_runs(session, version_id)
            stale_limit = _now() - timedelta(seconds=self._settings.rag_run_timeout_seconds)
            for run in runs:
                if run.result != "RUNNING":
                    continue
                if run.started_at < stale_limit:
                    run.result, run.finished_at = "FAILED", _now()
                    run.error_summary = "TIMEOUT: 중단된 run. 재처리로 다시 시도"
                    if not version.is_active:
                        version.status, version.error_stage = "FAILED", run.stage
                        version.error_summary = run.error_summary
                elif trigger == "UPLOAD":
                    return None
                else:
                    raise RunInProgress(f"버전 {version_id}의 run {run.run_no}이 아직 실행 중")
            if trigger == "UPLOAD" and any(
                r.trigger_type == "UPLOAD" and not (r.stage == "UPLOAD" and r.result == "FAILED") for r in runs
            ):
                return None  # 같은 객체 생성 이벤트의 재전달
            run_no = repo.next_run_no(session, version_id)
            run = ProcessingRun(
                document_version_id=version_id,
                run_no=run_no,
                trigger_type=trigger,
                triggered_by=actor_id,
                stage="EXTRACT",
                result="RUNNING",
            )
            session.add(run)
            if not version.is_active:
                version.status, version.current_stage = "PROCESSING", "EXTRACT"
                version.error_stage = version.error_summary = None
            session.flush()
            return run.id, run_no

    def _set_stage(self, version_id: int, run_id: int, stage: str) -> None:
        with self._sf.begin() as session:
            run = session.get(ProcessingRun, run_id)
            version = repo.lock_version(session, version_id)
            assert run is not None and version is not None
            run.stage = stage
            if not version.is_active:
                version.current_stage = stage

    def _fail(self, version_id: int, run_id: int, stage: str, message: str) -> None:
        with self._sf.begin() as session:
            run = session.get(ProcessingRun, run_id)
            version = repo.lock_version(session, version_id)
            assert run is not None and version is not None
            run.stage, run.result, run.finished_at = stage, "FAILED", _now()
            run.error_summary = _short(message)
            if not version.is_active:  # 활성 버전 재처리 실패: 기존 검색 유지, run에만 기록
                version.status, version.current_stage = "FAILED", stage
                version.error_stage, version.error_summary = stage, _short(message)

    # ------------------------------------------------------------------ 처리

    def process_object(self, s3_key: str) -> RunResult:
        """S3 ObjectCreated(Lambda)와 업로드 직후 inline 처리의 진입점."""
        with self._sf() as session:
            version = repo.get_version_by_key(session, s3_key)
            if version is None:
                raise VersionNotFound(f"key {s3_key}에 해당하는 문서 버전 없음")
            version_id = version.id
        return self._run(version_id, "UPLOAD", None)

    def reprocess(self, version_id: int, actor_id: int) -> RunResult:
        return self._run(version_id, "REPROCESS", actor_id)

    def start_reprocess(self, version_id: int, actor_id: int) -> tuple[int, int]:
        """REPROCESS run을 지금 선점하고(실행 중이면 RunInProgress), execute()는 나중에 백그라운드에서 실행한다."""
        claimed = self._claim(version_id, "REPROCESS", actor_id)
        assert claimed is not None
        return claimed

    def _run(self, version_id: int, trigger: str, actor_id: int | None) -> RunResult:
        claimed = self._claim(version_id, trigger, actor_id)
        if claimed is None:
            return RunResult(version_id, None, None, "SKIPPED", message="중복 또는 동시 이벤트")
        return self.execute(version_id, *claimed)

    def execute(self, version_id: int, run_id: int, run_no: int) -> RunResult:
        stage = "EXTRACT"
        try:
            with self._sf() as session:
                version = session.get(DocumentVersion, version_id)
                document = session.get(Document, version.document_id) if version else None
                assert version is not None and document is not None
                key, checksum, file_name = version.s3_key, version.checksum, version.file_name
                doc_type, title, url = document.document_type, document.title, document.source_url
            try:
                data = self._storage.get(key)
            except StorageError as exc:
                raise _StageError("EXTRACT", str(exc)) from exc
            if sha256_hex(data) != checksum:
                raise _StageError("EXTRACT", "저장된 객체와 버전의 checksum 불일치")

            stage = "CHUNK"
            self._set_stage(version_id, run_id, stage)
            try:
                chunks = chunk_document(
                    data,
                    document_type=doc_type,
                    file_name=file_name,
                    title=title,
                    source_url=url,
                    sizing=self._sizing,
                )
            except ChunkValidationError as exc:
                raise _StageError("CHUNK", str(exc)) from exc
            except Exception as exc:  # 파서 내부 오류 = 본문 추출 실패
                raise _StageError("EXTRACT", f"{type(exc).__name__}: {exc}") from exc

            stage = "EMBED"
            self._set_stage(version_id, run_id, stage)
            try:
                vectors = self._embedder.embed([c.embed_text for c in chunks])
            except EmbeddingError as exc:
                raise _StageError("EMBED", str(exc)) from exc
            self._check_vectors(chunks, vectors)

            stage = "INDEX"
            self._set_stage(version_id, run_id, stage)
            activated = self._index(version_id, run_id, chunks, vectors)
            return RunResult(version_id, run_id, run_no, "SUCCEEDED", "INDEX", len(chunks), activated)
        except _StageError as exc:
            self._fail(version_id, run_id, exc.stage, str(exc))
            return RunResult(version_id, run_id, run_no, "FAILED", exc.stage, message=str(exc))
        except Exception as exc:
            log.exception("처리 실패: version=%s run=%s", version_id, run_id)
            self._fail(version_id, run_id, stage, f"{type(exc).__name__}: {exc}")
            return RunResult(version_id, run_id, run_no, "FAILED", stage, message=str(exc))

    def _check_vectors(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        if not chunks:
            raise _StageError("CHUNK", "본문 없음: chunk 0개")
        if len(vectors) != len(chunks):
            raise _StageError("EMBED", f"벡터 누락: chunk {len(chunks)}개에 벡터 {len(vectors)}개")
        for vec in vectors:
            if len(vec) != self._embedder.dim:
                raise _StageError("EMBED", f"차원 불일치: {len(vec)} != {self._embedder.dim}")
            if not all(math.isfinite(v) for v in vec):
                raise _StageError("EMBED", "벡터에 유한하지 않은 값 포함")

    def _index(self, version_id: int, run_id: int, chunks: list[Chunk], vectors: list[list[float]]) -> bool:
        """한 트랜잭션에서 chunk·벡터를 쓰고 검증한 뒤 활성 버전을 전환한다."""
        model, dim = self._embedder.model, self._embedder.dim
        with self._sf.begin() as session:
            version = session.get(DocumentVersion, version_id)
            assert version is not None
            repo.lock_document(session, version.document_id)  # 같은 자료의 활성화 직렬화
            version = repo.lock_version(session, version_id)
            assert version is not None

            existing = repo.list_chunks(session, version_id)
            if existing:
                same = len(existing) == len(chunks) and all(
                    (e.chunk_no, e.heading, e.content) == (i + 1, c.heading, c.content)
                    for i, (e, c) in enumerate(zip(existing, chunks, strict=True))
                )
                if not same:
                    raise _StageError(
                        "INDEX",
                        "인덱싱된 버전의 chunk 경계가 바뀜. 기존 chunk id가 인용됐을 수 있음. "
                        "재분할 전에 인덱싱 버전 정책을 정해야 함(명세 4.7).",
                    )
                for row, chunk, vec in zip(existing, chunks, vectors, strict=True):
                    row.token_count, row.metadata_ = chunk.token_count, chunk.metadata
                    emb = session.get(ChunkEmbedding, row.id)
                    if emb is None:
                        session.add(ChunkEmbedding(chunk_id=row.id, model=model, dim=dim, embedding=vec))
                    else:
                        emb.model, emb.dim, emb.embedding = model, dim, vec
            else:
                for no, (chunk, vec) in enumerate(zip(chunks, vectors, strict=True), start=1):
                    row = DocumentChunk(
                        document_version_id=version_id,
                        chunk_no=no,
                        heading=chunk.heading,
                        content=chunk.content,
                        token_count=chunk.token_count,
                        metadata_=chunk.metadata,
                    )
                    session.add(row)
                    session.flush()
                    session.add(ChunkEmbedding(chunk_id=row.id, model=model, dim=dim, embedding=vec))
            session.flush()

            total, embedded = repo.count_embedded_chunks(session, version_id, model, dim)
            if total == 0 or total != embedded:
                raise _StageError("INDEX", f"벡터 검증 실패: {model}로 임베딩된 chunk {embedded}/{total}")

            active = repo.get_active_version(session, version.document_id)
            activate = active is None or active.id == version_id or active.version_no < version.version_no
            version.status, version.current_stage = "SEARCHABLE", "INDEX"
            version.error_stage = version.error_summary = None
            if activate and not version.is_active:
                repo.deactivate_other_versions(session, version.document_id, version_id)
                version.is_active, version.activated_at = True, _now()
            run = session.get(ProcessingRun, run_id)
            assert run is not None
            run.stage, run.result, run.finished_at, run.error_summary = "INDEX", "SUCCEEDED", _now(), None
            return bool(version.is_active)
