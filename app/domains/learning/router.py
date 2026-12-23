"""수강·학습 진도 API: 강의 목록, 수강 신청, 내 수강 목록, 섹션 완료 기록, 강의별 진도·학습 통계 조회."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi import Path as PathParam
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.exceptions import error_responses
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.learning import service
from app.domains.learning.errors import LearningErrorCode
from app.domains.learning.schemas import (
    CourseListOut,
    CourseProgressOut,
    CourseStatsOut,
    EnrollmentOut,
    MyEnrollmentsOut,
)

router = APIRouter(
    tags=["학습 진도"],
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_STUDENT_REQUIRED),
)

Db = Annotated[Session, Depends(get_db)]
User = Annotated[CurrentUser, Depends(require_student)]  # 강사·관리자는 403 AUTH_STUDENT_REQUIRED


@router.get(
    "/courses",
    response_model=CourseListOut,
    summary="강의 목록 조회",
    description=(
        "수강 신청을 받는 강의(ACTIVE)를 강의 ID 순으로 반환. 강의마다 단원·섹션 수와 로그인한 수강생의 수강 신청 여부 포함. "
        "ACTIVE가 아닌 강의는 수강 중이어도 포함하지 않으며 내 수강 목록에서 조회. "
        "keyword를 주면 강의 이름 또는 코드에 검색어가 포함된 강의만 반환(대소문자 구분 없음, 앞뒤 공백 무시)."
    ),
)
def list_courses(
    db: Db,
    user: User,
    keyword: Annotated[
        str | None, Query(max_length=100, description="검색어. 강의 이름·코드 부분 일치. 생략하면 전체")
    ] = None,
) -> CourseListOut:
    return service.list_courses(db, user.id, keyword)


@router.post(
    "/courses/{course_id}/enrollment",
    status_code=status.HTTP_201_CREATED,
    response_model=EnrollmentOut,
    summary="수강 신청",
    description=(
        "로그인한 수강생을 강의에 수강 등록하고 수강 정보를 반환. 신청을 받는 강의(ACTIVE)만 가능. "
        "등록 후 목차·본문·진도 API를 쓸 수 있음. 이미 신청한 강의면 409."
    ),
    responses=error_responses(
        LearningErrorCode.LEARNING_COURSE_NOT_FOUND, LearningErrorCode.LEARNING_ALREADY_ENROLLED
    ),
)
def enroll(course_id: Annotated[int, PathParam(description="강의 ID")], db: Db, user: User) -> EnrollmentOut:
    return service.enroll(db, user.id, course_id)


@router.get(
    "/enrollments/me",
    response_model=MyEnrollmentsOut,
    summary="내 수강 목록 조회",
    description="로그인한 수강생이 수강 신청한 강의만 최근 신청 순으로 반환. 강의마다 수강 상태와 진도율 포함.",
)
def list_my_enrollments(db: Db, user: User) -> MyEnrollmentsOut:
    return service.list_my_enrollments(db, user.id)


@router.get(
    "/courses/{course_id}/progress",
    response_model=CourseProgressOut,
    summary="강의 진도 조회",
    description="로그인한 수강생의 강의별 완료 섹션·완료 단원과 진도율을 반환. 수강 등록한 수강생만 조회 가능.",
    # 라우트의 403 항목이 라우터의 403 항목을 덮어쓰므로 AUTH_STUDENT_REQUIRED를 다시 적는다
    responses=error_responses(
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        LearningErrorCode.LEARNING_COURSE_NOT_FOUND,
        LearningErrorCode.LEARNING_NOT_ENROLLED,
    ),
)
def get_course_progress(
    course_id: Annotated[int, PathParam(description="강의 ID")], db: Db, user: User
) -> CourseProgressOut:
    return service.get_course_progress(db, user.id, course_id)


@router.get(
    "/courses/{course_id}/stats",
    response_model=CourseStatsOut,
    summary="강의 학습 통계 조회",
    description=(
        "진도 보기 화면용 학습 통계. 학습 중 AI 튜터 질문 수, 연속 학습일(섹션 완료일 기준, 한국 시간), 마지막 학습일. "
        "수강 등록한 수강생만 조회 가능."
    ),
    responses=error_responses(
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        LearningErrorCode.LEARNING_COURSE_NOT_FOUND,
        LearningErrorCode.LEARNING_NOT_ENROLLED,
    ),
)
def get_course_stats(
    course_id: Annotated[int, PathParam(description="강의 ID")], db: Db, user: User
) -> CourseStatsOut:
    return service.get_course_stats(db, user.id, course_id)


@router.post(
    "/sections/{section_id}/completion",
    response_model=CourseProgressOut,
    summary="섹션 완료 기록",
    description=(
        "섹션을 완료로 기록하고 갱신된 강의 진도를 반환. 이미 완료한 섹션이면 기록을 바꾸지 않고 현재 진도를 반환. "
        "단원의 모든 섹션을 완료하면 단원도 완료로 기록. 섹션은 순서대로만 완료 가능(완료한 섹션과 현재 섹션). "
        "수강 등록한 수강생만 기록 가능."
    ),
    responses=error_responses(
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        LearningErrorCode.LEARNING_SECTION_NOT_FOUND,
        LearningErrorCode.LEARNING_NOT_ENROLLED,
        LearningErrorCode.LEARNING_SECTION_LOCKED,
    ),
)
def complete_section(
    section_id: Annotated[int, PathParam(description="섹션 ID")], db: Db, user: User
) -> CourseProgressOut:
    return service.complete_section(db, user.id, section_id)
