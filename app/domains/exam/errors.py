"""모의시험 오류 코드."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class ExamErrorCode(ErrorCode):
    EXAM_NOT_FOUND = (404, "시험을 찾을 수 없습니다.")
    EXAM_NOT_ENROLLED = (403, "수강 등록한 강의의 시험만 응시할 수 있습니다.")
    EXAM_COURSE_NOT_COMPLETED = (403, "강의를 모두 수강해야 모의시험을 볼 수 있습니다.")
    EXAM_CAMERA_REQUIRED = (409, "카메라를 켜고 자리 확인을 마쳐야 시험을 시작할 수 있습니다.")
    EXAM_CAMERA_CHECK_EXPIRED = (409, "자리 확인 결과가 오래되었습니다. 카메라 확인을 다시 진행해 주세요.")
    EXAM_UNKNOWN_MODEL_VERSION = (409, "등록되지 않은 자리 확인 모델 버전입니다. 시험 화면을 새로고침해 주세요.")
    EXAM_SESSION_IN_PROGRESS = (409, "이미 응시 중인 시험이 있습니다.")
    EXAM_INVALID_REQUEST = (422, "요청 형식이 올바르지 않습니다.")
    EXAM_SESSION_NOT_FOUND = (404, "응시 기록을 찾을 수 없습니다.")
    EXAM_SESSION_CLOSED = (409, "이미 종료된 시험입니다.")
    EXAM_INVALID_ANSWER = (422, "시험에 없는 문항이거나 문항에 없는 선택지입니다.")
    EXAM_RESULT_NOT_READY = (409, "시험을 제출하거나 시간이 끝난 뒤에 결과를 볼 수 있습니다.")
    EXAM_ANSWER_STORE_UNAVAILABLE = (503, "답안 저장소에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.")
