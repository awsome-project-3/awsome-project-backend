"""LLM 호출 관문. 검사 순서와 연동 규격은 .github/docs/harness/ 참조."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.domains.harness import guardrails, llm, repository
from app.domains.harness.models import HarnessEvent, HarnessRule

BLOCK_MESSAGES = {
    "INJ-02": "AI의 동작 지시를 바꾸려는 요청으로 판단해 답변하지 않았습니다.",
    "EXAM-01": "시험 중에는 문항의 정답이나 풀이를 알려드릴 수 없습니다.",
    "SEC-03": "공격에 사용될 수 있는 내용이 포함되어 답변을 표시하지 않았습니다.",
    "LIM-01": "사용량 한도를 초과했습니다. 질문을 나누거나 나중에 다시 시도해 주세요.",
}


@dataclass(frozen=True)
class HarnessContext:
    user_id: int
    learner_name: str
    course_id: int
    message_id: int
    request_id: str
    # 이번 질문을 포함한 오늘 질문 수
    daily_request_count: int
    # 화면이 보낸 값이 아니라 서버의 응시 상태로 확인한 값만 전달
    exam_session_id: str | None = None
    trace_id: str | None = None


@dataclass(frozen=True)
class GuardedResult:
    passed: bool
    content: str
    event_id: int | None = None
    rule_code: str | None = None


async def guarded_completion(
    db: Session, feature: str, messages: list[dict], context: HarnessContext
) -> GuardedResult:
    """messages의 마지막 항목은 학습자의 질문.

    검사를 끝내지 못하면 답변을 반환하지 않고 LlmError 발생.
    """
    rules = repository.get_rules(db)
    setting = repository.get_model_setting(db, feature)
    limit_rule = rules["LIM-01"]

    if limit_rule.enabled and context.daily_request_count > setting.learner_daily_limit:
        return _block(db, limit_rule, context)

    if rules["PII-01"].enabled:
        messages = [
            message
            if message["role"] == "system"
            else message
            | {
                "content": guardrails.mask_personal_info(
                    message["content"], context.learner_name
                )
            }
            for message in messages
        ]
    question = messages[-1]["content"]

    if rules["INJ-02"].enabled and guardrails.is_injection(question):
        return _block(db, rules["INJ-02"], context)

    max_tokens = None
    if limit_rule.enabled:
        # 상한은 질문과 답변 토큰의 합계
        max_tokens = limit_rule.threshold["max_tokens"] - llm.count_tokens(
            setting.primary_model, messages
        )
        if max_tokens <= 0:
            return _block(db, limit_rule, context)

    completion = await llm.complete(setting, messages, max_tokens, context.request_id)
    if limit_rule.enabled and completion.truncated:
        return _block(db, limit_rule, context)

    violated = await _check_answer(db, rules, question, completion.content, context)
    if violated:
        return _block(db, violated, context)
    return GuardedResult(passed=True, content=completion.content)


async def _check_answer(
    db: Session,
    rules: dict[str, HarnessRule],
    question: str,
    answer: str,
    context: HarnessContext,
) -> HarnessRule | None:
    codes = [
        code
        for code in guardrails.ANSWER_CRITERIA
        if rules[code].enabled and (code != "EXAM-01" or context.exam_session_id)
    ]
    if not codes:
        return None

    verdict = await llm.complete(
        repository.get_model_setting(db, "JUDGE"),
        guardrails.build_answer_check(codes, question, answer),
        max_tokens=20,
        request_id=context.request_id,
    )
    for code in codes:
        if code in verdict.content:
            return rules[code]
    if "NONE" not in verdict.content:
        raise llm.LlmError("답변 검사 결과를 해석할 수 없음")
    return None


def _block(db: Session, rule: HarnessRule, context: HarnessContext) -> GuardedResult:
    event = repository.add_event(
        db,
        HarnessEvent(
            rule_id=rule.id,
            config_version_id=repository.get_config_version_id(db),
            message_id=context.message_id,
            user_id=context.user_id,
            course_id=context.course_id,
            exam_session_id=context.exam_session_id,
            context="EXAM" if context.exam_session_id else "LEARNING",
            request_id=context.request_id,
            trace_id=context.trace_id,
        ),
    )
    db.commit()
    return GuardedResult(
        passed=False,
        content=BLOCK_MESSAGES[rule.rule_code],
        event_id=event.id,
        rule_code=rule.rule_code,
    )
