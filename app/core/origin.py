"""CloudFront를 거친 요청인지 확인한다.

CloudFront만 아는 비밀값을 X-Origin-Verify 헤더로 받아 비교한다.
일치하면 사용자가 HTTPS로 접속한 요청으로 인정한다(CloudFront가 HTTPS만 전달하도록 설정).
ORIGIN_VERIFY_SECRET이 비어 있으면 아무것도 하지 않는다(로컬 개발).
"""

import hmac

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

HEALTH_PATH = "/health"


class OriginVerifyMiddleware:
    def __init__(self, app: ASGIApp, secret: str) -> None:
        self.app = app
        self._secret = secret.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._secret or scope["path"] == HEALTH_PATH:
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        if not hmac.compare_digest(headers.get("x-origin-verify", "").encode(), self._secret):
            response = JSONResponse(
                status_code=403,
                content={"code": "ORIGIN_FORBIDDEN", "message": "허용되지 않은 경로의 요청입니다."},
            )
            await response(scope, receive, send)
            return

        scope = {**scope, "scheme": "https"}
        # X-Forwarded-For 끝의 두 값은 CloudFront가 붙인 사용자 IP, ALB가 붙인 CloudFront IP.
        # 앞쪽 값은 사용자가 꾸며 보낼 수 있어 쓰지 않는다.
        forwarded = [value.strip() for value in headers.get("x-forwarded-for", "").split(",")]
        if len(forwarded) >= 2:
            scope["client"] = (forwarded[-2], 0)
        await self.app(scope, receive, send)
