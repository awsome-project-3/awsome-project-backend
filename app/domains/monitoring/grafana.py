"""관리자에게만 Grafana를 읽기 전용으로 중계.

브라우저의 새 탭은 로그인 토큰(Bearer)을 보내지 못하므로, 관리자 확인 후 이 경로에서만 쓰는
쿠키를 발급한다. Grafana는 클러스터 안에만 있고 이 중계를 거쳐야만 볼 수 있다.
"""

import os
import re
from collections.abc import AsyncIterator, Mapping
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import httpx
import jwt
from fastapi import Request
from starlette.responses import StreamingResponse

from app.core.metrics import GRAFANA_PATH

COOKIE = "awsome_grafana"
SESSION_SECONDS = 3600
_AUDIENCE = "awsome-grafana"  # 로그인 토큰과 구분. 서로 바꿔 쓸 수 없음
_ALGORITHM = "HS256"
_MAX_BODY_BYTES = 1_000_000

# 로그인·관리 기능은 중계하지 않음. 필요한 작업은 클러스터 접속 후 Grafana에 직접 로그인
_BLOCKED_PATHS = re.compile(r"^/*(login|logout|signup|api/(admin|user/password|login))(/|$)", re.I)
# 접속자 정보와 로그인 정보는 Grafana에 전달하지 않음
_REQUEST_HEADERS = re.compile(
    r"^(accept|accept-encoding|accept-language|content-type|if-none-match|if-modified-since"
    r"|x-(datasource|plugin|query|panel|dashboard|grafana)-[a-z-]+)$"
)
_RESPONSE_HEADERS = {
    "cache-control",
    "content-encoding",
    "content-length",
    "content-type",
    "etag",
    "last-modified",
    "location",
    "x-content-type-options",
    "x-frame-options",
}


def issue_session(user_id: int, signing_key: str) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=SESSION_SECONDS)
    return jwt.encode(
        {"sub": str(user_id), "aud": _AUDIENCE, "exp": expires_at}, signing_key, _ALGORITHM
    )


def is_valid_session(token: str | None, signing_key: str) -> bool:
    try:
        jwt.decode(
            token or "",
            signing_key,
            algorithms=[_ALGORITHM],
            audience=_AUDIENCE,
            options={"require": ["sub", "aud", "exp"]},
        )
    except jwt.InvalidTokenError:
        return False
    return True


def is_blocked(path: str) -> bool:
    return ".." in path or _BLOCKED_PATHS.match(path) is not None


@lru_cache(maxsize=1)
def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=os.environ["GRAFANA_URL"], timeout=30)


def _pick(headers: Mapping[str, str], allowed: re.Pattern[str]) -> dict[str, str]:
    return {name: value for name, value in headers.items() if allowed.match(name.lower())}


async def forward(request: Request, path: str) -> StreamingResponse | None:
    """요청이 너무 크면 None. 응답은 압축을 풀지 않고 그대로 전달."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_BODY_BYTES:
            return None
    upstream = await _client().send(
        _client().build_request(
            request.method,
            f"{GRAFANA_PATH}/{path}",
            params=request.query_params,
            content=bytes(body),
            headers=_pick(request.headers, _REQUEST_HEADERS),
        ),
        stream=True,
    )

    async def stream() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()

    return StreamingResponse(
        stream(),
        status_code=upstream.status_code,
        headers={k: v for k, v in upstream.headers.items() if k.lower() in _RESPONSE_HEADERS},
    )
