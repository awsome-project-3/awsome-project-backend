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
    HARNESS_REVIEW_FORBIDDEN = (403, "담당 강의의 신고만 검토할 수 있습니다.")
    HARNESS_ALREADY_DECIDED = (409, "이미 결정한 신고입니다.")
    HARNESS_REGENERATION_FAILED = (
        503,
        "답변을 다시 만들지 못해 결정을 저장하지 않았습니다. 잠시 후 다시 시도해 주세요.",
    )
    HARNESS_RULE_NOT_FOUND = (404, "하네스 규칙을 찾을 수 없습니다.")
    HARNESS_RULE_CODE_EXISTS = (409, "이미 있는 규칙 코드입니다.")
    HARNESS_RULE_INVALID_THRESHOLD = (422, "이 규칙에 사용할 수 없는 기준값입니다.")
