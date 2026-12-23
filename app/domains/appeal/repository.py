"""이의신청 DB 접근."""

from collections.abc import Sequence

from sqlalchemy import Row, column, select, table
from sqlalchemy.orm import Session, selectinload

from app.domains.appeal.models import Appeal
from app.domains.practice.models import AiQuestion, PracticeAnswer, PracticeSet

# 다른 도메인의 테이블
_users = table("users", column("id"), column("nickname"))
_chapters = table("chapters", column("id"), column("course_id"), column("title"))
_courses = table("courses", column("id"), column("instructor_id"))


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
    """내 이의신청과 제출한 답, 문제 본문."""
    return db.execute(
        select(Appeal, PracticeAnswer, AiQuestion.stem)
        .join(PracticeAnswer, PracticeAnswer.id == Appeal.answer_id)
        .join(AiQuestion, AiQuestion.id == PracticeAnswer.question_id)
        .where(Appeal.user_id == user_id)
        .options(selectinload(Appeal.decision))
        .order_by(Appeal.id.desc())
    ).all()


def list_reviews(db: Session, instructor_id: int, appeal_id: int | None = None) -> Sequence[Row]:
    """담당 강의의 이의신청과 문제, 제출한 답."""
    query = (
        select(
            Appeal,
            AiQuestion,
            PracticeAnswer,
            _users.c.nickname,
            _chapters.c.title,
        )
        .join(PracticeAnswer, PracticeAnswer.id == Appeal.answer_id)
        .join(AiQuestion, AiQuestion.id == PracticeAnswer.question_id)
        .join(_chapters, _chapters.c.id == AiQuestion.chapter_id)
        .join(_courses, _courses.c.id == _chapters.c.course_id)
        .join(_users, _users.c.id == Appeal.user_id)
        .where(_courses.c.instructor_id == instructor_id)
        .options(selectinload(Appeal.decision), selectinload(AiQuestion.options))
        .order_by(Appeal.id)
    )
    if appeal_id is not None:
        query = query.where(Appeal.id == appeal_id)
    return db.execute(query).all()


def lock_appeal(db: Session, appeal_id: int) -> Appeal:
    return db.get_one(Appeal, appeal_id, with_for_update=True, populate_existing=True)
