"""이의신청 API: 학생 신청과 결과 조회, 강사 검토와 결정."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_instructor, require_student
from app.core.exceptions import error_responses, validation_route
from app.db.session import get_db
from app.domains.appeal import service
from app.domains.appeal.errors import AppealErrorCode
from app.domains.appeal.schemas import (
    AppealCreate,
    AppealDecisionCreate,
    AppealOut,
    AppealReviewList,
    AppealReviewOut,
)
from app.domains.auth.errors import AuthErrorCode

router = APIRouter(
    prefix="/appeals",
    tags=["이의신청"],
    route_class=validation_route(AppealErrorCode.APPEAL_INVALID_REQUEST),
)

Db = Annotated[Session, Depends(get_db)]
Student = Annotated[CurrentUser, Depends(require_student)]
Instructor = Annotated[CurrentUser, Depends(require_instructor)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="이의신청",
    description="본인이 제출한 답에 한 번만 신청 가능. AI 재평가 후 강사 결정을 기다림",
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        AppealErrorCode.APPEAL_ANSWER_NOT_FOUND,
        AppealErrorCode.APPEAL_ALREADY_EXISTS,
        AppealErrorCode.APPEAL_INVALID_REQUEST,
    ),
)
def create_appeal(payload: AppealCreate, user: Student, db: Db) -> AppealOut:
    return service.create_appeal(db, user.id, payload)


@router.get(
    "/me",
    summary="내 이의신청 조회",
    description="최신순. 강사가 결정하면 결정과 사유 포함",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_STUDENT_REQUIRED),
)
def list_my_appeals(user: Student, db: Db) -> list[AppealOut]:
    return service.list_my_appeals(db, user.id)


@router.get(
    "",
    summary="담당 강의의 이의신청 조회",
    description="문제, 제출한 답, AI 재평가 의견 포함",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_INSTRUCTOR_REQUIRED),
)
def list_appeals(user: Instructor, db: Db) -> AppealReviewList:
    return service.list_reviews(db, user.id)


@router.post(
    "/{appeal_id}/decisions",
    status_code=status.HTTP_201_CREATED,
    summary="이의신청 결정",
    description="정정을 승인하면 신청한 학생의 점수만 정정. 결정은 변경 불가",
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_INSTRUCTOR_REQUIRED,
        AppealErrorCode.APPEAL_NOT_FOUND,
        AppealErrorCode.APPEAL_ALREADY_DECIDED,
        AppealErrorCode.APPEAL_INVALID_CORRECTION,
        AppealErrorCode.APPEAL_INVALID_REQUEST,
    ),
)
def decide_appeal(
    appeal_id: int, payload: AppealDecisionCreate, user: Instructor, db: Db
) -> AppealReviewOut:
    return service.decide(db, user.id, appeal_id, payload)
