"""원본 파일 저장소: AWS에서는 S3, 개발·테스트에서는 로컬 디렉터리."""

from pathlib import Path
from typing import Any, Protocol

from app.core.rag_config import Settings


class StorageError(RuntimeError):
    pass


class ObjectStorage(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    def get(self, key: str) -> bytes: ...


class LocalStorage:
    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise StorageError(f"키가 저장소 루트 밖을 가리킨다: {key}")
        return path

    def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.exists():
            raise StorageError(f"객체를 찾지 못했다: {key}")
        return path.read_bytes()


class S3Storage:
    def __init__(self, bucket: str, region: str, client: Any = None) -> None:
        if not bucket:
            raise StorageError("RAG_S3_BUCKET이 설정되지 않았다")
        self.bucket = bucket
        if client is None:
            import boto3

            client = boto3.client("s3", region_name=region)
        self._client = client

    def put(self, key: str, data: bytes, content_type: str) -> None:
        try:
            self._client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        except Exception as exc:
            raise StorageError(f"S3 put 실패: {exc}") from exc

    def get(self, key: str) -> bytes:
        try:
            return self._client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except Exception as exc:
            raise StorageError(f"S3 get 실패: {exc}") from exc


def build_storage(settings: Settings) -> ObjectStorage:
    if settings.rag_storage_backend == "s3":
        return S3Storage(settings.rag_s3_bucket, settings.aws_region)
    if settings.rag_storage_backend == "local":
        return LocalStorage(settings.rag_local_storage_dir)
    raise ValueError(f"알 수 없는 RAG_STORAGE_BACKEND: {settings.rag_storage_backend}")
