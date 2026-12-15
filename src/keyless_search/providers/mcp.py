"""Just enough of MCP's streamable HTTP transport to call one tool on a public, stateless server."""

from collections.abc import Iterator

import httpx2
from pydantic import BaseModel, Field

from keyless_search.resilience import ProviderUnavailableError

from .http import parse_json, post_json

_REQUEST_ID = 1


class _McpContent(BaseModel):
    type: str
    text: str | None = None


class _McpResult(BaseModel):
    is_error: bool = Field(default=False, validation_alias="isError")
    content: list[_McpContent] = Field(default_factory=list)


class _McpMessage(BaseModel):
    id: int | str | None = None
    result: _McpResult | None = None


async def call_mcp_tool(
    http_client: httpx2.AsyncClient, url: str, tool: str, arguments: BaseModel
) -> str:
    """Call ``tool`` and return the first text it answers with."""
    body: dict[str, object] = {
        "jsonrpc": "2.0",
        "id": _REQUEST_ID,
        "method": "tools/call",
        "params": {
            "name": tool,
            "arguments": arguments.model_dump(mode="json", by_alias=True),
        },
    }
    response = await post_json(
        http_client,
        url,
        body,
        headers={"Accept": "application/json, text/event-stream"},
    )
    for payload in _payloads(response):
        message = parse_json(_McpMessage, payload)
        if message.id != _REQUEST_ID:
            continue
        if message.result is None or message.result.is_error:
            raise ProviderUnavailableError(f"MCP tool {tool} failed")
        for part in message.result.content:
            if part.type == "text" and part.text is not None:
                return part.text
    raise ProviderUnavailableError(f"MCP tool {tool} returned no text")


def _payloads(response: httpx2.Response) -> Iterator[str | bytes]:
    if "text/event-stream" not in response.headers.get("content-type", ""):
        yield response.content
        return
    for event in httpx2.EventSource(response):
        if event.data:
            yield event.data
