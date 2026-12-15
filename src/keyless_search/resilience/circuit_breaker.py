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
    """When a circuit opens and how long it stays open.

    Every trip in a row doubles the cooldown, so a provider that is out of quota
    gets probed rarely while the next provider serves the traffic. A Retry-After
    hint from the provider opens the circuit at once and sets the cooldown.
    """

    failure_threshold: int = 1
    base_cooldown_seconds: float = 60
    max_cooldown_seconds: float = 3600

    def cooldown_seconds(self, trips: int, retry_after: float | None) -> float:
        if retry_after is None:
            seconds = self.base_cooldown_seconds * 2 ** (trips - 1)
        else:
            seconds = retry_after
        return min(max(seconds, 1), self.max_cooldown_seconds)


@dataclass(frozen=True, slots=True)
class _Admission:
    generation: int
    is_probe: bool


class CircuitBreaker:
    """Guards the calls to one provider.

    closed     every call passes; ``failure_threshold`` failures in a row open it
    open       every call is refused until the cooldown has passed
    half-open  one probe passes; success closes the circuit, failure opens it
               again with a longer cooldown

    Each outcome is matched to the phase its call started in: a slow call that
    began before the circuit opened or recovered cannot flip the state later.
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
        self._consecutive_failures = 0
        self._trips = 0
        self._retry_at: float | None = None
        self._probe_in_flight = False
        self._generation = 0

    @property
    def state(self) -> CircuitState:
        if self._retry_at is None:
            return CircuitState.CLOSED
        if self._clock() < self._retry_at:
            return CircuitState.OPEN
        return CircuitState.HALF_OPEN

    @contextmanager
    def guard(self) -> Generator[None]:
        """Admit one call or raise CircuitOpenError, then record how it went.

        A ProviderUnavailableError from the block counts as a failure and a clean
        exit as a success. Any other exception, cancellation included, leaves the
        circuit as it was.
        """
        admission = self._admit()
        try:
            yield
        except ProviderUnavailableError as error:
            self._record_failure(admission, error)
            raise
        else:
            self._record_success(admission)
        finally:
            if admission.is_probe:
                self._probe_in_flight = False

    def _admit(self) -> _Admission:
        state = self.state
        if state is CircuitState.CLOSED:
            return _Admission(self._generation, is_probe=False)
        if state is CircuitState.HALF_OPEN and not self._probe_in_flight:
            self._probe_in_flight = True
            return _Admission(self._generation, is_probe=True)
        raise CircuitOpenError(f"Circuit {self._name} is {state}")

    def _record_success(self, admission: _Admission) -> None:
        if admission.generation != self._generation:
            return
        if admission.is_probe:
            self._close()
        else:
            self._consecutive_failures = 0

    def _record_failure(
        self, admission: _Admission, error: ProviderUnavailableError
    ) -> None:
        if admission.generation != self._generation:
            return
        self._consecutive_failures += 1
        if (
            admission.is_probe
            or error.retry_after is not None
            or self._consecutive_failures >= self._policy.failure_threshold
        ):
            self._open(error)

    def _open(self, error: ProviderUnavailableError) -> None:
        self._trips += 1
        cooldown = self._policy.cooldown_seconds(self._trips, error.retry_after)
        self._retry_at = self._clock() + cooldown
        self._generation += 1
        logger.warning("Circuit %s opened for %.0fs: %s", self._name, cooldown, error)

    def _close(self) -> None:
        self._consecutive_failures = 0
        self._trips = 0
        self._retry_at = None
        self._generation += 1
        logger.info("Circuit %s closed", self._name)
