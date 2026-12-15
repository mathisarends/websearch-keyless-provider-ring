import httpx2
from pydantic import BaseModel

from keyless_search.models import SearchHit, SearchQuery

from .hits import VendorResults, to_search_hits
from .http import parse_json, post_json

_KEENABLE_URL = "https://api.keenable.ai/v1/search/public"


class _KeenableRequest(BaseModel):
    query: str
    max_results: int


class Keenable:
    def __init__(self, http_client: httpx2.AsyncClient) -> None:
        self._http_client = http_client

    async def __call__(self, query: SearchQuery) -> list[SearchHit]:
        request = _KeenableRequest(query=query.text, max_results=query.limit)
        response = await post_json(
            self._http_client,
            _KEENABLE_URL,
            request.model_dump(mode="json"),
            headers={"X-Keenable-Title": "keyless-search"},
        )
        payload = parse_json(VendorResults, response.content)
        return to_search_hits(payload.results, query.limit)
