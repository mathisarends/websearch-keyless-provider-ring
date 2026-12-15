import re

import httpx2
from pydantic import BaseModel, Field

from keyless_search.models import SearchHit, SearchQuery
from keyless_search.resilience import ProviderUnavailableError

from .mcp import call_mcp_tool

_EXA_MCP_URL = "https://mcp.exa.ai/mcp"
_BLOCK_SEPARATOR = "\n---\n"
_URL_LINE = re.compile(r"^URL:[ \t]*(https?://\S+)", re.MULTILINE)
_TITLE_LINE = re.compile(r"^Title:[ \t]*(.*)$", re.MULTILINE)


class _ExaArguments(BaseModel):
    query: str
    num_results: int = Field(serialization_alias="numResults")


class Exa:
    """Exa's public MCP server. It answers with text blocks, not JSON."""

    def __init__(self, http_client: httpx2.AsyncClient) -> None:
        self._http_client = http_client

    async def __call__(self, query: SearchQuery) -> list[SearchHit]:
        arguments = _ExaArguments(query=query.text, num_results=query.limit)
        text = await call_mcp_tool(
            self._http_client, _EXA_MCP_URL, "web_search_exa", arguments
        )
        return _parse_hits(text)[: query.limit]


def _parse_hits(text: str) -> list[SearchHit]:
    hits: list[SearchHit] = []
    for block in text.split(_BLOCK_SEPARATOR):
        url = _URL_LINE.search(block)
        if url is None:
            continue
        title = _TITLE_LINE.search(block)
        snippet = block.partition("Highlights:")[2].strip()
        hit = SearchHit(url=url[1], title=title[1] if title else "", snippet=snippet)
        hits.append(hit)
    if not hits and not text.strip().lower().startswith("no results"):
        raise ProviderUnavailableError("unrecognized Exa response")
    return hits
