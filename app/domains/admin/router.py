"""관리자 대시보드 API."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import require_admin
from app.core.exceptions import error_responses
from app.db.session import get_db
from app.domains.admin import service
from app.domains.admin.schemas import DashboardResponse
from app.domains.auth.errors import AuthErrorCode

router = APIRouter(prefix="/admin", tags=["관리자 대시보드"])


@router.get(
    "/dashboard",
    summary="관리자 대시보드 조회",
    description="오늘 학습자, AI 호출과 비용, 하네스 차단, 처리 대기, 최근 감사 로그. 날짜는 서울 기준",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_ADMIN_REQUIRED),
    dependencies=[Depends(require_admin)],
)
def get_dashboard(db: Annotated[Session, Depends(get_db)]) -> DashboardResponse:
    return service.get_dashboard(db)
