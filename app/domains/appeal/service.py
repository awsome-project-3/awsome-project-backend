"""이의신청 업무 규칙.

- 본인이 제출한 답에 한 번만 신청 가능
- 강사가 결정하기 전까지 기존 점수 유지. 강사가 승인해도 관리자가 정정해야 신청한 학생의 점수에 반영
- 문항의 정답은 강사가 정하고, 관리자는 확인 후 정답과 해설 반영
- 최종 권한은 관리자. 정정을 거절하면 문항과 점수 모두 유지
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import Row
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.appeal import repository
from app.domains.appeal.errors import AppealErrorCode
from app.domains.appeal.models import Appeal, AuditLog
from app.domains.appeal.review import (
    ADMIN_REJECTED,
    APPROVED,
    REJECTED,
    RESOLVED,
    WAITING,
    resume_appeal,
    start_appeal,
)
from app.domains.appeal.schemas import (
    AppealCorrectionCreate,
    AppealCorrectionReject,
    AppealCorrectionRejectionOut,
    AppealCreate,
    AppealDecisionCreate,
    AppealDecisionOut,
    AppealOptionOut,
    AppealOut,
    AppealReviewList,
    AppealReviewOut,
)
from app.domains.practice.models import AiQuestion, PracticeAnswer
from app.domains.practice.service import correct_answer, correct_question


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
    return _to_list(repository.list_reviews(db, instructor_id=instructor_id), WAITING)


def list_corrections(db: Session) -> AppealReviewList:
    decided = repository.list_reviews(db, statuses=(APPROVED, RESOLVED, REJECTED, ADMIN_REJECTED))
    return _to_list(decided, APPROVED)


def correct(
    db: Session, admin_id: int, appeal_id: int, payload: AppealCorrectionCreate
) -> AppealReviewOut:
    repository.lock_question(db, _get_review(db, appeal_id).question_id)
    review = _get_review(db, appeal_id)
    appeal = repository.lock_appeal(db, appeal_id)
    if appeal.status != APPROVED:
        raise AppException(AppealErrorCode.APPEAL_NOT_WAITING_FIX)
    explanations = {item.option_id: item.explanation for item in payload.explanations}
    if explanations.keys() != {option.id for option in review.options}:
        raise AppException(AppealErrorCode.APPEAL_INVALID_EXPLANATIONS)
    label = appeal.decision.corrected_answer
    option_id = next(option.id for option in review.options if option.label == int(label))
    correct_question(
        db, review.question_id, int(label), explanations, admin_id, appeal.decision.id
    )
    for same in repository.list_same_corrections(db, review.question_id, label, APPROVED):
        same.status = RESOLVED
        correct_answer(db, same.answer_id, option_id)
    db.commit()
    return _get_review(db, appeal_id)


def reject_correction(
    db: Session, admin_id: int, appeal_id: int, payload: AppealCorrectionReject
) -> AppealReviewOut:
    question_id = _get_review(db, appeal_id).question_id
    repository.lock_question(db, question_id)
    appeal = repository.lock_appeal(db, appeal_id)
    if appeal.status != APPROVED:
        raise AppException(AppealErrorCode.APPEAL_NOT_WAITING_FIX)
    label = appeal.decision.corrected_answer
    request_id = str(uuid.uuid4())
    # 정정과 마찬가지로 같은 문항의 같은 요청은 함께 처리
    for same in repository.list_same_corrections(db, question_id, label, APPROVED):
        same.status = ADMIN_REJECTED
        db.add(
            AuditLog(
                actor_id=admin_id,
                request_id=request_id,
                action_type=repository.CORRECTION_REJECTED,
                target_type="APPEAL",
                target_id=str(same.id),
                before_value={"status": APPROVED},
                after_value={"status": ADMIN_REJECTED},
                reason=payload.reason,
                result="SUCCESS",
            )
        )
    db.commit()
    return _get_review(db, appeal_id)


def decide(
    db: Session, instructor_id: int, appeal_id: int, payload: AppealDecisionCreate
) -> AppealReviewOut:
    repository.lock_question(db, _get_review(db, appeal_id, instructor_id).question_id)
    review = _get_review(db, appeal_id, instructor_id)
    appeal = repository.lock_appeal(db, appeal_id)
    if appeal.status != WAITING:
        raise AppException(AppealErrorCode.APPEAL_ALREADY_DECIDED)
    if payload.corrected_option_id is not None and not any(
        option.id == payload.corrected_option_id
        # 문항을 먼저 고친 뒤에는 학생이 고른 답이 현재 정답일 수 있음
        and (
            not option.is_correct
            or (option.id == review.selected_option_id and not review.is_answer_correct)
        )
        for option in review.options
    ):
        raise AppException(AppealErrorCode.APPEAL_INVALID_CORRECTION)
    resume_appeal(
        db, appeal, instructor_id, payload.decision, payload.reason, payload.corrected_option_id
    )
    db.commit()
    return _get_review(db, appeal_id, instructor_id)


def _get_review(
    db: Session, appeal_id: int, instructor_id: int | None = None
) -> AppealReviewOut:
    # 담당하지 않는 강의의 신청은 있는지도 알리지 않음
    rows = repository.list_reviews(db, instructor_id=instructor_id, appeal_id=appeal_id)
    if not rows:
        raise AppException(AppealErrorCode.APPEAL_NOT_FOUND)
    return _to_review(rows[0])


def _to_list(rows: Sequence[Row], waiting_status: str) -> AppealReviewList:
    items = [_to_review(row) for row in rows]
    waiting = [item for item in items if item.status == waiting_status]
    done = [item for item in items if item.status != waiting_status]
    return AppealReviewList(waiting_count=len(waiting), items=waiting + done)


def _to_out(
    appeal: Appeal, answer: PracticeAnswer, stem: str, rejection: AuditLog | None = None
) -> AppealOut:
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
        correction_rejection=rejection
        and AppealCorrectionRejectionOut(
            reason=rejection.reason, rejected_at=rejection.created_at
        ),
    )


def _to_review(row: Row) -> AppealReviewOut:
    appeal, question, answer, nickname, chapter_title, rejection = row
    return AppealReviewOut(
        **_to_out(appeal, answer, question.stem, rejection).model_dump(),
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
        is_answer_correct=answer.is_correct,
        ai_reeval_summary=appeal.ai_reeval_summary,
    )
