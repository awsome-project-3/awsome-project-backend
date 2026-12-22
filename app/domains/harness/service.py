"""Business rules for the harness domain."""

from collections.abc import Sequence

from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.harness import repository
from app.domains.harness.errors import HarnessErrorCode
from app.domains.harness.models import (
    BlockReport,
    GuardrailDecision,
    HarnessConfigVersion,
    HarnessRule,
    HarnessRuleChange,
)
from app.domains.harness.repository import BlockRow
from app.domains.harness.schemas import (
    AnswerThreshold,
    BlockReportCreate,
    BlockReportDecision,
    BlockReportResponse,
    HarnessRuleChangeResponse,
    HarnessRuleCreate,
    HarnessRuleListItem,
    HarnessRuleResponse,
    HarnessRuleUpdate,
    InjectionThreshold,
    RuleThreshold,
    TokenThreshold,
)

# 여기에 없는 규칙은 모두 답변 검사 규칙
THRESHOLDS: dict[str, type[RuleThreshold] | None] = {
    "PII-MASK": None,
    "PROMPT-INJECTION": InjectionThreshold,
    "TOKEN-LIMIT": TokenThreshold,
    "DAILY-LIMIT": RuleThreshold,
}


def get_blocks(db: Session, request_ids: Sequence[str]) -> dict[str, BlockRow]:
    """요청 ID별 차단 정보. 튜터가 대화 기록을 보여줄 때 사용."""
    return repository.get_blocks(db, request_ids) if request_ids else {}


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


def list_rules(db: Session) -> list[HarnessRuleListItem]:
    counts = repository.get_recent_counts(db)
    items = []
    for rule in repository.get_rules(db).values():
        blocked, false_positive = counts.get(rule.id, (0, 0))
        items.append(
            HarnessRuleListItem(
                **HarnessRuleResponse.model_validate(rule).model_dump(),
                blocked_count_30d=blocked,
                false_positive_count_30d=false_positive,
            )
        )
    return items


def create_rule(
    db: Session, user_id: int, payload: HarnessRuleCreate
) -> HarnessRuleResponse:
    repository.lock_rules(db)
    if payload.rule_code in repository.get_rules(db):
        raise AppException(HarnessErrorCode.HARNESS_RULE_CODE_EXISTS)

    rule = HarnessRule(
        rule_code=payload.rule_code,
        description=payload.description,
        stage="POST_CALL",
        enabled=True,
        threshold=payload.threshold.model_dump(),
    )
    db.add(rule)
    db.flush()
    return _save_change(db, rule, None, user_id, payload.reason)


def update_rule(
    db: Session, user_id: int, rule_id: int, payload: HarnessRuleUpdate
) -> HarnessRuleResponse:
    repository.lock_rules(db)
    rule = db.get(HarnessRule, rule_id)
    if rule is None:
        raise AppException(HarnessErrorCode.HARNESS_RULE_NOT_FOUND)

    before = _rule_value(rule)
    if payload.enabled is not None:
        rule.enabled = payload.enabled
    if payload.threshold is not None:
        rule.threshold = _merge_threshold(rule, payload.threshold)
    if _rule_value(rule) == before:
        return HarnessRuleResponse.model_validate(rule)

    rule.updated_at = func.now()
    return _save_change(db, rule, before, user_id, payload.reason)


def list_rule_changes(db: Session, rule_id: int) -> list[HarnessRuleChangeResponse]:
    if db.get(HarnessRule, rule_id) is None:
        raise AppException(HarnessErrorCode.HARNESS_RULE_NOT_FOUND)
    return [
        HarnessRuleChangeResponse(
            id=change.id,
            version_no=version_no,
            before_value=change.before_value,
            after_value=change.after_value,
            changed_by=change.changed_by,
            reason=change.reason,
            changed_at=change.changed_at,
        )
        for change, version_no in repository.get_rule_changes(db, rule_id)
    ]


def _merge_threshold(rule: HarnessRule, changes: dict) -> dict:
    schema = THRESHOLDS.get(rule.rule_code, AnswerThreshold)
    if schema is None:
        raise AppException(HarnessErrorCode.HARNESS_RULE_INVALID_THRESHOLD)
    try:
        return schema.model_validate((rule.threshold or {}) | changes).model_dump()
    except ValidationError as error:
        raise AppException(HarnessErrorCode.HARNESS_RULE_INVALID_THRESHOLD) from error


def _rule_value(rule: HarnessRule) -> dict:
    return {"enabled": rule.enabled, "threshold": rule.threshold}


def _save_change(
    db: Session, rule: HarnessRule, before: dict | None, user_id: int, reason: str
) -> HarnessRuleResponse:
    """규칙, 새 설정 버전, 변경 이력을 한 번에 저장."""
    version = HarnessConfigVersion(
        version_no=repository.get_latest_version_no(db) + 1,
        snapshot={
            code: _rule_value(item) for code, item in repository.get_rules(db).items()
        },
        created_by=user_id,
        reason=reason,
    )
    db.add(version)
    db.flush()
    db.add(
        HarnessRuleChange(
            rule_id=rule.id,
            config_version_id=version.id,
            before_value=before,
            after_value=_rule_value(rule),
            changed_by=user_id,
            reason=reason,
        )
    )
    db.commit()
    return HarnessRuleResponse.model_validate(rule)
