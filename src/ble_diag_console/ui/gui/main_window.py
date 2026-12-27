"""Main window: device list on the left, the viewed device on the right.

Binds to presenters only — never touches a use case or port directly. Requirement IDs
refer to ``docs/20-requirements/requirements.md``. The BLE log and the bug-report
button of REQ-UI-001 / REQ-UI-005 come with the BLE log work.
"""

import asyncio

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.device_presenter import DeviceViewModel
from ...adapters.presenters.screen_presenter import RightPane, ScreenPresenter
from ...domain.errors import InvalidTransitionError
from ...infrastructure.container import Container
from .advertisement_view import AdvertisementView
from .device_list import DeviceListPanel
from .device_view import DeviceView

# REQ-UI-002; Qt maps Ctrl to ⌘ on macOS.
LIST_TOGGLE_KEY = QKeySequence("Ctrl+\\")


class MainWindow(QMainWindow):
    def __init__(self, container: Container) -> None:
        super().__init__()
        self._container = container
        self._devices = container.device_presenter
        self._screen = ScreenPresenter()
        self._views: dict[str, DeviceView] = {}

        self.setWindowTitle("ble-diag-console")
        self.resize(1100, 700)

        self.list_panel = DeviceListPanel()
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
        self.list_panel.installEventFilter(self)

        # Top row of the right side: list toggle, and the viewed device while the list
        # is hidden (REQ-UI-003).
        self.toggle_button = QPushButton("☰")
        self.toggle_button.setToolTip(
            "デバイス一覧の表示・非表示（"
            + LIST_TOGGLE_KEY.toString(QKeySequence.SequenceFormat.NativeText)
            + "）"
        )
        self.toggle_button.clicked.connect(self.toggle_list)
        self.toggle_button.installEventFilter(self)
        self.viewed_label = QLabel()
        self.viewed_button = QPushButton("切断")
        self.viewed_button.clicked.connect(self._viewed_button_clicked)
        top = QHBoxLayout()
        top.addWidget(self.toggle_button)
        top.addWidget(self.viewed_label, 1)
        top.addWidget(self.viewed_button)

        self._placeholder = QLabel("スキャンして、デバイスを選んでください")
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet("color: #888888;")
        self.advertisement_view = AdvertisementView()
        self.stack = QStackedWidget()
        self.stack.addWidget(self._placeholder)
        self.stack.addWidget(self.advertisement_view)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(6, 6, 6, 6)
        right_layout.addLayout(top)
        right_layout.addWidget(self.stack, 1)

        self._central = QWidget()
        self._body = QHBoxLayout(self._central)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(0)
        self._divider = QFrame()
        self._divider.setFrameShape(QFrame.Shape.VLine)
        self._body.addWidget(self.list_panel)
        self._body.addWidget(self._divider)
        self._body.addWidget(right, 1)
        self.setCentralWidget(self._central)

        QShortcut(LIST_TOGGLE_KEY, self, activated=self.toggle_list)
        self._devices.subscribe(self._on_device_changed)
        self._devices.subscribe_advertisements(self._on_advertisement)
        self.list_panel.set_rows([], self._devices.hint(), scanning=False)
        self._refresh_right()
        self.say("デバイス未接続")

    # ---- actions ----

    async def scan(self) -> None:
        self.say("スキャン中…")
        self.list_panel.set_scanning(True, "スキャン中…")
        try:
            rows = await self._devices.scan()
        except Exception as exc:
            self.list_panel.set_scanning(False, self._devices.hint())
            self.say(f"スキャンに失敗しました: {exc}")
            return
        self.list_panel.set_rows(rows, self._devices.hint(), scanning=False)
        self._refresh_right()
        if rows:
            self.say(f"{len(rows)} 台のデバイスが見つかりました")
        else:
            self.say("デバイスが見つかりませんでした。電源と距離を確認してください")

    def select(self, address: str) -> None:
        self._screen.select(address)
        self.list_panel.set_viewed(address)
        self._refresh_right()

    async def connect_device(self, address: str) -> None:
        row = self._devices.device(address)
        label = row.label if row else address
        self.say(f"{label} に接続中…")
        try:
            await self._devices.connect(address)
        except Exception as exc:
            self.say(f"{label} に接続できませんでした: {exc}")
            return
        view = self._view_for(address)
        tab = self._screen.user_connected(address)  # REQ-CON-004
        view.open_tab(tab)
        self.list_panel.set_viewed(address)
        self._refresh_right()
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
        self.say("切断しました")

    async def reconnect_device(self, address: str) -> None:
        await self._devices.reconnect(address)

    async def retry_probe(self, address: str) -> None:
        ok = await self._devices.retry_probe(address)
        self.say("暗号化を確立しました。書き込みできます" if ok else "暗号化を確立できませんでした")

    def toggle_list(self) -> None:
        visible = self._screen.toggle_list()
        if visible:
            if self._body.indexOf(self.list_panel) < 0:
                self._body.insertWidget(0, self.list_panel)
            self.list_panel.show()
            self._divider.show()
        else:
            self._body.removeWidget(self.list_panel)
            self.list_panel.hide()
            self._divider.hide()
        self._refresh_right()

    def say(self, text: str) -> None:
        """REQ-UI-005: the result of the last operation, as a sentence."""
        self.statusBar().showMessage(text)

    # ---- session and advertisement updates ----

    def _on_device_changed(self, row: DeviceViewModel) -> None:
        # Only this device's row and view change; the viewed screen is not rebuilt
        # for another device (REQ-CON-002).
        self.list_panel.update_row(row)
        view = self._views.get(row.address)
        if view is not None:
            if row.has_session:
                view.update_state(row)
            else:
                self._drop_view(view)
        if self._screen.is_viewed(row.address):
            self._refresh_right()
            if row.lost:
                self.say(f"{row.label} に再接続できませんでした。電源と距離を確認してください")

    def _on_advertisement(self, row: DeviceViewModel) -> None:
        self.list_panel.update_rssi(row)
        if self._screen.is_viewed(row.address) and not row.has_session:
            adv = self._devices.advertisement(row.address)
            if adv is not None:
                self.advertisement_view.show_advertisement(adv)

    # ---- right side ----

    def _view_for(self, address: str) -> DeviceView:
        view = self._views.get(address)
        if view is None:
            c = self._container
            view = DeviceView(
                address,
                diagnostics=lambda: c.new_diagnostics_presenter(address),
                settings=lambda: c.new_settings_presenter(address),
                ota=lambda: c.new_ota_presenter(address),
                status=self.say,
            )
            view.reconnect_requested.connect(
                lambda a: asyncio.ensure_future(self.reconnect_device(a))
            )
            view.close_requested.connect(lambda a: asyncio.ensure_future(self.disconnect_device(a)))
            view.retry_probe_requested.connect(lambda a: asyncio.ensure_future(self.retry_probe(a)))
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

    def _refresh_right(self) -> None:
        address = self._screen.screen.viewed
        row = self._devices.device(address) if address else None
        pane = self._screen.right_pane(has_session=bool(row and row.has_session))
        if pane is RightPane.DEVICE and address in self._views:
            self.stack.setCurrentWidget(self._views[address])
        elif pane is RightPane.ADVERTISEMENT and address is not None:
            adv = self._devices.advertisement(address)
            if adv is not None:
                self.advertisement_view.show_advertisement(adv)
            self.stack.setCurrentWidget(self.advertisement_view)
        else:
            self.stack.setCurrentWidget(self._placeholder)
        # REQ-UI-003: with the list hidden, the top row names the viewed device.
        show_device = not self._screen.screen.list_visible and pane is RightPane.DEVICE
        self.viewed_label.setVisible(bool(show_device))
        self.viewed_button.setVisible(bool(show_device))
        if show_device and row is not None:
            self.viewed_label.setText(f"<b>{row.label}</b>　{row.status}")
            self.viewed_button.setText("閉じる" if row.lost else "切断")

    def _viewed_button_clicked(self) -> None:
        address = self._screen.screen.viewed
        if address is not None:
            asyncio.ensure_future(self.disconnect_device(address))

    # ---- REQ-UI-002: peek at the hidden list ----

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # Qt override
        if not self._screen.screen.list_visible:
            if watched is self.toggle_button and event.type() == QEvent.Type.Enter:
                self._peek_list()
            elif watched is self.list_panel and event.type() == QEvent.Type.Leave:
                self.list_panel.hide()
        return super().eventFilter(watched, event)

    def _peek_list(self) -> None:
        panel = self.list_panel
        panel.setParent(self._central)
        panel.setAutoFillBackground(True)
        top = self.toggle_button.mapTo(self._central, self.toggle_button.rect().bottomLeft())
        width = max(panel.minimumWidth(), panel.sizeHint().width())
        panel.setGeometry(0, top.y(), width, self._central.height() - top.y())
        panel.show()
        panel.raise_()

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override, not snake_case
        asyncio.ensure_future(self._devices.shutdown())
        super().closeEvent(event)
