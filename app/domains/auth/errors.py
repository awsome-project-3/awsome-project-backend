"""Authentication error codes and user-facing messages."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class AuthErrorCode(ErrorCode):
    AUTH_FAILED = (401, "이메일 또는 비밀번호를 확인하세요.")
    AUTH_REQUIRED = (401, "로그인이 필요합니다.")
    AUTH_STUDENT_REQUIRED = (403, "수강생만 이용할 수 있습니다.")
    AUTH_HTTPS_REQUIRED = (400, "HTTPS 연결이 필요합니다.")
    AUTH_INVALID_REQUEST = (422, "요청 형식을 확인하세요.")
    AUTH_LOGIN_RATE_LIMITED = (429, "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.")
    AUTH_UNAVAILABLE = (503, "현재 인증 서비스를 이용할 수 없습니다.")
