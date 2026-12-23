"""AI가 질문하기 API와 문제 등록 테스트."""

import json

import pytest
from sqlalchemy import func, select, text

from app.domains.practice.errors import PracticeErrorCode
from app.domains.practice.models import AiQuestion, PracticeAnswer, PracticeSet
from app.domains.practice.seed import QUESTIONS, seed_questions

URL = "/api/practice-sets"
STUDENT, OTHER_STUDENT = 1, 2
DATA = json.loads(QUESTIONS.read_text(encoding="utf-8"))
# 단원 ID는 단원 번호 + 10. 1단원만 완료
DONE, NOT_DONE = 11, 12


def assert_error(response, error: PracticeErrorCode) -> None:
    assert response.status_code == error.status_code
    assert (response.json()["code"], response.json()["message"]) == (error.name, error.message)


@pytest.fixture(autouse=True)
def materials(db):
    for ddl in (
        "CREATE TABLE exam_sessions (user_id BIGINT, status VARCHAR(20), expires_at TIMESTAMPTZ)",
        "CREATE TABLE courses (id BIGINT, code VARCHAR(30))",
        "CREATE TABLE chapters (id BIGINT, course_id BIGINT, chapter_no INT, title TEXT)",
        "CREATE TABLE sections (id BIGINT, chapter_id BIGINT, sort_order INT, title TEXT)",
        "CREATE TABLE chapter_progress (user_id BIGINT, chapter_id BIGINT, status VARCHAR(20))",
        "INSERT INTO courses VALUES (1, 'AWS-SAA')",
        "INSERT INTO chapters SELECT n + 10, 1, n, '단원 ' || n FROM generate_series(1, 4) n",
        f"INSERT INTO chapter_progress VALUES ({STUDENT}, {DONE}, 'COMPLETED'),"
        f" ({OTHER_STUDENT}, {DONE}, 'COMPLETED'), ({STUDENT}, {NOT_DONE}, 'IN_PROGRESS')",
    ):
        db.execute(text(ddl))
    # 문제의 근거로 쓰는 문서와 소제목만 준비
    used = {
        (q["chapter"], s["document"], s["heading"]) for q in DATA["questions"] for s in q["sources"]
    }
    for number, document in enumerate(sorted({(chapter, title) for chapter, title, _ in used}), 1):
        chapter, title = document
        params = {"id": number, "chapter": chapter + 10, "order": int(title[2]), "title": title}
        for sql in (
            "INSERT INTO sections VALUES (:id, :chapter, :order, :title)",
            "INSERT INTO documents (id, chapter_id, section_id, created_by, title, source_type)"
            " VALUES (:id, :chapter, :id, 1, :title, 'HTML')",
            "INSERT INTO document_versions (id, document_id, version_no, s3_key, file_name, file_size,"
            " checksum, status, current_stage, is_active)"
            " VALUES (:id, :id, 1, :title, 'f', 1, repeat('0', 64), 'SEARCHABLE', 'EMBED', true)",
        ):
            db.execute(text(sql), {k: v for k, v in params.items() if f":{k}" in sql})
        for chunk_no, heading in enumerate(sorted(h for c, t, h in used if t == title), 1):
            db.execute(
                text(
                    "INSERT INTO document_chunks (id, document_version_id, chunk_no, heading, content,"
                    " token_count) VALUES (:id, :version, :no, :heading, '본문', 1)"
                ),
                {"id": number * 10 + chunk_no, "version": number, "no": chunk_no, "heading": heading},
            )
    seed_questions(db)


@pytest.fixture
def start(client, login):
    def _start(user_id: int = STUDENT, chapter_id: int = DONE):
        login(user_id)
        return client.post(URL, json={"chapter_id": chapter_id})

    return _start


def answer(client, practice_set: dict, index: int, *, correct: bool):
    """문제의 정답 또는 첫 번째 오답 제출."""
    question = practice_set["questions"][index]
    right = DATA["questions"][index]["answer"]
    label = right if correct else next(n for n in range(1, 5) if n != right)
    option = next(o for o in question["options"] if o["label"] == label)
    return client.post(
        f"{URL}/{practice_set['id']}/answers",
        json={"question_id": question["id"], "option_id": option["id"]},
    )


def test_every_chapter_has_three_valid_questions(db):
    counts = db.execute(
        select(AiQuestion.chapter_id, func.count()).group_by(AiQuestion.chapter_id)
    ).all()
    assert sorted(tuple(row) for row in counts) == [(11, 3), (12, 3), (13, 3), (14, 3)]
    for question in db.scalars(select(AiQuestion)):
        assert [o.label for o in question.options] == [1, 2, 3, 4]
        assert sum(o.is_correct for o in question.options) == 1
        assert all(o.explanation for o in question.options) and question.sources
    # 다시 실행해도 늘어나지 않음
    assert seed_questions(db) == 0


def test_answers_are_hidden_until_submitted(client, start):
    response = start()
    assert response.status_code == 201
    body = response.json()
    assert (body["total"], body["answered_count"], body["correct_count"]) == (3, 0, 0)
    assert all(q["answer"] is None for q in body["questions"])
    assert "correct" not in json.dumps(body["questions"])
    assert "explanation" not in json.dumps(body["questions"])

    body = answer(client, body, 0, correct=False).json()
    assert body["questions"][0]["answer"]["is_correct"] is False
    assert body["questions"][1]["answer"] is None


def test_solving_updates_score_and_shows_explanation(client, start, db):
    practice_set = start().json()
    submitted = answer(client, practice_set, 0, correct=True)
    assert submitted.status_code == 201
    body = submitted.json()
    assert (body["answered_count"], body["correct_count"], body["finished_at"]) == (1, 1, None)
    question, result = body["questions"][0], body["questions"][0]["answer"]
    assert result["is_correct"] and result["correct_option_id"] == result["selected_option_id"]
    assert [e["option_id"] for e in result["explanations"]] == [o["id"] for o in question["options"]]
    assert [(s["section_no"], s["heading"]) for s in result["sources"]] == [
        ("1.1", "서비스에 권한 주기"),
        ("1.1", "3. 역할과 임시 자격 증명"),
    ]

    answer(client, practice_set, 1, correct=False)
    body = answer(client, practice_set, 2, correct=True).json()
    assert (body["answered_count"], body["correct_count"]) == (3, 2)
    assert body["finished_at"]
    assert client.get(f"{URL}/{body['id']}").json() == body
    saved = db.scalars(select(PracticeAnswer).order_by(PracticeAnswer.id)).all()
    assert [a.is_correct for a in saved] == [True, False, True]
    assert {a.question_revision_no for a in saved} == {1}


def test_unfinished_set_is_resumed_and_finished_set_starts_over(client, start):
    first = start().json()
    answer(client, first, 0, correct=True)
    resumed = start().json()
    assert (resumed["id"], resumed["answered_count"]) == (first["id"], 1)
    for index in (1, 2):
        answer(client, first, index, correct=True)
    again = start().json()
    assert again["id"] != first["id"] and again["answered_count"] == 0


def test_latest_sets_show_last_result_and_unfinished_set(client, login, start):
    for correct in (False, True):
        practice_set = start().json()
        for index in range(3):
            answer(client, practice_set, index, correct=correct)
    unfinished = start().json()
    latest = client.get(URL).json()
    assert [(s["id"], s["correct_count"], s["finished_at"] is None) for s in latest] == [
        (practice_set["id"], 3, False),
        (unfinished["id"], 0, True),
    ]
    login(OTHER_STUDENT)
    assert client.get(URL).json() == []


def test_question_cannot_be_answered_twice(client, start, db):
    practice_set = start().json()
    answer(client, practice_set, 0, correct=False)
    again = answer(client, practice_set, 0, correct=True)
    assert_error(again, PracticeErrorCode.PRACTICE_ALREADY_ANSWERED)
    assert client.get(f"{URL}/{practice_set['id']}").json()["correct_count"] == 0
    assert db.scalar(select(func.count()).select_from(PracticeAnswer)) == 1


def test_disabled_question_stays_only_if_already_answered(client, start, db):
    practice_set = start().json()
    answer(client, practice_set, 0, correct=True)
    first = db.get(AiQuestion, practice_set["questions"][0]["id"])
    first.status = "DISABLED"
    db.commit()
    assert len(client.get(f"{URL}/{practice_set['id']}").json()["questions"]) == 3
    assert len(start(OTHER_STUDENT).json()["questions"]) == 2


def test_only_completed_chapter_is_allowed(client, start, db):
    for chapter_id in (NOT_DONE, 999):
        rejected = start(chapter_id=chapter_id)
        assert_error(rejected, PracticeErrorCode.PRACTICE_CHAPTER_NOT_COMPLETED)
    db.execute(text("UPDATE ai_questions SET status = 'DISABLED'"))
    assert_error(start(), PracticeErrorCode.PRACTICE_NO_QUESTIONS)
    assert db.scalar(select(func.count()).select_from(PracticeSet)) == 0


def test_other_students_set_is_not_found(client, login, start):
    practice_set = start().json()
    login(OTHER_STUDENT)
    assert_error(
        client.get(f"{URL}/{practice_set['id']}"), PracticeErrorCode.PRACTICE_SET_NOT_FOUND
    )
    assert_error(
        answer(client, practice_set, 0, correct=True), PracticeErrorCode.PRACTICE_SET_NOT_FOUND
    )


def test_invalid_answers_are_rejected(client, start):
    practice_set = start().json()
    first, second = practice_set["questions"][:2]
    path = f"{URL}/{practice_set['id']}/answers"
    for payload in (
        {"question_id": 999999, "option_id": first["options"][0]["id"]},
        {"question_id": first["id"], "option_id": second["options"][0]["id"]},
    ):
        assert_error(client.post(path, json=payload), PracticeErrorCode.PRACTICE_INVALID_ANSWER)
    assert_error(client.post(path, json={}), PracticeErrorCode.PRACTICE_INVALID_REQUEST)


def test_practice_is_closed_during_exam(client, start, db):
    practice_set = start().json()
    db.execute(
        text("INSERT INTO exam_sessions VALUES (:user, 'IN_PROGRESS', now() + interval '1 hour')"),
        {"user": STUDENT},
    )
    for response in (
        start(),
        client.get(f"{URL}/{practice_set['id']}"),
        answer(client, practice_set, 0, correct=True),
    ):
        assert_error(response, PracticeErrorCode.PRACTICE_EXAM_IN_PROGRESS)


@pytest.mark.parametrize("role", ["INSTRUCTOR", "ADMIN"])
def test_only_students_can_practice(client, login, role):
    login(3, role)
    assert client.post(URL, json={"chapter_id": DONE}).status_code == 403
    assert client.get(f"{URL}/1").status_code == 403
    assert client.get(URL).status_code == 403
