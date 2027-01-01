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
    """Web search without API keys: each query goes to the best provider available.

    This is the composition root. It sets the provider priority and hands the
    providers to a ProviderRing, which handles failover and the circuit breakers.
    """

    def __init__(
        self,
        http_client: httpx2.AsyncClient,
        *,
        timeout_seconds: float = 5,
        clock: Clock = monotonic,
    ) -> None:
        # Best results first. Firecrawl comes last because its keyless quota is the smallest.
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
        """Return the hits of the best provider that can answer right now."""
        query = SearchQuery(text=text, limit=limit)
        provider, hits = await self._provider_ring(query)
        return SearchResult(provider=provider, hits=hits)

    @property
    def circuit(self) -> Circuits[ProviderName]:
        """The breakers of this search, for example ``web_search.circuit.states``."""
        return self._provider_ring.circuit
