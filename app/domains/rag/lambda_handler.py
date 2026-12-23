"""raw/ prefix의 S3 ObjectCreated 이벤트를 처리하는 AWS Lambda 진입점.

배포 설정(한지연 담당과 협의): handler = app.domains.rag.lambda_handler.handler
환경 변수: DATABASE_SECRET_ID(또는 DATABASE_URL), RAG_STORAGE_BACKEND=s3, RAG_S3_BUCKET, RAG_EMBEDDING_BACKEND=bedrock,
RAG_EMBEDDING_MODEL, RAG_EMBEDDING_DIM, RAG_BEDROCK_REGION.
처리 실패(추출·청킹·임베딩 오류)는 DB에 FAILED로 남기고 정상 반환한다(무한 재시도 방지).
DB 연결 실패 같은 예기치 못한 오류만 다시 던져 Lambda 비동기 재시도에 맡긴다.
같은 이벤트가 다시 와도 실행 선점 규칙 때문에 새 실행이 생기지 않는다.
"""

import logging
import os
from typing import Any
from urllib.parse import unquote_plus

import boto3

from app.core.rag_config import get_settings
from app.db.session import get_session_factory
from app.domains.rag.pipeline.embedding import build_embedder
from app.domains.rag.pipeline.storage import build_storage
from app.domains.rag.service import IngestionService, VersionNotFound

log = logging.getLogger(__name__)
logging.getLogger().setLevel(logging.INFO)

_service: IngestionService | None = None


def _load_database_url() -> None:
    """DB 접속 주소를 Secrets Manager에서 읽는다. 비밀번호가 Lambda 환경 변수에 평문으로 남지 않게 한다."""
    secret_id = os.environ.get("DATABASE_SECRET_ID")
    if secret_id and not os.environ.get("DATABASE_URL"):
        response = boto3.client("secretsmanager").get_secret_value(SecretId=secret_id)
        os.environ["DATABASE_URL"] = response["SecretString"].strip()


def _get_service() -> IngestionService:
    global _service
    if _service is None:
        _load_database_url()
        settings = get_settings()
        _service = IngestionService(get_session_factory(), build_storage(settings), build_embedder(settings), settings)
    return _service


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    settings = get_settings()
    prefix = settings.rag_raw_prefix.strip("/") + "/"
    results = []
    for record in event.get("Records", []):
        if not str(record.get("eventName", "")).startswith("ObjectCreated"):
            continue
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])
        if settings.rag_s3_bucket and bucket != settings.rag_s3_bucket:
            log.warning("다른 버킷의 이벤트 무시: %s", bucket)
            continue
        if not key.startswith(prefix):
            continue
        try:
            outcome = _get_service().process_object(key)
        except VersionNotFound:
            log.error("key=%s에 해당하는 document_versions 행 없음. API/CLI로 등록되지 않은 객체", key)
            results.append({"key": key, "result": "UNREGISTERED"})
            continue
        log.info("처리 완료 key=%s result=%s stage=%s", key, outcome.result, outcome.stage)
        results.append({"key": key, "result": outcome.result, "version_id": outcome.version_id, "run_no": outcome.run_no})
    return {"processed": results}
