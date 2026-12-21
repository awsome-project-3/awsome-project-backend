"""Business rules for the tutor domain."""

import uuid

from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.core.exceptions import AppException
from app.domains.harness.gateway import HarnessContext
from app.domains.harness.llm import LlmError
from app.domains.tutor import repository
from app.domains.tutor.errors import TutorErrorCode
from app.domains.tutor.graph import SearchUnavailable, TutorContext, run_tutor
from app.domains.tutor.materials import MaterialsRejected
from app.domains.tutor.models import MessageCitation, TutorMessage, TutorThread
from app.domains.tutor.schemas import AnswerResponse, MessageCreate, MessageResponse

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
) -> list[TutorMessage]:
    return repository.list_messages(db, _get_own_thread(db, user, conversation_id).id)


async def send_message(
    db: Session, user: CurrentUser, conversation_id: str, payload: MessageCreate
) -> AnswerResponse:
    thread = _get_own_thread(db, user, conversation_id)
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
            content=payload.content,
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
            # 대화를 시작한 뒤 시험에 들어갈 수 있어 질문마다 다시 확인
            exam_session_id=repository.get_active_exam_session_id(db, user.id),
        ),
        chapter_id=payload.chapter_id,
        section_id=payload.section_id,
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
    return AnswerResponse(
        **MessageResponse.model_validate(answer).model_dump(),
        harness_event_id=result.event_id,
        rule_code=result.rule_code,
    )


def _get_own_thread(db: Session, user: CurrentUser, conversation_id: str) -> TutorThread:
    thread = repository.get_thread(db, conversation_id)
    if thread is None:
        raise AppException(TutorErrorCode.TUTOR_CONVERSATION_NOT_FOUND)
    if thread.user_id != user.id:
        raise AppException(TutorErrorCode.TUTOR_CONVERSATION_FORBIDDEN)
    return thread
