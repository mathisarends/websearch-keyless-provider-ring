"""Calls one tool on a public MCP server.

Exa and Parallel offer their search without an API key only through public MCP
servers. Their REST APIs require a key. A single MCP tool call is a JSON-RPC
request sent by HTTP POST. The server answers either with plain JSON or with a
stream of server-sent events, and the reply is the message that carries our
request id. That is all of MCP these adapters need, so there is no SDK.
"""

from collections.abc import Iterator, Mapping

import httpx2
from pydantic import BaseModel, Field

from keyless_search.resilience import ProviderUnavailableError

from .http import parse_json, post_json

_REQUEST_ID = 1


class _Content(BaseModel):
    type: str
    text: str | None = None


class _ToolResult(BaseModel):
    is_error: bool = Field(default=False, validation_alias="isError")
    content: list[_Content] = Field(default_factory=list)


class _Message(BaseModel):
    id: int | str | None = None
    result: _ToolResult | None = None


async def call_mcp_tool(
    http_client: httpx2.AsyncClient,
    url: str,
    tool: str,
    arguments: Mapping[str, object],
) -> str:
    """Return the text that ``tool`` answers with."""
    request = {
        "jsonrpc": "2.0",
        "id": _REQUEST_ID,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    response = await post_json(
        http_client,
        url,
        request,
        headers={"Accept": "application/json, text/event-stream"},
    )
    result = _find_reply(response).result
    if result is None or result.is_error:
        raise ProviderUnavailableError(f"MCP tool {tool} failed")
    for part in result.content:
        if part.type == "text" and part.text is not None:
            return part.text
    raise ProviderUnavailableError(f"MCP tool {tool} answered without text")


def _find_reply(response: httpx2.Response) -> _Message:
    for payload in _payloads(response):
        message = parse_json(_Message, payload)
        if message.id == _REQUEST_ID:
            return message
    raise ProviderUnavailableError("MCP server sent no reply")


def _payloads(response: httpx2.Response) -> Iterator[str | bytes]:
    if "text/event-stream" not in response.headers.get("content-type", ""):
        yield response.content
        return
    for event in httpx2.EventSource(response):
        if event.data:
            yield event.data
