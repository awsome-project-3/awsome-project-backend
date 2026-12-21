"""Authentication error codes and user-facing messages."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class AuthErrorCode(ErrorCode):
    AUTH_FAILED = (401, "이메일 또는 비밀번호를 확인하세요.")
    AUTH_REQUIRED = (401, "로그인이 필요합니다.")
    AUTH_STUDENT_REQUIRED = (403, "수강생만 이용할 수 있습니다.")
    AUTH_INSTRUCTOR_REQUIRED = (403, "강사 계정만 이용할 수 있습니다.")
    AUTH_ADMIN_REQUIRED = (403, "관리자 계정만 이용할 수 있습니다.")
    AUTH_HTTPS_REQUIRED = (
        400,
        "HTTP 주소로 요청했습니다. 운영 환경에서는 https:// 주소로 다시 요청해 주세요.",
    )
    AUTH_INVALID_REQUEST = (422, "요청 형식을 확인하세요.")
    AUTH_EMAIL_ALREADY_REGISTERED = (409, "이미 가입된 이메일입니다.")
    AUTH_SIGNUP_RATE_LIMITED = (429, "회원가입 요청이 너무 많습니다. 잠시 후 다시 시도하세요.")
    AUTH_LOGIN_RATE_LIMITED = (429, "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.")
    AUTH_UNAVAILABLE = (503, "현재 인증 서비스를 이용할 수 없습니다.")
