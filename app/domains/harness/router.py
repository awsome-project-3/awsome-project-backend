"""HTTP endpoints for the harness domain."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, get_current_user, require_student
from app.core.exceptions import validation_route
from app.db.session import get_db
from app.domains.harness import service
from app.domains.harness.errors import HarnessErrorCode
from app.domains.harness.schemas import (
    BlockReportCreate,
    BlockReportResponse,
    HarnessRuleChangeResponse,
    HarnessRuleCreate,
    HarnessRuleListItem,
    HarnessRuleResponse,
    HarnessRuleUpdate,
)

report_router = APIRouter(
    prefix="/block-reports",
    tags=["차단 신고"],
    route_class=validation_route(HarnessErrorCode.HARNESS_INVALID_REQUEST),
)

Db = Annotated[Session, Depends(get_db)]
Student = Annotated[CurrentUser, Depends(require_student)]
LoginUser = Annotated[CurrentUser, Depends(get_current_user)]


@report_router.post(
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


@report_router.get(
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


# 관리자 역할은 공통 권한 확인에서 처리. 적용 전에는 배포 금지
rule_router = APIRouter(
    prefix="/harness-rules",
    tags=["하네스 규칙"],
    route_class=validation_route(HarnessErrorCode.HARNESS_INVALID_REQUEST),
    dependencies=[Depends(get_current_user)],
    responses={
        400: {"description": "운영 환경에서 HTTPS 필요"},
        401: {"description": "로그인하지 않음"},
        403: {"description": "관리자가 아님"},
        503: {"description": "인증 서비스 사용 불가"},
    },
)


@rule_router.get("", summary="하네스 규칙 목록 조회")
def list_rules(db: Db) -> list[HarnessRuleListItem]:
    return service.list_rules(db)


@rule_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="답변 검사 규칙 등록",
    responses={409: {"description": "이미 있는 규칙 코드"}},
)
def create_rule(
    payload: HarnessRuleCreate, user: LoginUser, db: Db
) -> HarnessRuleResponse:
    return service.create_rule(db, user.id, payload)


@rule_router.patch(
    "/{rule_id}",
    summary="하네스 규칙 수정",
    responses={404: {"description": "규칙 없음"}},
)
def update_rule(
    rule_id: int, payload: HarnessRuleUpdate, user: LoginUser, db: Db
) -> HarnessRuleResponse:
    return service.update_rule(db, user.id, rule_id, payload)


@rule_router.get(
    "/{rule_id}/changes",
    summary="하네스 규칙 변경 이력 조회",
    responses={404: {"description": "규칙 없음"}},
)
def list_rule_changes(rule_id: int, db: Db) -> list[HarnessRuleChangeResponse]:
    return service.list_rule_changes(db, rule_id)


router = APIRouter()
router.include_router(report_router)
router.include_router(rule_router)
