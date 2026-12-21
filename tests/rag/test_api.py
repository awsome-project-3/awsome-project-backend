"""4단계: 관리자 문서 API (등록, 상태 조회, 재처리, ADMIN 외 거부)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.api.dependencies import CurrentUser, get_current_user
from app.core.rag_config import Settings, get_settings
from app.domains.rag import router as rag_router
from app.domains.rag.pipeline.embedding import HashEmbedder
from app.domains.rag.pipeline.html_doc import clean_html
from app.domains.rag.pipeline.storage import LocalStorage
from app.domains.rag.service import DocumentInput, IngestionService
from app.main import app
from tests.rag.fixtures import IAM_HTML, RDS_HTML, VPC_HTML


@pytest.fixture
def env(
    session_factory: sessionmaker[Session], settings: Settings, seeded: dict[str, int]
) -> Iterator[dict[str, object]]:
    ingestion = IngestionService(
        session_factory, LocalStorage(settings.rag_local_storage_dir), HashEmbedder(dim=1024), settings
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[rag_router.get_ingestion_service] = lambda: ingestion
    # 로그인 생략: get_current_user를 대체하면 require_admin·get_admin_user_id가 이 사용자 기준으로 동작한다.
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(seeded["admin"], "ADMIN")
    yield {"ids": seeded, "ingestion": ingestion, "sf": session_factory}
    app.dependency_overrides.clear()


@pytest.fixture
def client(env: dict[str, object]) -> TestClient:
    return TestClient(app)


def _section(sf: sessionmaker[Session], course_id: int, chapter_no: int, order: int) -> int:
    with sf() as s:
        return s.execute(
            text(
                "SELECT s.id FROM sections s JOIN chapters c ON c.id=s.chapter_id "
                "WHERE c.course_id=:c AND c.chapter_no=:n AND s.sort_order=:o"
            ),
            {"c": course_id, "n": chapter_no, "o": order},
        ).scalar_one()


def load_corpus(env: dict[str, object]) -> None:
    ids, svc, sf = env["ids"], env["ingestion"], env["sf"]  # type: ignore[assignment]
    docs = [
        (IAM_HTML, "IAM 보안 모범 사례", 1, 1, "https://docs.aws.amazon.com/iam.html"),
        (VPC_HTML, "VPC 보안 모범 사례", 1, 2, "https://docs.aws.amazon.com/vpc.html"),
        (RDS_HTML, "RDS Multi-AZ", 2, 2, "https://docs.aws.amazon.com/rds.html"),
    ]
    for html, title, ch, order, url in docs:
        doc = DocumentInput(
            course_id=ids["course_id"], document_type="LEARNING_MATERIAL", title=title, source_type="AWS_DOC",
            chapter_id=ids[f"chapter{ch}"], section_id=_section(sf, ids["course_id"], ch, order), source_url=url,
        )
        reg = svc.register_and_upload(doc, clean_html(html.encode(), url), "page.html", ids["admin"], "text/html")
        assert svc.process_object(reg.s3_key).result == "SUCCEEDED"


def test_admin_upload_processes_and_reports_status(client: TestClient, env: dict[str, object]) -> None:
    ids = env["ids"]
    data = {"document_type": "LEARNING_MATERIAL", "title": "IAM", "source_type": "AWS_DOC",
            "chapter_id": str(ids["chapter1"]), "section_id": str(_section(env["sf"], ids["course_id"], 1, 1)),  # type: ignore[arg-type]
            "source_url": "https://docs.aws.amazon.com/iam.html"}
    files = {"file": ("best-practices.html", clean_html(IAM_HTML.encode(), "u"), "text/html")}
    res = client.post("/api/admin/documents", data=data, files=files)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["created"] and body["version_no"] == 1
    detail = client.get(f"/api/admin/document-versions/{body['version_id']}").json()
    assert detail["status"] == "SEARCHABLE" and detail["is_active"] and detail["chunk_count"] == 1
    assert [r["result"] for r in detail["runs"]] == ["SUCCEEDED"]
    assert "s3_key" not in detail  # 내부 S3 키 비노출
    listed = client.get("/api/admin/documents").json()
    assert listed[0]["active_version_id"] == body["version_id"] and listed[0]["course_id"] == ids["course_id"]
    missing = client.post(
        "/api/admin/documents", data={k: v for k, v in data.items() if k != "section_id"}, files=files
    )
    assert missing.status_code == 422  # section_id 필수(팀 DDL NOT NULL)

    again = client.post("/api/admin/documents", data=data, files=files)
    assert again.json()["created"] is False and again.json()["version_id"] == body["version_id"]


@pytest.mark.parametrize("role", ["STUDENT", "INSTRUCTOR"])
def test_admin_endpoints_reject_non_admin(client: TestClient, env: dict[str, object], role: str) -> None:
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(999, role)
    ids = env["ids"]
    sec = _section(env["sf"], ids["course_id"], 1, 1)  # type: ignore[arg-type]
    data = {"document_type": "LEARNING_MATERIAL", "title": "x", "chapter_id": str(ids["chapter1"]), "section_id": str(sec)}
    res = client.post("/api/admin/documents", data=data, files={"file": ("a.html", b"<p>x</p>", "text/html")})
    assert res.status_code == 403 and res.json()["code"] == "AUTH_ADMIN_REQUIRED"
    assert client.get("/api/admin/documents").status_code == 403
    assert client.post("/api/admin/document-versions/1/reprocess").status_code == 403


def test_admin_endpoints_require_login(client: TestClient, env: dict[str, object]) -> None:
    del app.dependency_overrides[get_current_user]
    res = client.get("/api/admin/documents")
    assert res.status_code == 401 and res.json()["code"] == "AUTH_REQUIRED"


def test_reprocess_api_and_conflict(client: TestClient, env: dict[str, object]) -> None:
    load_corpus(env)
    sf = env["sf"]
    with sf() as s:  # type: ignore[attr-defined]
        vid = s.execute(text("SELECT id FROM document_versions ORDER BY id LIMIT 1")).scalar_one()
    res = client.post(f"/api/admin/document-versions/{vid}/reprocess")
    assert res.status_code == 202 and res.json()["run_no"] == 2
    with sf.begin() as s:  # type: ignore[attr-defined]
        s.execute(
            text(
                "INSERT INTO processing_runs (document_version_id, run_no, trigger_type, stage, result) "
                "VALUES (:v, 3, 'REPROCESS', 'EMBED', 'RUNNING')"
            ),
            {"v": vid},
        )
    res = client.post(f"/api/admin/document-versions/{vid}/reprocess")
    assert res.status_code == 409 and res.json()["code"] == "RAG_RUN_IN_PROGRESS"
    assert client.post("/api/admin/document-versions/999999/reprocess").status_code == 404
