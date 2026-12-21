from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt

ACCESS_TOKEN_SECONDS = 900
_ISSUER = "awsome-auth"
_AUDIENCE = "awsome-api"
_ALGORITHM = "HS256"


@dataclass(frozen=True)
class AccessToken:
    user_id: int
    token_id: str
    expires_at: int


def issue_access_token(user_id: int, signing_key: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iat": now,
            "exp": now + timedelta(seconds=ACCESS_TOKEN_SECONDS),
            "iss": _ISSUER,
            "aud": _AUDIENCE,
            "jti": uuid4().hex,
        },
        signing_key,
        algorithm=_ALGORITHM,
    )


def decode_access_token(token: str, signing_key: str) -> AccessToken | None:
    try:
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=[_ALGORITHM],
            issuer=_ISSUER,
            audience=_AUDIENCE,
            options={"require": ["sub", "iat", "exp", "iss", "aud", "jti"]},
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
    issued_at = claims["iat"]
    expires_at = claims["exp"]
    token_id = claims["jti"]
    if (
        not 0 < user_id <= 2**63 - 1
        or type(issued_at) is not int
        or type(expires_at) is not int
        or not 0 < expires_at - issued_at <= ACCESS_TOKEN_SECONDS
        or not isinstance(token_id, str)
        or len(token_id) != 32
        or any(character not in "0123456789abcdef" for character in token_id)
    ):
        return None
    return AccessToken(user_id, token_id, expires_at)
