"""ORM models for the harness domain.

다른 도메인 테이블(users, tutor_messages 등)의 외래 키는 해당 모델 추가 후 연결.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class HarnessRule(Base):
    __tablename__ = "harness_rules"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rule_code: Mapped[str] = mapped_column(String(20), unique=True)
    description: Mapped[str] = mapped_column(String(255))
    stage: Mapped[str] = mapped_column(String(20))
    enabled: Mapped[bool] = mapped_column(server_default=true())
    threshold: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class HarnessConfigVersion(Base):
    __tablename__ = "harness_config_versions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_no: Mapped[int]
    snapshot: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class HarnessRuleChange(Base):
    __tablename__ = "harness_rule_changes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("harness_rules.id"))
    config_version_id: Mapped[int] = mapped_column(
        ForeignKey("harness_config_versions.id")
    )
    before_value: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    after_value: Mapped[dict] = mapped_column(JSON)
    changed_by: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(500))
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ModelSetting(Base):
    __tablename__ = "model_settings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    feature: Mapped[str] = mapped_column(String(30), unique=True)
    primary_model: Mapped[str] = mapped_column(String(100))
    fallback_model: Mapped[str | None] = mapped_column(String(100))
    learner_daily_limit: Mapped[int]
    daily_budget_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    config_version: Mapped[int] = mapped_column(server_default="1")
    updated_by: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CostDaily(Base):
    """날짜(서울 기준)·기능·모델별 AI 호출 횟수와 비용. 호출할 때마다 더함."""

    __tablename__ = "cost_daily"

    stat_date: Mapped[date] = mapped_column(primary_key=True)
    feature: Mapped[str] = mapped_column(String(30), primary_key=True)
    model: Mapped[str] = mapped_column(String(100), primary_key=True)
    request_count: Mapped[int]
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    # 아직 집계하지 않음
    p95_latency_ms: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    aggregated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HarnessEvent(Base):
    __tablename__ = "harness_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("harness_rules.id"))
    config_version_id: Mapped[int] = mapped_column(
        ForeignKey("harness_config_versions.id")
    )
    message_id: Mapped[int] = mapped_column(BigInteger)
    user_id: Mapped[int] = mapped_column(BigInteger)
    course_id: Mapped[int] = mapped_column(BigInteger)
    exam_session_id: Mapped[str | None] = mapped_column(CHAR(36))
    context: Mapped[str] = mapped_column(String(20))
    request_id: Mapped[str] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class BlockReport(Base):
    __tablename__ = "block_reports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("harness_events.id"), unique=True)
    reporter_id: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), server_default="SUBMITTED")
    hitl_thread_id: Mapped[str | None] = mapped_column(CHAR(36))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class GuardrailDecision(Base):
    __tablename__ = "guardrail_decisions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("block_reports.id"))
    decided_by: Mapped[int] = mapped_column(BigInteger)
    decision: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(Text)
    reveal_after_exam: Mapped[bool] = mapped_column(server_default=false())
    regenerated_message_id: Mapped[int | None] = mapped_column(BigInteger)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
