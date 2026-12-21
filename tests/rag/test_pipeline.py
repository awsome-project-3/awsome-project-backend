"""2단계: 추출, 청킹, 샘플 파서, 임베딩, 저장소(DB 없음)."""

from collections.abc import Callable
from pathlib import Path

import pytest

from app.domains.rag.pipeline.chunking import (
    DEFAULT_SIZING,
    ChunkSizing,
    ChunkValidationError,
    chunk_document,
    parse_sample_questions,
)
from app.domains.rag.pipeline.embedding import BedrockEmbedder, EmbeddingError, HashEmbedder
from app.domains.rag.pipeline.html_doc import FetchError, clean_html, fetch_aws_doc
from app.domains.rag.pipeline.storage import LocalStorage, StorageError
from app.domains.rag.pipeline.text import estimate_tokens
from tests.rag.fixtures import IAM_HTML, long_html

MAX_TOKENS = DEFAULT_SIZING.max_tokens

SAMPLE = "AWS-Certified-Solutions-Architect-Associate_Sample-Questions.pdf"
GUIDE = "solutions-architect-associate-03.pdf"


def test_clean_html_is_deterministic_and_drops_noise() -> None:
    url = "https://docs.aws.amazon.com/x.html"
    a = clean_html(IAM_HTML.encode(), url)
    assert a == clean_html(IAM_HTML.encode(), url)
    text = a.decode()
    assert "기계 번역" not in text and "highlights" not in text and "주제" not in text
    assert url in text and "<table>" in text


def test_learning_chunks_follow_headings_and_keep_table_header() -> None:
    data = clean_html(IAM_HTML.encode(), "https://docs.aws.amazon.com/x.html")
    chunks = chunk_document(data, document_type="LEARNING_MATERIAL", file_name="a.html", title="IAM", source_url="u",
                            sizing=ChunkSizing(min_section_tokens=0))  # 절 경계 확인용: 병합 끔
    headings = [c.heading for c in chunks]
    assert headings == ["IAM의 보안 모범 사례", "최소 권한 적용", "다중 인증(MFA) 필요"]
    mfa = chunks[-1]
    assert "| 유형 | 설명 |" in mfa.content and "| 가상 MFA | 휴대폰 앱 |" in mfa.content
    assert mfa.metadata["source_url"] == "u" and mfa.metadata["page"] is None
    assert all(c.metadata["token_method"] == "approx_v1" for c in chunks)


def test_long_sections_split_with_overlap_and_repeated_table_header() -> None:
    chunks = chunk_document(long_html().encode(), document_type="LEARNING_MATERIAL", file_name="a.html", title="t", source_url=None)
    assert all(c.token_count <= MAX_TOKENS for c in chunks)
    by_heading: dict[str, list[str]] = {}
    for c in chunks:
        by_heading.setdefault(c.heading or "", []).append(c.content)
    parts = by_heading["절 0"]
    assert len(parts) > 1
    head = parts[1].splitlines()[0]
    assert parts[0].splitlines()[-1].endswith(head) and 0 < estimate_tokens(head) <= DEFAULT_SIZING.overlap_tokens  # 끝 문장 중첩
    table_parts = by_heading["표"]
    assert len(table_parts) > 1 and all(p.startswith("| 열A | 열B |") for p in table_parts)
    # 절 사이에는 중첩이 없다
    assert not set(by_heading["절 0"][-1].splitlines()) & set(by_heading["절 1"][0].splitlines())


def test_short_sections_merge_into_next() -> None:
    long_body = " ".join(f"문장{i}입니다." for i in range(60))
    html = (
        "<html><body><main><h1>문서</h1>"
        "<h2>짧은 절</h2><p>한 줄 설명.</p>"
        f"<h2>긴 절</h2><p>{long_body}</p>"
        "<h2>끝 절</h2><p>마지막 한 줄.</p>"
        "</main></body></html>"
    ).encode()
    chunks = chunk_document(html, document_type="LEARNING_MATERIAL", file_name="a.html", title="t", source_url=None)
    assert [c.heading for c in chunks] == ["긴 절"]
    content = chunks[0].content
    assert content.startswith("[짧은 절]\n한 줄 설명.") and content.endswith("[끝 절]\n마지막 한 줄.")
    assert chunks[0].metadata["merged_headings"] == ["짧은 절", "끝 절"]
    assert chunks[0].metadata["sizing"] == DEFAULT_SIZING.as_metadata()
    # 병합을 끄면 절마다 청크
    off = chunk_document(html, document_type="LEARNING_MATERIAL", file_name="a.html", title="t", source_url=None,
                         sizing=ChunkSizing(min_section_tokens=0))
    assert [c.heading for c in off] == ["짧은 절", "긴 절", "끝 절"]


def test_invalid_sizing_rejected() -> None:
    with pytest.raises(ValueError):
        ChunkSizing(target_tokens=600, max_tokens=500)
    with pytest.raises(ValueError):
        ChunkSizing(target_tokens=400, overlap_tokens=400)


def test_text_without_sentence_breaks_is_still_split() -> None:
    blob = " ".join(f"단어{i}" for i in range(3000))
    html = f"<html><body><main><h2>x</h2><p>{blob}</p></main></body></html>".encode()
    chunks = chunk_document(html, document_type="LEARNING_MATERIAL", file_name="a.html", title="t", source_url=None)
    assert len(chunks) > 1 and all(c.token_count <= MAX_TOKENS for c in chunks)


def test_empty_html_is_rejected() -> None:
    with pytest.raises(FetchError):
        clean_html(b"<html><body><div id='main-col-body'>  </div></body></html>", "https://x")
    with pytest.raises(ChunkValidationError):
        chunk_document(b"<html><body><main></main></body></html>", document_type="LEARNING_MATERIAL", file_name="a.html", title="t", source_url=None)


def test_fetch_rejects_other_hosts() -> None:
    with pytest.raises(FetchError):
        fetch_aws_doc("https://example.com/a.html", "docs.aws.amazon.com")
    with pytest.raises(FetchError):
        fetch_aws_doc("http://docs.aws.amazon.com/a.html", "docs.aws.amazon.com")


def test_sample_parser_ten_questions(pdf_path: Callable[[str], Path]) -> None:
    questions = parse_sample_questions(pdf_path(SAMPLE).read_bytes())
    assert [q["question_no"] for q in questions] == list(range(1, 11))
    multi = {q["question_no"] for q in questions if len(q["correct_answers"]) > 1}
    assert multi == {1, 5, 8}
    for q in questions:
        assert set(q["correct_answers"]) <= set(q["options"])
        assert len(q["options"]) == (5 if q["question_no"] in multi else 4)
        assert q["question"] and q["explanation"]
        assert 1 <= q["question_page"] <= 6 and 7 <= q["answer_page"] <= 8
    q1 = questions[0]
    assert q1["correct_answers"] == ["A", "B"] and "프라이빗 서브넷" in q1["situation"]


def test_sample_chunks_hide_answers_from_content(pdf_path: Callable[[str], Path]) -> None:
    chunks = chunk_document(pdf_path(SAMPLE).read_bytes(), document_type="SAMPLE_QUESTION", file_name="s.pdf", title="샘플", source_url=None)
    assert len(chunks) == 10
    single = sum(1 for c in chunks if c.metadata["question_type"] == "MULTIPLE_CHOICE")
    assert single == 7
    first = chunks[0]
    assert first.metadata["correct_answers"] == ["A", "B"] and first.metadata["source_year"] == 2022
    assert "정답" not in first.content and first.metadata["explanation"] not in first.content
    assert "A) " not in first.embed_text  # 상황·질문만 임베딩


def test_sample_parser_rejects_broken_numbering(pdf_path: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    from app.domains.rag.pipeline import chunking, pdf_doc

    pages = pdf_doc.extract_pages(pdf_path(SAMPLE).read_bytes())
    pages[0] = pages[0].replace("2) 한 솔루션스", "1) 한 솔루션스")
    monkeypatch.setattr(chunking, "extract_pages", lambda _d: pages)
    with pytest.raises(ChunkValidationError):
        parse_sample_questions(b"%PDF-")


def test_exam_guide_keeps_domains_and_tasks(pdf_path: Callable[[str], Path]) -> None:
    chunks = chunk_document(pdf_path(GUIDE).read_bytes(), document_type="EXAM_GUIDE", file_name="g.pdf", title="가이드", source_url="u")
    tasks = {c.metadata["task_no"] for c in chunks if c.metadata["task_no"]}
    assert len(tasks) == 14
    assert {c.metadata["domain_no"] for c in chunks if c.metadata["domain_no"]} == {1, 2, 3, 4}
    assert not any("....." in c.content for c in chunks)  # 목차 제거
    overview = next(c for c in chunks if c.heading == "내용 개요")
    assert "30%" in overview.content and "20%" in overview.content
    assert all(c.metadata["page"] for c in chunks)


def test_hash_embedder_is_deterministic_and_normalized() -> None:
    emb = HashEmbedder(dim=1024)
    a, b = emb.embed(["최소 권한 IAM", "최소 권한 IAM"])
    assert a == b and len(a) == 1024
    assert abs(sum(v * v for v in a) - 1.0) < 1e-9


class _FakeBody:
    def __init__(self, payload: bytes) -> None:
        self._p = payload

    def read(self) -> bytes:
        return self._p


class _FakeBedrock:
    def __init__(self, dim: int, fail_times: int = 0, code: str = "ThrottlingException") -> None:
        self.dim, self.fail_times, self.code, self.calls = dim, fail_times, code, 0

    def invoke_model(self, **kwargs: object) -> dict[str, object]:
        import json

        self.calls += 1
        if self.calls <= self.fail_times:
            err = Exception("boom")
            err.response = {"Error": {"Code": self.code}}  # type: ignore[attr-defined]
            raise err
        self.last_body = json.loads(kwargs["body"])  # type: ignore[arg-type]
        return {"body": _FakeBody(json.dumps({"embedding": [0.1] * self.dim}).encode())}


def test_bedrock_embedder_retries_transient(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("time.sleep", lambda _s: None)
    client = _FakeBedrock(dim=8, fail_times=2)
    emb = BedrockEmbedder("amazon.titan-embed-text-v2:0", 8, "ap-northeast-2", max_retries=2, client=client)
    assert len(emb.embed(["x"])[0]) == 8 and client.calls == 3
    assert client.last_body == {"inputText": "x", "dimensions": 8, "normalize": True}


def test_bedrock_embedder_fails_fast_on_permission_error() -> None:
    client = _FakeBedrock(dim=8, fail_times=5, code="AccessDeniedException")
    emb = BedrockEmbedder("m", 8, "r", max_retries=2, client=client)
    with pytest.raises(EmbeddingError) as info:
        emb.embed(["x"])
    assert not info.value.transient and client.calls == 1


def test_bedrock_dimension_mismatch_is_error() -> None:
    emb = BedrockEmbedder("m", 16, "r", client=_FakeBedrock(dim=16))
    emb.dim = 32
    with pytest.raises(EmbeddingError):
        emb.embed(["x"])


def test_local_storage_blocks_path_escape(tmp_path: Path) -> None:
    store = LocalStorage(str(tmp_path))
    store.put("raw/1/a.pdf", b"x", "application/pdf")
    assert store.get("raw/1/a.pdf") == b"x"
    with pytest.raises(StorageError):
        store.put("../evil", b"x", "text/plain")


def test_token_estimate() -> None:
    assert estimate_tokens("최소 권한") == 2
    assert estimate_tokens("IAM policy") == 2
