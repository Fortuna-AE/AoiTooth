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
    """One device found by a scan, before any connection is made."""

    address: str
    name: str | None = None
    rssi: int | None = None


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


class BleScannerPort(Protocol):
    """Finds advertising devices. Needs no connection and can run while connected."""

    async def scan(self, timeout: float = 10.0) -> list[DiscoveredDevice]: ...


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
