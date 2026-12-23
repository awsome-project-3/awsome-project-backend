import os
from unittest.mock import Mock

import pytest

from app.domains.rag import lambda_handler


@pytest.fixture
def secrets(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setenv("DATABASE_URL", "")  # 테스트가 끝나면 원래 값으로 복원
    monkeypatch.delenv("DATABASE_SECRET_ID", raising=False)
    client = Mock()
    client.get_secret_value.return_value = {"SecretString": "postgresql+psycopg://app:pw@db/awsome\n"}
    monkeypatch.setattr(lambda_handler.boto3, "client", Mock(return_value=client))
    return client


def test_reads_database_url_from_secret(secrets: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_SECRET_ID", "awsome-prod-db-url")

    lambda_handler._load_database_url()

    secrets.get_secret_value.assert_called_once_with(SecretId="awsome-prod-db-url")
    assert os.environ["DATABASE_URL"] == "postgresql+psycopg://app:pw@db/awsome"


def test_keeps_existing_database_url(secrets: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_SECRET_ID", "awsome-prod-db-url")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://local")

    lambda_handler._load_database_url()

    secrets.get_secret_value.assert_not_called()
    assert os.environ["DATABASE_URL"] == "postgresql+psycopg://local"


def test_does_nothing_without_secret_id(secrets: Mock) -> None:
    lambda_handler._load_database_url()

    secrets.get_secret_value.assert_not_called()
