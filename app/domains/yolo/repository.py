"""비전 관제 DB 접근. vision_live_status·vision_events를 쓰고, 세션·강의·사용자 테이블은 조회만 한다."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import column, insert, select, table, update
from sqlalchemy.orm import Session

exam_sessions_t = table(
    "exam_sessions",
    column("id"),
    column("exam_id"),
    column("user_id"),
    column("status"),
    column("started_at"),
    column("expires_at"),
)
exams_t = table("exams", column("id"), column("course_id"), column("title"))
courses_t = table("courses", column("id"), column("title"))
users_t = table("users", column("id"), column("email"), column("nickname"))
vision_model_versions_t = table("vision_model_versions", column("id"), column("name"))
vision_live_status_t = table(
    "vision_live_status",
    column("session_id"),
    column("model_version_id"),
    column("seat_state"),
    column("health"),
    column("fps"),
    column("confidence"),
    column("last_inference_at"),
    column("last_heartbeat_at"),
)
vision_events_t = table(
    "vision_events",
    column("id"),
    column("session_id"),
    column("seat_state"),
    column("health"),
    column("occurred_at"),
    column("received_at"),
)

IN_PROGRESS = "IN_PROGRESS"


@dataclass(frozen=True)
class LiveStatus:
    session_id: str
    model_version_id: int | None
    seat_state: str
    health: str
    fps: float | None
    confidence: float | None
    last_inference_at: datetime | None
    last_heartbeat_at: datetime | None


@dataclass(frozen=True)
class BoardRow:
    session_id: str
    user_id: int
    student_email: str
    student_name: str
    exam_id: int
    exam_title: str
    course_id: int
    course_title: str
    started_at: datetime
    expires_at: datetime
    seat_state: str | None
    health: str | None
    fps: float | None
    confidence: float | None
    last_inference_at: datetime | None
    last_heartbeat_at: datetime | None
    model_version: str | None


@dataclass(frozen=True)
class EventRow:
    event_id: int
    session_id: str
    session_status: str
    student_name: str
    course_title: str
    exam_title: str
    seat_state: str
    health: str
    occurred_at: datetime
    received_at: datetime


def get_model_version_id(db: Session, name: str) -> int | None:
    return db.scalar(select(vision_model_versions_t.c.id).where(vision_model_versions_t.c.name == name).limit(1))


def get_live_status(db: Session, session_id: str) -> LiveStatus | None:
    c = vision_live_status_t.c
    row = db.execute(
        select(
            c.session_id,
            c.model_version_id,
            c.seat_state,
            c.health,
            c.fps,
            c.confidence,
            c.last_inference_at,
            c.last_heartbeat_at,
        )
        .where(c.session_id == session_id)
        .with_for_update()
    ).first()
    if row is None:
        return None
    return LiveStatus(
        row.session_id,
        row.model_version_id,
        row.seat_state,
        row.health,
        float(row.fps) if row.fps is not None else None,
        float(row.confidence) if row.confidence is not None else None,
        row.last_inference_at,
        row.last_heartbeat_at,
    )


def insert_live_status(db: Session, session_id: str, values: dict[str, object]) -> None:
    db.execute(insert(vision_live_status_t).values(session_id=session_id, **values))


def update_live_status(db: Session, session_id: str, values: dict[str, object]) -> None:
    db.execute(update(vision_live_status_t).where(vision_live_status_t.c.session_id == session_id).values(**values))


def mark_disconnected(db: Session, session_id: str, last_heartbeat_at: datetime) -> bool:
    """조회 시점에 본 Heartbeat 이후 수신이 없고 아직 끊김으로 기록되지 않았을 때만 바꾼다.

    관리자 여러 명이 동시에 조회하거나 그 사이 Heartbeat가 들어와도 끊김 이벤트는 한 번만 남는다.
    """
    c = vision_live_status_t.c
    result = db.execute(
        update(vision_live_status_t)
        .where(
            c.session_id == session_id,
            c.last_heartbeat_at == last_heartbeat_at,
            c.health != "DISCONNECTED",
        )
        .values(seat_state="UNKNOWN", health="DISCONNECTED")
    )
    return result.rowcount == 1


def add_event(db: Session, session_id: str, seat_state: str, health: str, occurred_at: datetime) -> None:
    db.execute(
        insert(vision_events_t).values(
            session_id=session_id, seat_state=seat_state, health=health, occurred_at=occurred_at
        )
    )


def get_last_event_at(db: Session, session_id: str) -> datetime | None:
    e = vision_events_t.c
    return db.scalar(select(e.occurred_at).where(e.session_id == session_id).order_by(e.id.desc()).limit(1))


def list_board_rows(db: Session, now: datetime) -> list[BoardRow]:
    """진행 중이고 만료 전인 세션. 관제 상태 행이 없으면 상태 열은 None이다."""
    s, ls, m = exam_sessions_t.c, vision_live_status_t.c, vision_model_versions_t.c
    rows = db.execute(
        select(
            s.id,
            s.user_id,
            users_t.c.email,
            users_t.c.nickname,
            s.exam_id,
            exams_t.c.title,
            exams_t.c.course_id,
            courses_t.c.title,
            s.started_at,
            s.expires_at,
            ls.seat_state,
            ls.health,
            ls.fps,
            ls.confidence,
            ls.last_inference_at,
            ls.last_heartbeat_at,
            m.name,
        )
        .join(exams_t, exams_t.c.id == s.exam_id)
        .join(courses_t, courses_t.c.id == exams_t.c.course_id)
        .join(users_t, users_t.c.id == s.user_id)
        .outerjoin(vision_live_status_t, ls.session_id == s.id)
        .outerjoin(vision_model_versions_t, m.id == ls.model_version_id)
        .where(s.status == IN_PROGRESS, s.expires_at > now)
        .order_by(exams_t.c.course_id, users_t.c.nickname, s.started_at)
    ).all()
    return [
        BoardRow(
            *row[:12],
            float(row[12]) if row[12] is not None else None,
            float(row[13]) if row[13] is not None else None,
            *row[14:],
        )
        for row in rows
    ]


def list_session_events(db: Session, session_ids: list[str]) -> dict[str, list[tuple[str, datetime]]]:
    """세션별 (seat_state, occurred_at) 이력. 기록 순(id)이며 발생 시각도 이 순서로 늘어난다."""
    if not session_ids:
        return {}
    e = vision_events_t.c
    rows = db.execute(
        select(e.session_id, e.seat_state, e.occurred_at)
        .where(e.session_id.in_(session_ids))
        .order_by(e.session_id, e.id)
    ).all()
    events: dict[str, list[tuple[str, datetime]]] = {}
    for session_id, seat_state, occurred_at in rows:
        events.setdefault(session_id, []).append((seat_state, occurred_at))
    return events


def list_events(db: Session, session_id: str | None, limit: int) -> list[EventRow]:
    e, s = vision_events_t.c, exam_sessions_t.c
    stmt = (
        select(
            e.id,
            e.session_id,
            s.status,
            users_t.c.nickname,
            courses_t.c.title,
            exams_t.c.title,
            e.seat_state,
            e.health,
            e.occurred_at,
            e.received_at,
        )
        .join(exam_sessions_t, s.id == e.session_id)
        .join(exams_t, exams_t.c.id == s.exam_id)
        .join(courses_t, courses_t.c.id == exams_t.c.course_id)
        .join(users_t, users_t.c.id == s.user_id)
        .order_by(e.occurred_at.desc(), e.id.desc())
        .limit(limit)
    )
    if session_id is not None:
        stmt = stmt.where(e.session_id == session_id)
    return [EventRow(*row) for row in db.execute(stmt).all()]
