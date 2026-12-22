"""모의시험 API: 응시 시작."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi import Path as PathParam
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.exceptions import error_responses, validation_route
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.exam import service
from app.domains.exam.errors import ExamErrorCode
from app.domains.exam.schemas import ExamSessionOut, ExamSessionStartIn

router = APIRouter(
    tags=["모의시험"],
    route_class=validation_route(ExamErrorCode.EXAM_INVALID_REQUEST),
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_STUDENT_REQUIRED),
)

Db = Annotated[Session, Depends(get_db)]
User = Annotated[CurrentUser, Depends(require_student)]  # 강사·관리자는 403 AUTH_STUDENT_REQUIRED


@router.post(
    "/exams/{exam_id}/sessions",
    status_code=status.HTTP_201_CREATED,
    response_model=ExamSessionOut,
    summary="모의시험 응시 시작",
    description=(
        "카메라·자리 확인 결과를 받아 응시 세션을 만든다. 카메라가 꺼져 있거나(camera_status가 OK가 아님) "
        "자리 확인이 불가(seat_state UNKNOWN)하면 시작을 거부한다. 확인 시각(checked_at)은 30초 이내여야 한다. "
        "세션과 함께 비전 관제 초기 상태를 기록한다. 공개된 시험이고 수강 등록한 수강생만 시작할 수 있으며, "
        "시험마다 진행 중 세션은 하나다."
    ),
    responses=error_responses(
        ExamErrorCode.EXAM_NOT_FOUND,
        ExamErrorCode.EXAM_NOT_ENROLLED,
        ExamErrorCode.EXAM_CAMERA_REQUIRED,
        ExamErrorCode.EXAM_CAMERA_CHECK_EXPIRED,
        ExamErrorCode.EXAM_UNKNOWN_MODEL_VERSION,
        ExamErrorCode.EXAM_SESSION_IN_PROGRESS,
        ExamErrorCode.EXAM_INVALID_REQUEST,
    ),
)
def start_exam_session(
    exam_id: Annotated[int, PathParam(description="시험 ID")], body: ExamSessionStartIn, db: Db, user: User
) -> ExamSessionOut:
    return service.start_exam_session(db, user.id, exam_id, body.camera_check)
