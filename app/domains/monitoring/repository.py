"""Prometheus, CloudWatch, Redis, DB 조회. attempt로 감싸면 실패해도 나머지 항목은 계속 표시한다."""

import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

import boto3
import httpx
from botocore.config import Config
from redis import Redis
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.domains.tutor.models import TutorMessage

logger = logging.getLogger(__name__)

NAME_PREFIX = "awsome-prod"  # 같은 계정의 다른 프로젝트 리소스와 구분
TIMEOUT_SECONDS = 4


@dataclass(frozen=True)
class Sample:
    labels: dict[str, str]
    value: float


@dataclass(frozen=True)
class Series:
    labels: dict[str, str]
    points: list[tuple[float, float]]


@dataclass(frozen=True)
class MetricQuery:
    """CloudWatch 지표 1개. LoadBalancer 등은 조회할 때 채움."""

    namespace: str
    metric: str
    stat: str
    period: int
    start: datetime
    dimensions: dict[str, str] = field(default_factory=dict)


def attempt[T](name: str, call: Callable[[], T]) -> T | None:
    try:
        return call()
    except Exception as error:
        # 오류 메시지에 내부 주소가 들어갈 수 있어 종류만 기록
        logger.warning("monitoring_source_failed source=%s error=%s", name, type(error).__name__)
        return None


# Prometheus


@lru_cache(maxsize=1)
def _prometheus() -> httpx.Client:
    return httpx.Client(base_url=os.environ["PROMETHEUS_URL"], timeout=TIMEOUT_SECONDS)


def _prometheus_get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    response = _prometheus().get(f"/api/v1/{path}", params=params)
    response.raise_for_status()
    return response.json()["data"]


def _is_number(value: str) -> bool:
    return value not in ("NaN", "+Inf", "-Inf")


def query(expression: str) -> list[Sample]:
    result = _prometheus_get("query", {"query": expression})["result"]
    return [
        Sample(item["metric"], float(item["value"][1]))
        for item in result
        if _is_number(item["value"][1])
    ]


def query_range(expression: str, start: datetime, end: datetime, step: int) -> list[Series]:
    params = {"query": expression, "start": start.timestamp(), "end": end.timestamp(), "step": step}
    return [
        Series(
            item["metric"],
            [(at, float(value)) for at, value in item["values"] if _is_number(value)],
        )
        for item in _prometheus_get("query_range", params)["result"]
    ]


def alert_rules() -> list[dict[str, Any]]:
    """gitops/monitoring/values.yaml에 등록한 서비스 알람."""
    return [
        rule
        for group in _prometheus_get("rules", {"type": "alert"})["groups"]
        for rule in group["rules"]
        if rule["labels"].get("service") == "awsome"
    ]


# CloudWatch


@lru_cache(maxsize=1)
def _cloudwatch() -> Any:
    return boto3.client(
        "cloudwatch",
        region_name=os.environ.get("AWS_REGION", "ap-northeast-2"),
        config=Config(
            connect_timeout=2, read_timeout=TIMEOUT_SECONDS, retries={"total_max_attempts": 2}
        ),
    )


def load_balancer_dimensions() -> dict[str, str]:
    """이름 뒤에 붙는 ID는 로드밸런서를 다시 만들면 바뀌므로 최근 지표에서 찾음."""
    metrics = _cloudwatch().list_metrics(
        Namespace="AWS/ApplicationELB", MetricName="HealthyHostCount", RecentlyActive="PT3H"
    )["Metrics"]
    for metric in metrics:
        dimensions = {item["Name"]: item["Value"] for item in metric["Dimensions"]}
        if (
            set(dimensions) == {"LoadBalancer", "TargetGroup"}
            and dimensions["LoadBalancer"].startswith(f"app/{NAME_PREFIX}-alb/")
        ):
            return dimensions
    raise LookupError("로드밸런서 지표 없음")


def metric_data(
    queries: dict[str, MetricQuery], end: datetime
) -> dict[str, list[tuple[float, float]]]:
    """이름별 (시각, 값). 오래된 순서. 조회 시작 시각이 같은 것끼리 한 번에 요청."""
    results: dict[str, list[tuple[float, float]]] = {}
    for start in {item.start for item in queries.values()}:
        names = [name for name, item in queries.items() if item.start == start]
        response = _cloudwatch().get_metric_data(
            MetricDataQueries=[
                {
                    "Id": f"m{index}",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": queries[name].namespace,
                            "MetricName": queries[name].metric,
                            "Dimensions": [
                                {"Name": key, "Value": value}
                                for key, value in queries[name].dimensions.items()
                            ],
                        },
                        "Period": queries[name].period,
                        "Stat": queries[name].stat,
                    },
                }
                for index, name in enumerate(names)
            ],
            StartTime=start,
            EndTime=end,
            ScanBy="TimestampAscending",
        )
        for item in response["MetricDataResults"]:
            results[names[int(item["Id"][1:])]] = [
                (at.timestamp(), value)
                for at, value in zip(item["Timestamps"], item["Values"], strict=True)
            ]
    return results


def cloudwatch_alarms() -> list[dict[str, Any]]:
    return _cloudwatch().describe_alarms(AlarmNamePrefix=f"{NAME_PREFIX}-", MaxRecords=50)[
        "MetricAlarms"
    ]


def cloudwatch_alarm_changes(since: datetime) -> list[tuple[str, datetime, str]]:
    """(알람 이름, 시각, 바뀐 상태)"""
    items = _cloudwatch().describe_alarm_history(
        HistoryItemType="StateUpdate", StartDate=since, EndDate=datetime.now(timezone.utc)
    )["AlarmHistoryItems"]
    changes = []
    for item in items:
        if not item["AlarmName"].startswith(f"{NAME_PREFIX}-"):
            continue
        data = json.loads(item["HistoryData"])
        before, after = data["oldState"]["stateValue"], data["newState"]["stateValue"]
        # 알람을 만든 직후 값이 채워지는 변화는 제외
        if after == "ALARM" or (before, after) == ("ALARM", "OK"):
            changes.append((item["AlarmName"], item["Timestamp"], after))
    return changes


# Redis


@lru_cache(maxsize=1)
def _redis() -> Redis:
    return Redis.from_url(os.environ["AUTH_REDIS_URL"], socket_connect_timeout=1, socket_timeout=1)


def redis_info() -> dict[str, Any]:
    return _redis().info()


# DB


def read_database_value(db: Session, statement: str) -> Any | None:
    """조회 실패가 다른 조회에 영향을 주지 않도록 따로 처리."""

    def read() -> Any:
        with db.begin_nested():
            return db.scalar(text(statement))

    return attempt("database", read)


def list_recent_prompts(db: Session, limit: int) -> list[TutorMessage]:
    return list(
        db.scalars(
            select(TutorMessage)
            .where(TutorMessage.role == "USER")
            .order_by(TutorMessage.created_at.desc(), TutorMessage.id.desc())
            .limit(limit)
        )
    )


# 공통


def image_version(image: str) -> str:
    """이미지 주소에는 계정 ID가 있어 태그만 사용. 커밋 해시는 7자로 줄임."""
    tag = image.split("@")[0].rsplit(":", 1)[-1]
    return tag[:7] if re.fullmatch(r"[0-9a-f]{40}", tag) else tag


def ago(end: datetime, minutes: int) -> datetime:
    return end - timedelta(minutes=minutes)
