"""수강·학습 진도 API 테스트. 다른 도메인의 커리큘럼·수강 테이블은 테스트 트랜잭션 안에서 만든다."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domains.learning.errors import LearningErrorCode

STUDENT, OTHER_STUDENT = 10, 11
COURSE, OTHER_COURSE, CLOSED_COURSE = 1, 2, 3
# 단원 1: 섹션 101, 102 / 단원 2: 섹션 201 / 다른 강의 단원 9: 섹션 901
CHAPTER1, CHAPTER2, OTHER_CHAPTER = 11, 12, 19


def assert_error(response, error: LearningErrorCode) -> None:
    assert response.status_code == error.status_code
    assert response.json() == {"code": error.name, "message": error.message}


@pytest.fixture(autouse=True)
def curriculum(db: Session) -> None:
    for ddl in (
        "CREATE TABLE courses (id BIGINT PRIMARY KEY, code VARCHAR(30) NOT NULL, title VARCHAR(100) NOT NULL,"
        " status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE')",
        "CREATE TABLE chapters (id BIGINT PRIMARY KEY, course_id BIGINT NOT NULL, chapter_no INT NOT NULL)",
        "CREATE TABLE sections (id BIGINT PRIMARY KEY, chapter_id BIGINT NOT NULL, sort_order INT NOT NULL)",
        "CREATE TABLE enrollments (user_id BIGINT, course_id BIGINT,"
        " enrolled_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(), status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS', completed_at TIMESTAMPTZ NULL,"
        " PRIMARY KEY (user_id, course_id),"
        " CHECK ((status = 'COMPLETED') = (completed_at IS NOT NULL)))",
        "CREATE TABLE section_completions (user_id BIGINT, section_id BIGINT,"
        " completed_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (user_id, section_id))",
        "CREATE TABLE chapter_progress (user_id BIGINT, chapter_id BIGINT,"
        " status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS', started_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " completed_at TIMESTAMPTZ NULL, PRIMARY KEY (user_id, chapter_id))",
        f"INSERT INTO courses VALUES ({COURSE}, 'AWS-SAA', '강의 1', 'ACTIVE'), ({OTHER_COURSE}, 'OTHER', '강의 2', 'ACTIVE'),"
        f" ({CLOSED_COURSE}, 'CLOSED', '강의 3', 'INACTIVE')",
        # 단원 2를 먼저 넣어 ID 순서가 아닌 단원 번호·섹션 순서로 정렬하는지 확인
        f"INSERT INTO chapters VALUES ({CHAPTER2}, {COURSE}, 2), ({CHAPTER1}, {COURSE}, 1), ({OTHER_CHAPTER}, {OTHER_COURSE}, 1)",
        f"INSERT INTO sections VALUES (201, {CHAPTER2}, 1), (102, {CHAPTER1}, 2), (101, {CHAPTER1}, 1), (901, {OTHER_CHAPTER}, 1)",
        f"INSERT INTO enrollments (user_id, course_id) VALUES ({STUDENT}, {COURSE}), ({OTHER_STUDENT}, {COURSE})",
        # 학습 통계가 읽는 모의시험 테이블(필요한 열만)
        "CREATE TABLE exams (id BIGINT PRIMARY KEY, course_id BIGINT NOT NULL)",
        (
            "CREATE TABLE exam_questions (id BIGINT PRIMARY KEY, exam_id BIGINT NOT NULL, chapter_id BIGINT NOT NULL,"
            " is_scored BOOLEAN NOT NULL)"
        ),
        "CREATE TABLE exam_options (id BIGINT PRIMARY KEY, question_id BIGINT NOT NULL, is_correct BOOLEAN NOT NULL)",
        (
            "CREATE TABLE exam_sessions (id VARCHAR(36) PRIMARY KEY, exam_id BIGINT NOT NULL, user_id BIGINT NOT NULL,"
            " status VARCHAR(20) NOT NULL, ended_at TIMESTAMPTZ NULL)"
        ),
        "CREATE TABLE exam_answers (session_id VARCHAR(36) NOT NULL, question_id BIGINT NOT NULL, option_id BIGINT NOT NULL)",
    ):
        db.execute(text(ddl))
    db.commit()


def _chapter_status(db: Session, user_id: int, chapter_id: int) -> tuple[str, bool] | None:
    row = db.execute(
        text("SELECT status, completed_at IS NOT NULL FROM chapter_progress WHERE user_id=:u AND chapter_id=:c"),
        {"u": user_id, "c": chapter_id},
    ).first()
    return (row[0], row[1]) if row else None


def _enrollment_status(db: Session, user_id: int) -> tuple[str, bool]:
    row = db.execute(
        text("SELECT status, completed_at IS NOT NULL FROM enrollments WHERE user_id=:u AND course_id=:c"),
        {"u": user_id, "c": COURSE},
    ).one()
    return (row[0], row[1])


def test_progress_starts_empty(client, login) -> None:
    login(STUDENT)
    res = client.get(f"/api/courses/{COURSE}/progress")
    assert res.status_code == 200
    assert res.json() == {
        "course_id": COURSE,
        "status": "IN_PROGRESS",
        "completed_at": None,
        "total_sections": 3,
        "completed_sections": 0,
        "completed_section_ids": [],
        "current_section_id": 101,
        "total_chapters": 2,
        "completed_chapter_ids": [],
        "percent": 0,
    }


def test_complete_section_saves_and_returns_progress(client, login, db) -> None:
    login(STUDENT)
    res = client.post("/api/sections/101/completion")
    assert res.status_code == 200
    body = res.json()
    assert body["completed_section_ids"] == [101]
    assert body["completed_sections"] == 1 and body["percent"] == 33
    assert body["completed_chapter_ids"] == [] and body["current_section_id"] == 102
    assert _chapter_status(db, STUDENT, CHAPTER1) == ("IN_PROGRESS", False)
    assert client.get(f"/api/courses/{COURSE}/progress").json() == body


def test_completing_all_sections_completes_chapter(client, login, db) -> None:
    login(STUDENT)
    client.post("/api/sections/101/completion")
    body = client.post("/api/sections/102/completion").json()
    assert body["completed_chapter_ids"] == [CHAPTER1]
    assert body["percent"] == 67
    assert _chapter_status(db, STUDENT, CHAPTER1) == ("COMPLETED", True)
    # 단원 하나만 완료해서는 수강 완료가 아님
    assert body["status"] == "IN_PROGRESS" and body["completed_at"] is None
    assert _enrollment_status(db, STUDENT) == ("IN_PROGRESS", False)

    body = client.post("/api/sections/201/completion").json()
    assert body["completed_chapter_ids"] == [CHAPTER1, CHAPTER2] and body["percent"] == 100
    assert body["current_section_id"] is None
    assert body["status"] == "COMPLETED" and body["completed_at"] is not None
    assert _enrollment_status(db, STUDENT) == ("COMPLETED", True)
    assert _enrollment_status(db, OTHER_STUDENT) == ("IN_PROGRESS", False)


def test_course_completion_time_is_kept_on_review(client, login, db) -> None:
    login(STUDENT)
    for section_id in (101, 102, 201):
        completed_at = client.post(f"/api/sections/{section_id}/completion").json()["completed_at"]
    again = client.post("/api/sections/101/completion").json()
    assert again["status"] == "COMPLETED" and again["completed_at"] == completed_at


def test_sections_must_be_completed_in_order(client, login, db) -> None:
    login(STUDENT)
    assert_error(client.post("/api/sections/102/completion"), LearningErrorCode.LEARNING_SECTION_LOCKED)
    assert_error(client.post("/api/sections/201/completion"), LearningErrorCode.LEARNING_SECTION_LOCKED)
    assert db.execute(text("SELECT count(*) FROM section_completions")).scalar_one() == 0

    client.post("/api/sections/101/completion")
    assert client.post("/api/sections/102/completion").status_code == 200
    # 완료한 이전 섹션은 다시 완료해도 된다(복습)
    assert client.post("/api/sections/101/completion").status_code == 200


def test_complete_section_is_idempotent(client, login, db) -> None:
    login(STUDENT)
    first = client.post("/api/sections/101/completion").json()
    completed_at = db.execute(text("SELECT completed_at FROM section_completions")).scalar_one()
    second = client.post("/api/sections/101/completion")
    assert second.status_code == 200 and second.json() == first
    assert db.execute(text("SELECT completed_at FROM section_completions")).scalar_one() == completed_at


def test_progress_is_per_user(client, login) -> None:
    login(STUDENT)
    client.post("/api/sections/101/completion")
    login(OTHER_STUDENT)
    assert client.get(f"/api/courses/{COURSE}/progress").json()["completed_section_ids"] == []


def test_not_enrolled_course_is_rejected(client, login, db) -> None:
    login(STUDENT)
    assert_error(client.get(f"/api/courses/{OTHER_COURSE}/progress"), LearningErrorCode.LEARNING_NOT_ENROLLED)
    assert_error(client.post("/api/sections/901/completion"), LearningErrorCode.LEARNING_NOT_ENROLLED)
    assert db.execute(text("SELECT count(*) FROM section_completions")).scalar_one() == 0


def test_unknown_course_and_section_return_404(client, login) -> None:
    login(STUDENT)
    assert_error(client.get("/api/courses/999/progress"), LearningErrorCode.LEARNING_COURSE_NOT_FOUND)
    assert_error(client.post("/api/sections/999/completion"), LearningErrorCode.LEARNING_SECTION_NOT_FOUND)


@pytest.mark.parametrize("role", ["INSTRUCTOR", "ADMIN"])
def test_only_students_can_use_progress(client, login, role) -> None:
    login(STUDENT, role)
    for res in (client.get(f"/api/courses/{COURSE}/progress"), client.post("/api/sections/101/completion")):
        assert res.status_code == 403
        assert res.json()["code"] == "AUTH_STUDENT_REQUIRED"


# ---------------------------------------------------------------- 강의 목록·수강 신청·내 수강 목록


def test_course_list_shows_active_courses_with_enrollment(client, login) -> None:
    login(STUDENT)
    res = client.get("/api/courses")
    assert res.status_code == 200
    assert res.json() == {
        "items": [
            {
                "course_id": COURSE,
                "course_code": "AWS-SAA",
                "course_title": "강의 1",
                "total_chapters": 2,
                "total_sections": 3,
                "enrolled": True,
            },
            {
                "course_id": OTHER_COURSE,
                "course_code": "OTHER",
                "course_title": "강의 2",
                "total_chapters": 1,
                "total_sections": 1,
                "enrolled": False,
            },
        ]
    }
    login(99)
    assert [item["enrolled"] for item in client.get("/api/courses").json()["items"]] == [False, False]


@pytest.mark.parametrize(
    ("keyword", "expected"),
    [
        ("강의 1", [COURSE]),  # 이름 부분 일치
        ("aws", [COURSE]),  # 코드, 대소문자 구분 없음
        ("  강의  ", [COURSE, OTHER_COURSE]),  # 앞뒤 공백 무시
        ("   ", [COURSE, OTHER_COURSE]),  # 공백만이면 전체
        ("강의 3", []),  # ACTIVE가 아닌 강의는 검색해도 제외
        ("%", []),  # 와일드카드 문자는 글자 그대로
        ("_", []),
        ("없는 강의", []),
    ],
)
def test_course_list_filters_by_keyword(client, login, keyword, expected) -> None:
    login(STUDENT)
    res = client.get("/api/courses", params={"keyword": keyword})
    assert res.status_code == 200
    assert [item["course_id"] for item in res.json()["items"]] == expected


def test_course_list_keyword_too_long_is_rejected(client, login) -> None:
    login(STUDENT)
    assert client.get("/api/courses", params={"keyword": "a" * 101}).status_code == 422


def test_course_list_reflects_new_enrollment(client, login) -> None:
    login(STUDENT)
    client.post(f"/api/courses/{OTHER_COURSE}/enrollment")
    assert [item["enrolled"] for item in client.get("/api/courses").json()["items"]] == [True, True]


@pytest.mark.parametrize("role", ["INSTRUCTOR", "ADMIN"])
def test_only_students_can_list_courses(client, login, role) -> None:
    login(STUDENT, role)
    res = client.get("/api/courses")
    assert res.status_code == 403
    assert res.json()["code"] == "AUTH_STUDENT_REQUIRED"


def test_my_enrollments_lists_only_own_courses(client, login) -> None:
    login(STUDENT)
    client.post("/api/sections/101/completion")
    res = client.get("/api/enrollments/me")
    assert res.status_code == 200
    (item,) = res.json()["items"]
    assert item.pop("enrolled_at")
    assert item == {
        "course_id": COURSE,
        "course_code": "AWS-SAA",
        "course_title": "강의 1",
        "status": "IN_PROGRESS",
        "completed_at": None,
        "total_sections": 3,
        "completed_sections": 1,
        "percent": 33,
    }
    login(OTHER_STUDENT)
    assert client.get("/api/enrollments/me").json()["items"][0]["completed_sections"] == 0


def test_my_enrollments_empty(client, login) -> None:
    login(99)
    assert client.get("/api/enrollments/me").json() == {"items": []}


def test_enroll_then_progress_is_available(client, login, db) -> None:
    login(STUDENT)
    assert_error(client.get(f"/api/courses/{OTHER_COURSE}/progress"), LearningErrorCode.LEARNING_NOT_ENROLLED)

    res = client.post(f"/api/courses/{OTHER_COURSE}/enrollment")
    assert res.status_code == 201
    body = res.json()
    assert body["course_id"] == OTHER_COURSE and body["status"] == "IN_PROGRESS"
    assert body["total_sections"] == 1 and body["percent"] == 0

    assert client.get(f"/api/courses/{OTHER_COURSE}/progress").json()["current_section_id"] == 901
    assert client.post("/api/sections/901/completion").status_code == 200
    # 최근 신청 순
    assert [i["course_id"] for i in client.get("/api/enrollments/me").json()["items"]] == [OTHER_COURSE, COURSE]


def test_enroll_twice_is_rejected(client, login, db) -> None:
    login(STUDENT)
    assert_error(client.post(f"/api/courses/{COURSE}/enrollment"), LearningErrorCode.LEARNING_ALREADY_ENROLLED)
    assert db.execute(text(f"SELECT count(*) FROM enrollments WHERE user_id={STUDENT}")).scalar_one() == 1


@pytest.mark.parametrize("course_id", [999, CLOSED_COURSE])
def test_enroll_unknown_or_closed_course_returns_404(client, login, db, course_id) -> None:
    login(STUDENT)
    assert_error(client.post(f"/api/courses/{course_id}/enrollment"), LearningErrorCode.LEARNING_COURSE_NOT_FOUND)
    assert db.execute(text(f"SELECT count(*) FROM enrollments WHERE course_id={course_id}")).scalar_one() == 0


@pytest.mark.parametrize("role", ["INSTRUCTOR", "ADMIN"])
def test_only_students_can_enroll(client, login, db, role) -> None:
    login(STUDENT, role)
    for res in (client.post(f"/api/courses/{OTHER_COURSE}/enrollment"), client.get("/api/enrollments/me")):
        assert res.status_code == 403
        assert res.json()["code"] == "AUTH_STUDENT_REQUIRED"
    assert db.execute(text(f"SELECT count(*) FROM enrollments WHERE course_id={OTHER_COURSE}")).scalar_one() == 0


def _complete_days_ago(db: Session, section_id: int, days_ago: int, user_id: int = STUDENT) -> None:
    """한국 시간 기준 days_ago일 전 정오에 섹션을 완료한 것으로 기록."""
    db.execute(
        text(
            "INSERT INTO section_completions (user_id, section_id, completed_at) VALUES (:u, :s,"
            " (date_trunc('day', now() AT TIME ZONE 'Asia/Seoul') + interval '12 hours'"
            " - :d * interval '1 day') AT TIME ZONE 'Asia/Seoul')"
        ),
        {"u": user_id, "s": section_id, "d": days_ago},
    )
    db.commit()


def _kst_date(db: Session, days_ago: int) -> str:
    return db.execute(
        text("SELECT ((now() AT TIME ZONE 'Asia/Seoul')::date - :d)::text"), {"d": days_ago}
    ).scalar_one()


def test_stats_start_empty(client, login) -> None:
    login(STUDENT)
    res = client.get(f"/api/courses/{COURSE}/stats")
    assert res.status_code == 200
    assert res.json() == {
        "course_id": COURSE,
        "tutor_question_count": 0,
        "streak_days": 0,
        "last_studied_on": None,
        "practice_answered_count": 0,
        "practice_correct_count": 0,
        "exam_session_id": None,
        "exam_ended_at": None,
        "exam_chapter_scores": [],
    }


def test_streak_counts_consecutive_days_up_to_today(client, login, db) -> None:
    # 오늘, 어제 학습 후 하루 쉬고 3일 전 학습 → 2일. 다른 강의 학습(901)은 세지 않음
    for section_id, days_ago in ((101, 0), (102, 1), (201, 3), (901, 2)):
        _complete_days_ago(db, section_id, days_ago)
    login(STUDENT)
    body = client.get(f"/api/courses/{COURSE}/stats").json()
    assert body["streak_days"] == 2
    assert body["last_studied_on"] == _kst_date(db, 0)


def test_streak_is_kept_until_today_ends(client, login, db) -> None:
    # 오늘 아직 학습하지 않았어도 어제까지 이어졌으면 유지
    _complete_days_ago(db, 101, 1)
    _complete_days_ago(db, 102, 2)
    login(STUDENT)
    body = client.get(f"/api/courses/{COURSE}/stats").json()
    assert body["streak_days"] == 2
    assert body["last_studied_on"] == _kst_date(db, 1)


def test_streak_resets_after_missing_a_day(client, login, db) -> None:
    _complete_days_ago(db, 101, 2)
    login(STUDENT)
    body = client.get(f"/api/courses/{COURSE}/stats").json()
    assert body["streak_days"] == 0
    assert body["last_studied_on"] == _kst_date(db, 2)


def test_tutor_question_count_counts_own_learning_questions(client, login, db) -> None:
    threads = (
        ("t-learn", STUDENT, COURSE, "LEARNING"),
        ("t-exam", STUDENT, COURSE, "EXAM"),
        ("t-other-course", STUDENT, OTHER_COURSE, "LEARNING"),
        ("t-other-user", OTHER_STUDENT, COURSE, "LEARNING"),
    )
    for thread_id, user_id, course_id, mode in threads:
        db.execute(
            text("INSERT INTO tutor_threads (id, user_id, course_id, mode) VALUES (:id, :u, :c, :m)"),
            {"id": thread_id.ljust(36, "0"), "u": user_id, "c": course_id, "m": mode},
        )
    messages = (("t-learn", "USER"), ("t-learn", "ASSISTANT"), ("t-learn", "USER"))
    messages += (("t-exam", "USER"), ("t-other-course", "USER"), ("t-other-user", "USER"))
    for thread_id, role in messages:
        db.execute(
            text(
                "INSERT INTO tutor_messages (thread_id, role, content, harness_result, request_id)"
                " VALUES (:t, :r, 'q', 'PASSED', 'req')"
            ),
            {"t": thread_id.ljust(36, "0"), "r": role},
        )
    db.commit()
    login(STUDENT)
    assert client.get(f"/api/courses/{COURSE}/stats").json()["tutor_question_count"] == 2


def test_stats_require_enrollment(client, login) -> None:
    login(STUDENT)
    assert_error(client.get("/api/courses/999/stats"), LearningErrorCode.LEARNING_COURSE_NOT_FOUND)
    assert_error(client.get(f"/api/courses/{OTHER_COURSE}/stats"), LearningErrorCode.LEARNING_NOT_ENROLLED)


def test_practice_counts_all_answers_in_completed_chapters(client, login, db) -> None:
    # 단원 1만 완료. 단원 1의 두 풀이(재응시 포함) 답안 3개 중 2개 정답, 미완료 단원 2의 답안은 제외
    db.execute(
        text(
            f"INSERT INTO chapter_progress (user_id, chapter_id, status, completed_at) VALUES"
            f" ({STUDENT}, {CHAPTER1}, 'COMPLETED', now()), ({STUDENT}, {CHAPTER2}, 'IN_PROGRESS', NULL)"
        )
    )
    db.execute(
        text(
            "INSERT INTO ai_questions (id, chapter_id, stem, generated_model) OVERRIDING SYSTEM VALUE"
            f" VALUES (1, {CHAPTER1}, 'q', 'm'), (2, {CHAPTER2}, 'q', 'm')"
        )
    )
    db.execute(
        text(
            "INSERT INTO ai_question_options (id, question_id, label, body, is_correct) OVERRIDING SYSTEM VALUE"
            " VALUES (1, 1, 1, 'o', true), (2, 2, 1, 'o', true)"
        )
    )
    sets = (
        (1, STUDENT, CHAPTER1),
        (2, STUDENT, CHAPTER1),
        (3, STUDENT, CHAPTER2),
        (4, OTHER_STUDENT, CHAPTER1),
    )
    for set_id, user_id, chapter_id in sets:
        db.execute(
            text(
                "INSERT INTO practice_sets (id, user_id, chapter_id, total) OVERRIDING SYSTEM VALUE"
                " VALUES (:id, :u, :c, 3)"
            ),
            {"id": set_id, "u": user_id, "c": chapter_id},
        )
    answers = ((1, 1, True), (1, 1, False), (2, 1, True), (3, 2, True), (4, 1, True))
    for set_id, question_id, is_correct in answers:
        db.execute(
            text(
                "INSERT INTO practice_answers (set_id, question_id, selected_option_id, question_revision_no,"
                " is_correct) VALUES (:s, :q, :q, 1, :ok)"
            ),
            {"s": set_id, "q": question_id, "ok": is_correct},
        )
    db.commit()
    login(STUDENT)
    body = client.get(f"/api/courses/{COURSE}/stats").json()
    assert (body["practice_answered_count"], body["practice_correct_count"]) == (3, 2)


def test_exam_chapter_scores_use_latest_closed_session(client, login, db) -> None:
    # 시험 문항: 단원 1에 문항 1·2·5(5는 비채점), 단원 2에 문항 3(복수 정답 31·32)·4
    for ddl in (
        f"INSERT INTO exams VALUES (100, {COURSE}), (200, {OTHER_COURSE})",
        (
            f"INSERT INTO exam_questions VALUES (1, 100, {CHAPTER1}, true), (2, 100, {CHAPTER1}, true),"
            f" (3, 100, {CHAPTER2}, true), (4, 100, {CHAPTER2}, true), (5, 100, {CHAPTER1}, false)"
        ),
        (
            "INSERT INTO exam_options VALUES (11, 1, true), (12, 1, false), (21, 2, true), (22, 2, false),"
            " (31, 3, true), (32, 3, true), (33, 3, false), (41, 4, true), (51, 5, true)"
        ),
        # 예전 세션(전부 정답), 최근 세션, 응시 중 세션, 다른 학생 세션
        (
            f"INSERT INTO exam_sessions VALUES ('old', 100, {STUDENT}, 'SUBMITTED', now() - interval '2 days'),"
            f" ('new', 100, {STUDENT}, 'TIMED_OUT', now() - interval '1 day'),"
            f" ('open', 100, {STUDENT}, 'IN_PROGRESS', NULL), ('other', 100, {OTHER_STUDENT}, 'SUBMITTED', now())"
        ),
        "INSERT INTO exam_answers VALUES ('old', 1, 11), ('old', 2, 21), ('old', 3, 31), ('old', 3, 32), ('old', 4, 41)",
        # 최근: 1 정답, 2 오답, 3 정답 일부만 선택(오답), 4 미응답, 5 비채점 정답
        "INSERT INTO exam_answers VALUES ('new', 1, 11), ('new', 2, 22), ('new', 3, 31), ('new', 5, 51)",
    ):
        db.execute(text(ddl))
    db.commit()
    login(STUDENT)
    body = client.get(f"/api/courses/{COURSE}/stats").json()
    assert body["exam_session_id"] == "new"
    assert body["exam_ended_at"] is not None
    assert body["exam_chapter_scores"] == [
        {"chapter_id": CHAPTER1, "chapter_no": 1, "total": 2, "correct": 1},
        {"chapter_id": CHAPTER2, "chapter_no": 2, "total": 2, "correct": 0},
    ]
