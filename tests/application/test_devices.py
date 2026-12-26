import asyncio

import pytest

from ble_diag_console.application.devices import DeviceManager, merge_scan
from ble_diag_console.application.ports import DiscoveredDevice
from ble_diag_console.domain.session import Phase
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


A = DiscoveredDevice(address="AA", name="XIAO-A", rssi=-50)
B = DiscoveredDevice(address="BB", name="XIAO-B", rssi=-60)
C = DiscoveredDevice(address="CC", name=None, rssi=None)


class FakeScanner:
    def __init__(self, *rounds):
        self.rounds = list(rounds)

    async def scan(self, timeout=10.0):
        return self.rounds.pop(0)


class FakeTransport:
    """Each instance is one device's link; ``fail`` makes connect raise."""

    instances: list[FakeTransport] = []

    def __init__(self, *, fail=False):
        self.fail = fail
        self.address = None
        self.on_disconnect = None
        self.connected = False
        FakeTransport.instances.append(self)

    async def connect(self, address, *, on_disconnect=None):
        if self.fail:
            raise ConnectionError("simulated: device not found")
        self.address, self.on_disconnect, self.connected = address, on_disconnect, True

    async def disconnect(self):
        self.connected = False

    async def read(self, uuid):
        return b"\x01"


@pytest.fixture(autouse=True)
def reset_instances():
    FakeTransport.instances = []


def manager(profile, *scans, transport=FakeTransport):
    return DeviceManager(FakeScanner(*scans), transport, profile)


def test_merge_scan_keeps_devices_with_a_session():
    merged = merge_scan([A, B], [C], with_session={"BB"})
    assert [d.address for d in merged] == ["CC", "BB"]


def test_merge_scan_drops_past_devices_without_a_session():
    assert merge_scan([A, B], [C], with_session=set()) == [C]


def test_merge_scan_prefers_the_fresh_scan_result():
    fresh = DiscoveredDevice(address="AA", name="XIAO-A", rssi=-40)
    assert merge_scan([A], [fresh], with_session={"AA"}) == [fresh]


def test_two_devices_connect_at_once_through_their_own_transports(profile):
    async def scenario():
        m = manager(profile, [A, B])
        await m.scan()
        await asyncio.gather(m.connect("AA"), m.connect("BB"))
        return m

    m = asyncio.run(scenario())
    assert {t.address for t in FakeTransport.instances} == {"AA", "BB"}
    assert m.session("AA").transport is not m.session("BB").transport
    assert all(e.session.state.phase is Phase.CONNECTED for e in m.entries)


def test_connecting_twice_returns_the_same_session(profile):
    async def scenario():
        m = manager(profile, [A])
        await m.scan()
        return await m.connect("AA"), await m.connect("AA")

    first, second = asyncio.run(scenario())
    assert first is second
    assert len(FakeTransport.instances) == 1


def test_failed_first_connection_keeps_no_session(profile):
    async def scenario():
        m = manager(profile, [A], transport=lambda: FakeTransport(fail=True))
        await m.scan()
        with pytest.raises(ConnectionError):
            await m.connect("AA")
        return m

    m = asyncio.run(scenario())
    assert m.session("AA") is None
    assert m.entries[0].session is None


def test_disconnecting_one_device_leaves_the_other_connected(profile):
    async def scenario():
        m = manager(profile, [A, B])
        await m.scan()
        await m.connect("AA")
        await m.connect("BB")
        await m.disconnect("AA")
        return m

    m = asyncio.run(scenario())
    assert m.session("AA") is None
    assert m.session("BB").state.phase is Phase.CONNECTED


def test_rescan_keeps_a_connected_device_that_stopped_advertising(profile):
    async def scenario():
        m = manager(profile, [A, B], [B])
        await m.scan()
        await m.connect("AA")
        return await m.scan()

    entries = asyncio.run(scenario())
    assert [e.address for e in entries] == ["BB", "AA"]
    assert entries[1].session is not None


def test_listeners_hear_each_device_separately(profile):
    async def scenario():
        m = manager(profile, [A, B])
        heard = []
        m.subscribe(lambda address, state: heard.append((address, state.phase)))
        await m.scan()
        await m.connect("AA")
        await m.connect("BB")
        return heard

    heard = asyncio.run(scenario())
    assert ("AA", Phase.CONNECTED) in heard
    assert ("BB", Phase.CONNECTED) in heard


def test_link_loss_on_one_device_does_not_touch_the_other(profile):
    async def scenario():
        m = manager(profile, [A, B])
        await m.scan()
        await m.connect("AA")
        await m.connect("BB")
        a = next(t for t in FakeTransport.instances if t.address == "AA")
        a.on_disconnect()
        for _ in range(3):
            await asyncio.sleep(0)
        phases = (m.session("AA").state.phase, m.session("BB").state.phase)
        await m.shutdown()
        return phases

    assert asyncio.run(scenario()) == (Phase.RECONNECTING, Phase.CONNECTED)


def test_shutdown_drops_every_link(profile):
    async def scenario():
        m = manager(profile, [A, B])
        await m.scan()
        await m.connect("AA")
        await m.connect("BB")
        await m.shutdown()
        return m

    m = asyncio.run(scenario())
    assert not any(t.connected for t in FakeTransport.instances)
    assert m.session("AA") is None
