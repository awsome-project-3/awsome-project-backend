import os
from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.domains.harness.default_rules import register_default_rules
from app.domains.harness.models import HarnessConfigVersion, HarnessRule
from app.domains.harness.repository import get_rules
from app.main import app


@pytest.fixture(scope="session")
def engine():
    # 테이블을 지우므로 개발용 DATABASE_URL이 아닌 전용 변수 사용
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    with engine.begin() as conn:  # RAG chunk_embeddings의 vector 타입에 필요
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine) -> Generator[Session]:
    """테스트가 끝나면 변경 내용 전체 되돌림."""
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()


@pytest.fixture
def rules(db: Session) -> dict[str, HarnessRule]:
    register_default_rules(db, created_by=1)
    return get_rules(db)


@pytest.fixture
def config_version(db: Session, rules) -> HarnessConfigVersion:
    return db.scalars(select(HarnessConfigVersion)).one()


@pytest.fixture
def client(db: Session) -> Generator[TestClient]:
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def login(client: TestClient) -> Callable[[int, str], None]:
    def _login(user_id: int, role: str = "STUDENT") -> None:
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(user_id, role)

    return _login
