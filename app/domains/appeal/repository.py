"""이의신청 DB 접근."""

from collections.abc import Sequence

from sqlalchemy import Row, String, and_, cast, column, select, table
from sqlalchemy.orm import Session, selectinload

from app.domains.appeal.models import Appeal, AppealDecision, AuditLog
from app.domains.practice.models import AiQuestion, PracticeAnswer, PracticeSet

# 다른 도메인의 테이블
_users = table("users", column("id"), column("nickname"))
_chapters = table("chapters", column("id"), column("course_id"), column("title"))
_courses = table("courses", column("id"), column("instructor_id"))

CORRECTION_REJECTED = "APPEAL_CORRECTION_REJECT"
_is_rejection = and_(
    AuditLog.action_type == CORRECTION_REJECTED,
    AuditLog.target_type == "APPEAL",
    AuditLog.target_id == cast(Appeal.id, String),
)


def lock_answer(db: Session, answer_id: int, user_id: int) -> PracticeAnswer | None:
    """본인이 제출한 답. 동시에 신청해도 하나만 접수되도록 행 잠금."""
    return db.scalar(
        select(PracticeAnswer)
        .join(PracticeSet, PracticeSet.id == PracticeAnswer.set_id)
        .where(PracticeAnswer.id == answer_id, PracticeSet.user_id == user_id)
        .with_for_update(of=PracticeAnswer)
    )


def has_appeal(db: Session, answer_id: int) -> bool:
    return db.scalar(select(Appeal.id).where(Appeal.answer_id == answer_id)) is not None


def list_my_appeals(db: Session, user_id: int) -> Sequence[Row]:
    """내 이의신청과 제출한 답, 문제 본문, 관리자의 정정 거절."""
    return db.execute(
        select(Appeal, PracticeAnswer, AiQuestion.stem, AuditLog)
        .join(PracticeAnswer, PracticeAnswer.id == Appeal.answer_id)
        .join(AiQuestion, AiQuestion.id == PracticeAnswer.question_id)
        .outerjoin(AuditLog, _is_rejection)
        .where(Appeal.user_id == user_id)
        .options(selectinload(Appeal.decision))
        .order_by(Appeal.id.desc())
    ).all()


def list_reviews(
    db: Session,
    *,
    instructor_id: int | None = None,
    appeal_id: int | None = None,
    statuses: Sequence[str] = (),
) -> Sequence[Row]:
    """이의신청과 문제, 제출한 답. instructor_id를 주면 담당 강의만."""
    query = (
        select(
            Appeal,
            AiQuestion,
            PracticeAnswer,
            _users.c.nickname,
            _chapters.c.title,
            AuditLog,
        )
        .join(PracticeAnswer, PracticeAnswer.id == Appeal.answer_id)
        .join(AiQuestion, AiQuestion.id == PracticeAnswer.question_id)
        .join(_chapters, _chapters.c.id == AiQuestion.chapter_id)
        .join(_courses, _courses.c.id == _chapters.c.course_id)
        .join(_users, _users.c.id == Appeal.user_id)
        .outerjoin(AuditLog, _is_rejection)
        .options(selectinload(Appeal.decision), selectinload(AiQuestion.options))
        .order_by(Appeal.id)
        # 행을 잠근 뒤 다시 조회할 때 최신 값 사용
        .execution_options(populate_existing=True)
    )
    if instructor_id is not None:
        query = query.where(_courses.c.instructor_id == instructor_id)
    if statuses:
        query = query.where(Appeal.status.in_(statuses))
    if appeal_id is not None:
        query = query.where(Appeal.id == appeal_id)
    return db.execute(query).all()


def list_same_corrections(
    db: Session, question_id: int, corrected_answer: str, status: str
) -> Sequence[Appeal]:
    """같은 문항을 같은 정답으로 고쳐 달라는 신청."""
    return db.scalars(
        select(Appeal)
        .join(PracticeAnswer, PracticeAnswer.id == Appeal.answer_id)
        .join(AppealDecision, AppealDecision.appeal_id == Appeal.id)
        .where(
            PracticeAnswer.question_id == question_id,
            AppealDecision.corrected_answer == corrected_answer,
            Appeal.status == status,
        )
    ).all()


def lock_question(db: Session, question_id: int) -> None:
    """같은 문항의 결정과 정정을 하나씩 처리하도록 행 잠금."""
    db.get_one(AiQuestion, question_id, with_for_update=True)


def lock_appeal(db: Session, appeal_id: int) -> Appeal:
    return db.get_one(Appeal, appeal_id, with_for_update=True, populate_existing=True)
