"""학습 진도 규칙.

- 진도율의 기준은 섹션 완료다. 진도율 = 완료 섹션 수 / 강의 전체 섹션 수(반올림).
- 단원은 그 단원의 모든 섹션을 완료하면 COMPLETED가 된다. RAG 검색의 완료 단원 범위가 이 상태를 읽는다.
- 섹션 완료는 취소하지 않는다. 같은 섹션을 다시 완료해도 결과는 같다.
- 섹션은 순서대로 연다. 학습 가능한 섹션은 완료한 섹션과 현재 섹션(학습 순서상 첫 미완료 섹션)이다.
- 역할 검사(학생만)는 라우터의 require_student가 한다. 여기서는 수강 등록을 확인한다.
"""

from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.domains.learning import repository
from app.domains.learning.errors import LearningErrorCode
from app.domains.learning.schemas import CourseProgressOut


def _current_section_id(section_ids: list[int], completed: set[int]) -> int | None:
    """학습 순서상 첫 미완료 섹션. 모두 완료했으면 None."""
    return next((section_id for section_id in section_ids if section_id not in completed), None)


def _accessible(row: repository.CourseProgressRow) -> set[int]:
    completed = set(row.completed_section_ids)
    current = _current_section_id(row.section_ids, completed)
    return completed if current is None else completed | {current}


def accessible_section_ids(db: Session, user_id: int, course_id: int) -> set[int]:
    """학습 가능한 섹션 ID. content 도메인이 목차 잠금과 본문 조회 제한에 사용한다. 수강 확인은 호출 측이 한다."""
    return _accessible(repository.get_course_progress(db, user_id, course_id))


def _ensure_enrolled(db: Session, user_id: int, course_id: int) -> None:
    if not repository.is_enrolled(db, user_id, course_id):
        raise AppException(LearningErrorCode.LEARNING_NOT_ENROLLED)


def _progress(db: Session, user_id: int, course_id: int) -> CourseProgressOut:
    row = repository.get_course_progress(db, user_id, course_id)
    total = len(row.section_ids)
    completed = len(row.completed_section_ids)
    return CourseProgressOut(
        course_id=course_id,
        total_sections=total,
        completed_sections=completed,
        completed_section_ids=row.completed_section_ids,
        current_section_id=_current_section_id(row.section_ids, set(row.completed_section_ids)),
        total_chapters=row.total_chapters,
        completed_chapter_ids=row.completed_chapter_ids,
        # 프론트 Math.round와 같게 0.5는 올림
        percent=int(completed * 100 / total + 0.5) if total else 0,
    )


def get_course_progress(db: Session, user_id: int, course_id: int) -> CourseProgressOut:
    if not repository.course_exists(db, course_id):
        raise AppException(LearningErrorCode.LEARNING_COURSE_NOT_FOUND)
    _ensure_enrolled(db, user_id, course_id)
    return _progress(db, user_id, course_id)


def complete_section(db: Session, user_id: int, section_id: int) -> CourseProgressOut:
    location = repository.get_section_location(db, section_id)
    if location is None:
        raise AppException(LearningErrorCode.LEARNING_SECTION_NOT_FOUND)
    _ensure_enrolled(db, user_id, location.course_id)
    if section_id not in accessible_section_ids(db, user_id, location.course_id):
        raise AppException(LearningErrorCode.LEARNING_SECTION_LOCKED)

    repository.add_section_completion(db, user_id, section_id)
    status = repository.lock_chapter_progress(db, user_id, location.chapter_id)
    if status != repository.CHAPTER_COMPLETED and repository.is_chapter_all_completed(
        db, user_id, location.chapter_id
    ):
        repository.mark_chapter_completed(db, user_id, location.chapter_id)
    db.commit()
    return _progress(db, user_id, location.course_id)
