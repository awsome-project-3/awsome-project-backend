"""검색 서비스: 권한, 범위(완료 단원 + 현재 단원), 문서 유형 격리, 시험 중 차단, 임계값."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.rag_config import Settings
from app.domains.rag.pipeline.embedding import EmbeddingError, HashEmbedder
from app.domains.rag.pipeline.html_doc import clean_html
from app.domains.rag.pipeline.storage import LocalStorage
from app.domains.rag.search_service import SearchError, SearchQuery, SearchService
from app.domains.rag.search_settings import SearchSettings
from app.domains.rag.service import DocumentInput, IngestionService
from tests.rag.fixtures import IAM_HTML, RDS_HTML, VPC_HTML

SAMPLE = "AWS-Certified-Solutions-Architect-Associate_Sample-Questions.pdf"
GUIDE = "solutions-architect-associate-03.pdf"
TUTOR = "tutor-agent"


class SwitchableEmbedder(HashEmbedder):
    down = False

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.down:
            raise EmbeddingError("bedrock ServiceUnavailableException", transient=True)
        return super().embed(texts)


def _user(s: Session, login: str, role: str) -> int:
    return s.execute(
        text(
            "INSERT INTO users (role_id, login_id, password_hash, display_name) "
            "SELECT id, :l, 'x', :l FROM roles WHERE code = :r RETURNING id"
        ),
        {"l": login, "r": role},
    ).scalar_one()


def _section(sf: sessionmaker[Session], course_id: int, chapter_no: int, order: int) -> int:
    with sf() as s:
        return s.execute(
            text(
                "SELECT s.id FROM sections s JOIN chapters c ON c.id=s.chapter_id "
                "WHERE c.course_id=:c AND c.chapter_no=:n AND s.sort_order=:o"
            ),
            {"c": course_id, "n": chapter_no, "o": order},
        ).scalar_one()


@pytest.fixture
def env(
    session_factory: sessionmaker[Session], settings: Settings, seeded: dict[str, int]
) -> Iterator[dict[str, object]]:
    ids = dict(seeded)
    with session_factory.begin() as s:
        ids["student"] = _user(s, "student", "STUDENT")
        ids["outsider"] = _user(s, "outsider", "STUDENT")
        ids["other_instructor"] = _user(s, "other-instructor", "INSTRUCTOR")
        s.execute(text("INSERT INTO enrollments (user_id, course_id) VALUES (:u, :c)"), {"u": ids["student"], "c": ids["course_id"]})
    embedder = SwitchableEmbedder(dim=1024)
    ingestion = IngestionService(session_factory, LocalStorage(settings.rag_local_storage_dir), embedder, settings)
    # hash 임베딩 점수는 Titan과 분포가 달라 하한을 끈다. 하한은 test_threshold_filters_low_scores에서 따로 본다.
    search_settings = SearchSettings(min_score=0.0)
    service = SearchService(session_factory, embedder, search_settings)
    yield {"ids": ids, "ingestion": ingestion, "search": service, "settings": search_settings, "embedder": embedder, "sf": session_factory}


def load_corpus(env: dict[str, object], pdf_path: Callable[[str], Path] | None = None) -> None:
    ids, svc, sf = env["ids"], env["ingestion"], env["sf"]  # type: ignore[assignment]
    docs = [
        (IAM_HTML, "IAM 보안 모범 사례", 1, 1, "https://docs.aws.amazon.com/iam.html"),
        (VPC_HTML, "VPC 보안 모범 사례", 1, 2, "https://docs.aws.amazon.com/vpc.html"),
        (RDS_HTML, "RDS Multi-AZ", 2, 2, "https://docs.aws.amazon.com/rds.html"),
    ]
    for html, title, ch, order, url in docs:
        doc = DocumentInput(
            course_id=ids["course_id"], document_type="LEARNING_MATERIAL", title=title, source_type="AWS_DOC",
            chapter_id=ids[f"chapter{ch}"], section_id=_section(sf, ids["course_id"], ch, order), source_url=url,
        )
        reg = svc.register_and_upload(doc, clean_html(html.encode(), url), "page.html", ids["admin"], "text/html")
        assert svc.process_object(reg.s3_key).result == "SUCCEEDED"
    if pdf_path is not None:
        for name, dtype, url in ((GUIDE, "EXAM_GUIDE", "https://docs.aws.amazon.com/g.pdf"), (SAMPLE, "SAMPLE_QUESTION", None)):
            doc = DocumentInput(
                course_id=ids["course_id"], document_type=dtype, title=name, source_type="AWS_DOC",
                chapter_id=ids["chapter1"], section_id=_section(sf, ids["course_id"], 1, 1), source_url=url,
            )
            reg = svc.register_and_upload(doc, pdf_path(name).read_bytes(), name, ids["admin"], "application/pdf")
            assert svc.process_object(reg.s3_key).result == "SUCCEEDED"


def run(env: dict[str, object], user: str | int, caller: str = TUTOR, **query: object):
    ids, service = env["ids"], env["search"]
    user_id = ids[user] if isinstance(user, str) else user  # type: ignore[index]
    q = SearchQuery(course_id=query.pop("course_id", ids["course_id"]), **query)  # type: ignore[arg-type,index]
    return service.search(q, user_id, caller)  # type: ignore[attr-defined]


def denied(env: dict[str, object], user: str | int, caller: str = TUTOR, **query: object) -> str:
    with pytest.raises(SearchError) as exc:
        run(env, user, caller, **query)
    return exc.value.code


def complete(sf: sessionmaker[Session], user_id: int, chapter_id: int) -> None:
    with sf.begin() as s:
        s.execute(
            text("INSERT INTO chapter_progress (user_id, chapter_id, status, completed_at) VALUES (:u, :c, 'COMPLETED', now())"),
            {"u": user_id, "c": chapter_id},
        )


def test_learn_returns_cited_chunk_from_current_chapter(env: dict[str, object]) -> None:
    load_corpus(env)
    ids = env["ids"]
    out = run(env, "student", purpose="LEARN", query="IAM에서 최소 권한을 적용하려면?", chapter_id=ids["chapter1"])  # type: ignore[index]
    assert out.status == "OK"
    top = out.results[0]
    assert top.title == "IAM 보안 모범 사례" and top.heading == "최소 권한 적용"
    assert top.source_url == "https://docs.aws.amazon.com/iam.html" and top.chunk_id > 0 and top.example is None
    assert all(r.chapter_id == ids["chapter1"] for r in out.results)  # type: ignore[index]


def test_learn_scope_is_completed_plus_current(env: dict[str, object]) -> None:
    load_corpus(env)
    ids, sf = env["ids"], env["sf"]
    q = {"purpose": "LEARN", "query": "Multi-AZ 장애 조치 IAM 최소 권한", "top_k": 20}
    # 완료 단원이 없으면 현재 단원이 필요하다.
    assert denied(env, "student", **q) == "INVALID_SCOPE"
    # 현재 단원 2만: 1단원(IAM, VPC)은 보이지 않는다.
    only_current = run(env, "student", chapter_id=ids["chapter2"], **q)  # type: ignore[index]
    assert {r.chapter_id for r in only_current.results} == {ids["chapter2"]}  # type: ignore[index]
    # 1단원 완료 후 현재 단원 2: 이전 단원 내용도 근거로 쓴다(이슈 #2).
    complete(sf, ids["student"], ids["chapter1"])  # type: ignore[arg-type,index]
    both = run(env, "student", chapter_id=ids["chapter2"], **q)  # type: ignore[index]
    assert {r.chapter_id for r in both.results} == {ids["chapter1"], ids["chapter2"]}  # type: ignore[index]
    # 관리자는 진도 제한이 없다.
    admin = run(env, "admin", **q)
    assert {r.chapter_id for r in admin.results} == {ids["chapter1"], ids["chapter2"]}  # type: ignore[index]


def test_section_filter(env: dict[str, object]) -> None:
    load_corpus(env)
    ids, sf = env["ids"], env["sf"]
    sec = _section(sf, ids["course_id"], 1, 2)  # type: ignore[arg-type,index]
    out = run(env, "student", purpose="LEARN", query="트래픽 보호", chapter_id=ids["chapter1"], section_id=sec)  # type: ignore[index]
    assert out.results and {r.section_id for r in out.results} == {sec}


def test_scope_and_enrollment_checks(env: dict[str, object]) -> None:
    load_corpus(env)
    ids, sf = env["ids"], env["sf"]
    base = {"purpose": "LEARN", "query": "IAM", "chapter_id": ids["chapter1"]}  # type: ignore[index]
    assert denied(env, "outsider", **base) == "NOT_ENROLLED"
    assert denied(env, "student", **{**base, "chapter_id": ids["other_chapter_id"]}) == "INVALID_SCOPE"  # type: ignore[index]
    wrong_section = _section(sf, ids["course_id"], 2, 1)  # type: ignore[arg-type,index]
    assert denied(env, "student", **{**base, "section_id": wrong_section}) == "INVALID_SCOPE"
    assert denied(env, "student", **{**base, "section_id": wrong_section, "chapter_id": None}) == "INVALID_SCOPE"
    assert denied(env, "student", course_id=ids["other_course_id"], purpose="LEARN", query="IAM") == "NOT_ENROLLED"  # type: ignore[index]
    assert denied(env, "other_instructor", **base) == "NOT_COURSE_INSTRUCTOR"
    assert run(env, "instructor", **base).status == "OK"
    assert denied(env, 999999, **base) == "USER_NOT_ALLOWED"
    assert denied(env, "student", course_id=999999, purpose="LEARN", query="IAM") == "COURSE_NOT_FOUND"
    assert denied(env, "student", purpose="NOPE", query="IAM") == "INVALID_PURPOSE"
    assert denied(env, "student", purpose="LEARN", query="  ") == "INVALID_QUERY"


def test_practice_evidence_limited_to_completed_chapters(env: dict[str, object]) -> None:
    load_corpus(env)
    ids, sf = env["ids"], env["sf"]
    q = {"purpose": "PRACTICE_EVIDENCE", "query": "DB 장애 시 대기 인스턴스로 전환하려면?"}
    assert denied(env, "student", **q) == "CHAPTER_NOT_COMPLETED"
    complete(sf, ids["student"], ids["chapter1"])  # type: ignore[arg-type,index]
    assert denied(env, "student", chapter_id=ids["chapter2"], **q) == "CHAPTER_NOT_COMPLETED"  # type: ignore[index]
    out = run(env, "student", **q)
    assert out.results and all(r.chapter_id == ids["chapter1"] for r in out.results)  # type: ignore[index]  # RDS(2단원) 제외
    admin = run(env, "admin", **q)  # 관리자 사전 문제 풀: 완료 조건 없음
    assert any(r.chapter_id == ids["chapter2"] for r in admin.results)  # type: ignore[index]


def test_document_type_isolation(env: dict[str, object], pdf_path: Callable[[str], Path]) -> None:
    load_corpus(env, pdf_path)
    ids, sf = env["ids"], env["sf"]
    learn = run(env, "admin", purpose="LEARN", query="NAT 게이트웨이 프라이빗 서브넷 패치 다운로드 정답", top_k=20)
    assert all(r.title not in (GUIDE, SAMPLE) for r in learn.results)  # 샘플·가이드 누출 0건
    info = run(env, "student", purpose="EXAM_INFO", query="시험 영역별 비중은?", chapter_id=ids["chapter1"])  # type: ignore[index]
    assert info.status == "OK" and {r.title for r in info.results} == {GUIDE}
    assert any("30%" in r.content for r in info.results)
    # 가이드는 1.1에 저장돼 있지만 강의 공통 자료다. 다른 단원·섹션을 지정해도 찾고, 저장 위치는 노출하지 않는다.
    other_sec = _section(sf, ids["course_id"], 2, 1)  # type: ignore[arg-type,index]
    other = run(env, "student", purpose="EXAM_INFO", query="시험 영역별 비중은?", chapter_id=ids["chapter2"], section_id=other_sec)  # type: ignore[index]
    assert other.status == "OK" and {r.title for r in other.results} == {GUIDE}
    assert all(r.chapter_id is None and r.section_id is None for r in other.results)
    # 1.1 섹션 학습 검색에 가이드·샘플이 섞이지 않는다.
    sec11 = _section(sf, ids["course_id"], 1, 1)  # type: ignore[arg-type,index]
    learn11 = run(env, "student", purpose="LEARN", query="시험 영역 비중 샘플 문항", chapter_id=ids["chapter1"], section_id=sec11, top_k=20)  # type: ignore[index]
    assert all(r.title not in (GUIDE, SAMPLE) for r in learn11.results)


def test_generation_example_only_for_question_generator_and_not_during_exam(
    env: dict[str, object], pdf_path: Callable[[str], Path]
) -> None:
    load_corpus(env, pdf_path)
    ids, sf = env["ids"], env["sf"]
    q = {"purpose": "GENERATION_EXAMPLE", "query": "프라이빗 서브넷 인스턴스의 인터넷 패치", "top_k": 2}
    assert denied(env, "student", **q) == "PURPOSE_NOT_ALLOWED"
    ok = run(env, "admin", caller="question-generator", **q)
    assert ok.status == "OK" and len(ok.results) == 2
    ex = ok.results[0].example
    assert ex is not None and ex["question_no"] == 1 and ex["correct_answers"] == ["A", "B"] and ex["explanation"]

    with sf.begin() as s:  # type: ignore[attr-defined]
        exam_id = s.execute(
            text(
                "INSERT INTO exams (course_id, created_by, title, question_count, time_limit_min, status) "
                "VALUES (:c, :u, '모의고사', 10, 30, 'PUBLISHED') RETURNING id"
            ),
            {"c": ids["course_id"], "u": ids["admin"]},  # type: ignore[index]
        ).scalar_one()
        s.execute(
            text("INSERT INTO exam_sessions (id, exam_id, user_id, status, expires_at) VALUES (:i, :e, :u, 'IN_PROGRESS', :x)"),
            {"i": str(uuid4()), "e": exam_id, "u": ids["student"], "x": datetime.now(UTC) + timedelta(minutes=30)},  # type: ignore[index]
        )
    assert denied(env, "student", caller="question-generator", **q) == "EXAM_IN_PROGRESS"
    # 학습 질문은 시험 중에도 허용한다(정답 답변 차단은 하네스 EXAM-ANSWER).
    assert run(env, "student", purpose="LEARN", query="IAM", chapter_id=ids["chapter1"]).status in ("OK", "NO_EVIDENCE")  # type: ignore[index]


def test_expired_exam_session_does_not_block(env: dict[str, object], pdf_path: Callable[[str], Path]) -> None:
    load_corpus(env, pdf_path)
    ids, sf = env["ids"], env["sf"]
    with sf.begin() as s:  # type: ignore[attr-defined]
        exam_id = s.execute(
            text(
                "INSERT INTO exams (course_id, created_by, title, question_count, time_limit_min) "
                "VALUES (:c, :u, '모의고사', 10, 30) RETURNING id"
            ),
            {"c": ids["course_id"], "u": ids["admin"]},  # type: ignore[index]
        ).scalar_one()
        s.execute(
            text("INSERT INTO exam_sessions (id, exam_id, user_id, status, expires_at) VALUES (:i, :e, :u, 'IN_PROGRESS', :x)"),
            {"i": str(uuid4()), "e": exam_id, "u": ids["admin"], "x": datetime.now(UTC) - timedelta(minutes=1)},  # type: ignore[index]
        )
    out = run(env, "admin", caller="question-generator", purpose="GENERATION_EXAMPLE", query="패치", top_k=1)
    assert out.status == "OK"


def test_no_evidence_and_embedding_failure(env: dict[str, object]) -> None:
    ids, embedder = env["ids"], env["embedder"]
    q = {"purpose": "LEARN", "query": "요리 레시피", "chapter_id": ids["chapter1"]}  # type: ignore[index]
    out = run(env, "student", **q)
    assert out.status == "NO_EVIDENCE" and out.results == []
    embedder.down = True  # type: ignore[attr-defined]
    assert denied(env, "student", **q) == "EMBEDDING_UNAVAILABLE"


def test_threshold_filters_low_scores(env: dict[str, object]) -> None:
    load_corpus(env)
    ids, settings = env["ids"], env["settings"]
    assert SearchSettings().min_score == 0.25  # 기본 하한(Titan 실측 기반)
    settings.min_score = 0.99  # type: ignore[attr-defined]
    out = run(env, "student", purpose="LEARN", query="Azure VM 생성 방법", chapter_id=ids["chapter1"])  # type: ignore[index]
    assert out.status == "NO_EVIDENCE"


def test_other_model_vectors_are_not_mixed(env: dict[str, object]) -> None:
    load_corpus(env)
    ids, sf = env["ids"], env["sf"]
    with sf.begin() as s:  # type: ignore[attr-defined]
        s.execute(text("UPDATE chunk_embeddings SET model='other-model'"))
    out = run(env, "student", purpose="LEARN", query="IAM 최소 권한", chapter_id=ids["chapter1"])  # type: ignore[index]
    assert out.status == "NO_EVIDENCE"
