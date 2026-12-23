"""고정 문제 등록. 실행: python -m app.domains.practice.seed"""

import json
from pathlib import Path

from sqlalchemy import column, select, table
from sqlalchemy.orm import Session

from app.db.session import get_session_factory
from app.domains.practice.models import AiQuestion, AiQuestionOption, AiQuestionSource

QUESTIONS = Path(__file__).resolve().parents[3] / "content" / "aws-saa" / "practice" / "questions.json"
# AI가 만든 문제와 구분하기 위해 generated_model에 저장
FIXED = "FIXED"

_courses = table("courses", column("id"), column("code"))
_chapters = table("chapters", column("id"), column("course_id"), column("chapter_no"))
_documents = table("documents", column("id"), column("chapter_id"), column("title"))
_versions = table("document_versions", column("id"), column("document_id"), column("is_active"))
_chunks = table("document_chunks", column("id"), column("document_version_id"), column("heading"))


def seed_questions(db: Session) -> int:
    """DB에 없는 문제만 등록하고 등록한 수 반환. 기존 문제는 변경하지 않음."""
    data = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    chapters = dict(
        db.execute(
            select(_chapters.c.chapter_no, _chapters.c.id)
            .join(_courses, _courses.c.id == _chapters.c.course_id)
            .where(_courses.c.code == data["course"])
        ).all()
    )
    added = 0
    for item in data["questions"]:
        chapter_id = chapters[item["chapter"]]
        same = select(AiQuestion.id).where(
            AiQuestion.chapter_id == chapter_id, AiQuestion.stem == item["stem"]
        )
        if db.scalar(same) is not None:
            continue
        db.add(
            AiQuestion(
                chapter_id=chapter_id,
                stem=item["stem"],
                generated_model=FIXED,
                options=[
                    AiQuestionOption(label=label, is_correct=label == item["answer"], **option)
                    for label, option in enumerate(item["options"], start=1)
                ],
                sources=[
                    AiQuestionSource(chunk_id=_find_chunk(db, chapter_id, source), rank_no=rank)
                    for rank, source in enumerate(item["sources"], start=1)
                ],
            )
        )
        added += 1
    db.commit()
    return added


def _find_chunk(db: Session, chapter_id: int, source: dict[str, str]) -> int:
    """환경마다 청크 ID가 다르므로 문서 제목과 소제목으로 검색."""
    chunk_id = db.scalar(
        select(_chunks.c.id)
        .join(_versions, _versions.c.id == _chunks.c.document_version_id)
        .join(_documents, _documents.c.id == _versions.c.document_id)
        .where(
            _versions.c.is_active,
            _documents.c.chapter_id == chapter_id,
            _documents.c.title == source["document"],
            _chunks.c.heading == source["heading"],
        )
        .order_by(_chunks.c.id)
        .limit(1)
    )
    if chunk_id is None:
        raise SystemExit(f"근거 자료 없음: {source}. 학습 자료를 먼저 적재하세요.")
    return chunk_id


if __name__ == "__main__":
    with get_session_factory()() as session:
        print("등록한 문제 수:", seed_questions(session))
