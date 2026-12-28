"""Bug report: the files of the zip (REQ-RPT-001, 002) and a report after the device
disconnected (REQ-RPT-003)."""

import io
import zipfile
from datetime import datetime

import pytest

from ble_diag_console.adapters.presenters.log_presenter import LogPresenter
from ble_diag_console.adapters.presenters.report_presenter import (
    Environment,
    ReportPresenter,
)
from ble_diag_console.application.ble_log import BleLog
from ble_diag_console.application.devices import DeviceEntry
from ble_diag_console.application.ota import FlowState, OtaRecord
from ble_diag_console.application.ports import (
    DiscoveredCharacteristic,
    DiscoveredDevice,
    DiscoveredService,
)
from ble_diag_console.application.recording import Recorder
from ble_diag_console.domain.session import Phase, SessionState
from ble_diag_console.infrastructure.resources import bundled_profile_repository

T0 = datetime(2026, 12, 28, 9, 0, 0)
EXTRA = "e1a3c0d2-5b7f-4c11-9e2a-3f6d8b0c4a17"


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class Session:
    def __init__(self, phase, secure=True):
        self.state = SessionState(phase=phase, secure=secure)


class Manager:
    def __init__(self, recorder, sessions):
        self.recorder = recorder
        self.log = BleLog(wall_clock=lambda: T0)
        self._sessions = sessions
        self.entries = [
            DeviceEntry(DiscoveredDevice("AA", "XIAO A", rssi=-55), sessions.get("AA")),
            DeviceEntry(DiscoveredDevice("BB", "XIAO B"), sessions.get("BB")),
        ]

    def session(self, address):
        return self._sessions.get(address)


def setup(profile, sessions, ota=None):
    clock = iter(float(i) for i in range(100))
    recorder = Recorder(clock=lambda: next(clock), wall_clock=lambda: T0)
    recorder.begin("AA")
    recording = recorder.recording("AA")
    uuid = {c.name: c.uuid for c in profile.characteristics()}
    recording.value(uuid["firmware_version"], b"1.2.3", notified=False, at=T0)
    recording.value(uuid["rssi"], (-60).to_bytes(1, "little", signed=True), notified=True, at=T0)
    recording.services = [
        DiscoveredService(
            profile.services[0].uuid, (DiscoveredCharacteristic(EXTRA, frozenset({"read"})),)
        )
    ]
    recording.tick(1.5, live=True)
    manager = Manager(recorder, sessions)
    manager.log.info("connect(XIAO A)", "AA")
    presenter = ReportPresenter(
        manager,
        profile,
        LogPresenter(manager.log, manager),
        environment=Environment(app="ble-diag-console 0.7.0", os="macOS-27"),
        last_ota=lambda a: ota if a == "AA" else None,
        now=lambda: T0,
    )
    return presenter, recording


def test_the_zip_holds_report_log_and_csv(profile, tmp_path):
    presenter, _ = setup(profile, {"AA": Session(Phase.CONNECTED)})

    files = presenter.files("AA", "切断された")
    assert [f.name for f in files] == ["report.md", "ble-log.txt", "diagnostics.csv"]
    assert all(f.size_text.endswith("B") for f in files)
    name = presenter.filename("AA")
    assert name == "ble-report_XIAO-A_2026-12-28T09-00-00.zip"

    message = presenter.save("AA", "切断された", tmp_path / name)

    assert message == f"{name} を保存しました"
    with zipfile.ZipFile(io.BytesIO((tmp_path / name).read_bytes())) as archive:
        assert archive.namelist() == ["report.md", "ble-log.txt", "diagnostics.csv"]
        assert "切断された" in archive.read("report.md").decode("utf-8")
        assert "connect(XIAO A)" in archive.read("ble-log.txt").decode("utf-8")


def test_report_md_holds_the_device_and_every_characteristic(profile):
    others = {"AA": Session(Phase.CONNECTED), "BB": Session(Phase.RECONNECTING)}
    presenter, _ = setup(profile, others)

    md = presenter.report_md("AA", "")

    assert "（未記入）" in md
    assert "- アプリ: ble-diag-console 0.7.0" in md
    assert "- プロファイル: xiao-esp32c3" in md
    assert "## デバイス（表示中、接続中）" in md
    assert "- ほかに接続中のデバイス: XIAO B（再接続中（1/3））" in md
    assert "- 暗号化: 確立" in md
    assert "- firmware_version: 1.2.3" in md
    assert "- RSSI: -60 dBm" in md
    assert "- 接続開始: 2026-12-28T09:00:00" in md
    rows = [line for line in md.splitlines() if line.startswith("| ")][2:]
    assert len(rows) == sum(1 for _ in profile.characteristics()) + 1
    assert "| firmware_version | " in md and "| 31 2E 32 2E 33 | 09:00:00 |" in md
    assert f"| （プロファイルに未定義） | {EXTRA} | read | - | - |" in md


def test_after_disconnecting_the_last_information_is_kept(profile):  # REQ-RPT-003
    presenter, recording = setup(profile, {})
    recording.ended_at = T0

    md = presenter.report_md("AA", "")

    assert "## デバイス（表示中、未接続）" in md
    assert "- 切断: 2026-12-28T09:00:00" in md
    assert "- firmware_version: 1.2.3" in md


def test_without_a_device_only_the_scan_log_goes_in(profile):
    presenter, _ = setup(profile, {})
    assert [f.name for f in presenter.files(None)] == ["report.md", "ble-log.txt"]
    assert presenter.filename(None) == "ble-report_no-device_2026-12-28T09-00-00.zip"
    assert "表示中のデバイスに接続していません。" in presenter.report_md(None, "")


def test_the_last_ota_lists_its_steps(profile):
    ota = OtaRecord("fw.bin", 1024, T0, expected="1.3.0", before="1.2.0")
    ota.ok(0, "1,024 B")
    ota.ng(1, "ota_status state=3")
    ota.skip_rest(1)
    ota.state, ota.message = FlowState.ERROR, "デバイス側の検証に失敗しました"
    presenter, _ = setup(profile, {"AA": Session(Phase.CONNECTED)}, ota)

    md = presenter.report_md("AA", "")

    assert "## 直近の OTA" in md
    assert "- ファイル: fw.bin（1,024 B）" in md
    assert "- 期待するバージョン: 1.3.0" in md
    assert "- 結果: 失敗。デバイス側の検証に失敗しました" in md
    assert "- [OK] 転送: 1,024 B" in md
    assert "- [NG] デバイス側の検証: ota_status state=3" in md
    assert "- [NG] バージョン確認: 未実施" in md
