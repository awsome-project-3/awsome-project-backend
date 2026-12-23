"""Database access for the harness domain."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import ColumnElement, Row, column, func, or_, select, table
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domains.harness.models import (
    BlockReport,
    CostDaily,
    GuardrailDecision,
    HarnessConfigVersion,
    HarnessEvent,
    HarnessRule,
    HarnessRuleChange,
    ModelSetting,
)

# 다른 도메인의 테이블
_courses = table("courses", column("id"), column("title"))
_users = table("users", column("id"), column("nickname"))
_messages = table("tutor_messages", column("id"), column("content"))


@dataclass(frozen=True)
class BlockRow:
    event_id: int
    rule_code: str
    report_id: int | None


def get_event(db: Session, event_id: int) -> HarnessEvent | None:
    return db.get(HarnessEvent, event_id)


def get_blocks(db: Session, request_ids: Sequence[str]) -> dict[str, BlockRow]:
    rows = db.execute(
        select(
            HarnessEvent.request_id, HarnessEvent.id, HarnessRule.rule_code, BlockReport.id
        )
        .join(HarnessRule, HarnessRule.id == HarnessEvent.rule_id)
        .outerjoin(BlockReport, BlockReport.event_id == HarnessEvent.id)
        .where(HarnessEvent.request_id.in_(request_ids))
    )
    return {request_id: BlockRow(*values) for request_id, *values in rows}


def get_report(db: Session, report_id: int) -> BlockReport | None:
    return db.get(BlockReport, report_id)


def lock_report(db: Session, report_id: int) -> BlockReport | None:
    """같은 신고의 결정을 한 번에 하나씩 처리."""
    return db.get(BlockReport, report_id, with_for_update=True, populate_existing=True)


def get_decision(db: Session, report_id: int) -> GuardrailDecision | None:
    return db.scalar(
        select(GuardrailDecision)
        .where(GuardrailDecision.report_id == report_id)
        .order_by(GuardrailDecision.id.desc())
        .limit(1)
    )


def add_report(db: Session, event_id: int, reporter_id: int, reason: str) -> BlockReport:
    report = BlockReport(event_id=event_id, reporter_id=reporter_id, reason=reason)
    db.add(report)
    db.flush()
    return report


def add_event(db: Session, event: HarnessEvent) -> HarnessEvent:
    db.add(event)
    db.flush()
    return event


def get_rules(db: Session) -> dict[str, HarnessRule]:
    return {rule.rule_code: rule for rule in db.scalars(select(HarnessRule).order_by(HarnessRule.id))}


def get_config_version_id(db: Session) -> int:
    return db.scalars(
        select(HarnessConfigVersion.id)
        .order_by(HarnessConfigVersion.version_no.desc())
        .limit(1)
    ).one()


def get_model_setting(db: Session, feature: str) -> ModelSetting:
    return db.scalars(select(ModelSetting).where(ModelSetting.feature == feature)).one()


def add_llm_usage(db: Session, stat_date: date, feature: str, model: str, cost: Decimal) -> None:
    """그날의 호출 횟수와 비용에 한 건 추가. 동시에 호출해도 모두 더해지도록 DB에서 계산."""
    row = insert(CostDaily).values(
        stat_date=stat_date,
        feature=feature,
        model=model,
        request_count=1,
        cost_usd=cost,
        aggregated_at=func.now(),
    )
    db.execute(
        row.on_conflict_do_update(
            index_elements=["stat_date", "feature", "model"],
            set_={
                "request_count": CostDaily.request_count + 1,
                "cost_usd": CostDaily.cost_usd + row.excluded.cost_usd,
                "aggregated_at": func.now(),
            },
        )
    )


def get_latest_version_no(db: Session) -> int:
    return db.scalar(select(func.max(HarnessConfigVersion.version_no))) or 0


def lock_rules(db: Session) -> None:
    """규칙 변경을 한 번에 하나씩 처리. 조회만 하는 관문은 기다리지 않음."""
    db.execute(select(HarnessRule.id).order_by(HarnessRule.id).with_for_update())


def _is_recent() -> ColumnElement[bool]:
    return HarnessEvent.occurred_at >= func.now() - timedelta(days=30)


def get_recent_counts(db: Session) -> dict[int, tuple[int, int]]:
    """규칙별 최근 30일 차단 건수와 그중 오탐으로 확정된 건수."""
    rows = db.execute(
        select(
            HarnessEvent.rule_id,
            func.count(HarnessEvent.id.distinct()),
            func.count(HarnessEvent.id.distinct()).filter(
                GuardrailDecision.decision == "CONFIRM_FALSE_POSITIVE"
            ),
        )
        .outerjoin(BlockReport, BlockReport.event_id == HarnessEvent.id)
        .outerjoin(GuardrailDecision, GuardrailDecision.report_id == BlockReport.id)
        .where(_is_recent())
        .group_by(HarnessEvent.rule_id)
    )
    return {rule_id: (blocked, false_positive) for rule_id, blocked, false_positive in rows}


def list_events(db: Session, waiting_status: str) -> Sequence[Row]:
    """최근 30일 차단 기록과 신고 (최신순). 결정을 기다리는 신고는 기간과 관계없이 포함."""
    return db.execute(
        select(
            HarnessEvent,
            HarnessRule,
            BlockReport,
            _users.c.nickname,
            _courses.c.title.label("course_title"),
            _messages.c.content.label("question"),
        )
        .join(HarnessRule, HarnessRule.id == HarnessEvent.rule_id)
        .join(_users, _users.c.id == HarnessEvent.user_id)
        .join(_courses, _courses.c.id == HarnessEvent.course_id)
        .join(_messages, _messages.c.id == HarnessEvent.message_id)
        .outerjoin(BlockReport, BlockReport.event_id == HarnessEvent.id)
        .where(or_(_is_recent(), BlockReport.status == waiting_status))
        .order_by(HarnessEvent.id.desc())
    ).all()


def get_rule_changes(db: Session, rule_id: int) -> list[tuple[HarnessRuleChange, int]]:
    return db.execute(
        select(HarnessRuleChange, HarnessConfigVersion.version_no)
        .join(
            HarnessConfigVersion,
            HarnessConfigVersion.id == HarnessRuleChange.config_version_id,
        )
        .where(HarnessRuleChange.rule_id == rule_id)
        .order_by(HarnessRuleChange.id.desc())
    ).all()
