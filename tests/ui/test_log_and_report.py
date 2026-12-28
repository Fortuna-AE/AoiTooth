"""The BLE log under the page and the bug report (REQ-LOG, REQ-RPT)."""

import zipfile

import pytest
from PySide6.QtGui import QGuiApplication

from ble_diag_console.adapters.presenters.recording_presenter import TimeAxis
from ble_diag_console.application.ble_log import Level
from ble_diag_console.infrastructure.display_preferences import QSettingsLogLevel
from ble_diag_console.ui.gui import theme

pytestmark = pytest.mark.gui


def test_the_log_follows_the_viewed_device(make_gui):
    gui = make_gui()

    async def scenario(g):
        w, pane = g.w, g.w.log_pane
        assert pane.level.currentText() == "情報以上"
        await w.scan()
        await g.settle()
        # REQ-LOG-004: nothing viewed shows the common log.
        assert pane.shown == "" and "scan(3 秒)" in g.log_text() and "→ 1 台検出" in g.log_text()
        assert "adv XIAO-A" not in g.log_text()  # advertisements are DEBUG
        w.select("AA:AA")
        await w.connect_device("AA:AA")
        await g.settle()
        assert pane.shown == "AA:AA" and pane.device.currentText() == "表示中のデバイス"
        text = g.log_text()
        assert "connect(XIAO-A)" in text and "→ 接続しました（暗号化: 確立）" in text
        assert "WARN  プロファイルに無い characteristic" in text
        first = text.splitlines()[0]
        assert first[:12].count(":") == 2 and first[8] == "."  # clock with ms (REQ-LOG-001)
        assert theme.current().amber in pane.view.document().toHtml()
        g.c.devices.log.error("write(device_label) → ATT 0x0F Insufficient Encryption", "AA:AA")
        await g.settle(2)
        assert theme.current().red in pane.view.document().toHtml()

        pane.device.setCurrentIndex(pane.device.findData(""))
        await g.settle(2)
        assert "scan(3 秒)" in g.log_text() and "connect(" not in g.log_text()

        await w.disconnect_device("AA:AA")
        await g.settle()
        pane.device.setCurrentIndex(0)
        await g.settle(2)
        assert pane.shown == "AA:AA" and "切断しました（ユーザー操作）" in g.log_text()

    gui.run(scenario)


def test_levels_and_the_shared_time_display(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        pane = g.w.log_pane
        pane.level.setCurrentIndex(3)  # すべて
        await g.settle(2)
        g.dev.notify("temperature", (2512).to_bytes(2, "little", signed=True))
        await g.settle(2)
        assert "notify temperature ← D0 09（25.12 degC）" in g.log_text()
        assert QSettingsLogLevel(g.tmp / "prefs.ini").get() is Level.DEBUG  # REQ-LOG-002
        g.c.devices.log.error("boom", "AA:AA")
        pane.level.setCurrentIndex(0)  # エラーのみ
        await g.settle(2)
        lines = g.log_text().splitlines()
        assert lines and all(" ERROR " in line for line in lines)
        pane.level.setCurrentIndex(2)
        await g.settle(2)

        # REQ-LOG-005: one time display for the log and the enlarged chart.
        pane.axis.setCurrentIndex(1)
        await g.settle(2)
        assert g.log_text().splitlines()[0].startswith("+00:00:00.")
        assert g.c.time_axis.get() is TimeAxis.ELAPSED
        assert view.zoom_view.axis.currentData() is TimeAxis.ELAPSED
        view.zoom_view.axis.setCurrentIndex(0)
        await g.settle(2)
        assert pane.axis.currentData() is TimeAxis.CLOCK
        assert g.log_text().splitlines()[0][2] == ":"

    gui.run(scenario)


def test_scrolling_copy_and_save(make_gui):
    gui = make_gui()

    async def scenario(g):
        await g.connect()
        w, pane, log = g.w, g.w.log_pane, g.c.devices.log
        for i in range(200):
            log.info(f"filler {i}", "AA:AA")
        await g.settle(2)
        bar = pane.view.verticalScrollBar()
        assert bar.value() == bar.maximum()  # REQ-LOG-007: follows at the bottom
        bar.setValue(bar.maximum() // 2)
        kept = bar.value()
        log.info("while reading", "AA:AA")
        await g.settle(2)
        assert bar.value() == kept
        bar.setValue(bar.maximum())
        log.info("at the end", "AA:AA")
        await g.settle(2)
        assert bar.value() == bar.maximum()

        # REQ-LOG-006: what is shown, nothing more.
        pane.copy_button.click()
        await g.settle(2)
        clip = QGuiApplication.clipboard().text()
        assert "filler 5" in clip and "scan(" not in clip
        saved, names = g.tmp / "log.txt", []
        w.ask_path = lambda name, *_: (names.append(name), saved)[1]
        pane.save_button.click()
        await g.settle(2)
        assert names[-1].startswith("ble-log_XIAO-A_")
        assert saved.read_text().count("\n") == clip.count("\n")

        w.log_button.click()
        await g.settle(2)
        assert not pane.isVisible() and not w.log_button.isChecked()
        w.log_button.click()
        await g.settle(2)
        assert pane.isVisible()

    gui.run(scenario)


def test_the_bug_report_zip(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        w, c = g.w, g.c
        for k in range(5):
            g.second(temp=2500 + k)
        view.recording_bar.auto_button.click()
        await g.settle()
        assert "自動記録を開始: " in g.log_text()

        dialog = w.open_report()
        await g.settle(2)
        files = dialog.files.text()
        assert all(n in files for n in ("report.md", "ble-log.txt", "diagnostics.csv"))
        dialog.memo.setPlainText("40% で切断された")
        target, asked = g.tmp / "report.zip", []
        w.ask_path = lambda name, *_: (asked.append(name), target)[1]
        dialog.save_button.click()
        await g.settle(2)
        assert asked[0].startswith("ble-report_XIAO-A_") and asked[0].endswith(".zip")
        with zipfile.ZipFile(target) as z:
            assert z.namelist() == ["report.md", "ble-log.txt", "diagnostics.csv"]
            md = z.read("report.md").decode()
            log_txt = z.read("ble-log.txt").decode()
        assert "40% で切断された" in md and "- 名前: XIAO-A" in md
        assert "- firmware_version: 1.2.3" in md
        assert " DEBUG " in log_txt and " scan " in log_txt  # the whole log (REQ-RPT-002)
        assert not dialog.isVisible() and "を保存しました" in w.status_message()
        assert "不具合報告を保存: " in g.log_text()

        # REQ-RPT-003: after disconnecting, the last information is kept.
        await w.disconnect_device("AA:AA")
        await g.settle()
        log = "\n".join(e.text for e in c.devices.log.entries("AA:AA"))
        assert "自動記録を停止: " in log
        dialog = w.open_report()
        await g.settle(2)
        assert "diagnostics.csv" in dialog.files.text()
        md = c.report_presenter.report_md("AA:AA", "")
        assert "未接続" in md and "- firmware_version: 1.2.3" in md and "- 切断: " in md
        dialog.reject()

    gui.run(scenario)
