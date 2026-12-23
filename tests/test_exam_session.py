"""모의시험 응시 중 문제 조회·답안 저장·제출·채점·시간 종료·결과 조회 API 테스트."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domains.exam.errors import ExamErrorCode
from app.domains.exam.service import _passed, _score
from tests.exam_schema import (
    EXAM,
    MODEL,
    OTHER_STUDENT,
    STUDENT,
    create_exam_tables,
    option_id,
    question_id,
)


def assert_error(response, error: ExamErrorCode) -> None:
    assert response.status_code == error.status_code
    assert response.json() == {"code": error.name, "message": error.message}


@pytest.fixture(autouse=True)
def tables(db: Session, answer_store) -> None:
    create_exam_tables(db)


@pytest.fixture
def session_id(client, login) -> str:
    login(STUDENT)
    body = {
        "camera_check": {
            "camera_status": "OK",
            "seat_state": "SEATED",
            "model_version": MODEL,
            "checked_at": datetime.now(UTC).isoformat(),
        }
    }
    res = client.post(f"/api/exams/{EXAM}/sessions", json=body)
    assert res.status_code == 201
    return res.json()["session_id"]


def answer(client, session_id: str, no: int, labels: str):
    return client.patch(
        f"/api/exam-sessions/{session_id}/answers",
        json={"question_id": question_id(no), "option_ids": [option_id(no, label) for label in labels]},
    )


def _events(db: Session, session_id: str) -> list[tuple[str, str]]:
    rows = db.execute(
        text("SELECT seat_state, health FROM vision_events WHERE session_id = :i ORDER BY id"), {"i": session_id}
    ).all()
    return [tuple(r) for r in rows]


def expire(db: Session, session_id: str) -> None:
    db.execute(
        text("UPDATE exam_sessions SET expires_at = now() - interval '1 second' WHERE id = :i"), {"i": session_id}
    )
    db.commit()


def test_detail_hides_answers_and_reports_select_count(client, session_id) -> None:
    res = client.get(f"/api/exam-sessions/{session_id}")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "IN_PROGRESS"
    assert body["exam_title"] == "모의시험 1회"
    assert 0 < body["remaining_seconds"] <= 130 * 60
    assert [q["question_no"] for q in body["questions"]] == [1, 2, 3, 4]
    assert [q["select_count"] for q in body["questions"]] == [1, 1, 2, 1]
    first = body["questions"][0]
    assert set(first) == {"question_id", "question_no", "stem", "select_count", "options"}
    assert set(first["options"][0]) == {"option_id", "label", "body"}
    assert body["answers"] == []


def test_answers_are_saved_overwritten_cleared_and_restored(client, session_id) -> None:
    assert answer(client, session_id, 1, "B").json()["answered_count"] == 1
    assert answer(client, session_id, 1, "A").status_code == 200
    res = answer(client, session_id, 3, "CA")
    assert res.json() == {
        "question_id": question_id(3),
        "option_ids": [option_id(3, "A"), option_id(3, "C")],
        "answered_count": 2,
    }
    assert answer(client, session_id, 3, "").json()["answered_count"] == 1

    saved = client.get(f"/api/exam-sessions/{session_id}").json()["answers"]
    assert saved == [{"question_id": question_id(1), "option_ids": [option_id(1, "A")]}]


@pytest.mark.parametrize(
    "payload",
    [
        {"question_id": 9999, "option_ids": [11]},  # 시험에 없는 문항
        {"question_id": 1001, "option_ids": [21]},  # 다른 문항의 선택지
        {"question_id": 1001, "option_ids": [11, 12]},  # 단일 선택에 2개
        {"question_id": 1003, "option_ids": [31, 32, 33]},  # 2개 선택에 3개
        {"question_id": 1003, "option_ids": [31, 31]},  # 중복
    ],
)
def test_invalid_answer_rejected(client, session_id, payload) -> None:
    res = client.patch(f"/api/exam-sessions/{session_id}/answers", json=payload)
    assert_error(res, ExamErrorCode.EXAM_INVALID_ANSWER)


def test_other_students_session_is_not_found(client, login, session_id) -> None:
    login(OTHER_STUDENT)
    assert_error(client.get(f"/api/exam-sessions/{session_id}"), ExamErrorCode.EXAM_SESSION_NOT_FOUND)
    assert_error(answer(client, session_id, 1, "A"), ExamErrorCode.EXAM_SESSION_NOT_FOUND)
    assert_error(client.post(f"/api/exam-sessions/{session_id}/submit"), ExamErrorCode.EXAM_SESSION_NOT_FOUND)
    assert_error(client.get(f"/api/exam-sessions/{session_id}/result"), ExamErrorCode.EXAM_SESSION_NOT_FOUND)


def test_submit_grades_scored_questions_and_closes_session(client, db, answer_store, session_id) -> None:
    answer(client, session_id, 1, "A")  # 정답
    answer(client, session_id, 2, "A")  # 오답
    answer(client, session_id, 3, "AC")  # 복수 선택 정답
    answer(client, session_id, 4, "D")  # 비채점 문항 정답

    res = client.post(f"/api/exam-sessions/{session_id}/submit")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "SUBMITTED"
    assert (body["correct_count"], body["scored_count"], body["score"]) == (2, 3, 67)
    assert body["passed"] is False
    assert body["pass_score"] == 72

    rows = db.execute(
        text("SELECT question_id, option_id FROM exam_answers WHERE session_id = :i ORDER BY 1, 2"),
        {"i": session_id},
    ).all()
    assert [tuple(r) for r in rows] == [
        # 선택지마다 1행. 복수 선택 문항은 고른 수만큼 행이 생긴다
        (question_id(1), option_id(1, "A")),
        (question_id(2), option_id(2, "A")),
        (question_id(3), option_id(3, "A")),
        (question_id(3), option_id(3, "C")),
        (question_id(4), option_id(4, "D")),
    ]
    session = db.execute(
        text("SELECT status, score, correct_count, ended_at IS NOT NULL FROM exam_sessions WHERE id = :i"),
        {"i": session_id},
    ).one()
    assert tuple(session) == ("SUBMITTED", 67, 2, True)
    # 관제 화면에서 빠지고 이력에는 시작 이벤트 뒤에 제출 완료 이벤트가 남는다
    assert db.execute(text("SELECT count(*) FROM vision_live_status")).scalar_one() == 0
    assert _events(db, session_id) == [("SEATED", "OK"), ("UNKNOWN", "SUBMITTED")]
    assert answer_store.load(session_id) == {}


def test_partial_multi_select_and_unanswered_are_wrong(client, db, session_id) -> None:
    answer(client, session_id, 3, "A")

    body = client.post(f"/api/exam-sessions/{session_id}/submit").json()

    assert (body["correct_count"], body["score"]) == (0, 0)
    rows = db.execute(
        text("SELECT question_id, option_id FROM exam_answers WHERE session_id = :i ORDER BY 1, 2"),
        {"i": session_id},
    ).all()
    assert [tuple(r) for r in rows] == [
        # 미응답 문항은 행을 남기지 않는다
        (question_id(3), option_id(3, "A")),
    ]


def test_closed_session_rejects_answers_and_resubmit_returns_same_result(client, db, session_id) -> None:
    first = client.post(f"/api/exam-sessions/{session_id}/submit").json()

    assert_error(answer(client, session_id, 1, "A"), ExamErrorCode.EXAM_SESSION_CLOSED)
    assert client.post(f"/api/exam-sessions/{session_id}/submit").json() == first
    # 다시 제출해도 종료 이벤트는 한 번만 남는다
    assert _events(db, session_id) == [("SEATED", "OK"), ("UNKNOWN", "SUBMITTED")]
    detail = client.get(f"/api/exam-sessions/{session_id}").json()
    assert (detail["status"], detail["questions"], detail["remaining_seconds"]) == ("SUBMITTED", [], 0)


def test_result_shows_answers_after_close_only(client, session_id) -> None:
    assert_error(client.get(f"/api/exam-sessions/{session_id}/result"), ExamErrorCode.EXAM_RESULT_NOT_READY)
    answer(client, session_id, 3, "AC")
    client.post(f"/api/exam-sessions/{session_id}/submit")

    res = client.get(f"/api/exam-sessions/{session_id}/result")

    assert res.status_code == 200
    body = res.json()
    assert body["exam_title"] == "모의시험 1회"
    q3 = body["questions"][2]
    assert q3["is_correct"] is True
    assert q3["selected_option_ids"] == [option_id(3, "A"), option_id(3, "C")]
    assert [o["label"] for o in q3["options"] if o["is_correct"]] == ["A", "C"]
    # 해설은 선택지 단위. 정답 선택지에만 있다
    assert {o["label"]: o["explanation"] for o in q3["options"]} == {
        "A": "해설 3-A", "B": None, "C": "해설 3-C", "D": None, "E": None
    }
    assert body["questions"][3]["is_scored"] is False


def test_expired_session_is_timed_out_and_graded_on_access(client, db, session_id) -> None:
    answer(client, session_id, 1, "A")
    # 시작 이벤트가 만료 시각보다 앞서도록 과거로 옮긴다(실제 응시처럼)
    db.execute(
        text("UPDATE vision_events SET occurred_at = occurred_at - interval '10 minutes' WHERE session_id = :i"),
        {"i": session_id},
    )
    expire(db, session_id)

    detail = client.get(f"/api/exam-sessions/{session_id}")

    assert detail.json()["status"] == "TIMED_OUT"
    assert detail.json()["questions"] == []
    result = client.get(f"/api/exam-sessions/{session_id}/result").json()
    assert (result["status"], result["correct_count"]) == ("TIMED_OUT", 1)
    # 시간 종료 이벤트는 접근 시각이 아니라 실제 종료 시각(expires_at)으로 남는다
    assert _events(db, session_id) == [("SEATED", "OK"), ("UNKNOWN", "TIMED_OUT")]
    end_at, expires_at = db.execute(
        text(
            "SELECT e.occurred_at, s.expires_at FROM vision_events e JOIN exam_sessions s ON s.id = e.session_id"
            " WHERE e.session_id = :i ORDER BY e.id DESC LIMIT 1"
        ),
        {"i": session_id},
    ).one()
    assert end_at == expires_at


def test_answer_after_expiry_rejected_and_submit_after_expiry_is_timed_out(client, db, session_id) -> None:
    expire(db, session_id)
    assert_error(answer(client, session_id, 1, "A"), ExamErrorCode.EXAM_SESSION_CLOSED)
    assert client.post(f"/api/exam-sessions/{session_id}/submit").json()["status"] == "TIMED_OUT"


def test_new_start_closes_expired_session_first(client, db, session_id) -> None:
    expire(db, session_id)
    body = {
        "camera_check": {
            "camera_status": "OK",
            "seat_state": "SEATED",
            "model_version": MODEL,
            "checked_at": datetime.now(UTC).isoformat(),
        }
    }
    assert client.post(f"/api/exams/{EXAM}/sessions", json=body).status_code == 201
    old = db.execute(text("SELECT status FROM exam_sessions WHERE id = :i"), {"i": session_id}).scalar_one()
    assert old == "TIMED_OUT"


def test_exam_list_shows_enrolled_published_exams_with_progress(client, session_id) -> None:
    exams = client.get("/api/exams").json()["exams"]
    assert [e["exam_id"] for e in exams] == [EXAM]  # 검수 중(DRAFT) 시험과 미수강 강의 시험 제외
    assert exams[0]["in_progress_session_id"] == session_id
    assert exams[0]["last_result"] is None
    assert exams[0]["best_score"] is None  # 진행 중 세션은 최고 점수에 넣지 않는다

    client.post(f"/api/exam-sessions/{session_id}/submit")
    exam = client.get("/api/exams").json()["exams"][0]
    assert exam["in_progress_session_id"] is None
    assert exam["last_result"]["session_id"] == session_id
    assert exam["last_result"]["status"] == "SUBMITTED"
    assert exam["best_score"] == 0


def test_exam_list_best_score_is_max_of_closed_sessions(client, db, session_id) -> None:
    answer(client, session_id, 1, "A")  # 채점 3문항 중 1개 정답 = 33점
    client.post(f"/api/exam-sessions/{session_id}/submit")
    # 재응시 후 더 낮은 점수로 끝나도 최고 점수는 유지된다
    db.execute(
        text(
            "INSERT INTO exam_sessions (id, exam_id, user_id, status, started_at, expires_at, ended_at, score,"
            " correct_count) SELECT gen_random_uuid()::text, exam_id, user_id, 'SUBMITTED',"
            " started_at + interval '1 hour', expires_at + interval '1 hour', started_at + interval '61 minutes', 0, 0"
            " FROM exam_sessions WHERE id = :i"
        ),
        {"i": session_id},
    )
    db.commit()

    exam = client.get("/api/exams").json()["exams"][0]
    assert (exam["last_result"]["score"], exam["best_score"]) == (0, 33)


@pytest.mark.parametrize("role", ["INSTRUCTOR", "ADMIN"])
def test_exam_session_apis_require_student(client, login, session_id, role) -> None:
    login(STUDENT, role)
    assert client.get(f"/api/exam-sessions/{session_id}").json()["code"] == "AUTH_STUDENT_REQUIRED"
    assert client.get("/api/exams").status_code == 403


def test_answer_store_unavailable_without_redis_url(client, login, monkeypatch) -> None:
    from app.domains.exam.answer_store import get_answer_store
    from app.main import app

    app.dependency_overrides.pop(get_answer_store)
    monkeypatch.delenv("EXAM_REDIS_URL", raising=False)
    login(STUDENT)
    assert_error(client.get("/api/exams"), ExamErrorCode.EXAM_ANSWER_STORE_UNAVAILABLE)


@pytest.mark.parametrize(
    ("correct", "scored", "score", "passed"),
    [(36, 50, 72, True), (35, 50, 70, False), (2, 3, 67, False), (50, 50, 100, True), (0, 0, 0, False)],
)
def test_score_and_pass_rule(correct, scored, score, passed) -> None:
    assert _score(correct, scored) == score
    assert _passed(correct, scored) is passed


def test_expired_session_closed_is_not_double_graded(client, db, session_id) -> None:
    answer(client, session_id, 3, "AC")
    expire(db, session_id)
    client.get(f"/api/exam-sessions/{session_id}")
    client.post(f"/api/exam-sessions/{session_id}/submit")
    count = db.execute(text("SELECT count(*) FROM exam_answers WHERE session_id = :i"), {"i": session_id})
    assert count.scalar_one() == 2
