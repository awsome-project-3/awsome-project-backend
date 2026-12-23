import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.origin import OriginVerifyMiddleware
from app.main import app as main_app

SECRET = "test-origin-secret"


def _client(secret: str) -> TestClient:
    app = FastAPI()
    app.add_middleware(OriginVerifyMiddleware, secret=secret)

    @app.get("/whoami")
    def whoami(request: Request) -> dict[str, str]:
        return {"scheme": request.url.scheme, "ip": request.client.host}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return TestClient(app)


@pytest.mark.parametrize("headers", [{}, {"X-Origin-Verify": "wrong"}, {"X-Forwarded-Proto": "https"}])
def test_rejects_request_without_valid_header(headers):
    response = _client(SECRET).get("/whoami", headers=headers)

    assert response.status_code == 403
    assert response.json()["code"] == "ORIGIN_FORBIDDEN"


def test_valid_header_is_treated_as_https_with_viewer_ip():
    headers = {"X-Origin-Verify": SECRET, "X-Forwarded-For": "1.1.1.1, 203.0.113.7, 130.176.0.1"}

    assert _client(SECRET).get("/whoami", headers=headers).json() == {"scheme": "https", "ip": "203.0.113.7"}


def test_health_skips_verification():
    assert _client(SECRET).get("/health").status_code == 200


def test_disabled_without_secret():
    response = _client("").get("/whoami", headers={"X-Forwarded-For": "1.1.1.1, 2.2.2.2"})

    assert response.json() == {"scheme": "http", "ip": "testclient"}


def test_main_app_health():
    assert TestClient(main_app).get("/health").json() == {"status": "ok"}
