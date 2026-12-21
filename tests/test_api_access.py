from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.main import app

# public_router에 등록한 API만 기재. 추가 시 공개 사유 리뷰
PUBLIC_OPERATIONS = {
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/signup"),
}


def _operations() -> list[tuple[str, str]]:
    paths = app.openapi()["paths"]
    return [
        (method.upper(), path)
        for path, operations in paths.items()
        for method in operations
        if path.startswith("/api")
    ]


@pytest.fixture
def anonymous_client(monkeypatch):
    monkeypatch.setenv("AUTH_ENVIRONMENT", "development")
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-only-signing-key-for-api-access")
    monkeypatch.delenv("AUTH_REDIS_URL", raising=False)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: Mock(spec=Session))
    with TestClient(app) as client:
        yield client


def test_public_operations_exist():
    assert PUBLIC_OPERATIONS <= set(_operations())


@pytest.mark.parametrize("operation", _operations(), ids=lambda op: " ".join(op))
def test_api_requires_login_by_default(anonymous_client, operation):
    method, path = operation
    if operation in PUBLIC_OPERATIONS:
        pytest.skip("공개 API")
    url = path.replace("{", "").replace("}", "")  # 경로 변수는 임의 값
    response = anonymous_client.request(method, url.replace("report_id", "1"), json={})

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"
