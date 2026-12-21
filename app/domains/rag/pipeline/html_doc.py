"""AWS Docs HTML: 한 페이지를 받아 정리하고, 순서 있는 블록으로 다시 읽는다.

수집은 manifest에 있는 HTTPS URL 한 페이지만 받는다. 사이트를 재귀 탐색하지 않는다.
저장 바이트는 정리된 HTML이며, 같은 원문이면 같은 바이트가 나오도록 결정적으로 만든다.
"""

from dataclasses import dataclass, field
from html import escape
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup, NavigableString, Tag

from app.domains.rag.pipeline.text import collapse_spaces

USER_AGENT = "awsome-rag-ingest/0.1 (+manifest-only fetch)"
_REMOVE_SELECTORS = (
    "script",
    "style",
    "noscript",
    "awsdocs-language-banner",
    "awsdocs-copyright",
    "awsdocs-thumb-feedback",
    ".awsdocs-page-banner",
    "div.awsdocs-page-header-container",
    "div.highlights",
    "nav",
    "footer",
)
_HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


class FetchError(RuntimeError):
    """페이지가 수집 검사(상태 코드, 호스트, 빈 본문)를 통과하지 못하면 발생한다."""


@dataclass
class Block:
    kind: str  # heading | text | table
    text: str = ""
    level: int = 0
    rows: list[list[str]] = field(default_factory=list)


def fetch_aws_doc(url: str, allowed_host: str, timeout: float = 30.0) -> bytes:
    """AWS Docs 페이지 하나를 받아 정리된 결정적 HTML 바이트로 돌려준다."""
    if urlparse(url).scheme != "https" or urlparse(url).hostname != allowed_host:
        raise FetchError(f"허용되지 않은 URL: {url}")
    response = httpx.get(url, follow_redirects=True, timeout=timeout, headers={"User-Agent": USER_AGENT})
    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code}: {url}")
    final = urlparse(str(response.url))
    if final.scheme != "https" or final.hostname != allowed_host:
        raise FetchError(f"{allowed_host} 밖으로 리다이렉트됨: {response.url}")
    return clean_html(response.content, source_url=url)


def clean_html(raw: bytes, source_url: str) -> bytes:
    soup = BeautifulSoup(raw, "html.parser")
    main = soup.select_one("#main-col-body") or soup.select_one("#main-content") or soup.body
    if main is None:
        raise FetchError(f"본문 영역 없음: {source_url}")
    for selector in _REMOVE_SELECTORS:
        for node in main.select(selector):
            node.decompose()
    for node in main.find_all(True):
        node.attrs = {k: v for k, v in node.attrs.items() if k in ("colspan", "rowspan")}
    h1 = main.find("h1")
    title = collapse_spaces(h1.get_text(" ")) if h1 else collapse_spaces(soup.title.get_text(" ") if soup.title else "")
    body = main.decode_contents().strip()
    if not collapse_spaces(main.get_text(" ")):
        raise FetchError(f"본문 없음: {source_url}")
    html = (
        "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
        f"<title>{escape(title)}</title>"
        f"<link rel=\"canonical\" href=\"{escape(source_url)}\">"
        f"</head><body><main>\n{body}\n</main></body></html>\n"
    )
    return html.encode("utf-8")


def read_blocks(data: bytes) -> tuple[str, list[Block]]:
    """정리된 HTML 또는 원본 HTML에서 (제목, 블록 목록)을 문서 순서대로 돌려준다."""
    soup = BeautifulSoup(data, "html.parser")
    root = soup.find("main") or soup.body or soup
    title = collapse_spaces(soup.title.get_text(" ")) if soup.title else ""
    blocks: list[Block] = []
    _walk(root, blocks)
    return title, blocks


def _text(node: Tag) -> str:
    return collapse_spaces(node.get_text(" "))


def _walk(node: Tag, out: list[Block]) -> None:
    for child in node.children:
        if isinstance(child, NavigableString):
            text = collapse_spaces(str(child))
            if len(text) > 1:
                out.append(Block("text", text))
            continue
        if not isinstance(child, Tag):
            continue
        name = child.name
        if name in _HEADINGS:
            text = _text(child)
            if text:
                out.append(Block("heading", text, level=_HEADINGS[name]))
        elif name in ("p", "pre", "blockquote"):
            text = child.get_text("\n").strip() if name == "pre" else _text(child)
            if text:
                out.append(Block("text", text))
        elif name in ("ul", "ol"):
            items = [f"- {_text(li)}" for li in child.find_all("li", recursive=False) if _text(li)]
            if items:
                out.append(Block("text", "\n".join(items)))
        elif name == "dl":
            parts = []
            for item in child.find_all(["dt", "dd"], recursive=False):
                parts.append(_text(item) if item.name == "dt" else f"  {_text(item)}")
            if parts:
                out.append(Block("text", "\n".join(parts)))
        elif name == "table":
            rows = []
            for tr in child.find_all("tr"):
                cells = [_text(c) for c in tr.find_all(["th", "td"], recursive=False)]
                if any(cells):
                    rows.append(cells)
            if rows:
                out.append(Block("table", rows=rows))
        else:
            _walk(child, out)
