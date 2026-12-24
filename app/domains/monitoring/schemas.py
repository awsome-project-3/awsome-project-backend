"""시스템 상태 화면 API 응답. 조회하지 못한 값은 null, 상태는 unknown."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TimeRange = Literal["15m", "1h", "6h", "24h"]
HealthStatus = Literal["ok", "delayed", "down", "unknown"]
MetricSource = Literal["Prometheus", "CloudWatch"]
TopologyNodeId = Literal[
    "cloudfront",
    "frontend-s3",
    "alb",
    "api",
    "mcp",
    "litellm",
    "argocd",
    "prometheus",
    "rds",
    "redis",
    "openai",
    "bedrock",
    "lambda",
]


class Summary(BaseModel):
    status: HealthStatus
    title: str
    detail: str


class KeyMetric(BaseModel):
    key: str
    label: str
    value: float | None
    unit: str
    note: str
    status: HealthStatus
    series: list[float | None] = Field(description="추이선. 오래된 순서")


class TopologyNode(BaseModel):
    id: TopologyNodeId
    status: HealthStatus
    detail: str


class TrendSeries(BaseModel):
    name: str
    values: list[float | None]


class Trend(BaseModel):
    key: str
    title: str
    description: str = Field(description="그래프가 무엇을 뜻하는지 설명")
    source: MetricSource
    unit: str
    value_unit: str | None = None
    threshold: float | None
    started_at: datetime
    ended_at: datetime
    series: list[TrendSeries]


class ResourceUsage(BaseModel):
    key: str
    label: str
    percent: float | None
    threshold_percent: int
    detail: str | None = None
    usage_text: str | None = None


class TraceSpan(BaseModel):
    name: str
    duration_ms: int


class TutorTrace(BaseModel):
    question_count: int | None = Field(description="조회 기간의 튜터 질문 수")
    total_ms: int | None = Field(description="질문 1건의 평균 처리 시간. 질문이 없으면 null")
    spans: list[TraceSpan]


class Workload(BaseModel):
    name: str
    status: HealthStatus
    ready_pods: int
    desired_pods: int
    cpu_percent: float | None = Field(description="예약한 CPU 대비 사용량. 100%를 넘을 수 있음")
    memory_percent: float | None = Field(description="메모리 상한 대비 사용량")
    restarts_24h: int
    version: str | None


class ClusterStatus(BaseModel):
    ready_nodes: int | None
    total_nodes: int | None
    running_pods: int | None
    total_pods: int | None
    workloads: list[Workload]


class Deployment(BaseModel):
    name: str
    version: str
    status: Literal["synced", "applied", "out_of_sync", "unknown"]
    deployed_at: datetime | None


class ServiceMetric(BaseModel):
    label: str
    value: str | None


class AwsService(BaseModel):
    name: str
    status: HealthStatus
    metrics: list[ServiceMetric]


class DailyCost(BaseModel):
    date: date
    cost_usd: Decimal


class FeatureCost(BaseModel):
    name: str
    cost_usd: Decimal


class LlmCost(BaseModel):
    month_total_usd: Decimal
    month_budget_usd: Decimal
    month_forecast_usd: Decimal
    daily: list[DailyCost] = Field(description="최근 7일")
    by_feature: list[FeatureCost]


class ModelUsage(BaseModel):
    model: str
    share_percent: int
    error_percent: float | None
    p95_latency_ms: int | None
    status: HealthStatus


class HarnessRuleStat(BaseModel):
    code: str
    blocked: int
    false_positive: int


class Alarm(BaseModel):
    name: str
    condition: str
    current_value: str | None
    state: Literal["firing", "ok", "unknown"]
    source: MetricSource
    critical: bool = Field(description="발생하면 서비스를 사용할 수 없는 알람")


class AlarmEvent(BaseModel):
    id: str
    occurred_at: datetime
    title: str
    result: str


class ServiceSummary(BaseModel):
    name: str
    status: HealthStatus
    load: str | None = Field(description="최근 24시간 p95 또는 현재 CPU. 호출이 없으면 null")
    version: str | None


class RecentPrompt(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    content: str = Field(description="연락처와 이메일은 저장할 때 가려짐")
    created_at: datetime


class MonitoringOverview(BaseModel):
    generated_at: datetime
    summary: Summary
    services: list[ServiceSummary] = Field(description="운영 대시보드용 핵심 서비스 요약")
    key_metrics: list[KeyMetric]
    topology: list[TopologyNode]
    trends: list[Trend]
    resources: list[ResourceUsage]
    tutor_trace: TutorTrace
    cluster: ClusterStatus
    deployments: list[Deployment]
    aws_services: list[AwsService]
    llm_cost: LlmCost
    model_request_count: int | None = Field(description="선택한 기간에 성공한 AI 모델 호출")
    model_usage: list[ModelUsage]
    harness_rules: list[HarnessRuleStat] = Field(description="최근 30일")
    alarms: list[Alarm]
    alarm_events: list[AlarmEvent] = Field(description="최근 24시간의 발생과 해소. 최신순")
