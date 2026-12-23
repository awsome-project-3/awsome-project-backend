"""학습 진도 API 응답."""

from datetime import datetime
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
