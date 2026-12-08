import asyncio

import pytest

from ble_diag_console.application.connection import ConnectionSession
from ble_diag_console.domain.errors import InvalidTransitionError
from ble_diag_console.domain.session import MAX_RETRY, Phase
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class FakeTransport:
    """Scripted outcomes: ``connect_results`` / ``probe_results`` are consumed per call
    (True = success); when exhausted, calls succeed."""

    def __init__(self, *, connect_results=(), probe_results=()) -> None:
        self.connect_results = list(connect_results)
        self.probe_results = list(probe_results)
        self.on_disconnect = None
        self.connects = 0
        self.disconnects = 0

    async def connect(self, address, *, on_disconnect=None):
        self.connects += 1
        if self.connect_results and not self.connect_results.pop(0):
            raise ConnectionError("simulated: device not found")
        self.on_disconnect = on_disconnect

    async def disconnect(self):
        self.disconnects += 1
        if self.on_disconnect is not None:
            self.on_disconnect()

    async def read(self, uuid):
        if self.probe_results and not self.probe_results.pop(0):
            raise ConnectionError("simulated: ATT 0x0F Insufficient Encryption")
        return b"\x01"

    def drop(self):
        """The device goes away (out of range, reboot)."""
        self.on_disconnect()


class Recorder:
    def __init__(self):
        self.sleeps: list[float] = []

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        await asyncio.sleep(0)


def make(transport, profile, recorder=None):
    phases = []
    session = ConnectionSession(
        transport,
        profile,
        "AA:BB",
        on_change=lambda s: phases.append(s.phase),
        sleep=(recorder or Recorder()).sleep,
        reconnect_delays=(1.0, 2.0, 4.0),
    )
    return session, phases


async def settle():
    # Let call_soon_threadsafe callbacks and the reconnect task start.
    for _ in range(3):
        await asyncio.sleep(0)


def test_connect_establishes_encryption(profile):
    async def scenario():
        session, phases = make(FakeTransport(), profile)
        await session.connect()
        return session, phases

    session, phases = asyncio.run(scenario())
    assert phases == [Phase.CONNECTING, Phase.CONNECTED]
    assert session.state.can_write


def test_connect_without_encryption_is_read_only_and_can_retry_the_probe(profile):
    async def scenario():
        session, _ = make(FakeTransport(probe_results=[False]), profile)
        await session.connect()
        read_only = session.state.read_only
        assert await session.retry_probe()
        return read_only, session.state.can_write

    assert asyncio.run(scenario()) == (True, True)


def test_failed_first_connection_goes_back_to_idle_and_raises(profile):
    async def scenario():
        session, phases = make(FakeTransport(connect_results=[False]), profile)
        with pytest.raises(ConnectionError):
            await session.connect()
        return phases

    assert asyncio.run(scenario()) == [Phase.CONNECTING, Phase.IDLE]


def test_link_loss_reconnects_automatically(profile):
    async def scenario():
        transport, recorder = FakeTransport(), Recorder()
        session, phases = make(transport, profile, recorder)
        await session.connect()
        transport.connect_results = [False, True]
        transport.drop()
        await settle()
        await session.wait_reconnect()
        return session, phases, recorder

    session, phases, recorder = asyncio.run(scenario())
    assert session.state.phase is Phase.CONNECTED
    assert recorder.sleeps == [1.0, 2.0]  # the wait grows per attempt
    assert phases[-3:] == [Phase.RECONNECTING, Phase.RECONNECTING, Phase.CONNECTED]


def test_gives_up_after_three_failures_and_user_can_reconnect(profile):
    async def scenario():
        transport, recorder = FakeTransport(), Recorder()
        session, _ = make(transport, profile, recorder)
        await session.connect()
        transport.connect_results = [False] * MAX_RETRY
        transport.drop()
        await settle()
        await session.wait_reconnect()
        lost = session.state.phase
        attempts = transport.connects
        await session.reconnect()
        await session.wait_reconnect()
        return lost, attempts, session.state.phase

    lost, attempts, final = asyncio.run(scenario())
    assert lost is Phase.LOST
    assert attempts == 1 + MAX_RETRY  # no attempt after giving up
    assert final is Phase.CONNECTED


def test_user_disconnect_does_not_trigger_auto_reconnect(profile):
    async def scenario():
        transport = FakeTransport()
        session, phases = make(transport, profile)
        await session.connect()
        await session.disconnect()  # the fake reports the drop, as bleak does
        await settle()
        return session, phases, transport

    session, phases, transport = asyncio.run(scenario())
    assert session.state.phase is Phase.IDLE
    assert Phase.RECONNECTING not in phases
    assert transport.connects == 1


def test_disconnect_during_reconnect_stops_the_attempts(profile):
    async def scenario():
        transport = FakeTransport()
        gate = asyncio.Event()

        async def slow_sleep(_):
            await gate.wait()

        session = ConnectionSession(transport, profile, "AA:BB", sleep=slow_sleep)
        await session.connect()
        transport.drop()
        await settle()
        await session.disconnect()
        gate.set()
        await settle()
        return session, transport

    session, transport = asyncio.run(scenario())
    assert session.state.phase is Phase.IDLE
    assert transport.connects == 1


def test_disconnect_is_refused_while_ota_runs(profile):
    async def scenario():
        session, _ = make(FakeTransport(), profile)
        await session.connect()
        session._set(session.state.start_ota())  # OTA itself arrives with item 7
        with pytest.raises(InvalidTransitionError):
            await session.disconnect()

    asyncio.run(scenario())
