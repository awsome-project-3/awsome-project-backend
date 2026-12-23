"""강의 목록 검색용 trigram 인덱스(learning/decisions.md 강의 목록 검색)

- pg_trgm 확장과 courses.title, courses.code의 GIN 인덱스 추가. ILIKE '%검색어%'를 인덱스로 처리한다
- 인덱스가 없어도 검색 결과는 같고 속도만 다르다
- 문서의 SQL을 직접 적용한 DB에서도 실행되도록 IF NOT EXISTS를 쓴다

Revision ID: 0006_course_search_trgm
Revises: 0005_exam_multi_answer_scored
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_course_search_trgm"
down_revision: str | None = "0005_exam_multi_answer_scored"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE INDEX IF NOT EXISTS ix_courses_title_trgm ON courses USING gin (title gin_trgm_ops)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_courses_code_trgm ON courses USING gin (code gin_trgm_ops)")


def downgrade() -> None:
    # 다른 곳에서 사용할 수 있어 pg_trgm 확장은 남긴다
    op.execute("DROP INDEX IF EXISTS ix_courses_code_trgm")
    op.execute("DROP INDEX IF EXISTS ix_courses_title_trgm")
