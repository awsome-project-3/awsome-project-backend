"""학습하기 본문 조회 오류 코드."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class ContentErrorCode(ErrorCode):
    CONTENT_COURSE_NOT_FOUND = (404, "강의를 찾을 수 없습니다.")
    CONTENT_SECTION_NOT_FOUND = (404, "섹션을 찾을 수 없습니다.")
    CONTENT_NOT_READY = (404, "이 섹션의 본문이 아직 준비되지 않았습니다.")
    CONTENT_NOT_ENROLLED = (403, "수강 등록한 강의만 볼 수 있습니다.")
    CONTENT_SECTION_LOCKED = (403, "이전 섹션을 모두 완료해야 볼 수 있습니다.")
    CONTENT_UNAVAILABLE = (500, "학습 자료를 불러올 수 없습니다.")
