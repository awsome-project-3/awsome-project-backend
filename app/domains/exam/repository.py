"""모의시험 도메인 DB 접근.

강의·수강·비전 모델 테이블은 다른 담당의 ORM 모델을 import하지 않고 경량 테이블 참조로 조회한다.
exam_sessions·exam_answers와 응시 시작·종료 시점의 vision_live_status·vision_events는 이 도메인이 쓴다.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import column, delete, exists, func, insert, select, table, update
from sqlalchemy.orm import Session

exams_t = table(
    "exams",
    column("id"),
    column("course_id"),
    column("title"),
    column("question_count"),
    column("time_limit_min"),
    column("status"),
)
courses_t = table("courses", column("id"), column("title"))
enrollments_t = table("enrollments", column("user_id"), column("course_id"), column("status"))
# 강의의 모든 단원을 마친 수강 상태(learning 도메인이 기록)
ENROLLMENT_COMPLETED = "COMPLETED"
exam_questions_t = table(
    "exam_questions",
    column("id"),
    column("exam_id"),
    column("question_no"),
    column("stem"),
    column("is_scored"),
)
exam_options_t = table(
    "exam_options",
    column("id"),
    column("question_id"),
    column("label"),
    column("body"),
    column("is_correct"),
    column("explanation"),
)
exam_sessions_t = table(
    "exam_sessions",
    column("id"),
    column("exam_id"),
    column("user_id"),
    column("status"),
    column("started_at"),
    column("expires_at"),
    column("ended_at"),
    column("score"),
    column("correct_count"),
)
exam_answers_t = table(
    "exam_answers",
    column("session_id"),
    column("question_id"),
    column("option_id"),
    column("submitted_at"),
)
vision_model_versions_t = table("vision_model_versions", column("id"), column("name"))
vision_live_status_t = table(
    "vision_live_status",
    column("session_id"),
    column("model_version_id"),
    column("seat_state"),
    column("health"),
    column("last_inference_at"),
    column("last_heartbeat_at"),
)
vision_events_t = table(
    "vision_events", column("session_id"), column("seat_state"), column("health"), column("occurred_at")
)

IN_PROGRESS = "IN_PROGRESS"


@dataclass(frozen=True)
class Exam:
    id: int
    course_id: int
    time_limit_min: int
    status: str
    title: str = ""


@dataclass(frozen=True)
class ExamSession:
    id: str
    exam_id: int
    user_id: int
    status: str
    started_at: datetime
    expires_at: datetime
    ended_at: datetime | None
    score: int | None
    correct_count: int | None


@dataclass(frozen=True)
class Option:
    id: int
    label: str
    body: str
    is_correct: bool
    explanation: str | None


@dataclass(frozen=True)
class Question:
    id: int
    question_no: int
    stem: str
    is_scored: bool
    options: list[Option]

    @property
    def correct_option_ids(self) -> set[int]:
        return {o.id for o in self.options if o.is_correct}


@dataclass(frozen=True)
class ExamListRow:
    exam_id: int
    course_id: int
    course_title: str
    title: str
    question_count: int
    time_limit_min: int
    course_completed: bool


@dataclass(frozen=True)
class StoredAnswer:
    question_id: int
    option_ids: list[int]


def has_in_progress_session(session: Session, user_id: int, now: datetime) -> bool:
    stmt = (
        select(exam_sessions_t.c.user_id)
        .where(
            exam_sessions_t.c.user_id == user_id,
            exam_sessions_t.c.status == IN_PROGRESS,
            exam_sessions_t.c.expires_at > now,
        )
        .limit(1)
    )
    return session.execute(stmt).first() is not None


def get_exam(db: Session, exam_id: int) -> Exam | None:
    row = db.execute(
        select(
            exams_t.c.id, exams_t.c.course_id, exams_t.c.time_limit_min, exams_t.c.status, exams_t.c.title
        ).where(exams_t.c.id == exam_id)
    ).first()
    return Exam(*row) if row else None


def list_published_exams_for_user(db: Session, user_id: int, published: str) -> list[ExamListRow]:
    """수강 등록한 강의의 공개 시험."""
    rows = db.execute(
        select(
            exams_t.c.id,
            exams_t.c.course_id,
            courses_t.c.title,
            exams_t.c.title,
            exams_t.c.question_count,
            exams_t.c.time_limit_min,
            enrollments_t.c.status == ENROLLMENT_COMPLETED,
        )
        .join(courses_t, courses_t.c.id == exams_t.c.course_id)
        .join(
            enrollments_t,
            (enrollments_t.c.course_id == exams_t.c.course_id) & (enrollments_t.c.user_id == user_id),
        )
        .where(exams_t.c.status == published)
        .order_by(exams_t.c.course_id, exams_t.c.id)
    ).all()
    return [ExamListRow(*row) for row in rows]


def get_enrollment_status(db: Session, user_id: int, course_id: int) -> str | None:
    """수강 상태(IN_PROGRESS, COMPLETED). 수강 등록하지 않았으면 None."""
    return db.scalar(
        select(enrollments_t.c.status).where(enrollments_t.c.user_id == user_id, enrollments_t.c.course_id == course_id)
    )


def exam_session_in_progress_exists(db: Session, exam_id: int, user_id: int) -> bool:
    """만료 여부와 관계없이 IN_PROGRESS 세션이 있는지. 부분 유니크 인덱스와 같은 조건이다."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    exam_sessions_t.c.exam_id == exam_id,
                    exam_sessions_t.c.user_id == user_id,
                    exam_sessions_t.c.status == IN_PROGRESS,
                )
            )
        )
    )


def _session_columns():
    c = exam_sessions_t.c
    return (c.id, c.exam_id, c.user_id, c.status, c.started_at, c.expires_at, c.ended_at, c.score, c.correct_count)


def get_session(db: Session, session_id: str) -> ExamSession | None:
    row = db.execute(select(*_session_columns()).where(exam_sessions_t.c.id == session_id)).first()
    return ExamSession(*row) if row else None


def list_user_sessions(db: Session, user_id: int) -> list[ExamSession]:
    rows = db.execute(
        select(*_session_columns())
        .where(exam_sessions_t.c.user_id == user_id)
        .order_by(exam_sessions_t.c.started_at.desc())
    ).all()
    return [ExamSession(*row) for row in rows]


def list_expired_in_progress(db: Session, user_id: int, now: datetime) -> list[ExamSession]:
    rows = db.execute(
        select(*_session_columns()).where(
            exam_sessions_t.c.user_id == user_id,
            exam_sessions_t.c.status == IN_PROGRESS,
            exam_sessions_t.c.expires_at <= now,
        )
    ).all()
    return [ExamSession(*row) for row in rows]


def get_model_version_id(db: Session, name: str) -> int | None:
    return db.scalar(select(vision_model_versions_t.c.id).where(vision_model_versions_t.c.name == name).limit(1))


def add_exam_session(
    db: Session, session_id: str, exam_id: int, user_id: int, started_at: datetime, expires_at: datetime
) -> None:
    db.execute(
        insert(exam_sessions_t).values(
            id=session_id,
            exam_id=exam_id,
            user_id=user_id,
            status=IN_PROGRESS,
            started_at=started_at,
            expires_at=expires_at,
        )
    )


def add_initial_yolo_status(
    db: Session,
    session_id: str,
    model_version_id: int,
    seat_state: str,
    health: str,
    checked_at: datetime,
    received_at: datetime,
) -> None:
    """응시 시작 시점의 관제 상태 1행과 첫 상태 이벤트를 남긴다. 이후 갱신은 Heartbeat가 한다."""
    db.execute(
        insert(vision_live_status_t).values(
            session_id=session_id,
            model_version_id=model_version_id,
            seat_state=seat_state,
            health=health,
            last_inference_at=checked_at,
            last_heartbeat_at=received_at,
        )
    )
    db.execute(
        insert(vision_events_t).values(
            session_id=session_id, seat_state=seat_state, health=health, occurred_at=checked_at
        )
    )


def list_questions(db: Session, exam_id: int) -> list[Question]:
    """문항 번호 순, 선택지는 라벨 순."""
    q, o = exam_questions_t.c, exam_options_t.c
    question_rows = db.execute(
        select(q.id, q.question_no, q.stem, q.is_scored)
        .where(q.exam_id == exam_id)
        .order_by(q.question_no)
    ).all()
    option_rows = db.execute(
        select(o.question_id, o.id, o.label, o.body, o.is_correct, o.explanation)
        .join(exam_questions_t, q.id == o.question_id)
        .where(q.exam_id == exam_id)
        .order_by(o.question_id, o.label)
    ).all()
    options: dict[int, list[Option]] = {}
    for question_id, *rest in option_rows:
        options.setdefault(question_id, []).append(Option(*rest))
    return [
        Question(row.id, row.question_no, row.stem, row.is_scored, options.get(row.id, []))
        for row in question_rows
    ]


def close_session(db: Session, session_id: str, status: str, ended_at: datetime) -> bool:
    """IN_PROGRESS일 때만 닫는다. 1행을 바꿨을 때만 True. 제출과 시간 종료가 겹쳐도 채점은 한 번이다."""
    result = db.execute(
        update(exam_sessions_t)
        .where(exam_sessions_t.c.id == session_id, exam_sessions_t.c.status == IN_PROGRESS)
        .values(status=status, ended_at=ended_at)
    )
    return result.rowcount == 1


def add_answers(db: Session, session_id: str, answers: list[StoredAnswer], submitted_at: datetime) -> None:
    """고른 선택지마다 1행. 미응답 문항은 행을 남기지 않는다. 정답 여부는 저장하지 않고 조회 때 exam_options로 계산한다."""
    rows = [
        {
            "session_id": session_id,
            "question_id": a.question_id,
            "option_id": option_id,
            "submitted_at": submitted_at,
        }
        for a in answers
        for option_id in a.option_ids
    ]
    if rows:
        db.execute(insert(exam_answers_t), rows)


def set_score(db: Session, session_id: str, score: int, correct_count: int) -> None:
    db.execute(
        update(exam_sessions_t)
        .where(exam_sessions_t.c.id == session_id)
        .values(score=score, correct_count=correct_count)
    )


def remove_live_status(db: Session, session_id: str) -> None:
    """종료된 세션은 관제 화면에서 빠진다. vision_events 이력은 남긴다."""
    db.execute(delete(vision_live_status_t).where(vision_live_status_t.c.session_id == session_id))


def add_end_event(db: Session, session_id: str, status: str, ended_at: datetime) -> None:
    """세션 종료 이벤트. health에 종료 사유(SUBMITTED, TIMED_OUT)를 넣어 관제 이력에 '응시 중 → 제출 완료'로 남긴다.

    늦게 기록된 이벤트보다 앞서지 않도록 직전 이벤트 시각 이후로 맞춘다.
    """
    e = vision_events_t.c
    last_at = db.scalar(select(func.max(e.occurred_at)).where(e.session_id == session_id))
    db.execute(
        insert(vision_events_t).values(
            session_id=session_id,
            seat_state="UNKNOWN",
            health=status,
            occurred_at=max(ended_at, last_at) if last_at else ended_at,
        )
    )


def list_answers(db: Session, session_id: str) -> dict[int, StoredAnswer]:
    """선택지별 행을 문항별로 묶는다. 행이 없는 문항은 미응답이다."""
    a = exam_answers_t.c
    rows = db.execute(
        select(a.question_id, a.option_id)
        .where(a.session_id == session_id)
        .order_by(a.question_id, a.option_id)
    ).all()
    grouped: dict[int, StoredAnswer] = {}
    for row in rows:
        grouped.setdefault(row.question_id, StoredAnswer(row.question_id, [])).option_ids.append(row.option_id)
    return grouped