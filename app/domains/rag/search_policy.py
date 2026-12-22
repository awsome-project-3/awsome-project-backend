"""검색 목적(purpose)별 규칙: 읽을 문서 유형, 단원 범위, 시험 중 허용 여부, 허용 호출자.

문서 유형과 단원 범위는 호출자가 고르지 않는다. 서버가 purpose와 사용자 진도로 정한다.
"""

from dataclasses import dataclass
from enum import Enum


class Scope(Enum):
    COURSE_WIDE = "COURSE_WIDE"  # 강의 공통 자료. 단원·섹션 필터를 걸지 않는다
    COMPLETED_AND_CURRENT = "COMPLETED_AND_CURRENT"  # 학생: 완료 단원 + 요청한 현재 단원
    COMPLETED_ONLY = "COMPLETED_ONLY"  # 학생: 완료 단원만


@dataclass(frozen=True)
class PurposeRule:
    document_types: tuple[str, ...]
    scope: Scope
    blocked_during_exam: bool
    restricted_callers: frozenset[str] | None  # None: 모든 호출자 허용


PURPOSES: dict[str, PurposeRule] = {
    "EXAM_INFO": PurposeRule(("EXAM_GUIDE",), Scope.COURSE_WIDE, False, None),
    # 시험 중 정답 답변 차단(EXAM-ANSWER)은 하네스가 적용한다.
    "LEARN": PurposeRule(("LEARNING_MATERIAL",), Scope.COMPLETED_AND_CURRENT, False, None),
    "PRACTICE_EVIDENCE": PurposeRule(("LEARNING_MATERIAL",), Scope.COMPLETED_ONLY, True, None),
    "GENERATION_EXAMPLE": PurposeRule(
        ("SAMPLE_QUESTION",), Scope.COURSE_WIDE, True, frozenset({"question-generator"})
    ),
}

COURSE_WIDE_TYPES = ("EXAM_GUIDE", "SAMPLE_QUESTION")
