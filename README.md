# keyless-search

Web search without API keys. Four public search APIs sit behind a single call.
Each API has its own circuit breaker, and every query goes to the best provider
that is healthy at that moment.

This repository is an architecture reference. It extracts the provider ring from
Cara's `web_search` extension into a small standalone package.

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
result.hits  # [SearchHit(url=..., title=..., snippet=...), ...]
```

## How a query flows

1. `WebSearch.search` checks the input by building a `SearchQuery`. An empty
   query or a limit outside 1–10 fails here, before any provider sees it.
2. The `ProviderRing` asks the providers in priority order: Exa, Keenable,
   Parallel, then Firecrawl.
3. Each provider's `CircuitBreaker` decides whether the call goes through. A
   provider that is cooling down is skipped without a request.
4. The adapter sends the request. `providers/http.py` turns every HTTP outcome
   into one of two errors: `ProviderUnavailableError` or `RequestRejectedError`.
5. The first answer wins. If no provider can answer, the ring raises
   `AllProvidersUnavailableError`.

## Layout

```
keyless_search/
├── web_search.py          composition root: provider priority and input validation
├── models.py              SearchQuery, SearchHit, SearchResult, ProviderName
├── resilience/            generic; knows nothing about search or HTTP
│   ├── errors.py              the contract between providers and the ring
│   ├── circuit_breaker.py     one breaker per provider
│   └── provider_ring.py       failover in priority order, with a timeout per attempt
└── providers/             one adapter per vendor API
    ├── http.py                turns HTTP outcomes into the error contract
    ├── mcp.py                 a single MCP tool call (see "Why MCP?")
    ├── vendor_hits.py         the hit shape that the JSON vendors share
    └── exa.py  keenable.py  parallel.py  firecrawl.py
```

Dependencies point inwards. `web_search` connects `providers` to a
`ProviderRing`. `providers` depend on `models` and on the error contract.
`resilience` depends on nothing in this package, so it can manage any other kind
of provider too, for example weather, geocoding or LLM APIs.

## Error contract

The ring and the breakers decide only by the type of an exception.

| An adapter raises | When | The ring | The breaker |
|---|---|---|---|
| `ProviderUnavailableError` | outage, 429 or 5xx, network error, malformed answer, timeout | asks the next provider | counts a failure |
| `RequestRejectedError` | 400, 413 or 422: the request itself is wrong | raises it to the caller | ignores it |
| any other exception | bugs, cancellation | raises it to the caller | ignores it |

## Circuit breaker

```
            failures reach the threshold,
            or the provider sends Retry-After
   CLOSED ──────────────────────────────────▶ OPEN
     ▲                                          │  the cooldown has passed
     │  the probe succeeds                      ▼
     └──────────────────────────────────── HALF-OPEN ── the probe fails ──▶ OPEN, twice as long
```

- **Cooldown.** It starts at 60 s and doubles with every further trip in a row,
  up to one hour. A provider that is out of quota is therefore probed only
  rarely. A successful probe resets the cooldown to 60 s.
- **Retry-After.** If the provider names a pause in seconds, the circuit opens
  at once for exactly that long.
- **One probe at a time.** While a half-open provider is being probed, other
  calls go to the next provider instead of piling onto one that may still be
  down.
- **Phases.** Calls overlap in asyncio, so each call remembers the phase it was
  admitted in. A slow call that started before the circuit opened or recovered
  cannot change the state afterwards.
- **Injected clock.** Breakers read the time from a `Clock`, so tests move time
  forward explicitly.

The default `failure_threshold` is 1. With keyless quotas, a single 429 already
means that the provider will not answer for a while. To change this, pass a
`BreakerPolicy` to `ProviderRing`.

## Why MCP?

Exa and Parallel offer their search without an API key only through public MCP
servers. Their REST APIs require a key. One MCP tool call is a JSON-RPC request
sent by HTTP POST. The server replies with plain JSON or with server-sent
events. `providers/mcp.py` covers exactly this case in one small module, so no
MCP SDK is needed.

| Provider | Endpoint | Protocol |
|---|---|---|
| Exa | `mcp.exa.ai/mcp`, tool `web_search_exa` | MCP; answers with text blocks |
| Keenable | `api.keenable.ai/v1/search/public` | JSON |
| Parallel | `search.parallel.ai/mcp`, tool `web_search` | MCP; answers with JSON inside a text part |
| Firecrawl | `api.firecrawl.dev/v2/search` | JSON; smallest keyless quota, so it comes last |

## Extending

**Add a provider:** write an adapter in `providers/`, which is a class with
`async __call__(query: SearchQuery) -> list[SearchHit]`. It sends through
`post_json` and `parse_json`, or through `call_mcp_tool`, so its errors already
follow the contract. Then add a `ProviderName` and put the adapter into the
priority list in `WebSearch`. The ring and the breakers stay as they are.

**Reuse the ring:** `ProviderRing` is generic over the provider names, the result
type and the call signature.

```python
forecast_ring = ProviderRing(
    "weather",
    [(WeatherProvider.OPEN_METEO, open_meteo), (WeatherProvider.WTTR, wttr)],
    timeout_seconds=8,
)
provider, forecast = await forecast_ring(coordinates)
```
