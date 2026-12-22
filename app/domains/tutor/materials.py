"""학습 자료 검색. rag 도메인의 SearchService를 같은 서버에서 파이썬으로 호출."""

import asyncio
from functools import lru_cache

from app.core.rag_config import get_settings
from app.db.session import get_session_factory
from app.domains.rag.pipeline.embedding import build_embedder
from app.domains.rag.search_service import (
    SearchError,
    SearchHit,
    SearchQuery,
    SearchService,
)

TOP_K = 5
CALLER = "tutor-agent"
# 요청 자체가 잘못된 경우. 나머지 오류는 검색 장애로 보고 AWS 공식 문서만 사용
REJECTED_CODES = {
    "COURSE_NOT_FOUND",
    "NOT_ENROLLED",
    "INVALID_SCOPE",
    "CHAPTER_NOT_COMPLETED",
}


class MaterialsError(Exception):
    """검색 장애."""


class MaterialsRejected(Exception):
    """수강 등록, 단원 소속 등 요청 자체가 거부됨."""


@lru_cache
def get_search_service() -> SearchService:
    return SearchService(get_session_factory(), build_embedder(get_settings()))


async def search_materials(
    user_id: int, course_id: int, chapter_id: int, query: str
) -> list[SearchHit]:
    """완료한 단원과 현재 단원에서 검색. 근거가 없으면 빈 목록 반환.

    query는 개인정보를 마스킹한 질문만 전달.
    """
    search_query = SearchQuery(
        course_id=course_id,
        purpose="LEARN",
        query=query,
        top_k=TOP_K,
        chapter_id=chapter_id,
    )
    try:
        # 질문 임베딩 호출이 끝날 때까지 기다리는 방식이라 별도 스레드에서 실행
        outcome = await asyncio.to_thread(
            get_search_service().search, search_query, user_id, CALLER
        )
    except SearchError as error:
        if error.code in REJECTED_CODES:
            raise MaterialsRejected(str(error)) from error
        raise MaterialsError(f"학습 자료 검색 실패: {error.code}") from error
    return outcome.results
