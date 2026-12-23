"""수강 완료 상태: enrollments.status, enrollments.completed_at

- status: IN_PROGRESS(수강 중, 기본값), COMPLETED(강의의 모든 단원 완료)
- completed_at: COMPLETED일 때만 기록
- 이미 강의의 모든 섹션을 완료한 수강은 마지막 섹션 완료 시각으로 COMPLETED 처리

Revision ID: 0004_enrollment_completion
Revises: 0003_align_backend_orm
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_enrollment_completion"
down_revision: str | None = "0003_align_backend_orm"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKFILL = """
UPDATE enrollments e
SET status = 'COMPLETED', completed_at = done.last_completed_at
FROM (
    SELECT e2.user_id, e2.course_id, max(sc.completed_at) AS last_completed_at
    FROM enrollments e2
    JOIN chapters c ON c.course_id = e2.course_id
    JOIN sections s ON s.chapter_id = c.id
    LEFT JOIN section_completions sc ON sc.section_id = s.id AND sc.user_id = e2.user_id
    GROUP BY e2.user_id, e2.course_id
    HAVING count(s.id) > 0 AND count(sc.section_id) = count(s.id)
) AS done
WHERE e.user_id = done.user_id AND e.course_id = done.course_id
"""


def upgrade() -> None:
    op.execute(
        "ALTER TABLE enrollments"
        " ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS',"
        " ADD COLUMN completed_at TIMESTAMPTZ NULL"
    )
    op.execute(BACKFILL)
    op.execute(
        "ALTER TABLE enrollments"
        " ADD CONSTRAINT ck_enrollments_status CHECK (status IN ('IN_PROGRESS', 'COMPLETED')),"
        " ADD CONSTRAINT ck_enrollments_completed_at CHECK ((status = 'COMPLETED') = (completed_at IS NOT NULL))"
    )
    op.execute("COMMENT ON COLUMN enrollments.status IS '수강 상태 (IN_PROGRESS: 수강 중, COMPLETED: 강의의 모든 단원 완료)'")
    op.execute("COMMENT ON COLUMN enrollments.completed_at IS '수강 완료 시각 (COMPLETED일 때만 기록)'")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE enrollments"
        " DROP CONSTRAINT ck_enrollments_completed_at,"
        " DROP CONSTRAINT ck_enrollments_status,"
        " DROP COLUMN completed_at,"
        " DROP COLUMN status"
    )
