import re

import httpx2

from keyless_search.models import SearchHit, SearchQuery
from keyless_search.resilience import ProviderUnavailableError

from .mcp import call_mcp_tool

_EXA_MCP_URL = "https://mcp.exa.ai/mcp"

# Exa answers with text blocks separated by "---", one block per hit:
#
#   Title: Coroutines and Tasks
#   URL: https://docs.python.org/3/library/asyncio-task.html
#   Highlights:
#   asyncio.timeout(delay) returns an asynchronous context manager ...
_BLOCK_SEPARATOR = "\n---\n"
_URL_LINE = re.compile(r"^URL:[ \t]*(https?://\S+)", re.MULTILINE)
_TITLE_LINE = re.compile(r"^Title:[ \t]*(.*)$", re.MULTILINE)


class Exa:
    """Exa's public MCP server."""

    def __init__(self, http_client: httpx2.AsyncClient) -> None:
        self._http_client = http_client

    async def __call__(self, query: SearchQuery) -> list[SearchHit]:
        text = await call_mcp_tool(
            self._http_client,
            _EXA_MCP_URL,
            "web_search_exa",
            {"query": query.text, "numResults": query.limit},
        )
        return _parse_hits(text)[: query.limit]


def _parse_hits(text: str) -> list[SearchHit]:
    hits = [_parse_block(block) for block in text.split(_BLOCK_SEPARATOR)]
    found = [hit for hit in hits if hit is not None]
    if not found and not text.strip().lower().startswith("no results"):
        raise ProviderUnavailableError("unrecognized Exa response")
    return found


def _parse_block(block: str) -> SearchHit | None:
    url = _URL_LINE.search(block)
    if url is None:
        return None
    title = _TITLE_LINE.search(block)
    return SearchHit(
        url=url[1],
        title=title[1] if title else "",
        snippet=block.partition("Highlights:")[2].strip(),
    )
