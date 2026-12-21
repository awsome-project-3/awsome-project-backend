"""최상위 API 라우터. /api 접두사는 이 라우터에서만 선언한다(conventions.md)."""

from fastapi import APIRouter

from app.domains.rag.router import admin_router as rag_admin_router

api_router = APIRouter(prefix="/api")
api_router.include_router(rag_admin_router)
