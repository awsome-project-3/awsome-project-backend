from fastapi import APIRouter

from app.domains.auth.router import router as auth_router
from app.domains.content.router import router as content_router
from app.domains.harness.router import router as harness_router
from app.domains.rag.router import admin_router as rag_admin_router
from app.domains.tutor.router import router as tutor_router

api_router = APIRouter(prefix="/api")
api_router.include_router(auth_router)
api_router.include_router(content_router)
api_router.include_router(harness_router)
api_router.include_router(rag_admin_router)
api_router.include_router(tutor_router)
