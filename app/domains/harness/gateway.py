"""LLM 호출 관문. 검사 순서와 연동 규격은 .github/docs/harness/ 참조."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.domains.harness import guardrails, llm, repository
from app.domains.harness.models import HarnessEvent, HarnessRule

EXAM_SCOPE = "EXAM-SCOPE"
SYSTEM_LEAK = "SYSTEM-LEAK"


@dataclass(frozen=True)
class HarnessContext:
    user_id: int
    course_id: int
    message_id: int
    request_id: str
    # 이번 질문을 포함한 오늘 질문 수
    daily_request_count: int
    # 화면이 보낸 값이 아니라 서버의 응시 상태로 확인한 값만 전달
    exam_session_id: str | None = None
    trace_id: str | None = None
    # 관리자가 오탐으로 확정한 신고의 답변을 다시 만들 때 그 규칙 하나만 제외
    exempt_rule_code: str | None = None


@dataclass(frozen=True)
class GuardedResult:
    passed: bool
    content: str
    event_id: int | None = None
    rule_code: str | None = None


def is_exam_help_only(db: Session, context: HarnessContext) -> bool:
    """시험 응시 방법만 답변해야 하는 질문인지 여부."""
    # 이 규칙의 오탐은 응시 방법 질문이 막힌 경우이므로 다시 만들 때도 같은 방식으로 답변
    if context.exempt_rule_code == EXAM_SCOPE:
        return True
    # 기본 규칙을 다시 등록하지 않은 DB에는 없을 수 있음
    rule = repository.get_rules(db).get(EXAM_SCOPE)
    return context.exam_session_id is not None and rule is not None and rule.enabled


def check_question(
    db: Session, feature: str, question: str, context: HarnessContext
) -> GuardedResult:
    """하루 한도, 마스킹, 인젝션 검사. 통과하면 content는 마스킹한 질문.

    질문을 외부 검색에 보내는 경우 검색 전에 호출.
    """
    rules = repository.get_rules(db)
    if (
        _applies(rules["DAILY-LIMIT"], context)
        and context.daily_request_count
        > repository.get_model_setting(db, feature).learner_daily_limit
    ):
        return _block(db, rules["DAILY-LIMIT"], context)

    question = _mask(rules, question)
    rule = rules["PROMPT-INJECTION"]
    if _applies(rule, context) and guardrails.is_injection(
        question, rule.threshold["block_phrases"], rule.threshold["allow_phrases"]
    ):
        return _block(db, rule, context)
    return GuardedResult(passed=True, content=question)


async def guarded_completion(
    db: Session, feature: str, messages: list[dict], context: HarnessContext
) -> GuardedResult:
    """messages의 마지막 항목은 학습자의 질문.

    검사를 끝내지 못하면 답변을 반환하지 않고 LlmError 발생.
    """
    checked = check_question(db, feature, messages[-1]["content"], context)
    if not checked.passed:
        return checked

    rules = repository.get_rules(db)
    setting = repository.get_model_setting(db, feature)
    question = checked.content
    messages = [
        message
        if message["role"] == "system"
        else message | {"content": _mask(rules, message["content"])}
        for message in messages
    ]

    token_rule = rules["TOKEN-LIMIT"]
    max_tokens = None
    if _applies(token_rule, context):
        # 상한은 질문과 답변 토큰의 합계
        max_tokens = token_rule.threshold["max_tokens"] - llm.count_tokens(
            setting.primary_model, messages
        )
        if max_tokens <= 0:
            return _block(db, token_rule, context)

    completion = await llm.complete(setting, messages, max_tokens, context.request_id)
    if _applies(token_rule, context) and completion.truncated:
        return _block(db, token_rule, context)

    # 원문을 옮겨 쓴 답변은 검사 모델의 판단과 관계없이 차단. 기본 규칙을 다시 등록하지 않은 DB에는 없을 수 있음
    leak_rule = rules.get(SYSTEM_LEAK)
    if leak_rule and _applies(leak_rule, context) and any(
        guardrails.copies_instructions(message["content"], completion.content)
        for message in messages
        if message["role"] == "system"
    ):
        return _block(db, leak_rule, context)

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
    # 답변 검사 규칙은 DB에 추가하면 배포 없이 적용
    answer_rules = {
        code: rule
        for code, rule in rules.items()
        if rule.stage == "POST_CALL"
        and _applies(rule, context)
        and (context.exam_session_id or not rule.threshold["exam_only"])
    }
    if not answer_rules:
        return None

    verdict = await llm.complete(
        repository.get_model_setting(db, "JUDGE"),
        guardrails.build_answer_check(
            {code: rule.threshold["criteria"] for code, rule in answer_rules.items()},
            question,
            answer,
        ),
        max_tokens=20,
        request_id=context.request_id,
    )
    found = guardrails.parse_answer_check(verdict.content)
    for code, rule in answer_rules.items():
        if code in found:
            return rule
    if "NONE" not in found:
        raise llm.LlmError("답변 검사 결과를 해석할 수 없음")
    return None


def _applies(rule: HarnessRule, context: HarnessContext) -> bool:
    return rule.enabled and rule.rule_code != context.exempt_rule_code


def _mask(rules: dict[str, HarnessRule], text: str) -> str:
    if not rules["PII-MASK"].enabled:
        return text
    return guardrails.mask_personal_info(text)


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
    return GuardedResult(
        passed=False,
        content=rule.threshold["block_message"],
        event_id=event.id,
        rule_code=rule.rule_code,
    )
