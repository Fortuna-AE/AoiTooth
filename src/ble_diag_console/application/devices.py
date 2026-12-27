"""Devices use case: scan, and one connection session per device.

Scanning is independent of any connection; each device the user connects to gets
its own transport and :class:`~ble_diag_console.application.connection.ConnectionSession`,
so several devices can be connected at once (REQ-CON-001). Requirement IDs refer to
``docs/20-requirements/requirements.md``.

The scanner keeps running once started. A scan round (「スキャン」) decides which
devices are listed; advertisements received outside a round only refresh the devices
already listed (REQ-SCN-006), so the list does not grow while the user reads it.
"""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from ..domain.profile import Profile
from ..domain.session import Phase, SessionState
from .connection import ConnectionSession
from .ports import BleScannerPort, BleTransportPort, DiscoveredDevice
from .recording import Recorder

DEFAULT_SCAN_TIMEOUT = 3.0  # length of one scan round, as in the prototype
RSSI_HISTORY = 60  # RSSI samples kept per device for the recent trend (REQ-SCN-005)

TransportFactory = Callable[[], BleTransportPort]
# Called with the device address whenever that device's session changes state.
DeviceListener = Callable[[str, SessionState], None]
# Called with the device address whenever a listed device's advertisement arrives.
AdvertisementListener = Callable[[str], None]
Sleep = Callable[[float], Awaitable[None]]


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
        sleep: Sleep = asyncio.sleep,
        recorder: Recorder | None = None,
    ) -> None:
        self._scanner = scanner
        self.recorder = recorder or Recorder()
        self._new_transport = transport_factory
        self._profile = profile
        self._listeners: list[DeviceListener] = []
        self._adv_listeners: list[AdvertisementListener] = []
        self._new_session = session_factory
        self._sleep = sleep
        self._devices: list[DiscoveredDevice] = []  # listed, in list order, latest data
        self._rssi: dict[str, deque[int]] = {}
        self._sessions: dict[str, ConnectionSession] = {}
        self._round: dict[str, DiscoveredDevice] | None = None  # heard in this round
        self._scanner_started = False
        self.scanned = False  # a scan round has finished at least once

    def subscribe(self, listener: DeviceListener) -> None:
        """Call ``listener(address, state)`` on every state change of every session."""
        self._listeners.append(listener)

    def subscribe_advertisements(self, listener: AdvertisementListener) -> None:
        """Call ``listener(address)`` when a listed device's advertisement arrives."""
        self._adv_listeners.append(listener)

    @property
    def entries(self) -> list[DeviceEntry]:
        return [DeviceEntry(d, self._sessions.get(d.address)) for d in self._devices]

    @property
    def scanning(self) -> bool:
        """A scan round is in progress."""
        return self._round is not None

    def session(self, address: str) -> ConnectionSession | None:
        return self._sessions.get(address)

    def rssi_history(self, address: str) -> tuple[int, ...]:
        """Recent RSSI samples of ``address``, oldest first."""
        return tuple(self._rssi.get(address, ()))

    async def scan(self, timeout: float = DEFAULT_SCAN_TIMEOUT) -> list[DeviceEntry]:
        """REQ-SCN-001〜003: one scan round. The devices heard during the round replace
        the list, except that devices with a session stay."""
        if self._round is not None:
            return self.entries  # a round is already running
        self._round = {}
        try:
            if not self._scanner_started:
                await self._scanner.start(self._on_advertisement)
                self._scanner_started = True
            await self._sleep(timeout)
            scanned = list(self._round.values())
        finally:
            self._round = None
        self._devices = merge_scan(self._devices, scanned, set(self._sessions))
        listed = {d.address for d in self._devices}
        self._rssi = {a: h for a, h in self._rssi.items() if a in listed}
        self.scanned = True
        return self.entries

    async def connect(self, address: str) -> ConnectionSession:
        """REQ-CON-001, REQ-CON-004: start a session for ``address``. Raises the
        transport's error if the first connection fails; no session is kept then."""
        existing = self._sessions.get(address)
        if existing is not None:
            return existing
        self.recorder.begin(address)  # REQ-REC-003: a new connection, a new recording
        session = self._new_session(
            self.recorder.wrap(address, self._new_transport()),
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
        """Stop scanning and drop every link when the app quits, whatever state each
        session is in."""
        if self._scanner_started:
            self._scanner_started = False
            await self._scanner.stop()
        sessions, self._sessions = list(self._sessions.values()), {}
        for session in sessions:
            await session.shutdown()
        await self.recorder.shutdown()

    def _on_advertisement(self, device: DiscoveredDevice) -> None:
        if self._round is not None:
            self._round[device.address] = device
        index = next((i for i, d in enumerate(self._devices) if d.address == device.address), None)
        if index is not None:
            self._devices[index] = device
        elif self._round is None:
            return  # not listed; wait for the next scan round
        if device.rssi is not None:
            self._rssi.setdefault(device.address, deque(maxlen=RSSI_HISTORY)).append(device.rssi)
        for listener in self._adv_listeners:
            listener(device.address)

    def _notify(self, address: str, state: SessionState) -> None:
        if state.phase is Phase.IDLE and address in self._sessions:
            # A failed first connection or a disconnect ends the session.
            self._sessions.pop(address, None)
        self.recorder.on_state(address, state)
        for listener in self._listeners:
            listener(address, state)
