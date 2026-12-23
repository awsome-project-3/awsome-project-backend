"""응시 중 임시 답안 저장소(exam/decisions.md 1.2절).

키: exam:{session_id}:answers (Hash). field = question_id, value = 고른 선택지 ID 목록(JSON 배열).
키 만료는 세션 expires_at보다 5분 늦게 잡는다. 제한 시간 판단은 TTL이 아니라 서버의 expires_at으로 한다.
"""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import lru_cache
from threading import Lock
from typing import Protocol

from redis import Redis
from redis.exceptions import RedisError

from app.core.exceptions import AppException
from app.domains.exam.errors import ExamErrorCode

KEY_TTL_MARGIN = timedelta(minutes=5)


class AnswerStoreUnavailable(Exception):
    pass


class AnswerStore(Protocol):
    def save(self, session_id: str, question_id: int, option_ids: list[int], expires_at: datetime) -> None: ...

    def load(self, session_id: str) -> dict[int, list[int]]: ...

    def delete(self, session_id: str) -> None: ...


def _key(session_id: str) -> str:
    return f"exam:{session_id}:answers"


class RedisAnswerStore:
    def __init__(self, url: str) -> None:
        self._redis = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    @contextmanager
    def _operation(self) -> Iterator[None]:
        try:
            yield
        except RedisError as error:
            raise AnswerStoreUnavailable from error

    def save(self, session_id: str, question_id: int, option_ids: list[int], expires_at: datetime) -> None:
        key = _key(session_id)
        with self._operation(), self._redis.pipeline() as tx:
            # 선택을 모두 지우면 미응답으로 돌린다
            if option_ids:
                tx.hset(key, str(question_id), json.dumps(option_ids))
            else:
                tx.hdel(key, str(question_id))
            tx.expireat(key, expires_at + KEY_TTL_MARGIN)
            tx.execute()

    def load(self, session_id: str) -> dict[int, list[int]]:
        with self._operation():
            raw = self._redis.hgetall(_key(session_id))
        return {int(field): json.loads(value) for field, value in raw.items()}

    def delete(self, session_id: str) -> None:
        with self._operation():
            self._redis.delete(_key(session_id))


class MemoryAnswerStore:
    """테스트용. 만료는 다루지 않는다."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._data: dict[str, dict[int, list[int]]] = {}

    def save(self, session_id: str, question_id: int, option_ids: list[int], expires_at: datetime) -> None:
        with self._lock:
            answers = self._data.setdefault(session_id, {})
            if option_ids:
                answers[question_id] = list(option_ids)
            else:
                answers.pop(question_id, None)

    def load(self, session_id: str) -> dict[int, list[int]]:
        with self._lock:
            return {q: list(o) for q, o in self._data.get(session_id, {}).items()}

    def delete(self, session_id: str) -> None:
        with self._lock:
            self._data.pop(session_id, None)


@lru_cache(maxsize=1)
def _redis_store(url: str) -> RedisAnswerStore:
    return RedisAnswerStore(url)


def get_answer_store() -> AnswerStore:
    """FastAPI 의존성. EXAM_REDIS_URL이 없으면 답안을 저장할 수 없으므로 503으로 응답한다."""
    url = os.environ.get("EXAM_REDIS_URL")
    if not url:
        raise AppException(ExamErrorCode.EXAM_ANSWER_STORE_UNAVAILABLE)
    try:
        return _redis_store(url)
    except (ValueError, RedisError):
        raise AppException(ExamErrorCode.EXAM_ANSWER_STORE_UNAVAILABLE) from None
