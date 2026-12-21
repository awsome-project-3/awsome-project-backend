"""강의 본문 Markdown → 적재용 HTML 변환 테스트(DB 없음)."""

import json
from pathlib import Path

import pytest

from app.domains.rag.pipeline.chunking import chunk_learning_html
from app.domains.rag.pipeline.course_content import (
    ContentError,
    build_course,
    build_html,
    load_course,
    load_section,
)

ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT / "content" / "aws-saa"

VALID = """---
task: 2.1
title: 확장성과 느슨한 결합
summary: 요약
objectives:
  - 목표 1
  - 목표 2
estimated_minutes: 20
probe: 질문
---

# 2.1 확장성과 느슨한 결합

도입 문단은 **굵게**와 `SQS`를 쓴다.

## 1. 큐

본문이다.

```mermaid
%% caption: 큐 구조
%% alt: 생산자가 큐에 넣고 소비자가 꺼낸다.
flowchart LR
    A["생산자"] --> B["큐"]
```

| 유형 | 순서 |
| --- | --- |
| Standard | 보장 안 함 |

## 정리

- 항목 하나
"""


def _write(tmp_path: Path, text: str, name: str = "chapter-2/2.1-x.md") -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_build_html_renders_figures_as_text_and_is_deterministic(tmp_path: Path) -> None:
    section = load_section(_write(tmp_path, VALID))
    html = build_html(section)
    assert html == build_html(load_section(section.path))
    assert "<p>[그림 2-1] 큐 구조. 생산자가 큐에 넣고 소비자가 꺼낸다.</p>" in html
    assert "flowchart" not in html
    assert "<strong>굵게</strong>" in html and "<code>SQS</code>" in html
    assert [f.no for f in section.figures] == ["2-1"]


def test_chunks_keep_section_and_page_heading_path(tmp_path: Path) -> None:
    text = VALID.replace("본문이다.", "본문이다. " * 40)
    section = load_section(_write(tmp_path, text))
    chunks = chunk_learning_html(build_html(section).encode(), "2.1 확장성과 느슨한 결합", None)
    paths = [c.metadata["heading_path"] for c in chunks]
    assert ["2.1 확장성과 느슨한 결합", "1. 큐"] in paths
    assert any("[그림 2-1]" in c.content for c in chunks)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("본문이다.", "본문 <b>굵게</b>", "HTML"),
        ("본문이다.", "[문서](https://x)", "링크"),
        ("%% alt: 생산자가 큐에 넣고 소비자가 꺼낸다.\n", "", "alt"),
        ("# 2.1 확장성과 느슨한 결합", "# 2.1 다른 제목", "제목"),
        ("probe: 질문\n", "", "probe"),
        ("task: 2.1", "task: 2", "task"),
    ],
)
def test_invalid_content_is_rejected(tmp_path: Path, old: str, new: str, message: str) -> None:
    text = VALID.replace(old, new)
    with pytest.raises(ContentError, match=message):
        build_html(load_section(_write(tmp_path, text)))


def test_task_must_match_chapter_folder(tmp_path: Path) -> None:
    _write(tmp_path, VALID, "chapter-3/2.1-x.md")
    with pytest.raises(ContentError, match="chapter-2"):
        load_course(tmp_path)


def test_repository_course_builds(tmp_path: Path) -> None:
    """저장소의 실제 강의 본문이 규칙을 지키고 task가 겹치지 않는지 확인한다."""
    entries = build_course(COURSE, tmp_path)
    tasks = [e["task"] for e in entries]
    assert len(tasks) == len(set(tasks))
    toc = json.loads((tmp_path / "toc.json").read_text(encoding="utf-8"))
    assert all(t["pages"][-2:] == ["시험 포인트", "정리"] for t in toc)
    manifest = (tmp_path / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["key"] for line in manifest] == [f"course-{t}" for t in tasks]
