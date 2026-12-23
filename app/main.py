import os

from fastapi import FastAPI

from app.api.router import api_router
from app.core.exceptions import AppException, app_exception_handler
from app.core.origin import HEALTH_PATH, OriginVerifyMiddleware

app = FastAPI(title="AWSome API")
app.add_middleware(OriginVerifyMiddleware, secret=os.environ.get("ORIGIN_VERIFY_SECRET", ""))
app.add_exception_handler(AppException, app_exception_handler)
app.include_router(api_router)


@app.get(HEALTH_PATH, include_in_schema=False)
def health() -> dict[str, str]:
    """로드밸런서와 쿠버네티스의 상태 확인용. DB 장애로 파드가 재시작되지 않도록 DB는 확인하지 않는다."""
    return {"status": "ok"}
