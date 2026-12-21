"""API request and response schemas for the harness domain."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints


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
