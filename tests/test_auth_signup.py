import pytest
from sqlalchemy import func, select

from app.domains.auth import settings
from app.domains.auth.models import Role, User
from app.domains.auth.security_store import LocalSecurityStore

SIGNUP_URL = "/api/auth/signup"
LOGIN_URL = "/api/auth/login"
ME_URL = "/api/auth/me"
PASSWORD = "Signup password #42"


@pytest.fixture
def roles(db, monkeypatch):
    monkeypatch.setenv("AUTH_ENVIRONMENT", "development")
    monkeypatch.delenv("AUTH_REDIS_URL", raising=False)
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-only-key-for-signup-integration-tests")
    monkeypatch.setattr(settings, "_local_security_store", LocalSecurityStore())
    created = {}
    for code in ("STUDENT", "INSTRUCTOR", "ADMIN"):
        role = Role(code=code, name=code)
        db.add(role)
        db.flush()
        created[code] = role
    db.commit()
    return created


def signup(
    client, email="new-student@example.com", nickname="새 수강생", role="STUDENT", password=PASSWORD
):
    return client.post(
        SIGNUP_URL,
        json={"email": email, "nickname": nickname, "role": role, "password": password},
    )


def test_signup_creates_student_and_allows_login(client, db, roles):
    response = signup(client, email="  NEW-STUDENT@EXAMPLE.COM  ", nickname="  새 수강생  ")

    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert body == {
        "id": body["id"],
        "email": "new-student@example.com",
        "nickname": "새 수강생",
        "role": "STUDENT",
    }
    assert "access_token" not in body

    saved = db.get(User, body["id"])
    assert saved.role_id == roles["STUDENT"].id
    assert saved.status == "ACTIVE"
    assert saved.password_hash.startswith("$argon2id$")
    assert PASSWORD not in saved.password_hash

    login = client.post(LOGIN_URL, json={"email": "new-student@example.com", "password": PASSWORD})
    assert login.status_code == 200
    me = client.get(ME_URL, headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.json()["role"] == "STUDENT"


def test_signup_creates_active_instructor(client, db, roles):
    response = signup(client, email="new-instructor@example.com", nickname="새 강사", role="INSTRUCTOR")

    assert response.status_code == 201
    assert response.json()["role"] == "INSTRUCTOR"
    saved = db.get(User, response.json()["id"])
    assert saved.role_id == roles["INSTRUCTOR"].id
    assert saved.status == "ACTIVE"

    login = client.post(
        LOGIN_URL, json={"email": "new-instructor@example.com", "password": PASSWORD}
    )
    me = client.get(ME_URL, headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.json()["role"] == "INSTRUCTOR"


@pytest.mark.parametrize("role", ["ADMIN", "admin", "SUPERUSER", "", None])
def test_signup_rejects_admin_and_unknown_roles(client, db, roles, role):
    response = signup(client, role=role)

    assert response.status_code == 422
    assert response.json()["code"] == "AUTH_INVALID_REQUEST"
    assert response.json()["detail"][0]["loc"][-1] == "role"
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_signup_requires_role(client, db, roles):
    response = client.post(
        SIGNUP_URL,
        json={"email": "new-student@example.com", "nickname": "새 수강생", "password": PASSWORD},
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "role"
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_signup_rejects_unknown_fields(client, db, roles):
    response = client.post(
        SIGNUP_URL,
        json={
            "email": "new-student@example.com",
            "nickname": "새 수강생",
            "role": "STUDENT",
            "password": PASSWORD,
            "status": "ACTIVE",
        },
    )

    assert response.status_code == 422
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_signup_rejects_duplicate_normalized_email(client, db, roles):
    assert signup(client).status_code == 201

    duplicate = signup(client, email="  New-Student@Example.com ", nickname="다른 닉네임")

    assert duplicate.status_code == 409
    assert duplicate.json() == {
        "code": "AUTH_EMAIL_ALREADY_REGISTERED",
        "message": "이미 가입된 이메일입니다.",
    }
    assert db.scalar(select(func.count()).select_from(User)) == 1


def test_signup_allows_duplicate_nickname(client, roles):
    assert signup(client, email="first@example.com", nickname="같은 이름").status_code == 201
    assert signup(client, email="second@example.com", nickname="같은 이름").status_code == 201


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("email", "not-an-email"),
        ("nickname", "   "),
        ("nickname", "가" * 51),
        ("password", "short #1A"),
        ("password", "NoNumbersOrSymbolsHere"),
    ],
)
def test_signup_validation_hides_input(client, db, roles, field, value):
    payload = {
        "email": "new-student@example.com",
        "nickname": "새 수강생",
        "role": "STUDENT",
        "password": PASSWORD,
    }
    payload[field] = value

    response = client.post(SIGNUP_URL, json=payload)

    assert response.status_code == 422
    assert response.json()["code"] == "AUTH_INVALID_REQUEST"
    assert response.json()["detail"][0]["loc"][-1] == field
    if field == "password":
        assert value not in response.text
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_signup_is_rate_limited_per_ip(client, roles):
    statuses = [
        signup(client, email=f"user{number}@example.com").status_code for number in range(11)
    ]

    assert statuses[:10] == [201] * 10
    assert statuses[10] == 429
    limited = signup(client, email="later@example.com")
    assert limited.json()["code"] == "AUTH_SIGNUP_RATE_LIMITED"
    assert int(limited.headers["Retry-After"]) > 0


def test_signup_without_role_seed_data_returns_unavailable(client, db, monkeypatch):
    monkeypatch.setenv("AUTH_ENVIRONMENT", "development")
    monkeypatch.delenv("AUTH_REDIS_URL", raising=False)
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-only-key-for-signup-integration-tests")
    monkeypatch.setattr(settings, "_local_security_store", LocalSecurityStore())

    response = signup(client)

    assert response.status_code == 503
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_signup_requires_https_in_production(client, roles, monkeypatch):
    monkeypatch.setenv("AUTH_ENVIRONMENT", "production")

    response = signup(client)

    assert response.status_code == 400
    assert response.json()["code"] == "AUTH_HTTPS_REQUIRED"


def test_signup_is_public_in_swagger(client):
    operation = client.get("/openapi.json").json()["paths"][SIGNUP_URL]["post"]

    assert operation["summary"] == "회원가입"
    assert not operation.get("security")
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert schema["$ref"].endswith("/SignupRequest")
