"""The contract between providers and the ring.

The ring and the circuit breakers decide only by the type of an exception, so a
provider has to say which kind of failure happened.
"""


class ProviderError(Exception):
    """Base class for every error raised by a ring or its providers."""


class ProviderUnavailableError(ProviderError):
    """The provider cannot answer right now; another provider may.

    Raised for an outage, a quota limit, a timeout or a malformed answer. The
    ring tries the next provider and the breaker counts a failure.
    ``retry_after`` is the pause in seconds the provider asked for, if any.
    """

    def __init__(self, reason: str, *, retry_after: float | None = None) -> None:
        super().__init__(reason)
        self.retry_after = retry_after


class RequestRejectedError(ProviderError):
    """The provider refused the request itself; every other provider would too.

    The ring raises it to the caller at once, and the breaker does not count it,
    because the provider is healthy.
    """


class CircuitOpenError(ProviderError):
    """The breaker refused the call without contacting the provider."""


class AllProvidersUnavailableError(ProviderError):
    """Every provider in the ring failed or is behind an open circuit."""
