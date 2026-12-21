"""Business rules for the auth domain."""

from dataclasses import dataclass

from pwdlib import PasswordHash
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.security import AccessToken, decode_access_token, issue_access_token
from app.domains.auth import repository
from app.domains.auth.errors import AuthErrorCode
from app.domains.auth.schemas import AccountRegistration, SignupRequest
from app.domains.auth.settings import AuthSecurity

password_hasher = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = password_hasher.hash("unused login fallback")


@dataclass(frozen=True)
class RegisteredAccount:
    id: int
    email: str
    nickname: str
    role: str


@dataclass(frozen=True)
class AuthenticatedAccount:
    id: int
    email: str
    nickname: str
    role: str
    token: AccessToken


def register_account(db: Session, registration: AccountRegistration) -> int:
    role_id = repository.get_role_id(db, registration.role)
    if role_id is None:
        raise ValueError(f"등록되지 않은 역할입니다. {registration.role}")

    user = repository.add_user(
        db,
        role_id=role_id,
        email=registration.email.lower(),
        nickname=registration.nickname,
        password_hash=password_hasher.hash(registration.password.get_secret_value()),
    )
    return user.id


def signup(
    db: Session, security: AuthSecurity, *, client_ip: str, request: SignupRequest
) -> RegisteredAccount:
    retry_after = security.store.signup_retry_after(client_ip)
    if retry_after:
        raise AppException(
            AuthErrorCode.AUTH_SIGNUP_RATE_LIMITED,
            headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
        )

    if repository.get_user_by_email(db, request.email) is not None:
        raise AppException(AuthErrorCode.AUTH_EMAIL_ALREADY_REGISTERED)

    registration = AccountRegistration(
        email=request.email,
        nickname=request.nickname,
        role=request.role,
        password=request.password,
    )
    try:
        user_id = register_account(db, registration)
        db.commit()
    except ValueError:
        # 역할 초기 데이터 누락. 서버 설정 문제
        db.rollback()
        raise AppException(AuthErrorCode.AUTH_UNAVAILABLE) from None
    except IntegrityError:
        # 동시 요청으로 같은 이메일이 먼저 저장된 경우
        db.rollback()
        raise AppException(AuthErrorCode.AUTH_EMAIL_ALREADY_REGISTERED) from None
    return RegisteredAccount(user_id, registration.email, registration.nickname, registration.role)


def login(
    db: Session, security: AuthSecurity, *, client_ip: str, email: str, password: str
) -> str:
    normalized_email = email.lower()
    retry_after = security.store.login_retry_after(client_ip, normalized_email)
    if retry_after:
        raise AppException(
            AuthErrorCode.AUTH_LOGIN_RATE_LIMITED,
            headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
        )

    user = repository.get_user_by_email(db, normalized_email)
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
    return AuthenticatedAccount(user.id, user.email, user.nickname, role, access_token)


def logout(account: AuthenticatedAccount, security: AuthSecurity) -> None:
    security.store.revoke(account.token.token_id, account.token.expires_at)
