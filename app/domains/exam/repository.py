"""모의시험 도메인 DB 접근.

강의·수강·비전 모델 테이블은 다른 담당의 ORM 모델을 import하지 않고 경량 테이블 참조로 조회한다.
exam_sessions와 응시 시작 시점의 vision_live_status·vision_events는 이 도메인이 쓴다.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import column, exists, insert, select, table
from sqlalchemy.orm import Session

exams_t = table("exams", column("id"), column("course_id"), column("time_limit_min"), column("status"))
enrollments_t = table("enrollments", column("user_id"), column("course_id"))
exam_sessions_t = table(
    "exam_sessions",
    column("id"),
    column("exam_id"),
    column("user_id"),
    column("status"),
    column("started_at"),
    column("expires_at"),
)
vision_model_versions_t = table("vision_model_versions", column("id"), column("name"))
vision_live_status_t = table(
    "vision_live_status",
    column("session_id"),
    column("model_version_id"),
    column("seat_state"),
    column("health"),
    column("last_inference_at"),
    column("last_heartbeat_at"),
)
vision_events_t = table(
    "vision_events", column("session_id"), column("seat_state"), column("health"), column("occurred_at")
)

IN_PROGRESS = "IN_PROGRESS"


@dataclass(frozen=True)
class Exam:
    id: int
    course_id: int
    time_limit_min: int
    status: str


def has_in_progress_session(session: Session, user_id: int, now: datetime) -> bool:
    stmt = (
        select(exam_sessions_t.c.user_id)
        .where(
            exam_sessions_t.c.user_id == user_id,
            exam_sessions_t.c.status == IN_PROGRESS,
            exam_sessions_t.c.expires_at > now,
        )
        .limit(1)
    )
    return session.execute(stmt).first() is not None


def get_exam(db: Session, exam_id: int) -> Exam | None:
    row = db.execute(
        select(exams_t.c.id, exams_t.c.course_id, exams_t.c.time_limit_min, exams_t.c.status).where(
            exams_t.c.id == exam_id
        )
    ).first()
    return Exam(*row) if row else None


def is_enrolled(db: Session, user_id: int, course_id: int) -> bool:
    return bool(
        db.scalar(
            select(
                exists().where(enrollments_t.c.user_id == user_id, enrollments_t.c.course_id == course_id)
            )
        )
    )


def exam_session_in_progress_exists(db: Session, exam_id: int, user_id: int) -> bool:
    """만료 여부와 관계없이 IN_PROGRESS 세션이 있는지. 부분 유니크 인덱스와 같은 조건이다."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    exam_sessions_t.c.exam_id == exam_id,
                    exam_sessions_t.c.user_id == user_id,
                    exam_sessions_t.c.status == IN_PROGRESS,
                )
            )
        )
    )


def get_model_version_id(db: Session, name: str) -> int | None:
    return db.scalar(select(vision_model_versions_t.c.id).where(vision_model_versions_t.c.name == name).limit(1))


def add_exam_session(
    db: Session, session_id: str, exam_id: int, user_id: int, started_at: datetime, expires_at: datetime
) -> None:
    db.execute(
        insert(exam_sessions_t).values(
            id=session_id,
            exam_id=exam_id,
            user_id=user_id,
            status=IN_PROGRESS,
            started_at=started_at,
            expires_at=expires_at,
        )
    )


def add_initial_vision_status(
    db: Session,
    session_id: str,
    model_version_id: int,
    seat_state: str,
    health: str,
    checked_at: datetime,
    received_at: datetime,
) -> None:
    """응시 시작 시점의 관제 상태 1행과 첫 상태 이벤트를 남긴다. 이후 갱신은 Heartbeat가 한다."""
    db.execute(
        insert(vision_live_status_t).values(
            session_id=session_id,
            model_version_id=model_version_id,
            seat_state=seat_state,
            health=health,
            last_inference_at=checked_at,
            last_heartbeat_at=received_at,
        )
    )
    db.execute(
        insert(vision_events_t).values(
            session_id=session_id, seat_state=seat_state, health=health, occurred_at=checked_at
        )
    )
