"""모의시험 API 요청·응답."""

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

CameraStatus = Literal["OK", "OFF", "PERMISSION_DENIED", "ERROR"]
SeatState = Literal["SEATED", "AWAY", "UNKNOWN"]
SessionStatus = Literal["IN_PROGRESS", "SUBMITTED", "TIMED_OUT"]
ClosedStatus = Literal["SUBMITTED", "TIMED_OUT"]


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
        examples=["yolov8n-int8-v1"],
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


class LastResultOut(BaseModel):
    session_id: str = Field(description="응시 세션 ID")
    status: ClosedStatus = Field(description="SUBMITTED: 제출, TIMED_OUT: 시간 종료")
    score: int = Field(description="정답률(0~100, 채점 문항 기준)")
    passed: bool = Field(description="합격 여부(채점 문항 72% 이상)")
    ended_at: datetime = Field(description="종료 시각")


class ExamListItemOut(BaseModel):
    exam_id: int = Field(description="시험 ID")
    course_id: int = Field(description="강의 ID")
    course_title: str = Field(description="강의 이름")
    title: str = Field(description="시험 이름")
    question_count: int = Field(description="문항 수")
    time_limit_min: int = Field(description="제한 시간(분)")
    course_completed: bool = Field(
        description="강의를 모두 수강했는지. false면 응시 시작 불가(403 EXAM_COURSE_NOT_COMPLETED)"
    )
    in_progress_session_id: str | None = Field(description="진행 중인 응시 세션 ID. 없으면 null")
    best_score: int | None = Field(description="끝난 응시 중 최고 점수(0~100). 끝난 응시가 없으면 null")
    last_result: LastResultOut | None = Field(description="가장 최근에 끝난 응시 결과. 없으면 null")


class ExamListOut(BaseModel):
    exams: list[ExamListItemOut] = Field(description="수강 등록한 강의의 공개 시험")


class ExamOptionOut(BaseModel):
    option_id: int = Field(description="선택지 ID")
    label: str = Field(description="선택지 라벨", examples=["A"])
    body: str = Field(description="선택지 내용")


class ExamQuestionOut(BaseModel):
    question_id: int = Field(description="문항 ID")
    question_no: int = Field(description="문항 번호(1부터)")
    stem: str = Field(description="지문")
    select_count: int = Field(description="골라야 하는 선택지 수. 1이면 단일 선택, 2 이상이면 복수 선택")
    options: list[ExamOptionOut] = Field(description="선택지. 정답 여부는 응시 중 제외")


class SavedAnswerOut(BaseModel):
    question_id: int = Field(description="문항 ID")
    option_ids: list[int] = Field(description="고른 선택지 ID 목록")


class ExamSessionDetailOut(BaseModel):
    session_id: str = Field(description="응시 세션 ID")
    exam_id: int = Field(description="시험 ID")
    exam_title: str = Field(description="시험 이름")
    status: SessionStatus = Field(description="응시 상태. 종료된 세션이면 문항과 답안은 빈 목록")
    started_at: datetime = Field(description="응시 시작 시각")
    expires_at: datetime = Field(description="응시 종료 시각")
    server_time: datetime = Field(description="응답 시점의 서버 시각. 남은 시간 계산 기준")
    remaining_seconds: int = Field(description="남은 시간(초). 종료된 세션이면 0")
    questions: list[ExamQuestionOut] = Field(description="문항(문항 번호 순). 정답·해설·채점 여부 제외")
    answers: list[SavedAnswerOut] = Field(description="저장된 답안(Redis). 새로고침 시 복원용")


class AnswerSaveIn(BaseModel):
    question_id: int = Field(description="문항 ID")
    option_ids: list[int] = Field(
        max_length=10, description="고른 선택지 ID 목록. 빈 목록이면 답을 지워 미응답으로 돌린다"
    )


class AnswerSaveOut(BaseModel):
    question_id: int = Field(description="문항 ID")
    option_ids: list[int] = Field(description="저장된 선택지 ID 목록")
    answered_count: int = Field(description="답을 고른 문항 수")


class ExamResultSummaryOut(BaseModel):
    session_id: str = Field(description="응시 세션 ID")
    exam_id: int = Field(description="시험 ID")
    status: ClosedStatus = Field(description="SUBMITTED: 제출, TIMED_OUT: 시간 종료")
    started_at: datetime = Field(description="응시 시작 시각")
    ended_at: datetime = Field(description="종료 시각")
    score: int = Field(description="정답률(0~100 정수, 반올림). 채점 문항 기준")
    correct_count: int = Field(description="채점 문항 정답 수")
    scored_count: int = Field(description="채점 문항 수")
    pass_score: int = Field(description="합격 기준 정답률(%)", examples=[72])
    passed: bool = Field(description="합격 여부. 반올림 전 정답률로 판정")


class ResultOptionOut(ExamOptionOut):
    is_correct: bool = Field(description="정답 선택지 여부")
    explanation: str | None = Field(description="선택지 해설. 해설이 없는 선택지는 null")


class ResultQuestionOut(BaseModel):
    question_id: int = Field(description="문항 ID")
    question_no: int = Field(description="문항 번호")
    stem: str = Field(description="지문")
    is_scored: bool = Field(description="채점 문항 여부. 비채점 문항은 점수에 들어가지 않음")
    options: list[ResultOptionOut] = Field(description="선택지와 정답 여부")
    selected_option_ids: list[int] = Field(description="고른 선택지. 미응답이면 빈 목록")
    is_correct: bool = Field(description="정답 여부. 고른 답이 정답 집합과 정확히 같을 때만 정답")


class ExamResultOut(ExamResultSummaryOut):
    exam_title: str = Field(description="시험 이름")
    questions: list[ResultQuestionOut] = Field(description="문항별 채점 결과(문항 번호 순)")
