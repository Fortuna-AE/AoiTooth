"""The charts and the recording on the Diagnostics tab (REQ-DIA-001〜004, REQ-REC)."""

from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from ble_diag_console.adapters.presenters.recording_presenter import TimeAxis
from ble_diag_console.ui.gui import theme

pytestmark = pytest.mark.gui


def click(widget, pos) -> None:
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        event = QMouseEvent(
            kind,
            QPointF(pos),
            QPointF(pos),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(widget, event)


async def seventy_seconds(g):
    """Connect and record 70 s; the temperature skips every 7th second."""
    view = await g.connect()
    g.w.activateWindow()
    await g.settle()
    for k in range(70):
        g.second(temp=2500 + (k % 20) * 10 if k % 7 else None, rssi=-60 + (k % 5))
    await g.settle()
    return view


def test_three_charts_over_the_last_minute(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await seventy_seconds(g)
        charts = view.charts
        assert list(charts._charts) == ["temperature", "free_heap", "rssi"]
        temp = charts.chart("temperature")
        assert len(temp.bars.chart.values) == 60 and None in temp.bars.chart.values
        assert temp.current.text().endswith("degC")
        assert view.recording_bar.info.text() == "記録 70 行（接続から 1:09）"
        # REQ-DIA-004: the threshold comes from the profile's pairing.
        assert temp.bars.chart.threshold == 30.0
        assert temp.bars.chart.threshold_text == "しきい値 30 degC"
        click(temp.bars, temp.bars._threshold_box.center())
        await g.settle()
        threshold = view.table.row("temperature_threshold").value_edit
        assert threshold.hasFocus() or QApplication.focusWidget() is threshold

    gui.run(scenario)


def test_a_click_enlarges_the_whole_recording(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await seventy_seconds(g)
        click(view.charts.chart("temperature").bars, QPointF(80, 60))
        await g.settle()
        assert view.zoomed and view.zoom_view.key == "temperature"
        assert view.zoom_view.stats.text().startswith("接続から 1:09（未受信")
        assert len(view.zoom_view.bars.chart.values) == 70
        view.zoom_view.axis.setCurrentIndex(1)
        await g.settle()
        assert g.c.time_axis.get() is TimeAxis.ELAPSED  # remembered (REQ-LOG-005)
        view.zoom_view.back_requested.emit()
        await g.settle()
        assert not view.zoomed

    gui.run(scenario)


def test_the_recording_saves_as_csv(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await seventy_seconds(g)
        saved = g.tmp / "manual.csv"
        g.w.ask_save_path = lambda _name: saved
        view.recording_bar.save_button.click()
        await g.settle()
        lines = saved.read_text().splitlines()
        assert len(lines) == 71
        assert lines[0].startswith("elapsed_s,timestamp,temperature_degC")
        assert "70 行" in view.recording_bar.message.text()

    gui.run(scenario)


def test_auto_recording_across_a_reconnect_and_after(make_gui):
    gui = make_gui()

    async def scenario(g):
        w, c = g.w, g.c
        view = await seventy_seconds(g)
        view.recording_bar.auto_button.click()
        await g.settle()
        g.second(temp=2600)
        g.second(temp=2610)
        await g.settle()
        bar = view.recording_bar
        assert f"background: {theme.current().red}" in bar.auto_button.styleSheet()
        assert "（2 行" in bar.auto_info.text()
        path = Path(bar.auto_info.text().split(": ", 1)[1].split("（")[0])

        g.dev.dropped()
        await g.settle(2)
        g.second()
        await g.settle(2)
        await c.devices.session("AA:AA").wait_reconnect()
        await g.settle(10)
        assert path.read_text().splitlines()[-1].endswith(",,,,,,")  # REQ-REC-012

        await w.disconnect_device("AA:AA")
        await g.settle()
        assert not c.recording_presenter.auto_on("AA:AA")
        assert any(e.text.startswith("自動記録を停止: ") for e in c.devices.log.entries("AA:AA"))

        # REQ-REC-003: the last connection's recording, from the advertisement view.
        adv = w.advertisement_view
        assert w.stack.currentWidget() is adv and adv.previous.isVisible()
        assert "前回の接続の記録" in adv.previous_info.text()
        previous = g.tmp / "previous.csv"
        w.ask_save_path = lambda _name: previous
        adv.previous_save.click()
        await g.settle()
        assert len(previous.read_text().splitlines()) > 70
        await w.connect_device("AA:AA")
        await g.settle()
        assert c.recording_presenter.row_count("AA:AA") == 0

    gui.run(scenario)
