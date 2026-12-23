"""AI가 질문하기 DB 접근."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import column, or_, select, table
from sqlalchemy.orm import Session, selectinload

from app.domains.practice.models import (
    AiQuestion,
    AiQuestionOption,
    AiQuestionRevision,
    AiQuestionSource,
    PracticeAnswer,
    PracticeSet,
)

# 다른 도메인의 테이블
_chapters = table("chapters", column("id"), column("chapter_no"), column("title"))
_sections = table("sections", column("id"), column("chapter_id"), column("sort_order"), column("title"))
_chapter_progress = table("chapter_progress", column("user_id"), column("chapter_id"), column("status"))
_documents = table("documents", column("id"), column("section_id"))
_versions = table("document_versions", column("id"), column("document_id"))
_chunks = table("document_chunks", column("id"), column("document_version_id"), column("heading"))

ACTIVE = "ACTIVE"


@dataclass(frozen=True)
class ChapterRow:
    id: int
    chapter_no: int
    title: str


@dataclass(frozen=True)
class SourceRow:
    question_id: int
    section_id: int
    chapter_no: int
    section_no: int
    section_title: str
    heading: str | None


def get_chapter(db: Session, chapter_id: int) -> ChapterRow:
    c = _chapters.c
    return ChapterRow(*db.execute(select(c.id, c.chapter_no, c.title).where(c.id == chapter_id)).one())


def lock_completed_chapter(db: Session, user_id: int, chapter_id: int) -> bool:
    """완료한 단원인지 확인. 같은 학생이 동시에 시작해도 문제 풀이가 하나만 생기도록 행 잠금."""
    p = _chapter_progress.c
    row = db.execute(
        select(p.chapter_id)
        .where(p.user_id == user_id, p.chapter_id == chapter_id, p.status == "COMPLETED")
        .with_for_update()
    ).first()
    return row is not None


def get_unfinished_set(db: Session, user_id: int, chapter_id: int) -> PracticeSet | None:
    return db.scalar(
        select(PracticeSet)
        .where(
            PracticeSet.user_id == user_id,
            PracticeSet.chapter_id == chapter_id,
            PracticeSet.kind == "PRACTICE",
            PracticeSet.finished_at.is_(None),
        )
        .order_by(PracticeSet.id.desc())
        .limit(1)
    )


def list_latest_sets(db: Session, user_id: int) -> Sequence[PracticeSet]:
    """단원마다 가장 최근에 끝낸 풀이와 푸는 중인 풀이."""
    unfinished = PracticeSet.finished_at.is_(None)
    return db.scalars(
        select(PracticeSet)
        .where(PracticeSet.user_id == user_id, PracticeSet.kind == "PRACTICE")
        .distinct(PracticeSet.chapter_id, unfinished)
        .order_by(PracticeSet.chapter_id, unfinished, PracticeSet.id.desc())
    ).all()


def get_set(db: Session, set_id: int, *, lock: bool = False) -> PracticeSet | None:
    return db.get(PracticeSet, set_id, with_for_update=lock, populate_existing=lock)


def list_questions(
    db: Session, chapter_id: int, limit: int, answered_ids: Sequence[int] = ()
) -> Sequence[AiQuestion]:
    """단원의 문제. 등록한 순서라 같은 풀이에서 항상 같은 문제 반환. 이미 푼 문제는 사용 중지돼도 포함."""
    return db.scalars(
        select(AiQuestion)
        .where(
            AiQuestion.chapter_id == chapter_id,
            or_(AiQuestion.status == ACTIVE, AiQuestion.id.in_(answered_ids)),
        )
        .options(selectinload(AiQuestion.options))
        .order_by(AiQuestion.id)
        .limit(limit)
    ).all()


def list_answers(db: Session, set_id: int) -> dict[int, PracticeAnswer]:
    rows = db.scalars(select(PracticeAnswer).where(PracticeAnswer.set_id == set_id))
    return {row.question_id: row for row in rows}


def was_correct(db: Session, answer: PracticeAnswer) -> bool:
    """제출할 때의 문제 버전으로 채점한 결과. 그 뒤 문제를 고쳤으면 고치기 전 내용으로 확인."""
    selected = db.get_one(AiQuestionOption, answer.selected_option_id)
    before = db.scalar(
        select(AiQuestionRevision.before_value).where(
            AiQuestionRevision.question_id == answer.question_id,
            AiQuestionRevision.revision_no == answer.question_revision_no + 1,
        )
    )
    if before is None:
        return selected.is_correct
    return any(o["is_correct"] and o["label"] == selected.label for o in before)


def list_sources(db: Session, question_ids: Sequence[int]) -> list[SourceRow]:
    s = AiQuestionSource
    rows = db.execute(
        select(
            s.question_id,
            _sections.c.id,
            _chapters.c.chapter_no,
            _sections.c.sort_order,
            _sections.c.title,
            _chunks.c.heading,
        )
        .join(_chunks, _chunks.c.id == s.chunk_id)
        .join(_versions, _versions.c.id == _chunks.c.document_version_id)
        .join(_documents, _documents.c.id == _versions.c.document_id)
        .join(_sections, _sections.c.id == _documents.c.section_id)
        .join(_chapters, _chapters.c.id == _sections.c.chapter_id)
        .where(s.question_id.in_(question_ids))
        .order_by(s.question_id, s.rank_no)
    )
    return [SourceRow(*row) for row in rows]
