"""학습하기 본문 API 응답."""

from pydantic import BaseModel, Field


class FigureOut(BaseModel):
    no: str = Field(description="그림 번호(단원-순번)", examples=["3-1"])
    caption: str = Field(description="그림 아래에 표시할 캡션")
    alt: str = Field(description="그림 내용을 설명하는 대체 텍스트")


class PageOut(BaseModel):
    no: int = Field(description="쪽 번호(1부터)")
    title: str = Field(description="쪽 제목(`##` 제목)")
    markdown: str = Field(description="`##` 제목 줄을 뺀 쪽 본문(Markdown). 그림은 ```mermaid 블록 그대로 포함")
    figures: list[FigureOut] = Field(description="이 쪽에 들어 있는 그림. 본문의 mermaid 블록 순서와 같음")


class SectionSummaryOut(BaseModel):
    id: int = Field(description="섹션 ID")
    task: str = Field(description="화면 번호(단원.섹션)", examples=["3.2"])
    title: str = Field(description="섹션 이름(번호 제외)")
    subtitle: str | None = Field(description="부제. 본문이 없으면 null")
    summary: str | None = Field(description="한 문장 요약. 본문이 없으면 null")
    estimated_minutes: int | None = Field(description="예상 학습 시간(분). 본문이 없으면 null")
    page_titles: list[str] = Field(description="쪽 제목 목록")
    has_content: bool = Field(description="본문 준비 여부. false면 본문 조회 시 404 CONTENT_NOT_READY")
    locked: bool = Field(
        description="잠김 여부. 이전 섹션을 모두 완료하지 않았으면 true이고 본문 조회 시 403 CONTENT_SECTION_LOCKED"
    )


class ChapterOut(BaseModel):
    id: int = Field(description="단원 ID")
    chapter_no: int = Field(description="단원 번호")
    title: str = Field(description="단원 이름")
    sections: list[SectionSummaryOut] = Field(description="섹션 목록(순서대로)")


class CourseChaptersOut(BaseModel):
    course_id: int = Field(description="강의 ID")
    course_code: str = Field(description="강의 코드", examples=["AWS-SAA"])
    course_title: str = Field(description="강의 이름")
    chapters: list[ChapterOut] = Field(description="단원 목록(단원 번호순)")


class SectionContentOut(BaseModel):
    id: int = Field(description="섹션 ID")
    course_id: int = Field(description="강의 ID")
    chapter_id: int = Field(description="단원 ID")
    chapter_no: int = Field(description="단원 번호")
    chapter_title: str = Field(description="단원 이름")
    task: str = Field(description="화면 번호(단원.섹션)", examples=["3.2"])
    title: str = Field(description="섹션 이름(번호 제외)")
    subtitle: str | None = Field(description="부제")
    summary: str = Field(description="한 문장 요약")
    objectives: list[str] = Field(description="학습 목표")
    estimated_minutes: int = Field(description="예상 학습 시간(분)")
    references: list[str] = Field(description="근거로 삼은 AWS 공식 문서 URL")
    intro: str = Field(description="첫 쪽 앞의 도입 문단(Markdown)")
    pages: list[PageOut] = Field(description="`##` 단위 쪽 목록")
    prev_section_id: int | None = Field(description="이전 섹션 ID. 첫 섹션이면 null")
    next_section_id: int | None = Field(description="다음 섹션 ID. 마지막 섹션이면 null")
