from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domains.auth import settings
from app.domains.auth.security_store import SecurityStoreUnavailable
from app.domains.auth.service import AuthenticatedAccount, authenticate

bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT")


def auth_unavailable() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, "현재 인증 서비스를 이용할 수 없습니다."
    )


def get_auth_security(request: Request) -> settings.AuthSecurity:
    try:
        require_https = settings.https_required()
        if require_https and request.url.scheme != "https":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "HTTPS 연결이 필요합니다.")
        return settings.load_auth_security(require_shared_store=require_https)
    except settings.AuthConfigurationError:
        raise auth_unavailable() from None


def _bearer_token(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
) -> str:
    if credentials is not None:
        return credentials.credentials
    raise _authentication_required()


def _authentication_required() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "로그인이 필요합니다.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_authenticated_account(
    token: Annotated[str, Depends(_bearer_token)],
    security: Annotated[settings.AuthSecurity, Depends(get_auth_security)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedAccount:
    try:
        account = authenticate(db, token, security)
    except SecurityStoreUnavailable:
        raise auth_unavailable() from None
    if account is None:
        raise _authentication_required()
    return account


@dataclass(frozen=True)
class CurrentUser:
    id: int
    role: str


def get_current_user(
    account: Annotated[AuthenticatedAccount, Depends(get_authenticated_account)],
) -> CurrentUser:
    return CurrentUser(id=account.id, role=account.role)


def require_student(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> CurrentUser:
    if user.role != "STUDENT":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "수강생만 이용할 수 있습니다.")
    return user
