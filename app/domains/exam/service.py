"""모의시험 도메인의 공개 서비스. 다른 도메인은 이 모듈의 함수만 호출한다(exam/decisions.md 1.4절).

응시 시작 규칙(exam/decisions.md 1.1절):
- 공개(PUBLISHED)된 시험만, 그 강의를 모두 수강(enrollments.status = COMPLETED)한 수강생만 시작할 수 있다.
  수강 등록만 했으면 EXAM_COURSE_NOT_COMPLETED. 역할 검사는 라우터의 require_student가 한다.
- 카메라·자리 확인을 통과해야 시작한다. 카메라와 YOLO는 응시자 PC에서 돌고 서버는 그 결과만 받는다.
  camera_status가 OK이고 seat_state가 UNKNOWN이 아니며, 확인 시각이 최근이어야 한다.
- 학생·시험마다 진행 중 세션은 하나다. 시간이 지난 IN_PROGRESS 세션은 먼저 TIMED_OUT으로 닫고 채점한다.
- 세션과 비전 관제 초기 상태(vision_live_status, vision_events)는 한 트랜잭션에서 만든다.

응시·제출 규칙(exam/decisions.md 1.2절):
- 답안은 Redis에 저장하고, 제출하거나 시간이 끝나면 exam_answers에 옮겨 채점한다.
- 시간 종료는 별도 작업 없이 세션에 접근할 때(조회·답안 저장·제출·목록·새 응시 시작) 판단해 닫는다.
- 세션을 닫으면 vision_live_status 행을 지워 관제 화면에서 뺀다. vision_events 이력은 남는다.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.exam import repository as repo
from app.domains.exam.answer_store import AnswerStore, AnswerStoreUnavailable
from app.domains.exam.errors import ExamErrorCode
from app.domains.exam.schemas import (
    AnswerSaveIn,
    AnswerSaveOut,
    CameraCheckIn,
    ExamListItemOut,
    ExamListOut,
    ExamOptionOut,
    ExamQuestionOut,
    ExamResultOut,
    ExamResultSummaryOut,
    ExamSessionDetailOut,
    ExamSessionOut,
    LastResultOut,
    ResultOptionOut,
    ResultQuestionOut,
    SavedAnswerOut,
)

PUBLISHED = "PUBLISHED"
SUBMITTED = "SUBMITTED"
TIMED_OUT = "TIMED_OUT"
# 합격 기준: 채점 문항 정답률 72% 이상(exam/decisions.md 1.0.1). 반올림 전 값으로 판정한다
PASS_SCORE = 72
# 자리 확인 결과를 받아들이는 기간. 확인 직후 시작 버튼을 누르는 흐름을 기준으로 잡는다
CAMERA_CHECK_MAX_AGE = timedelta(seconds=30)
# 응시자 PC 시계가 서버보다 조금 빠른 경우를 허용한다
CAMERA_CHECK_CLOCK_SKEW = timedelta(seconds=5)
CAMERA_OK = "OK"
HEALTH_OK = "OK"
SEAT_UNKNOWN = "UNKNOWN"


def is_exam_in_progress(session: Session, user_id: int) -> bool:
    """사용자가 지금 모의시험을 응시 중인지 반환한다.

    기준: exam_sessions.status = 'IN_PROGRESS'이고 만료 시각 전인 세션이 있다.
    시험 중에 어떤 검색·답변을 막을지는 호출하는 쪽이 정한다.
    """
    return repo.has_in_progress_session(session, user_id, datetime.now(UTC))


def get_active_session(db: Session, user_id: int, session_id: str) -> repo.ExamSession:
    """본인의 진행 중(IN_PROGRESS, 만료 전) 세션. 비전 Heartbeat처럼 응시 중에만 받는 요청이 쓴다.

    없거나 다른 사람의 세션이면 404 EXAM_SESSION_NOT_FOUND, 끝났거나 시간이 지났으면 409 EXAM_SESSION_CLOSED.
    """
    session = _owned_session(db, user_id, session_id)
    if session.status != repo.IN_PROGRESS or session.expires_at <= datetime.now(UTC):
        raise AppException(ExamErrorCode.EXAM_SESSION_CLOSED)
    return session


def _owned_session(db: Session, user_id: int, session_id: str) -> repo.ExamSession:
    session = repo.get_session(db, session_id)
    # 다른 사람의 세션은 있는지도 알리지 않는다
    if session is None or session.user_id != user_id:
        raise AppException(ExamErrorCode.EXAM_SESSION_NOT_FOUND)
    return session


def _check_camera(camera: CameraCheckIn, now: datetime) -> None:
    if camera.camera_status != CAMERA_OK or camera.seat_state == SEAT_UNKNOWN:
        raise AppException(ExamErrorCode.EXAM_CAMERA_REQUIRED)
    checked_at = camera.checked_at.astimezone(UTC)
    if checked_at < now - CAMERA_CHECK_MAX_AGE or checked_at > now + CAMERA_CHECK_CLOCK_SKEW:
        raise AppException(ExamErrorCode.EXAM_CAMERA_CHECK_EXPIRED)


def _load_answers(store: AnswerStore, session_id: str) -> dict[int, list[int]]:
    try:
        return store.load(session_id)
    except AnswerStoreUnavailable:
        raise AppException(ExamErrorCode.EXAM_ANSWER_STORE_UNAVAILABLE) from None


def _is_expired(session: repo.ExamSession, now: datetime) -> bool:
    return session.status == repo.IN_PROGRESS and session.expires_at <= now


def _score(correct_count: int, scored_count: int) -> int:
    """정답률(%)을 0.5 올림으로 반올림한 정수."""
    if scored_count == 0:
        return 0
    return (correct_count * 200 + scored_count) // (scored_count * 2)


def _passed(correct_count: int, scored_count: int) -> bool:
    return scored_count > 0 and correct_count * 100 >= PASS_SCORE * scored_count


def _grade(
    questions: list[repo.Question], answers: dict[int, list[int]]
) -> tuple[list[repo.StoredAnswer], int]:
    """복수 선택은 고른 답이 정답 집합과 정확히 같을 때만 정답. 미응답은 오답(exam_answers 행 없음)."""
    graded: list[repo.StoredAnswer] = []
    correct_count = 0
    for question in questions:
        chosen = sorted(answers.get(question.id, []))
        if chosen:
            graded.append(repo.StoredAnswer(question.id, chosen))
        if _is_correct(question, chosen) and question.is_scored:
            correct_count += 1
    return graded, correct_count


def _is_correct(question: repo.Question, chosen: list[int]) -> bool:
    return bool(chosen) and set(chosen) == question.correct_option_ids


def _finalize(
    db: Session, store: AnswerStore, session: repo.ExamSession, status: str, now: datetime
) -> repo.ExamSession:
    """세션을 닫고 채점한다. 이미 닫혔으면(동시 제출·시간 종료) 아무것도 바꾸지 않고 현재 상태를 돌려준다."""
    answers = _load_answers(store, session.id)
    if not repo.close_session(db, session.id, status, now):
        db.rollback()
        closed = repo.get_session(db, session.id)
        assert closed is not None
        return closed
    questions = repo.list_questions(db, session.exam_id)
    graded, correct_count = _grade(questions, answers)
    scored_count = sum(1 for q in questions if q.is_scored)
    repo.add_answers(db, session.id, graded, now)
    repo.set_score(db, session.id, _score(correct_count, scored_count), correct_count)
    repo.remove_live_status(db, session.id)
    # 시간 종료는 접근할 때 닫으므로 실제 종료 시각(expires_at)으로 기록한다
    repo.add_end_event(db, session.id, status, min(now, session.expires_at) if status == TIMED_OUT else now)
    db.commit()
    try:
        store.delete(session.id)
    except AnswerStoreUnavailable:
        pass  # 키는 expires_at + 5분에 만료된다
    closed = repo.get_session(db, session.id)
    assert closed is not None
    return closed


def _close_if_expired(db: Session, store: AnswerStore, session: repo.ExamSession) -> repo.ExamSession:
    now = datetime.now(UTC)
    return _finalize(db, store, session, TIMED_OUT, now) if _is_expired(session, now) else session


def close_expired_sessions(db: Session, store: AnswerStore, user_id: int) -> None:
    now = datetime.now(UTC)
    for session in repo.list_expired_in_progress(db, user_id, now):
        _finalize(db, store, session, TIMED_OUT, now)


def start_exam_session(
    db: Session, store: AnswerStore, user_id: int, exam_id: int, camera: CameraCheckIn
) -> ExamSessionOut:
    exam = repo.get_exam(db, exam_id)
    if exam is None or exam.status != PUBLISHED:
        raise AppException(ExamErrorCode.EXAM_NOT_FOUND)
    enrollment = repo.get_enrollment_status(db, user_id, exam.course_id)
    if enrollment is None:
        raise AppException(ExamErrorCode.EXAM_NOT_ENROLLED)
    if enrollment != repo.ENROLLMENT_COMPLETED:
        raise AppException(ExamErrorCode.EXAM_COURSE_NOT_COMPLETED)
    close_expired_sessions(db, store, user_id)
    if repo.exam_session_in_progress_exists(db, exam_id, user_id):
        raise AppException(ExamErrorCode.EXAM_SESSION_IN_PROGRESS)

    now = datetime.now(UTC)
    _check_camera(camera, now)
    model_version_id = repo.get_model_version_id(db, camera.model_version)
    if model_version_id is None:
        raise AppException(ExamErrorCode.EXAM_UNKNOWN_MODEL_VERSION)

    session_id = str(uuid.uuid4())
    expires_at = now + timedelta(minutes=exam.time_limit_min)
    try:
        repo.add_exam_session(db, session_id, exam_id, user_id, now, expires_at)
        repo.add_initial_yolo_status(
            db,
            session_id,
            model_version_id,
            seat_state=camera.seat_state,
            health=HEALTH_OK,
            checked_at=camera.checked_at,
            received_at=now,
        )
        db.commit()
    except IntegrityError:
        # 동시에 들어온 시작 요청은 부분 유니크 인덱스(uq_exam_sessions_in_progress)가 하나만 통과시킨다
        db.rollback()
        raise AppException(ExamErrorCode.EXAM_SESSION_IN_PROGRESS) from None

    return ExamSessionOut(
        session_id=session_id,
        exam_id=exam_id,
        status=repo.IN_PROGRESS,
        started_at=now,
        expires_at=expires_at,
        time_limit_min=exam.time_limit_min,
    )


def list_exams(db: Session, store: AnswerStore, user_id: int) -> ExamListOut:
    close_expired_sessions(db, store, user_id)
    sessions = repo.list_user_sessions(db, user_id)  # 최근 시작 순
    items: list[ExamListItemOut] = []
    for exam in repo.list_published_exams_for_user(db, user_id, PUBLISHED):
        mine = [s for s in sessions if s.exam_id == exam.exam_id]
        in_progress = next((s for s in mine if s.status == repo.IN_PROGRESS), None)
        last = next((s for s in mine if s.status != repo.IN_PROGRESS), None)
        best_score = max(
            (s.score for s in mine if s.status != repo.IN_PROGRESS and s.score is not None), default=None
        )
        last_result = None
        if last is not None and last.ended_at is not None:
            scored_count = sum(1 for q in repo.list_questions(db, exam.exam_id) if q.is_scored)
            last_result = LastResultOut(
                session_id=last.id,
                status=last.status,
                score=last.score or 0,
                passed=_passed(last.correct_count or 0, scored_count),
                ended_at=last.ended_at,
            )
        items.append(
            ExamListItemOut(
                exam_id=exam.exam_id,
                course_id=exam.course_id,
                course_title=exam.course_title,
                title=exam.title,
                question_count=exam.question_count,
                time_limit_min=exam.time_limit_min,
                course_completed=exam.course_completed,
                in_progress_session_id=in_progress.id if in_progress else None,
                best_score=best_score,
                last_result=last_result,
            )
        )
    return ExamListOut(exams=items)


def get_session_detail(db: Session, store: AnswerStore, user_id: int, session_id: str) -> ExamSessionDetailOut:
    session = _close_if_expired(db, store, _owned_session(db, user_id, session_id))
    exam = repo.get_exam(db, session.exam_id)
    assert exam is not None
    now = datetime.now(UTC)
    questions: list[ExamQuestionOut] = []
    answers: list[SavedAnswerOut] = []
    if session.status == repo.IN_PROGRESS:
        questions = [
            ExamQuestionOut(
                question_id=q.id,
                question_no=q.question_no,
                stem=q.stem,
                select_count=max(1, len(q.correct_option_ids)),
                options=[ExamOptionOut(option_id=o.id, label=o.label, body=o.body) for o in q.options],
            )
            for q in repo.list_questions(db, session.exam_id)
        ]
        answers = [
            SavedAnswerOut(question_id=qid, option_ids=oids)
            for qid, oids in sorted(_load_answers(store, session.id).items())
        ]
    remaining = int((session.expires_at - now).total_seconds()) if session.status == repo.IN_PROGRESS else 0
    return ExamSessionDetailOut(
        session_id=session.id,
        exam_id=session.exam_id,
        exam_title=exam.title,
        status=session.status,
        started_at=session.started_at,
        expires_at=session.expires_at,
        server_time=now,
        remaining_seconds=max(0, remaining),
        questions=questions,
        answers=answers,
    )


def save_answer(
    db: Session, store: AnswerStore, user_id: int, session_id: str, body: AnswerSaveIn
) -> AnswerSaveOut:
    session = _close_if_expired(db, store, _owned_session(db, user_id, session_id))
    if session.status != repo.IN_PROGRESS:
        raise AppException(ExamErrorCode.EXAM_SESSION_CLOSED)

    question = next((q for q in repo.list_questions(db, session.exam_id) if q.id == body.question_id), None)
    if question is None:
        raise AppException(ExamErrorCode.EXAM_INVALID_ANSWER)
    option_ids = sorted(set(body.option_ids))
    valid_ids = {o.id for o in question.options}
    select_count = max(1, len(question.correct_option_ids))
    if len(option_ids) != len(body.option_ids) or not set(option_ids) <= valid_ids or len(option_ids) > select_count:
        raise AppException(ExamErrorCode.EXAM_INVALID_ANSWER)

    try:
        store.save(session.id, question.id, option_ids, session.expires_at)
        answered = len(store.load(session.id))
    except AnswerStoreUnavailable:
        raise AppException(ExamErrorCode.EXAM_ANSWER_STORE_UNAVAILABLE) from None
    return AnswerSaveOut(question_id=question.id, option_ids=option_ids, answered_count=answered)


def _summary(db: Session, session: repo.ExamSession) -> tuple[ExamResultSummaryOut, list[repo.Question]]:
    questions = repo.list_questions(db, session.exam_id)
    scored_count = sum(1 for q in questions if q.is_scored)
    correct_count = session.correct_count or 0
    assert session.ended_at is not None
    summary = ExamResultSummaryOut(
        session_id=session.id,
        exam_id=session.exam_id,
        status=session.status,
        started_at=session.started_at,
        ended_at=session.ended_at,
        score=session.score or 0,
        correct_count=correct_count,
        scored_count=scored_count,
        pass_score=PASS_SCORE,
        passed=_passed(correct_count, scored_count),
    )
    return summary, questions


def submit(db: Session, store: AnswerStore, user_id: int, session_id: str) -> ExamResultSummaryOut:
    """제출·채점. 시간이 지난 뒤의 제출은 TIMED_OUT으로 채점한다. 이미 끝난 세션이면 그 결과를 돌려준다."""
    session = _owned_session(db, user_id, session_id)
    if session.status == repo.IN_PROGRESS:
        now = datetime.now(UTC)
        session = _finalize(db, store, session, TIMED_OUT if _is_expired(session, now) else SUBMITTED, now)
    return _summary(db, session)[0]


def get_result(db: Session, store: AnswerStore, user_id: int, session_id: str) -> ExamResultOut:
    session = _close_if_expired(db, store, _owned_session(db, user_id, session_id))
    if session.status == repo.IN_PROGRESS:
        raise AppException(ExamErrorCode.EXAM_RESULT_NOT_READY)
    summary, questions = _summary(db, session)
    exam = repo.get_exam(db, session.exam_id)
    assert exam is not None
    answers = repo.list_answers(db, session.id)
    result_questions = []
    for q in questions:
        answer = answers.get(q.id)
        selected = answer.option_ids if answer else []
        result_questions.append(
            ResultQuestionOut(
                question_id=q.id,
                question_no=q.question_no,
                stem=q.stem,
                is_scored=q.is_scored,
                options=[
                    ResultOptionOut(
                        option_id=o.id, label=o.label, body=o.body, is_correct=o.is_correct, explanation=o.explanation
                    )
                    for o in q.options
                ],
                selected_option_ids=selected,
                is_correct=_is_correct(q, selected),
            )
        )
    return ExamResultOut(**summary.model_dump(), exam_title=exam.title, questions=result_questions)
