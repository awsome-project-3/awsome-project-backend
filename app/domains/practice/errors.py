"""AI가 질문하기 오류 코드."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class PracticeErrorCode(ErrorCode):
    PRACTICE_INVALID_REQUEST = (422, "입력값을 확인하세요.")
    PRACTICE_CHAPTER_NOT_COMPLETED = (403, "완료한 단원의 문제만 풀 수 있습니다.")
    PRACTICE_NO_QUESTIONS = (404, "이 단원에는 아직 문제가 없습니다.")
    PRACTICE_SET_NOT_FOUND = (404, "문제 풀이를 찾을 수 없습니다.")
    PRACTICE_INVALID_ANSWER = (422, "이 문제 풀이에 없는 문제나 선택지입니다.")
    PRACTICE_ALREADY_ANSWERED = (409, "이미 답을 제출한 문제입니다.")
    PRACTICE_EXAM_IN_PROGRESS = (409, "모의시험 중에는 문제를 풀 수 없습니다.")
