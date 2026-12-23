"""AI 문제 선택지 해설 컬럼(practice/decisions.md 배포 전 확인)

- ai_question_options.explanation 추가. 문제를 풀 때마다 선택지별 해설을 보여주는 데 사용한다
- 문서의 SQL을 직접 적용한 DB에서도 실행되도록 IF NOT EXISTS를 쓴다

Revision ID: 0007_ai_option_explanation
Revises: 0006_course_search_trgm
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_ai_option_explanation"
down_revision: str | None = "0006_course_search_trgm"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE ai_question_options ADD COLUMN IF NOT EXISTS explanation TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE ai_question_options DROP COLUMN IF EXISTS explanation")
