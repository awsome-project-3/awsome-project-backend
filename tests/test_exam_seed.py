"""모의시험 seed: 새로 적재, 같은 제목 건너뛰기, --update로 문구·해설만 고치기, 채점이 바뀌는 수정 거부."""

import copy
import io
import json

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domains.exam import seed

DDL = (
    "CREATE TABLE courses (id BIGSERIAL PRIMARY KEY, code VARCHAR(20) NOT NULL, instructor_id BIGINT NOT NULL)",
    "CREATE TABLE chapters (id BIGSERIAL PRIMARY KEY, course_id BIGINT NOT NULL, chapter_no INT NOT NULL)",
    (
        "CREATE TABLE exams (id BIGSERIAL PRIMARY KEY, course_id BIGINT NOT NULL, created_by BIGINT NOT NULL,"
        " title VARCHAR(100) NOT NULL, question_count INT NOT NULL, time_limit_min INT NOT NULL,"
        " status VARCHAR(20) NOT NULL)"
    ),
    (
        "CREATE TABLE exam_questions (id BIGSERIAL PRIMARY KEY, exam_id BIGINT NOT NULL, chapter_id BIGINT NOT NULL,"
        " question_no INT NOT NULL, stem TEXT NOT NULL, is_scored BOOLEAN NOT NULL)"
    ),
    (
        "CREATE TABLE exam_options (id BIGSERIAL PRIMARY KEY, question_id BIGINT NOT NULL, label CHAR(1) NOT NULL,"
        " body TEXT NOT NULL, is_correct BOOLEAN NOT NULL, explanation TEXT NULL)"
    ),
)

EXAM = {
    "course": "saa",
    "title": "모의시험 1회",
    "time_limit_min": 130,
    "questions": [
        {
            "question_no": 1,
            "chapter": 1,
            "scored": True,
            "stem": "지문 1",
            "explanation": "해설 1",
            "options": [
                {"label": "A", "body": "보기 1A", "is_correct": True},
                {"label": "B", "body": "보기 1B", "is_correct": False},
            ],
        },
        {
            "question_no": 2,
            "chapter": 2,
            "scored": False,
            "stem": "지문 2",
            "explanation": "해설 2",
            "options": [
                {"label": "A", "body": "보기 2A", "is_correct": False},
                {"label": "B", "body": "보기 2B", "is_correct": True},
            ],
        },
    ],
}


@pytest.fixture(autouse=True)
def tables(db: Session) -> None:
    for ddl in DDL:
        db.execute(text(ddl))
    course_id = db.execute(text("INSERT INTO courses (code, instructor_id) VALUES ('SAA', 2) RETURNING id")).scalar()
    db.execute(text("INSERT INTO chapters (course_id, chapter_no) VALUES (:c, 1), (:c, 2)"), {"c": course_id})


def option_rows(db: Session) -> dict[tuple[int, str], tuple[int, str, bool, str | None]]:
    rows = db.execute(
        text(
            "SELECT q.question_no, o.label, o.id, o.body, o.is_correct, o.explanation"
            " FROM exam_options o JOIN exam_questions q ON q.id = o.question_id"
        )
    ).all()
    return {(r[0], r[1]): (r[2], r[3], r[4], r[5]) for r in rows}


def test_seed_inserts_exam_with_explanation_on_correct_options_only(db: Session) -> None:
    message = seed.seed_exam(db, copy.deepcopy(EXAM), publish=False)

    assert message.startswith("적재:")
    assert db.execute(text("SELECT status, question_count FROM exams")).one() == ("DRAFT", 2)
    rows = option_rows(db)
    assert rows[(1, "A")][3] == "해설 1"
    assert rows[(1, "B")][3] is None
    assert rows[(2, "B")][3] == "해설 2"


def test_same_title_is_skipped_without_update(db: Session) -> None:
    seed.seed_exam(db, copy.deepcopy(EXAM), publish=False)
    changed = copy.deepcopy(EXAM)
    changed["questions"][0]["stem"] = "고친 지문"

    assert "--update" in seed.seed_exam(db, changed, publish=False)
    assert db.execute(text("SELECT stem FROM exam_questions WHERE question_no = 1")).scalar() == "지문 1"


def test_update_changes_text_keeps_ids_and_can_publish(db: Session) -> None:
    seed.seed_exam(db, copy.deepcopy(EXAM), publish=False)
    before = option_rows(db)
    changed = copy.deepcopy(EXAM)
    changed["questions"][0]["stem"] = "고친 지문"
    changed["questions"][0]["chapter"] = 2
    changed["questions"][0]["explanation"] = "고친 해설"
    changed["questions"][1]["options"][0]["body"] = "고친 보기"

    message = seed.seed_exam(db, changed, publish=True, update_existing=True)

    assert message.endswith("문항 1개, 선택지 2개, 상태 PUBLISHED")
    after = option_rows(db)
    assert {k: v[0] for k, v in after.items()} == {k: v[0] for k, v in before.items()}
    assert after[(1, "A")][3] == "고친 해설"
    assert after[(2, "A")][1] == "고친 보기"
    assert db.execute(text("SELECT stem FROM exam_questions WHERE question_no = 1")).scalar() == "고친 지문"
    assert db.execute(text("SELECT status FROM exams")).scalar() == "PUBLISHED"


def _change_answer(exam: dict) -> None:
    for o in exam["questions"][0]["options"]:
        o["is_correct"] = not o["is_correct"]


def _change_scored(exam: dict) -> None:
    exam["questions"][1]["scored"] = True


def _add_option(exam: dict) -> None:
    exam["questions"][0]["options"].append({"label": "C", "body": "보기 1C", "is_correct": False})


def _remove_question(exam: dict) -> None:
    exam["questions"].pop()


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_change_answer, "정답이 다릅니다"),
        (_change_scored, "채점 여부가 다릅니다"),
        (_add_option, "선택지 구성이 다릅니다"),
        (_remove_question, "문항 번호가 다릅니다"),
    ],
)
def test_update_rejects_changes_that_alter_grading(db: Session, change, reason: str) -> None:
    seed.seed_exam(db, copy.deepcopy(EXAM), publish=False)
    before = option_rows(db)
    changed = copy.deepcopy(EXAM)
    changed["questions"][0]["stem"] = "고친 지문"
    change(changed)

    with pytest.raises(SystemExit, match=reason):
        seed.seed_exam(db, changed, publish=False, update_existing=True)
    assert option_rows(db) == before
    assert db.execute(text("SELECT stem FROM exam_questions WHERE question_no = 1")).scalar() == "지문 1"


def test_load_exam_reads_s3_uri(monkeypatch) -> None:
    calls: list[tuple[str, str]] = []

    class FakeS3:
        def get_object(self, Bucket: str, Key: str) -> dict:
            calls.append((Bucket, Key))
            return {"Body": io.BytesIO(json.dumps(EXAM, ensure_ascii=False).encode("utf-8"))}

    import boto3

    monkeypatch.setattr(boto3, "client", lambda name: FakeS3())

    assert seed.load_exam("s3://bucket/exam/aws-saa/exam-1.json")["title"] == "모의시험 1회"
    assert calls == [("bucket", "exam/aws-saa/exam-1.json")]
    with pytest.raises(SystemExit):
        seed.load_exam("s3://bucket-only")
