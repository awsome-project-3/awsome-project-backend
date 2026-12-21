"""환경 변수에서 읽는 애플리케이션 설정."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """런타임 설정. 비밀 값은 코드가 아니라 항상 환경 변수에서 가져온다."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = Field(
        default="postgresql+psycopg://awsome:awsome@localhost:5433/awsome",
        description="pgvector 확장을 설치한 PostgreSQL의 SQLAlchemy URL",
    )

    # RAG 저장소
    rag_storage_backend: str = Field(default="local", description="local | s3")
    rag_local_storage_dir: str = "./.local-storage"
    rag_s3_bucket: str = ""
    rag_raw_prefix: str = "raw"
    aws_region: str = "ap-northeast-2"

    # RAG 임베딩
    rag_embedding_backend: str = Field(default="hash", description="hash | bedrock")
    rag_embedding_model: str = "amazon.titan-embed-text-v2:0"
    rag_embedding_dim: int = 1024
    rag_bedrock_region: str = "ap-northeast-2"

    # RAG 처리
    rag_course_code: str = "AWS-SAA"
    rag_processing_mode: str = Field(default="inline", description="inline | event")
    rag_run_timeout_seconds: int = 900
    rag_embed_max_retries: int = 2
    rag_fetch_allowed_host: str = "docs.aws.amazon.com"
    rag_max_upload_bytes: int = 50 * 1024 * 1024
    # LEARNING_MATERIAL 청크 크기(approx_v1 토큰). 바꾸면 기존 버전 재처리는 청크 경계 변경으로 실패한다(decisions.md 3절·4.1절)
    rag_chunk_target_tokens: int = 400
    rag_chunk_max_tokens: int = 500
    rag_chunk_overlap_tokens: int = 50
    rag_chunk_min_section_tokens: int = 50

    # 학습하기 본문 원본 폴더(content/README.md). 비우면 저장소의 content/를 쓴다
    content_root: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
