"""이의신청 API 테스트: 학생 신청 → AI 재평가 → 강사 결정 → 점수 정정."""

import pytest
from sqlalchemy import func, select, text

from app.domains.appeal.errors import AppealErrorCode
from app.domains.appeal.models import Appeal, AppealDecision, AuditLog
from app.domains.practice.models import AiQuestion, AiQuestionRevision
from tests.test_practice import (  # noqa: F401
    DATA,
    OTHER_STUDENT,
    STUDENT,
    answer,
    assert_error,
    materials,
    start,
)
from tests.test_practice import URL as PRACTICE_URL

URL = "/api/appeals"
INSTRUCTOR, OTHER_INSTRUCTOR, ADMIN = 3, 4, 5
OPINION = "기존 정답 유지. 역할을 쓰면 키를 저장하지 않습니다."


@pytest.fixture(autouse=True)
def course(db, materials, settings, model):  # noqa: F811
    model.replies["judge"] = OPINION
    for sql in (
        f"ALTER TABLE courses ADD COLUMN instructor_id BIGINT DEFAULT {INSTRUCTOR}",
        "INSERT INTO roles (id, code, name) VALUES (1, 'STUDENT', '학생') ON CONFLICT DO NOTHING",
        "INSERT INTO users (id, email, password_hash, nickname, role_id)"
        f" VALUES ({STUDENT}, 'a@example.com', 'x', '학생', 1),"
        f" ({OTHER_STUDENT}, 'b@example.com', 'x', '학생2', 1) ON CONFLICT DO NOTHING",
    ):
        db.execute(text(sql))


@pytest.fixture
def solved(client, start):  # noqa: F811
    """첫 문제를 틀린 문제 풀이."""
    return answer(client, start().json(), 0, correct=False).json()


def appeal(client, practice_set, reason="1번도 맞는 것 같습니다"):
    return client.post(
        URL, json={"answer_id": practice_set["questions"][0]["answer"]["id"], "reason": reason}
    )


def decide(client, login, appeal_id, user=INSTRUCTOR, **payload):
    login(user, "INSTRUCTOR")
    return client.post(f"{URL}/{appeal_id}/decisions", json={"reason": "확인했습니다", **payload})


def test_student_appeal_waits_for_instructor(client, login, solved, model):
    response = appeal(client, solved, " 010-1234-5678로 연락 주세요 ")
    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["decision"]) == ("WAITING_INSTRUCTOR", None)
    # AI 의견은 강사에게만 제공하고 연락처는 모델에 보내지 않음
    assert "ai_reeval_summary" not in body
    # 내역에서 신청한 문제로 이동할 때 사용
    question = solved["questions"][0]
    assert (body["set_id"], body["question_id"], body["stem"]) == (
        solved["id"],
        question["id"],
        question["stem"],
    )
    prompt = str(model.calls[-1]["messages"])
    assert "학생이 고른 답" in prompt and "010-1234-5678" not in prompt
    assert client.get(f"{URL}/me").json() == [body]

    login(INSTRUCTOR, "INSTRUCTOR")
    reviews = client.get(URL).json()
    assert reviews["waiting_count"] == 1
    review = reviews["items"][0]
    assert (review["ai_reeval_summary"], review["student_name"]) == (OPINION, "학생")
    assert len(review["options"]) == 4
    assert review["selected_option_id"] == solved["questions"][0]["answer"]["selected_option_id"]


def test_approval_corrects_only_the_applicants_score(client, login, solved, start, db):  # noqa: F811
    others = answer(client, start(OTHER_STUDENT).json(), 0, correct=False).json()
    login(STUDENT)
    created = appeal(client, solved).json()
    # 결정 전까지 기존 점수 유지
    assert client.get(f"{PRACTICE_URL}/{solved['id']}").json()["correct_count"] == 0

    selected = solved["questions"][0]["answer"]["selected_option_id"]
    decided = decide(client, login, created["id"], decision="APPROVE", corrected_option_id=selected)
    assert decided.status_code == 201
    assert decided.json()["status"] == "WAITING_ADMIN_FIX"
    label = next(o["label"] for o in decided.json()["options"] if o["id"] == selected)
    assert decided.json()["decision"]["corrected_label"] == label

    login(STUDENT)
    corrected = client.get(f"{PRACTICE_URL}/{solved['id']}").json()
    assert corrected["correct_count"] == 1 and corrected["questions"][0]["answer"]["is_correct"]
    assert client.get(f"{URL}/me").json()[0]["decision"]["reason"] == "확인했습니다"
    login(OTHER_STUDENT)
    assert client.get(f"{PRACTICE_URL}/{others['id']}").json()["correct_count"] == 0


def test_rejection_keeps_the_score(client, login, solved):
    created = appeal(client, solved).json()
    # 강사가 결정하기 전에는 관리자에게 표시하지 않음
    login(ADMIN, "ADMIN")
    assert client.get(f"{URL}/corrections").json()["items"] == []
    rejected = decide(client, login, created["id"], decision="REJECT").json()
    assert rejected["status"] == "REJECTED"
    login(ADMIN, "ADMIN")
    assert client.get(f"{URL}/corrections").json() == {"waiting_count": 0, "items": [rejected]}
    login(STUDENT)
    assert client.get(f"{PRACTICE_URL}/{solved['id']}").json()["correct_count"] == 0


def test_decision_is_made_once(client, login, solved, db):
    created = appeal(client, solved).json()
    decide(client, login, created["id"], decision="REJECT")
    again = decide(client, login, created["id"], decision="REJECT")
    assert_error(again, AppealErrorCode.APPEAL_ALREADY_DECIDED)
    assert db.scalar(select(func.count()).select_from(AppealDecision)) == 1


def test_appeal_is_accepted_when_ai_fails(client, login, solved, model):
    model.replies["judge"] = RuntimeError("down")
    created = appeal(client, solved)
    assert created.status_code == 201
    login(INSTRUCTOR, "INSTRUCTOR")
    assert client.get(URL).json()["items"][0]["ai_reeval_summary"] is None
    decided = decide(client, login, created.json()["id"], decision="REJECT")
    assert decided.status_code == 201


def test_only_own_answer_once(client, login, solved, db):
    assert appeal(client, solved).status_code == 201
    assert_error(appeal(client, solved), AppealErrorCode.APPEAL_ALREADY_EXISTS)
    login(OTHER_STUDENT)
    assert_error(appeal(client, solved), AppealErrorCode.APPEAL_ANSWER_NOT_FOUND)
    assert client.get(f"{URL}/me").json() == []
    assert db.scalar(select(func.count()).select_from(Appeal)) == 1


def test_other_courses_instructor_cannot_see_or_decide(client, login, solved):
    created = appeal(client, solved).json()
    login(OTHER_INSTRUCTOR, "INSTRUCTOR")
    assert client.get(URL).json() == {"waiting_count": 0, "items": []}
    rejected = decide(client, login, created["id"], user=OTHER_INSTRUCTOR, decision="REJECT")
    assert_error(rejected, AppealErrorCode.APPEAL_NOT_FOUND)


def test_roles_are_separated(client, login, solved):
    assert client.get(URL).status_code == 403
    login(INSTRUCTOR, "INSTRUCTOR")
    assert appeal(client, solved).status_code == 403
    assert client.get(f"{URL}/me").status_code == 403


def test_invalid_requests(client, login, solved):
    assert_error(appeal(client, solved, "  "), AppealErrorCode.APPEAL_INVALID_REQUEST)
    created = appeal(client, solved).json()
    current = solved["questions"][0]["answer"]["correct_option_id"]
    for payload, error in (
        ({"decision": "APPROVE"}, AppealErrorCode.APPEAL_INVALID_REQUEST),
        (
            {"decision": "REJECT", "corrected_option_id": current},
            AppealErrorCode.APPEAL_INVALID_REQUEST,
        ),
        (
            {"decision": "APPROVE", "corrected_option_id": current},
            AppealErrorCode.APPEAL_INVALID_CORRECTION,
        ),
        (
            {"decision": "APPROVE", "corrected_option_id": 999999},
            AppealErrorCode.APPEAL_INVALID_CORRECTION,
        ),
    ):
        assert_error(decide(client, login, created["id"], **payload), error)


def correct(client, login, review, explanations=None):
    login(ADMIN, "ADMIN")
    if explanations is None:
        explanations = [
            {"option_id": option["id"], "explanation": f"새 해설 {option['label']}"}
            for option in review["options"]
        ]
    return client.post(f"{URL}/{review['id']}/correction", json={"explanations": explanations})


@pytest.fixture
def approved(client, login, solved):
    """강사가 학생이 고른 답으로 정정을 승인한 신청."""
    selected = solved["questions"][0]["answer"]["selected_option_id"]
    created = appeal(client, solved).json()
    return decide(
        client, login, created["id"], decision="APPROVE", corrected_option_id=selected
    ).json()


def test_admin_corrects_question_with_instructors_answer(client, login, approved, start, db):  # noqa: F811
    login(ADMIN, "ADMIN")
    requests = client.get(f"{URL}/corrections").json()
    assert (requests["waiting_count"], requests["items"]) == (1, [approved])

    response = correct(client, login, approved)
    assert response.status_code == 201
    body = response.json()
    selected = approved["selected_option_id"]
    assert body["status"] == "RESOLVED"
    assert [o["id"] for o in body["options"] if o["is_correct"]] == [selected]
    assert client.get(f"{URL}/corrections").json() == {"waiting_count": 0, "items": [body]}

    question = db.get_one(AiQuestion, approved["question_id"])
    revision = db.scalar(select(AiQuestionRevision))
    assert (question.revision_no, revision.revision_no, revision.revised_by) == (2, 2, ADMIN)
    assert revision.appeal_decision_id == db.scalar(select(AppealDecision.id))
    before, after = (
        [o["label"] for o in value if o["is_correct"]]
        for value in (revision.before_value, revision.after_value)
    )
    assert before != after == [approved["decision"]["corrected_label"]]

    # 이후에 푸는 학생은 정정한 정답으로 채점
    fresh = start(OTHER_STUDENT).json()
    graded = client.post(
        f"{PRACTICE_URL}/{fresh['id']}/answers",
        json={"question_id": question.id, "option_id": selected},
    ).json()["questions"][0]["answer"]
    assert graded["is_correct"] and graded["correct_option_id"] == selected
    assert graded["explanations"][0]["explanation"] == "새 해설 1"


def test_correction_is_made_once_after_approval(client, login, solved, db):
    created = appeal(client, solved).json()
    login(INSTRUCTOR, "INSTRUCTOR")
    review = client.get(URL).json()["items"][0]
    assert_error(correct(client, login, review), AppealErrorCode.APPEAL_NOT_WAITING_FIX)
    decide(
        client,
        login,
        created["id"],
        decision="APPROVE",
        corrected_option_id=review["selected_option_id"],
    )
    assert correct(client, login, review).status_code == 201
    assert_error(correct(client, login, review), AppealErrorCode.APPEAL_NOT_WAITING_FIX)
    assert db.scalar(select(func.count()).select_from(AiQuestionRevision)) == 1


def reject_correction(client, login, appeal_id, reason="기존 정답이 맞습니다"):
    login(ADMIN, "ADMIN")
    return client.post(f"{URL}/{appeal_id}/correction/rejection", json={"reason": reason})


def test_admin_rejection_reverts_the_score(client, login, solved, approved, db):
    login(STUDENT)
    assert client.get(f"{PRACTICE_URL}/{solved['id']}").json()["correct_count"] == 1

    response = reject_correction(client, login, approved["id"])
    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["is_answer_correct"]) == ("ADMIN_REJECTED", False)
    assert body["correction_rejection"]["reason"] == "기존 정답이 맞습니다"
    # 강사의 결정과 문항은 그대로 유지
    assert (body["decision"], body["options"]) == (approved["decision"], approved["options"])
    assert client.get(f"{URL}/corrections").json() == {"waiting_count": 0, "items": [body]}
    assert db.scalar(select(func.count()).select_from(AiQuestionRevision)) == 0
    log = db.scalars(select(AuditLog)).one()
    assert (log.actor_id, log.target_id) == (ADMIN, str(approved["id"]))

    login(STUDENT)
    reverted = client.get(f"{PRACTICE_URL}/{solved['id']}").json()
    assert reverted["correct_count"] == 0 and not reverted["questions"][0]["answer"]["is_correct"]
    assert client.get(f"{URL}/me").json()[0]["correction_rejection"] == body["correction_rejection"]


def test_admin_rejection_is_final(client, login, approved):
    assert_error(
        reject_correction(client, login, approved["id"], " "),
        AppealErrorCode.APPEAL_INVALID_REQUEST,
    )
    assert reject_correction(client, login, approved["id"]).status_code == 201
    for again in (
        reject_correction(client, login, approved["id"]),
        correct(client, login, approved),
    ):
        assert_error(again, AppealErrorCode.APPEAL_NOT_WAITING_FIX)


def test_admin_rejection_covers_same_corrections(client, login, solved, approved, start):  # noqa: F811
    others = answer(client, start(OTHER_STUDENT).json(), 0, correct=False).json()
    second = appeal(client, others).json()
    selected = approved["selected_option_id"]
    decide(client, login, second["id"], decision="APPROVE", corrected_option_id=selected)
    reject_correction(client, login, approved["id"])
    assert client.get(f"{URL}/corrections").json()["waiting_count"] == 0
    login(OTHER_STUDENT)
    assert client.get(f"{PRACTICE_URL}/{others['id']}").json()["correct_count"] == 0


def test_admin_rejection_keeps_originally_correct_answer(client, login, solved, approved, start):  # noqa: F811
    """제출할 때 맞힌 답은 정정을 거절해도 정답 유지."""
    right = answer(client, start(OTHER_STUDENT).json(), 0, correct=True).json()
    correct(client, login, approved)
    login(OTHER_STUDENT)
    second = appeal(client, right).json()
    original = right["questions"][0]["answer"]["selected_option_id"]
    decide(client, login, second["id"], decision="APPROVE", corrected_option_id=original)
    assert reject_correction(client, login, second["id"]).json()["is_answer_correct"]
    login(OTHER_STUDENT)
    assert client.get(f"{PRACTICE_URL}/{right['id']}").json()["correct_count"] == 1


def test_correction_needs_every_explanation(client, login, approved):
    one = [{"option_id": approved["options"][0]["id"], "explanation": "해설"}]
    assert_error(
        correct(client, login, approved, one), AppealErrorCode.APPEAL_INVALID_EXPLANATIONS
    )
    blank = [{"option_id": o["id"], "explanation": " "} for o in approved["options"]]
    assert_error(correct(client, login, approved, blank), AppealErrorCode.APPEAL_INVALID_REQUEST)


def test_only_admin_corrects_questions(client, login, approved):
    for user, role in ((STUDENT, "STUDENT"), (INSTRUCTOR, "INSTRUCTOR")):
        login(user, role)
        assert client.get(f"{URL}/corrections").status_code == 403
        assert client.post(f"{URL}/{approved['id']}/correction", json={}).status_code == 403
        rejected = client.post(f"{URL}/{approved['id']}/correction/rejection", json={"reason": "x"})
        assert rejected.status_code == 403


@pytest.mark.parametrize("fixed_first", [True, False])
def test_same_appeal_by_another_student(client, login, solved, start, db, fixed_first):  # noqa: F811
    """같은 문항을 두 학생이 신청하면 문항은 한 번만 고치고 두 학생 모두 점수 정정."""
    selected = solved["questions"][0]["answer"]["selected_option_id"]
    others = answer(client, start(OTHER_STUDENT).json(), 0, correct=False).json()
    second = appeal(client, others).json()
    login(STUDENT)
    first = appeal(client, solved).json()
    approve = {"decision": "APPROVE", "corrected_option_id": selected}
    review = decide(client, login, first["id"], **approve).json()
    if fixed_first:
        correct(client, login, review)
        assert decide(client, login, second["id"], **approve).json()["status"] == "RESOLVED"
    else:
        decide(client, login, second["id"], **approve)
        correct(client, login, review)
    login(ADMIN, "ADMIN")
    assert client.get(f"{URL}/corrections").json()["waiting_count"] == 0
    assert db.scalar(select(func.count()).select_from(AiQuestionRevision)) == 1
    login(OTHER_STUDENT)
    assert client.get(f"{PRACTICE_URL}/{others['id']}").json()["correct_count"] == 1
