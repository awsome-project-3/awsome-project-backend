"""Lambda 핸들러: URL 디코딩된 키, 중복 전달, 미등록 객체."""

from urllib.parse import quote_plus

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.rag_config import Settings
from app.domains.rag import lambda_handler
from app.domains.rag.models import ProcessingRun
from app.domains.rag.pipeline.embedding import HashEmbedder
from app.domains.rag.pipeline.html_doc import clean_html
from app.domains.rag.pipeline.storage import LocalStorage
from app.domains.rag.service import DocumentInput, IngestionService
from tests.rag.fixtures import IAM_HTML


def _event(key: str, bucket: str = "awsome-rag") -> dict[str, object]:
    return {"Records": [{"eventName": "ObjectCreated:Put", "s3": {"bucket": {"name": bucket}, "object": {"key": quote_plus(key)}}}]}


def test_lambda_processes_once(
    session_factory: sessionmaker[Session], settings: Settings, seeded: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.rag_s3_bucket = "awsome-rag"
    svc = IngestionService(session_factory, LocalStorage(settings.rag_local_storage_dir), HashEmbedder(1024), settings)
    monkeypatch.setattr(lambda_handler, "_service", svc)
    monkeypatch.setattr(lambda_handler, "get_settings", lambda: settings)
    with session_factory() as s:
        sec = s.execute(
            text("SELECT id FROM sections WHERE chapter_id=:c ORDER BY sort_order LIMIT 1"), {"c": seeded["chapter1"]}
        ).scalar_one()
    doc = DocumentInput(
        course_id=seeded["course_id"], document_type="LEARNING_MATERIAL", title="IAM", source_type="UPLOAD",
        chapter_id=seeded["chapter1"], section_id=sec,
    )
    reg = svc.register_and_upload(doc, clean_html(IAM_HTML.encode(), "u"), "IAM best practices.html", seeded["admin"], "text/html")

    first = lambda_handler.handler(_event(reg.s3_key), None)
    second = lambda_handler.handler(_event(reg.s3_key), None)
    assert first["processed"][0]["result"] == "SUCCEEDED"
    assert second["processed"][0]["result"] == "SKIPPED"
    with session_factory() as s:
        assert s.execute(select(func.count()).select_from(ProcessingRun)).scalar_one() == 1

    assert lambda_handler.handler(_event("raw/1/common/999/v1/x.pdf"), None)["processed"][0]["result"] == "UNREGISTERED"
    assert lambda_handler.handler(_event("other/prefix.pdf"), None)["processed"] == []
    assert lambda_handler.handler(_event(reg.s3_key, bucket="evil"), None)["processed"] == []
