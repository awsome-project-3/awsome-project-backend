"""학습하기 본문 API: 강의 목차와 섹션 본문."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.rag_config import get_settings
from app.db.session import get_db
from app.domains.content.repository import CurriculumRepository
from app.domains.content.schemas import CourseChaptersOut, SectionContentOut
from app.domains.content.service import DEFAULT_CONTENT_ROOT, ContentService

router = APIRouter(tags=["content"])


def get_content_service(db: Annotated[Session, Depends(get_db)]) -> ContentService:
    root = get_settings().content_root
    return ContentService(CurriculumRepository(db), Path(root) if root else DEFAULT_CONTENT_ROOT)


Service = Annotated[ContentService, Depends(get_content_service)]
User = Annotated[CurrentUser, Depends(require_student)]  # 강사·관리자는 403 AUTH_STUDENT_REQUIRED


@router.get("/courses/{course_id}/chapters", response_model=CourseChaptersOut)
def get_course_chapters(course_id: int, service: Service, user: User) -> CourseChaptersOut:
    """단원 → 섹션 목차. 섹션마다 부제, 요약, 예상 시간, 쪽 제목, 본문 준비 여부를 준다."""
    return service.get_chapters(course_id, user)


@router.get("/sections/{section_id}/content", response_model=SectionContentOut)
def get_section_content(section_id: int, service: Service, user: User) -> SectionContentOut:
    """섹션 본문. `pages`는 `##` 단위 쪽이고, 그림은 Markdown 안의 mermaid 블록이다."""
    return service.get_section(section_id, user)
