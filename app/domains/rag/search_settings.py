"""검색 설정. 공통 Settings와 분리해 RAG_SEARCH_ 접두사 환경 변수로 읽는다."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class SearchSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RAG_SEARCH_", env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Titan v2 실측(2026-12-21): 관련 질문 1위 0.33~0.71, 범위 밖 질문 0.17~0.21 (rag/decisions.md 6절)
    min_score: float = Field(default=0.25, ge=0.0, le=1.0, description="이 점수 미만 결과는 버린다")
    default_top_k: int = Field(default=5, ge=1)
    max_top_k: int = Field(default=20, ge=1)
    hnsw_ef_search: int = Field(default=100, ge=1, description="HNSW 탐색 후보 수. top_k보다 커야 한다")


@lru_cache
def get_search_settings() -> SearchSettings:
    return SearchSettings()
