"""Business rules for the tutor domain."""

import uuid

from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.core.exceptions import AppException
from app.domains.harness.gateway import HarnessContext
from app.domains.harness.guardrails import mask_personal_info
from app.domains.harness.llm import LlmError
from app.domains.harness.service import get_blocks
from app.domains.learning.service import accessible_section_ids
from app.domains.tutor import repository
from app.domains.tutor.errors import TutorErrorCode
from app.domains.tutor.graph import (
    SOURCES_HEADING,
    SearchUnavailable,
    TutorContext,
    run_tutor,
)
from app.domains.tutor.materials import MaterialsRejected
from app.domains.tutor.models import MessageCitation, TutorMessage, TutorThread
from app.domains.tutor.schemas import MessageCreate, MessageResponse

# 직전 질문과 답변. 요청당 토큰 상한 때문에 1회분만 전달
HISTORY_LIMIT = 2


def start_conversation(db: Session, user: CurrentUser, course_id: int) -> TutorThread:
    if not repository.is_enrolled(db, user.id, course_id):
        raise AppException(TutorErrorCode.TUTOR_NOT_ENROLLED)

    exam_session_id = repository.get_active_exam_session_id(db, user.id)
    thread = TutorThread(
        id=str(uuid.uuid4()),
        user_id=user.id,
        course_id=course_id,
        exam_session_id=exam_session_id,
        mode="EXAM" if exam_session_id else "LEARNING",
    )
    db.add(thread)
    db.commit()
    return thread


def list_messages(
    db: Session, user: CurrentUser, conversation_id: str
) -> list[MessageResponse]:
    thread = _get_own_thread(db, user, conversation_id)
    messages = repository.list_messages(db, thread.id)
    # 차단 이벤트는 질문 메시지에 연결되지만 신고 화면은 답변에 표시하므로 요청 ID로 연결
    blocks = get_blocks(
        db,
        [
            message.request_id
            for message in messages
            if message.role == "ASSISTANT" and message.harness_result == "BLOCKED"
        ],
    )
    material_ids = repository.get_cited_message_ids(db, thread.id)
    responses = []
    for message in messages:
        response = MessageResponse.model_validate(message)
        if message.role == "ASSISTANT":
            response.answer_source = _get_answer_source(
                message.content, message.id in material_ids
            )
        if message.role == "ASSISTANT" and message.request_id in blocks:
            block = blocks[message.request_id]
            response.harness_event_id = block.event_id
            response.rule_code = block.rule_code
            response.block_report_id = block.report_id
        responses.append(response)
    return responses


async def send_message(
    db: Session, user: CurrentUser, conversation_id: str, payload: MessageCreate
) -> MessageResponse:
    thread = _get_own_thread(db, user, conversation_id)
    # 대화를 시작한 뒤 시험에 들어갈 수 있어 질문마다 다시 확인
    exam_session_id = repository.get_active_exam_session_id(db, user.id)
    # 모의시험은 학습 순서와 관계없이 전 단원에서 출제되므로 잠금을 확인하지 않음
    if exam_session_id is None:
        _check_section_open(db, user.id, thread.course_id, payload)
    request_id = str(uuid.uuid4())
    history = [
        {"role": message.role.lower(), "content": message.content}
        for message in repository.get_recent_messages(db, thread.id, HISTORY_LIMIT)
    ]
    question = repository.add_message(
        db,
        TutorMessage(
            thread_id=thread.id,
            role="USER",
            # 규칙을 꺼도 개인정보 원문은 저장하지 않음
            content=mask_personal_info(payload.content),
            harness_result="PASSED",
            request_id=request_id,
        ),
    )
    context = TutorContext(
        db=db,
        harness=HarnessContext(
            user_id=user.id,
            course_id=thread.course_id,
            message_id=question.id,
            request_id=request_id,
            daily_request_count=repository.count_questions_today(db, user.id),
            exam_session_id=exam_session_id,
        ),
        chapter_id=payload.chapter_id,
    )

    try:
        result, cited = await run_tutor(payload.content, history, context)
    except MaterialsRejected as error:
        db.rollback()
        raise AppException(TutorErrorCode.TUTOR_INVALID_SCOPE) from error
    except (LlmError, SearchUnavailable) as error:
        db.rollback()
        raise AppException(TutorErrorCode.TUTOR_UNAVAILABLE) from error

    harness_result = "PASSED" if result.passed else "BLOCKED"
    question.harness_result = harness_result
    answer = repository.add_message(
        db,
        TutorMessage(
            thread_id=thread.id,
            role="ASSISTANT",
            content=result.content,
            harness_result=harness_result,
            request_id=request_id,
        ),
    )
    chunks = [source for source in cited if source.chunk_id is not None]
    repository.add_citations(
        db,
        [
            MessageCitation(
                message_id=answer.id,
                chunk_id=source.chunk_id,
                rank_no=rank_no,
                score=source.score,
            )
            for rank_no, source in enumerate(chunks, 1)
        ],
    )
    db.commit()
    response = MessageResponse.model_validate(answer)
    response.answer_source = _get_answer_source(answer.content, bool(chunks))
    response.harness_event_id = result.event_id
    response.rule_code = result.rule_code
    return response


def _check_section_open(
    db: Session, user_id: int, course_id: int, payload: MessageCreate
) -> None:
    """잠긴 단원의 ID를 직접 보내 본문을 미리 검색하는 것을 막음."""
    if repository.get_chapter_id(db, payload.section_id) != payload.chapter_id:
        raise AppException(TutorErrorCode.TUTOR_INVALID_SCOPE)
    if payload.section_id not in accessible_section_ids(db, user_id, course_id):
        raise AppException(TutorErrorCode.TUTOR_SECTION_LOCKED)


def _get_answer_source(content: str, cites_material: bool) -> str | None:
    # 학습 자료 인용만 message_citations에 저장되므로 근거 목록만 있으면 AWS 공식 문서
    if cites_material:
        return "MATERIAL"
    return "AWS_DOCS" if SOURCES_HEADING in content else None


def _get_own_thread(db: Session, user: CurrentUser, conversation_id: str) -> TutorThread:
    thread = repository.get_thread(db, conversation_id)
    if thread is None:
        raise AppException(TutorErrorCode.TUTOR_CONVERSATION_NOT_FOUND)
    if thread.user_id != user.id:
        raise AppException(TutorErrorCode.TUTOR_CONVERSATION_FORBIDDEN)
    return thread
