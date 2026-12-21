"""API request and response schemas for the tutor domain."""

from datetime import datetime
from typing import Annotated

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
    section_id: int = Field(gt=0, description="현재 보고 있는 섹션 ID")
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


class AnswerResponse(MessageResponse):
    harness_event_id: int | None = Field(description="차단 신고에 사용하는 이벤트 ID")
    rule_code: str | None = Field(description="차단한 하네스 규칙 코드")
