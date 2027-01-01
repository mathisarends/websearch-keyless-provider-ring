import json
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

import httpx2
import pytest
from fakes import FakeClock

from keyless_search import (
    AllProvidersUnavailableError,
    CircuitState,
    ProviderName,
    RequestRejectedError,
    SearchHit,
    SearchResult,
    WebSearch,
)

EXA = "mcp.exa.ai"
KEENABLE = "api.keenable.ai"
PARALLEL = "search.parallel.ai"
FIRECRAWL = "api.firecrawl.dev"

type Vendors = Callable[[httpx2.Request], httpx2.Response]


@asynccontextmanager
async def _web_search(vendors: Vendors, clock: FakeClock) -> AsyncGenerator[WebSearch]:
    transport = httpx2.MockTransport(vendors)
    async with httpx2.AsyncClient(transport=transport) as http_client:
        yield WebSearch(http_client, clock=clock)


def _mcp_text(text: str) -> httpx2.Response:
    content = [{"type": "text", "text": text}]
    return httpx2.Response(200, json={"id": 1, "result": {"content": content}})


def _arguments(request: httpx2.Request) -> dict[str, object]:
    return json.loads(request.content)["params"]["arguments"]


class TestProviders:
    @pytest.mark.asyncio
    async def test_exa_answers_over_an_event_stream(self, clock: FakeClock) -> None:
        def vendors(request: httpx2.Request) -> httpx2.Response:
            assert _arguments(request) == {"query": "python", "numResults": 2}
            text = "Title: Python\nURL: https://python.org\nHighlights:\nThe language"
            message = {"id": 1, "result": {"content": [{"type": "text", "text": text}]}}
            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=f"event: message\ndata: {json.dumps(message)}\n\n",
            )

        async with _web_search(vendors, clock) as web_search:
            result = await web_search("  python ", limit=2)

        hit = SearchHit(
            url="https://python.org", title="Python", snippet="The language"
        )
        assert result == SearchResult(provider=ProviderName.EXA, hits=[hit])

    @pytest.mark.asyncio
    async def test_exa_separates_its_hits_with_a_line_of_dashes(
        self, clock: FakeClock
    ) -> None:
        def vendors(_: httpx2.Request) -> httpx2.Response:
            return _mcp_text(
                "Title: Python\nURL: https://python.org\nHighlights:\nThe language"
                "\n---\n"
                "Title: PyPI\nURL: https://pypi.org\nHighlights:\nThe package index"
            )

        async with _web_search(vendors, clock) as web_search:
            result = await web_search("python")

        assert result.hits == [
            SearchHit(url="https://python.org", title="Python", snippet="The language"),
            SearchHit(
                url="https://pypi.org", title="PyPI", snippet="The package index"
            ),
        ]

    @pytest.mark.asyncio
    async def test_failover_follows_the_priority_order_and_returns(
        self, clock: FakeClock
    ) -> None:
        calls: list[str] = []
        exa_recovered = False

        def vendors(request: httpx2.Request) -> httpx2.Response:
            calls.append(request.url.host)
            match request.url.host:
                case "mcp.exa.ai" if exa_recovered:
                    return _mcp_text("No results found.")
                case "mcp.exa.ai":
                    return httpx2.Response(
                        200, json={"id": 1, "result": {"isError": True}}
                    )
                case "api.keenable.ai":
                    assert json.loads(request.content) == {
                        "query": "python",
                        "max_results": 5,
                    }
                    return httpx2.Response(200, text="malformed")
                case "search.parallel.ai":
                    return httpx2.Response(503)
            assert json.loads(request.content) == {"query": "python", "limit": 5}
            hit = {"url": "https://python.org", "description": "Python"}
            return httpx2.Response(200, json={"success": True, "data": {"web": [hit]}})

        async with _web_search(vendors, clock) as web_search:
            first = await web_search("python")
            second = await web_search("python")
            exa_recovered = True
            clock.advance(60)
            recovered = await web_search("python")

        assert first.provider is ProviderName.FIRECRAWL
        assert first.hits[0].snippet == "Python"
        assert second.provider is ProviderName.FIRECRAWL
        assert recovered == SearchResult(provider=ProviderName.EXA, hits=[])
        assert calls == [EXA, KEENABLE, PARALLEL, FIRECRAWL, FIRECRAWL, EXA]

    @pytest.mark.asyncio
    async def test_connection_error_hands_over_to_the_next_provider(
        self, clock: FakeClock
    ) -> None:
        def vendors(request: httpx2.Request) -> httpx2.Response:
            if request.url.host == EXA:
                raise httpx2.ConnectError("refused", request=request)
            return httpx2.Response(
                200, json={"results": [{"url": "https://python.org"}]}
            )

        async with _web_search(vendors, clock) as web_search:
            result = await web_search("python")

        assert result.provider is ProviderName.KEENABLE


class TestCircuits:
    @pytest.mark.asyncio
    async def test_retry_after_sets_the_cooldown_of_a_rate_limited_provider(
        self, clock: FakeClock
    ) -> None:
        def vendors(request: httpx2.Request) -> httpx2.Response:
            if request.url.host == KEENABLE:
                return httpx2.Response(429, headers={"Retry-After": "600"})
            return httpx2.Response(503)

        async with _web_search(vendors, clock) as web_search:
            with pytest.raises(
                AllProvidersUnavailableError, match="temporarily unavailable"
            ):
                await web_search("python")
            clock.advance(60)
            after_a_minute = web_search.circuit.states
            clock.advance(540)
            after_ten_minutes = web_search.circuit.states

        assert after_a_minute == {
            ProviderName.EXA: CircuitState.HALF_OPEN,
            ProviderName.KEENABLE: CircuitState.OPEN,
            ProviderName.PARALLEL: CircuitState.HALF_OPEN,
            ProviderName.FIRECRAWL: CircuitState.HALF_OPEN,
        }
        assert after_ten_minutes[ProviderName.KEENABLE] is CircuitState.HALF_OPEN

    @pytest.mark.asyncio
    async def test_retry_after_as_a_date_falls_back_to_the_computed_cooldown(
        self, clock: FakeClock
    ) -> None:
        def vendors(_: httpx2.Request) -> httpx2.Response:
            date = "Wed, 21 Oct 2037 07:28:00 GMT"
            return httpx2.Response(429, headers={"Retry-After": date})

        async with _web_search(vendors, clock) as web_search:
            with pytest.raises(
                AllProvidersUnavailableError, match="temporarily unavailable"
            ):
                await web_search("python")
            clock.advance(60)
            states = web_search.circuit.states

        assert set(states.values()) == {CircuitState.HALF_OPEN}

    @pytest.mark.asyncio
    async def test_rejected_request_trips_nothing_and_does_not_fail_over(
        self, clock: FakeClock
    ) -> None:
        calls: list[str] = []

        def vendors(request: httpx2.Request) -> httpx2.Response:
            calls.append(request.url.host)
            return httpx2.Response(400)

        async with _web_search(vendors, clock) as web_search:
            with pytest.raises(RequestRejectedError, match=r"mcp\.exa\.ai rejected"):
                await web_search("python")
            states = web_search.circuit.states

        assert calls == [EXA]
        assert set(states.values()) == {CircuitState.CLOSED}

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("text", "limit"), [(" ", 5), ("python", 0), ("python", 11)]
    )
    async def test_invalid_query_never_reaches_a_provider(
        self, clock: FakeClock, text: str, limit: int
    ) -> None:
        calls: list[str] = []

        def vendors(request: httpx2.Request) -> httpx2.Response:
            calls.append(request.url.host)
            return httpx2.Response(500)

        async with _web_search(vendors, clock) as web_search:
            with pytest.raises(ValueError, match="validation error"):
                await web_search(text, limit)

        assert calls == []
