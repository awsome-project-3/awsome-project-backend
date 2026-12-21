from fastapi import APIRouter

from app.domains.auth.router import router as auth_router
from app.domains.harness.router import router as harness_router

api_router = APIRouter(prefix="/api")
api_router.include_router(auth_router)
api_router.include_router(harness_router)
