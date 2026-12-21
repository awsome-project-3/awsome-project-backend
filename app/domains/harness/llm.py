"""LiteLLM 호출. 다른 모듈은 이 파일이 아닌 gateway.guarded_completion을 사용."""

import logging
import time
from dataclasses import dataclass

import litellm

from app.domains.harness.models import ModelSetting

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30


class LlmError(Exception):
    """모델 호출 실패 또는 해석할 수 없는 응답."""


@dataclass(frozen=True)
class Completion:
    content: str
    truncated: bool


def count_tokens(model: str, messages: list[dict]) -> int:
    return litellm.token_counter(model=model, messages=messages)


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
            # 오류 메시지에 질문 본문이 들어갈 수 있어 종류만 기록
            logger.warning(
                "llm_call_failed request_id=%s feature=%s model=%s error=%s",
                request_id,
                setting.feature,
                model,
                type(error).__name__,
            )
            continue

        logger.info(
            "llm_call request_id=%s feature=%s model=%s"
            " input_tokens=%s output_tokens=%s cost_usd=%s latency_ms=%d",
            request_id,
            setting.feature,
            model,
            response.usage.prompt_tokens,
            response.usage.completion_tokens,
            response._hidden_params.get("response_cost"),
            (time.perf_counter() - started) * 1000,
        )
        choice = response.choices[0]
        return Completion(choice.message.content or "", choice.finish_reason == "length")

    raise LlmError("모델 호출 실패")
