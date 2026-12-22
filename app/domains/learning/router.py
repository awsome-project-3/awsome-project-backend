"""학습 진도 API: 섹션 완료 기록과 강의별 진도 조회."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi import Path as PathParam
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.exceptions import error_responses
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.learning import service
from app.domains.learning.errors import LearningErrorCode
from app.domains.learning.schemas import CourseProgressOut

router = APIRouter(
    tags=["학습 진도"],
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        LearningErrorCode.LEARNING_NOT_ENROLLED,
    ),
)

Db = Annotated[Session, Depends(get_db)]
User = Annotated[CurrentUser, Depends(require_student)]  # 강사·관리자는 403 AUTH_STUDENT_REQUIRED


@router.get(
    "/courses/{course_id}/progress",
    response_model=CourseProgressOut,
    summary="강의 진도 조회",
    description="로그인한 수강생의 강의별 완료 섹션·완료 단원과 진도율을 반환. 수강 등록한 수강생만 조회 가능.",
    responses=error_responses(LearningErrorCode.LEARNING_COURSE_NOT_FOUND),
)
def get_course_progress(
    course_id: Annotated[int, PathParam(description="강의 ID")], db: Db, user: User
) -> CourseProgressOut:
    return service.get_course_progress(db, user.id, course_id)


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
        LearningErrorCode.LEARNING_SECTION_NOT_FOUND, LearningErrorCode.LEARNING_SECTION_LOCKED
    ),
)
def complete_section(
    section_id: Annotated[int, PathParam(description="섹션 ID")], db: Db, user: User
) -> CourseProgressOut:
    return service.complete_section(db, user.id, section_id)
