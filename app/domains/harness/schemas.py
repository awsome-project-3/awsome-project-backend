"""API request and response schemas for the harness domain."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    model_validator,
)


class BlockReportCreate(BaseModel):
    event_id: int = Field(gt=0, description="차단 이벤트 ID")
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ] = Field(description="신고 사유")


class BlockReportDecision(BaseModel):
    decision: str = Field(description="KEEP_BLOCK 또는 CONFIRM_FALSE_POSITIVE")
    reason: str
    decided_at: datetime
    answer_status: Literal["READY", "AFTER_EXAM", "BLOCKED_AGAIN"] | None = Field(
        description="오탐 확정 후 다시 만든 답변의 상태. 차단 유지면 null."
        " READY는 공개, AFTER_EXAM은 시험 종료 후 공개, BLOCKED_AGAIN은 다른 규칙에 걸려 답변 없음"
    )
    answer: str | None = Field(description="다시 만든 답변(Markdown). READY일 때만 제공")
    answer_source: Literal["MATERIAL", "AWS_DOCS"] | None = Field(
        description="다시 만든 답변의 출처"
    )


class BlockReportResponse(BaseModel):
    id: int
    event_id: int
    reason: str
    status: str
    created_at: datetime
    decision: BlockReportDecision | None = Field(description="강사 결정. 결정 전에는 null")


class BlockReportSummary(BaseModel):
    id: int
    status: str = Field(description="WAITING_INSTRUCTOR 또는 DECIDED")
    created_at: datetime
    course_id: int
    course_title: str
    context: str = Field(description="질문 당시 상황. LEARNING 또는 EXAM")
    rule_code: str
    question: str = Field(description="차단된 질문. 전화번호와 이메일은 가려져 있음")
    reason: str = Field(description="학생의 신고 사유")


class BlockReportList(BaseModel):
    waiting_count: int = Field(description="결정 대기 건수")
    items: list[BlockReportSummary]


class BlockReportReview(BlockReportSummary):
    rule_description: str
    occurred_at: datetime = Field(description="차단 시각")
    decision: BlockReportDecision | None = Field(description="결정 전에는 null")


class BlockReportDecisionRecord(BlockReportSummary):
    decision: str = Field(description="KEEP_BLOCK 또는 CONFIRM_FALSE_POSITIVE")
    decision_reason: str
    decided_by: int = Field(description="결정한 강사의 사용자 ID")
    decided_at: datetime


class BlockReportDecisionCreate(BaseModel):
    decision: Literal["KEEP_BLOCK", "CONFIRM_FALSE_POSITIVE"]
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ] = Field(description="결정 사유. 학생에게 표시")


Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
]
Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


class RuleThreshold(BaseModel):
    """관문이 읽는 기준값. 빠지거나 잘못되면 튜터 전체가 중단되므로 저장 전에 검증."""

    model_config = ConfigDict(extra="forbid")

    block_message: Text = Field(description="차단 안내 문구")


class InjectionThreshold(RuleThreshold):
    # 빈 문구는 모든 질문을 차단하거나 검사를 무력화하므로 Text로 제한
    block_phrases: list[Text]
    allow_phrases: list[Text]


class AnswerThreshold(RuleThreshold):
    criteria: Text = Field(description="차단할 답변의 기준")
    exam_only: StrictBool = Field(description="시험 중에만 적용할지 여부")


class TokenThreshold(RuleThreshold):
    max_tokens: int = Field(gt=0, strict=True)


def _not_reserved(code: str) -> str:
    # 답변 검사 모델이 "위반 없음"으로 출력하는 값
    if code == "NONE":
        raise ValueError("사용할 수 없는 규칙 코드")
    return code


class HarnessRuleCreate(BaseModel):
    rule_code: Annotated[
        str,
        StringConstraints(pattern=r"^[A-Z0-9]+(-[A-Z0-9]+)*$", max_length=20),
        AfterValidator(_not_reserved),
    ] = Field(description="영문 대문자, 숫자, 하이픈")
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
    ]
    threshold: AnswerThreshold
    reason: Reason = Field(description="등록 사유")


class HarnessRuleUpdate(BaseModel):
    enabled: StrictBool | None = None
    threshold: dict | None = Field(default=None, description="바꿀 항목만 전달")
    reason: Reason = Field(description="변경 사유")

    @model_validator(mode="after")
    def _has_change(self) -> "HarnessRuleUpdate":
        if self.enabled is None and self.threshold is None:
            raise ValueError("enabled 또는 threshold 필요")
        return self


class HarnessRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_code: str
    description: str
    stage: str = Field(description="PRE_CALL, POST_CALL, EXEC_LIMIT")
    enabled: bool
    threshold: dict | None
    updated_at: datetime


class HarnessRuleListItem(HarnessRuleResponse):
    blocked_count_30d: int = Field(description="최근 30일 차단 건수")
    false_positive_count_30d: int = Field(description="그중 강사가 오탐으로 확정한 건수")


class HarnessRuleChangeResponse(BaseModel):
    id: int
    version_no: int
    before_value: dict | None = Field(description="규칙을 등록한 경우 null")
    after_value: dict
    changed_by: int
    reason: str
    changed_at: datetime
