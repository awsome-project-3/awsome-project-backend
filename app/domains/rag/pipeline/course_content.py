"""강의 본문(content/<course>/**/*.md)을 학습 화면과 RAG 적재에 함께 쓰는 원본으로 다룬다.

원본 Markdown은 허용 문법만 쓴다(content/README.md). 허용하지 않은 문법은 빌드에서 거부한다.
- 학습 화면: 프론트엔드가 같은 Markdown을 렌더링한다. 다이어그램은 mermaid 코드 블록이다.
- RAG: build_html()이 Markdown을 정리된 HTML로 바꾼다. 다이어그램은 그림 번호, 캡션, 설명 문장으로 바뀐다.
  이 HTML은 기존 LEARNING_MATERIAL HTML 청커(chunker_v2)가 제목 경로로 나눈다.
"""

import json
import re
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any

from app.domains.rag.pipeline.text import sha256_hex

REQUIRED_META = ("task", "title", "summary", "objectives", "estimated_minutes", "probe")
_TASK = re.compile(r"^\d+\.\d+$")
_HEADING = re.compile(r"^(#{1,3}) (.+)$")
_OL = re.compile(r"^\d+\. (.+)$")
_INLINE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`")
_FIG_META = re.compile(r"^%%\s*(caption|alt):\s*(.+)$")
_FORBIDDEN = (re.compile(r"<[a-zA-Z/]"), re.compile(r"!\["), re.compile(r"\]\("))


class ContentError(ValueError):
    """원본 Markdown이 형식 규칙을 어기면 발생한다. 메시지에 파일과 줄 번호를 넣는다."""


@dataclass
class Figure:
    no: str  # 예: "3-2" (단원-순번)
    caption: str
    alt: str
    mermaid: str


@dataclass
class Section:
    path: Path
    meta: dict[str, Any]
    body: str
    figures: list[Figure] = field(default_factory=list)

    @property
    def task(self) -> str:
        return str(self.meta["task"])

    @property
    def chapter_no(self) -> int:
        return int(self.task.split(".")[0])


# --------------------------------------------------------------------------- 파싱


def _parse_front_matter(text: str, path: Path) -> tuple[dict[str, Any], str, int]:
    """`---`로 감싼 머리말을 읽는다. 값은 `key: value` 또는 `key:` 아래 `  - item` 목록만 허용한다."""
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise ContentError(f"{path}: 첫 줄은 '---' 머리말이어야 함")
    meta: dict[str, Any] = {}
    current_list: str | None = None
    for i, line in enumerate(lines[1:], start=2):
        if line == "---":
            return meta, "\n".join(lines[i:]), i
        if line.startswith("  - ") and current_list:
            meta[current_list].append(line[4:].strip())
            continue
        key, sep, value = line.partition(":")
        if not sep or not re.fullmatch(r"[a-z_]+", key):
            raise ContentError(f"{path}:{i}: 머리말 형식 오류: {line!r}")
        value = value.strip()
        if value:
            meta[key] = value.strip('"')
            current_list = None
        else:
            meta[key] = []
            current_list = key
    raise ContentError(f"{path}: 머리말 끝 '---' 없음")


def load_section(path: Path) -> Section:
    meta, body, offset = _parse_front_matter(path.read_text(encoding="utf-8"), path)
    missing = [k for k in REQUIRED_META if not meta.get(k)]
    if missing:
        raise ContentError(f"{path}: 머리말 필수 항목 없음: {missing}")
    if not _TASK.match(str(meta["task"])):
        raise ContentError(f"{path}: task는 '단원.섹션' 형식이어야 함: {meta['task']}")
    if not str(meta["estimated_minutes"]).isdigit():
        raise ContentError(f"{path}: estimated_minutes는 정수여야 함")
    section = Section(path, meta, body)
    _validate_body(section, offset)
    return section


def _validate_body(section: Section, offset: int) -> None:
    lines = section.body.splitlines()
    h1 = [ln for ln in lines if ln.startswith("# ")]
    expected = f"# {section.task} {section.meta['title']}"
    if h1 != [expected]:
        raise ContentError(f"{section.path}: 제목(#)은 정확히 한 줄 '{expected}'이어야 함")
    if not any(ln.startswith("## ") for ln in lines):
        raise ContentError(f"{section.path}: '##' 소제목(화면의 쪽 단위)이 하나 이상 필요")
    in_fence = False
    for i, line in enumerate(lines, start=offset + 1):
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for pattern in _FORBIDDEN:
            if pattern.search(line):
                raise ContentError(f"{section.path}:{i}: 허용하지 않은 문법(HTML·이미지·링크): {line!r}")
        if line.startswith("#### "):
            raise ContentError(f"{section.path}:{i}: 소제목은 '###'까지만 허용")


def load_course(root: Path) -> list[Section]:
    """content/<course> 아래 섹션 파일을 task 순서로 읽는다. task 중복은 거부한다."""
    sections = [load_section(p) for p in sorted(root.glob("chapter-*/*.md"))]
    seen: dict[str, Path] = {}
    for s in sections:
        if s.task in seen:
            raise ContentError(f"task {s.task} 중복: {seen[s.task]}, {s.path}")
        seen[s.task] = s.path
        if s.path.parent.name != f"chapter-{s.chapter_no}":
            raise ContentError(f"{s.path}: task {s.task}는 chapter-{s.chapter_no}/ 아래에 있어야 함")
    if not sections:
        raise ContentError(f"섹션 파일 없음: {root}")
    return sorted(sections, key=lambda s: tuple(int(x) for x in s.task.split(".")))


# --------------------------------------------------------------------------- 화면용 쪽 분할


@dataclass(frozen=True)
class Page:
    no: int
    title: str
    markdown: str  # `##` 줄을 뺀 본문. mermaid 블록은 그대로 둔다
    figures: list[Figure]


def split_pages(section: Section) -> tuple[str, list[Page]]:
    """본문을 (도입 문단, `##` 단위 쪽 목록)으로 나눈다. 그림 번호는 build_html()과 같은 순서로 붙인다."""
    intro: list[str] = []
    pages: list[tuple[str, list[str]]] = []
    figures: dict[int, list[Figure]] = {}  # 키: 쪽 번호(0은 도입 문단)
    fence_lang: str | None = None
    fence: list[str] = []
    for line in section.body.splitlines():
        target = pages[-1][1] if pages else intro
        stripped = line.strip()
        if stripped.startswith("```"):
            if fence_lang is None:
                fence_lang, fence = stripped[3:].strip(), []
            else:
                if fence_lang == "mermaid":
                    meta = {m.group(1): m.group(2).strip() for m in (_FIG_META.match(x.strip()) for x in fence) if m}
                    no = f"{section.chapter_no}-{sum(len(v) for v in figures.values()) + 1}"
                    figure = Figure(no, meta.get("caption", ""), meta.get("alt", ""), "\n".join(fence))
                    figures.setdefault(len(pages), []).append(figure)
                fence_lang = None
            target.append(line)
            continue
        if fence_lang is not None:
            fence.append(line)
            target.append(line)
            continue
        if line.startswith("## "):
            pages.append((line[3:].strip(), []))
            continue
        if line.startswith("# "):
            continue
        target.append(line)
    return "\n".join(intro).strip(), [
        Page(i, title, "\n".join(body).strip(), figures.get(i, [])) for i, (title, body) in enumerate(pages, start=1)
    ]


# --------------------------------------------------------------------------- HTML 변환


def _inline(text: str) -> str:
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        out.append(escape(text[pos : m.start()]))
        out.append(f"<strong>{escape(m.group(1))}</strong>" if m.group(1) else f"<code>{escape(m.group(2))}</code>")
        pos = m.end()
    out.append(escape(text[pos:]))
    return "".join(out)


def _table(rows: list[str], where: str) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    if len(cells) < 3 or not all(set(c) <= set("-: ") for c in cells[1]):
        raise ContentError(f"{where}: 표는 머리행, 구분행(---), 본문 행 1개 이상이 필요")
    head, body = cells[0], cells[2:]
    if any(len(r) != len(head) for r in body):
        raise ContentError(f"{where}: 표 열 수가 행마다 다름")
    th = "".join(f"<th>{_inline(c)}</th>" for c in head)
    trs = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in body)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>"


def _figure(section: Section, code: list[str], where: str) -> str:
    """mermaid 블록 → 그림 설명 문단. 벡터 검색은 그림을 읽지 못하므로 caption·alt 문장을 넣는다."""
    meta: dict[str, str] = {}
    for line in code:
        m = _FIG_META.match(line.strip())
        if m:
            meta[m.group(1)] = m.group(2).strip()
    if "caption" not in meta or "alt" not in meta:
        raise ContentError(f"{where}: mermaid 블록에 '%% caption:'과 '%% alt:' 줄이 필요")
    no = f"{section.chapter_no}-{len(section.figures) + 1}"
    section.figures.append(Figure(no, meta["caption"], meta["alt"], "\n".join(code)))
    return f"<p>[그림 {no}] {escape(meta['caption'])}. {escape(meta['alt'])}</p>"


def build_html(section: Section) -> str:
    """섹션 원본을 RAG 적재용 HTML로 바꾼다. 같은 원본이면 같은 바이트가 나온다(재적재 시 UNCHANGED)."""
    section.figures = []
    lines = section.body.splitlines()
    out: list[str] = []
    para: list[str] = []
    i = 0

    def flush_para() -> None:
        if para:
            out.append(f"<p>{_inline(' '.join(para))}</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        where = f"{section.path} 본문 {i + 1}줄"
        stripped = line.strip()
        if not stripped:
            flush_para()
            i += 1
            continue
        if stripped.startswith("```"):
            flush_para()
            lang = stripped[3:].strip()
            end = next((j for j in range(i + 1, len(lines)) if lines[j].strip() == "```"), None)
            if end is None:
                raise ContentError(f"{where}: 코드 블록이 닫히지 않음")
            code = lines[i + 1 : end]
            if lang == "mermaid":
                out.append(_figure(section, code, where))
            else:
                out.append(f"<pre>{escape(chr(10).join(code))}</pre>")
            i = end + 1
            continue
        heading = _HEADING.match(stripped)
        if heading:
            flush_para()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            i += 1
            continue
        if stripped.startswith("|"):
            flush_para()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append(_table(rows, where))
            continue
        if stripped.startswith("- ") or _OL.match(stripped):
            flush_para()
            ordered = not stripped.startswith("- ")
            items = []
            while i < len(lines):
                s = lines[i].strip()
                m = _OL.match(s) if ordered else (s[2:] if s.startswith("- ") else None)
                if not m:
                    break
                items.append(m.group(1) if ordered else m)
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{_inline(t)}</li>" for t in items) + f"</{tag}>")
            continue
        if stripped.startswith("> "):
            flush_para()
            quote = []
            while i < len(lines) and lines[i].strip().startswith("> "):
                quote.append(lines[i].strip()[2:])
                i += 1
            out.append(f"<blockquote>{_inline(' '.join(quote))}</blockquote>")
            continue
        para.append(stripped)
        i += 1
    flush_para()

    title = f"{section.task} {section.meta['title']}"
    body = "\n".join(out)
    return (
        "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
        f"<title>{escape(title)}</title>"
        f"</head><body><main>\n{body}\n</main></body></html>\n"
    )


# --------------------------------------------------------------------------- 빌드


def file_name_for(section: Section) -> str:
    return f"course-{section.task}.html"


def build_course(root: Path, out_dir: Path) -> list[dict[str, Any]]:
    """섹션별 HTML과 ingest용 manifest.jsonl, 화면용 목차 toc.json을 out_dir에 쓴다."""
    sections = load_course(root)
    out_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    toc: list[dict[str, Any]] = []
    for s in sections:
        html = build_html(s).encode("utf-8")
        name = file_name_for(s)
        (out_dir / name).write_bytes(html)
        entries.append({
            "key": f"course-{s.task}",
            "document_type": "LEARNING_MATERIAL",
            "source_type": "UPLOAD",
            "task": s.task,
            "title": f"{s.task} {s.meta['title']}",
            "file": name,
            "sha256": sha256_hex(html),
            "probe": s.meta["probe"],
        })
        toc.append({
            "task": s.task,
            "title": s.meta["title"],
            "subtitle": s.meta.get("subtitle"),
            "summary": s.meta["summary"],
            "objectives": s.meta["objectives"],
            "estimated_minutes": int(s.meta["estimated_minutes"]),
            "pages": [ln[3:] for ln in s.body.splitlines() if ln.startswith("## ")],
            "figures": [{"no": f.no, "caption": f.caption} for f in s.figures],
            "source": s.path.relative_to(root).as_posix(),
        })
    (out_dir / "manifest.jsonl").write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8"
    )
    (out_dir / "toc.json").write_text(json.dumps(toc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return entries
