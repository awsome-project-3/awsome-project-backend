"""학습하기 본문 API 테스트. DB 대신 가짜 커리큘럼 저장소와 저장소의 실제 content/를 쓴다."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import CurrentUser, get_current_user
from app.domains.content.repository import CourseRow, SectionRow
from app.domains.content.router import get_content_service
from app.domains.content.service import DEFAULT_CONTENT_ROOT, ContentService
from app.domains.rag.dev_seed import CURRICULUM
from app.main import app

COURSE = CourseRow(id=1, code="AWS-SAA", title="AWS Certified Solutions Architect - Associate")
EMPTY_COURSE = CourseRow(id=2, code="NO-CONTENT", title="본문 없는 강의")
STUDENT, OTHER_STUDENT, INSTRUCTOR, ADMIN = 10, 11, 20, 30


def _sections() -> list[SectionRow]:
    rows, section_id = [], 100
    for chapter_no, chapter_title, titles in CURRICULUM:
        for order, title in enumerate(titles, start=1):
            section_id += 1
            rows.append(SectionRow(section_id, chapter_no, chapter_no, chapter_title, order, title))
    return rows


class FakeCurriculum:
    def __init__(self) -> None:
        self.sections = {1: _sections(), 2: [SectionRow(900, 9, 1, "단원", 1, "섹션")]}

    def get_course(self, course_id: int) -> CourseRow | None:
        return {1: COURSE, 2: EMPTY_COURSE}.get(course_id)

    def list_sections(self, course_id: int) -> list[SectionRow]:
        return self.sections.get(course_id, [])

    def get_section_course_id(self, section_id: int) -> int | None:
        return next((cid for cid, rows in self.sections.items() for r in rows if r.id == section_id), None)

    def is_enrolled(self, user_id: int, course_id: int) -> bool:
        return user_id == STUDENT


class FakeAccess:
    """기본은 모든 섹션 학습 가능. 잠금 테스트에서 accessible을 바꾼다."""

    def __init__(self) -> None:
        self.accessible: set[int] = {r.id for rows in FakeCurriculum().sections.values() for r in rows}

    def accessible_section_ids(self, user_id: int, course_id: int) -> set[int]:
        return self.accessible


@pytest.fixture
def access() -> FakeAccess:
    return FakeAccess()


@pytest.fixture
def client(access: FakeAccess) -> Generator[TestClient]:
    app.dependency_overrides[get_content_service] = lambda: ContentService(
        FakeCurriculum(), access, DEFAULT_CONTENT_ROOT
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def _as(user_id: int, role: str) -> None:
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(user_id, role)


def _section_id(task: str) -> int:
    return next(r.id for r in _sections() if r.task == task)


def test_chapters_lists_chapters_and_sections_in_order(client: TestClient) -> None:
    _as(STUDENT, "STUDENT")
    res = client.get("/api/courses/1/chapters")
    assert res.status_code == 200
    body = res.json()
    assert [c["title"] for c in body["chapters"]] == [c[1] for c in CURRICULUM]
    first = body["chapters"][0]["sections"][0]
    assert first["task"] == "1.1" and first["title"] == "AWS 리소스에 대한 보안 액세스 설계"
    assert first["has_content"] and first["page_titles"][-2:] == ["시험 포인트", "정리"]
    assert sum(len(c["sections"]) for c in body["chapters"]) == 14


def test_section_content_splits_pages_and_numbers_figures(client: TestClient) -> None:
    _as(STUDENT, "STUDENT")
    res = client.get(f"/api/sections/{_section_id('3.2')}/content")
    assert res.status_code == 200
    body = res.json()
    assert body["task"] == "3.2" and body["chapter_title"] == "고성능 아키텍처 설계"
    assert body["intro"].startswith("트래픽은")
    page1 = body["pages"][0]
    assert page1["title"] == "1. Auto Scaling 그룹의 구성"
    assert "```mermaid" in page1["markdown"] and not page1["markdown"].startswith("##")
    assert [f["no"] for p in body["pages"] for f in p["figures"]] == ["3-1", "3-2"]
    assert body["prev_section_id"] == _section_id("3.1") and body["next_section_id"] == _section_id("3.3")


def test_first_and_last_sections_have_no_neighbor(client: TestClient) -> None:
    _as(STUDENT, "STUDENT")
    assert client.get(f"/api/sections/{_section_id('1.1')}/content").json()["prev_section_id"] is None
    assert client.get(f"/api/sections/{_section_id('4.4')}/content").json()["next_section_id"] is None


def test_chapters_mark_sections_after_current_as_locked(client: TestClient, access: FakeAccess) -> None:
    _as(STUDENT, "STUDENT")
    # 3.3 학습 중: 3.3까지 열림, 3.4부터 잠김
    access.accessible = {r.id for r in _sections() if (r.chapter_no, r.sort_order) <= (3, 3)}
    sections = [s for c in client.get("/api/courses/1/chapters").json()["chapters"] for s in c["sections"]]
    assert [s["task"] for s in sections if not s["locked"]][-1] == "3.3"
    assert [s["task"] for s in sections if s["locked"]] == ["3.4", "3.5", "4.1", "4.2", "4.3", "4.4"]


def test_locked_section_content_is_rejected(client: TestClient, access: FakeAccess) -> None:
    _as(STUDENT, "STUDENT")
    access.accessible = {_section_id("1.1")}
    assert client.get(f"/api/sections/{_section_id('1.1')}/content").status_code == 200
    res = client.get(f"/api/sections/{_section_id('4.1')}/content")
    assert res.status_code == 403
    assert res.json() == {"code": "CONTENT_SECTION_LOCKED", "message": "이전 섹션을 모두 완료해야 볼 수 있습니다."}


@pytest.mark.parametrize(
    ("user_id", "role", "status"),
    [
        (STUDENT, "STUDENT", 200),
        (OTHER_STUDENT, "STUDENT", 403),
        (INSTRUCTOR, "INSTRUCTOR", 403),  # 강사는 학습하기를 이용할 수 없다(역할 검사)
        (ADMIN, "ADMIN", 403),  # 관리자도 학습하기를 이용할 수 없다(역할 검사)
    ],
)
def test_access_by_role(client: TestClient, user_id: int, role: str, status: int) -> None:
    _as(user_id, role)
    for path in ("/api/courses/1/chapters", f"/api/sections/{_section_id('2.1')}/content"):
        res = client.get(path)
        assert res.status_code == status
        if status == 403:
            expected = "CONTENT_NOT_ENROLLED" if role == "STUDENT" else "AUTH_STUDENT_REQUIRED"
            assert res.json()["code"] == expected


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/api/courses/99/chapters", "CONTENT_COURSE_NOT_FOUND"),
        ("/api/sections/99999/content", "CONTENT_SECTION_NOT_FOUND"),
        ("/api/sections/900/content", "CONTENT_NOT_READY"),
    ],
)
def test_not_found(client: TestClient, path: str, code: str) -> None:
    _as(STUDENT, "STUDENT")
    res = client.get(path)
    assert res.status_code == 404
    assert res.json()["code"] == code


def test_course_without_content_folder_marks_sections_not_ready(client: TestClient) -> None:
    _as(STUDENT, "STUDENT")
    section = client.get("/api/courses/2/chapters").json()["chapters"][0]["sections"][0]
    assert section["has_content"] is False and section["page_titles"] == []


def test_default_content_root_is_repository_content() -> None:
    assert (DEFAULT_CONTENT_ROOT / "aws-saa" / "chapter-3").is_dir()
    assert DEFAULT_CONTENT_ROOT == Path(__file__).resolve().parents[1] / "content"
