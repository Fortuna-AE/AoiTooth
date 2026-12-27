"""One connected device's side of the window: a state banner and its own tabs.

The window keeps one of these per device with a session, so switching the viewed
device keeps each device's screen, input included (REQ-CON-002). Binds to presenters
only. Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import asyncio
from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget

from ...adapters.presenters.characteristic_presenter import CharacteristicPresenter
from ...adapters.presenters.device_presenter import DeviceViewModel
from ...adapters.presenters.ota_presenter import OtaPresenter
from ...adapters.presenters.screen_presenter import Tab
from .characteristic_table import CharacteristicTable
from .ota_view import OtaView

_NOTICE_STYLE = "background: #fff4e5; color: #8a5300; padding: 6px; border-radius: 4px;"
_ERROR_STYLE = "background: #fdecea; color: #b3261e; padding: 6px; border-radius: 4px;"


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
        reduce_motion: bool = False,
    ) -> None:
        super().__init__()
        self.address = address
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

        # REQ-UI-001: Diagnostics (the Characteristic table) and OTA.
        self.table = CharacteristicTable(reduce_motion=reduce_motion)
        self.table.set_status_callback(status)
        self.ota_view = OtaView()
        self.ota_view.set_status_callback(status)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.table, "Diagnostics")
        self.tabs.addTab(self.ota_view, "OTA")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._banner)
        layout.addWidget(self.tabs, 1)
        self._banner.hide()

    @property
    def bound(self) -> bool:
        return self._bound

    def open_tab(self, tab: Tab) -> None:
        index = {Tab.DIAGNOSTICS: 0, Tab.OTA: 1}[tab]
        self.tabs.setCurrentIndex(index)

    def update_state(self, row: DeviceViewModel) -> None:
        """Follow the session: banner, and rebinding around a reconnect."""
        self._row = row
        self._show_banner(row)
        self.table.set_writable(row.connected and not row.read_only)  # REQ-WRT-002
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
        await self.ota_view.bind(ota())

    async def detach(self) -> None:
        if not self._bound:
            return
        self._bound = False
        await self.table.detach()
        await self.ota_view.unbind()

    async def unbind(self) -> None:
        if not self._bound:
            return
        self._bound = False
        await self.table.unbind()
        await self.ota_view.unbind()

    def _show_banner(self, row: DeviceViewModel) -> None:
        text, style, buttons = "", _NOTICE_STYLE, ()
        if row.lost:  # REQ-CON-021
            text = (
                "再接続できませんでした。電源と距離を確認してください。表示中の値は切断前のものです"
            )
            style, buttons = _ERROR_STYLE, (self._reconnect_button, self._close_button)
        elif row.reconnecting:  # REQ-CON-022
            text = f"{row.status}。表示中の値は切断前のものです"
        elif row.read_only:  # REQ-CON-012
            text = (
                "読み取りのみ: 暗号化を確立できなかったため、書き込みできません。"
                "暗号化を再試行できます"
            )
            buttons = (self._retry_button,)
        self._banner_text.setText(text)
        self._banner.setStyleSheet(f"QLabel {{ {style} }}")
        for button in (self._retry_button, self._reconnect_button, self._close_button):
            button.setVisible(button in buttons)
        self._banner.setVisible(bool(text))
