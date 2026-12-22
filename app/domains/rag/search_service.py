"""RAG 검색 서비스: 권한·범위 검사를 거친 벡터 검색.

같은 FastAPI 프로세스 안에서 파이썬 함수로 호출한다. HTTP 내부 API와 서비스 토큰은 두지 않는다.
호출하는 쪽(튜터, 문제 생성기)은 인증을 마친 사용자 id와 자기 이름(caller)을 넘긴다.
역할·수강·진도·시험 응시 여부는 이 서비스가 DB에서 다시 확인한다. 호출자가 넘긴 값을 믿지 않는다.

    service = SearchService(get_session_factory(), build_embedder(get_settings()))
    outcome = service.search(SearchQuery(course_id=1, purpose="LEARN", query="...", chapter_id=2), user_id, "tutor-agent")
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session, sessionmaker

from app.domains.exam.service import is_exam_in_progress
from app.domains.rag import search_repository as repo
from app.domains.rag.pipeline.embedding import Embedder, EmbeddingError
from app.domains.rag.search_policy import COURSE_WIDE_TYPES, PURPOSES, PurposeRule, Scope
from app.domains.rag.search_settings import SearchSettings, get_search_settings

log = logging.getLogger(__name__)


class SearchError(Exception):
    """검색 거부·실패. code로 분기한다(rag/search-proposal.md 오류 코드)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class SearchQuery:
    course_id: int
    purpose: str
    query: str
    top_k: int | None = None
    chapter_id: int | None = None  # LEARN: 학생의 현재 단원
    section_id: int | None = None  # 지정하면 그 섹션으로 좁힌다. chapter_id 필요


@dataclass
class SearchHit:
    document_id: int
    document_version_id: int
    chunk_id: int
    chapter_id: int | None
    section_id: int | None
    document_type: str
    title: str
    heading: str | None
    content: str
    score: float
    source_url: str | None
    page: int | None
    example: dict[str, Any] | None = None  # GENERATION_EXAMPLE 전용: 샘플 문항 유형·정답·해설


@dataclass
class SearchOutcome:
    status: str  # OK | NO_EVIDENCE
    results: list[SearchHit] = field(default_factory=list)
    model: str = ""
    latency_ms: float = 0.0


_SQL = """
SELECT d.id AS document_id, v.id AS version_id, c.id AS chunk_id, d.chapter_id, d.section_id,
       COALESCE(d.document_type, 'LEARNING_MATERIAL') AS document_type,
       d.title, c.heading, c.content, c.metadata, d.source_url,
       1 - (e.embedding <=> CAST(:qvec AS vector)) AS score
FROM chunk_embeddings e
JOIN document_chunks c ON c.id = e.chunk_id
JOIN document_versions v ON v.id = c.document_version_id
JOIN documents d ON d.id = v.document_id
JOIN chapters ch ON ch.id = d.chapter_id
WHERE ch.course_id = :course_id
  AND COALESCE(d.document_type, 'LEARNING_MATERIAL') IN :types
  AND v.is_active AND v.status = 'SEARCHABLE'
  AND e.model = :model AND e.dim = :dim
  {scope}
ORDER BY e.embedding <=> CAST(:qvec AS vector)
LIMIT :top_k
"""

_EXAMPLE_FIELDS = ("question_no", "question_type", "option_count", "correct_answers", "explanation", "source_year")


class SearchService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        embedder: Embedder,
        settings: SearchSettings | None = None,
    ) -> None:
        self._sf = session_factory
        self._embedder = embedder
        self._settings = settings or get_search_settings()

    # ------------------------------------------------------------------ 권한·범위

    def _authorize(self, session: Session, q: SearchQuery, user_id: int, caller: str) -> list[int] | None:
        """검색할 단원 id 목록을 반환한다. None이면 단원 제한이 없다(강의 전체)."""
        rule = PURPOSES.get(q.purpose)
        if rule is None:
            raise SearchError("INVALID_PURPOSE", f"purpose는 {sorted(PURPOSES)} 중 하나여야 함")
        if rule.restricted_callers is not None and caller not in rule.restricted_callers:
            raise SearchError("PURPOSE_NOT_ALLOWED", f"호출자 {caller}에게 {q.purpose} 허용 안 됨")

        user = repo.get_requester(session, user_id)
        if user is None or user.status != "ACTIVE":
            raise SearchError("USER_NOT_ALLOWED", "요청 사용자가 없거나 비활성 상태")
        if user.role not in ("STUDENT", "INSTRUCTOR", "ADMIN"):
            raise SearchError("USER_NOT_ALLOWED", f"역할 {user.role}은 검색 불가")
        if not repo.course_exists(session, q.course_id):
            raise SearchError("COURSE_NOT_FOUND", f"강의 {q.course_id} 없음")
        if user.role == "STUDENT" and not repo.is_enrolled(session, user.id, q.course_id):
            raise SearchError("NOT_ENROLLED", "이 강의에 수강 등록되지 않은 사용자")
        if user.role == "INSTRUCTOR" and repo.get_course_instructor(session, q.course_id) != user.id:
            raise SearchError("NOT_COURSE_INSTRUCTOR", "이 강의의 담당 강사가 아님")

        if q.section_id is not None and q.chapter_id is None:
            raise SearchError("INVALID_SCOPE", "section_id를 지정하려면 chapter_id 필요")
        if q.chapter_id is not None and not repo.chapter_in_course(session, q.course_id, q.chapter_id):
            raise SearchError("INVALID_SCOPE", "단원이 강의에 속하지 않음")
        if q.section_id is not None and not repo.section_in_chapter(session, q.chapter_id or 0, q.section_id):
            raise SearchError("INVALID_SCOPE", "섹션이 단원에 속하지 않음")

        if rule.blocked_during_exam and is_exam_in_progress(session, user.id):
            raise SearchError("EXAM_IN_PROGRESS", f"시험 중에는 {q.purpose} 사용 불가")

        return self._chapter_scope(session, q, rule, user.id, user.role)

    @staticmethod
    def _chapter_scope(session: Session, q: SearchQuery, rule: PurposeRule, user_id: int, role: str) -> list[int] | None:
        if rule.scope is Scope.COURSE_WIDE:
            return None
        if role != "STUDENT":  # 관리자·담당 강사: 진도 제한 없음. 단원을 주면 그 단원만
            return [q.chapter_id] if q.chapter_id is not None else None

        completed = repo.completed_chapter_ids(session, user_id, q.course_id)
        if rule.scope is Scope.COMPLETED_ONLY:
            if q.chapter_id is not None:
                if q.chapter_id not in completed:
                    raise SearchError("CHAPTER_NOT_COMPLETED", "완료하지 않은 단원")
                return [q.chapter_id]
            if not completed:
                raise SearchError("CHAPTER_NOT_COMPLETED", "이 강의에 완료한 단원 없음")
            return sorted(completed)

        # COMPLETED_AND_CURRENT: 완료 단원 + 요청한 현재 단원(이슈 #2)
        allowed = completed | ({q.chapter_id} if q.chapter_id is not None else set())
        if not allowed:
            raise SearchError("INVALID_SCOPE", "완료한 단원이 없으면 현재 단원(chapter_id)이 필요")
        return sorted(allowed)

    # ------------------------------------------------------------------ 검색

    def search(self, q: SearchQuery, user_id: int, caller: str) -> SearchOutcome:
        started = time.perf_counter()
        if not q.query.strip():
            raise SearchError("INVALID_QUERY", "query가 비어 있음")
        top_k = max(1, min(q.top_k or self._settings.default_top_k, self._settings.max_top_k))

        with self._sf() as session:
            chapters = self._authorize(session, q, user_id, caller)
        rule = PURPOSES[q.purpose]

        # DB 연결을 잡지 않은 채 임베딩한다(Bedrock 지연 동안 커넥션 점유 방지).
        try:
            qvec = self._embedder.embed([q.query])[0]
        except EmbeddingError as exc:  # 장애를 빈 결과로 숨기지 않는다
            raise SearchError("EMBEDDING_UNAVAILABLE", str(exc)) from exc

        scope_sql = ""
        params: dict[str, Any] = {
            "course_id": q.course_id,
            "types": list(rule.document_types),
            "model": self._embedder.model,
            "dim": self._embedder.dim,
            "qvec": "[" + ",".join(f"{v:.8f}" for v in qvec) + "]",
            "top_k": top_k,
        }
        stmt_binds = [bindparam("types", expanding=True)]
        if rule.scope is not Scope.COURSE_WIDE:
            if chapters is not None:
                scope_sql += " AND d.chapter_id IN :chapters"
                params["chapters"] = chapters
                stmt_binds.append(bindparam("chapters", expanding=True))
            if q.section_id is not None:
                scope_sql += " AND d.section_id = :section_id"
                params["section_id"] = q.section_id
        stmt = text(_SQL.format(scope=scope_sql)).bindparams(*stmt_binds)

        with self._sf.begin() as session:  # SET LOCAL을 이 트랜잭션에만 적용
            session.execute(text(f"SET LOCAL hnsw.ef_search = {int(self._settings.hnsw_ef_search)}"))
            rows = session.execute(stmt, params).mappings().all()

        hits = [self._hit(r, q.purpose) for r in rows if float(r["score"]) >= self._settings.min_score]
        latency = (time.perf_counter() - started) * 1000
        # 질문 원문은 남기지 않는다(개인정보·시험 내용 노출 방지).
        log.info(
            "rag.search purpose=%s course=%s caller=%s hits=%d latency_ms=%.1f query_len=%d",
            q.purpose, q.course_id, caller, len(hits), latency, len(q.query),
        )
        return SearchOutcome("OK" if hits else "NO_EVIDENCE", hits, self._embedder.model, latency)

    @staticmethod
    def _hit(row: Any, purpose: str) -> SearchHit:
        meta = row["metadata"] or {}
        # 정답·해설은 출제 목적에만 넣는다.
        example = {k: meta.get(k) for k in _EXAMPLE_FIELDS} if purpose == "GENERATION_EXAMPLE" else None
        # 가이드·샘플은 강의 공통 자료다. DDL상 1.1에 저장하지만 그 위치는 결과에 노출하지 않는다.
        common = row["document_type"] in COURSE_WIDE_TYPES
        return SearchHit(
            document_id=row["document_id"],
            document_version_id=row["version_id"],
            chunk_id=row["chunk_id"],
            chapter_id=None if common else row["chapter_id"],
            section_id=None if common else row["section_id"],
            document_type=row["document_type"],
            title=row["title"],
            heading=row["heading"],
            content=row["content"],
            score=round(float(row["score"]), 4),
            source_url=row["source_url"],
            page=meta.get("page"),
            example=example,
        )
