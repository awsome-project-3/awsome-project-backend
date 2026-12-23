"""모의시험·비전 관제 테스트용 테이블과 데이터. 다른 도메인의 강의·수강 테이블은 필요한 열만 만들고,
users·roles는 auth ORM 테이블을 쓴다.

테스트 트랜잭션 안에서 만들고 테스트가 끝나면 되돌린다.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

STUDENT, OTHER_STUDENT, NOT_ENROLLED, ADMIN, INSTRUCTOR = 10, 11, 12, 1, 2
COURSE, OTHER_COURSE = 1, 2
EXAM, DRAFT_EXAM, OTHER_EXAM = 100, 101, 102
MODEL = "yolov8n-int8-v1"
MODEL_ID = 7

# 문항 4개: 1·2는 단일 선택, 3은 복수 선택(2개), 4는 비채점 단일 선택
# 선택지 ID = 문항 번호 * 10 + (A=1, B=2, ...)
QUESTIONS = {
    1: {"scored": True, "correct": ["A"], "labels": "ABCD"},
    2: {"scored": True, "correct": ["B"], "labels": "ABCD"},
    3: {"scored": True, "correct": ["A", "C"], "labels": "ABCDE"},
    4: {"scored": False, "correct": ["D"], "labels": "ABCD"},
}


def question_id(no: int) -> int:
    return 1000 + no


def option_id(no: int, label: str) -> int:
    return no * 10 + "ABCDE".index(label) + 1


DDL = (
    "CREATE TABLE courses (id BIGINT PRIMARY KEY, title VARCHAR(100) NOT NULL)",
    (
        "CREATE TABLE enrollments (user_id BIGINT, course_id BIGINT,"
        # 응시는 수강 완료 후에만 가능하므로 기본값을 COMPLETED로 둔다. 미완료 경우는 테스트에서 바꾼다
        " status VARCHAR(20) NOT NULL DEFAULT 'COMPLETED', PRIMARY KEY (user_id, course_id))"
    ),
    (
        "CREATE TABLE exams (id BIGINT PRIMARY KEY, course_id BIGINT NOT NULL, title VARCHAR(100) NOT NULL,"
        " question_count INT NOT NULL, time_limit_min INT NOT NULL, status VARCHAR(20) NOT NULL DEFAULT 'DRAFT')"
    ),
    (
        "CREATE TABLE exam_questions (id BIGINT PRIMARY KEY, exam_id BIGINT NOT NULL, question_no INT NOT NULL,"
        " stem TEXT NOT NULL, is_scored BOOLEAN NOT NULL)"
    ),
    (
        "CREATE TABLE exam_options (id BIGINT PRIMARY KEY, question_id BIGINT NOT NULL, label CHAR(1) NOT NULL,"
        " body TEXT NOT NULL, is_correct BOOLEAN NOT NULL DEFAULT FALSE, explanation TEXT NULL)"
    ),
    (
        "CREATE TABLE exam_sessions (id VARCHAR(36) PRIMARY KEY, exam_id BIGINT NOT NULL, user_id BIGINT NOT NULL,"
        " status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS', started_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " expires_at TIMESTAMPTZ NOT NULL, ended_at TIMESTAMPTZ NULL, score INT NULL, correct_count INT NULL)"
    ),
    (
        "CREATE UNIQUE INDEX uq_exam_sessions_in_progress ON exam_sessions (exam_id, user_id)"
        " WHERE status = 'IN_PROGRESS'"
    ),
    (
        "CREATE TABLE exam_answers (session_id VARCHAR(36) NOT NULL, question_id BIGINT NOT NULL,"
        " option_id BIGINT NOT NULL REFERENCES exam_options (id),"
        " submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (session_id, question_id, option_id))"
    ),
    "CREATE TABLE vision_model_versions (id BIGINT PRIMARY KEY, name VARCHAR(100) NOT NULL)",
    (
        "CREATE TABLE vision_live_status (session_id VARCHAR(36) PRIMARY KEY, model_version_id BIGINT NULL,"
        " seat_state VARCHAR(20) NOT NULL, health VARCHAR(30) NOT NULL, fps NUMERIC(6,2) NULL,"
        " confidence NUMERIC(5,4) NULL, last_inference_at TIMESTAMPTZ NULL, last_heartbeat_at TIMESTAMPTZ NULL)"
    ),
    (
        "CREATE TABLE vision_events (id BIGSERIAL PRIMARY KEY, session_id VARCHAR(36) NOT NULL,"
        " seat_state VARCHAR(20) NOT NULL, health VARCHAR(30) NOT NULL, occurred_at TIMESTAMPTZ NOT NULL,"
        " received_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    ),
)


def create_exam_tables(db: Session) -> None:
    for ddl in DDL:
        db.execute(text(ddl))
    db.execute(text(f"INSERT INTO courses VALUES ({COURSE}, 'AWS SAA'), ({OTHER_COURSE}, 'AWS DVA')"))
    # users·roles는 auth ORM 테이블(conftest가 만듦)
    role_id = db.execute(
        text("INSERT INTO roles (code, name) VALUES ('EXAM_TEST', '테스트') RETURNING id")
    ).scalar_one()
    for user_id, email, nickname in (
        (STUDENT, "student@example.com", "김학생"),
        (OTHER_STUDENT, "other@example.com", "이학생"),
        (NOT_ENROLLED, "guest@example.com", "박학생"),
    ):
        db.execute(
            text("INSERT INTO users (id, role_id, email, password_hash, nickname) VALUES (:i, :r, :e, 'x', :n)"),
            {"i": user_id, "r": role_id, "e": email, "n": nickname},
        )
    db.execute(
        text(
            f"INSERT INTO enrollments (user_id, course_id) VALUES ({STUDENT}, {COURSE}), ({OTHER_STUDENT}, {COURSE}),"
            f" ({OTHER_STUDENT}, {OTHER_COURSE})"
        )
    )
    db.execute(
        text(
            "INSERT INTO exams VALUES"
            f" ({EXAM}, {COURSE}, '모의시험 1회', {len(QUESTIONS)}, 130, 'PUBLISHED'),"
            f" ({DRAFT_EXAM}, {COURSE}, '검수 중 시험', 0, 130, 'DRAFT'),"
            f" ({OTHER_EXAM}, {OTHER_COURSE}, 'DVA 모의시험', 0, 60, 'PUBLISHED')"
        )
    )
    for no, q in QUESTIONS.items():
        db.execute(
            text("INSERT INTO exam_questions VALUES (:id, :exam, :no, :stem, :scored)"),
            {"id": question_id(no), "exam": EXAM, "no": no, "stem": f"문항 {no}", "scored": q["scored"]},
        )
        for label in q["labels"]:
            db.execute(
                text("INSERT INTO exam_options VALUES (:id, :q, :label, :body, :correct, :exp)"),
                {"id": option_id(no, label), "q": question_id(no), "label": label, "body": f"{no}-{label}",
                 "correct": label in q["correct"], "exp": f"해설 {no}-{label}" if label in q["correct"] else None},
            )
    db.execute(text(f"INSERT INTO vision_model_versions VALUES ({MODEL_ID}, '{MODEL}')"))
    db.commit()
