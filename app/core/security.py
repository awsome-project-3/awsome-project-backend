import os
from datetime import datetime, timedelta, timezone

import jwt

ACCESS_TOKEN_SECONDS = 900
_ISSUER = "awsome-auth"
_AUDIENCE = "awsome-api"
_ALGORITHM = "HS256"


def _signing_key() -> str:
    secret = os.environ.get("AUTH_JWT_SECRET", "")
    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError("AUTH_JWT_SECRET must contain at least 32 bytes.")
    return secret


def issue_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iat": now,
            "exp": now + timedelta(seconds=ACCESS_TOKEN_SECONDS),
            "iss": _ISSUER,
            "aud": _AUDIENCE,
        },
        _signing_key(),
        algorithm=_ALGORITHM,
    )


def get_access_token_subject(token: str) -> int | None:
    try:
        claims = jwt.decode(
            token,
            _signing_key(),
            algorithms=[_ALGORITHM],
            issuer=_ISSUER,
            audience=_AUDIENCE,
            options={"require": ["sub", "iat", "exp", "iss", "aud"]},
        )
    except jwt.InvalidTokenError:
        return None

    subject = claims["sub"]
    if (
        not isinstance(subject, str)
        or len(subject) > 19
        or not subject.isascii()
        or not subject.isdecimal()
    ):
        return None
    user_id = int(subject)
    return user_id if 0 < user_id <= 2**63 - 1 else None
