"""모은 지표의 형식과 공통 계산."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.domains.monitoring.repository import Sample, Series
from app.domains.monitoring.schemas import Alarm, AlarmEvent, HealthStatus


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    step: int

    @property
    def size(self) -> int:
        return round((self.end - self.start).total_seconds() / self.step)

    @property
    def label(self) -> str:
        """15분, 24시간"""
        minutes = round((self.end - self.start).total_seconds() / 60)
        return f"{minutes // 60}시간" if minutes >= 60 else f"{minutes}분"


@dataclass(frozen=True)
class Collected:
    """조회 결과. 실패한 항목은 None."""

    window: Window
    prometheus: dict[str, list[Sample] | None]
    trends: dict[str, list[Series] | None]
    cloudwatch: dict[str, list[tuple[float, float]]] | None
    redis: dict[str, Any] | None
    alarms: list[Alarm]
    alarm_events: list[AlarmEvent]
    alarms_complete: bool

    def number(self, name: str) -> float | None:
        samples = self.prometheus.get(name)
        return samples[0].value if samples else None

    def aws(self, name: str) -> list[float] | None:
        """빈 목록은 조회했지만 값이 없음, None은 조회 실패."""
        if self.cloudwatch is None or name not in self.cloudwatch:
            return None
        return [value for _, value in self.cloudwatch[name]]

    def aws_last(self, name: str) -> float | None:
        values = self.aws(name)
        return values[-1] if values else None

    def aws_sum(self, name: str) -> float | None:
        """횟수 지표는 발생하지 않으면 값이 없으므로 0으로 계산."""
        values = self.aws(name)
        return None if values is None else sum(values)

    def aws_max(self, name: str) -> float | None:
        values = self.aws(name)
        return max(values) if values else None


def percent(used: float | None, total: float | None) -> float | None:
    return None if used is None or not total else round(100 * used / total, 1)


def judge(value: float | None, limit: float) -> HealthStatus:
    if value is None:
        return "unknown"
    return "delayed" if value > limit else "ok"


def fill(
    points: Sequence[tuple[float, float]] | None, window: Window, missing: float | None = None
) -> list[float | None]:
    """시각에 맞춰 칸을 채움. 조회에 실패하면 모두 None."""
    values: list[float | None] = [None if points is None else missing] * window.size
    for at, value in points or ():
        index = int((at - window.start.timestamp()) // window.step)
        if 0 <= index < window.size:
            values[index] = value
    return values


def number_text(value: float | None, unit: str, digits: int = 0) -> str | None:
    return None if value is None else f"{value:,.{digits}f}{unit}"


def duration_text(ms: float | None) -> str | None:
    if ms is None:
        return None
    return f"{ms / 1000:.1f}s" if ms >= 1000 else f"{ms:.0f}ms"


def round_values(values: Sequence[float | None], digits: int) -> list[float | None]:
    return [None if value is None else round(value, digits) for value in values]


def error_rates(
    requests: Sequence[float | None], errors: Sequence[float | None]
) -> list[float | None]:
    """요청이 없던 구간은 0. 정상 대상이 없으면 요청 수에 잡히지 않아 오류가 더 많을 수 있음."""
    return [
        None if total is None or failed is None else min(100.0, 100 * failed / max(total, failed, 1))
        for total, failed in zip(requests, errors, strict=True)
    ]


def count_errors(
    data: Collected, prefix: str, window: Window
) -> tuple[list[float | None], list[float | None]]:
    """구간별 요청 수와 5xx 수."""
    points = data.cloudwatch or {}
    requests = fill(points.get(f"{prefix}_requests"), window, 0)
    api = fill(points.get(f"{prefix}_api_errors"), window, 0)
    balancer = fill(points.get(f"{prefix}_alb_errors"), window, 0)
    errors = [None if a is None or b is None else a + b for a, b in zip(api, balancer, strict=True)]
    return requests, errors


def total_error_rate(
    requests: list[float | None], errors: list[float | None]
) -> float | None:
    if None in requests or None in errors:
        return None
    return error_rates([sum(requests)], [sum(errors)])[0]


def trend_values(data: Collected, name: str) -> list[tuple[float, float]] | None:
    series = data.trends.get(name)
    if series is None:
        return None
    return series[0].points if series else []


def redis_memory_percent(data: Collected) -> float | None:
    info = data.redis or {}
    return percent(info.get("used_memory"), info.get("maxmemory"))


def redis_hit_rate(data: Collected) -> float | None:
    info = data.redis or {}
    hits = info.get("keyspace_hits")
    return None if hits is None else percent(hits, hits + info["keyspace_misses"])


def by_label(samples: list[Sample] | None, label: str) -> dict[str, float]:
    return {sample.labels.get(label, ""): sample.value for sample in samples or ()}
