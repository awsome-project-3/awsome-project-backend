"""비전 관제 오류 코드."""

from enum import unique

from app.core.exceptions import ErrorCode


@unique
class YoloErrorCode(ErrorCode):
    YOLO_UNKNOWN_MODEL_VERSION = (409, "등록되지 않은 자리 확인 모델 버전입니다. 시험 화면을 새로고침해 주세요.")
    YOLO_INVALID_REQUEST = (422, "요청 형식이 올바르지 않습니다.")
