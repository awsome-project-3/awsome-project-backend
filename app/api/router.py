from fastapi import APIRouter, Depends

from app.api.dependencies import get_current_user
from app.domains.admin.router import router as admin_router
from app.domains.appeal.router import router as appeal_router
from app.domains.auth.router import protected_router as auth_protected_router
from app.domains.auth.router import router as auth_public_router
from app.domains.content.router import router as content_router
from app.domains.exam.router import router as exam_router
from app.domains.harness.router import router as harness_router
from app.domains.learning.router import router as learning_router
from app.domains.monitoring.router import grafana_router
from app.domains.monitoring.router import router as monitoring_router
from app.domains.practice.router import router as practice_router
from app.domains.rag.router import admin_router as rag_admin_router
from app.domains.tutor.router import router as tutor_router
from app.domains.yolo.router import admin_router as yolo_admin_router
from app.domains.yolo.router import router as yolo_router

# 로그인 없이 호출 가능한 API. 추가 시 리뷰에서 공개 사유 확인
public_router = APIRouter()
public_router.include_router(auth_public_router)
public_router.include_router(grafana_router)  # 관리자에게 발급한 쿠키로 직접 확인

# 기본 등록 위치. 모든 API에 로그인 검사 적용, 역할 검사는 각 API에서 추가
protected_router = APIRouter(dependencies=[Depends(get_current_user)])
protected_router.include_router(auth_protected_router)
protected_router.include_router(admin_router)
protected_router.include_router(appeal_router)
protected_router.include_router(content_router)
protected_router.include_router(exam_router)
protected_router.include_router(harness_router)
protected_router.include_router(learning_router)
protected_router.include_router(monitoring_router)
protected_router.include_router(practice_router)
protected_router.include_router(tutor_router)
protected_router.include_router(rag_admin_router)
protected_router.include_router(yolo_router)
protected_router.include_router(yolo_admin_router)

api_router = APIRouter(prefix="/api")
api_router.include_router(public_router)
api_router.include_router(protected_router)
