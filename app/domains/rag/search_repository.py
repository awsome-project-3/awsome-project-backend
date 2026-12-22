"""검색 권한·범위 판단에 쓰는 DB 조회.

공통 도메인 테이블은 다른 담당의 ORM 모델을 import하지 않고 읽기 전용 경량 테이블 참조로만 조회한다.
"""

from dataclasses import dataclass

from sqlalchemy import column, select, table
from sqlalchemy.orm import Session

users_t = table("users", column("id"), column("role_id"), column("status"))
roles_t = table("roles", column("id"), column("code"))
courses_t = table("courses", column("id"), column("instructor_id"))
chapters_t = table("chapters", column("id"), column("course_id"))
sections_t = table("sections", column("id"), column("chapter_id"))
enrollments_t = table("enrollments", column("user_id"), column("course_id"))
chapter_progress_t = table("chapter_progress", column("user_id"), column("chapter_id"), column("status"))


@dataclass(frozen=True)
class Requester:
    id: int
    role: str  # STUDENT | INSTRUCTOR | ADMIN (roles.code)
    status: str


def get_requester(session: Session, user_id: int) -> Requester | None:
    row = session.execute(
        select(users_t.c.id, roles_t.c.code, users_t.c.status)
        .join(roles_t, roles_t.c.id == users_t.c.role_id)
        .where(users_t.c.id == user_id)
    ).first()
    return Requester(int(row[0]), row[1], row[2]) if row else None


def get_course_instructor(session: Session, course_id: int) -> int | None:
    """강의가 없으면 None."""
    return session.execute(select(courses_t.c.instructor_id).where(courses_t.c.id == course_id)).scalar()


def course_exists(session: Session, course_id: int) -> bool:
    return session.execute(select(courses_t.c.id).where(courses_t.c.id == course_id)).first() is not None


def chapter_in_course(session: Session, course_id: int, chapter_id: int) -> bool:
    stmt = select(chapters_t.c.id).where(chapters_t.c.id == chapter_id, chapters_t.c.course_id == course_id)
    return session.execute(stmt).first() is not None


def section_in_chapter(session: Session, chapter_id: int, section_id: int) -> bool:
    stmt = select(sections_t.c.id).where(sections_t.c.id == section_id, sections_t.c.chapter_id == chapter_id)
    return session.execute(stmt).first() is not None


def is_enrolled(session: Session, user_id: int, course_id: int) -> bool:
    stmt = select(enrollments_t.c.user_id).where(
        enrollments_t.c.user_id == user_id, enrollments_t.c.course_id == course_id
    )
    return session.execute(stmt).first() is not None


def completed_chapter_ids(session: Session, user_id: int, course_id: int) -> set[int]:
    rows = session.execute(
        select(chapter_progress_t.c.chapter_id)
        .join(chapters_t, chapters_t.c.id == chapter_progress_t.c.chapter_id)
        .where(
            chapter_progress_t.c.user_id == user_id,
            chapter_progress_t.c.status == "COMPLETED",
            chapters_t.c.course_id == course_id,
        )
    ).scalars()
    return {int(r) for r in rows}
