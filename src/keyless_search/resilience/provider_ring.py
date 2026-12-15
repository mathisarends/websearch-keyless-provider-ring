import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from time import monotonic

from .circuit_breaker import BreakerPolicy, CircuitBreaker, CircuitState, Clock
from .errors import (
    AllProvidersUnavailableError,
    CircuitOpenError,
    ProviderUnavailableError,
)

logger = logging.getLogger(__name__)


class ProviderRing[Name: str, Result, **Params]:
    """Calls interchangeable providers in priority order, each behind its own breaker.

    The first provider that answers wins. A failing provider is skipped until its
    breaker lets a probe through, so traffic falls back to the next provider in
    line and returns to the preferred one as soon as it recovers.

    The ring knows nothing about HTTP: providers report a temporary outage as
    ProviderUnavailableError. Every other exception propagates unchanged.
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
        self._purpose = purpose
        self._providers = tuple(providers)
        self._timeout_seconds = timeout_seconds
        self._breakers = {
            name: CircuitBreaker(
                f"{purpose}/{name}", policy=breaker_policy, clock=clock
            )
            for name, _ in self._providers
        }
        if len(self._breakers) != len(self._providers):
            raise ValueError("Every provider in a ring needs a unique name.")

    def circuit_states(self) -> dict[Name, CircuitState]:
        return {name: breaker.state for name, breaker in self._breakers.items()}

    async def __call__(
        self, *args: Params.args, **kwargs: Params.kwargs
    ) -> tuple[Name, Result]:
        for name, provider in self._providers:
            try:
                with self._breakers[name].guard():
                    result = await self._call_with_timeout(provider, *args, **kwargs)
            except CircuitOpenError:
                continue
            except ProviderUnavailableError as error:
                logger.info(
                    "%s provider %s failed (%s), trying the next one",
                    self._purpose,
                    name,
                    error,
                )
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
