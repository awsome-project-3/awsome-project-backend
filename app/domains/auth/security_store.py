"""Login counters and token revocations shared by the auth endpoints."""

from collections.abc import Iterator
from contextlib import contextmanager
from math import ceil
from threading import Lock
from time import time
from typing import Protocol

from redis import Redis
from redis.exceptions import RedisError


class SecurityStoreUnavailable(Exception):
    pass


class SecurityStore(Protocol):
    def login_retry_after(self, client_ip: str, email: str) -> int: ...

    def signup_retry_after(self, client_ip: str) -> int: ...

    def is_revoked(self, token_id: str) -> bool: ...

    def revoke(self, token_id: str, expires_at: int) -> None: ...


_WINDOW_SECONDS = 60
_IP_LIMIT = 30
_ACCOUNT_LIMIT = 10
_SIGNUP_IP_LIMIT = 10
_KEY_PREFIX = "awsome:auth:"


class RedisSecurityStore:
    def __init__(self, url: str) -> None:
        self._redis = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    @contextmanager
    def _redis_operation(self) -> Iterator[None]:
        try:
            yield
        except RedisError as error:
            raise SecurityStoreUnavailable from error

    def _retry_after(self, key: str, limit: int) -> int:
        with self._redis_operation(), self._redis.pipeline() as transaction:
            transaction.incr(key)
            transaction.expire(key, _WINDOW_SECONDS, nx=True)
            transaction.pttl(key)
            count, _, ttl = transaction.execute()
        return max(1, ceil(ttl / 1000)) if count > limit else 0

    def login_retry_after(self, client_ip: str, email: str) -> int:
        return self._retry_after(f"{_KEY_PREFIX}ip:{client_ip}", _IP_LIMIT) or self._retry_after(
            f"{_KEY_PREFIX}account:{email}", _ACCOUNT_LIMIT
        )

    def signup_retry_after(self, client_ip: str) -> int:
        return self._retry_after(f"{_KEY_PREFIX}signup-ip:{client_ip}", _SIGNUP_IP_LIMIT)

    def is_revoked(self, token_id: str) -> bool:
        with self._redis_operation():
            return bool(self._redis.exists(f"{_KEY_PREFIX}revoked:{token_id}"))

    def revoke(self, token_id: str, expires_at: int) -> None:
        with self._redis_operation():
            self._redis.set(f"{_KEY_PREFIX}revoked:{token_id}", "1", exat=expires_at)


class LocalSecurityStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._attempts: dict[tuple[str, str], tuple[int, float]] = {}
        self._revoked: dict[str, int] = {}
        self._next_cleanup = 0.0

    def _cleanup(self, now: float) -> None:
        if now >= self._next_cleanup:
            self._attempts = {
                key: entry for key, entry in self._attempts.items() if entry[1] > now
            }
            self._revoked = {key: expiry for key, expiry in self._revoked.items() if expiry > now}
            self._next_cleanup = now + _WINDOW_SECONDS

    def _retry_after(self, key: tuple[str, str], limit: int, now: float) -> int:
        count, expiry = self._attempts.get(key, (0, 0))
        if expiry <= now:
            count, expiry = 0, now + _WINDOW_SECONDS
        self._attempts[key] = (count + 1, expiry)
        return ceil(expiry - now) if count >= limit else 0

    def login_retry_after(self, client_ip: str, email: str) -> int:
        with self._lock:
            now = time()
            self._cleanup(now)
            return self._retry_after(("ip", client_ip), _IP_LIMIT, now) or self._retry_after(
                ("account", email), _ACCOUNT_LIMIT, now
            )

    def signup_retry_after(self, client_ip: str) -> int:
        with self._lock:
            now = time()
            self._cleanup(now)
            return self._retry_after(("signup-ip", client_ip), _SIGNUP_IP_LIMIT, now)

    def is_revoked(self, token_id: str) -> bool:
        with self._lock:
            now = time()
            self._cleanup(now)
            return self._revoked.get(token_id, 0) > now

    def revoke(self, token_id: str, expires_at: int) -> None:
        with self._lock:
            self._revoked[token_id] = expires_at
