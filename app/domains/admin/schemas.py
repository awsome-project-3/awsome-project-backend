"""관리자 대시보드 API 응답."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

AuditAction = Literal[
    "RULE_CREATED",
    "RULE_UPDATED",
    "BLOCK_KEPT",
    "FALSE_POSITIVE_CONFIRMED",
    "APPEAL_APPROVED",
    "APPEAL_REJECTED",
    "QUESTION_CORRECTED",
    "CORRECTION_REJECTED",
]


class LearnerSummary(BaseModel):
    active_today: int = Field(description="오늘 튜터 질문, 학습 완료, 문제 풀이, 모의시험을 한 수강생 수")
    total: int = Field(description="사용 중인 수강생 계정 수")


class AiUsage(BaseModel):
    feature: str = Field(description="TUTOR 답변 작성, JUDGE 답변 검사와 이의신청 평가")
    model: str
    request_count: int


class CostSummary(BaseModel):
    today_usd: Decimal
    month_usd: Decimal
    month_budget_usd: Decimal = Field(description="기능별 하루 예산의 합 × 이번 달 일수. 최대 30달러")
    month_forecast_usd: Decimal = Field(description="기록을 시작한 날부터의 하루 평균으로 계산한 월말 예상")
    recorded_from: date | None = Field(description="이번 달 첫 기록 날짜. 기록이 없으면 null")


class HarnessSummary(BaseModel):
    blocked_today: int
    false_positive_today: int = Field(description="오늘 차단한 건 중 관리자가 오탐으로 확정한 건수")
    enabled_rules: int
    total_rules: int
    blocked_30d: int
    false_positive_30d: int


class WaitingSummary(BaseModel):
    block_reports: int = Field(description="관리자 결정을 기다리는 차단 신고")
    question_corrections: int = Field(description="강사가 승인해 문항 정정을 기다리는 이의신청")


class AuditItem(BaseModel):
    action: AuditAction
    target: str = Field(description="규칙 코드 또는 신고·이의신청·문제 번호")
    actor_name: str | None
    occurred_at: datetime


class AuditLogItem(AuditItem):
    reason: str | None
    before_value: Any | None = Field(description="변경 전 값. 규칙 변경과 문제 정정에만 있음")
    after_value: Any | None


class DashboardResponse(BaseModel):
    generated_at: datetime
    learners: LearnerSummary
    ai_usage: list[AiUsage] = Field(description="오늘 성공한 AI 호출. 많은 순")
    cost: CostSummary
    harness: HarnessSummary
    waiting: WaitingSummary
    audit_logs: list[AuditItem] = Field(description="최근 관리자·강사 활동 5건")
