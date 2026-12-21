"""HTTP endpoints for the auth domain."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_authenticated_account
from app.core.security import ACCESS_TOKEN_SECONDS
from app.db.session import get_db
from app.domains.auth import service
from app.domains.auth.schemas import CurrentAccountResponse, LoginRequest, LoginResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", responses={401: {"description": "로그인 실패"}})
def login(
    payload: LoginRequest, response: Response, db: Annotated[Session, Depends(get_db)]
) -> LoginResponse:
    password = payload.password.get_secret_value()
    if not 1 <= len(password) <= 1024:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "비밀번호는 1~1024자여야 합니다."
        )

    token = service.login(db, payload.login_id.lower(), password)
    if token is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "아이디 또는 비밀번호를 확인하세요.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    response.headers["Cache-Control"] = "no-store"
    return LoginResponse(access_token=token, expires_in=ACCESS_TOKEN_SECONDS)


@router.get("/me", responses={401: {"description": "인증 실패"}})
def get_me(
    account: Annotated[service.AuthenticatedAccount, Depends(get_authenticated_account)],
    response: Response,
) -> CurrentAccountResponse:
    response.headers["Cache-Control"] = "no-store"
    return CurrentAccountResponse(
        id=account.id,
        login_id=account.login_id,
        display_name=account.display_name,
        role=account.role,
    )
