"""학습 진도 DB 접근.

강의·단원·섹션·수강 테이블은 다른 담당의 ORM 모델을 import하지 않고 경량 테이블 참조로 조회한다.
section_completions, chapter_progress, enrollments의 수강 상태(status, completed_at)는 이 도메인이 쓴다.
"""

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import (
    ColumnElement,
    Date,
    cast,
    column,
    exists,
    func,
    select,
    table,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

courses_t = table("courses", column("id"), column("code"), column("title"), column("status"))
chapters_t = table("chapters", column("id"), column("course_id"), column("chapter_no"))
sections_t = table("sections", column("id"), column("chapter_id"), column("sort_order"))
enrollments_t = table(
    "enrollments",
    column("user_id"),
    column("course_id"),
    column("enrolled_at"),
    column("status"),
    column("completed_at"),
)
section_completions_t = table(
    "section_completions", column("user_id"), column("section_id"), column("completed_at")
)
# 진도 통계용. 튜터 도메인 테이블은 읽기만 한다
tutor_threads_t = table("tutor_threads", column("id"), column("user_id"), column("course_id"), column("mode"))
tutor_messages_t = table("tutor_messages", column("thread_id"), column("role"))
# 진도 통계용. AI가 질문하기·모의시험 테이블도 읽기만 한다
practice_sets_t = table(
    "practice_sets", column("id"), column("user_id"), column("chapter_id"), column("kind")
)
practice_answers_t = table("practice_answers", column("set_id"), column("is_correct"))
exams_t = table("exams", column("id"), column("course_id"))
exam_sessions_t = table(
    "exam_sessions",
    column("id"),
    column("exam_id"),
    column("user_id"),
    column("status"),
    column("ended_at"),
)
exam_questions_t = table(
    "exam_questions", column("id"), column("exam_id"), column("chapter_id"), column("is_scored")
)
exam_options_t = table("exam_options", column("id"), column("question_id"), column("is_correct"))
exam_answers_t = table("exam_answers", column("session_id"), column("question_id"), column("option_id"))
# 채점이 끝난 모의시험 세션 상태
EXAM_CLOSED = ("SUBMITTED", "TIMED_OUT")
chapter_progress_t = table(
    "chapter_progress", column("user_id"), column("chapter_id"), column("status"), column("completed_at")
)

# 단원 진도와 수강 상태가 같은 값을 쓴다
IN_PROGRESS = "IN_PROGRESS"
COMPLETED = "COMPLETED"
# 수강 신청을 받는 강의 상태
COURSE_ACTIVE = "ACTIVE"
# 학습일은 한국 시간 날짜로 센다
STUDY_TIMEZONE = "Asia/Seoul"


@dataclass(frozen=True)
class Enrollment:
    status: str
    completed_at: datetime | None


@dataclass(frozen=True)
class SectionLocation:
    section_id: int
    chapter_id: int
    course_id: int


@dataclass(frozen=True)
class CourseProgressRow:
    section_ids: list[int]  # 학습 순서(단원 번호, 섹션 순서)
    completed_section_ids: list[int]  # 학습 순서
    total_chapters: int
    completed_chapter_ids: list[int]


@dataclass(frozen=True)
class MyEnrollmentRow:
    course_id: int
    course_code: str
    course_title: str
    enrolled_at: datetime
    status: str
    completed_at: datetime | None
    total_sections: int
    completed_sections: int


@dataclass(frozen=True)
class ExamSessionRow:
    id: str
    exam_id: int
    ended_at: datetime


@dataclass(frozen=True)
class ExamQuestionRow:
    question_id: int
    chapter_id: int
    chapter_no: int
    correct_option_ids: frozenset[int]


@dataclass(frozen=True)
class CourseRow:
    course_id: int
    course_code: str
    course_title: str
    total_chapters: int
    total_sections: int
    enrolled: bool


def _contains_pattern(keyword: str) -> str:
    """ILIKE 부분 일치 패턴. 사용자가 입력한 %, _, \\는 글자 그대로 찾도록 이스케이프."""
    escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_active_courses(db: Session, user_id: int, keyword: str | None = None) -> list[CourseRow]:
    """수강 신청을 받는 강의(ACTIVE)와 단원·섹션 수, 학생의 수강 여부. 강의 ID 순.

    keyword가 있으면 강의 이름 또는 코드에 포함된 강의만(대소문자 구분 없음).
    """
    total_chapters = (
        select(func.count()).select_from(chapters_t).where(chapters_t.c.course_id == courses_t.c.id).scalar_subquery()
    )
    total_sections = (
        select(func.count())
        .select_from(sections_t)
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .where(chapters_t.c.course_id == courses_t.c.id)
        .scalar_subquery()
    )
    enrolled = exists().where(enrollments_t.c.user_id == user_id, enrollments_t.c.course_id == courses_t.c.id)
    stmt = (
        select(courses_t.c.id, courses_t.c.code, courses_t.c.title, total_chapters, total_sections, enrolled)
        .where(courses_t.c.status == COURSE_ACTIVE)
        .order_by(courses_t.c.id)
    )
    if keyword:
        pattern = _contains_pattern(keyword)
        stmt = stmt.where(
            courses_t.c.title.ilike(pattern, escape="\\") | courses_t.c.code.ilike(pattern, escape="\\")
        )
    return [CourseRow(*row) for row in db.execute(stmt).all()]


def course_exists(db: Session, course_id: int) -> bool:
    return bool(db.scalar(select(exists().where(courses_t.c.id == course_id))))


def get_course_status(db: Session, course_id: int) -> str | None:
    """강의 상태. 강의가 없으면 None."""
    return db.scalar(select(courses_t.c.status).where(courses_t.c.id == course_id))


def add_enrollment(db: Session, user_id: int, course_id: int) -> bool:
    """수강 행을 만든다. 이미 수강 중이면 아무것도 하지 않고 False를 돌려준다."""
    # rowcount는 드라이버에 따라 -1이 나올 수 있어 RETURNING으로 판단
    created = db.execute(
        insert(enrollments_t)
        .values(user_id=user_id, course_id=course_id)
        .on_conflict_do_nothing(index_elements=["user_id", "course_id"])
        .returning(enrollments_t.c.user_id)
    ).first()
    return created is not None


def list_my_enrollments(db: Session, user_id: int, course_id: int | None = None) -> list[MyEnrollmentRow]:
    """학생의 수강 목록과 강의별 섹션 진도. 최근 신청 순. course_id를 주면 그 강의만."""
    total = (
        select(func.count())
        .select_from(sections_t)
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .where(chapters_t.c.course_id == enrollments_t.c.course_id)
        .scalar_subquery()
    )
    completed = (
        select(func.count())
        .select_from(section_completions_t)
        .join(sections_t, sections_t.c.id == section_completions_t.c.section_id)
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .where(
            section_completions_t.c.user_id == user_id,
            chapters_t.c.course_id == enrollments_t.c.course_id,
        )
        .scalar_subquery()
    )
    stmt = (
        select(
            courses_t.c.id,
            courses_t.c.code,
            courses_t.c.title,
            enrollments_t.c.enrolled_at,
            enrollments_t.c.status,
            enrollments_t.c.completed_at,
            total,
            completed,
        )
        .join(courses_t, courses_t.c.id == enrollments_t.c.course_id)
        .where(enrollments_t.c.user_id == user_id)
        .order_by(enrollments_t.c.enrolled_at.desc(), courses_t.c.id)
    )
    if course_id is not None:
        stmt = stmt.where(enrollments_t.c.course_id == course_id)
    return [MyEnrollmentRow(*row) for row in db.execute(stmt).all()]


def get_enrollment(db: Session, user_id: int, course_id: int, *, lock: bool = False) -> Enrollment | None:
    """수강 정보. lock이면 행 잠금을 건다.

    섹션 완료 처리는 수강 행을 먼저 잠가 같은 학생·강의의 요청을 하나씩 처리한다.
    그래서 단원 완료·강의 완료를 판단할 때 동시에 들어온 다른 섹션 완료를 놓치지 않는다.
    """
    stmt = select(enrollments_t.c.status, enrollments_t.c.completed_at).where(
        enrollments_t.c.user_id == user_id, enrollments_t.c.course_id == course_id
    )
    row = db.execute(stmt.with_for_update() if lock else stmt).first()
    return Enrollment(*row) if row else None


def get_section_location(db: Session, section_id: int) -> SectionLocation | None:
    row = db.execute(
        select(sections_t.c.id, chapters_t.c.id, chapters_t.c.course_id)
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .where(sections_t.c.id == section_id)
    ).first()
    return SectionLocation(*row) if row else None


def add_section_completion(db: Session, user_id: int, section_id: int) -> None:
    """이미 완료한 섹션이면 아무것도 하지 않는다. 처음 완료한 시각을 유지한다."""
    db.execute(
        insert(section_completions_t)
        .values(user_id=user_id, section_id=section_id)
        .on_conflict_do_nothing(index_elements=["user_id", "section_id"])
    )


def ensure_chapter_progress(db: Session, user_id: int, chapter_id: int) -> str:
    """단원 진도 행을 만들고(없으면 IN_PROGRESS) 상태를 돌려준다."""
    db.execute(
        insert(chapter_progress_t)
        .values(user_id=user_id, chapter_id=chapter_id, status=IN_PROGRESS)
        .on_conflict_do_nothing(index_elements=["user_id", "chapter_id"])
    )
    return db.execute(
        select(chapter_progress_t.c.status).where(
            chapter_progress_t.c.user_id == user_id, chapter_progress_t.c.chapter_id == chapter_id
        )
    ).scalar_one()


def _remaining_sections(db: Session, user_id: int, *conditions: object) -> int:
    """조건에 맞는 섹션 중 아직 완료하지 않은 섹션 수."""
    return db.scalar(
        select(func.count())
        .select_from(sections_t)
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .where(
            *conditions,
            ~exists().where(
                section_completions_t.c.user_id == user_id,
                section_completions_t.c.section_id == sections_t.c.id,
            ),
        )
    )


def is_chapter_all_completed(db: Session, user_id: int, chapter_id: int) -> bool:
    return _remaining_sections(db, user_id, sections_t.c.chapter_id == chapter_id) == 0


def is_course_all_completed(db: Session, user_id: int, course_id: int) -> bool:
    return _remaining_sections(db, user_id, chapters_t.c.course_id == course_id) == 0


def mark_chapter_completed(db: Session, user_id: int, chapter_id: int) -> None:
    db.execute(
        update(chapter_progress_t)
        .where(chapter_progress_t.c.user_id == user_id, chapter_progress_t.c.chapter_id == chapter_id)
        .values(status=COMPLETED, completed_at=func.now())
    )


def mark_enrollment_completed(db: Session, user_id: int, course_id: int) -> None:
    db.execute(
        update(enrollments_t)
        .where(enrollments_t.c.user_id == user_id, enrollments_t.c.course_id == course_id)
        .values(status=COMPLETED, completed_at=func.now())
    )


def get_course_progress(db: Session, user_id: int, course_id: int) -> CourseProgressRow:
    section_rows = db.execute(
        select(sections_t.c.id, section_completions_t.c.section_id.is_not(None))
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .outerjoin(
            section_completions_t,
            (section_completions_t.c.section_id == sections_t.c.id)
            & (section_completions_t.c.user_id == user_id),
        )
        .where(chapters_t.c.course_id == course_id)
        .order_by(chapters_t.c.chapter_no, sections_t.c.sort_order)
    ).all()
    total_chapters = db.scalar(
        select(func.count()).select_from(chapters_t).where(chapters_t.c.course_id == course_id)
    )
    completed_chapter_ids = db.scalars(
        select(chapter_progress_t.c.chapter_id)
        .join(chapters_t, chapters_t.c.id == chapter_progress_t.c.chapter_id)
        .where(
            chapter_progress_t.c.user_id == user_id,
            chapter_progress_t.c.status == COMPLETED,
            chapters_t.c.course_id == course_id,
        )
        .order_by(chapter_progress_t.c.chapter_id)
    ).all()
    return CourseProgressRow(
        section_ids=[section_id for section_id, _ in section_rows],
        completed_section_ids=[section_id for section_id, done in section_rows if done],
        total_chapters=total_chapters or 0,
        completed_chapter_ids=list(completed_chapter_ids),
    )


def count_tutor_questions(db: Session, user_id: int, course_id: int) -> int:
    """학습 중(LEARNING) 튜터에게 보낸 질문 수. 모의시험 중 대화(EXAM)는 제외."""
    stmt = (
        select(func.count())
        .select_from(tutor_messages_t)
        .join(tutor_threads_t, tutor_threads_t.c.id == tutor_messages_t.c.thread_id)
        .where(
            tutor_threads_t.c.user_id == user_id,
            tutor_threads_t.c.course_id == course_id,
            tutor_threads_t.c.mode == "LEARNING",
            tutor_messages_t.c.role == "USER",
        )
    )
    return db.scalar(stmt) or 0


def _local_date(value: ColumnElement[datetime]) -> ColumnElement[date]:
    return cast(func.timezone(STUDY_TIMEZONE, value), Date)


def today(db: Session) -> date:
    """DB 기준 오늘 날짜(한국 시간)."""
    return db.scalar(select(_local_date(func.now())))


def list_study_dates(db: Session, user_id: int, course_id: int) -> list[date]:
    """강의의 섹션을 완료한 날짜(한국 시간). 최근 날짜 순, 중복 없음."""
    day = _local_date(section_completions_t.c.completed_at).label("day")
    stmt = (
        select(day)
        .select_from(section_completions_t)
        .join(sections_t, sections_t.c.id == section_completions_t.c.section_id)
        .join(chapters_t, chapters_t.c.id == sections_t.c.chapter_id)
        .where(section_completions_t.c.user_id == user_id, chapters_t.c.course_id == course_id)
        .group_by(day)
        .order_by(day.desc())
    )
    return list(db.scalars(stmt).all())


def practice_answer_counts(db: Session, user_id: int, course_id: int) -> tuple[int, int]:
    """완료한 단원의 AI가 질문하기 답안 수와 정답 수. 재응시를 포함한 모든 풀이의 답안."""
    a, s = practice_answers_t.c, practice_sets_t.c
    stmt = (
        select(func.count(), func.count().filter(a.is_correct.is_(True)))
        .select_from(practice_answers_t)
        .join(practice_sets_t, s.id == a.set_id)
        .join(chapters_t, chapters_t.c.id == s.chapter_id)
        .join(
            chapter_progress_t,
            (chapter_progress_t.c.chapter_id == s.chapter_id)
            & (chapter_progress_t.c.user_id == s.user_id),
        )
        .where(
            s.user_id == user_id,
            s.kind == "PRACTICE",
            chapters_t.c.course_id == course_id,
            chapter_progress_t.c.status == COMPLETED,
        )
    )
    answered, correct = db.execute(stmt).one()
    return answered, correct


def get_latest_exam_session(db: Session, user_id: int, course_id: int) -> ExamSessionRow | None:
    """강의 모의시험 중 가장 최근에 끝난(채점된) 세션."""
    e = exam_sessions_t.c
    row = db.execute(
        select(e.id, e.exam_id, e.ended_at)
        .join(exams_t, exams_t.c.id == e.exam_id)
        .where(e.user_id == user_id, exams_t.c.course_id == course_id, e.status.in_(EXAM_CLOSED))
        .order_by(e.ended_at.desc())
        .limit(1)
    ).first()
    return ExamSessionRow(*row) if row else None


def list_exam_scored_questions(db: Session, exam_id: int) -> list[ExamQuestionRow]:
    """시험의 채점 문항과 단원, 정답 선택지. 단원이 없는 문항은 제외."""
    q = exam_questions_t.c
    rows = db.execute(
        select(q.id, q.chapter_id, chapters_t.c.chapter_no, exam_options_t.c.id)
        .join(chapters_t, chapters_t.c.id == q.chapter_id)
        .outerjoin(
            exam_options_t,
            (exam_options_t.c.question_id == q.id) & exam_options_t.c.is_correct.is_(True),
        )
        .where(q.exam_id == exam_id, q.is_scored.is_(True))
    ).all()
    questions: dict[int, tuple[int, int, set[int]]] = {}
    for question_id, chapter_id, chapter_no, option_id in rows:
        entry = questions.setdefault(question_id, (chapter_id, chapter_no, set()))
        if option_id is not None:
            entry[2].add(option_id)
    return [
        ExamQuestionRow(question_id, chapter_id, chapter_no, frozenset(options))
        for question_id, (chapter_id, chapter_no, options) in questions.items()
    ]


def list_exam_answers(db: Session, session_id: str) -> dict[int, set[int]]:
    """세션의 문항별 고른 선택지. 복수 선택은 선택지마다 한 행."""
    a = exam_answers_t.c
    chosen: dict[int, set[int]] = {}
    for question_id, option_id in db.execute(
        select(a.question_id, a.option_id).where(a.session_id == session_id)
    ).all():
        chosen.setdefault(question_id, set()).add(option_id)
    return chosen
