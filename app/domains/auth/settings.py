"""Environment settings and security store wiring for authentication."""

import os
from dataclasses import dataclass, field
from functools import lru_cache

from redis.exceptions import RedisError

from app.domains.auth.security_store import LocalSecurityStore, RedisSecurityStore, SecurityStore

_local_security_store = LocalSecurityStore()


class AuthConfigurationError(Exception):
    pass


@dataclass(frozen=True)
class AuthSecurity:
    signing_key: str = field(repr=False)
    store: SecurityStore


@lru_cache(maxsize=1)
def _redis_security_store(url: str) -> RedisSecurityStore:
    return RedisSecurityStore(url)


def https_required() -> bool:
    environment = os.environ.get("AUTH_ENVIRONMENT", "production")
    if environment not in {"development", "production"}:
        raise AuthConfigurationError("Invalid AUTH_ENVIRONMENT.")
    return environment == "production"


def load_auth_security(*, require_shared_store: bool) -> AuthSecurity:
    signing_key = os.environ.get("AUTH_JWT_SECRET", "")
    if len(signing_key.encode("utf-8")) < 32:
        raise AuthConfigurationError("AUTH_JWT_SECRET must contain at least 32 bytes.")

    redis_url = os.environ.get("AUTH_REDIS_URL")
    if redis_url:
        try:
            return AuthSecurity(signing_key, _redis_security_store(redis_url))
        except (ValueError, RedisError) as error:
            raise AuthConfigurationError("Invalid AUTH_REDIS_URL.") from error
    if require_shared_store:
        raise AuthConfigurationError("AUTH_REDIS_URL is required in production.")
    return AuthSecurity(signing_key, _local_security_store)
