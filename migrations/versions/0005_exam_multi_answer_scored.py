"""모의시험 복수 선택 답안·비채점 문항·선택지 해설(exam/decisions.md 1.0.2, 1.0.3, 1.5)

- exam_questions.is_scored 추가: 채점 여부. 비채점 15문항만 FALSE. 응시 중 API 응답에 넣지 않는다
- 해설을 문항에서 선택지로 옮긴다: exam_options.explanation 추가, 문항 해설은 정답 선택지에 복사한 뒤
  exam_questions.explanation 삭제
- exam_answers: 고른 선택지마다 1행. PK를 (session_id, question_id, option_id)로 바꾸고 option_id NOT NULL.
  미응답 문항은 행을 남기지 않는다. 정답 여부(is_correct)는 저장하지 않고 조회 때 exam_options로 계산한다

Revision ID: 0005_exam_multi_answer_scored
Revises: 0004_enrollment_completion
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_exam_multi_answer_scored"
down_revision: str | None = "0004_enrollment_completion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 기존 문항을 채우려고 DEFAULT TRUE로 추가한 뒤 기본값은 뺀다(ERD에 기본값 없음). 새 문항은 값을 직접 넣는다
    op.execute("ALTER TABLE exam_questions ADD COLUMN is_scored BOOLEAN NOT NULL DEFAULT TRUE")
    op.execute("ALTER TABLE exam_questions ALTER COLUMN is_scored DROP DEFAULT")

    op.execute("ALTER TABLE exam_options ADD COLUMN explanation TEXT NULL")
    op.execute(
        "COMMENT ON COLUMN exam_options.explanation IS"
        " '해설 (시험 종료 후 공개) - 이의제기 신청이 들어왔을 경우 해당 선택지만 수정 가능'"
    )
    op.execute(
        "UPDATE exam_options o SET explanation = q.explanation"
        " FROM exam_questions q WHERE o.question_id = q.id AND o.is_correct"
    )
    op.execute("ALTER TABLE exam_questions DROP COLUMN explanation")

    # 미응답 행(option_id NULL)은 '행 없음'으로 표현을 바꾼다
    op.execute("DELETE FROM exam_answers WHERE option_id IS NULL")
    op.execute("ALTER TABLE exam_answers ALTER COLUMN option_id SET NOT NULL")
    op.execute("ALTER TABLE exam_answers DROP CONSTRAINT exam_answers_pkey")
    op.execute(
        "ALTER TABLE exam_answers ADD CONSTRAINT exam_answers_pkey PRIMARY KEY (session_id, question_id, option_id)"
    )
    op.execute("ALTER TABLE exam_answers DROP COLUMN is_correct")
    op.execute("COMMENT ON COLUMN exam_answers.option_id IS '선택지 ID - 복수로 계속 기록됨'")


def downgrade() -> None:
    op.execute("ALTER TABLE exam_answers ADD COLUMN is_correct BOOLEAN NULL")
    # 문항당 1행으로 되돌린다. 복수 선택은 가장 작은 선택지 ID 하나만 남는다
    op.execute(
        "DELETE FROM exam_answers a USING exam_answers b"
        " WHERE a.session_id = b.session_id AND a.question_id = b.question_id AND a.option_id > b.option_id"
    )
    op.execute("ALTER TABLE exam_answers DROP CONSTRAINT exam_answers_pkey")
    op.execute("ALTER TABLE exam_answers ADD CONSTRAINT exam_answers_pkey PRIMARY KEY (session_id, question_id)")
    op.execute("ALTER TABLE exam_answers ALTER COLUMN option_id DROP NOT NULL")

    op.execute("ALTER TABLE exam_questions ADD COLUMN explanation TEXT NULL")
    op.execute(
        "UPDATE exam_questions q SET explanation = o.explanation FROM ("
        " SELECT DISTINCT ON (question_id) question_id, explanation FROM exam_options"
        " WHERE is_correct AND explanation IS NOT NULL ORDER BY question_id, label) o"
        " WHERE o.question_id = q.id"
    )
    op.execute("ALTER TABLE exam_options DROP COLUMN explanation")
    op.execute("ALTER TABLE exam_questions DROP COLUMN is_scored")
