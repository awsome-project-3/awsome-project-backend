"""학습 진도 DB 접근.

강의·단원·섹션·수강 테이블은 다른 담당의 ORM 모델을 import하지 않고 경량 테이블 참조로 조회한다.
section_completions, chapter_progress는 이 도메인이 쓴다.
"""

from dataclasses import dataclass

from sqlalchemy import column, exists, func, select, table, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

courses_t = table("courses", column("id"))
chapters_t = table("chapters", column("id"), column("course_id"), column("chapter_no"))
sections_t = table("sections", column("id"), column("chapter_id"), column("sort_order"))
enrollments_t = table("enrollments", column("user_id"), column("course_id"))
section_completions_t = table("section_completions", column("user_id"), column("section_id"))
chapter_progress_t = table(
    "chapter_progress", column("user_id"), column("chapter_id"), column("status"), column("completed_at")
)

CHAPTER_IN_PROGRESS = "IN_PROGRESS"
CHAPTER_COMPLETED = "COMPLETED"


@dataclass(frozen=True)
class SectionLocation:
    section_id: int
    chapter_id: int
    course_id: int


@dataclass(frozen=True)
class CourseProgressRow:
    section_ids: list[int]  # 학습 순서(단원 번호, 섹션 순서)
    completed_section_ids: list[int]  # 학습 순서
    total_chapters: int
    completed_chapter_ids: list[int]


def course_exists(db: Session, course_id: int) -> bool:
    return bool(db.scalar(select(exists().where(courses_t.c.id == course_id))))


def is_enrolled(db: Session, user_id: int, course_id: int) -> bool:
    return bool(
        db.scalar(
            select(
                exists().where(enrollments_t.c.user_id == user_id, enrollments_t.c.course_id == course_id)
            )
        )
    )


def get_section_location(db: Session, section_id: int) -> SectionLocation | None:
    row = db.execute(
        select(sections_t.c.id, chapters_t.c.id, chapters_t.c.course_id)
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .where(sections_t.c.id == section_id)
    ).first()
    return SectionLocation(*row) if row else None


def add_section_completion(db: Session, user_id: int, section_id: int) -> None:
    """이미 완료한 섹션이면 아무것도 하지 않는다. 처음 완료한 시각을 유지한다."""
    db.execute(
        insert(section_completions_t)
        .values(user_id=user_id, section_id=section_id)
        .on_conflict_do_nothing(index_elements=["user_id", "section_id"])
    )


def lock_chapter_progress(db: Session, user_id: int, chapter_id: int) -> str:
    """단원 진도 행을 만들고(없으면 IN_PROGRESS) 행 잠금을 건 뒤 상태를 돌려준다.

    같은 단원의 섹션 완료 요청이 동시에 와도 잠금 순서대로 완료 수를 세므로 단원 완료를 놓치지 않는다.
    """
    db.execute(
        insert(chapter_progress_t)
        .values(user_id=user_id, chapter_id=chapter_id, status=CHAPTER_IN_PROGRESS)
        .on_conflict_do_nothing(index_elements=["user_id", "chapter_id"])
    )
    return db.execute(
        select(chapter_progress_t.c.status)
        .where(chapter_progress_t.c.user_id == user_id, chapter_progress_t.c.chapter_id == chapter_id)
        .with_for_update()
    ).scalar_one()


def is_chapter_all_completed(db: Session, user_id: int, chapter_id: int) -> bool:
    remaining = db.scalar(
        select(func.count())
        .select_from(sections_t)
        .where(
            sections_t.c.chapter_id == chapter_id,
            ~exists().where(
                section_completions_t.c.user_id == user_id,
                section_completions_t.c.section_id == sections_t.c.id,
            ),
        )
    )
    return remaining == 0


def mark_chapter_completed(db: Session, user_id: int, chapter_id: int) -> None:
    db.execute(
        update(chapter_progress_t)
        .where(chapter_progress_t.c.user_id == user_id, chapter_progress_t.c.chapter_id == chapter_id)
        .values(status=CHAPTER_COMPLETED, completed_at=func.now())
    )


def get_course_progress(db: Session, user_id: int, course_id: int) -> CourseProgressRow:
    section_rows = db.execute(
        select(sections_t.c.id, section_completions_t.c.section_id.is_not(None))
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .outerjoin(
            section_completions_t,
            (section_completions_t.c.section_id == sections_t.c.id)
            & (section_completions_t.c.user_id == user_id),
        )
        .where(chapters_t.c.course_id == course_id)
        .order_by(chapters_t.c.chapter_no, sections_t.c.sort_order)
    ).all()
    total_chapters = db.scalar(
        select(func.count()).select_from(chapters_t).where(chapters_t.c.course_id == course_id)
    )
    completed_chapter_ids = db.scalars(
        select(chapter_progress_t.c.chapter_id)
        .join(chapters_t, chapters_t.c.id == chapter_progress_t.c.chapter_id)
        .where(
            chapter_progress_t.c.user_id == user_id,
            chapter_progress_t.c.status == CHAPTER_COMPLETED,
            chapters_t.c.course_id == course_id,
        )
        .order_by(chapter_progress_t.c.chapter_id)
    ).all()
    return CourseProgressRow(
        section_ids=[section_id for section_id, _ in section_rows],
        completed_section_ids=[section_id for section_id, done in section_rows if done],
        total_chapters=total_chapters or 0,
        completed_chapter_ids=list(completed_chapter_ids),
    )
