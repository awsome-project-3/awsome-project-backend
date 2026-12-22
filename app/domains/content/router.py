"""학습하기 본문 API: 강의 목차와 섹션 본문."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi import Path as PathParam
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.exceptions import error_responses
from app.core.rag_config import get_settings
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.content.errors import ContentErrorCode
from app.domains.content.repository import CurriculumRepository
from app.domains.content.schemas import CourseChaptersOut, SectionContentOut
from app.domains.content.service import DEFAULT_CONTENT_ROOT, ContentService
from app.domains.learning import service as learning

router = APIRouter(
    tags=["학습하기"],
    responses=error_responses(
        AuthErrorCode.AUTH_REQUIRED,
        AuthErrorCode.AUTH_STUDENT_REQUIRED,
        ContentErrorCode.CONTENT_NOT_ENROLLED,
        ContentErrorCode.CONTENT_UNAVAILABLE,
    ),
)


class LearningSectionAccess:
    """learning 도메인의 섹션 잠금 규칙을 content 서비스에 연결한다."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def accessible_section_ids(self, user_id: int, course_id: int) -> set[int]:
        return learning.accessible_section_ids(self._db, user_id, course_id)


def get_content_service(db: Annotated[Session, Depends(get_db)]) -> ContentService:
    root = get_settings().content_root
    return ContentService(
        CurriculumRepository(db), LearningSectionAccess(db), Path(root) if root else DEFAULT_CONTENT_ROOT
    )


Service = Annotated[ContentService, Depends(get_content_service)]
User = Annotated[CurrentUser, Depends(require_student)]  # 강사·관리자는 403 AUTH_STUDENT_REQUIRED


@router.get(
    "/courses/{course_id}/chapters",
    response_model=CourseChaptersOut,
    summary="강의 목차 조회",
    description=(
        "강의의 단원 → 섹션 목차를 단원 번호, 섹션 순서대로 반환. "
        "섹션마다 부제, 요약, 예상 학습 시간, 쪽 제목, 본문 준비 여부, 잠김 여부 포함. 수강 등록한 수강생만 조회 가능."
    ),
    responses=error_responses(ContentErrorCode.CONTENT_COURSE_NOT_FOUND),
)
def get_course_chapters(
    course_id: Annotated[int, PathParam(description="강의 ID")], service: Service, user: User
) -> CourseChaptersOut:
    return service.get_chapters(course_id, user)


@router.get(
    "/sections/{section_id}/content",
    response_model=SectionContentOut,
    summary="섹션 본문 조회",
    description=(
        "섹션 본문을 `##` 단위 쪽으로 나눠 반환. 쪽의 `markdown`은 Markdown이며 그림은 ```mermaid 블록 그대로 포함. "
        "그림 번호·캡션은 `figures`, 이전·다음 섹션은 `prev_section_id`·`next_section_id`로 제공. "
        "이전 섹션을 모두 완료하지 않은 섹션은 잠겨 있어 조회 불가. 수강 등록한 수강생만 조회 가능."
    ),
    responses=error_responses(
        ContentErrorCode.CONTENT_SECTION_NOT_FOUND,
        ContentErrorCode.CONTENT_NOT_READY,
        ContentErrorCode.CONTENT_SECTION_LOCKED,
    ),
)
def get_section_content(
    section_id: Annotated[int, PathParam(description="섹션 ID")], service: Service, user: User
) -> SectionContentOut:
    return service.get_section(section_id, user)
