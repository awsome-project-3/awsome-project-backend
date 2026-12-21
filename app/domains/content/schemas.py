"""학습하기 본문 API 응답."""

from pydantic import BaseModel


class FigureOut(BaseModel):
    no: str  # 그림 번호, 예: "3-1"
    caption: str
    alt: str


class PageOut(BaseModel):
    no: int
    title: str
    markdown: str  # `##` 제목 줄을 뺀 본문. 그림은 ```mermaid 블록 그대로
    figures: list[FigureOut]


class SectionSummaryOut(BaseModel):
    id: int
    task: str  # 예: "3.2"
    title: str
    subtitle: str | None
    summary: str | None
    estimated_minutes: int | None
    page_titles: list[str]
    has_content: bool  # False면 본문 파일이 아직 없다


class ChapterOut(BaseModel):
    id: int
    chapter_no: int
    title: str
    sections: list[SectionSummaryOut]


class CourseChaptersOut(BaseModel):
    course_id: int
    course_code: str
    course_title: str
    chapters: list[ChapterOut]


class SectionContentOut(BaseModel):
    id: int
    course_id: int
    chapter_id: int
    chapter_no: int
    chapter_title: str
    task: str
    title: str
    subtitle: str | None
    summary: str
    objectives: list[str]
    estimated_minutes: int
    references: list[str]
    intro: str  # 첫 `##` 앞의 도입 문단(Markdown)
    pages: list[PageOut]
    prev_section_id: int | None
    next_section_id: int | None
