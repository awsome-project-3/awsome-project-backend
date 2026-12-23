"""비전 관제 API.

- router: 응시 PC가 보내는 Heartbeat·상태 이벤트. 수강생 본인의 진행 중 세션만 받는다.
- admin_router: 관리자 관제 상태판·이벤트 이력. 강사는 403 AUTH_ADMIN_REQUIRED.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi import Path as PathParam
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_admin, require_student
from app.core.exceptions import error_responses, validation_route
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.exam.errors import ExamErrorCode
from app.domains.yolo import service
from app.domains.yolo.errors import YoloErrorCode
from app.domains.yolo.schemas import (
    HeartbeatIn,
    StateEventIn,
    YoloBoardOut,
    YoloEventListOut,
)

Db = Annotated[Session, Depends(get_db)]
Student = Annotated[CurrentUser, Depends(require_student)]
SessionId = Annotated[str, PathParam(description="응시 세션 ID(exam_session_id)", max_length=36)]

router = APIRouter(
    prefix="/exam-sessions/{session_id}",
    tags=["비전 관제"],
    route_class=validation_route(YoloErrorCode.YOLO_INVALID_REQUEST),
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        ExamErrorCode.EXAM_SESSION_NOT_FOUND,
        ExamErrorCode.EXAM_SESSION_CLOSED,
        YoloErrorCode.YOLO_INVALID_REQUEST,
    ),
)


@router.post(
    "/yolo-heartbeats",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="자리 확인 Heartbeat 전송",
    description=(
        "응시 PC가 10초마다 자리 확인 결과, 장치 상태, 모델 버전, FPS, 마지막 추론 시각을 보낸다. "
        "본인의 진행 중 세션만 받는다. 상태가 바뀌었으면 이벤트를 남긴다. 영상은 받지 않는다."
    ),
    responses=error_responses(YoloErrorCode.YOLO_UNKNOWN_MODEL_VERSION),
)
def send_heartbeat(session_id: SessionId, body: HeartbeatIn, db: Db, user: Student) -> None:
    service.record_heartbeat(db, user.id, session_id, body)


@router.post(
    "/yolo-events",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="자리·장치 상태 변경 이벤트 전송",
    description=(
        "자리 확인 결과나 장치 상태가 바뀌는 즉시 보낸다. 자리 비움 지속 시간은 이 이벤트의 발생 시각부터 센다. "
        "본인의 진행 중 세션만 받는다."
    ),
)
def send_state_event(session_id: SessionId, body: StateEventIn, db: Db, user: Student) -> None:
    service.record_state_event(db, user.id, session_id, body)


admin_router = APIRouter(
    prefix="/admin/yolo",
    tags=["비전 관제(관리자)"],
    dependencies=[Depends(require_admin)],
    route_class=validation_route(YoloErrorCode.YOLO_INVALID_REQUEST),
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_ADMIN_REQUIRED),
)


@admin_router.get(
    "/sessions",
    response_model=YoloBoardOut,
    summary="과목별 비전 관제 상태판",
    description=(
        "진행 중 응시 세션을 과목별로 묶어 서버 판정 상태를 반환한다. 종료된 세션은 빠진다. "
        "30초 수신 없음은 DISCONNECTED, 추론 시각 15초 넘게 갱신 없음은 INFERENCE_DOWN, "
        "자리 비움 10초 이상은 AWAY(빨강)로 판정한다. 화면은 5초마다 다시 조회한다."
    ),
)
def get_board(db: Db) -> YoloBoardOut:
    return service.get_board(db)


@admin_router.get(
    "/events",
    response_model=YoloEventListOut,
    summary="비전 상태 이벤트 이력",
    description="상태 이벤트를 최근 순으로 반환한다. session_id를 주면 그 세션만. 종료된 세션의 이력도 포함한다.",
)
def list_events(
    db: Db,
    session_id: Annotated[str | None, Query(description="응시 세션 ID", max_length=36)] = None,
    limit: Annotated[int, Query(ge=1, le=1000, description="최대 개수(관제 화면 기본 50, 더보기 팝업 1000)")] = 50,
) -> YoloEventListOut:
    return service.list_events(db, session_id, limit)
