"""Shared application errors and HTTP response handling."""

from enum import Enum

from fastapi import Request
from fastapi.responses import JSONResponse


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
