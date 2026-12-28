"""Abstract ports the use cases depend on. Concrete implementations live in ``adapters``.

Scanning (``BleScannerPort``) is separate from connections. ``BleTransportPort`` is
shaped around one connection: an instance is created per device session, so several
devices are connected through several transports.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ..domain.profile import Profile


class ProfileRepositoryPort(Protocol):
    """Supplies parsed GATT profiles by name."""

    def get(self, name: str) -> Profile: ...

    def available(self) -> list[str]: ...


@dataclass(frozen=True)
class DiscoveredDevice:
    """One device as its latest advertisement describes it, before any connection.

    Fields the advertisement did not carry are ``None`` or empty (REQ-SCN-005).
    """

    address: str
    name: str | None = None
    rssi: int | None = None
    connectable: bool | None = None
    tx_power: int | None = None
    service_uuids: tuple[str, ...] = ()
    manufacturer_data: tuple[tuple[int, bytes], ...] = ()  # (company ID, payload)
    service_data: tuple[tuple[str, bytes], ...] = ()  # (service UUID, payload)


@dataclass(frozen=True)
class DiscoveredCharacteristic:
    """A characteristic as actually reported by a connected device.

    ``properties`` holds the transport's own property strings (e.g. bleak's
    ``"write-without-response"``), not :class:`~ble_diag_console.domain.profile.Property`
    — this describes what the hardware advertises, to be compared against the
    profile, not a value already mapped onto it.
    """

    uuid: str
    properties: frozenset[str]


@dataclass(frozen=True)
class DiscoveredService:
    """A service as actually reported by a connected device."""

    uuid: str
    characteristics: tuple[DiscoveredCharacteristic, ...]


NotifyCallback = Callable[[bytes], None]
DisconnectCallback = Callable[[], None]


AdvertisementCallback = Callable[[DiscoveredDevice], None]


class NotifyPreferencesPort(Protocol):
    """Remembers the Notify ON/OFF a user chose on a row, per profile, across app
    runs (REQ-DIA-033). ``key`` is the characteristic name, or its UUID for one the
    profile does not declare."""

    def get(self, profile: str, key: str) -> bool | None:
        """The remembered choice, or None if the user never toggled this row."""
        ...

    def set(self, profile: str, key: str, on: bool) -> None: ...


class BleScannerPort(Protocol):
    """Receives advertisements continuously (REQ-SCN-006). Needs no connection and
    can run while devices are connected."""

    async def start(self, on_advertisement: AdvertisementCallback) -> None:
        """Start scanning; ``on_advertisement`` is called for every advertisement
        received, from the event loop."""
        ...

    async def stop(self) -> None: ...


class BleTransportPort(Protocol):
    """Async BLE transport for one device session.

    Every method acts on the device passed to ``connect``. Implementations are not
    reused across devices — build a new instance per device.
    """

    async def connect(
        self, address: str, *, on_disconnect: DisconnectCallback | None = None
    ) -> None:
        """Connect to ``address``. ``on_disconnect`` is called once when the link drops
        for any reason, including :meth:`disconnect`; callers tell the cases apart.
        It may be called from outside the event loop's task, so keep it short."""
        ...

    async def disconnect(self) -> None: ...

    async def is_connected(self) -> bool: ...

    async def discover(self) -> list[DiscoveredService]:
        """Return the GATT services/characteristics the connected device actually
        exposes, for comparison against the loaded :class:`Profile`."""
        ...

    async def read(self, uuid: str) -> bytes: ...

    async def write(self, uuid: str, data: bytes, *, response: bool = True) -> None: ...

    async def subscribe(self, uuid: str, callback: NotifyCallback) -> None: ...

    async def unsubscribe(self, uuid: str) -> None: ...
