"""Business rules for the auth domain."""

from dataclasses import dataclass

from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.core.security import get_access_token_subject, issue_access_token
from app.domains.auth import repository
from app.domains.auth.schemas import AccountRegistration

password_hasher = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = password_hasher.hash("unused login fallback")


@dataclass(frozen=True)
class AuthenticatedAccount:
    id: int
    login_id: str
    display_name: str
    role: str


def register_account(db: Session, registration: AccountRegistration) -> int:
    role_id = repository.get_role_id(db, registration.role)
    if role_id is None:
        raise ValueError(f"등록되지 않은 역할입니다. {registration.role}")

    user = repository.add_user(
        db,
        role_id=role_id,
        login_id=registration.login_id.lower(),
        display_name=registration.display_name,
        password_hash=password_hasher.hash(registration.password.get_secret_value()),
    )
    return user.id


def login(db: Session, login_id: str, password: str) -> str | None:
    user = repository.get_user_by_login_id(db, login_id.lower())
    password_hash = user.password_hash if user else _DUMMY_PASSWORD_HASH
    verified = password_hasher.verify(password, password_hash)
    if not verified or user is None or user.status != "ACTIVE":
        return None
    return issue_access_token(user.id)


def authenticate(db: Session, token: str) -> AuthenticatedAccount | None:
    user_id = get_access_token_subject(token)
    if user_id is None:
        return None
    account = repository.get_active_user_with_role(db, user_id)
    if account is None:
        return None
    user, role = account
    return AuthenticatedAccount(user.id, user.login_id, user.display_name, role)
