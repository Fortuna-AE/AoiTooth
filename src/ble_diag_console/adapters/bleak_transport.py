"""bleak implementations of :class:`~ble_diag_console.application.ports.BleScannerPort`
and :class:`~ble_diag_console.application.ports.BleTransportPort`.

This is the only module in the codebase allowed to import ``bleak`` — see
``scripts/check_architecture.py``.
"""

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.exc import BleakGATTProtocolError

from ..application.ports import (
    AdvertisementCallback,
    DisconnectCallback,
    DiscoveredCharacteristic,
    DiscoveredDevice,
    DiscoveredService,
    NotifyCallback,
)
from ..domain.errors import AttError, BleDiagError
from ..domain.uuids import normalize_uuid


class BleConnectionError(BleDiagError):
    """Raised when a transport operation is attempted without a live connection,
    or a connection attempt itself fails."""


class BleakDeviceScanner:
    """Scans continuously for advertising devices; independent of any connection."""

    def __init__(self) -> None:
        self._scanner: BleakScanner | None = None

    async def start(self, on_advertisement: AdvertisementCallback) -> None:
        if self._scanner is not None:
            return

        def detected(device: BLEDevice, adv: AdvertisementData) -> None:
            on_advertisement(_to_discovered(device, adv))

        self._scanner = BleakScanner(detection_callback=detected)
        await self._scanner.start()

    async def stop(self) -> None:
        if self._scanner is not None:
            scanner, self._scanner = self._scanner, None
            await scanner.stop()


def _to_discovered(device: BLEDevice, adv: AdvertisementData) -> DiscoveredDevice:
    return DiscoveredDevice(
        address=device.address,
        name=adv.local_name or device.name,
        rssi=adv.rssi,
        connectable=_connectable(adv),
        tx_power=adv.tx_power,
        service_uuids=tuple(normalize_uuid(u) for u in adv.service_uuids),
        manufacturer_data=tuple(sorted((k, bytes(v)) for k, v in adv.manufacturer_data.items())),
        service_data=tuple(
            sorted((normalize_uuid(k), bytes(v)) for k, v in adv.service_data.items())
        ),
    )


def _connectable(adv: AdvertisementData) -> bool | None:
    # bleak exposes connectability only through backend data; CoreBluetooth reports it
    # as kCBAdvDataIsConnectable. Other backends leave it unknown.
    try:
        value = adv.platform_data[1].get("kCBAdvDataIsConnectable")
    except AttributeError, IndexError, KeyError, TypeError:
        return None
    return None if value is None else bool(value)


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
        client = self._require_client()
        try:
            data = await client.read_gatt_char(uuid)
        except BleakGATTProtocolError as exc:
            raise AttError(int(exc.code)) from exc
        return bytes(data)

    async def write(self, uuid: str, data: bytes, *, response: bool = True) -> None:
        client = self._require_client()
        try:
            await client.write_gatt_char(uuid, data, response=response)
        except BleakGATTProtocolError as exc:
            raise AttError(int(exc.code)) from exc

    async def subscribe(self, uuid: str, callback: NotifyCallback) -> None:
        client = self._require_client()

        def handler(_sender: object, data: bytearray) -> None:
            callback(bytes(data))

        try:
            await client.start_notify(uuid, handler)
        except BleakGATTProtocolError as exc:
            raise AttError(int(exc.code)) from exc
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
