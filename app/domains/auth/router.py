"""HTTP endpoints for the auth domain."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import auth_unavailable, get_auth_security, get_authenticated_account
from app.core.exceptions import validation_route
from app.core.security import ACCESS_TOKEN_SECONDS
from app.db.session import get_db
from app.domains.auth import service
from app.domains.auth.errors import AuthErrorCode
from app.domains.auth.schemas import (
    CurrentAccountResponse,
    LoginRequest,
    LoginResponse,
    SignupRequest,
    SignupResponse,
)
from app.domains.auth.security_store import SecurityStoreUnavailable
from app.domains.auth.settings import AuthSecurity


router = APIRouter(
    prefix="/auth",
    tags=["인증"],
    route_class=validation_route(AuthErrorCode.AUTH_INVALID_REQUEST),
)


def _error_response(error: AuthErrorCode) -> dict[str, object]:
    return {
        "description": f"{error.name} · {error.message}",
        "content": {
            "application/json": {
                "example": {"code": error.name, "message": error.message},
            },
        },
    }


_AUTH_ENVIRONMENT_ERRORS = {
    400: _error_response(AuthErrorCode.AUTH_HTTPS_REQUIRED),
    503: _error_response(AuthErrorCode.AUTH_UNAVAILABLE),
}


@router.post(
    "/login",
    summary="이메일 로그인",
    description="이메일과 비밀번호를 확인하고 15분 동안 사용할 액세스 토큰 발급.",
    responses={
        **_AUTH_ENVIRONMENT_ERRORS,
        401: _error_response(AuthErrorCode.AUTH_FAILED),
        422: _error_response(AuthErrorCode.AUTH_INVALID_REQUEST),
        429: {
            **_error_response(AuthErrorCode.AUTH_LOGIN_RATE_LIMITED),
            "headers": {
                "Retry-After": {
                    "description": "다시 로그인 요청을 보낼 수 있을 때까지 남은 시간(초)",
                    "schema": {"type": "integer"},
                },
            },
        },
    },
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
) -> LoginResponse:
    security = get_auth_security(request)
    client_ip = request.client.host if request.client else "unknown"
    try:
        token = service.login(
            db,
            security,
            client_ip=client_ip,
            email=payload.email,
            password=payload.password.get_secret_value(),
        )
    except SecurityStoreUnavailable:
        raise auth_unavailable() from None

    response.headers["Cache-Control"] = "no-store"
    return LoginResponse(access_token=token, expires_in=ACCESS_TOKEN_SECONDS)


@router.post(
    "/signup",
    summary="회원가입",
    description="이메일·닉네임·역할·비밀번호로 계정 생성. 역할은 STUDENT 또는 INSTRUCTOR, ADMIN 선택 불가. 가입 즉시 활성. 가입 후 로그인 API로 토큰 발급.",
    status_code=status.HTTP_201_CREATED,
    responses={
        **_AUTH_ENVIRONMENT_ERRORS,
        409: _error_response(AuthErrorCode.AUTH_EMAIL_ALREADY_REGISTERED),
        422: _error_response(AuthErrorCode.AUTH_INVALID_REQUEST),
        429: {
            **_error_response(AuthErrorCode.AUTH_SIGNUP_RATE_LIMITED),
            "headers": {
                "Retry-After": {
                    "description": "다시 회원가입 요청을 보낼 수 있을 때까지 남은 시간(초)",
                    "schema": {"type": "integer"},
                },
            },
        },
    },
)
def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
) -> SignupResponse:
    security = get_auth_security(request)
    client_ip = request.client.host if request.client else "unknown"
    try:
        account = service.signup(db, security, client_ip=client_ip, request=payload)
    except SecurityStoreUnavailable:
        raise auth_unavailable() from None

    response.headers["Cache-Control"] = "no-store"
    return SignupResponse(
        id=account.id, email=account.email, nickname=account.nickname, role=account.role
    )


_PROTECTED_AUTH_ERRORS = {
    **_AUTH_ENVIRONMENT_ERRORS,
    401: _error_response(AuthErrorCode.AUTH_REQUIRED),
}

# 상위 /api 보호 라우터에 등록. 로그인 검사는 상위 라우터에서 실행
protected_router = APIRouter(
    prefix="/auth",
    tags=["인증"],
    responses=_PROTECTED_AUTH_ERRORS,
    route_class=validation_route(AuthErrorCode.AUTH_INVALID_REQUEST),
)


@protected_router.get(
    "/me",
    summary="내 정보 조회",
    description="로그인한 사용자의 이메일, 닉네임과 현재 역할 조회.",
)
def get_me(
    account: Annotated[service.AuthenticatedAccount, Depends(get_authenticated_account)],
    response: Response,
) -> CurrentAccountResponse:
    response.headers["Cache-Control"] = "no-store"
    return CurrentAccountResponse(
        id=account.id,
        email=account.email,
        nickname=account.nickname,
        role=account.role,
    )


@protected_router.post(
    "/logout",
    summary="로그아웃",
    description="현재 요청의 액세스 토큰 폐기. 성공 응답 후 클라이언트에서 토큰 삭제.",
    status_code=status.HTTP_204_NO_CONTENT,
)
def logout(
    account: Annotated[service.AuthenticatedAccount, Depends(get_authenticated_account)],
    security: Annotated[AuthSecurity, Depends(get_auth_security)],
) -> Response:
    try:
        service.logout(account, security)
    except SecurityStoreUnavailable:
        raise auth_unavailable() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
