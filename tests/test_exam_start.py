"""모의시험 응시 시작 API 테스트. 다른 도메인의 강의·수강·비전 테이블은 테스트 트랜잭션 안에서 만든다."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domains.exam.errors import ExamErrorCode

STUDENT, OTHER_STUDENT, NOT_ENROLLED = 10, 11, 12
COURSE = 1
EXAM, DRAFT_EXAM = 100, 101
MODEL = "yolo-int8-v1"


def assert_error(response, error: ExamErrorCode) -> None:
    assert response.status_code == error.status_code
    assert response.json() == {"code": error.name, "message": error.message}


@pytest.fixture(autouse=True)
def tables(db: Session) -> None:
    for ddl in (
        "CREATE TABLE enrollments (user_id BIGINT, course_id BIGINT, PRIMARY KEY (user_id, course_id))",
        (
            "CREATE TABLE exams (id BIGINT PRIMARY KEY, course_id BIGINT NOT NULL, time_limit_min INT NOT NULL,"
            " status VARCHAR(20) NOT NULL DEFAULT 'DRAFT')"
        ),
        (
            "CREATE TABLE exam_sessions (id VARCHAR(36) PRIMARY KEY, exam_id BIGINT NOT NULL, user_id BIGINT NOT NULL,"
            " status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS', started_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
            " expires_at TIMESTAMPTZ NOT NULL)"
        ),
        (
            "CREATE UNIQUE INDEX uq_exam_sessions_in_progress ON exam_sessions (exam_id, user_id)"
            " WHERE status = 'IN_PROGRESS'"
        ),
        "CREATE TABLE vision_model_versions (id BIGINT PRIMARY KEY, name VARCHAR(100) NOT NULL)",
        (
            "CREATE TABLE vision_live_status (session_id VARCHAR(36) PRIMARY KEY, model_version_id BIGINT NULL,"
            " seat_state VARCHAR(20) NOT NULL, health VARCHAR(30) NOT NULL, last_inference_at TIMESTAMPTZ NULL,"
            " last_heartbeat_at TIMESTAMPTZ NULL)"
        ),
        (
            "CREATE TABLE vision_events (id BIGSERIAL PRIMARY KEY, session_id VARCHAR(36) NOT NULL,"
            " seat_state VARCHAR(20) NOT NULL, health VARCHAR(30) NOT NULL, occurred_at TIMESTAMPTZ NOT NULL)"
        ),
        f"INSERT INTO enrollments VALUES ({STUDENT}, {COURSE}), ({OTHER_STUDENT}, {COURSE})",
        f"INSERT INTO exams VALUES ({EXAM}, {COURSE}, 130, 'PUBLISHED'), ({DRAFT_EXAM}, {COURSE}, 130, 'DRAFT')",
        f"INSERT INTO vision_model_versions VALUES (7, '{MODEL}')",
    ):
        db.execute(text(ddl))
    db.commit()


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


def test_start_creates_session_and_initial_vision_status(client, login, db) -> None:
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
    assert tuple(live) == (7, "SEATED", "OK", True)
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
