"""Device connection use case: scan, connect, disconnect.

Thin façade over a :class:`~ble_diag_console.application.ports.BleTransportPort`.
There is little logic here beyond delegation, but it keeps presenters/UI from
depending on the transport's concrete shape directly, and gives the connection
lifecycle one seam to fake in tests.
"""

from .ports import BleTransportPort, DiscoveredDevice, DiscoveredService

DEFAULT_SCAN_TIMEOUT = 10.0


class DeviceSession:
    """Owns one :class:`BleTransportPort` instance across its connection lifecycle."""

    def __init__(self, transport: BleTransportPort) -> None:
        self._transport = transport

    async def scan(self, timeout: float = DEFAULT_SCAN_TIMEOUT) -> list[DiscoveredDevice]:
        return await self._transport.scan(timeout=timeout)

    async def connect(self, address: str) -> None:
        await self._transport.connect(address)

    async def disconnect(self) -> None:
        await self._transport.disconnect()

    async def is_connected(self) -> bool:
        return await self._transport.is_connected()

    async def discover(self) -> list[DiscoveredService]:
        """The connected device's actual GATT layout, for comparison against a Profile."""
        return await self._transport.discover()
