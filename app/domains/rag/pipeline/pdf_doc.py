"""쪽 번호를 유지하는 PDF 텍스트 추출."""

import io

from pypdf import PdfReader


def extract_pages(data: bytes) -> list[str]:
    """모든 페이지의 텍스트를 순서대로 돌려준다(인덱스 0 = 1쪽)."""
    reader = PdfReader(io.BytesIO(data))
    return [page.extract_text() or "" for page in reader.pages]
