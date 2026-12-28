"""One connected device's side of the window: a state banner and its own tabs.

The window keeps one of these per device with a session, so switching the viewed
device keeps each device's screen, input included (REQ-CON-002). Binds to presenters
only. Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.characteristic_presenter import CharacteristicPresenter
from ...adapters.presenters.device_presenter import DeviceViewModel
from ...adapters.presenters.ota_presenter import OtaPresenter
from ...adapters.presenters.recording_presenter import RecordingPresenter, TimeAxis
from ...adapters.presenters.screen_presenter import Tab
from . import theme
from .characteristic_table import CharacteristicTable
from .charts import ChartsRow, RecordingBar, ZoomView
from .ota_view import OtaView
from .theme import Palette


class TimeAxisSetting(Protocol):
    def get(self) -> TimeAxis: ...
    def set(self, axis: TimeAxis) -> None: ...


# Asks where to save a CSV, given the suggested file name; None = cancelled.
AskSavePath = Callable[[str], Path | None]


def _banner_style(p: Palette, error: bool) -> str:
    background, color = (p.red_tint, p.red) if error else (p.amber_tint, p.amber)
    return (
        f"QLabel {{ background: {background}; color: {color}; padding: 6px; border-radius: 4px; }}"
    )


def _tabs_style(p: Palette) -> str:
    """Flat tabs: the current one underlined, as in a documentation page."""
    return (
        f"QTabWidget::pane {{ border: none; border-top: 1px solid {p.line}; }}"
        " QTabBar::tab { background: transparent; border: none;"
        f" border-bottom: 2px solid transparent; padding: 7px 14px; color: {p.mute}; }}"
        f" QTabBar::tab:selected {{ color: {p.ink}; border-bottom: 2px solid {p.blue};"
        " font-weight: 600; }"
    )


class DeviceView(QWidget):
    reconnect_requested = Signal(str)
    close_requested = Signal(str)
    retry_probe_requested = Signal(str)

    def __init__(
        self,
        address: str,
        *,
        characteristics: Callable[[], CharacteristicPresenter],
        ota: Callable[[], OtaPresenter],
        status: Callable[[str], None],
        recording: RecordingPresenter,
        time_axis: TimeAxisSetting,
        ask_save_path: AskSavePath,
        reduce_motion: bool = False,
    ) -> None:
        super().__init__()
        self.address = address
        self._recording = recording
        self._time_axis = time_axis
        self._ask_save_path = ask_save_path
        self._status = status
        self._presenters = (characteristics, ota)
        self._bound = False
        self._row: DeviceViewModel | None = None

        self._banner_text = QLabel()
        self._banner_text.setWordWrap(True)
        self._retry_button = QPushButton("暗号化を再試行")
        self._retry_button.clicked.connect(lambda: self.retry_probe_requested.emit(address))
        self._reconnect_button = QPushButton("再接続")
        self._reconnect_button.clicked.connect(lambda: self.reconnect_requested.emit(address))
        self._close_button = QPushButton("閉じる")
        self._close_button.clicked.connect(lambda: self.close_requested.emit(address))
        self._banner = QWidget()
        banner = QHBoxLayout(self._banner)
        banner.setContentsMargins(0, 0, 0, 0)
        banner.addWidget(self._banner_text, 1)
        for button in (self._retry_button, self._reconnect_button, self._close_button):
            banner.addWidget(button)

        # REQ-UI-001: Diagnostics and OTA. Diagnostics is, from the top, the
        # recording controls, the charts and the Characteristic table.
        self.table = CharacteristicTable(reduce_motion=reduce_motion)
        self.table.set_status_callback(status)
        self.recording_bar = RecordingBar()
        self.recording_bar.save_requested.connect(self.save_csv)
        self.recording_bar.auto_toggled.connect(self.toggle_auto)
        self.charts = ChartsRow()
        self.charts.zoom_requested.connect(self.zoom)
        self.charts.threshold_clicked.connect(self.edit_threshold)
        self.zoom_view = ZoomView()
        self.zoom_view.set_axis(time_axis.get())
        self.zoom_view.back_requested.connect(self.unzoom)
        self.zoom_view.threshold_clicked.connect(self.edit_threshold)
        self.zoom_view.axis_changed.connect(self._axis_changed)
        overview = QWidget()
        overview_layout = QVBoxLayout(overview)
        overview_layout.setContentsMargins(0, 0, 0, 0)
        overview_layout.addWidget(self.charts)
        overview_layout.addWidget(self.table, 1)
        self.diagnostics_stack = QStackedWidget()
        self.diagnostics_stack.addWidget(overview)
        self.diagnostics_stack.addWidget(self.zoom_view)
        self._overview = overview
        diagnostics = QWidget()
        diagnostics_layout = QVBoxLayout(diagnostics)
        diagnostics_layout.setContentsMargins(0, 0, 0, 0)
        diagnostics_layout.addWidget(self.recording_bar)
        diagnostics_layout.addWidget(self.diagnostics_stack, 1)
        self.ota_view = OtaView()
        self.ota_view.set_status_callback(status)
        self.tabs = QTabWidget()
        self.tabs.addTab(diagnostics, "Diagnostics")
        self.tabs.addTab(self.ota_view, "OTA")
        self.tabs.setDocumentMode(True)
        theme.style(self.tabs, _tabs_style)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._banner)
        layout.addWidget(self.tabs, 1)
        self._banner.hide()

    @property
    def bound(self) -> bool:
        return self._bound

    # ---- charts and recording ----

    @property
    def zoomed(self) -> bool:
        return self.diagnostics_stack.currentWidget() is self.zoom_view

    def refresh_recording(self) -> None:
        """New rows were recorded: redraw what is on screen."""
        r, a = self._recording, self.address
        self.recording_bar.show_state(r.info(a), r.auto_on(a), r.auto_info(a))
        started = r.started_at(a)
        if self.zoomed and self.zoom_view.key is not None:
            chart = r.chart(a, self.zoom_view.key)
            if chart is not None:
                self.zoom_view.show_chart(chart, started, r.row_count(a))
        else:
            self.charts.show_charts(r.charts(a), started)

    def zoom(self, key: str) -> None:
        """REQ-DIA-003: one chart over the whole recording."""
        chart = self._recording.chart(self.address, key)
        if chart is None:
            return
        self.diagnostics_stack.setCurrentWidget(self.zoom_view)
        self.zoom_view.show_chart(
            chart, self._recording.started_at(self.address), self._recording.row_count(self.address)
        )
        bar = self.zoom_view.scroll.horizontalScrollBar()
        bar.setValue(bar.maximum())
        self.zoom_view.setFocus()

    def unzoom(self) -> None:
        self.diagnostics_stack.setCurrentWidget(self._overview)
        self.refresh_recording()

    def edit_threshold(self, key: str) -> None:
        """REQ-DIA-004: the threshold line leads to its write field."""
        if not key:
            return
        self.unzoom()
        self.table.focus_row(key)

    def _axis_changed(self, axis: TimeAxis) -> None:
        self._time_axis.set(axis)
        self.refresh_recording()

    def set_axis(self, axis: TimeAxis) -> None:
        """REQ-LOG-005: the time display was changed elsewhere (the BLE log, or
        another device's enlarged view)."""
        self.zoom_view.set_axis(axis)
        self.refresh_recording()

    def save_csv(self) -> None:
        """REQ-REC-001."""
        name, _ = self._recording.csv(self.address)
        path = self._ask_save_path(name)
        if path is None:
            return
        try:
            message = self._recording.save_csv(self.address, path)
        except OSError as exc:
            message = f"保存できませんでした: {exc}"
        self.recording_bar.message.setText(message)
        self._status(message)

    def toggle_auto(self, on: bool) -> None:
        """REQ-REC-010."""
        r, a = self._recording, self.address
        try:
            message = r.start_auto(a) if on else r.stop_auto(a)
        except OSError as exc:
            message = f"自動記録を開始できませんでした: {exc}"
        if message:
            self._status(message)
        self.refresh_recording()

    def tab_name(self) -> str:
        return self.tabs.tabText(self.tabs.currentIndex())

    def set_filter(self, query: str) -> None:
        self.table.set_filter(query)

    def open_tab(self, tab: Tab) -> None:
        index = {Tab.DIAGNOSTICS: 0, Tab.OTA: 1}[tab]
        self.tabs.setCurrentIndex(index)

    def update_state(self, row: DeviceViewModel) -> None:
        """Follow the session: banner, and rebinding around a reconnect."""
        self._row = row
        self._show_banner(row)
        writable = row.connected and not row.read_only  # REQ-WRT-002
        self.table.set_writable(writable, ota_active=row.ota_active)  # REQ-DIA-036
        self.ota_view.set_state(writable=writable, ota_active=row.ota_active)
        self._close_button.setEnabled(not row.ota_active)
        if row.reconnecting and self._bound:
            # The old link and its Notify subscriptions are gone; the last
            # values stay on screen (REQ-CON-022).
            asyncio.ensure_future(self.detach())
        elif row.connected and not self._bound:
            asyncio.ensure_future(self.bind())

    async def bind(self) -> None:
        if self._bound:
            return
        self._bound = True
        characteristics, ota = self._presenters
        await self.table.bind(characteristics())
        if not self.ota_view.bound:  # one per session, kept across reconnects
            await self.ota_view.bind(ota())

    async def detach(self) -> None:
        if not self._bound:
            return
        self._bound = False
        await self.table.detach()  # OTA keeps its tab through the reboot (REQ-OTA-006)

    async def unbind(self) -> None:
        if self._bound:
            self._bound = False
            await self.table.unbind()
        await self.ota_view.unbind()

    def _show_banner(self, row: DeviceViewModel) -> None:
        text, error, buttons = "", False, ()
        if row.lost:  # REQ-CON-021
            text = (
                "再接続できませんでした。電源と距離を確認してください。表示中の値は切断前のものです"
            )
            error, buttons = True, (self._reconnect_button, self._close_button)
        elif row.reconnecting:  # REQ-CON-022
            text = f"{row.status}。表示中の値は切断前のものです"
        elif row.read_only:  # REQ-CON-012
            text = (
                "読み取りのみ: 暗号化を確立できなかったため、書き込みできません。"
                "暗号化を再試行できます"
            )
            buttons = (self._retry_button,)
        self._banner_text.setText(text)
        theme.style(self._banner, lambda p: _banner_style(p, error))
        for button in (self._retry_button, self._reconnect_button, self._close_button):
            button.setVisible(button in buttons)
        self._banner.setVisible(bool(text))
