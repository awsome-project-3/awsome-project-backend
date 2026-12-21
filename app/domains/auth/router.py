"""HTTP endpoints for the auth domain."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.api.dependencies import auth_unavailable, get_auth_security, get_authenticated_account
from app.core.security import ACCESS_TOKEN_SECONDS
from app.db.session import get_db
from app.domains.auth import service
from app.domains.auth.schemas import CurrentAccountResponse, LoginRequest, LoginResponse
from app.domains.auth.security_store import SecurityStoreUnavailable
from app.domains.auth.settings import AuthSecurity


class AuthRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as error:
                # Missing fields can cause the validation error to contain the whole body.
                detail = [
                    {key: item[key] for key in ("type", "loc", "msg")}
                    for item in error.errors()
                ]
                return JSONResponse(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    content={"detail": detail},
                )

        return handle


router = APIRouter(prefix="/auth", tags=["auth"], route_class=AuthRoute)


@router.post(
    "/login",
    responses={
        400: {"description": "운영 환경에서 HTTPS 필요"},
        401: {"description": "로그인 실패"},
        429: {"description": "로그인 시도 한도 초과"},
        503: {"description": "인증 서비스 사용 불가"},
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
            login_id=payload.login_id,
            password=payload.password.get_secret_value(),
        )
    except service.LoginThrottled as error:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.",
            headers={"Retry-After": str(error.retry_after), "Cache-Control": "no-store"},
        ) from None
    except SecurityStoreUnavailable:
        raise auth_unavailable() from None

    if token is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "아이디 또는 비밀번호를 확인하세요.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    response.headers["Cache-Control"] = "no-store"
    return LoginResponse(access_token=token, expires_in=ACCESS_TOKEN_SECONDS)


_PROTECTED_AUTH_ERRORS = {
    400: {"description": "운영 환경에서 HTTPS 필요"},
    401: {"description": "인증 실패"},
    503: {"description": "인증 서비스 사용 불가"},
}


@router.get("/me", responses=_PROTECTED_AUTH_ERRORS)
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


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, responses=_PROTECTED_AUTH_ERRORS)
def logout(
    account: Annotated[service.AuthenticatedAccount, Depends(get_authenticated_account)],
    security: Annotated[AuthSecurity, Depends(get_auth_security)],
) -> Response:
    try:
        service.logout(account, security)
    except SecurityStoreUnavailable:
        raise auth_unavailable() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
