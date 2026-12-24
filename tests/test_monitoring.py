"""API 지표와 시스템 상태 API 테스트. Prometheus, CloudWatch, Redis는 가짜 응답 사용."""

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from app.core.metrics import MetricsMiddleware
from app.domains.admin.service import KST
from app.domains.harness import llm
from app.domains.harness.models import CostDaily
from app.domains.monitoring import collector, repository, service
from app.domains.monitoring.repository import Sample, Series
from app.domains.monitoring.values import Window, error_rates, fill
from app.domains.tutor.models import TutorMessage, TutorThread

URL = "/api/admin/monitoring/overview"
ADMIN = 4
RULE = {
    "name": "ApiDown",
    "state": "inactive",
    "labels": {"service": "awsome", "severity": "critical"},
    "annotations": {
        "title": "API 전체 중단",
        "condition": "정상 파드 0대",
        "unit": "대",
        "value_query": "api_available",
    },
}
API_POD = {"namespace": "awsome", "pod": "api-abc-1", "container": "api", "image": f"1.ecr/api:{'a' * 40}"}


def count(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0


# 지표 수집


def test_requests_are_grouped_by_route_without_ids():
    app = FastAPI()
    app.add_middleware(MetricsMiddleware)

    @app.get("/metric-items/{item_id}")
    def read(item_id: int) -> int:
        if item_id == 3:
            raise RuntimeError
        return item_id

    @app.get("/health")
    def health() -> str:
        return "ok"

    client = TestClient(app, raise_server_exceptions=False)
    for path in ("/metric-items/1", "/metric-items/2", "/metric-items/3", "/health"):
        client.get(path)

    route = "/metric-items/{item_id}"
    assert count("http_requests_total", method="GET", route=route, status="200") == 2
    assert count("http_requests_total", method="GET", route=route, status="500") == 1
    assert count("http_requests_total", method="GET", route="/health", status="200") == 0


def test_llm_latency_and_failures_are_recorded(settings, model):
    before = count("llm_request_duration_seconds_count", feature="TUTOR")
    failed = count("llm_request_failures_total", feature="TUTOR")
    settings["TUTOR"].fallback_model = "judge"
    model.replies["tutor"] = RuntimeError()
    asyncio.run(llm.complete(settings["TUTOR"], [{"role": "user", "content": "질문"}], None, "r"))

    assert count("llm_request_failures_total", feature="TUTOR") == failed + 1
    assert count("llm_request_duration_seconds_count", feature="TUTOR") == before + 1


def test_metrics_are_not_served_on_api_port(client):
    assert client.get("/metrics").status_code == 404


# 계산


def test_error_rate_counts_errors_without_healthy_target():
    # 정상 대상이 없으면 요청 수는 0, 로드밸런서 오류만 기록됨
    assert error_rates([100, 0, 0, None], [1, 5, 0, None]) == [1, 100, 0, None]


def test_fill_places_values_by_time():
    start = datetime(2026, 12, 24, tzinfo=timezone.utc)
    window = Window(start, start + timedelta(minutes=3), 60)
    points = [(start.timestamp(), 1.0), (start.timestamp() + 120, 3.0)]
    assert fill(points, window) == [1, None, 3]
    assert fill(points, window, 0) == [1, 0, 3]
    assert fill(None, window, 0) == [None, None, None]


def test_image_version_hides_registry():
    assert repository.image_version(API_POD["image"]) == "aaaaaaa"
    assert repository.image_version("public.ecr.aws/library/redis:7.4.12-alpine") == "7.4.12-alpine"


# API


@pytest.fixture
def cloud(monkeypatch):
    """정상 상태의 응답. 테스트마다 필요한 값만 바꿈."""
    prometheus = {
        "up": 1,
        "deployment_replicas": [Sample({"namespace": "awsome", "deployment": "api"}, 2)],
        "pod_ready": [
            Sample({"namespace": "awsome", "pod": "api-abc-1"}, 1),
            Sample({"namespace": "awsome", "pod": "api-abc-2"}, 1),
            Sample({"namespace": "awsome", "pod": "api-migration-x"}, 0),
        ],
        "pod_image": [Sample(API_POD, 1)],
        "argocd": [Sample({"name": "api", "sync_status": "Synced"}, 1)],
        "stage_count": [Sample({"stage": "check"}, 2)],
        "stage_seconds": [Sample({"stage": "check"}, 0.2), Sample({"stage": "search_materials"}, 1)],
        "llm_seconds": [Sample({"feature": "TUTOR"}, 4), Sample({"feature": "JUDGE"}, 2)],
        "search_p95_day": [Sample({}, 0.4)],
        "tutor_p95_day": [Sample({}, 25)],
        "llm_p95_feature": [Sample({"feature": "TUTOR"}, 2.5)],
        "llm_count": [Sample({"feature": "TUTOR"}, 9)],
        "llm_failures": [Sample({"feature": "TUTOR"}, 0), Sample({"feature": "JUDGE"}, 0)],
        "targets_up": [Sample({}, 14)],
        "targets_total": [Sample({}, 14)],
    }
    names = {expression: name for name, expression in collector.prometheus_queries(60).items()}
    state = {"prometheus": prometheus, "rules": [RULE], "history": [], "alarms": [], "metrics": {}}

    monkeypatch.setattr(repository, "query", lambda e: state["prometheus"].get(names.get(e), []))
    monkeypatch.setattr(repository, "alert_rules", lambda: state["rules"])
    monkeypatch.setattr(
        repository, "query_range", lambda e, *_: state["history"] if "ALERTS" in e else []
    )
    monkeypatch.setattr(
        repository,
        "load_balancer_dimensions",
        lambda: {"LoadBalancer": "app/awsome-prod-alb/1", "TargetGroup": "targetgroup/1"},
    )
    now = datetime.now(timezone.utc).timestamp() - 90
    state["metrics"] = {"alb_healthy": 2, "alb_unhealthy": 0, "rds_cpu": 5, "rds_connections": 8}
    monkeypatch.setattr(
        repository,
        "metric_data",
        lambda queries, end: {
            name: [(now, state["metrics"][name])] if name in state["metrics"] else []
            for name in queries
        },
    )
    monkeypatch.setattr(repository, "cloudwatch_alarms", lambda: state["alarms"])
    monkeypatch.setattr(repository, "cloudwatch_alarm_changes", lambda since: [])
    monkeypatch.setattr(
        repository,
        "redis_info",
        lambda: {
            "used_memory": 20,
            "maxmemory": 200,
            "keyspace_hits": 9,
            "keyspace_misses": 1,
            "evicted_keys": 0,
        },
    )
    service._cache.clear()
    yield state
    service._cache.clear()


def overview(client) -> dict:
    response = client.get(URL)
    assert response.status_code == 200
    return response.json()


def test_overview_combines_sources(client, login, db, rules, settings, cloud):
    db.add(
        CostDaily(
            stat_date=datetime.now(KST).date(),
            feature="TUTOR",
            model="openai/gpt-test",
            request_count=100,  # 하루 기록이 아니라 선택한 기간의 지표로 세는지 확인
            cost_usd=Decimal("0.5"),
        )
    )
    db.commit()
    login(ADMIN, "ADMIN")
    body = overview(client)

    assert body["summary"]["status"] == "ok"
    assert {"id": "alb", "status": "ok", "detail": "정상 대상 2/2"} in body["topology"]
    workload = body["cluster"]["workloads"][0]
    assert (workload["ready_pods"], workload["desired_pods"], workload["version"]) == (2, 2, "aaaaaaa")
    summaries = {item["name"]: item for item in body["services"]}
    assert summaries["RAG 검색"]["load"] == "400ms"
    assert summaries["AI 튜터 (LangGraph)"]["status"] == "delayed"
    assert (summaries["API (FastAPI)"]["load"], summaries["API (FastAPI)"]["version"]) == (None, "aaaaaaa")
    assert summaries["RDS PostgreSQL"]["version"].startswith("17")
    trace = body["tutor_trace"]
    assert (trace["question_count"], trace["total_ms"]) == (2, 3600)
    assert body["model_usage"][0]["model"] == "OpenAI · gpt-test (AI 튜터)"
    assert body["model_usage"][0]["p95_latency_ms"] == 2500
    assert (len(body["llm_cost"]["daily"]), body["model_request_count"]) == (7, 9)
    assert {item["code"] for item in body["harness_rules"]} == set(rules)
    # 이미지 주소에 있는 계정 ID가 응답에 없어야 함
    assert "ecr" not in client.get(URL).text


@pytest.mark.parametrize(("time_range", "minutes", "label"), [("15m", 15, "15분"), ("24h", 1440, "24시간")])
def test_usage_counts_follow_selected_range(
    client, login, settings, rules, cloud, monkeypatch, time_range, minutes, label
):
    asked = {}
    monkeypatch.setattr(
        repository, "metric_data", lambda queries, end: asked.update(queries) or {n: [] for n in queries}
    )
    login(ADMIN, "ADMIN")
    services = client.get(URL, params={"range": time_range}).json()["aws_services"]

    end = datetime.now(timezone.utc)
    for name in ("bedrock_calls", "lambda_runs"):
        assert abs((end - asked[name].start).total_seconds() / 60 - minutes) < 2
    labels = {metric["label"] for service in services for metric in service["metrics"]}
    assert {f"실행 ({label})", f"임베딩 호출 ({label})"} <= labels


def test_critical_alarm_marks_service_down(client, login, settings, rules, cloud):
    cloud["rules"] = [RULE | {"state": "firing"}]
    now = datetime.now(timezone.utc).timestamp()
    cloud["history"] = [
        Series({"alertname": "ApiDown"}, [(now - 1200, 1), (now - 1140, 1), (now - 60, 1)])
    ]
    login(ADMIN, "ADMIN")
    body = overview(client)

    assert body["summary"]["status"] == "down"
    assert "API 전체 중단" in body["summary"]["title"]
    # 두 번 발생했고 앞의 것만 해소
    assert [event["result"] for event in body["alarm_events"]] == ["발생", "해소 · 1분 지속", "발생"]


def test_cloudwatch_alarm_description_is_split(client, login, settings, rules, cloud):
    cloud["alarms"] = [
        {
            "AlarmName": "awsome-prod-rds-storage",
            "AlarmDescription": "RDS 남은 저장 공간 | 5GB 미만 | GB",
            "Namespace": "AWS/RDS",
            "MetricName": "FreeStorageSpace",
            "Statistic": "Minimum",
            "Period": 300,
            "Dimensions": [],
            "StateValue": "OK",
        }
    ]
    cloud["metrics"]["awsome-prod-rds-storage"] = 15 * 1024**3
    login(ADMIN, "ADMIN")
    alarm = next(item for item in overview(client)["alarms"] if item["source"] == "CloudWatch")
    assert (alarm["name"], alarm["current_value"], alarm["state"]) == ("RDS 남은 저장 공간", "15.0GB", "ok")


def test_unavailable_sources_return_null(client, login, settings, rules, monkeypatch):
    def broken(*args, **kwargs):
        raise ConnectionError

    for name in (
        "query",
        "query_range",
        "alert_rules",
        "metric_data",
        "load_balancer_dimensions",
        "cloudwatch_alarms",
        "redis_info",
    ):
        monkeypatch.setattr(repository, name, broken)
    service._cache.clear()
    login(ADMIN, "ADMIN")
    body = overview(client)
    service._cache.clear()

    assert body["summary"]["status"] == "unknown"
    assert [metric["value"] for metric in body["key_metrics"]] == [None] * 5
    assert body["tutor_trace"] == {"question_count": None, "total_ms": None, "spans": []}
    assert body["cluster"]["workloads"] == []


@pytest.mark.parametrize("role", ["STUDENT", "INSTRUCTOR"])
def test_only_admin_can_read(client, login, role):
    login(1, role)
    assert client.get(URL).status_code == 403


def test_unknown_range_is_rejected(client, login):
    login(ADMIN, "ADMIN")
    assert client.get(URL, params={"range": "7d"}).status_code == 422

# 최근 사용자 질문


def test_recent_prompts_are_latest_user_messages(client, login, db):
    db.add(TutorThread(id="t", user_id=9, course_id=1, mode="LEARNING"))
    db.flush()
    start = datetime(2026, 12, 24, tzinfo=timezone.utc)
    db.add_all(
        TutorMessage(
            thread_id="t",
            role=role,
            content=f"{role} {minute}",
            harness_result="PASSED",
            request_id=f"r{minute}",
            created_at=start + timedelta(minutes=minute),
        )
        for minute in range(55)
        for role in ("USER", "ASSISTANT")
    )
    db.commit()
    login(ADMIN, "ADMIN")

    prompts = client.get("/api/admin/monitoring/prompts").json()

    assert [prompt["content"] for prompt in prompts] == [f"USER {n}" for n in range(54, 4, -1)]
    # 작성자를 알 수 있는 값은 내려보내지 않음
    assert set(prompts[0]) == {"id", "content", "created_at"}


@pytest.mark.parametrize("role", ["STUDENT", "INSTRUCTOR"])
def test_only_admin_can_read_prompts(client, login, role):
    login(1, role)
    assert client.get("/api/admin/monitoring/prompts").status_code == 403
