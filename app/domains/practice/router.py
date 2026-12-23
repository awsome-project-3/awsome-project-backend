"""AI가 질문하기 API: 문제 풀이 시작, 조회, 답안 제출."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.exceptions import error_responses, validation_route
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.practice import service
from app.domains.practice.errors import PracticeErrorCode
from app.domains.practice.schemas import (
    PracticeAnswerCreate,
    PracticeSetCreate,
    PracticeSetOut,
    PracticeSetSummaryOut,
)

router = APIRouter(
    prefix="/practice-sets",
    tags=["AI가 질문하기"],
    route_class=validation_route(PracticeErrorCode.PRACTICE_INVALID_REQUEST),
)

Db = Annotated[Session, Depends(get_db)]
Student = Annotated[CurrentUser, Depends(require_student)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="문제 풀이 시작",
    description="완료한 단원의 문제 3개 반환. 풀던 문제가 있으면 이어서 반환",
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        PracticeErrorCode.PRACTICE_CHAPTER_NOT_COMPLETED,
        PracticeErrorCode.PRACTICE_NO_QUESTIONS,
        PracticeErrorCode.PRACTICE_EXAM_IN_PROGRESS,
        PracticeErrorCode.PRACTICE_INVALID_REQUEST,
    ),
)
def start_practice_set(payload: PracticeSetCreate, user: Student, db: Db) -> PracticeSetOut:
    return service.start_set(db, user.id, payload.chapter_id)


@router.get(
    "",
    summary="단원별 최근 풀이 조회",
    description="단원마다 가장 최근에 끝낸 풀이와 푸는 중인 풀이. 문제와 정답은 제외",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_STUDENT_REQUIRED),
)
def list_practice_sets(user: Student, db: Db) -> list[PracticeSetSummaryOut]:
    return service.list_latest_sets(db, user.id)


@router.get(
    "/{practice_set_id}",
    summary="문제 풀이 조회",
    description="답을 제출한 문제에만 정답과 해설 포함",
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        PracticeErrorCode.PRACTICE_SET_NOT_FOUND,
        PracticeErrorCode.PRACTICE_EXAM_IN_PROGRESS,
        PracticeErrorCode.PRACTICE_INVALID_REQUEST,
    ),
)
def get_practice_set(practice_set_id: int, user: Student, db: Db) -> PracticeSetOut:
    return service.get_set(db, user.id, practice_set_id)


@router.post(
    "/{practice_set_id}/answers",
    status_code=status.HTTP_201_CREATED,
    summary="답안 제출과 채점",
    description="문제 하나를 채점하고 채점 결과, 해설, 근거를 포함한 풀이 전체 반환. 제출한 답은 변경 불가",
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        PracticeErrorCode.PRACTICE_SET_NOT_FOUND,
        PracticeErrorCode.PRACTICE_ALREADY_ANSWERED,
        PracticeErrorCode.PRACTICE_EXAM_IN_PROGRESS,
        PracticeErrorCode.PRACTICE_INVALID_REQUEST,
        PracticeErrorCode.PRACTICE_INVALID_ANSWER,
    ),
)
def submit_practice_answer(
    practice_set_id: int, payload: PracticeAnswerCreate, user: Student, db: Db
) -> PracticeSetOut:
    return service.submit_answer(db, user.id, practice_set_id, payload)
