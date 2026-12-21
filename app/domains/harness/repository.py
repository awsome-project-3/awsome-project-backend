"""Database access for the harness domain."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domains.harness.models import (
    BlockReport,
    GuardrailDecision,
    HarnessConfigVersion,
    HarnessEvent,
    HarnessRule,
    ModelSetting,
)


def get_event(db: Session, event_id: int) -> HarnessEvent | None:
    return db.get(HarnessEvent, event_id)


def get_report(db: Session, report_id: int) -> BlockReport | None:
    return db.get(BlockReport, report_id)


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
