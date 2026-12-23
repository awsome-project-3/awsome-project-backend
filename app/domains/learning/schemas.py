"""학습 진도 API 응답."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class CourseProgressOut(BaseModel):
    course_id: int = Field(description="강의 ID")
    status: Literal["IN_PROGRESS", "COMPLETED"] = Field(
        description="수강 상태. IN_PROGRESS: 수강 중, COMPLETED: 강의의 모든 단원 완료"
    )
    completed_at: datetime | None = Field(description="수강 완료 시각. COMPLETED일 때만 값이 있음")
    total_sections: int = Field(description="강의의 전체 섹션 수")
    completed_sections: int = Field(description="완료한 섹션 수")
    completed_section_ids: list[int] = Field(description="완료한 섹션 ID 목록(학습 순서)")
    current_section_id: int | None = Field(
        description="현재 섹션. 학습 순서상 첫 미완료 섹션이며, 완료한 섹션과 이 섹션만 열 수 있음. 모두 완료했으면 null"
    )
    total_chapters: int = Field(description="강의의 전체 단원 수")
    completed_chapter_ids: list[int] = Field(
        description="완료한 단원 ID 목록. 단원의 모든 섹션을 완료하면 포함"
    )
    percent: int = Field(description="진도율(%). 완료 섹션 수 / 전체 섹션 수를 반올림한 정수", examples=[43])


class EnrollmentOut(BaseModel):
    course_id: int = Field(description="강의 ID")
    course_code: str = Field(description="강의 코드", examples=["AWS-SAA"])
    course_title: str = Field(description="강의 이름")
    enrolled_at: datetime = Field(description="수강 신청 시각")
    status: Literal["IN_PROGRESS", "COMPLETED"] = Field(
        description="수강 상태. IN_PROGRESS: 수강 중, COMPLETED: 강의의 모든 단원 완료"
    )
    completed_at: datetime | None = Field(description="수강 완료 시각. COMPLETED일 때만 값이 있음")
    total_sections: int = Field(description="강의의 전체 섹션 수")
    completed_sections: int = Field(description="완료한 섹션 수")
    percent: int = Field(description="진도율(%). 진도 조회 API의 percent와 같은 값", examples=[43])


class CourseOut(BaseModel):
    course_id: int = Field(description="강의 ID")
    course_code: str = Field(description="강의 코드", examples=["AWS-SAA"])
    course_title: str = Field(description="강의 이름")
    total_chapters: int = Field(description="강의의 전체 단원 수")
    total_sections: int = Field(description="강의의 전체 섹션 수")
    enrolled: bool = Field(description="로그인한 수강생의 수강 신청 여부")


class CourseListOut(BaseModel):
    items: list[CourseOut] = Field(description="수강 신청을 받는 강의 목록. 강의 ID 순")


class MyEnrollmentsOut(BaseModel):
    items: list[EnrollmentOut] = Field(description="수강 신청한 강의 목록. 최근 신청 순")


class ExamChapterScoreOut(BaseModel):
    chapter_id: int = Field(description="단원 ID")
    chapter_no: int = Field(description="단원 번호")
    total: int = Field(description="이 단원의 채점 문항 수")
    correct: int = Field(description="맞힌 문항 수. 미응답은 오답")


class CourseStatsOut(BaseModel):
    course_id: int = Field(description="강의 ID")
    tutor_question_count: int = Field(description="학습 중 AI 튜터에게 보낸 질문 수. 모의시험 중 질문은 제외")
    streak_days: int = Field(
        description=(
            "연속 학습일. 섹션을 완료한 날(한국 시간)이 오늘 또는 어제부터 하루도 빠짐없이 이어진 일수. "
            "어제까지 이어졌으면 오늘 아직 학습하지 않아도 유지. 끊겼으면 0"
        ),
        examples=[6],
    )
    last_studied_on: date | None = Field(description="마지막으로 섹션을 완료한 날(한국 시간). 없으면 null")
    practice_answered_count: int = Field(
        description="완료한 단원의 AI가 질문하기 답안 수. 재응시를 포함한 모든 풀이의 답안"
    )
    practice_correct_count: int = Field(description="practice_answered_count 중 정답 수")
    exam_session_id: str | None = Field(
        description="단원별 점수의 기준인 가장 최근에 끝난 모의시험 세션. 없으면 null"
    )
    exam_ended_at: datetime | None = Field(description="그 세션이 끝난 시각. 없으면 null")
    exam_chapter_scores: list[ExamChapterScoreOut] = Field(
        description="최근 모의시험의 단원별 채점 문항 수와 정답 수. 단원 번호 순. 응시 기록이 없으면 빈 목록"
    )
