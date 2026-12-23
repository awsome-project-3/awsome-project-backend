"""이의신청 API 요청·응답."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Decision = Literal["APPROVE", "REJECT"]


class AppealCreate(BaseModel):
    answer_id: int = Field(description="이의신청할 답 ID. 문제 풀이 응답의 answer.id")
    reason: Reason


class AppealDecisionCreate(BaseModel):
    decision: Decision = Field(description="APPROVE 정정 승인, REJECT 기존 점수 유지")
    reason: Reason = Field(description="학생에게 표시하는 결정 사유")
    corrected_option_id: int | None = Field(
        default=None, description="정정할 정답 선택지 ID. APPROVE일 때만 필수"
    )

    @model_validator(mode="after")
    def _check_correction(self) -> "AppealDecisionCreate":
        if (self.decision == "APPROVE") != (self.corrected_option_id is not None):
            raise ValueError("corrected_option_id는 APPROVE일 때만 필요")
        return self


class AppealOptionExplanation(BaseModel):
    option_id: int
    explanation: Reason


class AppealCorrectionCreate(BaseModel):
    explanations: list[AppealOptionExplanation] = Field(
        description="문제의 모든 선택지 해설. 정답은 강사가 정한 선택지로 변경"
    )


class AppealCorrectionReject(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] = (
        Field(description="학생과 강사에게 표시하는 거절 사유")
    )


class AppealCorrectionRejectionOut(BaseModel):
    reason: str
    rejected_at: datetime


class AppealDecisionOut(BaseModel):
    decision: Decision
    reason: str
    corrected_label: int | None = Field(description="정정할 정답의 선택지 번호")
    decided_at: datetime


class AppealOut(BaseModel):
    """학생에게 보여 주는 이의신청. AI 재평가 의견은 제외."""

    id: int
    answer_id: int
    set_id: int = Field(description="신청한 문제가 있는 문제 풀이 ID")
    question_id: int
    stem: str
    reason: str
    status: str = Field(
        description="WAITING_INSTRUCTOR 강사 결정 대기, WAITING_ADMIN_FIX 정정 승인 후 문항 정정 대기, "
        "RESOLVED 문항 정정 완료, REJECTED 기존 점수 유지, ADMIN_REJECTED 관리자가 정정 거절"
    )
    created_at: datetime
    decision: AppealDecisionOut | None
    correction_rejection: AppealCorrectionRejectionOut | None = Field(
        description="관리자의 정정 거절. 거절하지 않았으면 null"
    )


class AppealOptionOut(BaseModel):
    id: int
    label: int
    body: str
    is_correct: bool
    explanation: str | None


class AppealReviewOut(AppealOut):
    """강사와 관리자가 검토할 때 보는 이의신청."""

    student_name: str
    chapter_title: str
    options: list[AppealOptionOut]
    selected_option_id: int
    is_answer_correct: bool = Field(description="신청한 답의 현재 채점 결과")
    ai_reeval_summary: str | None = Field(description="AI 재평가 의견. 만들지 못했으면 null")


class AppealReviewList(BaseModel):
    waiting_count: int
    items: list[AppealReviewOut] = Field(description="처리 대기 먼저, 오래된 순")
