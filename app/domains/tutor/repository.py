"""Database access for the tutor domain."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import column, exists, func, select, table
from sqlalchemy.orm import Session

from app.domains.tutor.models import MessageCitation, TutorMessage, TutorThread

KST = timezone(timedelta(hours=9))

# 다른 도메인의 테이블. 해당 도메인에 공개 서비스가 생기면 교체
_enrollments = table("enrollments", column("user_id"), column("course_id"))
_sections = table("sections", column("id"), column("chapter_id"))
_decisions = table("guardrail_decisions", column("regenerated_message_id"))
_exam_sessions = table(
    "exam_sessions",
    column("id"),
    column("user_id"),
    column("status"),
    column("expires_at"),
)


# 오탐 확정 후 다시 만든 답변은 신고 결과로만 제공. 대화에 섞으면 질문 없는 답변이 됨
_NOT_REGENERATED = ~exists().where(
    _decisions.c.regenerated_message_id == TutorMessage.id
)


def is_enrolled(db: Session, user_id: int, course_id: int) -> bool:
    return db.scalar(
        select(
            exists().where(
                _enrollments.c.user_id == user_id,
                _enrollments.c.course_id == course_id,
            )
        )
    )


def get_active_exam_session_id(db: Session, user_id: int) -> str | None:
    return db.scalar(
        select(_exam_sessions.c.id)
        .where(
            _exam_sessions.c.user_id == user_id,
            _exam_sessions.c.status == "IN_PROGRESS",
            _exam_sessions.c.expires_at > func.now(),
        )
        .limit(1)
    )


def get_chapter_id(db: Session, section_id: int) -> int | None:
    return db.scalar(select(_sections.c.chapter_id).where(_sections.c.id == section_id))


def get_thread(db: Session, thread_id: str) -> TutorThread | None:
    return db.get(TutorThread, thread_id)


def list_messages(db: Session, thread_id: str) -> list[TutorMessage]:
    return list(
        db.scalars(
            select(TutorMessage)
            .where(TutorMessage.thread_id == thread_id, _NOT_REGENERATED)
            .order_by(TutorMessage.id)
        )
    )


def get_recent_messages(
    db: Session, thread_id: str, limit: int, before_id: int | None = None
) -> list[TutorMessage]:
    """차단된 메시지를 제외한 최근 메시지. 오래된 순."""
    query = (
        select(TutorMessage)
        .where(
            TutorMessage.thread_id == thread_id,
            TutorMessage.harness_result == "PASSED",
            _NOT_REGENERATED,
        )
        .order_by(TutorMessage.id.desc())
        .limit(limit)
    )
    if before_id is not None:
        query = query.where(TutorMessage.id < before_id)
    return list(db.scalars(query))[::-1]


def count_questions_today(db: Session, user_id: int) -> int:
    midnight = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(
        select(func.count())
        .select_from(TutorMessage)
        .join(TutorThread, TutorThread.id == TutorMessage.thread_id)
        .where(
            TutorThread.user_id == user_id,
            TutorMessage.role == "USER",
            TutorMessage.created_at >= midnight,
        )
    )


def add_message(db: Session, message: TutorMessage) -> TutorMessage:
    db.add(message)
    db.flush()
    return message


def get_cited_message_ids(db: Session, thread_id: str) -> set[int]:
    """학습 자료를 인용한 답변의 ID."""
    return set(
        db.scalars(
            select(MessageCitation.message_id)
            .join(TutorMessage, TutorMessage.id == MessageCitation.message_id)
            .where(TutorMessage.thread_id == thread_id)
        )
    )


def add_citations(db: Session, citations: list[MessageCitation]) -> None:
    db.add_all(citations)
    db.flush()
