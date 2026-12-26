"""Devices use case: scan, and one connection session per device.

Scanning is independent of any connection; each device the user connects to gets
its own transport and :class:`~ble_diag_console.application.connection.ConnectionSession`,
so several devices can be connected at once (REQ-CON-001). Requirement IDs refer to
``docs/20-requirements/requirements.md``.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ..domain.profile import Profile
from ..domain.session import Phase, SessionState
from .connection import ConnectionSession
from .ports import BleScannerPort, BleTransportPort, DiscoveredDevice

DEFAULT_SCAN_TIMEOUT = 10.0

TransportFactory = Callable[[], BleTransportPort]
# Called with the device address whenever that device's session changes state.
DeviceListener = Callable[[str, SessionState], None]


@dataclass(frozen=True)
class DeviceEntry:
    """One row of the device list: what the last scan saw, and the session if any."""

    device: DiscoveredDevice
    session: ConnectionSession | None = None

    @property
    def address(self) -> str:
        return self.device.address


def merge_scan(
    previous: Sequence[DiscoveredDevice],
    scanned: Sequence[DiscoveredDevice],
    with_session: set[str],
) -> list[DiscoveredDevice]:
    """REQ-SCN-002, REQ-SCN-003: a new scan replaces the list, except that devices with
    a session stay even if this scan missed them (they usually stop advertising once
    connected). Order: this scan's order, then the kept ones in their previous order."""
    seen = {d.address for d in scanned}
    kept = [d for d in previous if d.address in with_session and d.address not in seen]
    return [*scanned, *kept]


class DeviceManager:
    def __init__(
        self,
        scanner: BleScannerPort,
        transport_factory: TransportFactory,
        profile: Profile,
        *,
        session_factory: Callable[..., ConnectionSession] = ConnectionSession,
    ) -> None:
        self._scanner = scanner
        self._new_transport = transport_factory
        self._profile = profile
        self._listeners: list[DeviceListener] = []
        self._new_session = session_factory
        self._devices: list[DiscoveredDevice] = []
        self._sessions: dict[str, ConnectionSession] = {}

    def subscribe(self, listener: DeviceListener) -> None:
        """Call ``listener(address, state)`` on every state change of every session."""
        self._listeners.append(listener)

    @property
    def entries(self) -> list[DeviceEntry]:
        return [DeviceEntry(d, self._sessions.get(d.address)) for d in self._devices]

    def session(self, address: str) -> ConnectionSession | None:
        return self._sessions.get(address)

    async def scan(self, timeout: float = DEFAULT_SCAN_TIMEOUT) -> list[DeviceEntry]:
        scanned = await self._scanner.scan(timeout=timeout)
        self._devices = merge_scan(self._devices, scanned, set(self._sessions))
        return self.entries

    async def connect(self, address: str) -> ConnectionSession:
        """REQ-CON-001, REQ-CON-004: start a session for ``address``. Raises the
        transport's error if the first connection fails; no session is kept then."""
        existing = self._sessions.get(address)
        if existing is not None:
            return existing
        session = self._new_session(
            self._new_transport(),
            self._profile,
            address,
            on_change=lambda state: self._notify(address, state),
        )
        self._sessions[address] = session
        try:
            await session.connect()
        except Exception:
            self._sessions.pop(address, None)
            raise
        return session

    async def disconnect(self, address: str) -> None:
        """REQ-CON-024: 「切断」 / 「閉じる」. Refused while OTA runs (the session raises)."""
        session = self._sessions.get(address)
        if session is None:
            return
        await session.disconnect()
        self._sessions.pop(address, None)

    async def shutdown(self) -> None:
        """Drop every link when the app quits, whatever state each session is in."""
        sessions, self._sessions = list(self._sessions.values()), {}
        for session in sessions:
            await session.shutdown()

    def _notify(self, address: str, state: SessionState) -> None:
        if state.phase is Phase.IDLE and address in self._sessions:
            # A failed first connection or a disconnect ends the session.
            self._sessions.pop(address, None)
        for listener in self._listeners:
            listener(address, state)
