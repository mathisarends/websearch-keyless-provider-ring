import asyncio

import pytest
from fakes import FakeClock

from keyless_search.resilience import (
    BreakerPolicy,
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
    ProviderUnavailableError,
    RequestRejectedError,
)


@pytest.fixture
def breaker(clock: FakeClock) -> CircuitBreaker:
    return CircuitBreaker("test", clock=clock)


def _fail(breaker: CircuitBreaker, retry_after: float | None = None) -> None:
    with pytest.raises(ProviderUnavailableError), breaker.guard():
        raise ProviderUnavailableError("down", retry_after=retry_after)


def _succeed(breaker: CircuitBreaker) -> None:
    with breaker.guard():
        pass


class _SlowCall:
    def __init__(self, breaker: CircuitBreaker) -> None:
        self._guard = breaker.guard()
        self._guard.__enter__()

    def succeed(self) -> None:
        self._guard.__exit__(None, None, None)

    def fail(self) -> None:
        error = ProviderUnavailableError("slow call failed")
        self._guard.__exit__(ProviderUnavailableError, error, None)


class TestClosedCircuit:
    def test_opens_once_failures_reach_the_threshold(self, clock: FakeClock) -> None:
        policy = BreakerPolicy(failure_threshold=2)
        breaker = CircuitBreaker("test", policy=policy, clock=clock)
        _fail(breaker)
        assert breaker.state is CircuitState.CLOSED
        _fail(breaker)
        assert breaker.state is CircuitState.OPEN

    def test_success_resets_the_failure_count(self, clock: FakeClock) -> None:
        policy = BreakerPolicy(failure_threshold=2)
        breaker = CircuitBreaker("test", policy=policy, clock=clock)
        _fail(breaker)
        _succeed(breaker)
        _fail(breaker)
        assert breaker.state is CircuitState.CLOSED

    def test_retry_after_opens_at_once_for_the_given_time(
        self, clock: FakeClock
    ) -> None:
        policy = BreakerPolicy(failure_threshold=3)
        breaker = CircuitBreaker("test", policy=policy, clock=clock)
        _fail(breaker, retry_after=600)
        clock.advance(599)
        assert breaker.state is CircuitState.OPEN
        clock.advance(1)
        assert breaker.state is CircuitState.HALF_OPEN

    def test_rejected_request_does_not_count_as_failure(
        self, breaker: CircuitBreaker
    ) -> None:
        with pytest.raises(RequestRejectedError), breaker.guard():
            raise RequestRejectedError("bad request")
        assert breaker.state is CircuitState.CLOSED

    def test_cancelled_call_does_not_count_as_failure(
        self, breaker: CircuitBreaker
    ) -> None:
        with pytest.raises(asyncio.CancelledError), breaker.guard():
            raise asyncio.CancelledError
        assert breaker.state is CircuitState.CLOSED


class TestOpenCircuit:
    def test_refuses_calls_until_the_cooldown_has_passed(
        self, breaker: CircuitBreaker, clock: FakeClock
    ) -> None:
        _fail(breaker)
        with pytest.raises(CircuitOpenError, match="test is open"):
            _succeed(breaker)
        clock.advance(60)
        assert breaker.state is CircuitState.HALF_OPEN

    def test_cooldown_doubles_with_each_trip_up_to_the_maximum(
        self, clock: FakeClock
    ) -> None:
        policy = BreakerPolicy(base_cooldown_seconds=60, max_cooldown_seconds=200)
        breaker = CircuitBreaker("test", policy=policy, clock=clock)
        for cooldown in (60, 120, 200, 200):
            _fail(breaker)
            clock.advance(cooldown - 1)
            assert breaker.state is CircuitState.OPEN
            clock.advance(1)
            assert breaker.state is CircuitState.HALF_OPEN


class TestHalfOpenCircuit:
    def test_admits_a_single_probe_at_a_time(
        self, breaker: CircuitBreaker, clock: FakeClock
    ) -> None:
        _fail(breaker)
        clock.advance(60)
        with breaker.guard(), pytest.raises(CircuitOpenError, match="half_open"):
            _succeed(breaker)
        assert breaker.state is CircuitState.CLOSED

    def test_successful_probe_resets_the_backoff(
        self, breaker: CircuitBreaker, clock: FakeClock
    ) -> None:
        _fail(breaker)
        clock.advance(60)
        _fail(breaker)
        clock.advance(120)
        _succeed(breaker)
        _fail(breaker)
        clock.advance(60)
        assert breaker.state is CircuitState.HALF_OPEN

    def test_probe_ending_without_a_verdict_frees_the_next_probe(
        self, breaker: CircuitBreaker, clock: FakeClock
    ) -> None:
        _fail(breaker)
        clock.advance(60)
        with pytest.raises(RequestRejectedError), breaker.guard():
            raise RequestRejectedError("bad request")
        _succeed(breaker)
        assert breaker.state is CircuitState.CLOSED


class TestOutcomesFromAnEarlierPhase:
    def test_late_success_cannot_close_a_circuit_that_opened_meanwhile(
        self, breaker: CircuitBreaker
    ) -> None:
        slow_call = _SlowCall(breaker)
        _fail(breaker)
        slow_call.succeed()
        assert breaker.state is CircuitState.OPEN

    def test_late_failure_cannot_reopen_a_circuit_that_recovered_meanwhile(
        self, breaker: CircuitBreaker, clock: FakeClock
    ) -> None:
        slow_call = _SlowCall(breaker)
        _fail(breaker)
        clock.advance(60)
        _succeed(breaker)
        slow_call.fail()
        assert breaker.state is CircuitState.CLOSED
