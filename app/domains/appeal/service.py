"""이의신청 업무 규칙.

- 본인이 제출한 답에 한 번만 신청 가능
- 강사가 결정하기 전까지 기존 점수 유지. 승인하면 신청한 학생의 점수만 정정
- 문제의 정답과 해설 수정은 관리자 담당
"""

from sqlalchemy import Row
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.appeal import repository
from app.domains.appeal.errors import AppealErrorCode
from app.domains.appeal.models import Appeal
from app.domains.appeal.review import WAITING, resume_appeal, start_appeal
from app.domains.appeal.schemas import (
    AppealCreate,
    AppealDecisionCreate,
    AppealDecisionOut,
    AppealOptionOut,
    AppealOut,
    AppealReviewList,
    AppealReviewOut,
)
from app.domains.practice.models import AiQuestion, PracticeAnswer


def create_appeal(db: Session, user_id: int, payload: AppealCreate) -> AppealOut:
    answer = repository.lock_answer(db, payload.answer_id, user_id)
    if answer is None:
        raise AppException(AppealErrorCode.APPEAL_ANSWER_NOT_FOUND)
    if repository.has_appeal(db, payload.answer_id):
        raise AppException(AppealErrorCode.APPEAL_ALREADY_EXISTS)
    appeal = Appeal(answer_id=payload.answer_id, user_id=user_id, reason=payload.reason)
    db.add(appeal)
    start_appeal(db, appeal)
    db.commit()
    return _to_out(appeal, answer, db.get_one(AiQuestion, answer.question_id).stem)


def list_my_appeals(db: Session, user_id: int) -> list[AppealOut]:
    return [_to_out(*row) for row in repository.list_my_appeals(db, user_id)]


def list_reviews(db: Session, instructor_id: int) -> AppealReviewList:
    items = [_to_review(row) for row in repository.list_reviews(db, instructor_id)]
    waiting = [item for item in items if item.status == WAITING]
    decided = [item for item in items if item.status != WAITING]
    return AppealReviewList(waiting_count=len(waiting), items=waiting + decided)


def decide(
    db: Session, instructor_id: int, appeal_id: int, payload: AppealDecisionCreate
) -> AppealReviewOut:
    review = _get_review(db, instructor_id, appeal_id)
    appeal = repository.lock_appeal(db, appeal_id)
    if appeal.status != WAITING:
        raise AppException(AppealErrorCode.APPEAL_ALREADY_DECIDED)
    if payload.corrected_option_id is not None and not any(
        option.id == payload.corrected_option_id and not option.is_correct
        for option in review.options
    ):
        raise AppException(AppealErrorCode.APPEAL_INVALID_CORRECTION)
    resume_appeal(
        db, appeal, instructor_id, payload.decision, payload.reason, payload.corrected_option_id
    )
    db.commit()
    return _get_review(db, instructor_id, appeal_id)


def _get_review(db: Session, instructor_id: int, appeal_id: int) -> AppealReviewOut:
    # 담당하지 않는 강의의 신청은 있는지도 알리지 않음
    rows = repository.list_reviews(db, instructor_id, appeal_id)
    if not rows:
        raise AppException(AppealErrorCode.APPEAL_NOT_FOUND)
    return _to_review(rows[0])


def _to_out(appeal: Appeal, answer: PracticeAnswer, stem: str) -> AppealOut:
    decision = appeal.decision
    return AppealOut(
        id=appeal.id,
        answer_id=answer.id,
        set_id=answer.set_id,
        question_id=answer.question_id,
        stem=stem,
        reason=appeal.reason,
        status=appeal.status,
        created_at=appeal.created_at,
        decision=decision
        and AppealDecisionOut(
            decision=decision.decision,
            reason=decision.reason,
            corrected_label=decision.corrected_answer,
            decided_at=decision.decided_at,
        ),
    )


def _to_review(row: Row) -> AppealReviewOut:
    appeal, question, answer, nickname, chapter_title = row
    return AppealReviewOut(
        **_to_out(appeal, answer, question.stem).model_dump(),
        student_name=nickname,
        chapter_title=chapter_title,
        options=[
            AppealOptionOut(
                id=option.id,
                label=option.label,
                body=option.body,
                is_correct=option.is_correct,
                explanation=option.explanation,
            )
            for option in question.options
        ],
        selected_option_id=answer.selected_option_id,
        ai_reeval_summary=appeal.ai_reeval_summary,
    )
