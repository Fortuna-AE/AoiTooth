"""Main window: connection bar + tab switcher.

Diagnostics, Settings and OTA are all live now. Binds to presenters only —
never touches a use case or port directly.
"""

import asyncio

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.device_presenter import DeviceViewModel
from ...infrastructure.container import Container
from .diagnostics_view import DiagnosticsView
from .ota_view import OtaView
from .settings_view import SettingsView

_DISCONNECTED_STYLE = "color: #999999;"
_CONNECTED_STYLE = "color: #2e7d32; font-weight: bold;"


class MainWindow(QMainWindow):
    def __init__(self, container: Container) -> None:
        super().__init__()
        self._container = container
        self._devices: list[DeviceViewModel] = []

        self.setWindowTitle("ble-diag-console")
        self.resize(960, 640)

        self._status_label = QLabel("○ 未接続")
        self._status_label.setStyleSheet(_DISCONNECTED_STYLE)

        self._security_label = QLabel("")
        self._security_label.setStyleSheet("color: #666666;")

        self._device_combo = QComboBox()
        self._device_combo.setPlaceholderText("デバイスを選択...")
        self._device_combo.setEnabled(False)

        self._scan_button = QPushButton("Scan")
        self._connect_button = QPushButton("Connect")
        self._connect_button.setEnabled(False)
        self._disconnect_button = QPushButton("Disconnect")
        self._disconnect_button.setEnabled(False)

        self._scan_button.clicked.connect(lambda: asyncio.ensure_future(self._scan()))
        self._connect_button.clicked.connect(lambda: asyncio.ensure_future(self._connect()))
        self._disconnect_button.clicked.connect(lambda: asyncio.ensure_future(self._disconnect()))

        top_bar = QHBoxLayout()
        top_bar.addWidget(self._status_label)
        top_bar.addWidget(self._security_label)
        top_bar.addWidget(self._device_combo, 1)
        top_bar.addWidget(self._scan_button)
        top_bar.addWidget(self._connect_button)
        top_bar.addWidget(self._disconnect_button)

        self._diagnostics_view = DiagnosticsView()
        self._settings_view = SettingsView()
        self._settings_view.set_status_callback(self.statusBar().showMessage)
        self._ota_view = OtaView()
        self._ota_view.set_status_callback(self.statusBar().showMessage)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._diagnostics_view, "Diagnostics")
        self._tabs.addTab(self._settings_view, "Settings")
        self._tabs.addTab(self._ota_view, "OTA")

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addLayout(top_bar)
        layout.addWidget(self._tabs)
        self.setCentralWidget(central)

        self.statusBar().showMessage("デバイス未接続")

    async def _scan(self) -> None:
        self._scan_button.setEnabled(False)
        self.statusBar().showMessage("スキャン中...")
        try:
            self._devices = await self._container.device_presenter.scan()
        except Exception as exc:
            self.statusBar().showMessage(f"スキャン失敗: {exc}")
            return
        finally:
            self._scan_button.setEnabled(True)

        self._device_combo.clear()
        self._device_combo.addItems([device.label for device in self._devices])
        has_devices = bool(self._devices)
        self._device_combo.setEnabled(has_devices)
        self._connect_button.setEnabled(has_devices)
        self.statusBar().showMessage(f"{len(self._devices)} 件のデバイスを検出")

    async def _connect(self) -> None:
        index = self._device_combo.currentIndex()
        if not 0 <= index < len(self._devices):
            return
        device = self._devices[index]

        self._connect_button.setEnabled(False)
        self.statusBar().showMessage(f"{device.label} に接続中...")
        try:
            await self._container.device_presenter.connect(device.address)
        except Exception as exc:
            self.statusBar().showMessage(f"接続失敗: {exc}")
            self._connect_button.setEnabled(True)
            return

        self._status_label.setText(f"● 接続中: {device.label}")
        self._status_label.setStyleSheet(_CONNECTED_STYLE)
        self._scan_button.setEnabled(False)
        self._device_combo.setEnabled(False)
        self._disconnect_button.setEnabled(True)
        self.statusBar().showMessage("接続しました")

        # Touch the encrypted-read security probe (if the profile declares one)
        # before anything else, so macOS's CoreBluetooth — which only
        # auto-pairs on an encrypted Read, never a Write — establishes the
        # encrypted link before Settings/OTA attempt an encrypted Write.
        security_presenter = self._container.new_security_presenter()
        security_vm = await security_presenter.warm_up()
        self._security_label.setText(security_vm.display)

        diagnostics_presenter = self._container.new_diagnostics_presenter()
        await self._diagnostics_view.bind(diagnostics_presenter)
        settings_presenter = self._container.new_settings_presenter()
        await self._settings_view.bind(settings_presenter)
        ota_presenter = self._container.new_ota_presenter()
        await self._ota_view.bind(ota_presenter)

    async def _disconnect(self) -> None:
        self._disconnect_button.setEnabled(False)
        await self._diagnostics_view.unbind()
        await self._settings_view.unbind()
        await self._ota_view.unbind()
        await self._container.device_presenter.disconnect()

        self._status_label.setText("○ 未接続")
        self._status_label.setStyleSheet(_DISCONNECTED_STYLE)
        self._security_label.setText("")
        self._scan_button.setEnabled(True)
        self._device_combo.setEnabled(bool(self._devices))
        self._connect_button.setEnabled(bool(self._devices))
        self.statusBar().showMessage("切断しました")

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override, not snake_case
        asyncio.ensure_future(self._container.device_presenter.disconnect())
        super().closeEvent(event)
