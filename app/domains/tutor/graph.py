"""튜터 질의응답 그래프: 질문 검사 → 자료 검색 → 답변 생성."""

import asyncio
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from sqlalchemy.orm import Session

from app.domains.harness.gateway import (
    GuardedResult,
    HarnessContext,
    check_question,
    guarded_completion,
)
from app.domains.tutor.aws_docs import AwsDocsError, search_aws_docs
from app.domains.tutor.materials import MaterialsError, search_materials

logger = logging.getLogger(__name__)

PROMPT = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")
NOT_FOUND = "학습 자료에서 찾지 못했습니다."
AWS_DOCS_LIMIT = 3
MAX_STEPS = 10


class SearchUnavailable(Exception):
    """학습 자료와 AWS 문서 검색이 모두 실패."""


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
    section_id: int


class TutorState(TypedDict, total=False):
    question: str
    history: list[dict[str, str]]
    sources: list[Source]
    result: GuardedResult
    cited: list[Source]


def _check(state: TutorState, runtime: Runtime[TutorContext]) -> TutorState:
    context = runtime.context
    result = check_question(context.db, "TUTOR", state["question"], context.harness)
    return {"result": result, "question": result.content}


async def _search(state: TutorState, runtime: Runtime[TutorContext]) -> TutorState:
    context = runtime.context
    results = await asyncio.gather(
        search_materials(
            context.harness.user_id,
            context.harness.course_id,
            context.chapter_id,
            context.section_id,
            state["question"],
        ),
        search_aws_docs(state["question"], AWS_DOCS_LIMIT),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, (MaterialsError, AwsDocsError)):
            logger.warning(
                "tutor_search_failed request_id=%s error=%r",
                context.harness.request_id,
                result,
            )
        elif isinstance(result, BaseException):
            raise result

    materials, documents = results
    if isinstance(materials, MaterialsError) and isinstance(documents, AwsDocsError):
        raise SearchUnavailable
    sources = []
    if not isinstance(materials, MaterialsError):
        sources += [
            Source(
                title=f"{item.title} - {item.heading}" if item.heading else item.title,
                content=item.content,
                url=item.source_url,
                chunk_id=item.chunk_id,
                score=item.score,
            )
            for item in materials
        ]
    if not isinstance(documents, AwsDocsError):
        sources += [
            Source(title=item.title, content=item.context or "", url=item.url)
            for item in documents
        ]
    return {"sources": sources}


async def _answer(state: TutorState, runtime: Runtime[TutorContext]) -> TutorState:
    sources = state["sources"]
    if not sources:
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
        content += "\n\n**참고 자료**\n" + "\n".join(lines)
    return {
        "result": GuardedResult(passed=True, content=content),
        "cited": [source for _, source in cited],
    }


_builder = StateGraph(TutorState, context_schema=TutorContext)
_builder.add_node("check", _check)
_builder.add_node("search", _search)
_builder.add_node("answer", _answer)
_builder.add_edge(START, "check")
_builder.add_conditional_edges(
    "check", lambda state: "search" if state["result"].passed else END, ["search", END]
)
_builder.add_edge("search", "answer")
_builder.add_edge("answer", END)
_graph = _builder.compile()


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
