"""튜터 답변 저장과 오탐 확정 후 답변 재생성."""

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.domains.harness.gateway import GuardedResult, HarnessContext
from app.domains.learning.service import get_course_progress
from app.domains.tutor import repository
from app.domains.tutor.graph import SOURCES_HEADING, Source, TutorContext, run_tutor
from app.domains.tutor.models import MessageCitation, TutorMessage

# 직전 질문과 답변. 요청당 토큰 상한 때문에 1회분만 전달
HISTORY_LIMIT = 2


@dataclass(frozen=True)
class Answer:
    content: str
    source: str | None


def get_history(
    db: Session, thread_id: str, before_id: int | None = None
) -> list[dict[str, str]]:
    return [
        {"role": message.role.lower(), "content": message.content}
        for message in repository.get_recent_messages(
            db, thread_id, HISTORY_LIMIT, before_id
        )
    ]


def get_answer_source(content: str, cites_material: bool) -> str | None:
    # 학습 자료 인용만 message_citations에 저장되므로 근거 목록만 있으면 AWS 공식 문서
    if cites_material:
        return "MATERIAL"
    return "AWS_DOCS" if SOURCES_HEADING in content else None


def get_answer(db: Session, message_id: int) -> Answer:
    message = db.get_one(TutorMessage, message_id)
    cited = message.id in repository.get_cited_message_ids(db, message.thread_id)
    return Answer(message.content, get_answer_source(message.content, cited))


def save_answer(
    db: Session,
    thread_id: str,
    request_id: str,
    result: GuardedResult,
    cited: list[Source],
) -> TutorMessage:
    answer = repository.add_message(
        db,
        TutorMessage(
            thread_id=thread_id,
            role="ASSISTANT",
            content=result.content,
            harness_result="PASSED" if result.passed else "BLOCKED",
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
    return answer


async def regenerate_answer(
    db: Session, question_id: int, exempt_rule_code: str
) -> int | None:
    """신고된 규칙 하나만 빼고 답변을 다시 만들어 메시지 ID 반환. 다른 규칙에 걸리면 None."""
    question = db.get_one(TutorMessage, question_id)
    thread = db.get_one(repository.TutorThread, question.thread_id)
    # 질문 당시 단원은 저장하지 않으므로 지금까지 완료한 단원과 현재 단원에서 검색
    progress = get_course_progress(db, thread.user_id, thread.course_id)
    chapter_id = (
        repository.get_chapter_id(db, progress.current_section_id)
        if progress.current_section_id
        else progress.completed_chapter_ids[-1]
    )
    request_id = str(uuid.uuid4())
    result, cited = await run_tutor(
        question.content,
        get_history(db, thread.id, before_id=question.id),
        TutorContext(
            db=db,
            harness=HarnessContext(
                user_id=thread.user_id,
                course_id=thread.course_id,
                message_id=question.id,
                request_id=request_id,
                # 학생이 새로 보낸 질문이 아니므로 하루 한도에서 제외
                daily_request_count=0,
                # 시험 중 질문의 답변은 시험이 끝난 뒤 공개하므로 시험 전용 규칙은 적용하지 않음
                exam_session_id=None,
                exempt_rule_code=exempt_rule_code,
            ),
            chapter_id=chapter_id,
        ),
    )
    if not result.passed:
        return None
    return save_answer(db, thread.id, request_id, result, cited).id
