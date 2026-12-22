"""Database access for the harness domain."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import Row, Select, column, func, select, table
from sqlalchemy.orm import Session

from app.domains.harness.models import (
    BlockReport,
    GuardrailDecision,
    HarnessConfigVersion,
    HarnessEvent,
    HarnessRule,
    HarnessRuleChange,
    ModelSetting,
)

# 다른 도메인의 테이블
_courses = table("courses", column("id"), column("title"), column("instructor_id"))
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


def _select_reviews(*columns: object) -> Select:
    return (
        select(
            BlockReport,
            HarnessEvent,
            HarnessRule,
            _courses.c.title.label("course_title"),
            _courses.c.instructor_id,
            _messages.c.content.label("question"),
            *columns,
        )
        .join(HarnessEvent, HarnessEvent.id == BlockReport.event_id)
        .join(HarnessRule, HarnessRule.id == HarnessEvent.rule_id)
        .join(_courses, _courses.c.id == HarnessEvent.course_id)
        .join(_messages, _messages.c.id == HarnessEvent.message_id)
    )


def get_review(db: Session, report_id: int) -> Row | None:
    return db.execute(_select_reviews().where(BlockReport.id == report_id)).first()


def list_reviews(db: Session, instructor_id: int) -> Sequence[Row]:
    return db.execute(
        _select_reviews()
        .where(_courses.c.instructor_id == instructor_id)
        .order_by(BlockReport.id.desc())
    ).all()


def list_decisions(db: Session) -> Sequence[Row]:
    return db.execute(
        _select_reviews(GuardrailDecision)
        .join(GuardrailDecision, GuardrailDecision.report_id == BlockReport.id)
        .order_by(GuardrailDecision.id.desc())
    ).all()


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


def get_latest_version_no(db: Session) -> int:
    return db.scalar(select(func.max(HarnessConfigVersion.version_no))) or 0


def lock_rules(db: Session) -> None:
    """규칙 변경을 한 번에 하나씩 처리. 조회만 하는 관문은 기다리지 않음."""
    db.execute(select(HarnessRule.id).order_by(HarnessRule.id).with_for_update())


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
        .where(HarnessEvent.occurred_at >= func.now() - timedelta(days=30))
        .group_by(HarnessEvent.rule_id)
    )
    return {rule_id: (blocked, false_positive) for rule_id, blocked, false_positive in rows}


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
