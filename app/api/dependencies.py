from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domains.auth.service import AuthenticatedAccount, authenticate

bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT")


def get_authenticated_account(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedAccount:
    if credentials is not None:
        account = authenticate(db, credentials.credentials)
        if account is not None:
            return account
    raise HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "로그인이 필요합니다.",
        headers={"WWW-Authenticate": "Bearer"},
    )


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
