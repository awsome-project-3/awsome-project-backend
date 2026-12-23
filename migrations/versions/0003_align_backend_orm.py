"""팀 ERD 스키마를 현재 백엔드 ORM에 맞춘다.

- users: login_id → email(VARCHAR 254), display_name → nickname (auth 도메인 이메일·닉네임 계약)
  + 이메일 정규화·닉네임 공백 CHECK
- UUID 컬럼 → VARCHAR(36): tutor·harness ORM이 ID를 CHAR(36) 문자열로 바인딩하므로
  uuid 컬럼에 넣으면 DatatypeMismatch 발생. exam_sessions.id를 참조하는 FK는 다시 생성

Revision ID: 0003_align_backend_orm
Revises: 0002_rag_integrity
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_align_backend_orm"
down_revision: str | None = "0002_rag_integrity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID_COLUMNS = [
    ("exam_sessions", "id"),
    ("exam_answers", "session_id"),
    ("tutor_threads", "id"),
    ("tutor_threads", "exam_session_id"),
    ("tutor_messages", "thread_id"),
    ("harness_events", "exam_session_id"),
    ("vision_live_status", "session_id"),
    ("vision_events", "session_id"),
    ("appeals", "hitl_thread_id"),
    ("block_reports", "hitl_thread_id"),
]

# uuid 컬럼을 참조하는 FK: 타입 변경 전에 지우고 변경 후 같은 정의로 다시 만든다
SAVE_FKS = """
CREATE TEMP TABLE _uuid_fks ON COMMIT DROP AS
SELECT conrelid::regclass::text AS tbl, conname, pg_get_constraintdef(oid) AS def
FROM pg_constraint
WHERE contype = 'f' AND confrelid IN ('exam_sessions'::regclass, 'tutor_threads'::regclass);
"""

DROP_FKS = """
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tbl, conname FROM _uuid_fks LOOP
    EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.tbl, r.conname);
  END LOOP;
END $$;
"""

RESTORE_FKS = """
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tbl, conname, def FROM _uuid_fks LOOP
    EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I %s', r.tbl, r.conname, r.def);
  END LOOP;
END $$;
"""


def _retype(target: str, using: str) -> None:
    op.execute(SAVE_FKS)
    op.execute(DROP_FKS)
    for table, column in UUID_COLUMNS:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE {target} USING {column}::{using}")
    op.execute(RESTORE_FKS)


def upgrade() -> None:
    op.execute("ALTER TABLE users RENAME COLUMN login_id TO email")
    op.execute("ALTER TABLE users ALTER COLUMN email TYPE VARCHAR(254)")
    op.execute("ALTER TABLE users RENAME COLUMN display_name TO nickname")
    op.execute("ALTER TABLE users RENAME CONSTRAINT uq_users_login_id TO uq_users_email")
    op.execute("UPDATE users SET email = lower(btrim(email))")
    op.execute(
        "ALTER TABLE users ADD CONSTRAINT ck_users_email_normalized CHECK (email = lower(btrim(email)))"
    )
    op.execute(
        "ALTER TABLE users ADD CONSTRAINT ck_users_nickname_not_blank CHECK (length(btrim(nickname)) > 0)"
    )
    _retype("VARCHAR(36)", "text")


def downgrade() -> None:
    _retype("uuid", "uuid")
    op.execute("ALTER TABLE users DROP CONSTRAINT ck_users_nickname_not_blank")
    op.execute("ALTER TABLE users DROP CONSTRAINT ck_users_email_normalized")
    op.execute("ALTER TABLE users RENAME CONSTRAINT uq_users_email TO uq_users_login_id")
    op.execute("ALTER TABLE users RENAME COLUMN nickname TO display_name")
    op.execute("ALTER TABLE users ALTER COLUMN email TYPE VARCHAR(50)")
    op.execute("ALTER TABLE users RENAME COLUMN email TO login_id")
