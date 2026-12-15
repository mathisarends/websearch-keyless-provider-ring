# keyless-search

Web search with no API keys. Four public search APIs sit behind one call. Each
one has its own circuit breaker, and every query goes to the best provider that
is currently healthy.

This repository is an architecture reference: it extracts the provider ring from
Cara's `web_search` extension into a minimal, standalone package.

```bash
uv sync
uv run python -m keyless_search "python asyncio timeout" --limit 3
uv run pytest
```

```python
async with httpx2.AsyncClient(headers={"User-Agent": "my-app"}) as http_client:
    web_search = WebSearch(http_client)
    result = await web_search.search("python asyncio timeout", limit=3)
    result.provider  # ProviderName.EXA
    result.hits  # list[SearchHit(url, title, snippet)]
```

## Layers

```
keyless_search/
├── web_search.py      composition root: provider priority, input -> SearchQuery
├── models.py          domain: SearchQuery, SearchHit, SearchResult, ProviderName
├── resilience/        generic, knows nothing about search or HTTP
│   ├── errors.py          the error contract between providers and the ring
│   ├── circuit_breaker.py one breaker per provider: closed / open / half-open
│   └── provider_ring.py   failover in priority order, timeout per attempt
└── providers/         adapters, one per vendor API
    ├── http.py            HTTP outcomes -> error contract (the only place that does this)
    ├── mcp.py             minimal MCP tools/call over streamable HTTP
    ├── hits.py            shared vendor hit shape -> SearchHit
    └── exa.py, keenable.py, parallel.py, firecrawl.py
```

Dependencies point inwards: `web_search` wires `providers` into a `ProviderRing`.
`providers` depend on `models` and on the error contract in `resilience`.
`resilience` depends on nothing and can drive any other kind of provider, such as
weather, geocoding or LLMs.

## The error contract

The ring and the breakers make decisions based only on the exception type.
Adapters translate vendor-specific failures at the edge, in `providers/http.py`.

| Raised by an adapter | Meaning | Ring | Breaker |
|---|---|---|---|
| `ProviderUnavailableError` | outage, 429/5xx, network error, malformed answer, timeout | tries the next provider | counts a failure |
| `RequestRejectedError` | 400/413/422: the request itself is wrong | raises to the caller | ignores it |
| anything else (bugs, cancellation) | not a provider problem | raises to the caller | ignores it |

Invalid input (an empty query, a limit outside 1–10) fails when `SearchQuery` is
validated, so it never reaches a provider and never trips a breaker.

## Circuit breaker

```
          failures >= threshold
          or a Retry-After hint
 CLOSED ───────────────────────────▶ OPEN
   ▲                                  │ cooldown has passed
   │ probe succeeds                   ▼
   └───────────────────────────── HALF-OPEN ── probe fails ──▶ OPEN (cooldown x2)
                                   one probe at a time,
                                   other calls skip to the next provider
```

- **Cooldown**: 60 s, doubled for each trip in a row and capped at one hour.
  A provider that is out of quota is therefore probed rarely. A successful probe
  resets the backoff.
- **Retry-After**: if a provider sends the delay-seconds form, the circuit opens
  at once and the provider's value sets the cooldown.
- **One probe**: in the half-open state, only one call tests the provider.
  Concurrent calls go to the next provider instead of piling onto one that may
  still be failing.
- **Generations**: each call remembers the phase in which it was admitted. If a
  slow call started before the circuit opened or recovered, its result cannot
  change the state afterwards. This is the race that matters with concurrent
  asyncio requests.
- **Injected clock**: breakers read the time from a `Clock`, so tests move time
  forward explicitly instead of patching `time.monotonic`.

The default policy is `failure_threshold=1`. With keyless quotas, a single 429
already means the provider will not answer for a while. To change this, pass a
`BreakerPolicy` to `ProviderRing`.

## Adding a provider

1. Write an adapter in `providers/`: a class whose
   `async __call__(query: SearchQuery) -> list[SearchHit]` uses `post_json` /
   `parse_json` or `call_mcp_tool`, so failures already follow the contract.
2. Add a `ProviderName` member.
3. Put it into the priority list in `WebSearch.__init__`.

The ring, the breakers and the tests of the failover logic do not change.

## Reusing the ring

`ProviderRing` is generic over the provider names, the result type and the call
signature:

```python
forecast_ring = ProviderRing(
    "weather",
    [(WeatherProvider.OPEN_METEO, open_meteo), (WeatherProvider.WTTR, wttr)],
    timeout_seconds=8,
)
provider, forecast = await forecast_ring(coordinates)
```

## Providers

| Provider | Endpoint | Note |
|---|---|---|
| Exa | `mcp.exa.ai/mcp`, tool `web_search_exa` | MCP; answers with text blocks |
| Keenable | `api.keenable.ai/v1/search/public` | plain JSON |
| Parallel | `search.parallel.ai/mcp`, tool `web_search` | MCP; JSON inside a text part |
| Firecrawl | `api.firecrawl.dev/v2/search` | smallest keyless quota, so it comes last |
