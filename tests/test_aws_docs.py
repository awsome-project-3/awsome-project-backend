import asyncio
import sys

import pytest
from mcp import StdioServerParameters
from mcp.server import MCPServer

from app.domains.tutor import aws_docs


def use_fake_server(monkeypatch, search) -> None:
    server = MCPServer("fake")
    server.tool(name="search_documentation")(search)
    monkeypatch.setattr(aws_docs, "AWS_DOCS_SERVER", server)


def test_returns_documents(monkeypatch):
    def search(search_phrase: str, limit: int) -> dict[str, list[dict]]:
        assert (search_phrase, limit) == ("S3 수명 주기", 2)
        return {
            "search_results": [
                {"rank_order": 1, "title": "S3", "url": "https://docs.aws.amazon.com/s3"}
            ]
        }

    use_fake_server(monkeypatch, search)
    documents = asyncio.run(aws_docs.search_aws_docs("S3 수명 주기", limit=2))
    assert [(d.title, d.url) for d in documents] == [("S3", "https://docs.aws.amazon.com/s3")]


def test_tool_error_is_reported(monkeypatch):
    def search(search_phrase: str, limit: int) -> dict[str, list[dict]]:
        raise RuntimeError("search failed")

    use_fake_server(monkeypatch, search)
    with pytest.raises(aws_docs.AwsDocsError):
        asyncio.run(aws_docs.search_aws_docs("S3"))


def test_connection_failure_is_reported(monkeypatch):
    server = StdioServerParameters(command=sys.executable, args=["-c", "raise SystemExit(1)"])
    monkeypatch.setattr(aws_docs, "AWS_DOCS_SERVER", server)
    with pytest.raises(aws_docs.AwsDocsError):
        asyncio.run(aws_docs.search_aws_docs("S3"))
