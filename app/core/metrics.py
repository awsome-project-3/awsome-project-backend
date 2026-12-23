"""Prometheus가 수집하는 API 지표.

METRICS_PORT가 있을 때만 별도 포트로 공개한다(운영 전용).
서비스 포트와 분리해 로드밸런서를 통해 외부에서 볼 수 없다. 질문 내용과 사용자 정보는 담지 않는다.
"""

import os
import time
from collections.abc import Callable
from functools import wraps
from inspect import iscoroutinefunction

from prometheus_client import Counter, Histogram, start_http_server
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.origin import HEALTH_PATH

# 화면 파일까지 중계해 요청이 많으므로 API 지표에서 제외
GRAFANA_PATH = "/api/admin/grafana"

HTTP_REQUESTS = Counter("http_requests", "API 요청 수", ["method", "route", "status"])
HTTP_SECONDS = Histogram(
    "http_request_duration_seconds",
    "API 응답 시간",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60),
)
LLM_SECONDS = Histogram(
    "llm_request_duration_seconds",
    "AI 모델 응답 시간(성공한 호출)",
    ["feature"],
    buckets=(0.5, 1, 1.5, 2, 3, 4, 5, 6, 8, 10, 15, 30),
)
LLM_FAILURES = Counter("llm_request_failures", "AI 모델 호출 실패 수", ["feature"])
TUTOR_STAGE_SECONDS = Histogram(
    "tutor_stage_duration_seconds",
    "튜터 처리 구간별 시간",
    ["stage"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 30),
)

# 처음 1건도 증가량으로 계산되도록 0부터 노출
for _feature in ("TUTOR", "JUDGE"):
    LLM_SECONDS.labels(_feature)
    LLM_FAILURES.labels(_feature)
for _stage in ("check", "search_materials", "search_docs"):
    TUTOR_STAGE_SECONDS.labels(_stage)


def measure_tutor_stage[F: Callable](stage: str) -> Callable[[F], F]:
    """튜터 그래프의 단계 함수에 붙여 실행 시간을 기록."""

    def decorate(function: F) -> F:
        timer = TUTOR_STAGE_SECONDS.labels(stage)
        if not iscoroutinefunction(function):
            return timer.time()(function)

        @wraps(function)
        async def measured(*args, **kwargs):
            with timer.time():
                return await function(*args, **kwargs)

        return measured

    return decorate


class MetricsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or path == HEALTH_PATH or path.startswith(GRAFANA_PATH):
            await self.app(scope, receive, send)
            return

        status = 500  # 응답을 시작하기 전에 예외가 나면 500으로 처리됨

        async def record_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        started = time.perf_counter()
        try:
            await self.app(scope, receive, record_status)
        finally:
            # 실제 주소 대신 경로 형식을 사용해 ID마다 지표가 늘어나지 않게 함
            route = getattr(scope.get("route"), "path", "unmatched")
            HTTP_REQUESTS.labels(scope["method"], route, str(status)).inc()
            HTTP_SECONDS.labels(scope["method"], route).observe(time.perf_counter() - started)


def start_metrics_server() -> None:
    port = os.environ.get("METRICS_PORT")
    if port:
        start_http_server(int(port))
