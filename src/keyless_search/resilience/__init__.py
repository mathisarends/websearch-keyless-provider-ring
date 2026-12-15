"""Generic failover between interchangeable providers. Knows nothing about search or HTTP."""

from .circuit_breaker import BreakerPolicy, CircuitBreaker, CircuitState, Clock
from .errors import (
    AllProvidersUnavailableError,
    CircuitOpenError,
    ProviderError,
    ProviderUnavailableError,
    RequestRejectedError,
)
from .provider_ring import ProviderRing

__all__ = [
    "AllProvidersUnavailableError",
    "BreakerPolicy",
    "CircuitBreaker",
    "CircuitOpenError",
    "CircuitState",
    "Clock",
    "ProviderError",
    "ProviderRing",
    "ProviderUnavailableError",
    "RequestRejectedError",
]
