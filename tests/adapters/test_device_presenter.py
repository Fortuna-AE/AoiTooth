import asyncio

from ble_diag_console.adapters.presenters.device_presenter import DevicePresenter
from ble_diag_console.application.device import DeviceSession
from ble_diag_console.application.ports import DiscoveredDevice


class FakeTransport:
    def __init__(self) -> None:
        self.connected_to: str | None = None
        self._connected = False

    async def scan(self, timeout=10.0):
        return [
            DiscoveredDevice(address="AA:BB", name="XIAO-BLE-1234"),
            DiscoveredDevice(address="CC:DD", name=None),
        ]

    async def connect(self, address):
        self.connected_to = address
        self._connected = True

    async def disconnect(self):
        self._connected = False

    async def is_connected(self):
        return self._connected


def test_scan_labels_devices_by_name_falling_back_to_address():
    presenter = DevicePresenter(DeviceSession(FakeTransport()))

    devices = asyncio.run(presenter.scan())

    assert devices[0].label == "XIAO-BLE-1234"
    assert devices[1].label == "CC:DD"  # no advertised name: fall back to address


def test_connect_and_disconnect_delegate_to_session():
    transport = FakeTransport()
    presenter = DevicePresenter(DeviceSession(transport))

    async def scenario():
        assert not await presenter.is_connected()
        await presenter.connect("AA:BB")
        assert transport.connected_to == "AA:BB"
        assert await presenter.is_connected()
        await presenter.disconnect()
        assert not await presenter.is_connected()

    asyncio.run(scenario())
