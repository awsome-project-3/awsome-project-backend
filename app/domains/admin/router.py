"""관리자 대시보드 API."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import require_admin
from app.core.exceptions import error_responses
from app.db.session import get_db
from app.domains.admin import service
from app.domains.admin.schemas import AuditLogItem, DashboardResponse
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

@router.get(
    "/audit-logs",
    summary="감사 로그 조회",
    description="관리자·강사의 규칙 변경, 신고 결정, 이의신청 결정, 문항 정정 이력. 최신순 최대 500건",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_ADMIN_REQUIRED),
    dependencies=[Depends(require_admin)],
)
def get_audit_logs(
    db: Annotated[Session, Depends(get_db)],
    days: Annotated[int, Query(ge=1, le=365, description="오늘부터 거슬러 조회할 일수")] = 30,
) -> list[AuditLogItem]:
    return service.list_audit_logs(db, days)
