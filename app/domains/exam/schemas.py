"""모의시험 API 요청·응답."""

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

CameraStatus = Literal["OK", "OFF", "PERMISSION_DENIED", "ERROR"]
SeatState = Literal["SEATED", "AWAY", "UNKNOWN"]


class CameraCheckIn(BaseModel):
    camera_status: CameraStatus = Field(
        description=(
            "응시자 PC의 카메라 상태. OK: 카메라 입력과 추론 정상, OFF: 카메라 꺼짐, "
            "PERMISSION_DENIED: 브라우저 카메라 권한 거부, ERROR: 입력 실패 등 그 밖의 오류"
        )
    )
    seat_state: SeatState = Field(
        description="자리 확인 결과. SEATED: 좌석 영역에 사람 있음, AWAY: 없음, UNKNOWN: 확인 불가"
    )
    model_version: str = Field(
        min_length=1, max_length=100, description="자리 확인에 쓴 모델 버전 이름(vision_model_versions.name)",
        examples=["yolo-int8-v1"],
    )
    checked_at: AwareDatetime = Field(description="응시자 PC에서 자리 확인을 마친 시각(시간대 포함)")


class ExamSessionStartIn(BaseModel):
    camera_check: CameraCheckIn = Field(description="시험 시작 직전에 응시자 PC에서 수행한 카메라·자리 확인 결과")


class ExamSessionOut(BaseModel):
    session_id: str = Field(description="응시 세션 ID(exam_session_id, UUID)")
    exam_id: int = Field(description="시험 ID")
    status: Literal["IN_PROGRESS"] = Field(description="응시 상태")
    started_at: datetime = Field(description="응시 시작 시각")
    expires_at: datetime = Field(description="응시 종료 시각. 제한 시간은 이 값으로 판단")
    time_limit_min: int = Field(description="제한 시간(분)")
