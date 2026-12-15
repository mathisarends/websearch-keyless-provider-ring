import httpx2

from keyless_search.models import SearchHit, SearchQuery

from .http import parse_json, post_json
from .vendor_hits import VendorResults, to_search_hits

_KEENABLE_URL = "https://api.keenable.ai/v1/search/public"


class Keenable:
    """Keenable's public search endpoint."""

    def __init__(self, http_client: httpx2.AsyncClient) -> None:
        self._http_client = http_client

    async def __call__(self, query: SearchQuery) -> list[SearchHit]:
        response = await post_json(
            self._http_client,
            _KEENABLE_URL,
            {"query": query.text, "max_results": query.limit},
            headers={"X-Keenable-Title": "keyless-search"},
        )
        payload = parse_json(VendorResults, response.content)
        return to_search_hits(payload.results, query.limit)
