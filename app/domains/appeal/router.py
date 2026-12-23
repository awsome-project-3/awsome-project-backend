"""이의신청 API: 학생 신청과 결과 조회, 강사 검토와 결정, 관리자 문항 정정."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_admin, require_instructor, require_student
from app.core.exceptions import error_responses, validation_route
from app.db.session import get_db
from app.domains.appeal import service
from app.domains.appeal.errors import AppealErrorCode
from app.domains.appeal.schemas import (
    AppealCorrectionCreate,
    AppealCorrectionReject,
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
Admin = Annotated[CurrentUser, Depends(require_admin)]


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


@router.get(
    "/corrections",
    summary="이의신청 처리 결과 조회",
    description="강사가 결정한 모든 이의신청. 문항 정정 대기 먼저, 오래된 순",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_ADMIN_REQUIRED),
)
def list_corrections(user: Admin, db: Db) -> AppealReviewList:
    return service.list_corrections(db)


@router.post(
    "/{appeal_id}/correction",
    status_code=status.HTTP_201_CREATED,
    summary="문항 정정",
    description="강사가 정한 정답과 입력한 해설을 문항에 반영하고 이력 저장."
    " 신청한 학생의 점수도 함께 정정. 같은 정답으로 정정을 기다리는 신청도 함께 완료",
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_ADMIN_REQUIRED,
        AppealErrorCode.APPEAL_NOT_FOUND,
        AppealErrorCode.APPEAL_NOT_WAITING_FIX,
        AppealErrorCode.APPEAL_INVALID_EXPLANATIONS,
        AppealErrorCode.APPEAL_INVALID_REQUEST,
    ),
)
def correct_question(
    appeal_id: int, payload: AppealCorrectionCreate, user: Admin, db: Db
) -> AppealReviewOut:
    return service.correct(db, user.id, appeal_id, payload)


@router.post(
    "/{appeal_id}/correction/rejection",
    status_code=status.HTTP_201_CREATED,
    summary="문항 정정 거절",
    description="강사가 승인한 정정을 사유와 함께 거절. 문항과 학생의 점수는 그대로 유지."
    " 같은 정답으로 정정을 기다리는 신청도 함께 거절",
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_ADMIN_REQUIRED,
        AppealErrorCode.APPEAL_NOT_FOUND,
        AppealErrorCode.APPEAL_NOT_WAITING_FIX,
        AppealErrorCode.APPEAL_INVALID_REQUEST,
    ),
)
def reject_correction(
    appeal_id: int, payload: AppealCorrectionReject, user: Admin, db: Db
) -> AppealReviewOut:
    return service.reject_correction(db, user.id, appeal_id, payload)


@router.post(
    "/{appeal_id}/decisions",
    status_code=status.HTTP_201_CREATED,
    summary="이의신청 결정",
    description="정정을 승인하면 관리자가 확인한 뒤 신청한 학생의 점수에 반영. 결정은 변경 불가",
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
