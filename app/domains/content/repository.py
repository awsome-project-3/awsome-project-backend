"""학습하기 본문 조회용 DB 접근.

강의·단원·섹션·수강 테이블은 다른 담당의 ORM 모델을 import하지 않고 읽기 전용 경량 테이블 참조로 조회한다.
"""

from dataclasses import dataclass

from sqlalchemy import column, select, table
from sqlalchemy.orm import Session

courses_t = table("courses", column("id"), column("code"), column("title"))
chapters_t = table("chapters", column("id"), column("course_id"), column("chapter_no"), column("title"))
sections_t = table("sections", column("id"), column("chapter_id"), column("sort_order"), column("title"))
enrollments_t = table("enrollments", column("user_id"), column("course_id"))


@dataclass(frozen=True)
class CourseRow:
    id: int
    code: str
    title: str


@dataclass(frozen=True)
class SectionRow:
    id: int
    chapter_id: int
    chapter_no: int
    chapter_title: str
    sort_order: int
    title: str

    @property
    def task(self) -> str:
        return f"{self.chapter_no}.{self.sort_order}"


class CurriculumRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get_course(self, course_id: int) -> CourseRow | None:
        row = self._s.execute(
            select(courses_t.c.id, courses_t.c.code, courses_t.c.title).where(
                courses_t.c.id == course_id
            )
        ).first()
        return CourseRow(*row) if row else None

    def list_sections(self, course_id: int) -> list[SectionRow]:
        """강의의 섹션을 단원 번호, 섹션 순서대로 돌려준다."""
        rows = self._s.execute(
            select(
                sections_t.c.id,
                chapters_t.c.id,
                chapters_t.c.chapter_no,
                chapters_t.c.title,
                sections_t.c.sort_order,
                sections_t.c.title,
            )
            .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
            .where(chapters_t.c.course_id == course_id)
            .order_by(chapters_t.c.chapter_no, sections_t.c.sort_order)
        ).all()
        return [SectionRow(*r) for r in rows]

    def get_section_course_id(self, section_id: int) -> int | None:
        return self._s.execute(
            select(chapters_t.c.course_id)
            .join(sections_t, sections_t.c.chapter_id == chapters_t.c.id)
            .where(sections_t.c.id == section_id)
        ).scalar()

    def is_enrolled(self, user_id: int, course_id: int) -> bool:
        stmt = select(enrollments_t.c.user_id).where(
            enrollments_t.c.user_id == user_id, enrollments_t.c.course_id == course_id
        )
        return self._s.execute(stmt).first() is not None
