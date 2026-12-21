"""학습 자료 검색. rag 도메인의 POST /api/internal/rag/search 호출."""

import os

import httpx
from pydantic import BaseModel

TIMEOUT_SECONDS = 10


class Material(BaseModel):
    chunk_id: int
    title: str
    heading: str | None = None
    content: str
    score: float
    source_url: str | None = None


class MaterialsError(Exception):
    """검색 장애 또는 설정 누락."""


class MaterialsRejected(Exception):
    """수강 등록, 단원 소속 등 요청 자체가 거부됨."""


async def search_materials(
    user_id: int, course_id: int, chapter_id: int, section_id: int, query: str
) -> list[Material]:
    """query는 개인정보를 마스킹한 질문만 전달. 근거가 없으면 빈 목록 반환."""
    url = os.environ.get("RAG_SEARCH_URL")
    if not url:
        raise MaterialsError("RAG_SEARCH_URL 미설정")

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(
                url,
                headers={
                    "X-Internal-Token": os.environ.get("INTERNAL_API_TOKEN", ""),
                    "X-Internal-Caller": "tutor",
                    "X-Acting-User-Id": str(user_id),
                },
                json={
                    "course_id": course_id,
                    "chapter_id": chapter_id,
                    "section_id": section_id,
                    "purpose": "LEARN",
                    "query": query,
                    "top_k": 5,
                },
            )
        body = response.json()
        if response.status_code == 200:
            return [Material.model_validate(item) for item in body["results"]]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise MaterialsError("학습 자료 검색 실패") from error

    detail = body.get("detail")
    if response.status_code in (400, 403, 404) and isinstance(detail, dict):
        raise MaterialsRejected(detail["message"])
    raise MaterialsError(f"학습 자료 검색 실패: {response.status_code}")
