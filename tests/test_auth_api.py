from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domains.auth import repository, settings
from app.domains.auth.models import User
from app.domains.auth.security_store import LocalSecurityStore, RedisSecurityStore
from app.domains.auth.service import password_hasher
from app.main import app

PASSWORD = "Example Password #42"


@pytest.fixture
def auth_client(monkeypatch):
    user = User(
        id=1,
        role_id=1,
        email="student01@example.com",
        nickname="수강생",
        password_hash=password_hasher.hash(PASSWORD),
        status="ACTIVE",
    )
    db = Mock(spec=Session)
    find_user = Mock(side_effect=lambda _, email: user if email == user.email else None)
    find_active_user = Mock(return_value=(user, "STUDENT"))
    monkeypatch.setenv("AUTH_ENVIRONMENT", "development")
    monkeypatch.delenv("AUTH_REDIS_URL", raising=False)
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-only-signing-key-for-auth-api")
    monkeypatch.setattr(settings, "_local_security_store", LocalSecurityStore())
    monkeypatch.setattr(repository, "get_user_by_email", find_user)
    monkeypatch.setattr(repository, "get_active_user_with_role", find_active_user)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)

    with TestClient(app) as client:
        yield client, find_active_user


def test_login_and_me_without_database(auth_client):
    client, find_active_user = auth_client
    result = client.post(
        "/api/auth/login", json={"email": " STUDENT01@EXAMPLE.COM ", "password": PASSWORD}
    )
    assert result.status_code == 200
    assert result.json()["expires_in"] == 900
    headers = {"Authorization": f"Bearer {result.json()['access_token']}"}

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json() == {
        "id": 1,
        "email": "student01@example.com",
        "nickname": "수강생",
        "role": "STUDENT",
    }
    find_active_user.assert_called_once()

    find_active_user.return_value = None
    assert client.get("/api/auth/me", headers=headers).status_code == 401


@pytest.mark.parametrize("email,password", [("student01@example.com", "wrong"), ("unknown@example.com", PASSWORD)])
def test_login_rejects_invalid_credentials_without_database(auth_client, email, password):
    client, _ = auth_client
    result = client.post("/api/auth/login", json={"email": email, "password": password})

    assert result.status_code == 401
    assert result.json() == {
        "code": "AUTH_FAILED",
        "message": "이메일 또는 비밀번호를 확인하세요.",
    }
    assert result.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
def test_me_rejects_invalid_authentication_without_database(auth_client, headers):
    client, find_active_user = auth_client
    response = client.get("/api/auth/me", headers=headers)

    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    find_active_user.assert_not_called()


def test_login_limits_normalized_account_even_from_another_ip(auth_client):
    client, _ = auth_client
    for _ in range(10):
        response = client.post(
            "/api/auth/login", json={"email": "student01@example.com", "password": "wrong"}
        )
        assert response.status_code == 401

    with TestClient(app, client=("192.0.2.23", 12345)) as other_client:
        blocked = other_client.post(
            "/api/auth/login", json={"email": " STUDENT01@EXAMPLE.COM ", "password": PASSWORD}
        )
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "AUTH_LOGIN_RATE_LIMITED"
    assert 0 < int(blocked.headers["Retry-After"]) <= 60


def test_login_limits_an_ip_across_accounts(auth_client, monkeypatch):
    client, _ = auth_client
    lookup = Mock(return_value=None)
    monkeypatch.setattr(repository, "get_user_by_email", lookup)
    for index in range(30):
        assert settings._local_security_store.login_retry_after(
            "testclient", f"account{index}@example.com"
        ) == 0

    blocked = client.post(
        "/api/auth/login", json={"email": "other-account@example.com", "password": PASSWORD}
    )
    assert blocked.status_code == 429
    lookup.assert_not_called()


def test_logout_revokes_only_the_presented_token(auth_client):
    client, _ = auth_client
    payload = {"email": "student01@example.com", "password": PASSWORD}
    first = client.post("/api/auth/login", json=payload).json()["access_token"]
    second = client.post("/api/auth/login", json=payload).json()["access_token"]
    first_headers = {"Authorization": f"Bearer {first}"}
    second_headers = {"Authorization": f"Bearer {second}"}

    response = client.post("/api/auth/logout", headers=first_headers)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get("/api/auth/me", headers=first_headers).status_code == 401
    assert client.post("/api/auth/logout", headers=first_headers).status_code == 401
    assert client.get("/api/auth/me", headers=second_headers).status_code == 200


def test_production_requires_https_and_shared_store(auth_client, monkeypatch):
    client, _ = auth_client
    monkeypatch.setenv("AUTH_ENVIRONMENT", "production")
    payload = {"email": "student01@example.com", "password": PASSWORD}

    assert client.post(
        "/api/auth/login", json=payload, headers={"X-Forwarded-Proto": "https"}
    ).status_code == 400
    assert client.post("https://testserver/api/auth/login", json=payload).status_code == 503


def test_production_unavailable_store_does_not_allow_login_or_token_use(auth_client, monkeypatch):
    client, _ = auth_client
    payload = {"email": "student01@example.com", "password": PASSWORD}
    token = client.post("/api/auth/login", json=payload).json()["access_token"]
    security_store = RedisSecurityStore("redis://placeholder:6379/0")
    redis_client = Mock()
    redis_client.pipeline.side_effect = ConnectionError()
    redis_client.exists.side_effect = ConnectionError()
    monkeypatch.setattr(security_store, "_redis", redis_client)
    monkeypatch.setenv("AUTH_ENVIRONMENT", "production")
    monkeypatch.setenv("AUTH_REDIS_URL", "redis://placeholder:6379/0")
    monkeypatch.setattr(settings, "_redis_security_store", lambda _: security_store)

    assert client.post("https://testserver/api/auth/login", json=payload).status_code == 503
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("https://testserver/api/auth/me", headers=headers).status_code == 503
    assert client.post("https://testserver/api/auth/logout", headers=headers).status_code == 503


def test_login_rejects_invalid_signing_key_without_querying_user(auth_client, monkeypatch):
    client, _ = auth_client
    monkeypatch.setenv("AUTH_JWT_SECRET", "too-short")
    lookup = Mock()
    monkeypatch.setattr(repository, "get_user_by_email", lookup)
    response = client.post("/api/auth/login", json={"email": "student01@example.com", "password": PASSWORD})

    assert response.status_code == 503
    assert response.json()["code"] == "AUTH_UNAVAILABLE"
    lookup.assert_not_called()


def test_validation_error_has_common_code_without_exposing_input(auth_client):
    client, _ = auth_client
    response = client.post("/api/auth/login", json={"password": PASSWORD})

    assert response.status_code == 422
    assert response.json()["code"] == "AUTH_INVALID_REQUEST"
    assert PASSWORD not in response.text
    assert "input" not in response.json()["detail"][0]


@pytest.mark.parametrize("email", ["student01", "student@", "student@@example.com", "a" * 255 + "@example.com"])
def test_login_rejects_invalid_email(auth_client, monkeypatch, email):
    client, _ = auth_client
    lookup = Mock()
    monkeypatch.setattr(repository, "get_user_by_email", lookup)
    result = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})

    assert result.status_code == 422
    assert result.json()["code"] == "AUTH_INVALID_REQUEST"
    assert result.json()["detail"][0]["loc"] == ["body", "email"]
    lookup.assert_not_called()


def test_login_accepts_email_longer_than_fifty_characters(auth_client, monkeypatch):
    client, _ = auth_client
    lookup = Mock(return_value=None)
    monkeypatch.setattr(repository, "get_user_by_email", lookup)
    email = "a" * 60 + "@example.com"
    result = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})

    assert result.status_code == 401
    assert lookup.call_args.args[1] == email


def test_swagger_has_korean_summaries_and_auth_error_examples(auth_client):
    client, _ = auth_client
    paths = client.get("/openapi.json").json()["paths"]

    for path, method, summary in (
        ("/api/auth/login", "post", "이메일 로그인"),
        ("/api/auth/me", "get", "내 정보 조회"),
        ("/api/auth/logout", "post", "로그아웃"),
    ):
        operation = paths[path][method]
        assert operation["summary"] == summary
        error = operation["responses"]["400"]
        example = error["content"]["application/json"]["example"]
        assert example["code"] == "AUTH_HTTPS_REQUIRED"
        assert "https://" in example["message"]
        assert "AUTH_HTTPS_REQUIRED" in error["description"]

    assert not paths["/api/auth/login"]["post"].get("security")
    for path, method in (("/api/auth/me", "get"), ("/api/auth/logout", "post")):
        assert paths[path][method]["security"] == [{"HTTPBearer": []}]
