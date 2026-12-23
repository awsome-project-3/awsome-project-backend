"""튜터 질의응답 그래프: 질문 검사 → 학습 자료 검색 → 답변 생성, 근거가 없으면 AWS 문서 검색.

시험 중에는 검색 없이 응시 방법만 답변.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from sqlalchemy.orm import Session

from app.core.metrics import measure_tutor_stage
from app.domains.harness.gateway import (
    GuardedResult,
    HarnessContext,
    check_question,
    guarded_completion,
    is_exam_help_only,
)
from app.domains.tutor.aws_docs import AwsDocsError, search_aws_docs
from app.domains.tutor.materials import MaterialsError, search_materials

logger = logging.getLogger(__name__)

PROMPT = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")
EXAM_PROMPT = Path(__file__).with_name("exam_prompt.md").read_text(encoding="utf-8")
NOT_FOUND = "학습 자료에서 찾지 못했습니다."
AWS_DOCS_LIMIT = 3
MAX_STEPS = 10


class SearchUnavailable(Exception):
    """학습 자료와 AWS 문서 검색이 모두 실패."""

# 화면과 출처 판별에서 근거 목록을 찾는 기준
SOURCES_HEADING = "\n\n**참고 자료**\n"


@dataclass(frozen=True)
class Source:
    title: str
    content: str
    url: str | None = None
    chunk_id: int | None = None
    score: float | None = None


@dataclass(frozen=True)
class TutorContext:
    db: Session
    harness: HarnessContext
    chapter_id: int


class TutorState(TypedDict, total=False):
    question: str
    history: list[dict[str, str]]
    sources: list[Source]
    result: GuardedResult
    cited: list[Source]
    docs_searched: bool


@measure_tutor_stage("check")
def _check(state: TutorState, runtime: Runtime[TutorContext]) -> TutorState:
    context = runtime.context
    result = check_question(context.db, "TUTOR", state["question"], context.harness)
    return {"result": result, "question": result.content}


def _after_check(state: TutorState, runtime: Runtime[TutorContext]) -> str:
    if not state["result"].passed:
        return END
    context = runtime.context
    if is_exam_help_only(context.db, context.harness):
        return "answer_exam_help"
    return "search_materials"


async def _answer_exam_help(
    state: TutorState, runtime: Runtime[TutorContext]
) -> TutorState:
    # 이전 대화의 AWS 설명을 이어서 답하지 않도록 이번 질문만 전달
    result = await guarded_completion(
        runtime.context.db,
        "TUTOR",
        [
            {"role": "system", "content": EXAM_PROMPT},
            {"role": "user", "content": state["question"]},
        ],
        runtime.context.harness,
    )
    return {"result": result}


def _queries(state: TutorState) -> list[str]:
    question = state["question"]
    asked = [m["content"] for m in state["history"] if m["role"] == "user"]
    if not asked:
        return [question]
    # "더 쉽게 설명해 줘"처럼 주제가 없는 질문도 찾도록 직전 질문을 붙여 한 번 더 검색.
    # 붙인 것만 검색하면 주제를 바꾼 질문이 이전 주제로 검색됨
    return [question, f"{asked[-1]}\n{question}"]


@measure_tutor_stage("search_materials")
async def _search_materials(
    state: TutorState, runtime: Runtime[TutorContext]
) -> TutorState:
    context = runtime.context
    try:
        results = await asyncio.gather(
            *(
                search_materials(
                    context.harness.user_id,
                    context.harness.course_id,
                    context.chapter_id,
                    query,
                )
                for query in _queries(state)
            )
        )
    except MaterialsError as error:
        _log_search_failure(context, error)
        return {}
    # 두 검색에 모두 나온 자료는 한 번만 사용
    materials = {item.chunk_id: item for items in results for item in items}
    return {
        "sources": [
            Source(
                title=f"{item.title} - {item.heading}" if item.heading else item.title,
                content=item.content,
                url=item.source_url,
                chunk_id=item.chunk_id,
                score=item.score,
            )
            for item in materials.values()
        ]
    }


@measure_tutor_stage("search_docs")
async def _search_docs(
    state: TutorState, runtime: Runtime[TutorContext]
) -> TutorState:
    context = runtime.context
    try:
        results = await asyncio.gather(
            *(search_aws_docs(query, AWS_DOCS_LIMIT) for query in _queries(state))
        )
    except AwsDocsError as error:
        _log_search_failure(context, error)
        # 학습 자료 검색도 실패했으면 sources가 없음
        if "sources" not in state:
            raise SearchUnavailable from error
        results = []
    documents = {item.url: item for items in results for item in items}
    return {
        "sources": [
            Source(title=item.title, content=item.context or "", url=item.url)
            for item in documents.values()
        ],
        "docs_searched": True,
    }


def _log_search_failure(context: TutorContext, error: Exception) -> None:
    logger.warning(
        "tutor_search_failed request_id=%s error=%r", context.harness.request_id, error
    )


async def _answer(state: TutorState, runtime: Runtime[TutorContext]) -> TutorState:
    sources = state["sources"]
    if not sources:
        # AWS 문서도 없으면 학습 자료로 만든 답변 유지
        if "cited" in state:
            return {}
        return {"result": GuardedResult(passed=True, content=NOT_FOUND)}

    listing = "\n\n".join(
        f"[{number}] {source.title}\n{source.content}"
        for number, source in enumerate(sources, 1)
    )
    result = await guarded_completion(
        runtime.context.db,
        "TUTOR",
        [
            {"role": "system", "content": PROMPT.replace("{sources}", listing)},
            *state["history"],
            {"role": "user", "content": state["question"]},
        ],
        runtime.context.harness,
    )
    if not result.passed:
        return {"result": result}

    numbers = {int(number) for number in re.findall(r"\[(\d+)\]", result.content)}
    cited = [(n, source) for n, source in enumerate(sources, 1) if n in numbers]
    content = result.content
    if cited:
        lines = [
            f"- [{n}] [{source.title}]({source.url})"
            if source.url
            else f"- [{n}] {source.title}"
            for n, source in cited
        ]
        content += SOURCES_HEADING + "\n".join(lines)
    return {
        "result": GuardedResult(passed=True, content=content),
        "cited": [source for _, source in cited],
    }


def _after_answer(state: TutorState) -> str:
    # 질문과 조금만 관련된 자료가 검색되면 인용 없이 "찾지 못했습니다"로 끝나므로 한 번 더 시도
    unanswered = state["result"].passed and not state.get("cited")
    return "search_docs" if unanswered and not state.get("docs_searched") else END


_builder = StateGraph(TutorState, context_schema=TutorContext)
_builder.add_node("check", _check)
_builder.add_node("answer_exam_help", _answer_exam_help)
_builder.add_node("search_materials", _search_materials)
_builder.add_node("search_docs", _search_docs)
_builder.add_node("answer", _answer)
_builder.add_edge(START, "check")
_builder.add_conditional_edges(
    "check", _after_check, ["search_materials", "answer_exam_help", END]
)
_builder.add_edge("answer_exam_help", END)
# AWS 문서 검색은 약 3초가 걸려 학습 자료로 답할 수 없을 때만 실행
_builder.add_conditional_edges(
    "search_materials",
    lambda state: "answer" if state.get("sources") else "search_docs",
    ["answer", "search_docs"],
)
_builder.add_edge("search_docs", "answer")
_builder.add_conditional_edges("answer", _after_answer, ["search_docs", END])
# 신고 검토 그래프 안에서 실행돼도 그쪽 체크포인터를 물려받지 않도록 끔
_graph = _builder.compile(checkpointer=False)


async def run_tutor(
    question: str, history: list[dict[str, str]], context: TutorContext
) -> tuple[GuardedResult, list[Source]]:
    """결과와 답변에 인용된 자료 반환."""
    state = await _graph.ainvoke(
        {"question": question, "history": history},
        {"recursion_limit": MAX_STEPS},
        context=context,
    )
    return state["result"], state.get("cited", [])
