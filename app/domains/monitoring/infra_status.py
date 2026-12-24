"""인프라 상태 계산: 워크로드, 배포 버전, AWS 서비스, 리소스, 서비스 연결."""

from datetime import datetime
from importlib.metadata import version

from app.domains.admin.service import KST
from app.domains.monitoring import repository
from app.domains.monitoring.collector import POD_QUERIES
from app.domains.monitoring.schemas import (
    AwsService,
    ClusterStatus,
    Deployment,
    HealthStatus,
    LlmCost,
    ResourceUsage,
    ServiceMetric,
    ServiceSummary,
    TopologyNode,
    Workload,
)
from app.domains.monitoring.settings import (
    LLM_LATENCY_LIMIT_S,
    SEARCH_LATENCY_LIMIT_S,
    TUTOR_LATENCY_LIMIT_S,
    WORKLOADS,
)
from app.domains.monitoring.values import (
    Collected,
    count_errors,
    duration_text,
    judge,
    number_text,
    percent,
    redis_hit_rate,
    redis_memory_percent,
)


def build_resources(data: Collected, max_connections: int | None, cost: LlmCost) -> list[ResourceUsage]:
    node_cpu, node_memory = data.number("node_cpu"), data.number("node_memory")
    nodes = data.number("nodes_total")
    connections = data.aws_last("rds_connections")
    detail = None if nodes is None else f"노드 {nodes:.0f}대"
    rds_cpu = data.aws_last("rds_cpu")
    return [
        ResourceUsage(
            key="node-cpu",
            label="노드 CPU",
            percent=None if node_cpu is None else round(node_cpu, 1),
            threshold_percent=80,
            detail=detail,
        ),
        ResourceUsage(
            key="node-memory",
            label="노드 메모리",
            percent=None if node_memory is None else round(node_memory, 1),
            threshold_percent=80,
            detail="가장 많이 쓰는 노드",
        ),
        ResourceUsage(
            key="rds-cpu",
            label="RDS CPU",
            percent=None if rds_cpu is None else round(rds_cpu, 1),
            threshold_percent=80,
        ),
        ResourceUsage(
            key="rds-connections",
            label="RDS 연결",
            percent=percent(connections, max_connections),
            threshold_percent=80,
            usage_text=None
            if connections is None or max_connections is None
            else f"{connections:.0f} / {max_connections}개",
        ),
        ResourceUsage(
            key="redis-memory",
            label="Redis 메모리",
            percent=redis_memory_percent(data),
            threshold_percent=75,
        ),
        ResourceUsage(
            key="llm-budget",
            label="LLM 월 예산",
            percent=percent(float(cost.month_total_usd), float(cost.month_budget_usd)),
            threshold_percent=80,
            usage_text=f"${cost.month_total_usd:.2f} / ${cost.month_budget_usd:,.0f}",
        ),
    ]


def build_cluster(data: Collected) -> ClusterStatus:
    pods = {
        name: {
            (sample.labels.get("namespace"), sample.labels.get("pod", "")): sample.value
            for sample in data.prometheus[name] or ()
        }
        for name in POD_QUERIES
        if name not in ("pod_image", "pod_phase", "deployment_replicas", "statefulset_replicas")
    }

    def total(name: str, namespace: str, prefix: str) -> float:
        return sum(
            value
            for (space, pod), value in pods[name].items()
            if space == namespace and pod.startswith(prefix) and "migration" not in pod
        )

    workloads = []
    for label, namespace, prefix, container in WORKLOADS:
        desired = sum(
            sample.value
            for kind in ("deployment", "statefulset")
            for sample in data.prometheus[f"{kind}_replicas"] or ()
            if sample.labels["namespace"] == namespace
            and f"{sample.labels[kind]}-".startswith(prefix)
        )
        if not desired:
            continue
        # 디스크·노드 지표 수집기는 모든 노드에 1개씩 실행되어 목표 수에서 제외
        ready = min(desired, total("pod_ready", namespace, prefix))
        images = [
            sample.labels["image"]
            for sample in data.prometheus["pod_image"] or ()
            if sample.labels["namespace"] == namespace
            and sample.labels["container"] == container
            and sample.labels["pod"].startswith(prefix)
        ]
        workloads.append(
            Workload(
                name=label,
                status="down" if ready == 0 else "delayed" if ready < desired else "ok",
                ready_pods=int(ready),
                desired_pods=int(desired),
                cpu_percent=percent(
                    total("pod_cpu", namespace, prefix), total("pod_cpu_request", namespace, prefix)
                ),
                memory_percent=percent(
                    total("pod_memory", namespace, prefix),
                    total("pod_memory_limit", namespace, prefix),
                ),
                restarts_24h=round(total("pod_restarts", namespace, prefix)),
                version=repository.image_version(images[0]) if images else None,
            )
        )

    phases = data.prometheus["pod_phase"]
    nodes_ready, nodes_total = data.number("nodes_ready"), data.number("nodes_total")
    return ClusterStatus(
        ready_nodes=None if nodes_ready is None else int(nodes_ready),
        total_nodes=None if nodes_total is None else int(nodes_total),
        running_pods=None
        if phases is None
        else sum(sample.labels["phase"] == "Running" for sample in phases),
        total_pods=None if phases is None else len(phases),
        workloads=workloads,
    )


def _timestamp(value: float | None) -> datetime | None:
    return None if value is None else datetime.fromtimestamp(value, KST)


def build_deployments(
    data: Collected, cluster: ClusterStatus, migration: str | None
) -> list[Deployment]:
    versions = {item.name.split(" ")[0]: item.version for item in cluster.workloads}
    apps = {
        sample.labels["name"]: sample.labels["sync_status"]
        for sample in data.prometheus["argocd"] or ()
    }
    items = [
        Deployment(
            name=name,
            version=versions.get(name) or "값 없음",
            status={"Synced": "synced", "OutOfSync": "out_of_sync"}.get(apps.get(name), "unknown"),
            deployed_at=_timestamp(data.number(f"{name}_deployed_at")),
        )
        for name in ("api", "redis")
    ]
    if migration:
        items.append(
            Deployment(
                name="DB 마이그레이션",
                version=f"Alembic · {migration.split('_')[0]}",
                status="applied",
                deployed_at=_timestamp(data.number("migrated_at")),
            )
        )
    return items


def get_target_status(data: Collected) -> tuple[HealthStatus, str | None]:
    healthy, unhealthy = data.aws_last("alb_healthy"), data.aws_last("alb_unhealthy")
    if healthy is None:
        return "unknown", None
    status = "down" if healthy == 0 else "delayed" if unhealthy else "ok"
    return status, f"{healthy:.0f}/{healthy + (unhealthy or 0):.0f}"


def get_rds_status(data: Collected) -> HealthStatus:
    return judge(data.aws_last("rds_cpu"), 80)


def build_aws_services(data: Collected, max_connections: int | None) -> list[AwsService]:
    connections, storage = data.aws_last("rds_connections"), data.aws_last("rds_storage")
    target_status, targets = get_target_status(data)
    _, errors = count_errors(data, "alb", data.window)
    latency = data.aws_last("alb_latency")
    lambda_errors, throttles = data.aws_sum("lambda_errors"), data.aws_sum("bedrock_throttles")
    evicted = (data.redis or {}).get("evicted_keys")
    rows: tuple[tuple[str, HealthStatus, tuple[tuple[str, str | None], ...]], ...] = (
        (
            "ALB",
            target_status,
            (
                ("정상 대상", targets),
                ("서버 오류", None if None in errors else f"{sum(errors):.0f}건"),
                ("응답 시간", duration_text(None if latency is None else latency * 1000)),
            ),
        ),
        (
            "RDS",
            get_rds_status(data),
            (
                ("CPU", number_text(data.aws_last("rds_cpu"), "%", 1)),
                (
                    "연결 수",
                    None if connections is None else f"{connections:.0f} / {max_connections or '-'}",
                ),
                ("남은 저장 공간", None if storage is None else f"{storage / 1024**3:.1f}GB"),
            ),
        ),
        (
            "Redis",
            "down" if data.redis is None else judge(redis_memory_percent(data), 75),
            (
                ("메모리", number_text(redis_memory_percent(data), "%", 1)),
                ("조회 적중률", number_text(redis_hit_rate(data), "%", 1)),
                ("제거된 키", None if evicted is None else f"{evicted:,}개"),
            ),
        ),
        (
            "Lambda",
            judge(lambda_errors, 0),
            (
                (f"실행 ({data.window.label})", number_text(data.aws_sum("lambda_runs"), "회")),
                ("오류", number_text(lambda_errors, "건")),
                ("최대 실행 시간", duration_text(data.aws_max("lambda_duration"))),
            ),
        ),
        (
            "Bedrock",
            judge(throttles, 0),
            (
                (f"임베딩 호출 ({data.window.label})", number_text(data.aws_sum("bedrock_calls"), "회")),
                ("호출 제한", number_text(throttles, "건")),
                ("최대 응답 시간", duration_text(data.aws_max("bedrock_latency"))),
            ),
        ),
    )
    return [
        AwsService(
            name=name,
            status=status,
            metrics=[ServiceMetric(label=label, value=value) for label, value in metrics],
        )
        for name, status, metrics in rows
    ]


def build_topology(
    data: Collected, cluster: ClusterStatus, services: list[AwsService]
) -> list[TopologyNode]:
    status_of = {service.name: service.status for service in services}
    workloads = {workload.name.split(" ")[0]: workload for workload in cluster.workloads}
    api = workloads.get("api")
    api_status: HealthStatus = api.status if api else "unknown"
    requests = data.number("api_requests")
    llm_p95, docs_p95 = data.number("llm_p95_recent"), data.number("docs_p95")
    failures = data.prometheus["llm_failures_recent"]
    failed = sum(sample.value for sample in failures or ())
    calls, throttles = data.aws_sum("bedrock_calls"), data.aws_sum("bedrock_throttles")
    up, targets = data.number("targets_up"), data.number("targets_total")
    apps = data.prometheus["argocd"]
    synced = [app for app in apps or () if app.labels["sync_status"] == "Synced"]
    _, target_text = get_target_status(data)
    cpu, connections = data.aws_last("rds_cpu"), data.aws_last("rds_connections")
    memory = redis_memory_percent(data)
    runs, run_errors = data.aws_sum("lambda_runs"), data.aws_sum("lambda_errors")
    none = "값 없음"

    def response_time(value: float | None) -> str:
        return "최근 호출 없음" if value is None else f"응답 {duration_text(value * 1000)}"

    nodes: tuple[tuple[str, HealthStatus, str], ...] = (
        # 이 응답이 CloudFront를 거쳐 화면에 표시되므로 두 항목은 표시되는 것 자체가 정상
        ("cloudfront", "ok", "API 요청 전달 중"),
        ("frontend-s3", "ok", "OAC · 비공개"),
        ("alb", status_of["ALB"], f"정상 대상 {target_text}" if target_text else none),
        ("api", api_status, none if requests is None else f"{requests:,.1f}건/m"),
        # MCP와 LiteLLM은 API 파드 안에서 실행됨
        ("mcp", api_status, response_time(docs_p95)),
        ("litellm", "delayed" if (llm_p95 or 0) > LLM_LATENCY_LIMIT_S else api_status, response_time(llm_p95)),
        (
            "argocd",
            "unknown" if not apps else "ok" if len(synced) == len(apps) else "delayed",
            f"동기화 {len(synced)}/{len(apps)}" if apps else none,
        ),
        (
            "prometheus",
            "unknown" if up is None or targets is None else "ok" if up == targets else "delayed",
            none if up is None or targets is None else f"수집 대상 {up:.0f}/{targets:.0f}",
        ),
        (
            "rds",
            status_of["RDS"],
            none if cpu is None or connections is None else f"CPU {cpu:.0f}% · 연결 {connections:.0f}개",
        ),
        (
            "redis",
            status_of["Redis"],
            "연결 안 됨"
            if data.redis is None
            else f"메모리 {memory if memory is not None else '-'}%",
        ),
        (
            "openai",
            "unknown" if failures is None else "delayed" if failed >= 0.5 else "ok",
            none if failures is None else f"답변 생성 · 15분 실패 {failed:.0f}건",
        ),
        (
            "bedrock",
            status_of["Bedrock"],
            none if calls is None else f"{data.window.label} 임베딩 {calls:,.0f}회 · 제한 {throttles or 0:.0f}건",
        ),
        (
            "lambda",
            status_of["Lambda"],
            none if runs is None or run_errors is None else f"{data.window.label} {runs:.0f}회 · 오류 {run_errors:.0f}건",
        ),
    )
    return [TopologyNode(id=id_, status=status, detail=detail) for id_, status, detail in nodes]


def build_service_summaries(
    data: Collected, cluster: ClusterStatus, topology: list[TopologyNode], database: str | None
) -> list[ServiceSummary]:
    status_of = {node.id: node.status for node in topology}
    api_status = status_of["api"]
    api_version = next((w.version for w in cluster.workloads if w.name.startswith("api")), None)
    cpu = data.aws_last("rds_cpu")

    def load(name: str) -> str | None:
        value = data.number(f"{name}_p95_day")
        return None if value is None else duration_text(value * 1000)

    def status(name: str, limit: float) -> HealthStatus:
        """API 파드 안에서 실행되므로 API가 정상일 때만 응답 시간으로 판단."""
        slow = (data.number(f"{name}_p95_day") or 0) > limit
        return "delayed" if slow and api_status == "ok" else api_status

    return [
        ServiceSummary(name=name, status=state, load=usage, version=release)
        for name, state, usage, release in (
            ("API (FastAPI)", api_status, load("api"), api_version),
            (
                "AI 튜터 (LangGraph)",
                status("tutor", TUTOR_LATENCY_LIMIT_S),
                load("tutor"),
                f"v{version('langgraph')}",
            ),
            ("RAG 검색", status("search", SEARCH_LATENCY_LIMIT_S), load("search"), "Titan v2"),
            ("RDS PostgreSQL", status_of["rds"], None if cpu is None else f"CPU {cpu:.0f}%", database),
            ("LiteLLM", status_of["litellm"], load("llm"), f"v{version('litellm')}"),
        )
    ]
