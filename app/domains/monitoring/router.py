"""시스템 상태 화면 API."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import require_admin
from app.core.exceptions import error_responses
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.monitoring import service
from app.domains.monitoring.schemas import MonitoringOverview, TimeRange

router = APIRouter(prefix="/admin/monitoring", tags=["시스템 상태"])


@router.get(
    "/overview",
    summary="시스템 상태 조회",
    description="Prometheus, CloudWatch, DB, Redis의 값을 모아 제공. 조회하지 못한 값은 null",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_ADMIN_REQUIRED),
    dependencies=[Depends(require_admin)],
)
def get_overview(
    db: Annotated[Session, Depends(get_db)],
    time_range: Annotated[TimeRange, Query(alias="range", description="그래프 조회 기간")] = "1h",
) -> MonitoringOverview:
    return service.get_overview(db, time_range)
