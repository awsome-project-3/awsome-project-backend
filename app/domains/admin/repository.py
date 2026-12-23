"""관리자 대시보드 DB 조회. 다른 도메인의 기록을 읽기만 함."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Row, String, case, cast, column, func, literal, select, table, union, union_all
from sqlalchemy.orm import Session

from app.domains.appeal.models import Appeal, AppealDecision, AuditLog
from app.domains.appeal.repository import CORRECTION_REJECTED
from app.domains.auth.models import Role, User
from app.domains.harness.models import (
    BlockReport,
    CostDaily,
    GuardrailDecision,
    HarnessEvent,
    HarnessRule,
    HarnessRuleChange,
    ModelSetting,
)
from app.domains.practice.models import AiQuestionRevision, PracticeAnswer, PracticeSet
from app.domains.tutor.models import TutorMessage, TutorThread

# ORM 모델이 없는 다른 도메인의 테이블
_section_completions = table("section_completions", column("user_id"), column("completed_at"))
_exam_sessions = table("exam_sessions", column("user_id"), column("started_at"))


def count_learners(db: Session) -> int:
    return db.scalar(
        select(func.count(User.id))
        .join(Role, Role.id == User.role_id)
        .where(Role.code == "STUDENT", User.status == "ACTIVE")
    )


def count_active_learners(db: Session, since: datetime) -> int:
    """since 이후 학습 활동이 있는 수강생 수. 로그인 기록은 없어 활동 기준."""
    active = union(
        select(TutorThread.user_id)
        .join(TutorMessage, TutorMessage.thread_id == TutorThread.id)
        .where(TutorMessage.created_at >= since),
        select(_section_completions.c.user_id).where(_section_completions.c.completed_at >= since),
        select(PracticeSet.user_id).where(PracticeSet.started_at >= since),
        select(PracticeSet.user_id)
        .join(PracticeAnswer, PracticeAnswer.set_id == PracticeSet.id)
        .where(PracticeAnswer.answered_at >= since),
        select(_exam_sessions.c.user_id).where(_exam_sessions.c.started_at >= since),
    ).subquery()
    return db.scalar(
        select(func.count())
        .select_from(active)
        .join(User, User.id == active.c.user_id)
        .join(Role, Role.id == User.role_id)
        .where(Role.code == "STUDENT")
    )


def list_costs(db: Session, since: date) -> Sequence[CostDaily]:
    return db.scalars(
        select(CostDaily)
        .where(CostDaily.stat_date >= since)
        .order_by(CostDaily.request_count.desc(), CostDaily.feature, CostDaily.model)
    ).all()


def get_daily_budget(db: Session) -> Decimal:
    return db.scalar(select(func.sum(ModelSetting.daily_budget_usd))) or Decimal(0)


def count_blocks(db: Session, since: datetime) -> tuple[int, int]:
    """차단 건수와 그중 오탐으로 확정된 건수."""
    return db.execute(
        select(
            func.count(HarnessEvent.id.distinct()),
            func.count(HarnessEvent.id.distinct()).filter(
                GuardrailDecision.decision == "CONFIRM_FALSE_POSITIVE"
            ),
        )
        .outerjoin(BlockReport, BlockReport.event_id == HarnessEvent.id)
        .outerjoin(GuardrailDecision, GuardrailDecision.report_id == BlockReport.id)
        .where(HarnessEvent.occurred_at >= since)
    ).one()


def count_waiting_reports(db: Session) -> int:
    return db.scalar(select(func.count(BlockReport.id)).where(BlockReport.status == "WAITING_ADMIN"))


def count_waiting_corrections(db: Session) -> int:
    return db.scalar(select(func.count(Appeal.id)).where(Appeal.status == "WAITING_ADMIN_FIX"))


def list_recent_audits(db: Session, limit: int) -> Sequence[Row]:
    """도메인마다 따로 저장한 결정·변경 이력을 시간순으로 합침."""
    logs = union_all(
        select(
            case(
                (HarnessRuleChange.before_value.is_(None), "RULE_CREATED"), else_="RULE_UPDATED"
            ).label("action"),
            HarnessRule.rule_code.label("target"),
            HarnessRuleChange.changed_by.label("actor_id"),
            HarnessRuleChange.changed_at.label("occurred_at"),
        ).join(HarnessRule, HarnessRule.id == HarnessRuleChange.rule_id),
        select(
            case(
                (GuardrailDecision.decision == "CONFIRM_FALSE_POSITIVE", "FALSE_POSITIVE_CONFIRMED"),
                else_="BLOCK_KEPT",
            ),
            cast(GuardrailDecision.report_id, String),
            GuardrailDecision.decided_by,
            GuardrailDecision.decided_at,
        ),
        select(
            case((AppealDecision.decision == "APPROVE", "APPEAL_APPROVED"), else_="APPEAL_REJECTED"),
            cast(AppealDecision.appeal_id, String),
            AppealDecision.instructor_id,
            AppealDecision.decided_at,
        ),
        select(
            literal("QUESTION_CORRECTED"),
            cast(AiQuestionRevision.question_id, String),
            AiQuestionRevision.revised_by,
            AiQuestionRevision.revised_at,
        ),
        select(
            literal("CORRECTION_REJECTED"),
            AuditLog.target_id,
            AuditLog.actor_id,
            AuditLog.created_at,
        ).where(AuditLog.action_type == CORRECTION_REJECTED),
    ).subquery()
    return db.execute(
        select(logs.c.action, logs.c.target, User.nickname.label("actor_name"), logs.c.occurred_at)
        .outerjoin(User, User.id == logs.c.actor_id)
        .order_by(logs.c.occurred_at.desc())
        .limit(limit)
    ).all()
