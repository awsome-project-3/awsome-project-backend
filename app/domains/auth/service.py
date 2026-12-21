"""Business rules for the auth domain."""

from dataclasses import dataclass

from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.security import AccessToken, decode_access_token, issue_access_token
from app.domains.auth import repository
from app.domains.auth.errors import AuthErrorCode
from app.domains.auth.schemas import AccountRegistration
from app.domains.auth.settings import AuthSecurity

password_hasher = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = password_hasher.hash("unused login fallback")


@dataclass(frozen=True)
class AuthenticatedAccount:
    id: int
    login_id: str
    display_name: str
    role: str
    token: AccessToken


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


def login(
    db: Session, security: AuthSecurity, *, client_ip: str, login_id: str, password: str
) -> str:
    normalized_id = login_id.lower()
    retry_after = security.store.login_retry_after(client_ip, normalized_id)
    if retry_after:
        raise AppException(
            AuthErrorCode.AUTH_LOGIN_RATE_LIMITED,
            headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
        )

    user = repository.get_user_by_login_id(db, normalized_id)
    password_hash = user.password_hash if user else _DUMMY_PASSWORD_HASH
    verified = password_hasher.verify(password, password_hash)
    if not verified or user is None or user.status != "ACTIVE":
        raise AppException(
            AuthErrorCode.AUTH_FAILED, headers={"WWW-Authenticate": "Bearer"}
        )
    return issue_access_token(user.id, security.signing_key)


def authenticate(
    db: Session, token: str, security: AuthSecurity
) -> AuthenticatedAccount | None:
    access_token = decode_access_token(token, security.signing_key)
    if access_token is None or security.store.is_revoked(access_token.token_id):
        return None
    account = repository.get_active_user_with_role(db, access_token.user_id)
    if account is None:
        return None
    user, role = account
    return AuthenticatedAccount(user.id, user.login_id, user.display_name, role, access_token)


def logout(account: AuthenticatedAccount, security: AuthSecurity) -> None:
    security.store.revoke(account.token.token_id, account.token.expires_at)
