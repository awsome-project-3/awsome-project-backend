import pytest
from sqlalchemy import func, select

from app.domains.harness.errors import HarnessErrorCode
from app.domains.harness.models import BlockReport, GuardrailDecision, HarnessEvent

URL = "/api/block-reports"
STUDENT = 1
OTHER_STUDENT = 2
INSTRUCTOR = 3


def assert_error(response, error: HarnessErrorCode) -> None:
    assert response.status_code == error.status_code
    assert response.json() == {"code": error.name, "message": error.message}


@pytest.fixture
def event(db, rules, config_version) -> HarnessEvent:
    event = HarnessEvent(
        rule_id=rules["PROMPT-INJECTION"].id,
        config_version_id=config_version.id,
        message_id=1,
        user_id=STUDENT,
        course_id=1,
        context="LEARNING",
        request_id="req-1",
    )
    db.add(event)
    db.commit()
    return event


def test_student_reports_own_block_and_reads_it(client, login, event):
    login(STUDENT)
    created = client.post(URL, json={"event_id": event.id, "reason": "  정상 질문  "})

    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "WAITING_INSTRUCTOR"
    assert body["reason"] == "정상 질문"
    assert body["decision"] is None
    assert client.get(f"{URL}/{body['id']}").json() == body


def test_report_shows_instructor_decision(client, login, event, db):
    login(STUDENT)
    report_id = client.post(URL, json={"event_id": event.id, "reason": "사유"}).json()["id"]
    db.add(
        GuardrailDecision(
            report_id=report_id,
            decided_by=INSTRUCTOR,
            decision="KEEP_BLOCK",
            reason="지시 변경 시도",
        )
    )
    db.commit()

    decision = client.get(f"{URL}/{report_id}").json()["decision"]
    assert decision["decision"] == "KEEP_BLOCK"
    assert (decision["answer_status"], decision["answer"]) == (None, None)
    assert decision["reason"] == "지시 변경 시도"


def test_same_event_is_reported_once(client, login, event, db):
    login(STUDENT)
    payload = {"event_id": event.id, "reason": "사유"}
    assert client.post(URL, json=payload).status_code == 201
    duplicate = client.post(URL, json=payload)
    assert_error(duplicate, HarnessErrorCode.HARNESS_ALREADY_REPORTED)
    assert db.scalar(select(func.count()).select_from(BlockReport)) == 1


def test_other_students_cannot_report_or_read(client, login, event):
    login(STUDENT)
    report_id = client.post(URL, json={"event_id": event.id, "reason": "사유"}).json()["id"]

    login(OTHER_STUDENT)
    created = client.post(URL, json={"event_id": event.id, "reason": "사유"})
    assert_error(created, HarnessErrorCode.HARNESS_EVENT_FORBIDDEN)
    found = client.get(f"{URL}/{report_id}")
    assert_error(found, HarnessErrorCode.HARNESS_REPORT_FORBIDDEN)


@pytest.mark.parametrize("role", ["INSTRUCTOR", "ADMIN"])
def test_only_students_can_report(client, login, event, role):
    login(STUDENT, role)
    assert client.post(URL, json={"event_id": event.id, "reason": "사유"}).status_code == 403


def test_login_is_required(client, event):
    assert client.post(URL, json={"event_id": event.id, "reason": "사유"}).status_code == 401
    assert client.get(f"{URL}/1").status_code == 401


def test_missing_event_and_report(client, login):
    login(STUDENT)
    created = client.post(URL, json={"event_id": 999999, "reason": "사유"})
    assert_error(created, HarnessErrorCode.HARNESS_EVENT_NOT_FOUND)
    found = client.get(f"{URL}/999999")
    assert_error(found, HarnessErrorCode.HARNESS_REPORT_NOT_FOUND)


@pytest.mark.parametrize("reason", ["", "   ", "가" * 1001])
def test_invalid_reason_is_rejected(client, login, event, reason):
    login(STUDENT)
    response = client.post(URL, json={"event_id": event.id, "reason": reason})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "HARNESS_INVALID_REQUEST"
    assert set(body["detail"][0]) == {"type", "loc", "msg"}
