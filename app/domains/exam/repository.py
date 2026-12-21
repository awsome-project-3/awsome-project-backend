"""모의시험 도메인 DB 접근."""

from datetime import datetime

from sqlalchemy import column, select, table
from sqlalchemy.orm import Session

exam_sessions_t = table("exam_sessions", column("user_id"), column("status"), column("expires_at"))


def has_in_progress_session(session: Session, user_id: int, now: datetime) -> bool:
    stmt = (
        select(exam_sessions_t.c.user_id)
        .where(
            exam_sessions_t.c.user_id == user_id,
            exam_sessions_t.c.status == "IN_PROGRESS",
            exam_sessions_t.c.expires_at > now,
        )
        .limit(1)
    )
    return session.execute(stmt).first() is not None
