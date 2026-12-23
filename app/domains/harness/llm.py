"""LiteLLM 호출. 다른 모듈은 이 파일이 아닌 gateway.guarded_completion을 사용."""

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import litellm

from app.core.metrics import LLM_FAILURES, LLM_SECONDS
from app.db.session import get_session_factory
from app.domains.harness.models import ModelSetting
from app.domains.harness.repository import add_llm_usage

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30
KST = timezone(timedelta(hours=9))


class LlmError(Exception):
    """모델 호출 실패 또는 해석할 수 없는 응답."""


@dataclass(frozen=True)
class Completion:
    content: str
    truncated: bool


def count_tokens(model: str, messages: list[dict]) -> int:
    return litellm.token_counter(model=model, messages=messages)


def _record_usage(feature: str, model: str, cost: float | None) -> None:
    """관리자 대시보드용 호출 횟수와 비용 기록. 기록에 실패해도 답변은 그대로 전달.

    질문 처리가 끝날 때까지 같은 행이 잠기지 않도록 별도 세션에서 바로 저장.
    """
    try:
        with get_session_factory().begin() as db:
            add_llm_usage(db, datetime.now(KST).date(), feature, model, Decimal(str(cost or 0)))
    except Exception as error:
        logger.warning("llm_usage_not_recorded feature=%s error=%s", feature, type(error).__name__)


async def complete(
    setting: ModelSetting, messages: list[dict], max_tokens: int | None, request_id: str
) -> Completion:
    """기본 모델 실패 시 대체 모델로 1회 재시도."""
    models = [setting.primary_model]
    if setting.fallback_model:
        models.append(setting.fallback_model)

    for model in models:
        started = time.perf_counter()
        try:
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                timeout=TIMEOUT_SECONDS,
            )
        except Exception as error:
            LLM_FAILURES.labels(setting.feature).inc()
            # 오류 메시지에 질문 본문이 들어갈 수 있어 종류만 기록
            logger.warning(
                "llm_call_failed request_id=%s feature=%s model=%s error=%s",
                request_id,
                setting.feature,
                model,
                type(error).__name__,
            )
            continue

        LLM_SECONDS.labels(setting.feature).observe(time.perf_counter() - started)
        cost = response._hidden_params.get("response_cost")
        logger.info(
            "llm_call request_id=%s feature=%s model=%s"
            " input_tokens=%s output_tokens=%s cost_usd=%s latency_ms=%d",
            request_id,
            setting.feature,
            model,
            response.usage.prompt_tokens,
            response.usage.completion_tokens,
            cost,
            (time.perf_counter() - started) * 1000,
        )
        _record_usage(setting.feature, model, cost)
        choice = response.choices[0]
        return Completion(choice.message.content or "", choice.finish_reason == "length")

    raise LlmError("모델 호출 실패")
