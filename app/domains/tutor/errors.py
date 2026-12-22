"""Tutor error codes and user-facing messages."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class TutorErrorCode(ErrorCode):
    TUTOR_INVALID_REQUEST = (422, "요청 형식을 확인하세요.")
    TUTOR_NOT_ENROLLED = (403, "수강 중인 강의가 아닙니다.")
    TUTOR_CONVERSATION_NOT_FOUND = (404, "대화를 찾을 수 없습니다.")
    TUTOR_CONVERSATION_FORBIDDEN = (403, "본인의 대화만 이용할 수 있습니다.")
    TUTOR_INVALID_SCOPE = (400, "선택한 단원에서 검색할 수 없습니다.")
    TUTOR_SECTION_LOCKED = (403, "아직 열리지 않은 섹션입니다. 이전 섹션을 먼저 완료해 주세요.")
    TUTOR_UNAVAILABLE = (503, "답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요.")
