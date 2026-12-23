import asyncio
from datetime import timedelta
from threading import Thread

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.domains.auth.errors import AuthErrorCode
from app.domains.harness import repository, service
from app.domains.harness.default_rules import register_default_rules
from app.domains.harness.errors import HarnessErrorCode
from app.domains.harness.gateway import HarnessContext, guarded_completion
from app.domains.harness.models import (
    BlockReport,
    GuardrailDecision,
    HarnessConfigVersion,
    HarnessEvent,
    HarnessRule,
    HarnessRuleChange,
)
from app.domains.harness.schemas import HarnessRuleUpdate

URL = "/api/harness-rules"
ADMIN = 7
NEW_RULE = {
    "rule_code": "ABUSE",
    "description": "욕설 차단",
    "threshold": {
        "block_message": "부적절한 표현이 있습니다.",
        "criteria": "욕설이 포함된 답변",
        "exam_only": False,
    },
    "reason": "신고 증가",
}


def assert_error(response, error: HarnessErrorCode) -> None:
    assert (response.status_code, response.json()["code"]) == (
        error.status_code,
        error.name,
    )


@pytest.fixture
def admin(client, login, rules):
    login(ADMIN, "ADMIN")
    return client


@pytest.fixture
def ask(db, settings, model):
    def _ask(question: str):
        context = HarnessContext(1, 1, 1, "req-1", daily_request_count=1)
        messages = [{"role": "user", "content": question}]
        return asyncio.run(guarded_completion(db, "TUTOR", messages, context))

    return _ask


def test_list_counts_recent_blocks_and_false_positives(admin, db, rules, config_version):
    def add_event(days_ago: int, decision: str | None = None) -> None:
        event = HarnessEvent(
            rule_id=rules["EXAM-ANSWER"].id,
            config_version_id=config_version.id,
            message_id=1,
            user_id=1,
            course_id=1,
            context="EXAM",
            request_id="req-1",
            occurred_at=func.now() - timedelta(days=days_ago),
        )
        db.add(event)
        db.flush()
        if decision:
            report = BlockReport(event_id=event.id, reporter_id=1, reason="사유")
            db.add(report)
            db.flush()
            db.add(
                GuardrailDecision(
                    report_id=report.id, decided_by=3, decision=decision, reason="사유"
                )
            )
        db.commit()

    add_event(0)
    add_event(1, "KEEP_BLOCK")
    add_event(29, "CONFIRM_FALSE_POSITIVE")
    add_event(31, "CONFIRM_FALSE_POSITIVE")

    response = admin.get(URL)
    assert response.status_code == 200
    items = {item["rule_code"]: item for item in response.json()}
    assert len(items) == 7
    counts = {
        code: (item["blocked_count_30d"], item["false_positive_count_30d"])
        for code, item in items.items()
    }
    assert counts["EXAM-ANSWER"] == (3, 1)
    assert counts["TOKEN-LIMIT"] == (0, 0)
    assert items["TOKEN-LIMIT"]["threshold"]["max_tokens"] == 8000


def test_update_applies_to_next_question_and_is_recorded(admin, ask, rules, db):
    assert ask("S3란?").passed
    rule_id = rules["TOKEN-LIMIT"].id
    before = rules["TOKEN-LIMIT"].threshold

    response = admin.patch(
        f"{URL}/{rule_id}", json={"threshold": {"max_tokens": 1}, "reason": " 비용 절감 "}
    )
    assert response.status_code == 200
    assert response.json()["threshold"] == before | {"max_tokens": 1}
    assert ask("S3란?").rule_code == "TOKEN-LIMIT"

    assert admin.patch(
        f"{URL}/{rule_id}", json={"enabled": False, "reason": "일시 중지"}
    ).status_code == 200
    assert ask("S3란?").passed

    latest, first = admin.get(f"{URL}/{rule_id}/changes").json()
    assert (first["version_no"], first["changed_by"], first["reason"]) == (
        2,
        ADMIN,
        "비용 절감",
    )
    assert first["before_value"] == {"enabled": True, "threshold": before}
    assert first["after_value"]["threshold"]["max_tokens"] == 1
    assert (latest["version_no"], latest["after_value"]["enabled"]) == (3, False)

    snapshot = db.scalar(
        select(HarnessConfigVersion.snapshot).where(HarnessConfigVersion.version_no == 3)
    )
    assert len(snapshot) == 7
    assert snapshot["TOKEN-LIMIT"] == latest["after_value"]


def test_new_answer_rule_applies_to_next_question(admin, ask, model):
    response = admin.post(URL, json=NEW_RULE)
    assert response.status_code == 201
    body = response.json()
    assert (body["stage"], body["enabled"]) == ("POST_CALL", True)

    model.replies["judge"] = "ABUSE"
    result = ask("질문")
    assert (result.rule_code, result.content) == ("ABUSE", "부적절한 표현이 있습니다.")

    (change,) = admin.get(f"{URL}/{body['id']}/changes").json()
    assert change["before_value"] is None
    assert change["after_value"]["threshold"] == NEW_RULE["threshold"]
    assert_error(admin.post(URL, json=NEW_RULE), HarnessErrorCode.HARNESS_RULE_CODE_EXISTS)


@pytest.mark.parametrize(
    "changes",
    [
        {"rule_code": "abuse"},
        {"rule_code": "NONE"},
        {"rule_code": "A" * 21},
        {"description": " "},
        {"reason": ""},
        {"threshold": {"block_message": "문구"}},
        {"threshold": NEW_RULE["threshold"] | {"max_tokens": 1}},
    ],
)
def test_invalid_new_rule_is_rejected(admin, changes):
    assert_error(
        admin.post(URL, json=NEW_RULE | changes), HarnessErrorCode.HARNESS_INVALID_REQUEST
    )


@pytest.mark.parametrize(
    ("rule_code", "threshold"),
    [
        ("PII-MASK", {"block_message": "문구"}),
        ("TOKEN-LIMIT", {"max_tokens": 0}),
        ("TOKEN-LIMIT", {"max_tokens": "8000"}),
        ("TOKEN-LIMIT", {"criteria": "기준"}),
        ("DAILY-LIMIT", {"block_message": " "}),
        ("PROMPT-INJECTION", {"allow_phrases": [""]}),
        ("PROMPT-INJECTION", {"block_phrases": None}),
        ("EXAM-ANSWER", {"exam_only": None}),
    ],
)
def test_threshold_that_breaks_the_gateway_is_rejected(
    admin, rules, db, rule_code, threshold
):
    rule = rules[rule_code]
    before = rule.threshold
    response = admin.patch(
        f"{URL}/{rule.id}", json={"threshold": threshold, "reason": "사유"}
    )
    assert_error(response, HarnessErrorCode.HARNESS_RULE_INVALID_THRESHOLD)
    db.refresh(rule)
    assert rule.threshold == before
    assert repository.get_latest_version_no(db) == 1


@pytest.mark.parametrize("payload", [{"reason": "사유"}, {"enabled": True}])
def test_update_needs_change_and_reason(admin, rules, payload):
    assert_error(
        admin.patch(f"{URL}/{rules['PII-MASK'].id}", json=payload),
        HarnessErrorCode.HARNESS_INVALID_REQUEST,
    )


def test_same_value_is_not_recorded(admin, rules, db):
    rule = rules["PII-MASK"]
    response = admin.patch(f"{URL}/{rule.id}", json={"enabled": True, "reason": "사유"})
    assert response.status_code == 200
    assert admin.get(f"{URL}/{rule.id}/changes").json() == []
    assert repository.get_latest_version_no(db) == 1


def test_missing_rule(admin):
    missing = HarnessErrorCode.HARNESS_RULE_NOT_FOUND
    assert_error(admin.get(f"{URL}/999999/changes"), missing)
    assert_error(
        admin.patch(f"{URL}/999999", json={"enabled": True, "reason": "사유"}), missing
    )


def test_login_is_required(client):
    responses = [
        client.get(URL),
        client.post(URL, json=NEW_RULE),
        client.patch(f"{URL}/1", json={"enabled": False, "reason": "사유"}),
        client.get(f"{URL}/1/changes"),
    ]
    assert [response.status_code for response in responses] == [401] * 4


@pytest.mark.parametrize("role", ["STUDENT", "INSTRUCTOR"])
def test_only_admin_is_allowed(client, login, role):
    login(ADMIN, role)
    responses = [
        client.get(URL),
        client.post(URL, json=NEW_RULE),
        client.patch(f"{URL}/1", json={"enabled": False, "reason": "사유"}),
        client.get(f"{URL}/1/changes"),
    ]
    for response in responses:
        assert_error(response, AuthErrorCode.AUTH_ADMIN_REQUIRED)


def test_simultaneous_updates_get_separate_versions(engine):
    """실제 연결 여러 개가 필요해 되돌림 없이 저장하고 직접 정리."""
    try:
        with Session(engine) as db:
            register_default_rules(db, ADMIN)
            rule_ids = [rule.id for rule in repository.get_rules(db).values()]

        def turn_off(rule_id: int) -> None:
            with Session(engine) as db:
                payload = HarnessRuleUpdate(enabled=False, reason="동시 수정")
                service.update_rule(db, ADMIN, rule_id, payload)

        threads = [Thread(target=turn_off, args=(rule_id,)) for rule_id in rule_ids]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        with Session(engine) as db:
            versions = db.scalars(
                select(HarnessConfigVersion).order_by(HarnessConfigVersion.version_no)
            ).all()
            assert [version.version_no for version in versions] == list(range(1, len(rule_ids) + 2))
            disabled = [
                sum(not value["enabled"] for value in version.snapshot.values())
                for version in versions
            ]
            assert disabled == list(range(len(rule_ids) + 1))
    finally:
        with Session(engine) as db:
            for table in (HarnessRuleChange, HarnessConfigVersion, HarnessRule):
                db.execute(delete(table))
            db.commit()
