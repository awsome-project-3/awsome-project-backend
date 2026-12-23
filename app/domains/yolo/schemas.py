"""비전 관제 API 요청·응답."""

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

SeatState = Literal["SEATED", "AWAY", "UNKNOWN"]
# 응시 PC가 보내는 장치 상태
ReportedHealth = Literal["OK", "CAMERA_ERROR", "INFERENCE_ERROR"]
# 서버 판정까지 포함한 상태. DISCONNECTED·INFERENCE_DOWN은 서버만 정한다
Health = Literal["OK", "CAMERA_ERROR", "INFERENCE_ERROR", "INFERENCE_DOWN", "DISCONNECTED"]
# 상태 이벤트의 health. 세션이 닫히면 종료 사유(SUBMITTED: 제출 완료, TIMED_OUT: 시간 종료)로 한 번 남긴다
EventHealth = Literal[
    "OK", "CAMERA_ERROR", "INFERENCE_ERROR", "INFERENCE_DOWN", "DISCONNECTED", "SUBMITTED", "TIMED_OUT"
]
# 관제 화면 표시 상태. 응시 중 파랑, 자리 비움 빨강, 나머지 회색(사유 표시)
DisplayState = Literal["IN_EXAM", "AWAY", "CAMERA_ERROR", "INFERENCE_DOWN", "DISCONNECTED"]

_SEAT_DESC = "자리 확인 결과. SEATED: 좌석에 사람 있음, AWAY: 없음, UNKNOWN: 확인 불가(장치 이상)"
_HEALTH_DESC = "장치 상태. OK: 정상, CAMERA_ERROR: 카메라 입력 실패, INFERENCE_ERROR: 모델 추론 실패"


class HeartbeatIn(BaseModel):
    seat_state: SeatState = Field(description=_SEAT_DESC + ". health가 OK가 아니면 UNKNOWN으로 저장")
    health: ReportedHealth = Field(description=_HEALTH_DESC)
    model_version: str = Field(
        min_length=1, max_length=100, description="모델 버전 이름(vision_model_versions.name)",
        examples=["yolov8n-int8-v1"],
    )
    fps: float | None = Field(default=None, ge=0, le=1000, description="최근 추론 처리 속도(장/초)")
    confidence: float | None = Field(default=None, ge=0, le=1, description="최근 추론의 person 최고 점수")
    last_inference_at: AwareDatetime | None = Field(
        default=None, description="응시 PC에서 마지막으로 추론을 마친 시각. 아직 없으면 null"
    )
    sent_at: AwareDatetime = Field(description="응시 PC에서 보낸 시각. 응시 PC와 서버의 시계 차이 보정에 쓴다")


class StateEventIn(BaseModel):
    seat_state: SeatState = Field(description=_SEAT_DESC)
    health: ReportedHealth = Field(description=_HEALTH_DESC)
    occurred_at: AwareDatetime = Field(description="응시 PC에서 상태가 바뀐 시각")
    sent_at: AwareDatetime = Field(description="응시 PC에서 보낸 시각. 시계 차이 보정에 쓴다")


class LiveSessionOut(BaseModel):
    session_id: str = Field(description="응시 세션 ID")
    user_id: int = Field(description="응시자 사용자 ID")
    student_name: str = Field(description="응시자 닉네임")
    student_email: str = Field(description="응시자 이메일")
    exam_id: int = Field(description="시험 ID")
    exam_title: str = Field(description="시험 이름")
    started_at: datetime = Field(description="응시 시작 시각")
    expires_at: datetime = Field(description="응시 종료 예정 시각")
    display_state: DisplayState = Field(
        description=(
            "표시 상태. IN_EXAM(응시 중, 파랑), AWAY(사람이 10초 이어서 검출되지 않음, 빨강), "
            "CAMERA_ERROR(카메라 오류, 회색), INFERENCE_DOWN(추론 시각 15초 넘게 갱신 없음, 회색), "
            "DISCONNECTED(30초 수신 없음, 회색)"
        )
    )
    seat_state: SeatState = Field(description="응시 PC가 마지막으로 보낸 자리 확인 결과")
    health: Health = Field(
        description=(
            "서버 판정 장치 상태. DISCONNECTED: 30초 동안 수신 없음, INFERENCE_DOWN: 추론 시각이 15초 넘게 갱신 안 됨"
        )
    )
    away_seconds: int | None = Field(
        description="자리 비움이 이어진 시간(초). 추론 정상이고 AWAY 보고 중일 때만 값이 있음(10초 미만 포함)"
    )
    last_heartbeat_at: datetime | None = Field(description="마지막 수신 시각(서버 기준)")
    last_inference_at: datetime | None = Field(description="마지막 추론 시각(서버 시계로 보정)")
    model_version: str | None = Field(description="모델 버전 이름")
    fps: float | None = Field(description="최근 추론 FPS")
    confidence: float | None = Field(description="최근 person 최고 점수")


class BoardSummaryOut(BaseModel):
    total: int = Field(description="진행 중 세션 수")
    in_exam: int = Field(description="응시 중(IN_EXAM) 수")
    away: int = Field(description="자리 비움(AWAY) 수")
    camera_error: int = Field(description="카메라 오류(CAMERA_ERROR) 수")
    inference_down: int = Field(description="추론 장애(INFERENCE_DOWN) 수")
    disconnected: int = Field(description="연결 끊김(DISCONNECTED) 수")


class CourseBoardOut(BaseModel):
    course_id: int = Field(description="강의(과목) ID")
    course_title: str = Field(description="강의(과목) 이름")
    summary: BoardSummaryOut = Field(description="이 과목의 표시 상태별 세션 수(자리 비움 집계 포함)")
    sessions: list[LiveSessionOut] = Field(description="진행 중 응시 세션(응시자 닉네임 순)")


class ThresholdsOut(BaseModel):
    disconnect_seconds: int = Field(description="이 시간 동안 수신이 없으면 DISCONNECTED")
    inference_down_seconds: int = Field(description="추론 시각이 이 시간 넘게 갱신되지 않으면 INFERENCE_DOWN")
    away_alert_seconds: int = Field(description="자리 비움이 이 시간 이어지면 AWAY(빨강)")


class YoloBoardOut(BaseModel):
    server_time: datetime = Field(description="판정 기준 서버 시각")
    thresholds: ThresholdsOut = Field(description="판정 기준")
    summary: BoardSummaryOut = Field(description="표시 상태별 세션 수")
    courses: list[CourseBoardOut] = Field(description="과목별 상태판. 진행 중 세션이 있는 과목만")


class YoloEventOut(BaseModel):
    event_id: int = Field(description="이벤트 ID")
    session_id: str = Field(description="응시 세션 ID")
    session_status: str = Field(description="세션 상태(IN_PROGRESS, SUBMITTED, TIMED_OUT)")
    student_name: str = Field(description="응시자 닉네임")
    course_title: str = Field(description="강의(과목) 이름")
    exam_title: str = Field(description="시험 이름")
    seat_state: SeatState = Field(description="바뀐 자리 확인 결과")
    health: EventHealth = Field(
        description="바뀐 장치 상태. 세션 종료 이벤트면 종료 사유(SUBMITTED: 제출 완료, TIMED_OUT: 시간 종료)"
    )
    occurred_at: datetime = Field(description="상태가 바뀐 시각(서버 시계로 보정)")
    received_at: datetime = Field(description="서버가 기록한 시각")


class YoloEventListOut(BaseModel):
    events: list[YoloEventOut] = Field(description="상태 이벤트(최근 순). 종료된 세션의 이력도 포함")
