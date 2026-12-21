"""Business rules for the harness domain."""

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domains.harness import repository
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
        raise HTTPException(status.HTTP_404_NOT_FOUND, "차단 이벤트를 찾을 수 없습니다.")
    if event.user_id != user_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "본인의 차단 건만 신고할 수 있습니다."
        )

    try:
        report = repository.add_report(db, event.id, user_id, payload.reason)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "이미 신고한 차단 건입니다.") from error
    return _to_response(report, None)


def get_block_report(db: Session, user_id: int, report_id: int) -> BlockReportResponse:
    report = repository.get_report(db, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "신고를 찾을 수 없습니다.")
    if report.reporter_id != user_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "본인의 신고만 조회할 수 있습니다."
        )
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
