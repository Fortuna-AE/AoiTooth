"""One connected device's side of the window: a state banner and its own tabs.

The window keeps one of these per device with a session, so switching the viewed
device keeps each device's screen, input included (REQ-CON-002). Binds to presenters
only. Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import asyncio
from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget

from ...adapters.presenters.device_presenter import DeviceViewModel
from ...adapters.presenters.diagnostics_presenter import DiagnosticsPresenter
from ...adapters.presenters.ota_presenter import OtaPresenter
from ...adapters.presenters.screen_presenter import Tab
from ...adapters.presenters.settings_presenter import SettingsPresenter
from .diagnostics_view import DiagnosticsView
from .ota_view import OtaView
from .settings_view import SettingsView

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
        diagnostics: Callable[[], DiagnosticsPresenter],
        settings: Callable[[], SettingsPresenter],
        ota: Callable[[], OtaPresenter],
        status: Callable[[str], None],
    ) -> None:
        super().__init__()
        self.address = address
        self._presenters = (diagnostics, settings, ota)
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

        self.diagnostics_view = DiagnosticsView()
        self.settings_view = SettingsView()
        self.settings_view.set_status_callback(status)
        self.ota_view = OtaView()
        self.ota_view.set_status_callback(status)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.diagnostics_view, "Diagnostics")
        self.tabs.addTab(self.settings_view, "Settings")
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
        index = {Tab.DIAGNOSTICS: 0, Tab.SETTINGS: 1, Tab.OTA: 2}[tab]
        self.tabs.setCurrentIndex(index)

    def update_state(self, row: DeviceViewModel) -> None:
        """Follow the session: banner, and rebinding around a reconnect."""
        self._row = row
        self._show_banner(row)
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
        diagnostics, settings, ota = self._presenters
        await self.diagnostics_view.bind(diagnostics())
        await self.settings_view.bind(settings())
        await self.ota_view.bind(ota())

    async def detach(self) -> None:
        if not self._bound:
            return
        self._bound = False
        await self.diagnostics_view.detach()
        await self.settings_view.detach()
        await self.ota_view.unbind()

    async def unbind(self) -> None:
        if not self._bound:
            return
        self._bound = False
        await self.diagnostics_view.unbind()
        await self.settings_view.unbind()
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
