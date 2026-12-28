"""Main window: the icon rail on the left; on the right, the breadcrumb bar, the page
(the device index, or one device's page) and the BLE log under it; the status badge
floats above the log (REQ-UI-001).

Binds to presenters only — never touches a use case or port directly. Requirement IDs
refer to ``docs/20-requirements/requirements.md``.
"""

import asyncio
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.device_presenter import DeviceViewModel
from ...adapters.presenters.recording_presenter import TimeAxis
from ...adapters.presenters.screen_presenter import Page, RightPane, ScreenPresenter
from ...application.ble_log import Level, LogEntry
from ...domain.errors import InvalidTransitionError
from ...infrastructure.container import Container
from . import theme
from .advertisement_view import AdvertisementView
from .device_list import DeviceIndex
from .device_view import DeviceView
from .log_pane import LogPane
from .report_dialog import ReportDialog
from .shell import Badge, NavRail, PageHeader, TopBar

# REQ-UI-002; Qt maps Ctrl to ⌘ on macOS.
PAGE_TOGGLE_KEY = QKeySequence("Ctrl+\\")


class MainWindow(QMainWindow):
    def __init__(self, container: Container) -> None:
        super().__init__()
        self._container = container
        self._devices = container.device_presenter
        self._recording = container.recording_presenter
        self._screen = ScreenPresenter()
        self._views: dict[str, DeviceView] = {}
        self._message = ""

        self.setWindowTitle("ble-diag-console")
        self.resize(1100, 760)

        # The device index page.
        self.list_panel = DeviceIndex()
        self.list_panel.scan_requested.connect(lambda: asyncio.ensure_future(self.scan()))
        self.list_panel.selected.connect(self.select)
        self.list_panel.connect_requested.connect(
            lambda a: asyncio.ensure_future(self.connect_device(a))
        )
        self.list_panel.disconnect_requested.connect(
            lambda a: asyncio.ensure_future(self.disconnect_device(a))
        )
        self.list_panel.close_requested.connect(
            lambda a: asyncio.ensure_future(self.disconnect_device(a))
        )

        # The device page: its heading, then the advertisement or the device's tabs.
        self.device_header = PageHeader()
        self.device_header.button.clicked.connect(self._device_button_clicked)
        self._placeholder = QLabel("スキャンして、デバイスを選んでください")
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme.style(self._placeholder, lambda p: f"color: {p.mute};")
        self.advertisement_view = AdvertisementView(show_title=False)
        self.advertisement_view.save_previous_requested.connect(self._save_previous)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._placeholder)
        self.stack.addWidget(self.advertisement_view)
        self.device_page = QWidget()
        device_layout = QVBoxLayout(self.device_page)
        device_layout.setContentsMargins(40, 20, 40, 8)
        device_layout.addWidget(self.device_header)
        device_layout.addWidget(self.stack, 1)

        self.pages = QStackedWidget()
        self.pages.addWidget(self.list_panel)
        self.pages.addWidget(self.device_page)
        page_host = QWidget()
        host_layout = QVBoxLayout(page_host)
        host_layout.setContentsMargins(0, 0, 0, 0)
        host_layout.addWidget(self.pages)
        self.badge = Badge(page_host)  # REQ-UI-005: floats above the BLE log

        # REQ-UI-001: the BLE log spans the width under the page.
        self.log_pane = LogPane(
            container.log_presenter,
            level=container.log_level,
            axis=container.time_axis.get(),
            ask_save_path=lambda name: self.ask_path(name, "BLE ログを保存", "テキスト (*.txt)"),
        )
        self.log_pane.axis_changed.connect(container.time_axis.set)
        container.time_axis.subscribe(self._on_axis)
        container.log_presenter.subscribe(self._on_log_entry)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.addWidget(page_host)
        self.splitter.addWidget(self.log_pane)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setSizes([560, 180])

        self.top = TopBar()
        self.top.home_requested.connect(self.show_index)
        self.top.search.textChanged.connect(self._filter)

        self.rail = NavRail()
        self.rail.devices.clicked.connect(self.show_index)
        self.rail.device.clicked.connect(self.show_device)
        self.log_button = self.rail.log
        self.log_button.setChecked(True)
        self.log_button.toggled.connect(self.show_log)
        self.report_button = self.rail.report
        self.report_button.clicked.connect(lambda: self.open_report())

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self.top)
        right_layout.addWidget(self.splitter, 1)
        central = QWidget()
        body = QHBoxLayout(central)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.rail)
        body.addWidget(right, 1)
        self.setCentralWidget(central)

        QShortcut(PAGE_TOGGLE_KEY, self, activated=self.toggle_page)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self._focus_search)
        self._devices.subscribe(self._on_device_changed)
        self._devices.subscribe_advertisements(self._on_advertisement)
        self._recording.subscribe(self._on_recorded)
        self.list_panel.set_rows([], self._devices.hint(), scanning=False)
        self._refresh()
        self.say("デバイス未接続")

    # ---- actions ----

    async def scan(self) -> None:
        self.say("スキャン中…", busy=True)
        self.list_panel.set_scanning(True, "スキャン中…")
        try:
            rows = await self._devices.scan()
        except Exception as exc:
            self.list_panel.set_scanning(False, self._devices.hint())
            self.say(f"スキャンに失敗しました: {exc}")
            return
        self.list_panel.set_rows(rows, self._devices.hint(), scanning=False)
        self._refresh()
        if rows:
            self.say(f"{len(rows)} 台のデバイスが見つかりました")
        else:
            self.say("デバイスが見つかりませんでした。電源と距離を確認してください")

    def select(self, address: str) -> None:
        """Open a device's page from its row."""
        self.top.search.clear()
        self._screen.select(address)
        self.list_panel.set_viewed(address)
        self._refresh()

    def show_index(self) -> None:
        self.top.search.clear()
        self._screen.show_index()
        self._refresh()

    def toggle_page(self) -> None:
        """REQ-UI-002: the shortcut goes between the index and the viewed device's page."""
        self.top.search.clear()
        self._screen.toggle_page()
        self._refresh()

    def show_device(self) -> None:
        """The rail's 「デバイス」: back to the viewed device's page."""
        address = self._screen.screen.viewed
        if address is not None:
            self.select(address)

    def _focus_search(self) -> None:
        self.top.search.setFocus()
        self.top.search.selectAll()

    def _filter(self, query: str) -> None:
        if self._screen.screen.page is Page.INDEX:
            self.list_panel.set_filter(query)
            return
        view = self._views.get(self._screen.screen.viewed or "")
        if view is not None:
            view.set_filter(query)

    async def connect_device(self, address: str) -> None:
        row = self._devices.device(address)
        label = row.label if row else address
        self.say(f"{label} に接続中…", busy=True)
        try:
            await self._devices.connect(address)
        except Exception as exc:
            self.say(f"{label} に接続できませんでした: {exc}")
            return
        view = self._view_for(address)
        tab = self._screen.user_connected(address)  # REQ-CON-004
        view.open_tab(tab)
        self.top.search.clear()
        self.list_panel.set_viewed(address)
        self._refresh()
        await view.bind()
        row = self._devices.device(address)
        if row is not None:
            view.update_state(row)
        self.say(f"{label} に接続しました")

    async def disconnect_device(self, address: str) -> None:
        try:
            await self._devices.disconnect(address)
        except InvalidTransitionError:
            self.say("OTA の間は切断できません")
            return
        self.say("切断しました")  # a stopped auto-recording is told by the BLE log

    async def reconnect_device(self, address: str) -> None:
        await self._devices.reconnect(address)

    async def retry_probe(self, address: str) -> None:
        ok = await self._devices.retry_probe(address)
        self.say("暗号化を確立しました。書き込みできます" if ok else "暗号化を確立できませんでした")

    def ask_path(self, suggested: str, title: str, kind: str) -> Path | None:
        """Where to save a file; tests replace this to skip the dialog."""
        path, _ = QFileDialog.getSaveFileName(self, title, str(Path.home() / suggested), kind)
        return Path(path) if path else None

    def ask_save_path(self, suggested: str) -> Path | None:
        return self.ask_path(suggested, "CSV で保存", "CSV (*.csv)")

    def show_log(self, visible: bool) -> None:
        """REQ-UI-005: the BLE log's show / hide button, on the rail."""
        self.log_pane.setVisible(visible)
        if visible:
            self.log_button.dot.hide()
            bar = self.log_pane.view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def open_report(self) -> ReportDialog:
        """REQ-RPT-001: about the viewed device, connected or not (REQ-RPT-003)."""
        dialog = ReportDialog(
            self._container.report_presenter,
            self._screen.screen.viewed,
            ask_save_path=lambda name: self.ask_path(name, "不具合報告を保存", "zip (*.zip)"),
            parent=self,
        )
        dialog.accepted.connect(lambda: self.say(dialog.saved_message))
        dialog.open()
        return dialog

    def _save_previous(self) -> None:
        """REQ-REC-003: save the last connection's recording from the advertisement view."""
        address = self._screen.screen.viewed
        if address is None:
            return
        name, _ = self._recording.csv(address)
        path = self.ask_save_path(name)
        if path is None:
            return
        try:
            message = self._recording.save_csv(address, path)
        except OSError as exc:
            message = f"保存できませんでした: {exc}"
        self.advertisement_view.previous_message.setText(message)
        self.say(message)

    def _on_axis(self, axis: TimeAxis) -> None:
        """REQ-LOG-005: one time display for the BLE log and every enlarged chart."""
        self.log_pane.set_axis(axis)
        for view in self._views.values():
            view.set_axis(axis)

    def _on_recorded(self, address: str) -> None:
        view = self._views.get(address)
        if view is not None and self._screen.is_viewed(address):
            view.refresh_recording()

    def say(self, text: str, *, busy: bool = False) -> None:
        """REQ-UI-005: the result of the last operation, as a sentence, on the badge."""
        self._message = text
        self.badge.show_state(self.list_panel.connected_count(), text, busy=busy)

    def status_message(self) -> str:
        return self._message

    def _on_log_entry(self, entry: LogEntry) -> None:
        """REQ-UI-005: an ERROR while the log is hidden marks the log's rail button."""
        if entry.level is Level.ERROR and not self.log_pane.isVisible():
            self.log_button.dot.show()

    # ---- session and advertisement updates ----

    def _on_device_changed(self, row: DeviceViewModel) -> None:
        # Only this device's row and view change; the viewed screen is not rebuilt
        # for another device (REQ-CON-002).
        self.list_panel.update_row(row)
        self.badge.show_state(self.list_panel.connected_count(), self._message)
        view = self._views.get(row.address)
        if view is not None:
            if row.has_session:
                view.update_state(row)
            else:
                self._drop_view(view)
        if self._screen.is_viewed(row.address):
            self._refresh()
            if row.lost:
                self.say(f"{row.label} に再接続できませんでした。電源と距離を確認してください")

    def _on_advertisement(self, row: DeviceViewModel) -> None:
        self.list_panel.update_rssi(row)
        if self._screen.is_viewed(row.address) and not row.has_session:
            adv = self._devices.advertisement(row.address)
            if adv is not None:
                self.advertisement_view.show_advertisement(adv)

    # ---- the device page ----

    def _view_for(self, address: str) -> DeviceView:
        view = self._views.get(address)
        if view is None:
            c = self._container
            view = DeviceView(
                address,
                characteristics=lambda: c.new_characteristic_presenter(address),
                ota=lambda: c.new_ota_presenter(address),
                status=self.say,
                recording=c.recording_presenter,
                time_axis=c.time_axis,
                ask_save_path=lambda name: self.ask_save_path(name),
                reduce_motion=c.reduce_motion,
            )
            view.reconnect_requested.connect(
                lambda a: asyncio.ensure_future(self.reconnect_device(a))
            )
            view.close_requested.connect(lambda a: asyncio.ensure_future(self.disconnect_device(a)))
            view.retry_probe_requested.connect(lambda a: asyncio.ensure_future(self.retry_probe(a)))
            view.tabs.currentChanged.connect(lambda _i: self._refresh_crumb())
            self._views[address] = view
            self.stack.addWidget(view)
        return view

    def _drop_view(self, view: DeviceView) -> None:
        del self._views[view.address]
        self.stack.removeWidget(view)

        async def dispose() -> None:
            await view.unbind()
            view.deleteLater()

        asyncio.ensure_future(dispose())

    def _refresh(self) -> None:
        page = self._screen.screen.page
        address = self._screen.screen.viewed
        self.log_pane.set_viewed(address)  # REQ-LOG-004
        row = self._devices.device(address) if address else None
        self.rail.set_current(index=page is Page.INDEX, device_name=row.label if row else None)
        if page is Page.INDEX:
            self.pages.setCurrentWidget(self.list_panel)
            self._refresh_crumb()
            return
        self.pages.setCurrentWidget(self.device_page)
        pane = self._screen.right_pane(has_session=bool(row and row.has_session))
        if pane is RightPane.DEVICE and address in self._views:
            self.stack.setCurrentWidget(self._views[address])
            self._views[address].refresh_recording()
        elif pane is RightPane.ADVERTISEMENT and address is not None:
            adv = self._devices.advertisement(address)
            if adv is not None:
                self.advertisement_view.show_advertisement(adv)
            self.advertisement_view.show_previous(self._recording.previous_info(address))
            self.stack.setCurrentWidget(self.advertisement_view)
        else:
            self.stack.setCurrentWidget(self._placeholder)
        self._show_header(row)
        self._refresh_crumb()

    def _show_header(self, row: DeviceViewModel | None) -> None:
        """The device page's heading: name, state, and its connect / disconnect button."""
        header = self.device_header
        header.setVisible(row is not None)
        if row is None:
            return
        header.title.setText(row.label)
        if row.has_session:
            parts = [row.status] + ([row.security] if row.security else [])
        else:
            parts = ["未接続"] + ([row.rssi] if row.rssi else [])
        tone = "green" if row.connected else "red" if row.lost else "mute"
        color = getattr(theme.current(), tone)
        first = f'<span style="color:{color}">{parts[0]}</span>'
        header.sub.setText(" · ".join([first, *parts[1:], row.address]))
        header.button.setText("閉じる" if row.lost else "切断" if row.has_session else "接続")
        header.button.setEnabled(not row.ota_active)  # REQ-CON-024, REQ-OTA-010
        header.button.setToolTip("OTA の間は切断できません" if row.ota_active else "")

    def _refresh_crumb(self) -> None:
        address = self._screen.screen.viewed
        if self._screen.screen.page is Page.INDEX or address is None:
            self.top.show_index()
            return
        row = self._devices.device(address)
        view = self._views.get(address)
        tab = view.tab_name() if view is not None and self.stack.currentWidget() is view else ""
        self.top.show_device(row.label if row else address, tab)

    def _device_button_clicked(self) -> None:
        address = self._screen.screen.viewed
        row = self._devices.device(address) if address else None
        if row is None:
            return
        if row.has_session:
            asyncio.ensure_future(self.disconnect_device(row.address))
        else:
            asyncio.ensure_future(self.connect_device(row.address))

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override, not snake_case
        asyncio.ensure_future(self._devices.shutdown())
        super().closeEvent(event)
