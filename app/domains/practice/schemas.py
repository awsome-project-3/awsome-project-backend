"""AI가 질문하기 API 요청·응답."""

from datetime import datetime

from pydantic import BaseModel, Field


class PracticeSetCreate(BaseModel):
    chapter_id: int = Field(description="완료한 단원 ID")


class PracticeAnswerCreate(BaseModel):
    question_id: int
    option_id: int = Field(description="고른 선택지 ID")


class PracticeOptionOut(BaseModel):
    id: int
    label: int = Field(description="선택지 번호 (1~4)")
    body: str


class OptionExplanationOut(BaseModel):
    option_id: int
    explanation: str | None


class PracticeSourceOut(BaseModel):
    section_id: int
    section_no: str = Field(description="단원과 섹션 번호", examples=["1.2"])
    section_title: str
    heading: str | None = Field(description="근거가 있는 소제목")


class PracticeAnswerOut(BaseModel):
    id: int = Field(description="풀이 ID")
    selected_option_id: int
    correct_option_id: int
    is_correct: bool
    explanations: list[OptionExplanationOut] = Field(description="선택지별 해설")
    sources: list[PracticeSourceOut] = Field(description="문제의 근거 학습 자료")
    answered_at: datetime


class PracticeQuestionOut(BaseModel):
    id: int
    stem: str
    options: list[PracticeOptionOut]
    answer: PracticeAnswerOut | None = Field(
        description="채점 결과와 해설. 답을 제출하기 전에는 null"
    )


class PracticeSetSummaryOut(BaseModel):
    id: int
    chapter_id: int
    total: int = Field(description="문제 수")
    correct_count: int = Field(description="맞힌 문제 수")
    finished_at: datetime | None = Field(description="모든 문제를 푼 시각. 푸는 중이면 null")


class PracticeSetOut(BaseModel):
    id: int
    chapter_id: int
    chapter_no: int
    chapter_title: str
    total: int = Field(description="문제 수")
    answered_count: int = Field(description="답을 제출한 문제 수")
    correct_count: int = Field(description="맞힌 문제 수")
    finished_at: datetime | None = Field(description="모든 문제를 푼 시각. 푸는 중이면 null")
    questions: list[PracticeQuestionOut]
