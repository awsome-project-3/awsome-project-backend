"""시스템 상태 화면 API."""

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, get_auth_security, require_admin
from app.core.exceptions import AppException, error_responses
from app.core.metrics import GRAFANA_PATH
from app.db.session import get_db
from app.domains.auth.errors import AuthErrorCode
from app.domains.auth.settings import AuthSecurity, https_required
from app.domains.monitoring import grafana, service
from app.domains.monitoring.errors import MonitoringErrorCode
from app.domains.monitoring.schemas import MonitoringOverview, RecentPrompt, TimeRange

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


@router.get(
    "/prompts",
    summary="최근 사용자 질문 조회",
    description="AI 튜터에 입력한 최근 질문 50개를 최신순으로 제공. 작성자 정보는 포함하지 않음",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_ADMIN_REQUIRED),
    dependencies=[Depends(require_admin)],
)
def list_recent_prompts(db: Annotated[Session, Depends(get_db)]) -> list[RecentPrompt]:
    return service.get_recent_prompts(db)


@router.post(
    "/grafana-session",
    status_code=204,
    summary="Grafana 보기 시작",
    description="관리자에게 1시간 동안 Grafana를 볼 수 있는 쿠키 발급. 쿠키는 Grafana 경로에서만 전송",
    responses=error_responses(AuthErrorCode.AUTH_REQUIRED, AuthErrorCode.AUTH_ADMIN_REQUIRED),
)
def start_grafana_session(
    response: Response,
    user: Annotated[CurrentUser, Depends(require_admin)],
    security: Annotated[AuthSecurity, Depends(get_auth_security)],
) -> None:
    response.set_cookie(
        grafana.COOKIE,
        grafana.issue_session(user.id, security.signing_key),
        max_age=grafana.SESSION_SECONDS,
        path=GRAFANA_PATH,
        secure=https_required(),
        httponly=True,
        samesite="strict",
    )


# 새 탭은 Bearer 토큰을 보내지 못해 쿠키로 확인. 모든 경로에서 세션을 검사하므로 public_router에 등록
grafana_router = APIRouter(include_in_schema=False)


@grafana_router.api_route("/admin/grafana/{path:path}", methods=["GET", "POST"])
async def view_grafana(
    request: Request,
    path: str,
    security: Annotated[AuthSecurity, Depends(get_auth_security)],
) -> Response:
    if not grafana.is_valid_session(request.cookies.get(grafana.COOKIE), security.signing_key):
        raise AppException(MonitoringErrorCode.GRAFANA_SESSION_REQUIRED)
    if grafana.is_blocked(path):
        raise AppException(MonitoringErrorCode.GRAFANA_NOT_ALLOWED)
    try:
        response = await grafana.forward(request, path)
    except (httpx.HTTPError, KeyError):
        raise AppException(MonitoringErrorCode.GRAFANA_UNAVAILABLE) from None
    if response is None:
        raise AppException(MonitoringErrorCode.GRAFANA_NOT_ALLOWED)
    return response
