"""Charts (REQ-DIA-001〜005), CSV (REQ-REC-001〜003) and auto-recording
(REQ-REC-010〜013) from a recording."""

import asyncio
from datetime import datetime

import pytest

from ble_diag_console.adapters.presenters.recording_presenter import (
    RecordingPresenter,
    TimeAxis,
    axis_label,
    stats_text,
)
from ble_diag_console.adapters.recording_csv import columns, csv_text
from ble_diag_console.application.ble_log import BleLog
from ble_diag_console.application.recording import Recorder
from ble_diag_console.domain.session import Phase, SessionState
from ble_diag_console.infrastructure.resources import bundled_profile_repository

T0 = datetime(2026, 12, 28, 9, 0, 0)


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class Manager:
    """The parts of DeviceManager the presenter uses."""

    def __init__(self, recorder):
        self.recorder = recorder
        self.log = BleLog(wall_clock=lambda: T0)
        self.entries = []
        self.listeners = []

    def subscribe(self, listener):
        self.listeners.append(listener)

    def change(self, address, phase):
        state = SessionState(phase=phase)
        self.recorder.on_state(address, state)
        for listener in self.listeners:
            listener(address, state)


def le(value, size, signed=False):
    return value.to_bytes(size, "little", signed=signed)


def recorded(profile, rows):
    """A recording of device A with ``rows`` = [{name: raw}, ...] and the threshold read."""
    uuid = {c.name: c.uuid for c in profile.characteristics()}
    clock = [0.0]
    recorder = Recorder(clock=lambda: clock[0], wall_clock=lambda: T0, sleep=_never)
    recorder.begin("A")
    recording = recorder.recording("A")
    recording.value(uuid["temperature_threshold"], le(2600, 2, True), notified=False)
    for row in rows:
        for name, raw in row.items():
            recording.value(uuid[name], raw, notified=True)
        clock[0] += 1
        recording.tick(clock[0], live=True)
    return recorder, recording


async def _never(_seconds):
    await asyncio.Event().wait()


def test_csv_columns_follow_the_profile(profile):
    assert [c.name for c in columns(profile)] == [
        "temperature_degC",
        "uptime_s",
        "free_heap_B",
        "rssi_dBm",
        "ota_status_state",
        "ota_status_bytes_written",
    ]


def test_csv_rows_leave_missing_values_empty(profile):
    _, recording = recorded(
        profile,
        [
            {"temperature": le(2512, 2, True), "rssi": le(-60, 1, True)},
            {},
            {"rssi": le(-128, 1, True), "ota_status": b"\x01\x00\x01\x00\x00"},
        ],
    )

    lines = csv_text(profile, recording).splitlines()

    assert lines[0].startswith("elapsed_s,timestamp,temperature_degC")
    assert lines[1] == "0,2026-12-28T09:00:00,25.12,,,-60,,"
    assert lines[2] == "1,2026-12-28T09:00:01,,,,,,"
    assert lines[3] == "2,2026-12-28T09:00:02,,,,,1,256"  # rssi -128 is a sentinel


def test_charts_show_the_last_60_seconds_with_threshold(profile):
    rows = [{"temperature": le(2500 + k, 2, True)} for k in range(70)]
    rows[-1] = {"temperature": le(2700, 2, True)}
    recorder, _ = recorded(profile, rows)
    presenter = RecordingPresenter(Manager(recorder), profile, directory=None)

    temperature = next(c for c in presenter.charts("A") if c.key == "temperature")

    assert len(temperature.values) == 60 and temperature.offset == 10
    assert (temperature.low, temperature.high) == (20.0, 50.0)
    assert temperature.threshold == 26.0
    assert temperature.threshold_key == "temperature_threshold"
    assert temperature.threshold_text == "しきい値 26 degC"
    assert temperature.over(temperature.values[-1])
    assert not temperature.over(temperature.values[0])
    assert temperature.current == "27.00 degC"


def test_enlarged_chart_covers_everything_with_stats(profile):
    rows = [{"temperature": le(2500, 2, True)}, {}, {"temperature": le(2600, 2, True)}]
    recorder, _ = recorded(profile, rows)
    presenter = RecordingPresenter(Manager(recorder), profile, directory=None)

    chart = presenter.chart("A", "temperature")

    assert chart.values == (25.0, None, 26.0)
    assert stats_text(chart, 3) == (
        "接続から 0:02（未受信 1 秒）、最小 25、最大 26、平均 25.5 degC"
    )
    assert stats_text(presenter.chart("A", "rssi"), 3) == "接続から 0:02、受信なし"


def test_time_axis_labels():
    assert axis_label(T0, 75, TimeAxis.CLOCK) == "09:01:15"
    assert axis_label(T0, 75, TimeAxis.ELAPSED) == "1:15"


def test_previous_recording_is_offered_after_the_session_ends(profile):
    recorder, _ = recorded(profile, [{}, {}])
    manager = Manager(recorder)
    presenter = RecordingPresenter(manager, profile, directory=None)

    assert presenter.previous_info("A") is None
    manager.change("A", Phase.IDLE)

    assert presenter.previous_info("A") == (
        "前回の接続の記録: 09:00:00〜09:00:00（2 行）。次に接続するまで保存できます"
    )
    name, text = presenter.csv("A")
    assert name == "A_2026-12-28T09-00-00.csv"
    assert len(text.splitlines()) == 3


def test_auto_recording_appends_new_rows_and_stops_on_give_up(profile, tmp_path):
    recorder, recording = recorded(profile, [{"rssi": le(-50, 1, True)}])
    manager = Manager(recorder)
    presenter = RecordingPresenter(manager, profile, directory=tmp_path, now=lambda: T0)
    started = presenter.start_auto("A")
    path = tmp_path / "A_2026-12-28T09-00-00_auto.csv"
    assert started == f"自動記録を開始しました: {path}"
    assert presenter.auto_on("A")
    recording.value(
        next(c.uuid for c in profile.characteristics() if c.name == "rssi"),
        le(-51, 1, True),
        notified=True,
    )
    recording.tick(2.0, live=True)
    presenter._on_rows("A")
    assert presenter.auto_info("A") == f"自動記録中: {path}（1 行、最終書き込み 09:00:00）"

    manager.change("A", Phase.LOST)  # REQ-REC-013

    assert not presenter.auto_on("A")
    assert [e.text for e in manager.log.entries("A")] == [
        f"自動記録を開始: {path}（ヘッダー行を書き込み）",
        f"自動再接続を断念したため、自動記録を停止: {path}（1 行）",
    ]
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("elapsed_s,")
    assert lines[1] == "1,2026-12-28T09:00:01,,,,-51,,"


def test_auto_recording_stops_on_disconnect(profile, tmp_path):
    recorder, _ = recorded(profile, [])
    manager = Manager(recorder)
    presenter = RecordingPresenter(manager, profile, directory=tmp_path, now=lambda: T0)
    presenter.start_auto("A")

    manager.change("A", Phase.IDLE)

    assert manager.log.entries("A")[-1].text.startswith("自動記録を停止: ")
