"""추출기와 청커가 함께 쓰는 텍스트 도우미."""

import hashlib
import math
import re

TOKEN_METHOD = "approx_v1"
_HANGUL = re.compile(r"[가-힣]")
_WORD = re.compile(r"[A-Za-z0-9]+")
_SYMBOL = re.compile(r"[^\sA-Za-z0-9가-힣]")
_SPACES = re.compile(r"[ \t\u00a0\u200b]+")


def estimate_tokens(text: str) -> int:
    """모델 토크나이저 없이 토큰 수를 근사한다.

    approx_v1: 한글 음절 2개 = 1토큰, 영숫자 단어 1개 = 1토큰, 기호 1개 = 1토큰.
    청크 크기 조절에만 쓰며 Bedrock 과금 토큰과 같지 않다.
    """
    hangul = len(_HANGUL.findall(text))
    words = len(_WORD.findall(text))
    symbols = len(_SYMBOL.findall(text))
    return math.ceil(hangul / 2) + words + symbols


def collapse_spaces(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def normalize_block(text: str) -> str:
    lines = [collapse_spaces(line) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
