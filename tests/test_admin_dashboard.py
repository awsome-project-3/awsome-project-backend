"""AI 호출 기록과 관리자 대시보드 API 테스트."""

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.domains.admin.service import KST, summarize_cost
from app.domains.appeal.models import AuditLog
from app.domains.harness import llm
from app.domains.harness.models import (
    BlockReport,
    CostDaily,
    GuardrailDecision,
    HarnessEvent,
    HarnessRuleChange,
)
from app.domains.tutor.models import TutorMessage, TutorThread

URL = "/api/admin/dashboard"
STUDENT, IDLE_STUDENT, INSTRUCTOR, ADMIN = 1, 2, 3, 4


@pytest.fixture
def recorded(db, monkeypatch):
    """테스트 DB에 기록. 끝나면 함께 되돌림."""
    factory = sessionmaker(db.connection(), join_transaction_mode="create_savepoint")
    monkeypatch.setattr(llm, "get_session_factory", lambda: factory)


def ask(setting):
    return asyncio.run(llm.complete(setting, [{"role": "user", "content": "질문"}], None, "req"))


def test_every_call_adds_count_and_cost(db, settings, model, recorded, monkeypatch):
    original = model.acompletion

    async def with_cost(**kwargs):
        response = await original(**kwargs)
        response._hidden_params["response_cost"] = 0.0012
        return response

    monkeypatch.setattr(llm.litellm, "acompletion", with_cost)
    for feature in ("TUTOR", "TUTOR", "JUDGE"):
        ask(settings[feature])

    rows = db.execute(
        select(CostDaily.feature, CostDaily.model, CostDaily.request_count, CostDaily.cost_usd)
        .order_by(CostDaily.feature)
    ).all()
    assert [tuple(row) for row in rows] == [
        ("JUDGE", "judge", 1, Decimal("0.0012")),
        ("TUTOR", "tutor", 2, Decimal("0.0024")),
    ]
    assert set(db.scalars(select(CostDaily.stat_date))) == {datetime.now(KST).date()}


def test_failed_model_is_not_counted(db, settings, model, recorded):
    settings["TUTOR"].fallback_model = "judge"
    model.replies["tutor"] = RuntimeError()
    ask(settings["TUTOR"])
    assert db.scalars(select(CostDaily.model)).all() == ["judge"]


def test_answer_is_returned_when_recording_fails(settings, model, monkeypatch):
    def broken():
        raise RuntimeError

    monkeypatch.setattr(llm, "get_session_factory", broken)
    assert ask(settings["TUTOR"]).content == model.replies["tutor"]


def test_forecast_uses_days_since_first_record():
    costs = [
        CostDaily(stat_date=date(2026, 12, day), cost_usd=Decimal(cost), request_count=1)
        for day, cost in ((22, "1"), (23, "3"))
    ]
    summary = summarize_cost(costs, Decimal(20), date(2026, 12, 23))
    # 이틀 평균 2달러로 남은 8일 계산
    assert (summary.today_usd, summary.month_usd, summary.month_forecast_usd) == (3, 4, 20)
    assert (summary.month_budget_usd, summary.recorded_from) == (30, date(2026, 12, 22))


def test_month_budget_below_limit_uses_daily_budget():
    summary = summarize_cost([], Decimal("0.5"), date(2026, 12, 23))
    assert summary.month_budget_usd == Decimal("15.5")


@pytest.fixture
def activity(db, rules, config_version, settings):
    for sql in (
        "CREATE TABLE section_completions (user_id BIGINT, completed_at TIMESTAMPTZ)",
        "CREATE TABLE exam_sessions (user_id BIGINT, started_at TIMESTAMPTZ DEFAULT now())",
        "INSERT INTO roles (id, code, name) VALUES (1, 'STUDENT', '학생'), (2, 'INSTRUCTOR', '강사'),"
        " (3, 'ADMIN', '관리자') ON CONFLICT DO NOTHING",
        "INSERT INTO users (id, email, password_hash, nickname, role_id)"
        f" VALUES ({STUDENT}, 'a@example.com', 'x', '학생', 1),"
        f" ({IDLE_STUDENT}, 'b@example.com', 'x', '학생2', 1),"
        f" ({INSTRUCTOR}, 'c@example.com', 'x', '강사', 2), ({ADMIN}, 'd@example.com', 'x', '운영', 3)",
        # 같은 학생의 여러 활동은 한 명, 어제 활동과 강사는 제외
        f"INSERT INTO section_completions VALUES ({STUDENT}, now()), ({INSTRUCTOR}, now()),"
        f" ({IDLE_STUDENT}, now() - interval '1 day')",
        f"INSERT INTO exam_sessions VALUES ({STUDENT})",
    ):
        db.execute(text(sql))
    db.add(TutorThread(id="t", user_id=STUDENT, course_id=1, mode="FREE"))
    db.flush()
    message = TutorMessage(
        thread_id="t", role="USER", content="질문", harness_result="BLOCKED", request_id="r"
    )
    db.add(message)
    db.flush()
    now = datetime.now(KST)
    for age in (timedelta(), timedelta(), timedelta(days=2)):
        event = HarnessEvent(
            rule_id=rules["EXAM-SCOPE"].id,
            config_version_id=config_version.id,
            message_id=message.id,
            user_id=STUDENT,
            course_id=1,
            context="LEARNING",
            request_id="r",
            occurred_at=now - age,
        )
        db.add(event)
    db.flush()
    events = db.scalars(select(HarnessEvent.id).order_by(HarnessEvent.id)).all()
    decided = BlockReport(event_id=events[0], reporter_id=STUDENT, reason="오탐", status="DECIDED")
    waiting = BlockReport(
        event_id=events[1], reporter_id=STUDENT, reason="오탐", status="WAITING_ADMIN"
    )
    db.add_all([decided, waiting])
    db.flush()
    db.add_all(
        [
            GuardrailDecision(
                report_id=decided.id,
                decided_by=ADMIN,
                decision="CONFIRM_FALSE_POSITIVE",
                reason="오탐",
                decided_at=now + timedelta(minutes=1),
            ),
            AuditLog(
                actor_id=ADMIN,
                request_id="r",
                action_type="APPEAL_CORRECTION_REJECT",
                target_type="APPEAL",
                target_id="9",
                result="SUCCESS",
                created_at=now + timedelta(minutes=2),
            ),
            CostDaily(
                stat_date=now.date(), feature="TUTOR", model="tutor", request_count=3, cost_usd=1
            ),
        ]
    )
    db.commit()
    return decided


def test_dashboard(client, login, activity, rules):
    login(ADMIN, "ADMIN")
    response = client.get(URL)
    assert response.status_code == 200
    body = response.json()
    assert body["learners"] == {"active_today": 1, "total": 2}
    assert body["ai_usage"] == [{"feature": "TUTOR", "model": "tutor", "request_count": 3}]
    assert Decimal(body["cost"]["today_usd"]) == 1
    assert body["harness"] == {
        "blocked_today": 2,
        "false_positive_today": 1,
        "enabled_rules": sum(rule.enabled for rule in rules.values()),
        "total_rules": len(rules),
        "blocked_30d": 3,
        "false_positive_30d": 1,
    }
    assert body["waiting"] == {"block_reports": 1, "question_corrections": 0}
    logs = [(log["action"], log["target"], log["actor_name"]) for log in body["audit_logs"]]
    assert len(logs) <= 5
    assert logs[:2] == [
        ("CORRECTION_REJECTED", "9", "운영"),
        ("FALSE_POSITIVE_CONFIRMED", str(activity.id), "운영"),
    ]


@pytest.mark.parametrize("role", ["STUDENT", "INSTRUCTOR"])
def test_dashboard_is_admin_only(client, login, role):
    login(STUDENT, role)
    response = client.get(URL)
    assert (response.status_code, response.json()["code"]) == (403, "AUTH_ADMIN_REQUIRED")

def test_audit_logs(client, login, db, activity, rules, config_version):
    db.add(
        HarnessRuleChange(
            rule_id=rules["DAILY-LIMIT"].id,
            config_version_id=config_version.id,
            before_value={"enabled": True},
            after_value={"enabled": False},
            changed_by=ADMIN,
            reason="점검",
        )
    )
    db.add(
        AuditLog(
            actor_id=ADMIN,
            request_id="r",
            action_type="APPEAL_CORRECTION_REJECT",
            target_type="APPEAL",
            target_id="old",
            result="SUCCESS",
            created_at=datetime.now(KST) - timedelta(days=40),
        )
    )
    db.commit()
    login(ADMIN, "ADMIN")
    logs = client.get("/api/admin/audit-logs").json()

    decision = next(log for log in logs if log["action"] == "FALSE_POSITIVE_CONFIRMED")
    assert (decision["reason"], decision["actor_name"], decision["after_value"]) == ("오탐", "운영", None)
    changed = next(log for log in logs if log["action"] == "RULE_UPDATED")
    assert (changed["target"], changed["before_value"], changed["after_value"]) == (
        "DAILY-LIMIT",
        {"enabled": True},
        {"enabled": False},
    )
    assert [log["occurred_at"] for log in logs] == sorted((log["occurred_at"] for log in logs), reverse=True)
    assert "old" not in {log["target"] for log in logs}
    assert "old" in {log["target"] for log in client.get("/api/admin/audit-logs?days=60").json()}


@pytest.mark.parametrize("role", ["STUDENT", "INSTRUCTOR"])
def test_audit_logs_are_admin_only(client, login, role):
    login(STUDENT, role)
    assert client.get("/api/admin/audit-logs").status_code == 403
