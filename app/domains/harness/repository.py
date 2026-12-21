"""Database access for the harness domain."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.harness.models import BlockReport, GuardrailDecision, HarnessEvent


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
