"""The one place that turns HTTP outcomes into the ring's error contract.

Adapters send and parse through these helpers, so none of them handles an httpx
or pydantic error itself.
"""

from collections.abc import Mapping

import httpx2
from pydantic import BaseModel, ValidationError

from keyless_search.resilience import ProviderUnavailableError, RequestRejectedError

# These statuses mean the request itself is at fault, so no other provider would accept it.
_REJECTED_STATUSES = frozenset({400, 413, 422})


async def post_json(
    http_client: httpx2.AsyncClient,
    url: str,
    body: Mapping[str, object],
    *,
    headers: Mapping[str, str] | None = None,
) -> httpx2.Response:
    try:
        response = await http_client.post(url, json=body, headers=headers)
    except httpx2.RequestError as error:
        raise ProviderUnavailableError(type(error).__name__) from error

    status = response.status_code
    if status in _REJECTED_STATUSES:
        raise RequestRejectedError(
            f"{response.url.host} rejected the request (HTTP {status})"
        )
    if response.is_error:
        raise ProviderUnavailableError(
            f"HTTP {status}", retry_after=_retry_after_seconds(response)
        )
    return response


def parse_json[Model: BaseModel](model: type[Model], data: str | bytes) -> Model:
    """Validate a provider's answer. An answer of the wrong shape counts as an outage."""
    try:
        return model.model_validate_json(data)
    except ValidationError as error:
        raise ProviderUnavailableError("unexpected response shape") from error


def _retry_after_seconds(response: httpx2.Response) -> float | None:
    # Only the delay-seconds form. An HTTP date falls back to the computed backoff.
    value = response.headers.get("Retry-After", "").strip()
    return float(value) if value.isdecimal() else None
