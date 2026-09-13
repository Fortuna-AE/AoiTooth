import asyncio

from ble_diag_console.application.device import DeviceSession
from ble_diag_console.application.ports import DiscoveredDevice, DiscoveredService


class FakeTransport:
    def __init__(self) -> None:
        self.scan_calls: list[float] = []
        self.connected_to: str | None = None
        self._connected = False

    async def scan(self, timeout=10.0):
        self.scan_calls.append(timeout)
        return [DiscoveredDevice(address="AA:BB", name="XIAO-BLE-1234")]

    async def connect(self, address):
        self.connected_to = address
        self._connected = True

    async def disconnect(self):
        self._connected = False

    async def is_connected(self):
        return self._connected

    async def discover(self):
        return [DiscoveredService(uuid="1234", characteristics=())]


def test_scan_delegates_to_transport():
    transport = FakeTransport()
    session = DeviceSession(transport)

    devices = asyncio.run(session.scan(timeout=5.0))

    assert transport.scan_calls == [5.0]
    assert devices == [DiscoveredDevice(address="AA:BB", name="XIAO-BLE-1234")]


def test_connect_and_disconnect_lifecycle():
    transport = FakeTransport()
    session = DeviceSession(transport)

    async def scenario():
        assert not await session.is_connected()
        await session.connect("AA:BB")
        assert transport.connected_to == "AA:BB"
        assert await session.is_connected()
        await session.disconnect()
        assert not await session.is_connected()

    asyncio.run(scenario())


def test_discover_delegates_to_transport():
    transport = FakeTransport()
    session = DeviceSession(transport)

    services = asyncio.run(session.discover())

    assert len(services) == 1
    assert services[0].uuid == "1234"
