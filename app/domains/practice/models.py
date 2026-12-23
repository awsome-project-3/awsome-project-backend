"""AI가 질문하기 ORM 모델. 다른 도메인의 테이블을 가리키는 FK는 선언하지 않음."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AiQuestionOption(Base):
    __tablename__ = "ai_question_options"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("ai_questions.id"))
    label: Mapped[int]
    body: Mapped[str] = mapped_column(Text)
    is_correct: Mapped[bool]
    explanation: Mapped[str | None] = mapped_column(Text)


class AiQuestionSource(Base):
    __tablename__ = "ai_question_sources"

    question_id: Mapped[int] = mapped_column(ForeignKey("ai_questions.id"), primary_key=True)
    chunk_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    rank_no: Mapped[int]


class AiQuestion(Base):
    __tablename__ = "ai_questions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    chapter_id: Mapped[int] = mapped_column(BigInteger)
    stem: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str | None] = mapped_column(Text)
    revision_no: Mapped[int] = mapped_column(default=1, server_default="1")
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", server_default="ACTIVE")
    generated_model: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    options: Mapped[list[AiQuestionOption]] = relationship(order_by=AiQuestionOption.label)
    sources: Mapped[list[AiQuestionSource]] = relationship()


class AiQuestionRevision(Base):
    """문제의 정답과 해설을 고친 이력."""

    __tablename__ = "ai_question_revisions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("ai_questions.id"))
    appeal_decision_id: Mapped[int | None] = mapped_column(BigInteger)
    # 고친 뒤의 문제 버전
    revision_no: Mapped[int]
    revised_by: Mapped[int] = mapped_column(BigInteger)
    before_value: Mapped[list] = mapped_column(JSONB)
    after_value: Mapped[list] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(Text)
    revised_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PracticeSet(Base):
    __tablename__ = "practice_sets"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    chapter_id: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(20), default="PRACTICE", server_default="PRACTICE")
    total: Mapped[int]
    correct_count: Mapped[int] = mapped_column(default=0, server_default="0")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PracticeAnswer(Base):
    __tablename__ = "practice_answers"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("practice_sets.id"))
    question_id: Mapped[int] = mapped_column(ForeignKey("ai_questions.id"))
    selected_option_id: Mapped[int] = mapped_column(ForeignKey("ai_question_options.id"))
    question_revision_no: Mapped[int]
    is_correct: Mapped[bool]
    answered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
