"""API request and response schemas for the tutor domain."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class ConversationCreate(BaseModel):
    course_id: int = Field(gt=0, description="강의 ID")


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    course_id: int
    mode: str = Field(description="LEARNING 또는 EXAM")
    created_at: datetime


class MessageCreate(BaseModel):
    chapter_id: int = Field(gt=0, description="현재 보고 있는 단원 ID")
    section_id: int = Field(gt=0, description="현재 보고 있는 섹션 ID. 잠금 확인에 사용하며 검색 범위에는 단원만 사용")
    content: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ] = Field(description="질문")


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str = Field(description="USER 또는 ASSISTANT")
    content: str = Field(description="Markdown. 답변 끝에 참고 자료 목록 포함")
    harness_result: str = Field(description="PASSED 또는 BLOCKED")
    created_at: datetime
    answer_source: Literal["MATERIAL", "AWS_DOCS"] | None = Field(
        default=None,
        description="답변에 인용한 자료의 출처. MATERIAL은 학습 자료, AWS_DOCS는 AWS 공식 문서. 인용이 없으면 null",
    )
    harness_event_id: int | None = Field(
        default=None, description="차단 신고에 사용하는 이벤트 ID. 차단된 답변에만 제공"
    )
    rule_code: str | None = Field(default=None, description="차단한 하네스 규칙 코드")
    block_report_id: int | None = Field(
        default=None, description="이미 신고한 차단의 신고 ID"
    )
