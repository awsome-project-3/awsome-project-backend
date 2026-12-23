"""모의시험 API: 시험 목록, 응시 시작, 문제 조회·답안 저장, 제출·채점, 결과 조회."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi import Path as PathParam
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.exceptions import error_responses, validation_route
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.exam import service
from app.domains.exam.answer_store import AnswerStore, get_answer_store
from app.domains.exam.errors import ExamErrorCode
from app.domains.exam.schemas import (
    AnswerSaveIn,
    AnswerSaveOut,
    ExamListOut,
    ExamResultOut,
    ExamResultSummaryOut,
    ExamSessionDetailOut,
    ExamSessionOut,
    ExamSessionStartIn,
)

router = APIRouter(
    tags=["모의시험"],
    route_class=validation_route(ExamErrorCode.EXAM_INVALID_REQUEST),
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        ExamErrorCode.EXAM_ANSWER_STORE_UNAVAILABLE,
    ),
)

Db = Annotated[Session, Depends(get_db)]
Store = Annotated[AnswerStore, Depends(get_answer_store)]
User = Annotated[CurrentUser, Depends(require_student)]  # 강사·관리자는 403 AUTH_STUDENT_REQUIRED
SessionId = Annotated[str, PathParam(description="응시 세션 ID(UUID)", max_length=36)]


@router.get(
    "/exams",
    response_model=ExamListOut,
    summary="응시할 수 있는 모의시험 목록",
    description=(
        "수강 등록한 강의의 공개 시험과 내 진행 중 세션, 가장 최근 결과를 반환한다. "
        "강의를 모두 수강하지 않은 시험도 목록에 넣고 course_completed=false로 표시한다. "
        "시간이 지난 진행 중 세션은 이때 TIMED_OUT으로 닫고 채점한다."
    ),
)
def list_exams(db: Db, store: Store, user: User) -> ExamListOut:
    return service.list_exams(db, store, user.id)


@router.post(
    "/exams/{exam_id}/sessions",
    status_code=status.HTTP_201_CREATED,
    response_model=ExamSessionOut,
    summary="모의시험 응시 시작",
    description=(
        "카메라·자리 확인 결과를 받아 응시 세션을 만든다. 카메라가 꺼져 있거나(camera_status가 OK가 아님) "
        "자리 확인이 불가(seat_state UNKNOWN)하면 시작을 거부한다. 확인 시각(checked_at)은 30초 이내여야 한다. "
        "세션과 함께 비전 관제 초기 상태를 기록한다. 공개된 시험이고 강의를 모두 수강한 수강생만 시작할 수 있으며, "
        "시험마다 진행 중 세션은 하나다."
    ),
    responses=error_responses(
        ExamErrorCode.EXAM_NOT_FOUND,
        ExamErrorCode.EXAM_NOT_ENROLLED,
        ExamErrorCode.EXAM_COURSE_NOT_COMPLETED,
        ExamErrorCode.EXAM_CAMERA_REQUIRED,
        ExamErrorCode.EXAM_CAMERA_CHECK_EXPIRED,
        ExamErrorCode.EXAM_UNKNOWN_MODEL_VERSION,
        ExamErrorCode.EXAM_SESSION_IN_PROGRESS,
        ExamErrorCode.EXAM_INVALID_REQUEST,
    ),
)
def start_exam_session(
    exam_id: Annotated[int, PathParam(description="시험 ID")],
    body: ExamSessionStartIn,
    db: Db,
    store: Store,
    user: User,
) -> ExamSessionOut:
    return service.start_exam_session(db, store, user.id, exam_id, body.camera_check)


@router.get(
    "/exam-sessions/{session_id}",
    response_model=ExamSessionDetailOut,
    summary="응시 중 문제·저장된 답안 조회",
    description=(
        "본인 세션의 문항(정답·해설·채점 여부 제외), Redis에 저장된 답안, 남은 시간을 반환한다. "
        "새로고침 후 답안 복원에 쓴다. 시간이 지났으면 TIMED_OUT으로 닫고 문항 없이 상태만 반환한다."
    ),
    responses=error_responses(ExamErrorCode.EXAM_SESSION_NOT_FOUND),
)
def get_exam_session(session_id: SessionId, db: Db, store: Store, user: User) -> ExamSessionDetailOut:
    return service.get_session_detail(db, store, user.id, session_id)


@router.patch(
    "/exam-sessions/{session_id}/answers",
    response_model=AnswerSaveOut,
    summary="문항별 답안 저장",
    description=(
        "문항 하나의 답을 Redis에 저장한다. 같은 문항을 다시 보내면 덮어쓰고, 빈 목록이면 답을 지운다. "
        "문항이 시험에 속하고 선택지가 문항에 속해야 하며, 골라야 하는 수(select_count)보다 많이 고를 수 없다."
    ),
    responses=error_responses(
        ExamErrorCode.EXAM_SESSION_NOT_FOUND,
        ExamErrorCode.EXAM_SESSION_CLOSED,
        ExamErrorCode.EXAM_INVALID_ANSWER,
        ExamErrorCode.EXAM_INVALID_REQUEST,
    ),
)
def save_answer(
    session_id: SessionId, body: AnswerSaveIn, db: Db, store: Store, user: User
) -> AnswerSaveOut:
    return service.save_answer(db, store, user.id, session_id, body)


@router.post(
    "/exam-sessions/{session_id}/submit",
    response_model=ExamResultSummaryOut,
    summary="모의시험 제출·채점",
    description=(
        "Redis의 답안을 exam_answers에 옮기고 채점한 뒤 세션을 닫는다. 미응답은 오답이다. "
        "제한 시간이 지난 뒤의 제출은 TIMED_OUT으로 채점한다. 이미 끝난 세션이면 그 결과를 그대로 반환한다."
    ),
    responses=error_responses(ExamErrorCode.EXAM_SESSION_NOT_FOUND),
)
def submit_exam_session(session_id: SessionId, db: Db, store: Store, user: User) -> ExamResultSummaryOut:
    return service.submit(db, store, user.id, session_id)


@router.get(
    "/exam-sessions/{session_id}/result",
    response_model=ExamResultOut,
    summary="모의시험 결과 조회",
    description="끝난 본인 세션의 점수, 합격 여부, 문항별 정답·해설을 반환한다.",
    responses=error_responses(ExamErrorCode.EXAM_SESSION_NOT_FOUND, ExamErrorCode.EXAM_RESULT_NOT_READY),
)
def get_exam_result(session_id: SessionId, db: Db, store: Store, user: User) -> ExamResultOut:
    return service.get_result(db, store, user.id, session_id)
