from time import monotonic
from typing import Protocol

import httpx2

from .models import ProviderName, SearchHit, SearchQuery, SearchResult
from .providers import Exa, Firecrawl, Keenable, Parallel
from .resilience import Circuits, Clock, ProviderRing


class SearchProvider(Protocol):
    """What the ring expects from a search adapter.

    Return at most ``query.limit`` hits. Raise ProviderUnavailableError when this
    provider cannot answer right now, and RequestRejectedError when it refuses
    the request itself.
    """

    async def __call__(self, query: SearchQuery) -> list[SearchHit]: ...


class WebSearch:
    def __init__(
        self,
        http_client: httpx2.AsyncClient,
        *,
        timeout_seconds: float = 5,
        clock: Clock = monotonic,
    ) -> None:
        search_providers: list[tuple[ProviderName, SearchProvider]] = [
            (ProviderName.EXA, Exa(http_client)),
            (ProviderName.KEENABLE, Keenable(http_client)),
            (ProviderName.PARALLEL, Parallel(http_client)),
            (ProviderName.FIRECRAWL, Firecrawl(http_client)),
        ]
        self._provider_ring = ProviderRing(
            "web search",
            search_providers,
            timeout_seconds=timeout_seconds,
            clock=clock,
        )

    async def __call__(self, text: str, limit: int = 5) -> SearchResult:
        query = SearchQuery(text=text, limit=limit)
        provider, hits = await self._provider_ring(query)
        return SearchResult(provider=provider, hits=hits)

    @property
    def circuit(self) -> Circuits[ProviderName]:
        return self._provider_ring.circuit
