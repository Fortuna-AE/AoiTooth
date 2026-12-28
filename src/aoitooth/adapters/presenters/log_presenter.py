"""BLE log ViewModel: which lines the log area shows and how (REQ-LOG-001〜008),
and the full log of the bug report (REQ-RPT-002). Qt-independent.
Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ...application.ble_log import COMMON, BleLog, Level, LogEntry
from ...application.devices import DeviceManager
from ..recording_csv import file_part, file_stamp
from .recording_presenter import TimeAxis

# REQ-LOG-002: the choices of 「表示」, most severe first.
LEVEL_CHOICES: tuple[tuple[Level, str], ...] = (
    (Level.ERROR, "エラーのみ"),
    (Level.WARN, "警告以上"),
    (Level.INFO, "情報以上"),
    (Level.DEBUG, "すべて（デバッグ）"),
)
DEFAULT_LEVEL = Level.INFO
LEVEL_NAMES = {Level.ERROR: "ERROR", Level.WARN: "WARN", Level.INFO: "INFO", Level.DEBUG: "DEBUG"}
FOLLOW = "follow"  # REQ-LOG-004: 「表示中のデバイス」
COMMON_LABEL = "スキャン・共通"
_NO_STAMP = " " * 13  # a line outside a connection has no elapsed time


@dataclass(frozen=True)
class LineViewModel:
    seq: int
    stamp: str
    level: Level
    level_text: str
    text: str
    ok: bool


def stamp(entry: LogEntry, axis: TimeAxis) -> str:
    """REQ-LOG-005: to the millisecond."""
    if axis is TimeAxis.CLOCK:
        return f"{entry.at:%H:%M:%S}.{entry.at.microsecond // 1000:03d}"
    since = entry.since
    if since is None:
        return _NO_STAMP
    ms = max(round(since * 1000), 0)
    s = ms // 1000
    return f"+{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}.{ms % 1000:03d}"


def line(entry: LogEntry, axis: TimeAxis) -> LineViewModel:
    return LineViewModel(
        seq=entry.seq,
        stamp=stamp(entry, axis),
        level=entry.level,
        level_text=LEVEL_NAMES[entry.level],
        text=entry.text,
        ok=entry.ok,
    )


def line_text(vm: LineViewModel) -> str:
    return f"{vm.stamp} {vm.level_text:<5} {vm.text}"


class LogPresenter:
    def __init__(self, log: BleLog, manager: DeviceManager) -> None:
        self._log = log
        self._manager = manager
        self._names: dict[str, str] = {}  # kept after the device leaves the list
        log.subscribe(self._remember_name)

    def subscribe(self, listener: Callable[[LogEntry], None]) -> None:
        self._log.subscribe(listener)

    def name(self, device: str) -> str:
        if device == COMMON:
            return COMMON_LABEL
        entry = next((e for e in self._manager.entries if e.address == device), None)
        if entry is not None and entry.device.name:
            self._names[device] = entry.device.name
        return self._names.get(device, device)

    # ---- what is shown (REQ-LOG-002, REQ-LOG-004) ----

    def sources(self) -> list[tuple[str, str]]:
        """The choices of 「デバイス」: (key, label)."""
        devices = list(self._log.devices())
        devices += [
            s.address for s in self._manager.entries if s.session and s.address not in devices
        ]
        return [
            (FOLLOW, "表示中のデバイス"),
            *((d, self.name(d)) for d in devices),
            (COMMON, COMMON_LABEL),
        ]

    @staticmethod
    def shown(choice: str, viewed: str | None) -> str:
        """The device whose log is shown for the choice of 「デバイス」."""
        if choice == FOLLOW:
            return viewed or COMMON
        return choice

    @staticmethod
    def visible(entry: LogEntry, device: str, level: Level) -> bool:
        return entry.device == device and entry.level <= level

    def lines(self, device: str, level: Level, axis: TimeAxis) -> list[LineViewModel]:
        return [line(e, axis) for e in self._log.entries(device) if e.level <= level]

    # ---- copy and save (REQ-LOG-006) ----

    def export_text(self, device: str, level: Level, axis: TimeAxis) -> str:
        return "".join(line_text(vm) + "\n" for vm in self.lines(device, level, axis))

    def save_name(self, device: str, now: datetime) -> str:
        name = "scan" if device == COMMON else file_part(self.name(device))
        return f"ble-log_{name}_{file_stamp(now)}.txt"

    def save(self, device: str, level: Level, axis: TimeAxis, path: Path) -> str:
        text = self.export_text(device, level, axis)
        path.write_text(text, encoding="utf-8")
        return f"{path.name}（{text.count(chr(10))} 行）を保存しました"

    # ---- the bug report (REQ-RPT-002) ----

    def report_text(self, device: str) -> str:
        """The device's lines and the scan's, every level, oldest first, each with
        its time, the time since connecting, its level and the device name."""
        entries = self._log.entries(device) if device != COMMON else []
        entries = sorted([*entries, *self._log.entries(COMMON)], key=lambda e: e.seq)
        out = []
        for e in entries:
            since = e.since
            rel = "-" if since is None else f"+{since:.3f}s"
            name = "scan" if e.device == COMMON else self.name(e.device)
            at = e.at.isoformat(timespec="milliseconds")
            out.append(f"{at} {rel:<11} {LEVEL_NAMES[e.level]:<5} {name:<15} {e.text}\n")
        return "".join(out)

    def _remember_name(self, entry: LogEntry) -> None:
        if entry.device != COMMON and entry.device not in self._names:
            self.name(entry.device)
