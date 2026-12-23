"""비전 관제 Heartbeat·상태 이벤트·서버 판정·관리자 관제 API 테스트."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domains.exam.errors import ExamErrorCode
from app.domains.yolo.errors import YoloErrorCode
from app.domains.yolo.service import judge
from tests.exam_schema import (
    ADMIN,
    COURSE,
    EXAM,
    MODEL,
    OTHER_STUDENT,
    STUDENT,
    create_exam_tables,
)


def assert_error(response, error) -> None:
    assert response.status_code == error.status_code
    assert response.json() == {"code": error.name, "message": error.message}


def iso(dt: datetime) -> str:
    return dt.isoformat()


@pytest.fixture(autouse=True)
def tables(db: Session, answer_store) -> None:
    create_exam_tables(db)


def start_session(client, login, user_id: int = STUDENT) -> str:
    login(user_id)
    body = {
        "camera_check": {
            "camera_status": "OK",
            "seat_state": "SEATED",
            "model_version": MODEL,
            "checked_at": iso(datetime.now(UTC)),
        }
    }
    res = client.post(f"/api/exams/{EXAM}/sessions", json=body)
    assert res.status_code == 201
    return res.json()["session_id"]


@pytest.fixture
def session_id(client, login) -> str:
    return start_session(client, login)


def heartbeat(client, session_id: str, **overrides):
    now = datetime.now(UTC)
    body = {
        "seat_state": "SEATED",
        "health": "OK",
        "model_version": MODEL,
        "fps": 9.5,
        "confidence": 0.91,
        "last_inference_at": iso(now - timedelta(seconds=1)),
        "sent_at": iso(now),
    } | overrides
    return client.post(f"/api/exam-sessions/{session_id}/yolo-heartbeats", json=body)


def state_event(client, session_id: str, seat_state: str, ago: float, health: str = "OK"):
    now = datetime.now(UTC)
    body = {
        "seat_state": seat_state,
        "health": health,
        "occurred_at": iso(now - timedelta(seconds=ago)),
        "sent_at": iso(now),
    }
    return client.post(f"/api/exam-sessions/{session_id}/yolo-events", json=body)


def events(db: Session, session_id: str) -> list[tuple[str, str]]:
    rows = db.execute(
        text("SELECT seat_state, health FROM vision_events WHERE session_id = :i ORDER BY id"),
        {"i": session_id},
    ).all()
    return [tuple(r) for r in rows]


def live(db: Session, session_id: str):
    return db.execute(
        text(
            "SELECT seat_state, health, fps, confidence, last_inference_at, last_heartbeat_at"
            " FROM vision_live_status WHERE session_id = :i"
        ),
        {"i": session_id},
    ).one()


def age_session(db: Session, session_id: str, seconds: int = 60) -> None:
    """이벤트 발생 시각은 응시 시작과 직전 이벤트 이후로 잘리므로, 과거 이벤트를 보내려면 둘 다 당긴다."""
    params = {"s": seconds, "i": session_id}
    db.execute(
        text("UPDATE exam_sessions SET started_at = started_at - make_interval(secs => :s) WHERE id = :i"), params
    )
    db.execute(
        text("UPDATE vision_events SET occurred_at = occurred_at - make_interval(secs => :s) WHERE session_id = :i"),
        params,
    )
    db.commit()


def board(client, login) -> dict:
    login(ADMIN, "ADMIN")
    res = client.get("/api/admin/yolo/sessions")
    assert res.status_code == 200
    return res.json()


def test_heartbeat_updates_live_status_and_adds_event_only_on_change(client, db, session_id) -> None:
    assert heartbeat(client, session_id).status_code == 204
    row = live(db, session_id)
    assert (row.seat_state, row.health, float(row.fps), float(row.confidence)) == ("SEATED", "OK", 9.5, 0.91)
    assert events(db, session_id) == [("SEATED", "OK")]

    assert heartbeat(client, session_id, seat_state="AWAY").status_code == 204
    assert heartbeat(client, session_id, seat_state="AWAY").status_code == 204
    assert events(db, session_id) == [("SEATED", "OK"), ("AWAY", "OK")]


def test_device_error_is_stored_as_unknown_not_away(client, db, session_id) -> None:
    heartbeat(client, session_id, seat_state="AWAY", health="CAMERA_ERROR")
    assert (live(db, session_id).seat_state, live(db, session_id).health) == ("UNKNOWN", "CAMERA_ERROR")


def test_client_clock_is_corrected_to_server_clock(client, db, session_id) -> None:
    client_now = datetime.now(UTC) - timedelta(hours=1)  # 응시 PC 시계가 1시간 늦음
    heartbeat(
        client,
        session_id,
        sent_at=iso(client_now),
        last_inference_at=iso(client_now - timedelta(seconds=2)),
    )
    row = live(db, session_id)
    lag = row.last_heartbeat_at - row.last_inference_at
    assert timedelta(seconds=1.5) < lag < timedelta(seconds=3)
    assert row.health == "OK"


def test_stale_inference_is_recorded_as_inference_down(client, db, session_id) -> None:
    now = datetime.now(UTC)
    heartbeat(client, session_id, sent_at=iso(now), last_inference_at=iso(now - timedelta(seconds=20)))
    assert live(db, session_id).health == "INFERENCE_DOWN"
    assert events(db, session_id)[-1] == ("UNKNOWN", "INFERENCE_DOWN")


def test_reconnect_after_gap_records_disconnect_event(client, db, session_id) -> None:
    db.execute(
        text("UPDATE vision_live_status SET last_heartbeat_at = now() - interval '60 seconds' WHERE session_id = :i"),
        {"i": session_id},
    )
    db.commit()

    heartbeat(client, session_id)

    assert events(db, session_id) == [("SEATED", "OK"), ("UNKNOWN", "DISCONNECTED"), ("SEATED", "OK")]


def test_heartbeat_rejects_unknown_model_other_users_and_closed_sessions(client, login, db, session_id) -> None:
    assert_error(heartbeat(client, session_id, model_version="other"), YoloErrorCode.YOLO_UNKNOWN_MODEL_VERSION)

    login(OTHER_STUDENT)
    assert_error(heartbeat(client, session_id), ExamErrorCode.EXAM_SESSION_NOT_FOUND)
    assert_error(state_event(client, session_id, "AWAY", 1), ExamErrorCode.EXAM_SESSION_NOT_FOUND)

    login(STUDENT)
    client.post(f"/api/exam-sessions/{session_id}/submit")
    assert_error(heartbeat(client, session_id), ExamErrorCode.EXAM_SESSION_CLOSED)
    assert_error(state_event(client, session_id, "AWAY", 1), ExamErrorCode.EXAM_SESSION_CLOSED)


def test_heartbeat_rejected_after_expiry(client, db, session_id) -> None:
    db.execute(text("UPDATE exam_sessions SET expires_at = now() - interval '1 second' WHERE id = :i"),
               {"i": session_id})
    db.commit()
    assert_error(heartbeat(client, session_id), ExamErrorCode.EXAM_SESSION_CLOSED)


@pytest.mark.parametrize("role", ["INSTRUCTOR", "ADMIN"])
def test_heartbeat_requires_student(client, login, session_id, role) -> None:
    login(STUDENT, role)
    assert heartbeat(client, session_id).json()["code"] == "AUTH_STUDENT_REQUIRED"


def test_invalid_heartbeat_body(client, session_id) -> None:
    res = heartbeat(client, session_id, confidence=1.5)
    assert res.status_code == 422
    assert res.json()["code"] == "YOLO_INVALID_REQUEST"


def test_away_turns_red_after_ten_seconds(client, login, db, session_id) -> None:
    age_session(db, session_id)
    heartbeat(client, session_id)
    assert state_event(client, session_id, "AWAY", 3).status_code == 204
    item = board(client, login)["courses"][0]["sessions"][0]
    assert (item["display_state"], item["seat_state"]) == ("IN_EXAM", "AWAY")
    assert 2 <= item["away_seconds"] < 10

    login(STUDENT)
    state_event(client, session_id, "SEATED", 2)
    state_event(client, session_id, "AWAY", 1)
    # 자리 비움이 새로 시작되면 다시 센다
    item = board(client, login)["courses"][0]["sessions"][0]
    assert (item["display_state"], item["away_seconds"] < 10) == ("IN_EXAM", True)


def test_away_for_twelve_seconds_is_red(client, login, db, session_id) -> None:
    age_session(db, session_id)
    heartbeat(client, session_id)
    state_event(client, session_id, "AWAY", 12)
    body = board(client, login)
    item = body["courses"][0]["sessions"][0]
    assert item["display_state"] == "AWAY"
    assert item["away_seconds"] >= 10
    assert body["summary"] == {
        "total": 1, "in_exam": 0, "away": 1, "camera_error": 0, "inference_down": 0, "disconnected": 0
    }


def test_board_groups_by_course_and_excludes_closed_sessions(client, login, db, session_id) -> None:
    other = start_session(client, login, OTHER_STUDENT)
    heartbeat(client, other)

    body = board(client, login)
    assert body["thresholds"] == {"disconnect_seconds": 30, "inference_down_seconds": 15, "away_alert_seconds": 10}
    assert [c["course_id"] for c in body["courses"]] == [COURSE]
    items = body["courses"][0]["sessions"]
    assert {i["session_id"] for i in items} == {session_id, other}
    mine = next(i for i in items if i["session_id"] == other)
    assert (mine["student_name"], mine["model_version"], mine["fps"]) == ("이학생", MODEL, 9.5)
    assert mine["display_state"] == "IN_EXAM"

    login(STUDENT)
    client.post(f"/api/exam-sessions/{session_id}/submit")
    items = board(client, login)["courses"][0]["sessions"]
    assert [i["session_id"] for i in items] == [other]


def test_board_judges_disconnect_from_last_heartbeat(client, login, db, session_id) -> None:
    db.execute(
        text("UPDATE vision_live_status SET last_heartbeat_at = now() - interval '31 seconds' WHERE session_id = :i"),
        {"i": session_id},
    )
    db.commit()
    item = board(client, login)["courses"][0]["sessions"][0]
    assert (item["health"], item["display_state"]) == ("DISCONNECTED", "DISCONNECTED")


def test_board_records_disconnect_event_once_without_reconnect(client, login, db, session_id) -> None:
    """브라우저 강제 종료: 다시 접속하지 않아도 관제 조회 때 끊김 이벤트가 한 번만 남는다."""
    heartbeat(client, session_id)
    db.execute(
        text("UPDATE vision_live_status SET last_heartbeat_at = now() - interval '40 seconds' WHERE session_id = :i"),
        {"i": session_id},
    )
    db.commit()
    last_heartbeat_at = live(db, session_id).last_heartbeat_at

    board(client, login)
    board(client, login)

    assert events(db, session_id) == [("SEATED", "OK"), ("UNKNOWN", "DISCONNECTED")]
    occurred_at = db.scalar(
        text("SELECT occurred_at FROM vision_events WHERE session_id = :i ORDER BY id DESC LIMIT 1"),
        {"i": session_id},
    )
    assert occurred_at == last_heartbeat_at + timedelta(seconds=30)
    assert (live(db, session_id).seat_state, live(db, session_id).health) == ("UNKNOWN", "DISCONNECTED")

    # 다시 접속해도 끊김 이벤트를 또 남기지 않는다
    login(STUDENT)
    heartbeat(client, session_id)
    assert events(db, session_id) == [("SEATED", "OK"), ("UNKNOWN", "DISCONNECTED"), ("SEATED", "OK")]


def test_board_counts_states_per_course(client, login, db, session_id) -> None:
    age_session(db, session_id)
    heartbeat(client, session_id)
    state_event(client, session_id, "AWAY", 12)
    other = start_session(client, login, OTHER_STUDENT)
    heartbeat(client, other)

    body = board(client, login)
    course = body["courses"][0]
    assert course["summary"] == {
        "total": 2, "in_exam": 1, "away": 1, "camera_error": 0, "inference_down": 0, "disconnected": 0
    }
    assert body["summary"] == course["summary"]


@pytest.mark.parametrize(
    ("heartbeat_ago", "inference_ago", "seat", "reported", "away_ago", "expected"),
    [
        (29, 14, "SEATED", "OK", None, ("OK", "IN_EXAM")),
        (31, 1, "SEATED", "OK", None, ("DISCONNECTED", "DISCONNECTED")),
        (31, 1, "UNKNOWN", "CAMERA_ERROR", None, ("DISCONNECTED", "DISCONNECTED")),
        (1, 30, "UNKNOWN", "CAMERA_ERROR", None, ("CAMERA_ERROR", "CAMERA_ERROR")),
        (1, 16, "SEATED", "OK", None, ("INFERENCE_DOWN", "INFERENCE_DOWN")),
        (1, 1, "UNKNOWN", "INFERENCE_ERROR", None, ("INFERENCE_ERROR", "INFERENCE_DOWN")),
        (1, 1, "AWAY", "OK", 9, ("OK", "IN_EXAM")),
        (1, 1, "AWAY", "OK", 10, ("OK", "AWAY")),
        (1, 16, "AWAY", "OK", 60, ("INFERENCE_DOWN", "INFERENCE_DOWN")),
    ],
)
def test_judge_thresholds(heartbeat_ago, inference_ago, seat, reported, away_ago, expected) -> None:
    now = datetime.now(UTC)
    _, health, display, _ = judge(
        seat,
        reported,
        now - timedelta(seconds=heartbeat_ago),
        now - timedelta(seconds=inference_ago),
        now - timedelta(seconds=away_ago) if away_ago is not None else None,
        now,
    )
    assert (health, display) == expected


def test_event_time_is_not_before_session_start(client, db, session_id) -> None:
    state_event(client, session_id, "AWAY", 3600)
    occurred, started = db.execute(
        text(
            "SELECT e.occurred_at, s.started_at FROM vision_events e JOIN exam_sessions s ON s.id = e.session_id"
            " WHERE e.session_id = :i AND e.seat_state = 'AWAY'"
        ),
        {"i": session_id},
    ).one()
    assert occurred == started


def test_late_event_does_not_go_before_previous_event(client, login, db, session_id) -> None:
    age_session(db, session_id)
    state_event(client, session_id, "AWAY", 5)
    state_event(client, session_id, "SEATED", 20)  # 늦게 도착한 이전 시각
    times = db.execute(
        text("SELECT occurred_at FROM vision_events WHERE session_id = :i ORDER BY id"), {"i": session_id}
    ).scalars().all()
    assert times == sorted(times)


def test_events_include_history_of_closed_sessions(client, login, session_id) -> None:
    heartbeat(client, session_id, seat_state="AWAY")
    client.post(f"/api/exam-sessions/{session_id}/submit")

    login(ADMIN, "ADMIN")
    res = client.get("/api/admin/yolo/events", params={"session_id": session_id})
    assert res.status_code == 200
    items = res.json()["events"]
    # 최근 순. 제출하면 종료 사유(health = SUBMITTED) 이벤트가 맨 위에 남는다
    assert [(e["seat_state"], e["health"], e["session_status"]) for e in items] == [
        ("UNKNOWN", "SUBMITTED", "SUBMITTED"),
        ("AWAY", "OK", "SUBMITTED"),
        ("SEATED", "OK", "SUBMITTED"),
    ]
    assert items[0]["student_name"] == "김학생"


@pytest.mark.parametrize(
    ("role", "code"), [("INSTRUCTOR", "AUTH_ADMIN_REQUIRED"), ("STUDENT", "AUTH_ADMIN_REQUIRED")]
)
def test_yolo_admin_apis_reject_non_admin(client, login, role, code) -> None:
    login(STUDENT, role)
    for path in ("/api/admin/yolo/sessions", "/api/admin/yolo/events"):
        res = client.get(path)
        assert (res.status_code, res.json()["code"]) == (403, code)


def test_camera_error_report_shows_camera_error(client, login, session_id) -> None:
    heartbeat(client, session_id, seat_state="UNKNOWN", health="CAMERA_ERROR")
    item = board(client, login)["courses"][0]["sessions"][0]
    assert (item["display_state"], item["health"]) == ("CAMERA_ERROR", "CAMERA_ERROR")


def test_events_limit_allows_up_to_1000(client, login) -> None:
    login(ADMIN, "ADMIN")
    assert client.get("/api/admin/yolo/events", params={"limit": 1000}).status_code == 200
    assert client.get("/api/admin/yolo/events", params={"limit": 1001}).status_code == 422
