"""시스템 상태 응답 조립. 조회는 collector, 화면별 계산은 infra_status와 usage_status 담당"""

import threading
import time
from datetime import datetime

from sqlalchemy.orm import Session

from app.domains.admin.service import KST
from app.domains.harness.repository import get_recent_counts, get_rules
from app.domains.monitoring.collector import collect
from app.domains.monitoring.infra_status import (
    build_aws_services,
    build_cluster,
    build_deployments,
    build_resources,
    build_service_summaries,
    build_topology,
)
from app.domains.monitoring.repository import list_recent_prompts, read_database_value
from app.domains.monitoring.schemas import (
    HarnessRuleStat,
    MonitoringOverview,
    RecentPrompt,
    TimeRange,
)
from app.domains.monitoring.usage_status import (
    build_key_metrics,
    build_llm_usage,
    build_summary,
    build_trends,
    build_tutor_trace,
)
from app.domains.monitoring.values import Collected

CACHE_SECONDS = 10
RECENT_PROMPT_LIMIT = 50


def build_overview(db: Session, data: Collected, now: datetime) -> MonitoringOverview:
    connections = read_database_value(db, "SHOW max_connections")
    max_connections = None if connections is None else int(connections)
    migration = read_database_value(db, "SELECT version_num FROM alembic_version")
    cost, request_count, models = build_llm_usage(db, data, now.date())
    counts = get_recent_counts(db)
    cluster = build_cluster(data)
    services = build_aws_services(data, max_connections)
    topology = build_topology(data, cluster, services)
    database = read_database_value(db, "SHOW server_version")
    return MonitoringOverview(
        generated_at=now,
        summary=build_summary(data),
        services=build_service_summaries(
            data, cluster, topology, None if database is None else database.split(" ")[0]
        ),
        key_metrics=build_key_metrics(data),
        topology=topology,
        trends=build_trends(data),
        resources=build_resources(data, max_connections, cost),
        tutor_trace=build_tutor_trace(data),
        cluster=cluster,
        deployments=build_deployments(data, cluster, migration),
        aws_services=services,
        llm_cost=cost,
        model_request_count=request_count,
        model_usage=models,
        harness_rules=[
            HarnessRuleStat(code=code, blocked=blocked, false_positive=false_positive)
            for code, rule in get_rules(db).items()
            for blocked, false_positive in [counts.get(rule.id, (0, 0))]
        ],
        alarms=data.alarms,
        alarm_events=data.alarm_events,
    )


def get_recent_prompts(db: Session) -> list[RecentPrompt]:
    return [
        RecentPrompt.model_validate(message)
        for message in list_recent_prompts(db, RECENT_PROMPT_LIMIT)
    ]


_cache: dict[TimeRange, tuple[float, MonitoringOverview]] = {}
_lock = threading.Lock()


def get_overview(db: Session, time_range: TimeRange) -> MonitoringOverview:
    """여러 관리자가 함께 봐도 AWS 호출이 늘지 않도록 잠시 재사용."""
    with _lock:
        cached = _cache.get(time_range)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        now = datetime.now(KST)
        overview = build_overview(db, collect(time_range, now), now)
        _cache[time_range] = (time.monotonic(), overview)
        return overview
