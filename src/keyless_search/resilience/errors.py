class ProviderError(Exception):
    """Base class for every error a provider ring or its providers raise."""


class ProviderUnavailableError(ProviderError):
    """A provider cannot serve the request right now.

    This is the only failure a circuit breaker counts and the only one the ring
    fails over on. ``retry_after`` is the provider's own hint in seconds, if it
    gave one.
    """

    def __init__(self, reason: str, *, retry_after: float | None = None) -> None:
        super().__init__(reason)
        self.retry_after = retry_after


class RequestRejectedError(ProviderError, ValueError):
    """A provider refused the request itself.

    The ring does not fail over, because the next provider would refuse the same
    request, and the breaker does not count it, because the provider is healthy.
    """


class CircuitOpenError(ProviderError):
    """A circuit breaker refused the call without contacting the provider."""


class AllProvidersUnavailableError(ProviderError):
    """Every provider in the ring failed or sits behind an open circuit."""
