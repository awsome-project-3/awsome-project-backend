"""HTTP endpoints for the tutor domain."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.exceptions import validation_route
from app.db.session import get_db
from app.domains.tutor import service
from app.domains.tutor.errors import TutorErrorCode
from app.domains.tutor.schemas import (
    AnswerResponse,
    ConversationCreate,
    ConversationResponse,
    MessageCreate,
    MessageResponse,
)

router = APIRouter(
    prefix="/tutor-conversations",
    tags=["AI 튜터"],
    route_class=validation_route(TutorErrorCode.TUTOR_INVALID_REQUEST),
    responses={
        400: {"description": "운영 환경에서 HTTPS 필요"},
        401: {"description": "로그인하지 않음"},
        503: {"description": "인증 서비스 사용 불가"},
    },
)

Db = Annotated[Session, Depends(get_db)]
Student = Annotated[CurrentUser, Depends(require_student)]

OWN_CONVERSATION = {
    403: {"description": "수강생이 아니거나 본인의 대화가 아님"},
    404: {"description": "대화 없음"},
}


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="대화 시작",
    responses={403: {"description": "수강생이 아니거나 수강 중인 강의가 아님"}},
)
def start_conversation(
    payload: ConversationCreate, user: Student, db: Db
) -> ConversationResponse:
    return ConversationResponse.model_validate(
        service.start_conversation(db, user, payload.course_id)
    )


@router.post(
    "/{conversation_id}/messages",
    status_code=status.HTTP_201_CREATED,
    summary="질문 전송",
    responses=OWN_CONVERSATION
    | {
        400: {"description": "강의·단원·섹션 소속 불일치 또는 HTTPS 필요"},
        503: {"description": "모델 호출·자료 검색 실패 또는 인증 서비스 사용 불가"},
    },
)
async def send_message(
    conversation_id: UUID, payload: MessageCreate, user: Student, db: Db
) -> AnswerResponse:
    return await service.send_message(db, user, str(conversation_id), payload)


@router.get(
    "/{conversation_id}/messages",
    summary="대화 기록 조회",
    responses=OWN_CONVERSATION,
)
def list_messages(conversation_id: UUID, user: Student, db: Db) -> list[MessageResponse]:
    return [
        MessageResponse.model_validate(message)
        for message in service.list_messages(db, user, str(conversation_id))
    ]
