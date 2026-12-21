"""문서 유형별 청킹: LEARNING_MATERIAL(HTML/PDF), EXAM_GUIDE(PDF), SAMPLE_QUESTION(PDF)."""

import re
from dataclasses import dataclass, field
from typing import Any

from app.domains.rag.pipeline.html_doc import Block, read_blocks
from app.domains.rag.pipeline.pdf_doc import extract_pages
from app.domains.rag.pipeline.text import TOKEN_METHOD, collapse_spaces, estimate_tokens

CHUNKER_VERSION = "chunker_v2"
UNIT_MAX_TOKENS = 200  # 문장 단위로 쪼갤 때 한 단위의 최대 크기
HEADING_MAX = 200  # document_chunks.heading VARCHAR(200)


@dataclass(frozen=True)
class ChunkSizing:
    """LEARNING_MATERIAL 크기 규칙(approx_v1 토큰). EXAM_GUIDE·SAMPLE_QUESTION은 구조로 나누므로 사용하지 않는다.

    - max_tokens: 절이 이 값을 넘을 때만 나눈다
    - target_tokens: 나눌 때 조각 목표 크기
    - overlap_tokens: 이웃 조각과 겹치는 최대 크기(문장 단위로만 겹친다)
    - min_section_tokens: 이보다 짧은 절은 다음 절(마지막이면 이전 절)에 합친다
    """

    target_tokens: int = 400
    max_tokens: int = 500
    overlap_tokens: int = 50
    min_section_tokens: int = 50

    def __post_init__(self) -> None:
        if not (0 < self.target_tokens <= self.max_tokens) or not (0 <= self.overlap_tokens < self.target_tokens):
            raise ValueError(f"잘못된 청크 크기 설정: {self}")

    def as_metadata(self) -> dict[str, int]:
        return {
            "target": self.target_tokens,
            "max": self.max_tokens,
            "overlap": self.overlap_tokens,
            "min_section": self.min_section_tokens,
        }


DEFAULT_SIZING = ChunkSizing()


class ChunkValidationError(ValueError):
    """추출한 내용이 문서 유형별 품질 검사를 통과하지 못하면 발생한다."""


@dataclass
class Chunk:
    heading: str | None
    content: str
    embed_text: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def token_count(self) -> int:
        return estimate_tokens(self.content)


# --------------------------------------------------------------------------- 공통 분할


@dataclass
class _Unit:
    text: str
    table_header: str | None = None  # 표 조각이면 반복할 열 제목 행

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)


def _split_long_text(text: str) -> list[str]:
    if estimate_tokens(text) <= UNIT_MAX_TOKENS:
        return [text]
    sentences = re.split(r"(?<=[.?!다])\s+|\n", text)
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        if not sentence:
            continue
        candidate = f"{current} {sentence}".strip()
        if current and estimate_tokens(candidate) > UNIT_MAX_TOKENS:
            pieces.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        pieces.append(current)
    return [part for piece in pieces for part in _hard_split(piece)]


def _hard_split(text: str) -> list[str]:
    """문장 경계가 없는 텍스트의 대체 분할: 공백 기준으로 나눈다."""
    if estimate_tokens(text) <= UNIT_MAX_TOKENS:
        return [text]
    parts: list[str] = []
    current: list[str] = []
    for word in text.split(" "):
        if current and estimate_tokens(" ".join([*current, word])) > UNIT_MAX_TOKENS:
            parts.append(" ".join(current))
            current = []
        current.append(word)
    if current:
        parts.append(" ".join(current))
    return parts


def _table_units(rows: list[list[str]]) -> list[_Unit]:
    def render(cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    header = render(rows[0])
    body = [render(r) for r in rows[1:]]
    if not body:
        return [_Unit(header)]
    return [_Unit(line, table_header=header) for line in body]


_SENTENCE_SPLIT = re.compile(r"(?<=[.?!다])\s+")


def _tail_sentences(text: str, budget: int) -> str:
    """text 끝에서부터 budget 토큰 안에 들어가는 문장들."""
    picked: list[str] = []
    for sentence in reversed([x for x in _SENTENCE_SPLIT.split(text) if x]):
        if estimate_tokens(" ".join([sentence, *picked])) > budget:
            break
        picked.insert(0, sentence)
    return " ".join(picked)


def _pack(units: list[_Unit], sizing: ChunkSizing) -> list[str]:
    """단위들을 target_tokens 안팎 크기의 조각으로 묶고, 이웃 조각과 최대 overlap_tokens만큼 겹친다.

    표 조각은 조각마다 열 제목 행을 다시 붙인다. 중첩은 같은 절 안에서만 생긴다.
    """
    total = sum(u.tokens for u in units)
    if total <= sizing.max_tokens:
        return [_render(units)]
    pieces: list[str] = []
    current: list[_Unit] = []
    tokens = 0
    for unit in units:
        if current and tokens + unit.tokens > sizing.target_tokens:
            pieces.append(_render(current))
            overlap: list[_Unit] = []
            carried = 0
            for prev in reversed(current):
                if carried + prev.tokens > sizing.overlap_tokens:
                    # 단위가 통째로 안 들어가면 끝 문장들만 넘긴다(표 행은 자르지 않음)
                    tail = "" if prev.table_header else _tail_sentences(prev.text, sizing.overlap_tokens - carried)
                    if tail:
                        overlap.insert(0, _Unit(tail))
                        carried += estimate_tokens(tail)
                    break
                overlap.insert(0, prev)
                carried += prev.tokens
            current, tokens = overlap, carried
        current.append(unit)
        tokens += unit.tokens
    if current:
        pieces.append(_render(current))
    return pieces


def _render(units: list[_Unit]) -> str:
    lines: list[str] = []
    active_header: str | None = None
    for unit in units:
        if unit.table_header and unit.table_header != active_header:
            lines.append(unit.table_header)
            active_header = unit.table_header
        elif not unit.table_header:
            active_header = None
        lines.append(unit.text)
    return "\n".join(lines)


# --------------------------------------------------------------------------- LEARNING_MATERIAL (HTML)


def _merge_short_sections(
    sections: list[tuple[list[str], list[_Unit]]], min_tokens: int
) -> list[tuple[list[str], list[_Unit], list[str]]]:
    """짧은 절을 다음 절 앞에 붙인다(마지막 절이면 이전 절 뒤). 붙인 절의 제목은 본문에 [제목]으로 남긴다."""
    out: list[tuple[list[str], list[_Unit], list[str]]] = []
    carry: list[_Unit] = []
    carried_headings: list[str] = []
    for i, (path, units) in enumerate(sections):
        # 앞에서 넘어온 짧은 절까지 합쳐 기준을 넘으면 여기서 끊는다(짧은 절이 연달아 전부 뭉치지 않도록)
        tokens = sum(u.tokens for u in carry) + sum(u.tokens for u in units)
        is_last = i == len(sections) - 1
        label = path[-1] if path else ""
        if tokens < min_tokens and not is_last:
            carry += ([_Unit(f"[{label}]")] if label else []) + units
            carried_headings.append(label)
            continue
        if tokens < min_tokens and is_last and out and not carry:
            prev_path, prev_units, prev_merged = out[-1]
            out[-1] = (prev_path, prev_units + ([_Unit(f"[{label}]")] if label else []) + units, [*prev_merged, label])
            continue
        out.append((path, carry + units, carried_headings))
        carry, carried_headings = [], []
    return out


def chunk_learning_html(
    data: bytes, title: str, source_url: str | None, sizing: ChunkSizing = DEFAULT_SIZING
) -> list[Chunk]:
    page_title, blocks = read_blocks(data)
    doc_title = title or page_title
    sections: list[tuple[list[str], list[Block]]] = []
    path: list[tuple[int, str]] = []
    current: list[Block] = []

    def flush() -> None:
        if current:
            sections.append(([h for _, h in path], list(current)))

    for block in blocks:
        if block.kind == "heading":
            flush()
            current.clear()
            path = [p for p in path if p[0] < block.level] + [(block.level, block.text)]
        else:
            current.append(block)
    flush()

    unit_sections: list[tuple[list[str], list[_Unit]]] = []
    for heading_path, section_blocks in sections:
        units: list[_Unit] = []
        for block in section_blocks:
            if block.kind == "table":
                units.extend(_table_units(block.rows))
            else:
                units.extend(_Unit(t) for t in _split_long_text(block.text))
        if units:
            unit_sections.append((heading_path, units))

    chunks: list[Chunk] = []
    for heading_path, units, merged in _merge_short_sections(unit_sections, sizing.min_section_tokens):
        heading = heading_path[-1] if heading_path else doc_title
        pieces = _pack(units, sizing)
        for i, piece in enumerate(pieces, start=1):
            chunks.append(
                Chunk(
                    heading=heading[:HEADING_MAX],
                    content=piece,
                    embed_text=f"{doc_title}\n{' > '.join(heading_path)}\n{piece}",
                    metadata={
                        "source_url": source_url,
                        "page": None,
                        "heading_path": heading_path,
                        "part": i,
                        "parts": len(pieces),
                        **({"merged_headings": merged} if merged else {}),
                    },
                )
            )
    if not chunks:
        raise ChunkValidationError("본문 없음: 추출된 텍스트 블록이 없다")
    return _finalize(chunks, sizing)


# --------------------------------------------------------------------------- PDF 공통


_BULLET = re.compile(r"^(•|-|\d{1,2}\)|[A-E]\))\s*")
_SENTENCE_END = (".", ":", "?", "!")


def _reflow(
    lines: list[tuple[int, str]], is_break: Any, standalone: Any = lambda _s: False
) -> list[tuple[int, str]]:
    """PDF에서 줄바꿈된 줄을 이어 붙인다. pypdf는 단어 경계의 줄 끝 공백을 남긴다.

    is_break(line): 이 줄은 새 문단을 시작한다. standalone(line): 이 줄 뒤에는 아무것도 붙이지 않는다.
    """
    out: list[tuple[int, str]] = []
    for page, raw in lines:
        if not raw.strip():
            out.append((page, ""))
            continue
        stripped = raw.strip()
        prev_text = out[-1][1].strip() if out else ""
        if (
            prev_text
            and not is_break(stripped)
            and not standalone(prev_text)
            and not prev_text.endswith(_SENTENCE_END)
        ):
            prev_page, prev = out[-1]
            joiner = " " if prev.endswith(" ") or raw.startswith(" ") else ""
            out[-1] = (prev_page, prev + joiner + raw.rstrip("\n"))
        else:
            out.append((page, raw.rstrip("\n")))
    return [(p, collapse_spaces(t)) for p, t in out]


# --------------------------------------------------------------------------- EXAM_GUIDE


_TOC_LINE = re.compile(r"^(.*?)\s*\.{3,}\s*([0-9]+|[ivxlc]+)\s*$")
_GUIDE_TOP = {
    "서론",
    "대상 응시자 설명",
    "시험 콘텐츠",
    "내용 개요",
    "서비스 참조",
    "기술 및 개념",
    "시험에서 언급되는 AWS 서비스",
    "범위 내 AWS 서비스",
    "범위 외 AWS 서비스",
    "설문 조사",
}
_GUIDE_INLINE_SUBHEADINGS = {"범위 내 AWS 서비스", "범위 외 AWS 서비스"}
_DOMAIN = re.compile(r"^콘텐츠 도메인 (\d): ")
_TASK = re.compile(r"^작업 (\d\.\d): ")
EXPECTED_TASKS = {"1.1", "1.2", "1.3", "2.1", "2.2", "3.1", "3.2", "3.3", "3.4", "3.5", "4.1", "4.2", "4.3", "4.4"}


def chunk_exam_guide(
    data: bytes, title: str, source_url: str | None, sizing: ChunkSizing = DEFAULT_SIZING
) -> list[Chunk]:
    pages = extract_pages(data)
    toc_titles: set[str] = set()
    toc_pages: set[int] = set()
    for i, page in enumerate(pages):
        matches = [_TOC_LINE.match(line.strip()) for line in page.splitlines()]
        hits = [m for m in matches if m]
        if "Table of Contents" in page or len(hits) >= 3:
            toc_pages.add(i)
            toc_titles.update(collapse_spaces(m.group(1)) for m in hits)
    if not toc_titles:
        raise ChunkValidationError("시험 안내서: 목차를 찾지 못했다")
    first_body = max(toc_pages) + 1

    lines: list[tuple[int, str]] = []
    for i in range(first_body, len(pages)):
        page_lines = pages[i].splitlines()
        if page_lines and "시험 안내서" in page_lines[0] and page_lines[0].startswith("AWS Certified"):
            page_lines = page_lines[1:]
        if page_lines and re.search(r"\s(\d+|[ivxlc]+)\s*$", page_lines[-1]):
            page_lines = page_lines[:-1]  # 꼬리말: '<절 제목> <쪽 번호>'
        lines.extend((i + 1, line) for line in page_lines)

    def is_heading(text: str) -> bool:
        return collapse_spaces(text) in toc_titles

    flowed = _reflow(
        lines,
        lambda s: bool(_BULLET.match(s)) or is_heading(s) or s.startswith("관련 "),
        standalone=is_heading,
    )

    sections: list[dict[str, Any]] = []
    top: str | None = None
    for page, text in flowed:
        if not text:
            continue
        if not text.startswith("•") and is_heading(text):
            if text in _GUIDE_TOP or _DOMAIN.match(text) or top is None:
                top, path = text, [text]
            elif top in _GUIDE_INLINE_SUBHEADINGS and sections:
                # 서비스 목록의 분류 제목은 별도 청크 대신 상위 절 본문에 넣는다(조각 청크 방지)
                sections[-1]["lines"].append(f"[{text}]")
                sections[-1]["pages"].append(page)
                continue
            else:
                path = [top, text]
            sections.append({"path": path, "lines": [], "pages": [page]})
            continue
        if not sections:
            continue
        sections[-1]["lines"].append(text)
        sections[-1]["pages"].append(page)

    chunks: list[Chunk] = []
    domains: set[str] = set()
    tasks: set[str] = set()
    for section in sections:
        heading = section["path"][-1]
        domain = _DOMAIN.match(section["path"][0])
        task = _TASK.match(heading)
        if domain:
            domains.add(domain.group(1))
        if task:
            tasks.add(task.group(1))
        units = [_Unit(t) for line in section["lines"] for t in _split_long_text(line)]
        if not units:
            continue
        pieces = _pack(units, sizing)
        for i, piece in enumerate(pieces, start=1):
            chunks.append(
                Chunk(
                    heading=heading[:HEADING_MAX],
                    content=piece,
                    embed_text=f"{title}\n{' > '.join(section['path'])}\n{piece}",
                    metadata={
                        "source_url": source_url,
                        "page": min(section["pages"]),
                        "page_end": max(section["pages"]),
                        "heading_path": section["path"],
                        "domain_no": int(domain.group(1)) if domain else None,
                        "task_no": task.group(1) if task else None,
                        "part": i,
                        "parts": len(pieces),
                    },
                )
            )
    if domains != {"1", "2", "3", "4"}:
        raise ChunkValidationError(f"시험 안내서: 찾은 도메인 {sorted(domains)}, 기대값 1-4")
    if tasks != EXPECTED_TASKS:
        raise ChunkValidationError(f"시험 안내서: 누락된 작업 {sorted(EXPECTED_TASKS - tasks)}")
    return _finalize(chunks, sizing)


# --------------------------------------------------------------------------- SAMPLE_QUESTION


_Q_START = re.compile(r"^(\d{1,2})\)\s*(.*)$", re.S)
_OPTION = re.compile(r"^([A-E])\)\s*(.*)$", re.S)
_ANSWER = re.compile(r"^(\d{1,2})\)\s*([A-E](?:\s*,\s*[A-E])*)\s*[–-]\s*(.*)$", re.S)
_SELECT_N = re.compile(r"\((\d)\s*개\s*선택\)")
_SAMPLE_NOISE = (
    re.compile(r"^AWS Certified Solutions Architect - Associate \(SAA-C03\)\s*$"),
    re.compile(r"^샘플 시험 문항\s*$"),
    re.compile(r"^©\s*\d{4}, Amazon Web Services"),
)
SAMPLE_QUESTION_COUNT = 10


def parse_sample_questions(data: bytes) -> list[dict[str, Any]]:
    """공식 SAA-C03 샘플 PDF를 검증된 문항 10개로 파싱한다."""
    pages = extract_pages(data)
    lines: list[tuple[int, str]] = []
    for i, page in enumerate(pages):
        for line in page.splitlines():
            if any(p.match(line.strip()) for p in _SAMPLE_NOISE):
                continue
            lines.append((i + 1, line))

    split_at = next((k for k, (_, line) in enumerate(lines) if line.strip() == "정답"), None)
    if split_at is None:
        raise ChunkValidationError("샘플: 단독 '정답' 제목을 찾지 못했다")
    q_lines, a_lines = lines[:split_at], lines[split_at + 1 :]

    questions: dict[int, dict[str, Any]] = {}
    current: dict[str, Any] | None = None
    target: str | None = None  # "stem" 또는 선택지 문자
    for page, raw in q_lines:
        text = raw.strip()
        keep = raw.lstrip().rstrip("\n")  # 줄 끝 공백 = 단어 경계. 이어 붙일 때 필요
        if not text:
            if current is not None and target == "stem":
                current["stem_parts"].append("")
            continue
        q = _Q_START.match(keep)
        o = _OPTION.match(keep)
        if q and (current is None or o is None):
            no = int(q.group(1))
            if no in questions:
                raise ChunkValidationError(f"샘플: 문항 {no} 중복")
            current = {"no": no, "page": page, "stem_parts": [q.group(2)], "options": {}}
            questions[no] = current
            target = "stem"
        elif o and current is not None:
            letter = o.group(1)
            if letter in current["options"]:
                raise ChunkValidationError(f"샘플: 문항 {current['no']}의 선택지 {letter} 중복")
            current["options"][letter] = o.group(2)
            target = letter
        elif current is not None and target is not None:
            if target == "stem":
                current["stem_parts"][-1] = _join(current["stem_parts"][-1], raw)
            else:
                current["options"][target] = _join(current["options"][target], raw)

    answers: dict[int, dict[str, Any]] = {}
    last: dict[str, Any] | None = None
    for page, raw in a_lines:
        text = raw.strip()
        if not text:
            continue
        a = _ANSWER.match(raw.lstrip().rstrip("\n"))
        if a:
            no = int(a.group(1))
            if no in answers:
                raise ChunkValidationError(f"샘플: 정답 {no} 중복")
            last = {"letters": [x.strip() for x in a.group(2).split(",")], "explanation": a.group(3), "page": page}
            answers[no] = last
        elif last is not None:
            last["explanation"] = _join(last["explanation"], raw)

    expected = set(range(1, SAMPLE_QUESTION_COUNT + 1))
    if set(questions) != expected or set(answers) != expected:
        raise ChunkValidationError(
            f"샘플: 문항 {sorted(questions)} 정답 {sorted(answers)}, 기대값 1-{SAMPLE_QUESTION_COUNT}"
        )

    parsed: list[dict[str, Any]] = []
    for no in sorted(questions):
        q, a = questions[no], answers[no]
        letters = list(q["options"])
        if letters != list("ABCDE"[: len(letters)]) or len(letters) not in (4, 5):
            raise ChunkValidationError(f"샘플: 문항 {no}의 선택지가 {letters}다")
        if not set(a["letters"]) <= set(letters):
            raise ChunkValidationError(f"샘플: 문항 {no}의 정답 {a['letters']}이(가) 선택지에 없다")
        paragraphs = [collapse_spaces(p) for p in q["stem_parts"] if collapse_spaces(p)]
        select_n = _SELECT_N.search(paragraphs[-1]) if paragraphs else None
        if select_n and int(select_n.group(1)) != len(a["letters"]):
            raise ChunkValidationError(f"샘플: 문항 {no}은(는) 정답 {select_n.group(1)}개를 요구한다")
        if len(a["letters"]) > 1 and not select_n:
            raise ChunkValidationError(f"샘플: 문항 {no}에 '(N 개 선택)' 없이 정답이 여러 개다")
        parsed.append(
            {
                "question_no": no,
                "situation": "\n".join(paragraphs[:-1]),
                "question": paragraphs[-1] if paragraphs else "",
                "options": {k: collapse_spaces(v) for k, v in q["options"].items()},
                "correct_answers": a["letters"],
                "explanation": collapse_spaces(a["explanation"]),
                "question_page": q["page"],
                "answer_page": a["page"],
            }
        )
    return parsed


def _join(prev: str, raw: str) -> str:
    joiner = " " if prev.endswith(" ") or raw.startswith(" ") else ""
    return prev + joiner + raw.rstrip("\n")


def chunk_sample_questions(data: bytes, title: str, source_url: str | None, source_year: int | None) -> list[Chunk]:
    if source_year is None:
        year = re.search(r"©\s*(\d{4})", "\n".join(extract_pages(data)[:1]))
        source_year = int(year.group(1)) if year else None
    chunks: list[Chunk] = []
    for q in parse_sample_questions(data):
        options = "\n".join(f"{k}) {v}" for k, v in q["options"].items())
        body = "\n\n".join(p for p in (q["situation"], q["question"]) if p)
        multiple = len(q["correct_answers"]) > 1
        chunks.append(
            Chunk(
                heading=f"샘플 문항 {q['question_no']}",
                content=f"{body}\n\n{options}",
                embed_text=body,  # 상황·질문 위주로 임베딩. 선택지·해설은 제외
                metadata={
                    "question_no": q["question_no"],
                    "question_type": "MULTIPLE_RESPONSE" if multiple else "MULTIPLE_CHOICE",
                    "option_count": len(q["options"]),
                    "correct_count": len(q["correct_answers"]),
                    "correct_answers": q["correct_answers"],
                    "explanation": q["explanation"],
                    "question_page": q["question_page"],
                    "answer_page": q["answer_page"],
                    "page": q["question_page"],
                    "source_year": source_year,
                    "usage": "QUESTION_GENERATION",
                },
            )
        )
    return _finalize(chunks)


# --------------------------------------------------------------------------- 진입점


def _finalize(chunks: list[Chunk], sizing: ChunkSizing | None = None) -> list[Chunk]:
    for chunk in chunks:
        chunk.metadata["token_method"] = TOKEN_METHOD
        chunk.metadata["chunker"] = CHUNKER_VERSION
        if sizing is not None:
            chunk.metadata["sizing"] = sizing.as_metadata()
    return chunks


def chunk_document(
    data: bytes,
    *,
    document_type: str,
    file_name: str,
    title: str,
    source_url: str | None,
    source_year: int | None = None,
    sizing: ChunkSizing = DEFAULT_SIZING,
) -> list[Chunk]:
    is_pdf = data[:5] == b"%PDF-" or file_name.lower().endswith(".pdf")
    if document_type == "SAMPLE_QUESTION":
        return chunk_sample_questions(data, title, source_url, source_year)
    if document_type == "EXAM_GUIDE":
        return chunk_exam_guide(data, title, source_url, sizing)
    if document_type == "LEARNING_MATERIAL":
        if is_pdf:
            return chunk_learning_pdf(data, title, source_url, sizing)
        return chunk_learning_html(data, title, source_url, sizing)
    raise ChunkValidationError(f"알 수 없는 document_type: {document_type}")


def chunk_learning_pdf(
    data: bytes, title: str, source_url: str | None, sizing: ChunkSizing = DEFAULT_SIZING
) -> list[Chunk]:
    """제목 구조가 없는 업로드 학습 PDF: 페이지 순서대로 묶는다."""
    pages = extract_pages(data)
    lines = [(i + 1, line) for i, page in enumerate(pages) for line in page.splitlines()]
    flowed = [(p, t) for p, t in _reflow(lines, lambda s: bool(_BULLET.match(s))) if t]
    if not flowed:
        raise ChunkValidationError("본문 없음: PDF에서 추출할 텍스트가 없다")
    units = [_Unit(t) for _, t in flowed for t in _split_long_text(t)]
    pieces = _pack(units, sizing)
    return _finalize(
        [
            Chunk(
                heading=title[:HEADING_MAX],
                content=piece,
                embed_text=f"{title}\n{piece}",
                metadata={"source_url": source_url, "page": None, "part": i, "parts": len(pieces)},
            )
            for i, piece in enumerate(pieces, start=1)
        ],
        sizing,
    )
