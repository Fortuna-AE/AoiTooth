"""Charts and recording ViewModel: the bars of each charted characteristic
(REQ-DIA-001〜006), the CSV of a recording (REQ-REC-001〜003) and auto-recording
(REQ-REC-010〜013). One instance serves every device. Qt-independent.
Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path

from ...application.devices import DeviceManager
from ...application.recording import Recording
from ...domain.errors import BleDiagError
from ...domain.profile import Characteristic, Profile
from ...domain.session import Phase, SessionState
from ..codec import Codec
from ..recording_csv import AutoRecord, csv_text, file_stamp

WINDOW = 60  # seconds shown by the small charts (REQ-DIA-002)

Listener = Callable[[str], None]
MessageListener = Callable[[str, str], None]  # (address, message)


class TimeAxis(Enum):
    """REQ-DIA-006, REQ-LOG-005: shared with the BLE log's time display."""

    CLOCK = "clock"
    ELAPSED = "elapsed"


@dataclass(frozen=True)
class ChartViewModel:
    key: str
    unit: str
    current: str
    values: tuple[float | None, ...]  # one per second, oldest first; None = missing
    offset: int  # index of values[0] in the whole recording
    low: float
    high: float
    threshold: float | None = None
    threshold_key: str | None = None
    threshold_text: str = ""

    def over(self, value: float | None) -> bool:
        return value is not None and self.threshold is not None and value > self.threshold


def clock_text(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def axis_label(started_at: datetime, index: int, axis: TimeAxis) -> str:
    if axis is TimeAxis.ELAPSED:
        return clock_text(index)
    return f"{started_at + timedelta(seconds=index):%H:%M:%S}"


def stats_text(chart: ChartViewModel, total: int) -> str:
    """REQ-DIA-003: over the whole recording."""
    elapsed = clock_text(max(total - 1, 0))
    got = [v for v in chart.values if v is not None]
    if not got:
        return f"接続から {elapsed}、受信なし"
    missing = len(chart.values) - len(got)
    miss = f"（未受信 {missing} 秒）" if missing else ""
    unit = f" {chart.unit}" if chart.unit else ""
    average = sum(got) / len(got)
    return (
        f"接続から {elapsed}{miss}、最小 {_num(min(got))}、最大 {_num(max(got))}、"
        f"平均 {_num(average)}{unit}"
    )


def _num(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


class RecordingPresenter:
    def __init__(
        self,
        manager: DeviceManager,
        profile: Profile,
        *,
        directory: Path,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._manager = manager
        self._profile = profile
        self._codec = Codec(profile)
        self._directory = directory
        self._now = now
        self._charted = [c for c in profile.characteristics() if c.chart is not None]
        self._auto: dict[str, AutoRecord] = {}
        self._listeners: list[Listener] = []
        self._messages: list[MessageListener] = []
        manager.recorder.subscribe(self._on_rows)
        manager.subscribe(self._on_state)

    def subscribe(self, listener: Listener) -> None:
        """``listener(address)`` after new rows were recorded for that device."""
        self._listeners.append(listener)

    def subscribe_messages(self, listener: MessageListener) -> None:
        self._messages.append(listener)

    def _recording(self, address: str) -> Recording | None:
        return self._manager.recorder.recording(address)

    # ---- charts ----

    def charts(self, address: str, *, window: int | None = WINDOW) -> list[ChartViewModel]:
        recording = self._recording(address)
        if recording is None:
            return []
        rows = recording.rows
        offset = max(len(rows) - window, 0) if window is not None else 0
        return [self._chart(c, recording, offset) for c in self._charted]

    def chart(self, address: str, key: str) -> ChartViewModel | None:
        """The whole recording of one chart, for the enlarged view (REQ-DIA-003)."""
        return next((c for c in self.charts(address, window=None) if c.key == key), None)

    def started_at(self, address: str) -> datetime | None:
        recording = self._recording(address)
        return recording.started_at if recording else None

    def row_count(self, address: str) -> int:
        recording = self._recording(address)
        return len(recording.rows) if recording else 0

    def _chart(self, c: Characteristic, recording: Recording, offset: int) -> ChartViewModel:
        assert c.chart is not None
        values = tuple(self._number(c, row.get(c.uuid)) for row in recording.rows[offset:])
        latest = recording.latest.get(c.uuid)
        current = "—"
        if latest is not None:
            try:
                current = str(self._codec.decode(c.name, latest))
            except BleDiagError as exc:
                current = str(exc)
        low, high = c.chart.low, c.chart.high
        if low is None or high is None:
            got = [v for v in values if v is not None] or [0.0]
            low = min(got) if low is None else low
            high = max(got) if high is None else high
            if low >= high:
                low, high = low - 1, high + 1
        threshold, threshold_text = None, ""
        if c.chart.threshold is not None:
            target = self._profile.characteristic(c.chart.threshold)
            threshold = self._number(target, recording.latest.get(target.uuid))
            if threshold is not None:
                threshold_text = f"しきい値 {_num(threshold)} {target.unit or ''}".rstrip()
        return ChartViewModel(
            key=c.name,
            unit=c.unit or "",
            current=current,
            values=values,
            offset=offset,
            low=low,
            high=high,
            threshold=threshold,
            threshold_key=c.chart.threshold,
            threshold_text=threshold_text,
        )

    def _number(self, c: Characteristic, raw: bytes | None) -> float | None:
        if raw is None:
            return None
        try:
            decoded = self._codec.decode(c.name, raw)
        except BleDiagError:
            return None
        value = decoded.value
        if decoded.is_sentinel or not isinstance(value, (int, float)):
            return None
        return value

    # ---- CSV (REQ-REC-001〜003) ----

    def info(self, address: str) -> str:
        n = self.row_count(address)
        return f"記録 {n} 行（接続から {clock_text(max(n - 1, 0))}）"

    def previous_info(self, address: str) -> str | None:
        """REQ-REC-003: the last connection's recording, kept until the next connect."""
        recording = self._recording(address)
        if recording is None or recording.ended_at is None:
            return None
        return (
            f"前回の接続の記録: {recording.started_at:%H:%M:%S}〜{recording.ended_at:%H:%M:%S}"
            f"（{len(recording.rows)} 行）。次に接続するまで保存できます"
        )

    def csv(self, address: str) -> tuple[str, str]:
        """The suggested file name and the CSV text."""
        recording = self._recording(address)
        if recording is None:
            raise LookupError(f"no recording for {address}")
        name = f"{self._device_name(address)}_{file_stamp(recording.started_at)}.csv"
        return name, csv_text(self._profile, recording)

    def save_csv(self, address: str, path: Path) -> str:
        _, text = self.csv(address)
        path.write_text(text, encoding="utf-8")
        rows = text.count("\n") - 1
        return f"{path.name}（{rows} 行）を保存しました"

    # ---- auto-recording (REQ-REC-010〜013) ----

    def auto_on(self, address: str) -> bool:
        return address in self._auto

    def start_auto(self, address: str) -> str:
        recording = self._recording(address)
        if recording is None or address in self._auto:
            return ""
        started = self._now()
        path = self._directory / f"{self._device_name(address)}_{file_stamp(started)}_auto.csv"
        self._auto[address] = AutoRecord(self._profile, recording, path)
        return f"自動記録を開始しました: {path}"

    def stop_auto(self, address: str, reason: str = "") -> str:
        auto = self._auto.pop(address, None)
        if auto is None:
            return ""
        why = f"{reason}ため、" if reason else ""
        return f"{why}自動記録を停止しました: {auto.path}（{auto.rows} 行）"

    def auto_info(self, address: str) -> str:
        auto = self._auto.get(address)
        if auto is None:
            return ""
        last = f"{auto.last_write:%H:%M:%S}" if auto.last_write else "—"
        return f"自動記録中: {auto.path}（{auto.rows} 行、最終書き込み {last}）"

    def _on_rows(self, address: str) -> None:
        auto = self._auto.get(address)
        if auto is not None:
            auto.append_new(self._now())
        for listener in self._listeners:
            listener(address)

    def _on_state(self, address: str, state: SessionState) -> None:
        # REQ-REC-013: 「切断」 and giving up stop the auto-recording. A disconnect
        # is the user's own action, so its message needs no reason.
        if state.phase not in (Phase.IDLE, Phase.LOST) or address not in self._auto:
            return
        reason = "自動再接続を断念した" if state.phase is Phase.LOST else ""
        message = self.stop_auto(address, reason)
        for listener in self._messages:
            listener(address, message)

    def _device_name(self, address: str) -> str:
        entry = next((e for e in self._manager.entries if e.address == address), None)
        name = entry.device.name if entry and entry.device.name else address
        return re.sub(r"[^\w.-]+", "-", name)
