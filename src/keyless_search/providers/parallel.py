from uuid import uuid4

import httpx2

from keyless_search.models import SearchHit, SearchQuery

from .http import parse_json
from .mcp import call_mcp_tool
from .vendor_hits import VendorResults, to_search_hits

_PARALLEL_MCP_URL = "https://search.parallel.ai/mcp"


class Parallel:
    """Parallel's public MCP server. Its tool answers with JSON inside the text."""

    def __init__(self, http_client: httpx2.AsyncClient) -> None:
        self._http_client = http_client
        self._session_id = uuid4().hex

    async def __call__(self, query: SearchQuery) -> list[SearchHit]:
        text = await call_mcp_tool(
            self._http_client,
            _PARALLEL_MCP_URL,
            "web_search",
            {
                "objective": query.text,
                "search_queries": [query.text],
                "session_id": self._session_id,
            },
        )
        payload = parse_json(VendorResults, text)
        return to_search_hits(payload.results, query.limit)
