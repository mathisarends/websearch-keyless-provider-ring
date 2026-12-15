from time import monotonic
from typing import Protocol

import httpx2

from .models import ProviderName, SearchHit, SearchQuery, SearchResult
from .providers import Exa, Firecrawl, Keenable, Parallel
from .resilience import CircuitState, Clock, ProviderRing


class SearchProvider(Protocol):
    async def __call__(self, query: SearchQuery) -> list[SearchHit]: ...


class WebSearch:
    """Web search without API keys: each query goes to the best provider available.

    This is the composition root. It fixes the provider priority and hands the
    providers to a ProviderRing, which owns failover and the circuit breakers.
    """

    def __init__(
        self,
        http_client: httpx2.AsyncClient,
        *,
        timeout_seconds: float = 5,
        clock: Clock = monotonic,
    ) -> None:
        # Best results first. Firecrawl comes last because its keyless quota is the scarcest.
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

    async def search(self, text: str, limit: int = 5) -> SearchResult:
        query = SearchQuery(text=text, limit=limit)
        provider, hits = await self._provider_ring(query)
        return SearchResult(provider=provider, hits=hits)

    def circuit_states(self) -> dict[ProviderName, CircuitState]:
        return self._provider_ring.circuit_states()
