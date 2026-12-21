"""AWS 공식 문서 검색. AWS Documentation MCP 서버를 하위 프로세스로 실행해 호출."""

import sys

from mcp import Client, StdioServerParameters
from pydantic import BaseModel

AWS_DOCS_SERVER = StdioServerParameters(
    command=sys.executable,
    args=["-m", "awslabs.aws_documentation_mcp_server.server"],
    env={"AWS_DOCUMENTATION_PARTITION": "aws", "FASTMCP_LOG_LEVEL": "ERROR"},
)
TIMEOUT_SECONDS = 15


class AwsDocument(BaseModel):
    title: str
    url: str
    context: str | None = None


class AwsDocsError(Exception):
    """AWS 문서 검색 실패."""


async def search_aws_docs(query: str, limit: int = 5) -> list[AwsDocument]:
    """검색어가 AWS로 전송되므로 개인정보를 마스킹한 검색어만 전달."""
    try:
        async with Client(AWS_DOCS_SERVER, read_timeout_seconds=TIMEOUT_SECONDS) as client:
            result = await client.call_tool(
                "search_documentation", {"search_phrase": query, "limit": limit}
            )
    except Exception as error:
        raise AwsDocsError("AWS 문서 서버 연결 실패") from error

    if result.is_error or result.structured_content is None:
        raise AwsDocsError("AWS 문서 검색 실패")
    return [
        AwsDocument.model_validate(item)
        for item in result.structured_content["search_results"]
    ]
