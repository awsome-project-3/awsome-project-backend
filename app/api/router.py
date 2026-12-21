from fastapi import APIRouter

from app.domains.harness.router import router as harness_router

api_router = APIRouter(prefix="/api")
api_router.include_router(harness_router)
