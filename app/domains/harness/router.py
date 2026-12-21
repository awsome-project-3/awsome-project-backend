"""HTTP endpoints for the harness domain."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, require_student
from app.core.exceptions import validation_route
from app.db.session import get_db
from app.domains.harness import service
from app.domains.harness.errors import HarnessErrorCode
from app.domains.harness.schemas import BlockReportCreate, BlockReportResponse

router = APIRouter(
    prefix="/block-reports",
    tags=["차단 신고"],
    route_class=validation_route(HarnessErrorCode.HARNESS_INVALID_REQUEST),
)

Db = Annotated[Session, Depends(get_db)]
Student = Annotated[CurrentUser, Depends(require_student)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="차단 신고",
    responses={
        400: {"description": "운영 환경에서 HTTPS 필요"},
        401: {"description": "로그인하지 않음"},
        403: {"description": "수강생이 아니거나 본인의 차단 건이 아님"},
        404: {"description": "차단 이벤트 없음"},
        409: {"description": "이미 신고한 차단 건"},
        503: {"description": "인증 서비스 사용 불가"},
    },
)
def create_block_report(
    payload: BlockReportCreate, user: Student, db: Db
) -> BlockReportResponse:
    return service.create_block_report(db, user.id, payload)


@router.get(
    "/{report_id}",
    summary="내 신고 결과 조회",
    responses={
        400: {"description": "운영 환경에서 HTTPS 필요"},
        401: {"description": "로그인하지 않음"},
        403: {"description": "수강생이 아니거나 본인의 신고가 아님"},
        404: {"description": "신고 없음"},
        503: {"description": "인증 서비스 사용 불가"},
    },
)
def get_block_report(report_id: int, user: Student, db: Db) -> BlockReportResponse:
    return service.get_block_report(db, user.id, report_id)
