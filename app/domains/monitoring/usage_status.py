"""사용 현황 계산: 요약, 핵심 지표, 추이, 튜터 응답 구간, LLM 비용."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.domains.admin.repository import get_daily_budget, list_costs
from app.domains.admin.service import KST, summarize_cost
from app.domains.monitoring.repository import ago
from app.domains.monitoring.schemas import (
    DailyCost,
    FeatureCost,
    KeyMetric,
    LlmCost,
    ModelUsage,
    Summary,
    TraceSpan,
    Trend,
    TrendSeries,
    TutorTrace,
)
from app.domains.monitoring.settings import (
    API_LATENCY_LIMIT_MS,
    AVAILABILITY_GOAL,
    DAY_MINUTES,
    ERROR_RATE_LIMIT,
    FEATURE_LABELS,
    LLM_LATENCY_LIMIT_S,
    PROVIDER_LABELS,
)
from app.domains.monitoring.values import (
    Collected,
    Window,
    by_label,
    count_errors,
    error_rates,
    fill,
    judge,
    percent,
    round_values,
    total_error_rate,
    trend_values,
)


def build_summary(data: Collected) -> Summary:
    firing = [alarm for alarm in data.alarms if alarm.state == "firing"]
    if firing:
        return Summary(
            status="down" if any(alarm.critical for alarm in firing) else "delayed",
            title=" · ".join(alarm.name for alarm in firing[:2])
            + (f" 외 {len(firing) - 2}건" if len(firing) > 2 else "")
            + " 알람이 발생했어요",
            detail=" · ".join(
                f"{alarm.name} {alarm.current_value or '값 없음'} (기준 {alarm.condition})"
                for alarm in firing
            ),
        )
    if not data.alarms_complete or data.cloudwatch is None or data.number("targets_total") is None:
        return Summary(
            status="unknown",
            title="일부 지표를 불러오지 못했어요",
            detail="불러오지 못한 항목은 '값 없음'으로 표시해요",
        )
    return Summary(status="ok", title="모든 서비스가 정상이에요", detail="발생 중인 알람 없음")


def build_key_metrics(data: Collected) -> list[KeyMetric]:
    window = data.window
    day = Window(ago(window.end, DAY_MINUTES), window.end, 3600)
    day_requests, day_errors = count_errors(data, "day", day)
    day_rate = total_error_rate(day_requests, day_errors)
    availability = None if day_rate is None else round(100 - day_rate, 2)
    requests, errors = count_errors(data, "alb", window)
    error_rate = total_error_rate(requests, errors)
    api_p95, llm_p95 = data.number("api_p95"), data.number("llm_p95")
    api_requests = data.number("api_requests")
    return [
        KeyMetric(
            key="availability",
            label="가용성 (24시간)",
            value=availability,
            unit="%",
            note=f"목표 {AVAILABILITY_GOAL}%",
            status="unknown"
            if availability is None
            else "ok"
            if availability >= AVAILABILITY_GOAL
            else "delayed",
            series=[
                None if rate is None else round(100 - rate, 2)
                for rate in error_rates(day_requests, day_errors)
            ],
        ),
        KeyMetric(
            key="api-requests",
            label="API 요청",
            value=None if api_requests is None else round(api_requests, 1),
            unit="건/m",
            note="최근 5분 평균",
            status="unknown" if api_requests is None else "ok",
            series=round_values(fill(trend_values(data, "api_requests"), window), 1),
        ),
        KeyMetric(
            key="error-rate",
            label="서버 오류 비율",
            value=None if error_rate is None else round(error_rate, 2),
            unit="%",
            note=f"기준 {ERROR_RATE_LIMIT}% 이하",
            status=judge(error_rate, ERROR_RATE_LIMIT),
            series=round_values(error_rates(requests, errors), 2),
        ),
        KeyMetric(
            key="api-latency",
            label="API 응답 시간",
            value=None if api_p95 is None else round(api_p95 * 1000),
            unit="ms",
            note=f"기준 {API_LATENCY_LIMIT_MS // 1000}s · AI 답변 제외",
            status=judge(None if api_p95 is None else api_p95 * 1000, API_LATENCY_LIMIT_MS),
            series=[
                None if value is None else round(value * 1000)
                for value in fill(trend_values(data, "api_p95"), window)
            ],
        ),
        KeyMetric(
            key="llm-latency",
            label="AI 응답 시간",
            value=None if llm_p95 is None else round(llm_p95, 1),
            unit="s",
            note=f"기준 {LLM_LATENCY_LIMIT_S}s 이하",
            status=judge(llm_p95, LLM_LATENCY_LIMIT_S),
            series=round_values(
                next(
                    (
                        fill(series.points, window)
                        for series in data.trends.get("llm_p95") or ()
                        if series.labels.get("feature") == "TUTOR"
                    ),
                    [None] * window.size,
                ),
                1,
            ),
        ),
    ]


def build_trends(data: Collected) -> list[Trend]:
    window = data.window
    period = {"started_at": window.start.astimezone(KST), "ended_at": window.end.astimezone(KST)}
    by_feature = {
        series.labels.get("feature"): series.points for series in data.trends.get("llm_p95") or ()
    }
    return [
        Trend(
            key="requests",
            title="분당 요청 수",
            description="1분(m) 동안 들어온 요청 수",
            source="Prometheus",
            unit="건",
            value_unit="건/m",
            threshold=None,
            **period,
            series=[
                TrendSeries(name=name, values=round_values(fill(trend_values(data, key), window), 1))
                for name, key in (("API", "api_requests"), ("LLM", "llm_requests"))
            ],
        ),
        Trend(
            key="llm-latency",
            title="AI 응답 시간",
            description="요청 100번 중 95번은 이 시간(초, s) 안에 응답",
            source="Prometheus",
            unit="s",
            threshold=LLM_LATENCY_LIMIT_S,
            **period,
            series=[
                TrendSeries(name=label, values=round_values(fill(by_feature.get(feature), window), 1))
                for feature, label in FEATURE_LABELS.items()
            ],
        ),
        Trend(
            key="error-rate",
            title="서버 오류 비율",
            description="서버 문제로 실패한 요청의 비율 (500번대 오류 코드)",
            source="CloudWatch",
            unit="%",
            threshold=ERROR_RATE_LIMIT,
            **period,
            series=[
                TrendSeries(
                    name="전체 요청",
                    values=round_values(error_rates(*count_errors(data, "alb", window)), 2),
                )
            ],
        ),
    ]


def build_tutor_trace(data: Collected) -> TutorTrace:
    if data.prometheus["stage_count"] is None or data.prometheus["llm_seconds"] is None:
        return TutorTrace(question_count=None, total_ms=None, spans=[])
    questions = by_label(data.prometheus["stage_count"], "stage").get("check", 0)
    if questions < 0.5:
        return TutorTrace(question_count=0, total_ms=None, spans=[])
    stages = by_label(data.prometheus["stage_seconds"], "stage")
    models = by_label(data.prometheus["llm_seconds"], "feature")
    spans = [
        TraceSpan(name=name, duration_ms=round(1000 * seconds / questions))
        for name, seconds in (
            ("질문 검사", stages.get("check", 0)),
            ("학습 자료 검색", stages.get("search_materials", 0)),
            ("AWS 문서 검색", stages.get("search_docs", 0)),
            ("답변 생성", models.get("TUTOR", 0)),
            ("답변 검사", models.get("JUDGE", 0)),
        )
    ]
    return TutorTrace(
        question_count=round(questions), total_ms=sum(span.duration_ms for span in spans), spans=spans
    )


def build_llm_usage(
    db: Session, data: Collected, today: date
) -> tuple[LlmCost, int | None, list[ModelUsage]]:
    week = today - timedelta(days=6)
    month_start = today.replace(day=1)
    recorded = list_costs(db, min(week, month_start))
    costs = [cost for cost in recorded if cost.stat_date >= month_start]
    summary = summarize_cost(costs, get_daily_budget(db), today)
    by_feature: dict[str, Decimal] = {}
    for cost in costs:
        by_feature[cost.feature] = by_feature.get(cost.feature, Decimal(0)) + cost.cost_usd
    llm_cost = LlmCost(
        month_total_usd=summary.month_usd,
        month_budget_usd=summary.month_budget_usd,
        month_forecast_usd=summary.month_forecast_usd,
        daily=[
            DailyCost(
                date=day,
                cost_usd=sum((c.cost_usd for c in recorded if c.stat_date == day), Decimal(0)),
            )
            for day in (week + timedelta(days=offset) for offset in range(7))
        ],
        by_feature=[
            FeatureCost(name=FEATURE_LABELS.get(feature, feature), cost_usd=cost)
            for feature, cost in sorted(by_feature.items(), key=lambda item: -item[1])
        ],
    )

    # 횟수는 선택한 기간의 지표로 세고, 모델 이름은 기능별 마지막 비용 기록에서 읽음
    latest = {cost.feature: cost for cost in sorted(recorded, key=lambda cost: cost.stat_date)}
    latencies = by_label(data.prometheus["llm_p95_feature"], "feature")
    counts = by_label(data.prometheus["llm_count"], "feature")
    failures = by_label(data.prometheus["llm_failures"], "feature")
    used = [cost for feature, cost in latest.items() if counts.get(feature, 0) > 0]
    total = sum(counts[cost.feature] for cost in used)
    models = []
    for cost in used:
        provider, _, model = cost.model.rpartition("/")
        latency = latencies.get(cost.feature)
        failed = failures.get(cost.feature)
        calls = None if failed is None else counts.get(cost.feature, 0) + failed
        models.append(
            ModelUsage(
                model=f"{PROVIDER_LABELS.get(provider, provider)} · {model}"
                f" ({FEATURE_LABELS.get(cost.feature, cost.feature)})",
                share_percent=round(100 * counts[cost.feature] / total),
                error_percent=None if failed is None else (percent(failed, calls) or 0),
                p95_latency_ms=None if latency is None else round(latency * 1000),
                status=judge(latency, LLM_LATENCY_LIMIT_S),
            )
        )
    return llm_cost, None if data.prometheus["llm_count"] is None else round(total), models
