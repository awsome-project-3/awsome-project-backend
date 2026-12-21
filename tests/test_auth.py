import os
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from pydantic import ValidationError

from app.domains.auth import settings
from app.domains.auth.models import Role, User
from app.domains.auth.schemas import AccountRegistration
from app.domains.auth.security_store import LocalSecurityStore
from app.domains.auth.service import password_hasher, register_account
from app.domains.harness.models import HarnessEvent

LOGIN_URL = "/api/auth/login"
ME_URL = "/api/auth/me"
PASSWORD = "example test password"


@pytest.fixture
def account(db, monkeypatch):
    monkeypatch.setenv("AUTH_ENVIRONMENT", "development")
    monkeypatch.delenv("AUTH_REDIS_URL", raising=False)
    monkeypatch.setenv("AUTH_JWT_SECRET", "test-only-key-for-auth-integration-tests")
    monkeypatch.setattr(settings, "_local_security_store", LocalSecurityStore())
    role = Role(code="STUDENT", name="수강생")
    db.add(role)
    db.flush()
    user = User(
        role_id=role.id,
        login_id="student01",
        password_hash=password_hasher.hash(PASSWORD),
        display_name="학습자",
    )
    db.add(user)
    db.commit()
    return user


def login(client, login_id="student01", password=PASSWORD):
    return client.post(LOGIN_URL, json={"login_id": login_id, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_login_normalizes_id_and_me_returns_current_account(client, account):
    response = login(client, login_id="  STUDENT01  ")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    token = response.json()
    assert token["expires_in"] == 900
    assert token["token_type"] == "bearer"
    me = client.get(ME_URL, headers=bearer(token["access_token"]))
    assert me.status_code == 200
    assert me.json() == {
        "id": account.id,
        "login_id": "student01",
        "display_name": "학습자",
        "role": "STUDENT",
    }


def test_login_rejects_wrong_credentials_and_inactive_accounts(client, db, account):
    wrong_password = login(client, password="wrong")
    missing_account = login(client, login_id="missing")
    account.status = "INACTIVE"
    db.commit()
    inactive_account = login(client)

    for response in (wrong_password, missing_account, inactive_account):
        assert response.status_code == 401
        assert response.json() == wrong_password.json()


def test_login_validation_does_not_echo_password(client):
    response = client.post(LOGIN_URL, json={"password": PASSWORD})

    assert response.status_code == 422
    assert PASSWORD not in response.text


@pytest.mark.parametrize(
    "password",
    [
        "Short1!",
        "A1!" * 43,
        "12345678901234!",
        "LettersAndSymbol!",
        "LettersAndNumber1",
    ],
)
def test_account_registration_rejects_passwords_outside_policy(password):
    with pytest.raises(ValidationError) as error:
        AccountRegistration(
            login_id="new-student", display_name="수강생", role="STUDENT", password=password
        )
    assert error.value.errors(include_input=False)[0]["loc"] == ("password",)
    assert password not in str(error.value)


def test_registration_hashes_valid_password_and_preserves_spaces(client, db, account):
    password = " New Example #42 "
    registration = AccountRegistration(
        login_id="  NEW-STUDENT  ", display_name="새 수강생", role="STUDENT", password=password
    )
    user_id = register_account(db, registration)
    db.commit()

    saved_user = db.get(User, user_id)
    assert saved_user.login_id == "new-student"
    assert saved_user.password_hash.startswith("$argon2id$")
    assert password not in saved_user.password_hash
    assert login(client, login_id="new-student", password=password).status_code == 200
    assert login(client, login_id="new-student", password=password.strip()).status_code == 401


@pytest.mark.parametrize("password", ["", "a" * 1025])
def test_login_rejects_out_of_bounds_password_length(client, password):
    response = login(client, password=password)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "password"]
    assert "input" not in response.json()["detail"][0]


def test_me_rejects_missing_expired_and_invalid_tokens(client, account):
    token = login(client).json()["access_token"]
    expired_claims = jwt.decode(token, options={"verify_signature": False})
    expired_claims["iat"] = datetime.now(timezone.utc) - timedelta(minutes=16)
    expired_claims["exp"] = datetime.now(timezone.utc) - timedelta(minutes=1)
    expired = jwt.encode(expired_claims, os.environ["AUTH_JWT_SECRET"], algorithm="HS256")

    for headers in ({}, bearer(expired), bearer(f"{token}invalid")):
        response = client.get(ME_URL, headers=headers)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_block_reports_use_database_role_and_owner(client, db, account):
    event = HarnessEvent(
        rule_id=1,
        config_version_id=1,
        message_id=1,
        user_id=account.id,
        course_id=1,
        context="LEARNING",
        request_id="auth-integration-test",
    )
    db.add(event)
    db.commit()
    headers = bearer(login(client).json()["access_token"])
    response = client.post(
        "/api/block-reports",
        headers=headers,
        json={"event_id": event.id, "reason": "정상 질문"},
    )
    assert response.status_code == 201
    report_url = f"/api/block-reports/{response.json()['id']}"
    assert client.get(report_url, headers=headers).status_code == 200

    admin = Role(code="ADMIN", name="관리자")
    db.add(admin)
    db.flush()
    account.role_id = admin.id
    db.commit()
    assert client.get(ME_URL, headers=headers).json()["role"] == "ADMIN"
    assert client.get(report_url, headers=headers).status_code == 403

    account.status = "INACTIVE"
    db.commit()
    assert client.get(report_url, headers=headers).status_code == 401
