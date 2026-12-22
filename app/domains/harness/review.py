"""차단 신고 검토 그래프: 강사 결정 대기(중단) → 결정 저장 → 답변 재생성.

체크포인트 테이블 생성: python -m app.domains.harness.review
"""

import asyncio
import uuid
from dataclasses import dataclass
from typing import TypedDict

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.db.session import get_session_factory
from app.domains.harness import repository
from app.domains.harness.models import (
    BlockReport,
    GuardrailDecision,
    HarnessEvent,
    HarnessRule,
)
from app.domains.tutor.answers import regenerate_answer

WAITING = "WAITING_INSTRUCTOR"
DECIDED = "DECIDED"
FALSE_POSITIVE = "CONFIRM_FALSE_POSITIVE"


@dataclass(frozen=True)
class ReviewContext:
    db: Session


class ReviewState(TypedDict, total=False):
    report_id: int
    decided_by: int
    decision: str
    reason: str


def _wait_for_instructor(state: ReviewState) -> ReviewState:
    return interrupt({"report_id": state["report_id"]})


def _save_decision(state: ReviewState, runtime: Runtime[ReviewContext]) -> None:
    db = runtime.context.db
    report = db.get_one(BlockReport, state["report_id"])
    event = db.get_one(HarnessEvent, report.event_id)
    db.add(
        GuardrailDecision(
            report_id=report.id,
            decided_by=state["decided_by"],
            decision=state["decision"],
            reason=state["reason"],
            reveal_after_exam=state["decision"] == FALSE_POSITIVE
            and event.exam_session_id is not None,
        )
    )
    report.status = DECIDED
    db.flush()


def _regenerate(state: ReviewState, runtime: Runtime[ReviewContext]) -> None:
    db = runtime.context.db
    event = db.get_one(
        HarnessEvent, db.get_one(BlockReport, state["report_id"]).event_id
    )
    rule = db.get_one(HarnessRule, event.rule_id)
    # 체크포인트와 결정을 한 연결에 저장하려고 그래프를 동기로 실행하므로 여기서만 비동기 호출
    message_id = asyncio.run(regenerate_answer(db, event.message_id, rule.rule_code))
    repository.get_decision(db, state["report_id"]).regenerated_message_id = message_id
    db.flush()


_builder = StateGraph(ReviewState, context_schema=ReviewContext)
_builder.add_node("wait_for_instructor", _wait_for_instructor)
_builder.add_node("save_decision", _save_decision)
_builder.add_node("regenerate", _regenerate)
_builder.add_edge(START, "wait_for_instructor")
_builder.add_edge("wait_for_instructor", "save_decision")
_builder.add_conditional_edges(
    "save_decision",
    lambda state: "regenerate" if state["decision"] == FALSE_POSITIVE else END,
    ["regenerate", END],
)
_builder.add_edge("regenerate", END)


def _run(db: Session, thread_id: str, graph_input: ReviewState | Command) -> None:
    # 세션과 같은 연결을 써서 체크포인트도 결정과 함께 커밋하거나 되돌림
    connection = db.connection().connection.driver_connection
    _builder.compile(checkpointer=PostgresSaver(connection)).invoke(
        graph_input,
        {"configurable": {"thread_id": thread_id}},
        context=ReviewContext(db),
        durability="exit",
    )


def start_review(db: Session, report: BlockReport) -> None:
    """강사 결정을 기다리는 지점까지 실행하고 중단. 커밋은 호출 측 담당."""
    report.hitl_thread_id = str(uuid.uuid4())
    report.status = WAITING
    db.flush()
    _run(db, report.hitl_thread_id, {"report_id": report.id})


def resume_review(
    db: Session, report: BlockReport, decided_by: int, decision: str, reason: str
) -> None:
    """중단한 그래프를 같은 thread_id로 재개. 커밋은 호출 측 담당."""
    _run(
        db,
        report.hitl_thread_id,
        Command(
            resume={"decided_by": decided_by, "decision": decision, "reason": reason}
        ),
    )


def create_checkpoint_tables(engine: Engine) -> None:
    # 인덱스를 CONCURRENTLY로 만들어 트랜잭션 밖에서 실행해야 함
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        PostgresSaver(connection.connection.driver_connection).setup()


if __name__ == "__main__":
    create_checkpoint_tables(get_session_factory().kw["bind"])
    print("체크포인트 테이블 준비 완료")
