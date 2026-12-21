"""Harness error codes and user-facing messages."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class HarnessErrorCode(ErrorCode):
    HARNESS_INVALID_REQUEST = (422, "요청 형식을 확인하세요.")
    HARNESS_EVENT_NOT_FOUND = (404, "차단 이벤트를 찾을 수 없습니다.")
    HARNESS_EVENT_FORBIDDEN = (403, "본인의 차단 건만 신고할 수 있습니다.")
    HARNESS_ALREADY_REPORTED = (409, "이미 신고한 차단 건입니다.")
    HARNESS_REPORT_NOT_FOUND = (404, "신고를 찾을 수 없습니다.")
    HARNESS_REPORT_FORBIDDEN = (403, "본인의 신고만 조회할 수 있습니다.")
