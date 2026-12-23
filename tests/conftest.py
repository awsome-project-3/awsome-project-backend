import os
from collections.abc import Callable, Generator

import litellm
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.domains.exam.answer_store import MemoryAnswerStore, get_answer_store
from app.domains.harness.default_rules import register_default_rules
from app.domains.harness.models import HarnessConfigVersion, HarnessRule, ModelSetting
from app.domains.harness.repository import get_rules
from app.domains.harness.review import create_checkpoint_tables
from app.main import app


@pytest.fixture(scope="session")
def engine():
    # 테이블을 지우므로 개발용 DATABASE_URL이 아닌 전용 변수 사용
    engine = create_engine(os.environ["TEST_DATABASE_URL"])
    with engine.begin() as conn:  # RAG chunk_embeddings의 vector 타입에 필요
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    create_checkpoint_tables(engine)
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


class FakeModel:
    """tutor는 답변, judge는 답변 검사 결과. 예외를 넣으면 호출 실패."""

    def __init__(self) -> None:
        self.replies = {"tutor": "S3는 객체 스토리지입니다.", "judge": "NONE"}
        self.finish_reason = "stop"
        self.calls: list[dict] = []

    async def acompletion(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies[kwargs["model"]]
        if isinstance(reply, Exception):
            raise reply
        return litellm.ModelResponse(
            choices=[
                {
                    "message": {"role": "assistant", "content": reply},
                    "finish_reason": self.finish_reason,
                }
            ],
            usage=litellm.Usage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )

    def models(self) -> list[str]:
        return [call["model"] for call in self.calls]


@pytest.fixture
def model(monkeypatch) -> FakeModel:
    fake = FakeModel()
    monkeypatch.setattr(litellm, "acompletion", fake.acompletion)
    # 가짜 호출이 개발용 DB의 비용 기록에 더해지지 않도록 연결 차단
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return fake


@pytest.fixture
def settings(db) -> dict[str, ModelSetting]:
    settings = {
        feature: ModelSetting(
            feature=feature,
            primary_model=primary_model,
            learner_daily_limit=50,
            daily_budget_usd=10,
            updated_by=1,
        )
        for feature, primary_model in (("TUTOR", "tutor"), ("JUDGE", "judge"))
    }
    db.add_all(settings.values())
    db.commit()
    return settings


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


@pytest.fixture
def answer_store(client: TestClient) -> MemoryAnswerStore:
    """모의시험 임시 답안 저장소(Redis) 대신 메모리 저장소 사용."""
    store = MemoryAnswerStore()
    app.dependency_overrides[get_answer_store] = lambda: store
    return store
