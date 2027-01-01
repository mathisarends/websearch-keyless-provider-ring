import asyncio
from enum import StrEnum

import pytest
from fakes import FakeClock

from keyless_search.resilience import (
    AllProvidersUnavailableError,
    CircuitState,
    ProviderRing,
    ProviderUnavailableError,
    RequestRejectedError,
)


class Backend(StrEnum):
    PRIMARY = "primary"
    SECONDARY = "secondary"


class FakeProvider:
    def __init__(self, name: str) -> None:
        self.name = name
        self.calls = 0
        self.failure: Exception | None = None
        self.gate: asyncio.Event | None = None

    async def __call__(self, question: str) -> str:
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.failure is not None:
            raise self.failure
        return f"{self.name}: {question}"


type Ring = ProviderRing[Backend, str, [str]]


@pytest.fixture
def primary() -> FakeProvider:
    return FakeProvider("primary")


@pytest.fixture
def secondary() -> FakeProvider:
    return FakeProvider("secondary")


@pytest.fixture
def ring(primary: FakeProvider, secondary: FakeProvider, clock: FakeClock) -> Ring:
    providers = [(Backend.PRIMARY, primary), (Backend.SECONDARY, secondary)]
    return ProviderRing("test", providers, timeout_seconds=0.05, clock=clock)


class TestFailover:
    @pytest.mark.asyncio
    async def test_healthy_preferred_provider_answers(
        self, ring: Ring, secondary: FakeProvider
    ) -> None:
        assert await ring("ping") == (Backend.PRIMARY, "primary: ping")
        assert secondary.calls == 0

    @pytest.mark.asyncio
    async def test_unavailable_provider_hands_over_to_the_next(
        self, ring: Ring, primary: FakeProvider
    ) -> None:
        primary.failure = ProviderUnavailableError("down")
        assert await ring("ping") == (Backend.SECONDARY, "secondary: ping")
        assert ring.circuit.states[Backend.PRIMARY] is CircuitState.OPEN

    @pytest.mark.asyncio
    async def test_open_circuit_skips_the_provider_without_calling_it(
        self, ring: Ring, primary: FakeProvider
    ) -> None:
        primary.failure = ProviderUnavailableError("down")
        await ring("ping")
        await ring("ping")
        assert primary.calls == 1

    @pytest.mark.asyncio
    async def test_traffic_returns_to_the_preferred_provider_after_recovery(
        self, ring: Ring, primary: FakeProvider, clock: FakeClock
    ) -> None:
        primary.failure = ProviderUnavailableError("down")
        await ring("ping")
        primary.failure = None
        clock.advance(60)
        assert await ring("ping") == (Backend.PRIMARY, "primary: ping")
        assert ring.circuit.states[Backend.PRIMARY] is CircuitState.CLOSED

    @pytest.mark.asyncio
    async def test_slow_provider_times_out_and_hands_over(
        self, ring: Ring, primary: FakeProvider
    ) -> None:
        primary.gate = asyncio.Event()
        assert await ring("ping") == (Backend.SECONDARY, "secondary: ping")
        assert ring.circuit.states[Backend.PRIMARY] is CircuitState.OPEN

    @pytest.mark.asyncio
    async def test_all_providers_down_raises(
        self, ring: Ring, primary: FakeProvider, secondary: FakeProvider
    ) -> None:
        primary.failure = ProviderUnavailableError("down")
        secondary.failure = ProviderUnavailableError("down")
        with pytest.raises(AllProvidersUnavailableError, match="All test providers"):
            await ring("ping")

    @pytest.mark.asyncio
    async def test_rejected_request_is_raised_without_failover(
        self, ring: Ring, primary: FakeProvider, secondary: FakeProvider
    ) -> None:
        primary.failure = RequestRejectedError("bad request")
        with pytest.raises(RequestRejectedError, match="bad request"):
            await ring("ping")
        assert secondary.calls == 0
        assert ring.circuit.states[Backend.PRIMARY] is CircuitState.CLOSED


class TestRecoveryProbe:
    @pytest.mark.asyncio
    async def test_calls_during_a_probe_go_to_the_next_provider(
        self, ring: Ring, primary: FakeProvider, clock: FakeClock
    ) -> None:
        primary.failure = ProviderUnavailableError("down")
        await ring("ping")
        primary.failure = None
        primary.gate = asyncio.Event()
        clock.advance(60)

        async with asyncio.timeout(1):
            probe = asyncio.create_task(ring("probe"))
            await asyncio.sleep(0)
            assert await ring("during") == (Backend.SECONDARY, "secondary: during")
            primary.gate.set()
            assert await probe == (Backend.PRIMARY, "primary: probe")
        assert primary.calls == 2


def test_provider_names_must_be_unique(primary: FakeProvider) -> None:
    providers = [(Backend.PRIMARY, primary), (Backend.PRIMARY, primary)]
    with pytest.raises(ValueError, match="unique name"):
        ProviderRing("test", providers, timeout_seconds=1)
