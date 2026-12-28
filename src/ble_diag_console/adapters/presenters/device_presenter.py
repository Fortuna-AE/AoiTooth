"""Device list ViewModel: one row per device, with its session state (REQ-CON-003).

Qt-independent. Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from ...application.devices import DEFAULT_SCAN_TIMEOUT, DeviceEntry, DeviceManager
from ...application.ports import DiscoveredDevice
from ...domain.session import MAX_RETRY, OtaPhase, Phase, SessionState

NOT_ADVERTISED = "—"
# macOS hides MAC addresses; CoreBluetooth hands out a UUID per peripheral instead.
_UUID_ADDRESS = re.compile(
    r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$"
)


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
    read_only: bool = False  # connected without encryption (REQ-CON-011)
    ota_active: bool = False  # transferring, or waiting for the reboot (REQ-OTA-010)


def status_text(state: SessionState | None) -> str:
    if state is None or state.phase is Phase.IDLE:
        return "未接続"
    match state.phase:
        case Phase.CONNECTING:
            return "接続処理中"
        case Phase.CONNECTED:
            return "接続中"
        case Phase.RECONNECTING if state.ota is OtaPhase.REBOOTING:
            return "OTA 後の再起動を待機中"
        case Phase.RECONNECTING:
            return f"再接続中（{min(state.attempts + 1, MAX_RETRY)}/{MAX_RETRY}）"
        case Phase.LOST:
            return "再接続できませんでした"
    return ""


def security_text(state: SessionState | None) -> str:
    if state is None or state.phase is not Phase.CONNECTED:
        return ""
    return "🔒 暗号化: 確立" if state.secure else "🔓 暗号化: 未確立（読み取りのみ）"


@dataclass(frozen=True)
class AdvertisementViewModel:
    """REQ-SCN-005: what an unconnected device tells by advertising."""

    label: str
    address: str
    address_note: str  # explains a macOS UUID address, else ""
    rssi: str
    rssi_history: tuple[int, ...]
    connectable: str
    tx_power: str
    service_uuids: tuple[str, ...]
    firmware: str  # REQ-SCN-007, pending the Manufacturer data format
    manufacturer_data: tuple[str, ...]  # "0x02E5: 01 00 09 00 00"
    service_data: tuple[str, ...]


def _hex(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data) or "(空)"


def describe_advertisement(
    device: DiscoveredDevice, rssi_history: tuple[int, ...] = ()
) -> AdvertisementViewModel:
    connectable = {True: "可", False: "不可", None: "不明"}[device.connectable]
    return AdvertisementViewModel(
        label=device.name or device.address,
        address=device.address,
        address_note=(
            "macOS では MAC アドレスの代わりに OS が割り当てた UUID を表示する"
            if _UUID_ADDRESS.match(device.address)
            else ""
        ),
        rssi=f"{device.rssi} dBm" if device.rssi is not None else NOT_ADVERTISED,
        rssi_history=rssi_history,
        connectable=connectable,
        tx_power=f"{device.tx_power} dBm" if device.tx_power is not None else NOT_ADVERTISED,
        service_uuids=device.service_uuids,
        firmware=f"{NOT_ADVERTISED}（Manufacturer data の形式が未合意）",
        manufacturer_data=tuple(
            f"0x{cid:04X}: {_hex(data)}" for cid, data in device.manufacturer_data
        ),
        service_data=tuple(f"{uuid}: {_hex(data)}" for uuid, data in device.service_data),
    )


def list_hint(*, scanning: bool, scanned: bool, count: int) -> str:
    """REQ-SCN-004: the text the device list shows instead of, or above, its rows."""
    if scanning:
        return "スキャン中…"
    if count:
        return ""
    if scanned:
        return "デバイスが見つかりません。電源と距離を確認して、もう一度スキャンしてください"
    return "スキャンすると、見つかったデバイスがここに表示されます"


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
        read_only=state is not None and state.read_only,
        ota_active=state is not None and state.ota_active,
    )


class DevicePresenter:
    """Formats :class:`DeviceManager` output; GUI and CLI both bind to this."""

    def __init__(self, manager: DeviceManager) -> None:
        self._manager = manager

    def subscribe(self, listener: Callable[[DeviceViewModel], None]) -> None:
        """Call ``listener`` with the device's row whenever its session changes."""
        self._manager.subscribe(lambda address, _state: self._emit(listener, address))

    def subscribe_advertisements(self, listener: Callable[[DeviceViewModel], None]) -> None:
        """Call ``listener`` with the device's row when its advertisement arrives."""
        self._manager.subscribe_advertisements(lambda address: self._emit(listener, address))

    def devices(self) -> list[DeviceViewModel]:
        return [describe(entry) for entry in self._manager.entries]

    def hint(self) -> str:
        return list_hint(
            scanning=self._manager.scanning,
            scanned=self._manager.scanned,
            count=len(self._manager.entries),
        )

    def advertisement(self, address: str) -> AdvertisementViewModel | None:
        entry = next((e for e in self._manager.entries if e.address == address), None)
        if entry is None:
            return None
        return describe_advertisement(entry.device, self._manager.rssi_history(address))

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

    async def retry_probe(self, address: str) -> bool:
        """REQ-CON-013: read security_probe again from the read-only state."""
        session = self._manager.session(address)
        return session is not None and await session.retry_probe()

    async def shutdown(self) -> None:
        await self._manager.shutdown()

    def _emit(self, listener: Callable[[DeviceViewModel], None], address: str) -> None:
        row = self.device(address)
        if row is not None:
            listener(row)
