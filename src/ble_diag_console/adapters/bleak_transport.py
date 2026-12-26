"""bleak implementations of :class:`~ble_diag_console.application.ports.BleScannerPort`
and :class:`~ble_diag_console.application.ports.BleTransportPort`.

This is the only module in the codebase allowed to import ``bleak`` — see
``scripts/check_architecture.py``.
"""

from bleak import BleakClient, BleakScanner

from ..application.ports import (
    DisconnectCallback,
    DiscoveredCharacteristic,
    DiscoveredDevice,
    DiscoveredService,
    NotifyCallback,
)
from ..domain.errors import BleDiagError
from ..domain.uuids import normalize_uuid


class BleConnectionError(BleDiagError):
    """Raised when a transport operation is attempted without a live connection,
    or a connection attempt itself fails."""


class BleakDeviceScanner:
    """Scans for advertising devices; independent of any connection."""

    async def scan(self, timeout: float = 10.0) -> list[DiscoveredDevice]:
        found = await BleakScanner.discover(timeout=timeout, return_adv=True)
        return [
            DiscoveredDevice(address=device.address, name=device.name, rssi=adv.rssi)
            for device, adv in found.values()
        ]


class BleakTransport:
    """One instance manages a single device connection; build one per device.

    Not thread-safe; use from a single asyncio task/loop, matching bleak itself.
    """

    def __init__(self) -> None:
        self._client: BleakClient | None = None
        self._subscribed: set[str] = set()

    async def connect(
        self, address: str, *, on_disconnect: DisconnectCallback | None = None
    ) -> None:
        def handle_disconnect(client: BleakClient) -> None:
            if self._client is client:
                self._client = None
                self._subscribed.clear()
            if on_disconnect is not None:
                on_disconnect()

        client = BleakClient(address, disconnected_callback=handle_disconnect)
        try:
            await client.connect()
        except Exception as exc:
            raise BleConnectionError(f"could not connect to {address}: {exc}") from exc
        self._client = client

    async def disconnect(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None
            self._subscribed.clear()

    async def is_connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    async def discover(self) -> list[DiscoveredService]:
        client = self._require_client()
        return [
            DiscoveredService(
                uuid=normalize_uuid(service.uuid),
                characteristics=tuple(
                    DiscoveredCharacteristic(
                        uuid=normalize_uuid(characteristic.uuid),
                        properties=frozenset(characteristic.properties),
                    )
                    for characteristic in service.characteristics
                ),
            )
            for service in client.services
        ]

    async def read(self, uuid: str) -> bytes:
        data = await self._require_client().read_gatt_char(uuid)
        return bytes(data)

    async def write(self, uuid: str, data: bytes, *, response: bool = True) -> None:
        await self._require_client().write_gatt_char(uuid, data, response=response)

    async def subscribe(self, uuid: str, callback: NotifyCallback) -> None:
        client = self._require_client()

        def handler(_sender: object, data: bytearray) -> None:
            callback(bytes(data))

        await client.start_notify(uuid, handler)
        self._subscribed.add(uuid)

    async def unsubscribe(self, uuid: str) -> None:
        client = self._require_client()
        if uuid in self._subscribed:
            await client.stop_notify(uuid)
            self._subscribed.discard(uuid)

    def _require_client(self) -> BleakClient:
        if self._client is None:
            raise BleConnectionError("not connected")
        return self._client
