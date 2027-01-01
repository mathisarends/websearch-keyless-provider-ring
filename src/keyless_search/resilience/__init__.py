"""Failover between interchangeable providers. Nothing here knows about search or HTTP."""

from .circuit_breaker import BreakerPolicy, CircuitBreaker, CircuitState, Clock
from .errors import (
    AllProvidersUnavailableError,
    CircuitOpenError,
    ProviderError,
    ProviderUnavailableError,
    RequestRejectedError,
)
from .provider_ring import Circuits, ProviderRing

__all__ = [
    "AllProvidersUnavailableError",
    "BreakerPolicy",
    "CircuitBreaker",
    "CircuitOpenError",
    "CircuitState",
    "Circuits",
    "Clock",
    "ProviderError",
    "ProviderRing",
    "ProviderUnavailableError",
    "RequestRejectedError",
]
