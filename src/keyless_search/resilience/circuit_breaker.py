import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from time import monotonic

from .errors import CircuitOpenError, ProviderUnavailableError

logger = logging.getLogger(__name__)

type Clock = Callable[[], float]


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(frozen=True, slots=True)
class BreakerPolicy:
    """When a circuit opens and how long it stays open."""

    failure_threshold: int = 1
    base_cooldown_seconds: float = 60
    max_cooldown_seconds: float = 3600

    def cooldown_seconds(
        self, consecutive_trips: int, retry_after: float | None
    ) -> float:
        """Double the cooldown with every trip in a row, unless the provider named a pause."""
        if retry_after is None:
            seconds = self.base_cooldown_seconds * 2 ** (consecutive_trips - 1)
        else:
            seconds = retry_after
        return min(max(seconds, 1), self.max_cooldown_seconds)


@dataclass(frozen=True, slots=True)
class _Call:
    phase: int
    is_probe: bool


class CircuitBreaker:
    """Guards the calls to one provider.

    closed     Calls pass. ``failure_threshold`` failures in a row open the circuit.
    open       Calls are refused until the cooldown has passed.
    half-open  One probe call passes. Success closes the circuit, failure opens
               it again for twice as long.

    Calls overlap in asyncio, so every call remembers the phase it was admitted
    in. If the circuit has opened or closed since then, the call's outcome says
    nothing about the provider's current health and is ignored.
    """

    def __init__(
        self,
        name: str,
        *,
        policy: BreakerPolicy | None = None,
        clock: Clock = monotonic,
    ) -> None:
        self._name = name
        self._policy = policy or BreakerPolicy()
        self._clock = clock
        self._open_until: float | None = None
        self._consecutive_failures = 0
        self._consecutive_trips = 0
        self._probe_in_flight = False
        self._phase = 0

    @property
    def state(self) -> CircuitState:
        if self._open_until is None:
            return CircuitState.CLOSED
        if self._clock() < self._open_until:
            return CircuitState.OPEN
        return CircuitState.HALF_OPEN

    @contextmanager
    def guard(self) -> Generator[None]:
        """Admit one call or raise CircuitOpenError, then record how the call went.

        ProviderUnavailableError counts as a failure and a clean exit as a
        success. Any other exception, cancellation included, changes nothing.
        """
        call = self._admit()
        try:
            yield
        except ProviderUnavailableError as error:
            self._record_failure(call, error)
            raise
        else:
            self._record_success(call)
        finally:
            if call.is_probe:
                self._probe_in_flight = False

    def _admit(self) -> _Call:
        state = self.state
        if state is CircuitState.CLOSED:
            return _Call(self._phase, is_probe=False)
        if state is CircuitState.HALF_OPEN and not self._probe_in_flight:
            self._probe_in_flight = True
            return _Call(self._phase, is_probe=True)
        raise CircuitOpenError(f"Circuit {self._name} is {state}")

    def _record_success(self, call: _Call) -> None:
        if call.phase != self._phase:
            return
        if call.is_probe:
            self._close()
        else:
            self._consecutive_failures = 0

    def _record_failure(self, call: _Call, error: ProviderUnavailableError) -> None:
        if call.phase != self._phase:
            return
        self._consecutive_failures += 1
        should_open = (
            call.is_probe
            or error.retry_after is not None
            or self._consecutive_failures >= self._policy.failure_threshold
        )
        if should_open:
            self._open(error)

    def _open(self, error: ProviderUnavailableError) -> None:
        self._consecutive_trips += 1
        cooldown = self._policy.cooldown_seconds(
            self._consecutive_trips, error.retry_after
        )
        self._open_until = self._clock() + cooldown
        self._phase += 1
        logger.warning("Circuit %s opened for %.0fs: %s", self._name, cooldown, error)

    def _close(self) -> None:
        self._open_until = None
        self._consecutive_failures = 0
        self._consecutive_trips = 0
        self._phase += 1
        logger.info("Circuit %s closed", self._name)
