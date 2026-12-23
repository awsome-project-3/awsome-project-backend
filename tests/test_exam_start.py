"""모의시험 응시 시작 API 테스트. 테이블은 tests/exam_schema.py가 테스트 트랜잭션 안에서 만든다."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domains.exam.errors import ExamErrorCode
from tests.exam_schema import (
    DRAFT_EXAM,
    EXAM,
    MODEL,
    MODEL_ID,
    NOT_ENROLLED,
    OTHER_STUDENT,
    STUDENT,
    create_exam_tables,
)


def assert_error(response, error: ExamErrorCode) -> None:
    assert response.status_code == error.status_code
    assert response.json() == {"code": error.name, "message": error.message}


@pytest.fixture(autouse=True)
def tables(db: Session, answer_store) -> None:
    create_exam_tables(db)


def camera_check(**overrides) -> dict:
    check = {
        "camera_status": "OK",
        "seat_state": "SEATED",
        "model_version": MODEL,
        "checked_at": datetime.now(UTC).isoformat(),
    }
    return {"camera_check": check | overrides}


def start(client, exam_id: int = EXAM, body: dict | None = None):
    return client.post(f"/api/exams/{exam_id}/sessions", json=camera_check() if body is None else body)


def _session_count(db: Session) -> int:
    return db.execute(text("SELECT count(*) FROM exam_sessions")).scalar_one()


def test_start_creates_session_and_initial_yolo_status(client, login, db) -> None:
    login(STUDENT)
    res = start(client)

    assert res.status_code == 201
    body = res.json()
    assert body["exam_id"] == EXAM
    assert body["status"] == "IN_PROGRESS"
    assert body["time_limit_min"] == 130
    started = datetime.fromisoformat(body["started_at"])
    assert datetime.fromisoformat(body["expires_at"]) - started == timedelta(minutes=130)

    row = db.execute(
        text("SELECT exam_id, user_id, status FROM exam_sessions WHERE id = :i"), {"i": body["session_id"]}
    ).one()
    assert tuple(row) == (EXAM, STUDENT, "IN_PROGRESS")
    live = db.execute(
        text("SELECT model_version_id, seat_state, health, last_heartbeat_at IS NOT NULL FROM vision_live_status"
             " WHERE session_id = :i"),
        {"i": body["session_id"]},
    ).one()
    assert tuple(live) == (MODEL_ID, "SEATED", "OK", True)
    events = db.execute(
        text("SELECT seat_state, health FROM vision_events WHERE session_id = :i"), {"i": body["session_id"]}
    ).all()
    assert [tuple(e) for e in events] == [("SEATED", "OK")]


@pytest.mark.parametrize(
    "overrides",
    [
        {"camera_status": "OFF"},
        {"camera_status": "PERMISSION_DENIED"},
        {"camera_status": "ERROR"},
        {"seat_state": "UNKNOWN"},
    ],
)
def test_start_rejected_when_camera_not_ready(client, login, db, overrides) -> None:
    login(STUDENT)
    assert_error(start(client, body=camera_check(**overrides)), ExamErrorCode.EXAM_CAMERA_REQUIRED)
    assert _session_count(db) == 0


def test_start_rejected_without_camera_check(client, login, db) -> None:
    login(STUDENT)
    res = start(client, body={})
    assert res.status_code == 422
    assert res.json()["code"] == ExamErrorCode.EXAM_INVALID_REQUEST.name
    assert _session_count(db) == 0


@pytest.mark.parametrize("offset", [timedelta(seconds=-31), timedelta(seconds=6)])
def test_start_rejected_when_camera_check_stale_or_future(client, login, db, offset) -> None:
    login(STUDENT)
    checked_at = (datetime.now(UTC) + offset).isoformat()
    assert_error(start(client, body=camera_check(checked_at=checked_at)), ExamErrorCode.EXAM_CAMERA_CHECK_EXPIRED)
    assert _session_count(db) == 0


def test_start_rejected_with_unknown_model_version(client, login, db) -> None:
    login(STUDENT)
    assert_error(start(client, body=camera_check(model_version="unknown")), ExamErrorCode.EXAM_UNKNOWN_MODEL_VERSION)
    assert _session_count(db) == 0


@pytest.mark.parametrize("exam_id", [DRAFT_EXAM, 999])
def test_start_rejected_for_missing_or_unpublished_exam(client, login, exam_id) -> None:
    login(STUDENT)
    assert_error(start(client, exam_id), ExamErrorCode.EXAM_NOT_FOUND)


def test_start_rejected_when_not_enrolled(client, login) -> None:
    login(NOT_ENROLLED)
    assert_error(start(client), ExamErrorCode.EXAM_NOT_ENROLLED)


def test_start_rejected_until_course_completed(client, login, db) -> None:
    db.execute(text(f"UPDATE enrollments SET status = 'IN_PROGRESS' WHERE user_id = {STUDENT}"))
    login(STUDENT)
    assert_error(start(client), ExamErrorCode.EXAM_COURSE_NOT_COMPLETED)
    assert _session_count(db) == 0
    assert [e["course_completed"] for e in client.get("/api/exams").json()["exams"]] == [False]

    db.execute(text(f"UPDATE enrollments SET status = 'COMPLETED' WHERE user_id = {STUDENT}"))
    assert client.get("/api/exams").json()["exams"][0]["course_completed"] is True
    assert start(client).status_code == 201


def test_second_start_rejected_while_in_progress(client, login, db) -> None:
    login(STUDENT)
    assert start(client).status_code == 201
    assert_error(start(client), ExamErrorCode.EXAM_SESSION_IN_PROGRESS)
    assert _session_count(db) == 1

    # 다른 학생은 같은 시험을 시작할 수 있다
    login(OTHER_STUDENT)
    assert start(client).status_code == 201


@pytest.mark.parametrize("role", ["INSTRUCTOR", "ADMIN"])
def test_start_requires_student(client, login, role) -> None:
    login(STUDENT, role)
    res = start(client)
    assert res.status_code == 403
    assert res.json()["code"] == "AUTH_STUDENT_REQUIRED"
