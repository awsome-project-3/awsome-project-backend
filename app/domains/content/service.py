"""학습하기 본문 조회 규칙.

- 단원·섹션 구조와 이름은 DB(chapters, sections)가 기준이다.
- 본문은 content/<강의 코드 소문자>/chapter-N/*.md 원본을 읽는다. RAG에 적재하는 것과 같은 파일이다.
- DB 섹션과 본문 파일은 task(단원 번호.섹션 순서)로 연결한다.
- 학생은 수강 등록한 강의, 관리자는 모든 강의를 볼 수 있다. 강사는 학습하기를 이용할 수 없다.
"""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.api.dependencies import CurrentUser
from app.core.exceptions import AppException
from app.domains.content.errors import ContentErrorCode
from app.domains.content.repository import CourseRow, SectionRow
from app.domains.content.schemas import (
    ChapterOut,
    CourseChaptersOut,
    FigureOut,
    PageOut,
    SectionContentOut,
    SectionSummaryOut,
)
from app.domains.rag.pipeline.course_content import (
    ContentError,
    Section,
    load_course,
    split_pages,
)

log = logging.getLogger(__name__)

DEFAULT_CONTENT_ROOT = Path(__file__).resolve().parents[3] / "content"


class Curriculum(Protocol):
    def get_course(self, course_id: int) -> CourseRow | None: ...
    def list_sections(self, course_id: int) -> list[SectionRow]: ...
    def get_section_course_id(self, section_id: int) -> int | None: ...
    def is_enrolled(self, user_id: int, course_id: int) -> bool: ...


@lru_cache(maxsize=8)
def _load_sections(course_dir: str) -> dict[str, Section]:
    """강의 폴더의 본문을 task별로 읽는다. 원본은 배포 단위로만 바뀌므로 프로세스 안에서 캐시한다."""
    path = Path(course_dir)
    if not path.is_dir():
        return {}
    return {s.task: s for s in load_course(path)}


class ContentService:
    def __init__(self, curriculum: Curriculum, content_root: Path = DEFAULT_CONTENT_ROOT) -> None:
        self._db = curriculum
        self._root = content_root

    # ------------------------------------------------------------------ 공통

    def _course(self, course_id: int, user: CurrentUser) -> CourseRow:
        course = self._db.get_course(course_id)
        if course is None:
            raise AppException(ContentErrorCode.CONTENT_COURSE_NOT_FOUND)
        allowed = (
            user.role == "ADMIN"
            or (user.role == "STUDENT" and self._db.is_enrolled(user.id, course_id))
        )
        if not allowed:
            raise AppException(ContentErrorCode.CONTENT_ACCESS_DENIED)
        return course

    def _sections(self, course: CourseRow) -> dict[str, Section]:
        try:
            return _load_sections(str(self._root / course.code.lower()))
        except ContentError as exc:
            log.error("content.load_failed course=%s error=%s", course.code, exc)
            raise AppException(ContentErrorCode.CONTENT_UNAVAILABLE) from exc

    # ------------------------------------------------------------------ 목차

    def get_chapters(self, course_id: int, user: CurrentUser) -> CourseChaptersOut:
        course = self._course(course_id, user)
        files = self._sections(course)
        chapters: dict[int, ChapterOut] = {}
        for row in self._db.list_sections(course_id):
            chapter = chapters.setdefault(
                row.chapter_id, ChapterOut(id=row.chapter_id, chapter_no=row.chapter_no, title=row.chapter_title, sections=[])
            )
            src = files.get(row.task)
            chapter.sections.append(
                SectionSummaryOut(
                    id=row.id,
                    task=row.task,
                    title=row.title,
                    subtitle=src.meta.get("subtitle") if src else None,
                    summary=src.meta["summary"] if src else None,
                    estimated_minutes=int(src.meta["estimated_minutes"]) if src else None,
                    page_titles=[p.title for p in split_pages(src)[1]] if src else [],
                    has_content=src is not None,
                )
            )
        return CourseChaptersOut(
            course_id=course.id, course_code=course.code, course_title=course.title, chapters=list(chapters.values())
        )

    # ------------------------------------------------------------------ 본문

    def get_section(self, section_id: int, user: CurrentUser) -> SectionContentOut:
        course_id = self._db.get_section_course_id(section_id)
        if course_id is None:
            raise AppException(ContentErrorCode.CONTENT_SECTION_NOT_FOUND)
        course = self._course(course_id, user)
        rows = self._db.list_sections(course_id)
        index = next(i for i, r in enumerate(rows) if r.id == section_id)
        row = rows[index]
        src = self._sections(course).get(row.task)
        if src is None:
            raise AppException(ContentErrorCode.CONTENT_NOT_READY)
        intro, pages = split_pages(src)
        return SectionContentOut(
            id=row.id,
            course_id=course_id,
            chapter_id=row.chapter_id,
            chapter_no=row.chapter_no,
            chapter_title=row.chapter_title,
            task=row.task,
            title=row.title,
            subtitle=src.meta.get("subtitle"),
            summary=src.meta["summary"],
            objectives=list(src.meta["objectives"]),
            estimated_minutes=int(src.meta["estimated_minutes"]),
            references=list(src.meta.get("references") or []),
            intro=intro,
            pages=[
                PageOut(
                    no=p.no,
                    title=p.title,
                    markdown=p.markdown,
                    figures=[FigureOut(no=f.no, caption=f.caption, alt=f.alt) for f in p.figures],
                )
                for p in pages
            ],
            prev_section_id=rows[index - 1].id if index > 0 else None,
            next_section_id=rows[index + 1].id if index + 1 < len(rows) else None,
        )
