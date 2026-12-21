import os
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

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
        email="student01@example.com",
        password_hash=password_hasher.hash(PASSWORD),
        nickname="학습자",
    )
    db.add(user)
    db.commit()
    return user


def login(client, email="student01@example.com", password=PASSWORD):
    return client.post(LOGIN_URL, json={"email": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_login_normalizes_email_and_me_returns_current_account(client, account):
    response = login(client, email="  STUDENT01@EXAMPLE.COM  ")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    token = response.json()
    assert token["expires_in"] == 900
    assert token["token_type"] == "bearer"
    me = client.get(ME_URL, headers=bearer(token["access_token"]))
    assert me.status_code == 200
    assert me.json() == {
        "id": account.id,
        "email": "student01@example.com",
        "nickname": "학습자",
        "role": "STUDENT",
    }


def test_login_rejects_wrong_credentials_and_inactive_accounts(client, db, account):
    wrong_password = login(client, password="wrong")
    missing_account = login(client, email="missing@example.com")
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
            email="new-student@example.com", nickname="수강생", role="STUDENT", password=password
        )
    assert error.value.errors(include_input=False)[0]["loc"] == ("password",)
    assert password not in str(error.value)


def test_registration_hashes_valid_password_and_preserves_spaces(client, db, account):
    password = " New Example #42 "
    registration = AccountRegistration(
        email="  NEW-STUDENT@EXAMPLE.COM  ", nickname="새 수강생", role="STUDENT", password=password
    )
    user_id = register_account(db, registration)
    db.commit()

    saved_user = db.get(User, user_id)
    assert saved_user.email == "new-student@example.com"
    assert saved_user.password_hash.startswith("$argon2id$")
    assert password not in saved_user.password_hash
    assert login(client, email="new-student@example.com", password=password).status_code == 200
    assert login(client, email="new-student@example.com", password=password.strip()).status_code == 401


def test_registration_allows_duplicate_nicknames(db, account):
    registration = AccountRegistration(
        email="another@example.com",
        nickname=f"  {account.nickname}  ",
        role="STUDENT",
        password="Another password #42",
    )
    user_id = register_account(db, registration)
    db.commit()

    assert db.get(User, user_id).nickname == account.nickname


def test_registration_enforces_unique_normalized_email(db, account):
    registration = AccountRegistration(
        email="  STUDENT01@EXAMPLE.COM  ",
        nickname="다른 닉네임",
        role="STUDENT",
        password="Another password #42",
    )
    with pytest.raises(IntegrityError) as error:
        with db.begin_nested():
            register_account(db, registration)

    assert error.value.orig.sqlstate == "23505"


@pytest.mark.parametrize("nickname", ["", "   ", "가" * 51])
def test_registration_rejects_invalid_nicknames(nickname):
    with pytest.raises(ValidationError) as error:
        AccountRegistration(
            email="student01@example.com",
            nickname=nickname,
            role="STUDENT",
            password="Another password #42",
        )

    assert error.value.errors(include_input=False)[0]["loc"] == ("nickname",)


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


def test_block_reports_use_database_role_and_owner(
    client, db, account, rules, config_version
):
    event = HarnessEvent(
        rule_id=rules["PII-MASK"].id,
        config_version_id=config_version.id,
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
