import os

from fastapi import FastAPI

from app.api.router import api_router
from app.core.exceptions import AppException, app_exception_handler
from app.core.metrics import MetricsMiddleware, start_metrics_server
from app.core.origin import HEALTH_PATH, OriginVerifyMiddleware

app = FastAPI(title="AWSome API")
# 먼저 추가한 것이 안쪽에서 실행됨. 비밀 헤더 검증을 통과한 요청만 집계
app.add_middleware(MetricsMiddleware)
app.add_middleware(OriginVerifyMiddleware, secret=os.environ.get("ORIGIN_VERIFY_SECRET", ""))
app.add_exception_handler(AppException, app_exception_handler)
app.include_router(api_router)
start_metrics_server()


@app.get(HEALTH_PATH, include_in_schema=False)
def health() -> dict[str, str]:
    """로드밸런서와 쿠버네티스의 상태 확인용. DB 장애로 파드가 재시작되지 않도록 DB는 확인하지 않는다."""
    return {"status": "ok"}
