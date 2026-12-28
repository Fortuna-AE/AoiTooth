"""BLE log presenter: time stamps (REQ-LOG-005), what is shown (REQ-LOG-002, 004),
copy and save (REQ-LOG-006) and the report's full log (REQ-RPT-002)."""

from datetime import datetime, timedelta

from ble_diag_console.adapters.presenters.log_presenter import (
    FOLLOW,
    LogPresenter,
    stamp,
)
from ble_diag_console.adapters.presenters.recording_presenter import TimeAxis
from ble_diag_console.application.ble_log import COMMON, BleLog, Level
from ble_diag_console.application.devices import DeviceEntry
from ble_diag_console.application.ports import DiscoveredDevice

T0 = datetime(2026, 12, 28, 9, 0, 0)


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


class Manager:
    def __init__(self, *devices):
        self.entries = [DeviceEntry(d) for d in devices]


def setup():
    clock = Clock()
    log = BleLog(wall_clock=clock)
    presenter = LogPresenter(log, Manager(DiscoveredDevice("AA", "XIAO A")))
    log.info("scan(3 秒)")
    log.begin("AA")
    clock.now = T0 + timedelta(seconds=61, milliseconds=5)
    log.info("connect(XIAO A)", "AA")
    log.debug("notify temperature ← 01 02", "AA")
    log.error("write(device_label) → ATT 0x0F", "AA")
    return clock, log, presenter


def test_stamps_show_milliseconds_as_clock_or_since_connecting():
    _, log, _ = setup()
    entry = log.entries("AA")[0]
    assert stamp(entry, TimeAxis.CLOCK) == "09:01:01.005"
    assert stamp(entry, TimeAxis.ELAPSED) == "+00:01:01.005"
    assert stamp(log.entries(COMMON)[0], TimeAxis.ELAPSED).strip() == ""


def test_lines_follow_the_chosen_device_and_level():
    _, _, presenter = setup()
    assert presenter.shown(FOLLOW, "AA") == "AA"
    assert presenter.shown(FOLLOW, None) == COMMON
    assert presenter.shown(COMMON, "AA") == COMMON

    info = presenter.lines("AA", Level.INFO, TimeAxis.CLOCK)
    assert [vm.text for vm in info] == ["connect(XIAO A)", "write(device_label) → ATT 0x0F"]
    errors = presenter.lines("AA", Level.ERROR, TimeAxis.CLOCK)
    assert [vm.level_text for vm in errors] == ["ERROR"]
    assert len(presenter.lines("AA", Level.DEBUG, TimeAxis.CLOCK)) == 3


def test_sources_list_follow_each_device_and_common():
    _, _, presenter = setup()
    assert presenter.sources() == [
        (FOLLOW, "表示中のデバイス"),
        ("AA", "XIAO A"),
        (COMMON, "スキャン・共通"),
    ]


def test_copy_and_save_hold_only_the_shown_lines(tmp_path):
    _, _, presenter = setup()
    text = presenter.export_text("AA", Level.INFO, TimeAxis.CLOCK)
    assert text == (
        "09:01:01.005 INFO  connect(XIAO A)\n09:01:01.005 ERROR write(device_label) → ATT 0x0F\n"
    )
    name = presenter.save_name("AA", T0)
    assert name == "ble-log_XIAO-A_2026-12-28T09-00-00.txt"
    message = presenter.save("AA", Level.INFO, TimeAxis.CLOCK, tmp_path / name)
    assert message == f"{name}（2 行）を保存しました"
    assert (tmp_path / name).read_text(encoding="utf-8") == text


def test_the_report_log_has_every_level_of_the_device_and_the_scan():
    _, log, presenter = setup()
    log.debug("adv XIAO-B rssi=-70 dBm")
    log.info("other device", "BB")

    lines = presenter.report_text("AA").splitlines()

    assert len(lines) == 5
    assert lines[0].startswith("2026-12-28T09:00:00.000 -           INFO  scan ")
    assert lines[1] == ("2026-12-28T09:01:01.005 +61.005s    INFO  XIAO A          connect(XIAO A)")
    assert "DEBUG" in lines[2]
    assert all("other device" not in line for line in lines)
