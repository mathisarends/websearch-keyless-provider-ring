import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from time import monotonic

from .circuit_breaker import BreakerPolicy, CircuitBreaker, CircuitState, Clock
from .errors import (
    AllProvidersUnavailableError,
    CircuitOpenError,
    ProviderUnavailableError,
)


class Circuits[Name: str]:
    """A read-only view of the breakers in a ring."""

    def __init__(self, breakers: Mapping[Name, CircuitBreaker]) -> None:
        self._breakers = breakers

    @property
    def states(self) -> dict[Name, CircuitState]:
        return {name: breaker.state for name, breaker in self._breakers.items()}


class ProviderRing[Name: str, Result, **Params]:
    """Calls interchangeable providers in priority order. Each provider has its own breaker.

    The first provider that answers wins. A failing provider is skipped until its
    breaker lets a probe through. In the meantime, traffic goes to the next
    provider in line, and it returns to the preferred one once that recovers.

    The ring knows nothing about HTTP. Providers report a temporary outage as
    ProviderUnavailableError, and every other exception passes through unchanged.
    """

    def __init__(
        self,
        purpose: str,
        providers: Sequence[tuple[Name, Callable[Params, Awaitable[Result]]]],
        *,
        timeout_seconds: float,
        breaker_policy: BreakerPolicy | None = None,
        clock: Clock = monotonic,
    ) -> None:
        names = [name for name, _ in providers]
        if len(set(names)) != len(names):
            raise ValueError("Every provider in a ring needs a unique name.")
        self._purpose = purpose
        self._timeout_seconds = timeout_seconds
        self._members = [
            (name, provider, CircuitBreaker(name, policy=breaker_policy, clock=clock))
            for name, provider in providers
        ]
        self.circuit = Circuits({name: breaker for name, _, breaker in self._members})

    async def __call__(
        self, *args: Params.args, **kwargs: Params.kwargs
    ) -> tuple[Name, Result]:
        """Return the name and the answer of the first provider that answers."""
        for name, provider, breaker in self._members:
            try:
                with breaker.guard():
                    result = await self._call_with_timeout(provider, *args, **kwargs)
            except (CircuitOpenError, ProviderUnavailableError):
                continue
            return name, result
        raise AllProvidersUnavailableError(
            f"All {self._purpose} providers are temporarily unavailable. Try again later."
        )

    async def _call_with_timeout(
        self,
        provider: Callable[Params, Awaitable[Result]],
        *args: Params.args,
        **kwargs: Params.kwargs,
    ) -> Result:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await provider(*args, **kwargs)
        except TimeoutError as error:
            raise ProviderUnavailableError(
                f"no answer within {self._timeout_seconds:g}s"
            ) from error
