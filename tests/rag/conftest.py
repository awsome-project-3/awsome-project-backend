"""RAG 테스트 fixture. 통합 테스트에는 PostgreSQL + pgvector가 필요하다(.github/docs/rag/runbook.md 참고)."""

import os

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://awsome:awsome@localhost:5433/awsome_test"
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("RAG_EMBEDDING_BACKEND", "hash")
os.environ.setdefault("RAG_STORAGE_BACKEND", "local")

from collections.abc import Callable, Iterator  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.rag_config import Settings, get_settings  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
UPLOAD_DIR = Path(os.environ.get("RAG_INPUT_DIR", ROOT / "data" / "rag" / "upload"))


@pytest.fixture(scope="session")
def rag_engine() -> Iterator[Engine]:
    eng = create_engine(TEST_DATABASE_URL)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip(f"테스트 DB에 연결할 수 없다: {TEST_DATABASE_URL}")
    # RAG_MIGRATION_DIR(alembic.ini, migrations/ 포함 폴더)가 없으면 테이블을 만들 수 없으므로 DB 통합 테스트는 skip한다.
    migration_env = os.environ.get("RAG_MIGRATION_DIR")
    migration_dir = Path(migration_env) if migration_env else None
    if migration_dir is None or not (migration_dir / "alembic.ini").is_file():
        pytest.skip(f"RAG_MIGRATION_DIR가 없어 DB 통합 테스트를 건너뛴다: {migration_env}")
    from alembic import command
    from alembic.config import Config

    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(str(migration_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(migration_dir / "migrations"))
    get_settings.cache_clear()
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def session_factory(rag_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=rag_engine, expire_on_commit=False)


@pytest.fixture
def seeded(session_factory: sessionmaker[Session]) -> dict[str, int]:
    """DB 초기화 + 개발용 커리큘럼 + 강의 간 검증용 두 번째 강의."""
    from app.domains.rag.dev_seed import seed_dev

    with session_factory.begin() as s:
        s.execute(
            text(
                "TRUNCATE chunk_embeddings, document_chunks, processing_runs, document_versions, documents, "
                "chapter_progress, section_completions, enrollments, sections, chapters, courses, users, roles "
                "RESTART IDENTITY CASCADE"
            )
        )
        course_id = seed_dev(s)
        other = s.execute(
            text("INSERT INTO courses (instructor_id, code, title) VALUES (2, 'OTHER', '다른 강의') RETURNING id")
        ).scalar_one()
        other_ch = s.execute(
            text("INSERT INTO chapters (course_id, chapter_no, title) VALUES (:c, 1, 'x') RETURNING id"), {"c": other}
        ).scalar_one()
        s.execute(text("INSERT INTO sections (chapter_id, sort_order, title) VALUES (:c, 1, 'x')"), {"c": other_ch})
        ids = {
            "course_id": course_id,
            "other_course_id": other,
            "other_chapter_id": other_ch,
        }
        for login in ("admin", "instructor"):
            ids[login] = s.execute(
                text("SELECT id FROM users WHERE email=:e"), {"e": f"{login}@example.com"}
            ).scalar_one()
        for chapter_no in (1, 2, 3, 4):
            ids[f"chapter{chapter_no}"] = s.execute(
                text("SELECT id FROM chapters WHERE course_id=:c AND chapter_no=:n"), {"c": course_id, "n": chapter_no}
            ).scalar_one()
    return ids


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=TEST_DATABASE_URL,
        rag_storage_backend="local",
        rag_local_storage_dir=str(tmp_path / "storage"),
        rag_embedding_backend="hash",
        rag_processing_mode="inline",
    )


@pytest.fixture
def pdf_path() -> Iterator[Callable[[str], Path]]:
    def _get(name: str) -> Path:
        path = UPLOAD_DIR / name
        if not path.exists():
            pytest.skip(f"입력 PDF가 없다: {path}")
        return path

    yield _get
