"""학습 진도 규칙.

- 진도율의 기준은 섹션 완료다. 진도율 = 완료 섹션 수 / 강의 전체 섹션 수(반올림).
- 단원은 그 단원의 모든 섹션을 완료하면 COMPLETED가 된다. RAG 검색의 완료 단원 범위가 이 상태를 읽는다.
- 수강(enrollments)은 강의의 모든 단원을 완료하면 COMPLETED가 되고 완료 시각을 기록한다. 기본값은 IN_PROGRESS.
- 섹션 완료는 취소하지 않는다. 같은 섹션을 다시 완료해도 결과는 같다.
- 섹션은 순서대로 연다. 학습 가능한 섹션은 완료한 섹션과 현재 섹션(학습 순서상 첫 미완료 섹션)이다.
- 수강 신청은 학생 본인만, ACTIVE 강의만 할 수 있다. 같은 강의를 다시 신청하면 409.
- 강의 목록은 신청을 받는 ACTIVE 강의만 보여 준다. ACTIVE가 아닌 수강 중 강의는 내 수강 목록에서 본다.
- 역할 검사(학생만)는 라우터의 require_student가 한다. 여기서는 수강 등록을 확인한다.
- 연속 학습일은 섹션을 완료한 날(한국 시간) 기준이다. 오늘 또는 어제부터 거꾸로 하루씩 이어진 일수를 센다.
- 모의시험 단원별 점수는 가장 최근에 끝난 세션 기준이다. 채점 규칙은 exam과 같다(복수 선택은 정답 집합과 같아야 정답, 미응답은 오답).
"""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.learning import repository
from app.domains.learning.errors import LearningErrorCode
from app.domains.learning.schemas import (
    CourseListOut,
    CourseOut,
    CourseProgressOut,
    CourseStatsOut,
    EnrollmentOut,
    ExamChapterScoreOut,
    MyEnrollmentsOut,
)


def _current_section_id(section_ids: list[int], completed: set[int]) -> int | None:
    """학습 순서상 첫 미완료 섹션. 모두 완료했으면 None."""
    return next((section_id for section_id in section_ids if section_id not in completed), None)


def _percent(completed: int, total: int) -> int:
    # 프론트 Math.round와 같게 0.5는 올림
    return int(completed * 100 / total + 0.5) if total else 0


def _accessible(row: repository.CourseProgressRow) -> set[int]:
    completed = set(row.completed_section_ids)
    current = _current_section_id(row.section_ids, completed)
    return completed if current is None else completed | {current}


def accessible_section_ids(db: Session, user_id: int, course_id: int) -> set[int]:
    """학습 가능한 섹션 ID. content 도메인이 목차 잠금과 본문 조회 제한에 사용한다. 수강 확인은 호출 측이 한다."""
    return _accessible(repository.get_course_progress(db, user_id, course_id))


def _enrollment(db: Session, user_id: int, course_id: int, *, lock: bool = False) -> repository.Enrollment:
    enrollment = repository.get_enrollment(db, user_id, course_id, lock=lock)
    if enrollment is None:
        raise AppException(LearningErrorCode.LEARNING_NOT_ENROLLED)
    return enrollment


def _progress(db: Session, user_id: int, course_id: int) -> CourseProgressOut:
    enrollment = _enrollment(db, user_id, course_id)
    row = repository.get_course_progress(db, user_id, course_id)
    total = len(row.section_ids)
    completed = len(row.completed_section_ids)
    return CourseProgressOut(
        course_id=course_id,
        status=enrollment.status,
        completed_at=enrollment.completed_at,
        total_sections=total,
        completed_sections=completed,
        completed_section_ids=row.completed_section_ids,
        current_section_id=_current_section_id(row.section_ids, set(row.completed_section_ids)),
        total_chapters=row.total_chapters,
        completed_chapter_ids=row.completed_chapter_ids,
        percent=_percent(completed, total),
    )


def get_course_progress(db: Session, user_id: int, course_id: int) -> CourseProgressOut:
    if not repository.course_exists(db, course_id):
        raise AppException(LearningErrorCode.LEARNING_COURSE_NOT_FOUND)
    return _progress(db, user_id, course_id)


def complete_section(db: Session, user_id: int, section_id: int) -> CourseProgressOut:
    location = repository.get_section_location(db, section_id)
    if location is None:
        raise AppException(LearningErrorCode.LEARNING_SECTION_NOT_FOUND)
    # 수강 행을 잠가 같은 학생·강의의 완료 요청을 하나씩 처리
    enrollment = _enrollment(db, user_id, location.course_id, lock=True)
    if section_id not in accessible_section_ids(db, user_id, location.course_id):
        raise AppException(LearningErrorCode.LEARNING_SECTION_LOCKED)

    repository.add_section_completion(db, user_id, section_id)
    chapter_status = repository.ensure_chapter_progress(db, user_id, location.chapter_id)
    if chapter_status != repository.COMPLETED and repository.is_chapter_all_completed(
        db, user_id, location.chapter_id
    ):
        repository.mark_chapter_completed(db, user_id, location.chapter_id)
    if enrollment.status != repository.COMPLETED and repository.is_course_all_completed(
        db, user_id, location.course_id
    ):
        repository.mark_enrollment_completed(db, user_id, location.course_id)
    db.commit()
    return _progress(db, user_id, location.course_id)


def _enrollment_out(row: repository.MyEnrollmentRow) -> EnrollmentOut:
    return EnrollmentOut(
        course_id=row.course_id,
        course_code=row.course_code,
        course_title=row.course_title,
        enrolled_at=row.enrolled_at,
        status=row.status,
        completed_at=row.completed_at,
        total_sections=row.total_sections,
        completed_sections=row.completed_sections,
        percent=_percent(row.completed_sections, row.total_sections),
    )


def enroll(db: Session, user_id: int, course_id: int) -> EnrollmentOut:
    # 없는 강의와 신청을 받지 않는 강의(ACTIVE 아님)는 구분하지 않는다
    if repository.get_course_status(db, course_id) != repository.COURSE_ACTIVE:
        raise AppException(LearningErrorCode.LEARNING_COURSE_NOT_FOUND)
    if not repository.add_enrollment(db, user_id, course_id):
        raise AppException(LearningErrorCode.LEARNING_ALREADY_ENROLLED)
    db.commit()
    (row,) = repository.list_my_enrollments(db, user_id, course_id)
    return _enrollment_out(row)


def list_courses(db: Session, user_id: int, keyword: str | None = None) -> CourseListOut:
    # 앞뒤 공백만 있는 검색어는 검색하지 않음
    keyword = keyword.strip() if keyword else None
    return CourseListOut(
        items=[
            CourseOut(
                course_id=row.course_id,
                course_code=row.course_code,
                course_title=row.course_title,
                total_chapters=row.total_chapters,
                total_sections=row.total_sections,
                enrolled=row.enrolled,
            )
            for row in repository.list_active_courses(db, user_id, keyword or None)
        ]
    )


def list_my_enrollments(db: Session, user_id: int) -> MyEnrollmentsOut:
    return MyEnrollmentsOut(items=[_enrollment_out(row) for row in repository.list_my_enrollments(db, user_id)])


def _streak_days(study_dates: set[date], today: date) -> int:
    """오늘(오늘 학습 전이면 어제)부터 거꾸로 이어진 학습일 수."""
    day = today if today in study_dates else today - timedelta(days=1)
    streak = 0
    while day in study_dates:
        streak += 1
        day -= timedelta(days=1)
    return streak


def get_course_stats(db: Session, user_id: int, course_id: int) -> CourseStatsOut:
    if not repository.course_exists(db, course_id):
        raise AppException(LearningErrorCode.LEARNING_COURSE_NOT_FOUND)
    _enrollment(db, user_id, course_id)
    study_dates = repository.list_study_dates(db, user_id, course_id)
    answered, correct = repository.practice_answer_counts(db, user_id, course_id)
    session = repository.get_latest_exam_session(db, user_id, course_id)
    return CourseStatsOut(
        course_id=course_id,
        tutor_question_count=repository.count_tutor_questions(db, user_id, course_id),
        streak_days=_streak_days(set(study_dates), repository.today(db)),
        last_studied_on=study_dates[0] if study_dates else None,
        practice_answered_count=answered,
        practice_correct_count=correct,
        exam_session_id=session.id if session else None,
        exam_ended_at=session.ended_at if session else None,
        exam_chapter_scores=_exam_chapter_scores(db, session) if session else [],
    )


def _exam_chapter_scores(
    db: Session, session: repository.ExamSessionRow
) -> list[ExamChapterScoreOut]:
    chosen = repository.list_exam_answers(db, session.id)
    scores: dict[int, ExamChapterScoreOut] = {}
    for question in repository.list_exam_scored_questions(db, session.exam_id):
        score = scores.setdefault(
            question.chapter_id,
            ExamChapterScoreOut(
                chapter_id=question.chapter_id, chapter_no=question.chapter_no, total=0, correct=0
            ),
        )
        score.total += 1
        picked = chosen.get(question.question_id, set())
        if picked and picked == question.correct_option_ids:
            score.correct += 1
    return sorted(scores.values(), key=lambda s: s.chapter_no)
