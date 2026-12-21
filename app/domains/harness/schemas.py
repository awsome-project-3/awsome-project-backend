"""API request and response schemas for the harness domain."""

from datetime import datetime
from typing import Annotated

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


class BlockReportResponse(BaseModel):
    id: int
    event_id: int
    reason: str
    status: str
    created_at: datetime
    decision: BlockReportDecision | None = Field(description="강사 결정. 결정 전에는 null")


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
