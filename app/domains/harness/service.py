"""Business rules for the harness domain."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.harness import repository
from app.domains.harness.errors import HarnessErrorCode
from app.domains.harness.models import BlockReport, GuardrailDecision
from app.domains.harness.schemas import (
    BlockReportCreate,
    BlockReportDecision,
    BlockReportResponse,
)


def create_block_report(
    db: Session, user_id: int, payload: BlockReportCreate
) -> BlockReportResponse:
    event = repository.get_event(db, payload.event_id)
    if event is None:
        raise AppException(HarnessErrorCode.HARNESS_EVENT_NOT_FOUND)
    if event.user_id != user_id:
        raise AppException(HarnessErrorCode.HARNESS_EVENT_FORBIDDEN)

    try:
        report = repository.add_report(db, event.id, user_id, payload.reason)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise AppException(HarnessErrorCode.HARNESS_ALREADY_REPORTED) from error
    return _to_response(report, None)


def get_block_report(db: Session, user_id: int, report_id: int) -> BlockReportResponse:
    report = repository.get_report(db, report_id)
    if report is None:
        raise AppException(HarnessErrorCode.HARNESS_REPORT_NOT_FOUND)
    if report.reporter_id != user_id:
        raise AppException(HarnessErrorCode.HARNESS_REPORT_FORBIDDEN)
    return _to_response(report, repository.get_decision(db, report.id))


def _to_response(
    report: BlockReport, decision: GuardrailDecision | None
) -> BlockReportResponse:
    return BlockReportResponse(
        id=report.id,
        event_id=report.event_id,
        reason=report.reason,
        status=report.status,
        created_at=report.created_at,
        decision=decision
        and BlockReportDecision(
            decision=decision.decision,
            reason=decision.reason,
            decided_at=decision.decided_at,
        ),
    )
