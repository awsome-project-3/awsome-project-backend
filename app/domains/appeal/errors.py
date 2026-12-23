"""이의신청 오류 코드."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class AppealErrorCode(ErrorCode):
    APPEAL_INVALID_REQUEST = (422, "입력값을 확인하세요.")
    APPEAL_INVALID_CORRECTION = (422, "현재 정답이 아닌 선택지를 정정할 정답으로 고르세요.")
    APPEAL_INVALID_EXPLANATIONS = (422, "모든 선택지의 해설을 입력하세요.")
    APPEAL_ANSWER_NOT_FOUND = (404, "제출한 답을 찾을 수 없습니다.")
    APPEAL_NOT_FOUND = (404, "이의신청을 찾을 수 없습니다.")
    APPEAL_ALREADY_EXISTS = (409, "이미 이의신청한 문제입니다.")
    APPEAL_ALREADY_DECIDED = (409, "이미 결정한 이의신청입니다.")
    APPEAL_NOT_WAITING_FIX = (409, "문항 정정을 기다리는 이의신청이 아닙니다.")
