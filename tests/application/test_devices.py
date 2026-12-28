import asyncio

import pytest

from ble_diag_console.application.devices import RSSI_HISTORY, DeviceManager, merge_scan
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
    """Continuous scanner; ``rounds`` lists the advertisements heard during each scan
    round, delivered while the manager waits for the round to end."""

    def __init__(self, *rounds):
        self.rounds = list(rounds)
        self.callback = None
        self.starts = 0
        self.stopped = False

    async def start(self, on_advertisement):
        self.starts += 1
        self.callback = on_advertisement

    async def stop(self):
        self.stopped = True

    async def during_round(self, _timeout):
        for adv in self.rounds.pop(0):
            self.callback(adv)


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
    scanner = FakeScanner(*scans)
    m = DeviceManager(scanner, transport, profile, sleep=scanner.during_round)
    m.fake_scanner = scanner
    return m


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


def test_scan_round_lists_what_was_heard_once_each(profile):
    async def scenario():
        louder = DiscoveredDevice(address="AA", name="XIAO-A", rssi=-45)
        m = manager(profile, [A, B, louder])
        return await m.scan(), m

    entries, m = asyncio.run(scenario())
    assert [e.address for e in entries] == ["AA", "BB"]
    assert entries[0].device.rssi == -45  # the latest advertisement wins
    assert m.scanned and not m.scanning


def test_scanner_starts_once_and_keeps_running(profile):
    async def scenario():
        m = manager(profile, [A], [A])
        await m.scan()
        await m.scan()
        return m.fake_scanner

    scanner = asyncio.run(scenario())
    assert scanner.starts == 1
    assert not scanner.stopped


def test_advertisements_between_rounds_refresh_listed_devices_only(profile):
    async def scenario():
        m = manager(profile, [A])
        heard = []
        m.subscribe_advertisements(heard.append)
        await m.scan()
        m.fake_scanner.callback(DiscoveredDevice(address="AA", name="XIAO-A", rssi=-70))
        m.fake_scanner.callback(B)  # not listed: must wait for the next round
        return m, heard

    m, heard = asyncio.run(scenario())
    assert [e.address for e in m.entries] == ["AA"]
    assert m.entries[0].device.rssi == -70
    assert m.rssi_history("AA") == (-50, -70)
    assert heard[-1] == "AA" and "BB" not in heard[1:]


def test_rssi_history_is_capped(profile):
    async def scenario():
        m = manager(profile, [A])
        await m.scan()
        for i in range(RSSI_HISTORY + 5):
            m.fake_scanner.callback(DiscoveredDevice(address="AA", rssi=-i))
        return m

    history = asyncio.run(scenario()).rssi_history("AA")
    assert len(history) == RSSI_HISTORY
    assert history[-1] == -(RSSI_HISTORY + 4)


def test_shutdown_stops_the_scanner(profile):
    async def scenario():
        m = manager(profile, [A])
        await m.scan()
        await m.shutdown()
        return m.fake_scanner

    assert asyncio.run(scenario()).stopped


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


def test_wait_advertisement_hears_the_device_or_times_out(profile):  # REQ-OTA-006
    m = manager(profile, [A])

    async def scenario():
        await m.scan()
        waiting = asyncio.ensure_future(m.wait_advertisement("AA", 1.0))
        await asyncio.sleep(0)
        m.fake_scanner.callback(A)
        found = await waiting
        missed = await m.wait_advertisement("AA", 0.01)
        return found, missed

    assert asyncio.run(scenario()) == (True, False)
