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
    def __init__(self, breakers: Mapping[Name, CircuitBreaker]) -> None:
        self._breakers = breakers

    @property
    def states(self) -> dict[Name, CircuitState]:
        return {name: breaker.state for name, breaker in self._breakers.items()}


class ProviderRing[Name: str, Result, **Params]:
    def __init__(
        self,
        purpose: str,
        providers: Sequence[tuple[Name, Callable[Params, Awaitable[Result]]]],
        *,
        timeout_seconds: float,
        breaker_policy: BreakerPolicy | None = None,
        clock: Clock = monotonic,
    ) -> None:
        self._purpose = purpose
        self._timeout_seconds = timeout_seconds
        self._providers = _by_unique_name(providers)
        self._breakers = {
            name: CircuitBreaker(name, policy=breaker_policy, clock=clock)
            for name in self._providers
        }
        self.circuit = Circuits(self._breakers)

    async def __call__(
        self, *args: Params.args, **kwargs: Params.kwargs
    ) -> tuple[Name, Result]:
        for name, provider in self._providers.items():
            try:
                with self._breakers[name].guard():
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


def _by_unique_name[Name: str, Provider](
    providers: Sequence[tuple[Name, Provider]],
) -> dict[Name, Provider]:
    by_name = dict(providers)
    if len(by_name) != len(providers):
        # smelt: ignore[modeling/prefer-domain-exception] -- a wiring mistake, not a provider failure
        raise ValueError("Every provider in a ring needs a unique name.")
    return by_name
