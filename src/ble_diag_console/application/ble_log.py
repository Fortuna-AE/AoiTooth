"""BLE log use case: what the app did over BLE and how the device answered, per
device (REQ-LOG-001〜008).

Lines are produced where the operations happen — :class:`LoggingTransport` wraps a
device's transport, as :class:`~ble_diag_console.application.recording.RecordingTransport`
does, so a Read, Write or Notify started by any part of the app is logged. Session
state changes and scanning are logged by
:class:`~ble_diag_console.application.devices.DeviceManager`. Decoding a value is an
adapter's job, so it comes in as a :data:`Describe` function. Requirement IDs refer
to ``docs/20-requirements/requirements.md``.
"""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum

from ..domain.errors import UnknownCharacteristicError
from ..domain.profile import AccessRequirement, Profile
from ..domain.uuids import normalize_uuid
from .ports import BleTransportPort, DisconnectCallback, DiscoveredService, NotifyCallback

COMMON = ""  # the scan and anything not tied to one device (「スキャン・共通」)
MAX_LINES = 3000  # REQ-LOG-008, kept per device and for COMMON
# Written once per chunk during OTA; their progress is logged by OtaSession instead.
QUIET_WRITES = frozenset({"ota_data"})

# (characteristic UUID, raw bytes) → the decoded value as text, or None if unknown.
Describe = Callable[[str, bytes], str | None]


class Level(IntEnum):
    """Lower is more severe, so ``entry.level <= shown`` filters (REQ-LOG-002)."""

    ERROR = 0
    WARN = 1
    INFO = 2
    DEBUG = 3


@dataclass(frozen=True)
class LogEntry:
    seq: int  # increases with every line, across devices
    at: datetime
    level: Level
    text: str
    device: str = COMMON  # address, or COMMON
    connected_at: datetime | None = None  # start of the device's connection, if any
    ok: bool = False  # a success worth showing as such (「→ 接続しました」)

    @property
    def since(self) -> float | None:
        """Seconds since the connection began (REQ-LOG-005), or None outside one."""
        if self.connected_at is None:
            return None
        return (self.at - self.connected_at).total_seconds()


LogListener = Callable[[LogEntry], None]


def hex_text(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data) or "(空)"


class BleLog:
    def __init__(
        self,
        *,
        wall_clock: Callable[[], datetime] = datetime.now,
        max_lines: int = MAX_LINES,
    ) -> None:
        self._wall_clock = wall_clock
        self._max_lines = max_lines
        self._lines: dict[str, deque[LogEntry]] = {}
        self._connected_at: dict[str, datetime] = {}
        self._listeners: list[LogListener] = []
        self._seq = 0

    def subscribe(self, listener: LogListener) -> None:
        self._listeners.append(listener)

    def begin(self, device: str) -> None:
        """A new connection of ``device``: its lines count time from now."""
        self._connected_at[device] = self._wall_clock()

    def add(self, level: Level, text: str, device: str = COMMON, *, ok: bool = False) -> None:
        self._seq += 1
        entry = LogEntry(
            seq=self._seq,
            at=self._wall_clock(),
            level=level,
            text=text,
            device=device,
            connected_at=self._connected_at.get(device) if device != COMMON else None,
            ok=ok,
        )
        self._lines.setdefault(device, deque(maxlen=self._max_lines)).append(entry)
        for listener in self._listeners:
            listener(entry)

    def error(self, text: str, device: str = COMMON) -> None:
        self.add(Level.ERROR, text, device)

    def warn(self, text: str, device: str = COMMON) -> None:
        self.add(Level.WARN, text, device)

    def info(self, text: str, device: str = COMMON, *, ok: bool = False) -> None:
        self.add(Level.INFO, text, device, ok=ok)

    def debug(self, text: str, device: str = COMMON) -> None:
        self.add(Level.DEBUG, text, device)

    def entries(self, device: str) -> list[LogEntry]:
        return list(self._lines.get(device, ()))

    def devices(self) -> list[str]:
        """Devices that have lines, in the order they first logged."""
        return [d for d in self._lines if d != COMMON]


class LoggingTransport:
    """Wraps one device's transport and logs every GATT operation on it
    (REQ-LOG-003): the call at INFO, the bytes at DEBUG, a failure at ERROR."""

    def __init__(
        self,
        inner: BleTransportPort,
        log: BleLog,
        address: str,
        profile: Profile,
        describe: Describe,
    ) -> None:
        self._inner = inner
        self._log = log
        self._address = address
        self._profile = profile
        self._describe = describe
        self._linked = False  # cleanup after the link dropped is not worth a line

    # ---- link ----

    async def connect(
        self, address: str, *, on_disconnect: DisconnectCallback | None = None
    ) -> None:
        def dropped() -> None:
            self._linked = False
            if on_disconnect is not None:
                on_disconnect()

        self._debug(f"connect({address})")
        try:
            await self._inner.connect(address, on_disconnect=dropped)
        except Exception as exc:
            self._log.warn(f"→ connect に失敗: {_reason(exc)}", self._address)
            raise
        self._linked = True

    async def disconnect(self) -> None:
        if self._linked:
            self._debug("disconnect()")
        self._linked = False
        await self._inner.disconnect()

    async def is_connected(self) -> bool:
        return await self._inner.is_connected()

    async def discover(self) -> list[DiscoveredService]:
        services = await self._inner.discover()
        count = sum(len(s.characteristics) for s in services)
        self._info(f"discover() → {len(services)} service / {count} characteristic", ok=True)
        known = {s.uuid: s.name for s in self._profile.services}
        declared = {c.uuid for c in self._profile.characteristics()}
        for service in services:
            uuid = normalize_uuid(service.uuid)
            name = known.get(uuid)
            self._debug(f"service {name} {uuid}" if name else f"service （未定義） {uuid}")
            for c in service.characteristics:
                if normalize_uuid(c.uuid) in declared:
                    continue
                where = f"service {name}" if name else f"未定義の service {uuid}"
                # REQ-DIA-021
                self._log.warn(
                    f"プロファイルに無い characteristic {normalize_uuid(c.uuid)}（{where}）。"
                    "生の値のみ表示します",
                    self._address,
                )
        return services

    # ---- GATT ----

    async def read(self, uuid: str) -> bytes:
        label = self._label(uuid)
        note = "  ※暗号化必須" if self._encrypted(uuid, write=False) else ""
        try:
            raw = await self._inner.read(uuid)
        except Exception as exc:
            self._log.error(f"read({label}){note} → {_reason(exc)}", self._address)
            raise
        self._info(f"read({label}){note} → {self._value(uuid, raw)}")
        self._debug(f"read {label} ← {hex_text(raw)}")
        return raw

    async def write(self, uuid: str, data: bytes, *, response: bool = True) -> None:
        label = self._label(uuid)
        quiet = label in QUIET_WRITES
        note = "  ※暗号化必須" if self._encrypted(uuid, write=True) else ""
        if not quiet:
            self._info(f"write({label}, {self._value(uuid, data)}){note}")
            self._debug(f"write {label} → {hex_text(data)}")
        try:
            await self._inner.write(uuid, data, response=response)
        except Exception as exc:
            self._log.error(f"write({label}) → {_reason(exc)}", self._address)
            raise

    async def subscribe(self, uuid: str, callback: NotifyCallback) -> None:
        label = self._label(uuid)

        def tapped(raw: bytes) -> None:
            value = self._describe(uuid, raw)
            decoded = f"（{value}）" if value is not None else ""
            self._debug(f"notify {label} ← {hex_text(raw)}{decoded}")
            callback(raw)

        self._info(f"subscribe({label})")
        self._debug(f"write CCCD {label} → 01 00")
        try:
            await self._inner.subscribe(uuid, tapped)
        except Exception as exc:
            self._log.error(f"subscribe({label}) → {_reason(exc)}", self._address)
            raise

    async def unsubscribe(self, uuid: str) -> None:
        label = self._label(uuid)
        if self._linked:
            self._info(f"unsubscribe({label})")
            self._debug(f"write CCCD {label} → 00 00")
        await self._inner.unsubscribe(uuid)

    # ---- helpers ----

    def _label(self, uuid: str) -> str:
        try:
            return self._profile.characteristic(uuid).name
        except UnknownCharacteristicError:
            return uuid

    def _encrypted(self, uuid: str, *, write: bool) -> bool:
        try:
            c = self._profile.characteristic(uuid)
        except UnknownCharacteristicError:
            return False
        requirement = c.write_requirement if write else c.read_requirement
        return requirement is not AccessRequirement.NONE

    def _value(self, uuid: str, raw: bytes) -> str:
        value = self._describe(uuid, raw)
        return value if value is not None else f"hex {hex_text(raw)}"

    def _info(self, text: str, *, ok: bool = False) -> None:
        self._log.info(text, self._address, ok=ok)

    def _debug(self, text: str) -> None:
        self._log.debug(text, self._address)


def _reason(exc: BaseException) -> str:
    return str(exc) or type(exc).__name__
