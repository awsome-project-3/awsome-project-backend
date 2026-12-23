"""관리자 전용 Grafana 중계 테스트. Grafana는 가짜 서버 사용."""

import httpx
import pytest

from app.api.dependencies import get_auth_security
from app.core.security import issue_access_token
from app.domains.auth.settings import AuthSecurity
from app.domains.monitoring import grafana
from app.main import app

KEY = "test-only-signing-key-for-grafana-relay"
SESSION = "/api/admin/monitoring/grafana-session"
VIEW = "/api/admin/grafana/d/awsome-service"
ADMIN = 4


@pytest.fixture
def upstream(client, monkeypatch):
    """받은 요청을 기록하고 쿠키가 포함된 응답을 돌려줌."""
    received: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(
            200, stream=httpx.ByteStream(b"<html>"), headers={"Set-Cookie": "g=1", "Server": "x"}
        )

    fake = httpx.AsyncClient(base_url="http://grafana", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(grafana, "_client", lambda: fake)
    monkeypatch.setenv("AUTH_ENVIRONMENT", "development")
    app.dependency_overrides[get_auth_security] = lambda: AuthSecurity(KEY, None)
    return received


def test_admin_can_view_after_starting_session(client, login, upstream):
    login(ADMIN, "ADMIN")
    started = client.post(SESSION)
    assert started.status_code == 204
    cookie = started.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/admin/grafana" in cookie

    response = client.get(
        VIEW, params={"kiosk": ""}, headers={"Authorization": "Bearer secret", "X-WEBAUTH-USER": "admin"}
    )
    assert (response.status_code, response.text) == (200, "<html>")
    assert "set-cookie" not in response.headers
    request = upstream[0]
    assert request.url.path == VIEW
    # 로그인 정보와 Grafana 사용자 지정 헤더는 전달하지 않음
    assert not {"authorization", "cookie", "x-webauth-user", "x-origin-verify"} & set(request.headers)


@pytest.mark.parametrize("role", ["STUDENT", "INSTRUCTOR"])
def test_only_admin_can_start_session(client, login, upstream, role):
    login(1, role)
    assert client.post(SESSION).status_code == 403


@pytest.mark.parametrize("token", ["", "wrong", issue_access_token(ADMIN, KEY)])
def test_view_requires_grafana_session(client, upstream, token):
    client.cookies.set(grafana.COOKIE, token)
    response = client.get(VIEW)
    assert (response.status_code, response.json()["code"]) == (401, "GRAFANA_SESSION_REQUIRED")
    assert upstream == []


def test_session_expires(client, upstream, monkeypatch):
    monkeypatch.setattr(grafana, "SESSION_SECONDS", -1)
    client.cookies.set(grafana.COOKIE, grafana.issue_session(ADMIN, KEY))
    assert client.get(VIEW).status_code == 401


@pytest.mark.parametrize(
    "path", ["login", "Login", "api/admin/users", "api/user/password", "x/..%2f..%2fapi/admin/users"]
)
def test_login_and_admin_paths_are_blocked(client, upstream, path):
    client.cookies.set(grafana.COOKIE, grafana.issue_session(ADMIN, KEY))
    assert client.request("POST", f"/api/admin/grafana/{path}").status_code == 403
    assert upstream == []


def test_unreachable_grafana_returns_503(client, upstream, monkeypatch):
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    fake = httpx.AsyncClient(base_url="http://grafana", transport=httpx.MockTransport(fail))
    monkeypatch.setattr(grafana, "_client", lambda: fake)
    client.cookies.set(grafana.COOKIE, grafana.issue_session(ADMIN, KEY))
    assert client.get(VIEW).status_code == 503
