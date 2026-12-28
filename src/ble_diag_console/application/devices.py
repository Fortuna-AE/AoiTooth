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
from ..domain.session import MAX_RETRY, OtaPhase, Phase, SessionState
from .ble_log import BleLog, Describe, LoggingTransport, hex_text
from .connection import ConnectionSession
from .notify_hub import NotifyHub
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
        log: BleLog | None = None,
        describe: Describe = lambda _uuid, _raw: None,
    ) -> None:
        self._scanner = scanner
        self.recorder = recorder or Recorder()
        self.log = log or BleLog()
        self._describe = describe
        self._states: dict[str, SessionState] = {}  # last state seen, for the log
        self._hubs: dict[str, NotifyHub] = {}
        self._adv_waiters: dict[str, asyncio.Event] = {}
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

    def transport(self, address: str) -> BleTransportPort:
        """A handle on the device's link for one part of the app (the table, OTA):
        its Notify subscriptions are shared with the others' (see NotifyHub)."""
        hub = self._hubs.get(address)
        if hub is None or address not in self._sessions:
            raise LookupError(f"no session for {address}")
        return hub.view()

    async def wait_advertisement(self, address: str, timeout: float) -> bool:
        """REQ-OTA-006: wait for the next advertisement of ``address``."""
        event = self._adv_waiters.setdefault(address, asyncio.Event())
        event.clear()
        try:
            await asyncio.wait_for(event.wait(), timeout)
        except TimeoutError:
            return False
        finally:
            self._adv_waiters.pop(address, None)
        return True

    def rssi_history(self, address: str) -> tuple[int, ...]:
        """Recent RSSI samples of ``address``, oldest first."""
        return tuple(self._rssi.get(address, ()))

    async def scan(self, timeout: float = DEFAULT_SCAN_TIMEOUT) -> list[DeviceEntry]:
        """REQ-SCN-001〜003: one scan round. The devices heard during the round replace
        the list, except that devices with a session stay."""
        if self._round is not None:
            return self.entries  # a round is already running
        self._round = {}
        self.log.info(f"scan({timeout:g} 秒)")
        try:
            if not self._scanner_started:
                await self._scanner.start(self._on_advertisement)
                self._scanner_started = True
            await self._sleep(timeout)
            scanned = list(self._round.values())
        except Exception as exc:
            self.log.error(f"→ スキャンに失敗: {exc}")
            raise
        finally:
            self._round = None
        self.log.info(f"→ {len(scanned)} 台検出", ok=True)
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
        self.log.begin(address)
        self.log.info(f"connect({self._name(address)})", address)
        transport = LoggingTransport(
            self._new_transport(), self.log, address, self._profile, self._describe
        )
        hub = NotifyHub(self.recorder.wrap(address, transport))
        self._hubs[address] = hub
        session = self._new_session(
            hub,
            self._profile,
            address,
            on_change=lambda state: self._notify(address, state),
        )
        self._sessions[address] = session
        try:
            await session.connect()
        except Exception:
            self._sessions.pop(address, None)
            self._hubs.pop(address, None)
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
        waiter = self._adv_waiters.get(device.address)
        if waiter is not None:
            waiter.set()
        if self._round is not None:
            self._round[device.address] = device
        index = next((i for i, d in enumerate(self._devices) if d.address == device.address), None)
        if index is not None:
            self._devices[index] = device
        elif self._round is None:
            return  # not listed; wait for the next scan round
        if device.rssi is not None:
            self._rssi.setdefault(device.address, deque(maxlen=RSSI_HISTORY)).append(device.rssi)
        self.log.debug(_advertisement_text(device))  # REQ-LOG-003
        for listener in self._adv_listeners:
            listener(device.address)

    def _notify(self, address: str, state: SessionState) -> None:
        if state.phase is Phase.IDLE and address in self._sessions:
            # A failed first connection or a disconnect ends the session.
            self._sessions.pop(address, None)
            self._hubs.pop(address, None)
        self.recorder.on_state(address, state)
        self._log_state(address, self._states.get(address), state)
        if state.phase is Phase.IDLE:
            self._states.pop(address, None)
        else:
            self._states[address] = state
        for listener in self._listeners:
            listener(address, state)

    def _log_state(self, address: str, before: SessionState | None, state: SessionState) -> None:
        """REQ-LOG-001: the session's course, as the user would describe it."""
        was = before.phase if before else Phase.IDLE
        log, phase = self.log, state.phase
        secure = "確立" if state.secure else "未確立（読み取りのみ）"
        if state.ota is OtaPhase.REBOOTING and (
            before is None or before.ota is not OtaPhase.REBOOTING
        ):
            log.info("→ OTA が完了したため、デバイスが再起動します（切断）", address)
            return
        if before is not None and before.ota is OtaPhase.REBOOTING and phase is Phase.LOST:
            return  # OtaFlow says why (REQ-OTA-008)
        if phase is Phase.CONNECTED and was is not Phase.CONNECTED:
            verb = "再接続しました" if was is Phase.RECONNECTING else "接続しました"
            log.info(f"→ {verb}（暗号化: {secure}）", address, ok=True)
        elif phase is Phase.CONNECTED and before is not None and state.secure != before.secure:
            log.info(f"→ 暗号化: {secure}", address, ok=state.secure)
        elif phase is Phase.IDLE and was is Phase.CONNECTING:
            log.error(f"→ {self._name(address)} に接続できませんでした", address)
        elif phase is Phase.IDLE and was is not Phase.IDLE:
            log.info("切断しました（ユーザー操作）", address)
        elif phase is Phase.RECONNECTING:
            if was is Phase.CONNECTED:
                log.warn("→ 切断（デバイス側またはリンクの切断）", address)
            if was is not Phase.RECONNECTING or before is None or before.attempts != state.attempts:
                log.info(f"自動再接続 {min(state.attempts + 1, MAX_RETRY)}/{MAX_RETRY}", address)
        elif phase is Phase.LOST and was is not Phase.LOST:
            log.error(f"→ {MAX_RETRY} 回試しましたが再接続できませんでした", address)

    def _name(self, address: str) -> str:
        device = next((d for d in self._devices if d.address == address), None)
        return device.name if device and device.name else address


def _advertisement_text(device: DiscoveredDevice) -> str:
    parts = [f"adv {device.name or device.address}"]
    if device.rssi is not None:
        parts.append(f"rssi={device.rssi} dBm")
    if device.tx_power is not None:
        parts.append(f"tx={device.tx_power} dBm")
    for cid, data in device.manufacturer_data:
        parts.append(f"mfr=0x{cid:04X}: {hex_text(data)}")
    return " ".join(parts)
