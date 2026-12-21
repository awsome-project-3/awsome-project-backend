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


def error_responses(*errors: ErrorCode) -> dict[int | str, dict[str, object]]:
    """Swagger `responses` 값. 같은 HTTP 상태의 오류는 예시 여러 개로 묶는다."""
    by_status: dict[int, list[ErrorCode]] = {}
    for error in errors:
        by_status.setdefault(error.status_code, []).append(error)
    return {
        status: {
            "description": " / ".join(f"{e.name} · {e.message}" for e in group),
            "content": {
                "application/json": {
                    "examples": {
                        e.name: {"summary": e.message, "value": {"code": e.name, "message": e.message}}
                        for e in group
                    },
                },
            },
        }
        for status, group in by_status.items()
    }
