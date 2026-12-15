from typing import Literal

import httpx2
from pydantic import AliasPath, BaseModel, Field

from keyless_search.models import SearchHit, SearchQuery

from .hits import VendorHit, to_search_hits
from .http import parse_json, post_json

_FIRECRAWL_URL = "https://api.firecrawl.dev/v2/search"


class _FirecrawlRequest(BaseModel):
    query: str
    limit: int


class _FirecrawlResponse(BaseModel):
    success: Literal[True]
    results: list[VendorHit] = Field(validation_alias=AliasPath("data", "web"))


class Firecrawl:
    """Firecrawl's search endpoint, which allows a small quota without an API key."""

    def __init__(self, http_client: httpx2.AsyncClient) -> None:
        self._http_client = http_client

    async def __call__(self, query: SearchQuery) -> list[SearchHit]:
        request = _FirecrawlRequest(query=query.text, limit=query.limit)
        response = await post_json(
            self._http_client, _FIRECRAWL_URL, request.model_dump(mode="json")
        )
        payload = parse_json(_FirecrawlResponse, response.content)
        return to_search_hits(payload.results, query.limit)
