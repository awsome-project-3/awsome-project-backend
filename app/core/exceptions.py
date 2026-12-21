"""Shared application errors and HTTP response handling."""

from collections.abc import Awaitable, Callable
from enum import Enum

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute


class ErrorCode(Enum):
    """Base for each domain's error codes."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        self.message = message


class AppException(Exception):
    def __init__(
        self,
        error: ErrorCode,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(error.message)
        self.error = error
        self.headers = headers


async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.error.status_code,
        content={"code": exc.error.name, "message": exc.error.message},
        headers=exc.headers,
    )


def validation_route(error: ErrorCode) -> type[APIRoute]:
    """입력 검증 오류를 도메인 오류 코드로 바꾸는 route_class. 입력값은 응답에서 제외."""

    class ValidationRoute(APIRoute):
        def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
            handler = super().get_route_handler()

            async def handle(request: Request) -> Response:
                try:
                    return await handler(request)
                except RequestValidationError as exc:
                    detail = [
                        {key: item[key] for key in ("type", "loc", "msg")}
                        for item in exc.errors()
                    ]
                    return JSONResponse(
                        status_code=error.status_code,
                        content={
                            "code": error.name,
                            "message": error.message,
                            "detail": detail,
                        },
                    )

            return handle

    return ValidationRoute
