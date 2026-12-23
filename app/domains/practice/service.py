"""AI가 질문하기 업무 규칙.

- 완료한 단원의 문제만 풀이 가능. 한 번에 QUESTION_COUNT개
- 문제는 미리 등록한 것을 사용(seed.py). AI가 실시간으로 만드는 방식은 추후 적용
- 정답과 해설은 답을 제출한 문제에만 제공
"""

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.exam.service import is_exam_in_progress
from app.domains.practice import repository
from app.domains.practice.errors import PracticeErrorCode
from app.domains.practice.models import (
    AiQuestion,
    AiQuestionRevision,
    PracticeAnswer,
    PracticeSet,
)
from app.domains.practice.schemas import (
    OptionExplanationOut,
    PracticeAnswerCreate,
    PracticeAnswerOut,
    PracticeOptionOut,
    PracticeQuestionOut,
    PracticeSetOut,
    PracticeSetSummaryOut,
    PracticeSourceOut,
)

QUESTION_COUNT = 3


def start_set(db: Session, user_id: int, chapter_id: int) -> PracticeSetOut:
    """풀던 문제가 있으면 이어서, 없으면 새로 시작."""
    _reject_during_exam(db, user_id)
    if not repository.lock_completed_chapter(db, user_id, chapter_id):
        raise AppException(PracticeErrorCode.PRACTICE_CHAPTER_NOT_COMPLETED)
    practice_set = repository.get_unfinished_set(db, user_id, chapter_id)
    if practice_set is None:
        questions = repository.list_questions(db, chapter_id, QUESTION_COUNT)
        if not questions:
            raise AppException(PracticeErrorCode.PRACTICE_NO_QUESTIONS)
        practice_set = PracticeSet(user_id=user_id, chapter_id=chapter_id, total=len(questions))
        db.add(practice_set)
        db.commit()
    return _to_out(db, practice_set)


def list_latest_sets(db: Session, user_id: int) -> list[PracticeSetSummaryOut]:
    return [
        PracticeSetSummaryOut.model_validate(practice_set, from_attributes=True)
        for practice_set in repository.list_latest_sets(db, user_id)
    ]


def get_set(db: Session, user_id: int, set_id: int) -> PracticeSetOut:
    _reject_during_exam(db, user_id)
    return _to_out(db, _own_set(db, user_id, set_id))


def submit_answer(
    db: Session, user_id: int, set_id: int, payload: PracticeAnswerCreate
) -> PracticeSetOut:
    _reject_during_exam(db, user_id)
    # 같은 풀이의 제출을 하나씩 처리해 두 번 채점되지 않도록 잠금
    practice_set = _own_set(db, user_id, set_id, lock=True)
    answers = repository.list_answers(db, set_id)
    question = next(
        (q for q in _questions(db, practice_set, answers) if q.id == payload.question_id), None
    )
    option = question and next((o for o in question.options if o.id == payload.option_id), None)
    if question is None or option is None:
        raise AppException(PracticeErrorCode.PRACTICE_INVALID_ANSWER)
    if question.id in answers:
        raise AppException(PracticeErrorCode.PRACTICE_ALREADY_ANSWERED)

    db.add(
        PracticeAnswer(
            set_id=set_id,
            question_id=question.id,
            selected_option_id=option.id,
            question_revision_no=question.revision_no,
            is_correct=option.is_correct,
        )
    )
    practice_set.correct_count += option.is_correct
    if len(answers) + 1 >= practice_set.total:
        practice_set.finished_at = func.now()
    db.commit()
    return _to_out(db, practice_set)


def correct_answer(db: Session, answer_id: int, correct_option_id: int) -> None:
    """이의신청이 승인된 답의 점수 정정. 이미 맞힌 답은 바꾸지 않음. 커밋은 호출 측 담당."""
    answer = db.get_one(PracticeAnswer, answer_id, with_for_update=True, populate_existing=True)
    if answer.is_correct or answer.selected_option_id != correct_option_id:
        return
    practice_set = db.get_one(PracticeSet, answer.set_id, with_for_update=True, populate_existing=True)
    answer.is_correct = True
    practice_set.correct_count += 1
    db.flush()


def revert_answer(db: Session, answer_id: int) -> bool:
    """이의신청으로 정정한 점수를 제출 당시 채점으로 되돌림. 바꿨으면 True. 커밋은 호출 측 담당."""
    answer = db.get_one(PracticeAnswer, answer_id, with_for_update=True, populate_existing=True)
    if not answer.is_correct or repository.was_correct(db, answer):
        return False
    practice_set = db.get_one(PracticeSet, answer.set_id, with_for_update=True, populate_existing=True)
    answer.is_correct = False
    practice_set.correct_count -= 1
    db.flush()
    return True


def correct_question(
    db: Session,
    question_id: int,
    correct_label: int,
    explanations: dict[int, str],
    admin_id: int,
    appeal_decision_id: int,
) -> None:
    """문제의 정답과 해설을 고치고 이력 저장. 이미 푼 답의 채점은 유지. 커밋은 호출 측 담당."""
    question = db.get_one(AiQuestion, question_id, with_for_update=True, populate_existing=True)
    before = _snapshot(question)
    for option in question.options:
        option.is_correct = option.label == correct_label
        option.explanation = explanations[option.id]
    question.revision_no += 1
    question.updated_at = func.now()
    db.add(
        AiQuestionRevision(
            question_id=question_id,
            appeal_decision_id=appeal_decision_id,
            revision_no=question.revision_no,
            revised_by=admin_id,
            before_value=before,
            after_value=_snapshot(question),
        )
    )
    db.flush()


def _snapshot(question: AiQuestion) -> list[dict]:
    return [
        {"label": o.label, "is_correct": o.is_correct, "explanation": o.explanation}
        for o in question.options
    ]


def _reject_during_exam(db: Session, user_id: int) -> None:
    if is_exam_in_progress(db, user_id):
        raise AppException(PracticeErrorCode.PRACTICE_EXAM_IN_PROGRESS)


def _own_set(db: Session, user_id: int, set_id: int, *, lock: bool = False) -> PracticeSet:
    practice_set = repository.get_set(db, set_id, lock=lock)
    # 다른 학생의 풀이는 있는지도 알리지 않음
    if practice_set is None or practice_set.user_id != user_id:
        raise AppException(PracticeErrorCode.PRACTICE_SET_NOT_FOUND)
    return practice_set


def _questions(
    db: Session, practice_set: PracticeSet, answers: dict[int, PracticeAnswer]
) -> list[AiQuestion]:
    return list(
        repository.list_questions(db, practice_set.chapter_id, practice_set.total, list(answers))
    )


def _to_out(db: Session, practice_set: PracticeSet) -> PracticeSetOut:
    answers = repository.list_answers(db, practice_set.id)
    sources: dict[int, list[PracticeSourceOut]] = {}
    for row in repository.list_sources(db, list(answers)):
        sources.setdefault(row.question_id, []).append(
            PracticeSourceOut(
                section_id=row.section_id,
                section_no=f"{row.chapter_no}.{row.section_no}",
                section_title=row.section_title,
                heading=row.heading,
            )
        )
    chapter = repository.get_chapter(db, practice_set.chapter_id)
    return PracticeSetOut(
        id=practice_set.id,
        chapter_id=chapter.id,
        chapter_no=chapter.chapter_no,
        chapter_title=chapter.title,
        total=practice_set.total,
        answered_count=len(answers),
        correct_count=practice_set.correct_count,
        finished_at=practice_set.finished_at,
        questions=[
            PracticeQuestionOut(
                id=question.id,
                stem=question.stem,
                options=[
                    PracticeOptionOut(id=option.id, label=option.label, body=option.body)
                    for option in question.options
                ],
                answer=_to_answer(question, answers.get(question.id), sources),
            )
            for question in _questions(db, practice_set, answers)
        ],
    )


def _to_answer(
    question: AiQuestion,
    answer: PracticeAnswer | None,
    sources: dict[int, list[PracticeSourceOut]],
) -> PracticeAnswerOut | None:
    if answer is None:
        return None
    return PracticeAnswerOut(
        id=answer.id,
        selected_option_id=answer.selected_option_id,
        correct_option_id=next(o.id for o in question.options if o.is_correct),
        is_correct=answer.is_correct,
        explanations=[
            OptionExplanationOut(option_id=o.id, explanation=o.explanation)
            for o in question.options
        ],
        sources=sources.get(question.id, []),
        answered_at=answer.answered_at,
    )
