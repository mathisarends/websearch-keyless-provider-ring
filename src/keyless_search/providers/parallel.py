from uuid import uuid4

import httpx2
from pydantic import BaseModel

from keyless_search.models import SearchHit, SearchQuery

from .hits import VendorResults, to_search_hits
from .http import parse_json
from .mcp import call_mcp_tool

_PARALLEL_MCP_URL = "https://search.parallel.ai/mcp"


class _ParallelArguments(BaseModel):
    objective: str
    search_queries: list[str]
    session_id: str


class Parallel:
    """Parallel's public MCP server. Its tool answers with JSON inside a text part."""

    def __init__(self, http_client: httpx2.AsyncClient) -> None:
        self._http_client = http_client
        self._session_id = uuid4().hex

    async def __call__(self, query: SearchQuery) -> list[SearchHit]:
        arguments = _ParallelArguments(
            objective=query.text,
            search_queries=[query.text],
            session_id=self._session_id,
        )
        text = await call_mcp_tool(
            self._http_client, _PARALLEL_MCP_URL, "web_search", arguments
        )
        payload = parse_json(VendorResults, text)
        return to_search_hits(payload.results, query.limit)
