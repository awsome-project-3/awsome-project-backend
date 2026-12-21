"""임베딩 제공자. 문서와 질의는 같은 모델과 차원을 써야 한다."""

import hashlib
import json
import math
import re
import time
from typing import Any, Protocol

from app.core.rag_config import Settings

HASH_MODEL_NAME = "local-hash-v1"
_TOKEN = re.compile(r"[가-힣]+|[A-Za-z0-9]+")


class EmbeddingError(RuntimeError):
    """임베딩 실패. `transient`는 제한된 재시도를 할 만한 오류를 표시한다."""

    def __init__(self, message: str, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


class Embedder(Protocol):
    model: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    """AWS 자격 증명 없이 로컬 테스트에 쓰는 결정적 어휘 임베딩.

    한글 음절 bigram과 영숫자 단어를 해시해 차원에 더한 뒤 L2 정규화한다.
    의미 검색이 아니라 어휘 겹침만 반영한다. 실서비스 품질 평가에 사용하지 않는다.
    """

    def __init__(self, dim: int, model: str = HASH_MODEL_NAME) -> None:
        self.model = model
        self.dim = dim

    def _features(self, text: str) -> list[str]:
        feats: list[str] = []
        for token in _TOKEN.findall(text.lower()):
            if token[0] >= "가":
                feats.extend(token[i : i + 2] for i in range(max(1, len(token) - 1)))
            else:
                feats.append(token)
        return feats

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vec = [0.0] * self.dim
            for feat in self._features(text):
                digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if digest[4] & 1 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


class BedrockEmbedder:
    """bedrock-runtime InvokeModel로 호출하는 Amazon Titan Text Embeddings V2."""

    _TRANSIENT = {"ThrottlingException", "ServiceUnavailableException", "ModelTimeoutException", "InternalServerException"}

    def __init__(self, model: str, dim: int, region: str, max_retries: int = 2, client: Any = None) -> None:
        self.model = model
        self.dim = dim
        self.max_retries = max_retries
        if client is None:
            import boto3

            client = boto3.client("bedrock-runtime", region_name=region)
        self._client = client

    def _embed_one(self, text: str) -> list[float]:
        body = json.dumps({"inputText": text, "dimensions": self.dim, "normalize": True})
        attempt = 0
        while True:
            try:
                response = self._client.invoke_model(
                    modelId=self.model, body=body, contentType="application/json", accept="application/json"
                )
                vector = json.loads(response["body"].read())["embedding"]
                if len(vector) != self.dim:
                    raise EmbeddingError(f"차원 불일치: 받은 값 {len(vector)}, 기대값 {self.dim}")
                return vector
            except EmbeddingError:
                raise
            except Exception as exc:  # botocore ClientError와 연결 오류
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
                transient = code in self._TRANSIENT or "Timeout" in code or "Connection" in code
                if transient and attempt < self.max_retries:
                    attempt += 1
                    time.sleep(2**attempt)
                    continue
                raise EmbeddingError(f"bedrock {code}: {exc}", transient=transient) from exc

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


def build_embedder(settings: Settings) -> Embedder:
    if settings.rag_embedding_backend == "bedrock":
        return BedrockEmbedder(
            model=settings.rag_embedding_model,
            dim=settings.rag_embedding_dim,
            region=settings.rag_bedrock_region,
            max_retries=settings.rag_embed_max_retries,
        )
    if settings.rag_embedding_backend == "hash":
        return HashEmbedder(dim=settings.rag_embedding_dim)
    raise ValueError(f"알 수 없는 RAG_EMBEDDING_BACKEND: {settings.rag_embedding_backend}")
