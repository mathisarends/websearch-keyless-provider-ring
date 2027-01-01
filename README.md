# keyless-search

Web search for Python without an API key. One call asks Exa, Keenable, Parallel
and Firecrawl in that order and returns the first answer. A provider that fails
or runs out of its free quota is skipped until it recovers.

## Quickstart

You'll need Python 3.13+. Install from GitHub:

```bash
uv add git+https://github.com/mathisarends/websearch-keyless-provider-ring
```

```python
import asyncio

import httpx2

from keyless_search import WebSearch


async def main() -> None:
    async with httpx2.AsyncClient(headers={"User-Agent": "my-app"}) as http_client:
        web_search = WebSearch(http_client)
        result = await web_search("python asyncio timeout", limit=3)

        print("Answered by", result.provider)
        for hit in result.hits:
            print(hit.title, hit.url)


asyncio.run(main())
```

```text
Answered by exa
Coroutines and tasks — Python 3.15.3 documentation https://docs.python.org/3/library/asyncio-task.html
Put a Deadline on a Wait | Many Waits at Once — Python Land https://learn.python.land/lesson/async-python/many-waits-at-once/put-a-deadline-on-a-wait
Timeouts and cancellation · Tour of Python https://tourofpython.dev/tour/12-concurrency/07-timeouts/
```

Each hit has a `url`, a `title` and a `snippet` of up to 1000 characters.
`limit` goes from 1 to 10. To search from the shell, run
`uvx --from git+https://github.com/mathisarends/websearch-keyless-provider-ring keyless-search "python asyncio timeout"`.

## Handle failures

```python
from pydantic import ValidationError

from keyless_search import AllProvidersUnavailableError, RequestRejectedError

try:
    result = await web_search(question)
except AllProvidersUnavailableError:
    ...  # every provider is down or cooling off, so try again later
except RequestRejectedError:
    ...  # a provider refused this query itself, so a retry will not help
except ValidationError:
    ...  # the query is empty or the limit is outside 1 to 10
```

A provider gets five seconds to answer before the next one is asked. Change
that with `WebSearch(http_client, timeout_seconds=10)`.

## Check which providers are healthy

```python
for provider, state in web_search.circuit.states.items():
    print(provider, state)
```

```text
exa closed
keenable closed
parallel closed
firecrawl closed
```

## How the circuit breaker works

Every provider has its own breaker. A closed circuit lets calls through, and an
open one skips the provider without sending a request.

```mermaid
stateDiagram-v2
    state "Half-open" as HalfOpen
    [*] --> Closed
    Closed --> Open: the provider fails
    Open --> HalfOpen: the cooldown has passed
    HalfOpen --> Closed: the probe succeeds
    HalfOpen --> Open: the probe fails, the cooldown doubles
```

The cooldown starts at 60 seconds and doubles up to one hour. If the provider
sends `Retry-After`, the circuit stays open for exactly that long. A half-open
circuit lets one probe through, and other calls go to the next provider until
that probe returns.

## Fail over between your own providers

The ring behind `WebSearch` works for any set of interchangeable async
functions, for example two weather APIs.

```python
from keyless_search.resilience import BreakerPolicy, ProviderRing

forecast_ring = ProviderRing(
    "weather",
    [("open-meteo", open_meteo), ("wttr", wttr)],
    timeout_seconds=8,
    breaker_policy=BreakerPolicy(failure_threshold=3),
)
provider, forecast = await forecast_ring("Münster")
```

A function raises `ProviderUnavailableError` when it cannot answer right now.
The ring then asks the next one. Any other exception goes to the caller.
