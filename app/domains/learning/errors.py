"""학습 진도 오류 코드."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class LearningErrorCode(ErrorCode):
    LEARNING_COURSE_NOT_FOUND = (404, "강의를 찾을 수 없습니다.")
    LEARNING_SECTION_NOT_FOUND = (404, "섹션을 찾을 수 없습니다.")
    LEARNING_NOT_ENROLLED = (403, "수강 등록한 강의만 진도를 기록할 수 있습니다.")
    LEARNING_SECTION_LOCKED = (403, "이전 섹션을 모두 완료해야 학습할 수 있습니다.")
    LEARNING_ALREADY_ENROLLED = (409, "이미 수강 신청한 강의입니다.")
