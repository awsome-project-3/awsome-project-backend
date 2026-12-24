"""지표와 알람을 동시에 조회해 Collected로 모음. 조회식은 이 파일에서 관리"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from app.domains.admin.service import KST
from app.domains.monitoring import repository
from app.domains.monitoring.repository import MetricQuery, Series, ago, attempt
from app.domains.monitoring.schemas import Alarm, AlarmEvent, TimeRange
from app.domains.monitoring.settings import (
    CRITICAL_CLOUDWATCH,
    DAY_MINUTES,
    LAMBDA,
    RANGES,
    RDS,
    TITAN,
)
from app.domains.monitoring.values import Collected, Window, duration_text

# AI 답변은 원래 오래 걸려 일반 API의 응답 시간에서 제외
NOT_TUTOR = '{route!~".*/messages"}'
CONTAINER = 'container!="",container!="POD"'
NAMESPACES = 'namespace=~"awsome|argocd|monitoring|external-secrets|kube-system"'
POD_QUERIES = {
    "pod_ready": f'kube_pod_status_ready{{condition="true",{NAMESPACES}}}',
    "pod_phase": 'kube_pod_status_phase{phase=~"Running|Pending|Unknown"} == 1',
    "pod_cpu": f"sum by (namespace, pod) (rate(container_cpu_usage_seconds_total{{{CONTAINER}}}[5m]))",
    "pod_cpu_request": 'sum by (namespace, pod) (kube_pod_container_resource_requests{resource="cpu"})',
    "pod_memory": f"sum by (namespace, pod) (container_memory_working_set_bytes{{{CONTAINER}}})",
    "pod_memory_limit": 'sum by (namespace, pod) (kube_pod_container_resource_limits{resource="memory"})',
    "pod_restarts": "sum by (namespace, pod) (increase(kube_pod_container_status_restarts_total[24h]))",
    "pod_image": f"kube_pod_container_info{{{NAMESPACES}}}",
    "deployment_replicas": f"kube_deployment_spec_replicas{{{NAMESPACES}}}",
    "statefulset_replicas": f"kube_statefulset_replicas{{{NAMESPACES}}}",
}


def counted(metric: str, minutes: int, labels: str = "feature") -> str:
    """기간 동안 늘어난 횟수. increase는 새로 시작한 파드의 첫 호출을 세지 않아 호출이 적으면 부정확함."""
    last = f"max_over_time({metric}[{minutes}m])"
    return f"sum by ({labels}) ({last} - ({metric} offset {minutes}m or {last} * 0))"


def prometheus_queries(minutes: int) -> dict[str, str]:
    span = f"[{minutes}m]"
    rate = f"[{max(5, minutes)}m]"
    return POD_QUERIES | {
        "api_requests": "60 * sum(rate(http_requests_total[5m]))",
        "api_p95": "histogram_quantile(0.95, sum by (le) "
        f"(rate(http_request_duration_seconds_bucket{NOT_TUTOR}{rate})))",
        "llm_p95": "histogram_quantile(0.95, sum by (le) "
        f"(rate(llm_request_duration_seconds_bucket{rate})))",
        "llm_p95_feature": "histogram_quantile(0.95, "
        f"{counted('llm_request_duration_seconds_bucket', minutes, 'le, feature')})",
        "llm_count": counted("llm_request_duration_seconds_count", minutes),
        "llm_failures": counted("llm_request_failures_total", minutes),
        **{
            f"{name}_p95_day": "histogram_quantile(0.95, sum by (le) "
            f"(increase({metric}[24h])))"
            for name, metric in (
                ("api", f"http_request_duration_seconds_bucket{NOT_TUTOR}"),
                ("tutor", "http_request_duration_seconds_bucket"
                 '{method="POST",route=~".*/messages"}'),
                ("search", 'tutor_stage_duration_seconds_bucket{stage="search_materials"}'),
                ("llm", "llm_request_duration_seconds_bucket"),
            )
        },
        # 연결 상태는 조회 기간과 관계없이 최근 값으로 판단
        "llm_p95_recent": "histogram_quantile(0.95, sum by (le) "
        "(rate(llm_request_duration_seconds_bucket[15m])))",
        "llm_failures_recent": "sum by (feature) (increase(llm_request_failures_total[15m]))",
        "stage_seconds": f"sum by (stage) (increase(tutor_stage_duration_seconds_sum{span}))",
        "stage_count": f"sum by (stage) (increase(tutor_stage_duration_seconds_count{span}))",
        "llm_seconds": f"sum by (feature) (increase(llm_request_duration_seconds_sum{span}))",
        "docs_p95": "histogram_quantile(0.95, sum by (le) "
        '(increase(tutor_stage_duration_seconds_bucket{stage="search_docs"}[24h])))',
        # 전체 시간 대비 비율. 수집을 막 시작해 기록이 짧아도 값이 부풀려지지 않음
        "node_cpu": '100 * (1 - sum(rate(node_cpu_seconds_total{mode="idle"}[5m]))'
        " / sum(rate(node_cpu_seconds_total[5m])))",
        "node_memory": "max(100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes))",
        "nodes_ready": 'sum(kube_node_status_condition{condition="Ready",status="true"})',
        "nodes_total": "count(kube_node_info)",
        "targets_up": "sum(up)",
        "targets_total": "count(up)",
        "argocd": "argocd_app_info",
        "api_deployed_at": 'max(kube_replicaset_created{namespace="awsome",replicaset=~"api-.*"} '
        "and kube_replicaset_spec_replicas > 0)",
        "redis_deployed_at": 'kube_statefulset_created{namespace="awsome",statefulset="redis"}',
        "migrated_at": 'max(kube_job_status_completion_time{namespace="awsome",job_name="api-migration"})',
    }


def trend_queries(step: int) -> dict[str, str]:
    rate = f"[{max(300, step)}s]"
    return {
        "api_requests": f"60 * sum(rate(http_requests_total{rate}))",
        "llm_requests": f"60 * sum(rate(llm_request_duration_seconds_count{rate}))",
        "api_p95": "histogram_quantile(0.95, sum by (le) "
        f"(rate(http_request_duration_seconds_bucket{NOT_TUTOR}{rate})))",
        "llm_p95": "histogram_quantile(0.95, sum by (le, feature) "
        f"(rate(llm_request_duration_seconds_bucket{rate})))",
    }


def collect_cloudwatch(window: Window) -> dict[str, list[tuple[float, float]]]:
    end = window.end
    day, recent = ago(end, DAY_MINUTES), ago(end, 15)
    queries = {
        "rds_cpu": MetricQuery("AWS/RDS", "CPUUtilization", "Average", 60, recent, RDS),
        "rds_connections": MetricQuery("AWS/RDS", "DatabaseConnections", "Average", 60, recent, RDS),
        "rds_storage": MetricQuery("AWS/RDS", "FreeStorageSpace", "Average", 60, recent, RDS),
        "lambda_runs": MetricQuery(
            "AWS/Lambda", "Invocations", "Sum", window.step, window.start, LAMBDA
        ),
        "lambda_errors": MetricQuery(
            "AWS/Lambda", "Errors", "Sum", window.step, window.start, LAMBDA
        ),
        "lambda_duration": MetricQuery(
            "AWS/Lambda", "Duration", "Maximum", window.step, window.start, LAMBDA
        ),
        "bedrock_calls": MetricQuery(
            "AWS/Bedrock", "Invocations", "Sum", window.step, window.start, TITAN
        ),
        "bedrock_throttles": MetricQuery(
            "AWS/Bedrock", "InvocationThrottles", "Sum", window.step, window.start, TITAN
        ),
        "bedrock_latency": MetricQuery(
            "AWS/Bedrock", "InvocationLatency", "Maximum", window.step, window.start, TITAN
        ),
    }
    target = attempt("load_balancer", repository.load_balancer_dimensions)
    if target:
        balancer = {"LoadBalancer": target["LoadBalancer"]}
        elb = "AWS/ApplicationELB"
        for prefix, period, start in (("alb", window.step, window.start), ("day", 3600, day)):
            queries |= {
                f"{prefix}_requests": MetricQuery(elb, "RequestCount", "Sum", period, start, balancer),
                f"{prefix}_api_errors": MetricQuery(
                    elb, "HTTPCode_Target_5XX_Count", "Sum", period, start, balancer
                ),
                f"{prefix}_alb_errors": MetricQuery(
                    elb, "HTTPCode_ELB_5XX_Count", "Sum", period, start, balancer
                ),
            }
        queries |= {
            "alb_healthy": MetricQuery(elb, "HealthyHostCount", "Minimum", 60, recent, target),
            "alb_unhealthy": MetricQuery(elb, "UnHealthyHostCount", "Maximum", 60, recent, target),
            "alb_latency": MetricQuery(
                elb, "TargetResponseTime", "p95", window.step, window.start, balancer
            ),
        }
    return repository.metric_data(queries, end)


def _alarm_value(value: float | None, unit: str) -> str | None:
    if value is None:
        return None
    if unit == "GB":
        return f"{value / 1024**3:.1f}GB"
    if unit == "ms":
        return duration_text(value)
    return f"{value:.1f}{unit}" if unit in ("%", "s") else f"{value:.0f}{unit}"


def collect_prometheus_alarms(window: Window) -> tuple[list[Alarm], list[AlarmEvent]]:
    alarms, titles = [], {}
    for rule in repository.alert_rules():
        note = rule["annotations"]
        titles[rule["name"]] = note["title"]
        values = attempt("alarm_value", lambda note=note: repository.query(note["value_query"]))
        alarms.append(
            Alarm(
                name=note["title"],
                condition=note["condition"],
                current_value=_alarm_value(values[0].value if values else None, note["unit"]),
                state="firing" if rule["state"] == "firing" else "ok",
                source="Prometheus",
                critical=rule["labels"].get("severity") == "critical",
            )
        )
    step = 60
    history = repository.query_range(
        'max by (alertname) (ALERTS{service="awsome",alertstate="firing"})',
        ago(window.end, DAY_MINUTES),
        window.end,
        step,
    )
    events = []
    for series in history:
        name = series.labels["alertname"]
        times = [at for at, _ in series.points]
        started = times[0]
        for index, at in enumerate(times):
            following = times[index + 1] if index + 1 < len(times) else None
            if following is not None and following - at <= step * 2:
                continue
            events.append(_event(titles.get(name, name), started, "발생"))
            # 마지막 값이 방금 전이면 아직 발생 중
            if following is not None or window.end.timestamp() - at > step * 2:
                minutes = max(1, round((at - started) / 60))
                events.append(_event(titles.get(name, name), at + step, f"해소 · {minutes}분 지속"))
            started = following
    return alarms, events


def _event(title: str, at: float, result: str) -> AlarmEvent:
    return AlarmEvent(
        id=f"{title}-{at:.0f}-{result[:2]}",
        occurred_at=datetime.fromtimestamp(at, KST),
        title=title,
        result=result,
    )


def collect_cloudwatch_alarms(window: Window) -> tuple[list[Alarm], list[AlarmEvent]]:
    found = repository.cloudwatch_alarms()
    queries = {
        item["AlarmName"]: MetricQuery(
            item["Namespace"],
            item["MetricName"],
            item["Statistic"],
            item["Period"],
            ago(window.end, 15),
            {dimension["Name"]: dimension["Value"] for dimension in item["Dimensions"]},
        )
        for item in found
    }
    values = attempt("alarm_value", lambda: repository.metric_data(queries, window.end)) or {}
    alarms, titles = [], {}
    for item in found:
        name = item["AlarmName"]
        # Terraform의 알람 설명 형식: 이름 | 조건 | 단위
        title, condition, unit = (part.strip() for part in item["AlarmDescription"].split("|"))
        titles[name] = title
        points = values.get(name)
        value = points[-1][1] if points else None
        if points == [] and item["Statistic"] == "Sum":
            value = 0  # 발생하지 않은 횟수는 값이 기록되지 않음
        state = {"ALARM": "firing", "OK": "ok"}.get(item["StateValue"], "unknown")
        alarms.append(
            Alarm(
                name=title,
                condition=condition,
                current_value=_alarm_value(value, unit),
                state=state,
                source="CloudWatch",
                critical=name in CRITICAL_CLOUDWATCH,
            )
        )
    changes = attempt(
        "alarm_history",
        lambda: repository.cloudwatch_alarm_changes(ago(window.end, DAY_MINUTES)),
    )
    events = [
        _event(titles.get(name, name), at.timestamp(), "발생" if state == "ALARM" else "해소")
        for name, at, state in changes or ()
    ]
    return alarms, events


def collect(time_range: TimeRange, now: datetime) -> Collected:
    minutes, step = RANGES[time_range]
    # CloudWatch 간격과 맞도록 분 단위로 자름
    end = now.replace(second=0, microsecond=0)
    window = Window(ago(end, minutes), end, step)

    with ThreadPoolExecutor(max_workers=12) as pool:

        def run[T](name: str, call: Callable[[], T]):
            return pool.submit(attempt, name, call)

        prometheus = {
            name: run(f"prometheus:{name}", lambda expression=expression: repository.query(expression))
            for name, expression in prometheus_queries(minutes).items()
        }
        trends = {
            name: run(
                f"prometheus_trend:{name}",
                # 각 시각의 값은 그 이전 구간을 계산한 것이므로 한 칸 뒤부터 조회
                lambda expression=expression: [
                    Series(series.labels, [(at - step, value) for at, value in series.points])
                    for series in repository.query_range(
                        expression, window.start + timedelta(seconds=step), end, step
                    )
                ],
            )
            for name, expression in trend_queries(step).items()
        }
        cloudwatch = run("cloudwatch", lambda: collect_cloudwatch(window))
        redis = run("redis", repository.redis_info)
        alarm_jobs = [
            run("prometheus_alarms", lambda: collect_prometheus_alarms(window)),
            run("cloudwatch_alarms", lambda: collect_cloudwatch_alarms(window)),
        ]

    alarm_results = [job.result() for job in alarm_jobs]
    alarms = [alarm for result in alarm_results if result for alarm in result[0]]
    events = [event for result in alarm_results if result for event in result[1]]
    return Collected(
        window=window,
        prometheus={name: job.result() for name, job in prometheus.items()},
        trends={name: job.result() for name, job in trends.items()},
        cloudwatch=cloudwatch.result(),
        redis=redis.result(),
        alarms=sorted(alarms, key=lambda alarm: (alarm.state != "firing", not alarm.critical)),
        alarm_events=sorted(events, key=lambda event: event.occurred_at, reverse=True)[:8],
        alarms_complete=None not in alarm_results,
    )
