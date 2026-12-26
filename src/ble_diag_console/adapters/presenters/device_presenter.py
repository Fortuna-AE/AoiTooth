"""Device list ViewModel: one row per device, with its session state (REQ-CON-003).

Qt-independent. Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

from collections.abc import Callable
from dataclasses import dataclass

from ...application.devices import DEFAULT_SCAN_TIMEOUT, DeviceEntry, DeviceManager
from ...domain.session import MAX_RETRY, Phase, SessionState


@dataclass(frozen=True)
class DeviceViewModel:
    address: str
    label: str
    rssi: str  # "-60 dBm", or "" when unknown
    status: str  # REQ-CON-003
    security: str  # encryption state while connected, else ""
    connected: bool  # a session is up and usable
    has_session: bool  # connected, reconnecting or given up (REQ-SCN-002)
    reconnecting: bool = False
    lost: bool = False  # auto-reconnect gave up (REQ-CON-021)


def status_text(state: SessionState | None) -> str:
    if state is None or state.phase is Phase.IDLE:
        return "未接続"
    match state.phase:
        case Phase.CONNECTING:
            return "接続処理中"
        case Phase.CONNECTED:
            return "接続中"
        case Phase.RECONNECTING:
            return f"再接続中（{min(state.attempts + 1, MAX_RETRY)}/{MAX_RETRY}）"
        case Phase.LOST:
            return "再接続できませんでした"
    return ""


def security_text(state: SessionState | None) -> str:
    if state is None or state.phase is not Phase.CONNECTED:
        return ""
    return "🔒 暗号化: 確立" if state.secure else "🔓 暗号化: 未確立（読み取りのみ）"


def describe(entry: DeviceEntry) -> DeviceViewModel:
    device = entry.device
    state = entry.session.state if entry.session is not None else None
    return DeviceViewModel(
        address=device.address,
        label=device.name or device.address,
        rssi=f"{device.rssi} dBm" if device.rssi is not None else "",
        status=status_text(state),
        security=security_text(state),
        connected=state is not None and state.phase is Phase.CONNECTED,
        has_session=state is not None and state.phase is not Phase.IDLE,
        reconnecting=state is not None and state.phase is Phase.RECONNECTING,
        lost=state is not None and state.phase is Phase.LOST,
    )


class DevicePresenter:
    """Formats :class:`DeviceManager` output; GUI and CLI both bind to this."""

    def __init__(self, manager: DeviceManager) -> None:
        self._manager = manager

    def subscribe(self, listener: Callable[[DeviceViewModel], None]) -> None:
        """Call ``listener`` with the device's row whenever its session changes."""
        self._manager.subscribe(lambda address, _state: self._emit(listener, address))

    def devices(self) -> list[DeviceViewModel]:
        return [describe(entry) for entry in self._manager.entries]

    def device(self, address: str) -> DeviceViewModel | None:
        return next((d for d in self.devices() if d.address == address), None)

    async def scan(self, timeout: float = DEFAULT_SCAN_TIMEOUT) -> list[DeviceViewModel]:
        await self._manager.scan(timeout=timeout)
        return self.devices()

    async def connect(self, address: str) -> None:
        await self._manager.connect(address)

    async def disconnect(self, address: str) -> None:
        await self._manager.disconnect(address)

    async def reconnect(self, address: str) -> None:
        """REQ-CON-021: 「再接続」 after giving up."""
        session = self._manager.session(address)
        if session is not None:
            await session.reconnect()

    async def shutdown(self) -> None:
        await self._manager.shutdown()

    def _emit(self, listener: Callable[[DeviceViewModel], None], address: str) -> None:
        row = self.device(address)
        if row is not None:
            listener(row)
