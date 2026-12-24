"""관리자 대시보드에 표시할 값 계산."""

from calendar import monthrange
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.domains.admin import repository
from app.domains.admin.schemas import (
    AiUsage,
    AuditItem,
    AuditLogItem,
    CostSummary,
    DashboardResponse,
    HarnessSummary,
    LearnerSummary,
    WaitingSummary,
)
from app.domains.harness.models import CostDaily
from app.domains.harness.repository import get_recent_counts, get_rules

KST = timezone(timedelta(hours=9))
MONTH_BUDGET_LIMIT_USD = Decimal(30)
AUDIT_LIMIT = 5
AUDIT_LOG_LIMIT = 500


def summarize_cost(costs: Sequence[CostDaily], daily_budget: Decimal, today: date) -> CostSummary:
    """이번 달 비용 요약. 기록을 시작하기 전 날짜는 평균에서 제외."""
    days_in_month = monthrange(today.year, today.month)[1]
    month = sum((cost.cost_usd for cost in costs), Decimal(0))
    recorded_from = min((cost.stat_date for cost in costs), default=None)
    forecast = month
    if recorded_from:
        recorded_days = (today - recorded_from).days + 1
        forecast += month / recorded_days * (days_in_month - today.day)
    return CostSummary(
        today_usd=sum((cost.cost_usd for cost in costs if cost.stat_date == today), Decimal(0)),
        month_usd=month,
        month_budget_usd=min(daily_budget * days_in_month, MONTH_BUDGET_LIMIT_USD),
        month_forecast_usd=round(forecast, 4),
        recorded_from=recorded_from,
    )


def get_dashboard(db: Session) -> DashboardResponse:
    now = datetime.now(KST)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = now.date()
    costs = repository.list_costs(db, today.replace(day=1))
    blocked_today, false_positive_today = repository.count_blocks(db, midnight)
    rules = get_rules(db).values()
    recent = get_recent_counts(db).values()
    return DashboardResponse(
        generated_at=now,
        learners=LearnerSummary(
            active_today=repository.count_active_learners(db, midnight),
            total=repository.count_learners(db),
        ),
        ai_usage=[
            AiUsage(feature=cost.feature, model=cost.model, request_count=cost.request_count)
            for cost in costs
            if cost.stat_date == today
        ],
        cost=summarize_cost(costs, repository.get_daily_budget(db), today),
        harness=HarnessSummary(
            blocked_today=blocked_today,
            false_positive_today=false_positive_today,
            enabled_rules=sum(rule.enabled for rule in rules),
            total_rules=len(rules),
            blocked_30d=sum(blocked for blocked, _ in recent),
            false_positive_30d=sum(false_positive for _, false_positive in recent),
        ),
        waiting=WaitingSummary(
            block_reports=repository.count_waiting_reports(db),
            question_corrections=repository.count_waiting_corrections(db),
        ),
        audit_logs=[
            AuditItem.model_validate(row, from_attributes=True)
            for row in repository.list_recent_audits(db, AUDIT_LIMIT)
        ],
    )

def list_audit_logs(db: Session, days: int) -> list[AuditLogItem]:
    since = datetime.now(KST) - timedelta(days=days)
    return [
        AuditLogItem.model_validate(row, from_attributes=True)
        for row in repository.list_recent_audits(db, AUDIT_LOG_LIMIT, since)
    ]
