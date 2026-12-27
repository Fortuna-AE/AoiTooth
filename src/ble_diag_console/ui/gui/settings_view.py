"""Settings tab: one row per writable characteristic, each with its own Apply —
a GATT write is an independent operation, not part of one big form submit.

Binds to a :class:`SettingsPresenter` only. Widgets are chosen generically from
the ViewModel's shape (enum -> dropdown, write-only const -> button, else ->
line edit), with one named exception: ``current_time`` gets a "sync to now"
button instead of a free-text unix-timestamp field, since typing one by hand
isn't reasonable.
"""

import asyncio
import time
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.settings_presenter import SettingsFieldViewModel, SettingsPresenter

_ACTION_LABELS = {"factory_reset": "Factory Reset…"}
_ACTION_CONFIRM_TEXT = {"factory_reset": "工場出荷状態にリセットします。よろしいですか？"}
_DANGER_ACTIONS = {"factory_reset"}
_DANGER_STYLE = "background-color: #f8cecc; border: 1px solid #b85450;"

StatusCallback = Callable[[str], None]


class _FieldRow:
    """One characteristic's label + input control + (usually) an Apply button."""

    def __init__(
        self,
        presenter: SettingsPresenter,
        name: str,
        vm: SettingsFieldViewModel,
        on_status: StatusCallback,
    ) -> None:
        self._presenter = presenter
        self._name = name
        self._requires_encryption = vm.requires_encryption
        self._on_status = on_status
        self.apply_button: QPushButton | None = None

        self.label_widget = QLabel(self._caption(vm))
        self.label_widget.setStyleSheet("color: #666666; font-size: 11px;")

        if vm.is_action:
            button = QPushButton(_ACTION_LABELS.get(name, "Apply"))
            if name in _DANGER_ACTIONS:
                button.setStyleSheet(_DANGER_STYLE)
            button.clicked.connect(self._on_action_clicked)
            self.control_widget: QWidget = button
        elif name == "current_time":
            button = QPushButton("PC の時刻に同期")
            button.clicked.connect(self._on_sync_time_clicked)
            self.control_widget = button
        elif vm.enum_labels:
            combo = QComboBox()
            combo.addItems(vm.enum_labels)
            if vm.current_display in vm.enum_labels:
                combo.setCurrentText(vm.current_display)
            self.control_widget = combo
            self.apply_button = QPushButton("Apply")
            self.apply_button.clicked.connect(lambda: self._apply_clicked(combo.currentText()))
        else:
            edit = QLineEdit(vm.edit_value or "")
            self.control_widget = edit
            self.apply_button = QPushButton("Apply")
            self.apply_button.clicked.connect(lambda: self._apply_clicked(edit.text()))

    def _caption(self, vm: SettingsFieldViewModel) -> str:
        caption = self._name.replace("_", " ").upper() + (" 🔒" if vm.requires_encryption else "")
        if vm.current_display is not None:
            caption += f"\n現在: {vm.current_display}"
        return caption

    def _apply_clicked(self, text: str) -> None:
        asyncio.ensure_future(self._apply(text))

    async def _apply(self, text: str) -> None:
        try:
            value = self._presenter.parse_input(self._name, text)
        except Exception as exc:
            self._on_status(f"{self._name}: 入力値が不正です ({exc})")
            return
        await self._write(value)

    def _on_action_clicked(self) -> None:
        message = _ACTION_CONFIRM_TEXT.get(self._name)
        if message:
            confirmed = (
                QMessageBox.question(self.control_widget, "確認", message)
                == QMessageBox.StandardButton.Yes
            )
            if not confirmed:
                return
        asyncio.ensure_future(self._write(None))

    def _on_sync_time_clicked(self) -> None:
        asyncio.ensure_future(self._write(int(time.time())))

    async def _write(self, value: object) -> None:
        hint = (
            "（ペアリングが必要な場合は OS のプロンプトを確認してください）"
            if self._requires_encryption
            else ""
        )
        self._on_status(f"{self._name} を書き込み中...{hint}")
        try:
            await self._presenter.write(self._name, value)
        except Exception as exc:
            self._on_status(f"{self._name} の書き込みに失敗しました: {exc}")
            return

        # Refresh from the device rather than trusting the just-written value —
        # otherwise a successful write looks like nothing happened, since the
        # "現在:" caption would still show what was read back at bind time.
        vm = await self._presenter.reload_field(self._name)
        self.label_widget.setText(self._caption(vm))
        if isinstance(self.control_widget, QComboBox) and vm.current_display in vm.enum_labels:
            self.control_widget.setCurrentText(vm.current_display)
        elif isinstance(self.control_widget, QLineEdit):
            self.control_widget.setText(vm.edit_value or "")
        self._on_status(f"{self._name} を保存しました")


class SettingsView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._presenter: SettingsPresenter | None = None
        self._rows: dict[str, _FieldRow] = {}
        self._on_status: StatusCallback = lambda _text: None

        self._grid = QGridLayout()
        self._grid.setColumnStretch(1, 1)
        grid_container = QWidget()
        grid_container.setLayout(self._grid)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(grid_container)
        self._scroll.hide()

        self._placeholder = QLabel(
            "接続すると Settings がここに表示される\n"
            "（初回の書き込みで OS のペアリングプロンプトが出ることがある）"
        )
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet("color: #999999;")

        outer = QVBoxLayout(self)
        outer.addWidget(self._scroll)
        outer.addWidget(self._placeholder)

    def set_status_callback(self, callback: StatusCallback) -> None:
        self._on_status = callback

    async def bind(self, presenter: SettingsPresenter) -> None:
        self._presenter = presenter
        values = await presenter.load_current_values()
        self._rebuild_grid(presenter, values)
        self._scroll.setEnabled(True)
        self._placeholder.hide()
        self._scroll.show()

    async def unbind(self) -> None:
        self._presenter = None
        self._clear_grid()
        self._scroll.hide()
        self._placeholder.show()

    async def detach(self) -> None:
        """Keep the last values on screen but refuse writes while the link is
        down (REQ-CON-022)."""
        self._presenter = None
        self._scroll.setEnabled(False)

    def _rebuild_grid(
        self, presenter: SettingsPresenter, values: dict[str, SettingsFieldViewModel]
    ) -> None:
        self._clear_grid()
        for row_index, (name, vm) in enumerate(values.items()):
            row = _FieldRow(presenter, name, vm, self._on_status)
            self._grid.addWidget(row.label_widget, row_index, 0)
            self._grid.addWidget(row.control_widget, row_index, 1)
            if row.apply_button is not None:
                self._grid.addWidget(row.apply_button, row_index, 2)
            self._rows[name] = row

    def _clear_grid(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._rows.clear()
