"""Diagnostics tab: a grid of read-only value cards, live-updated via Notify.

Binds to a :class:`~ble_diag_console.adapters.presenters.diagnostics_presenter.
DiagnosticsPresenter` only — never touches a use case or port directly.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ...adapters.presenters.diagnostics_presenter import (
    DiagnosticsFieldViewModel,
    DiagnosticsPresenter,
)

_COLUMNS = 3
_ERROR_COLOR = "#b85450"
_VALUE_COLOR = "#000000"


class _Card(QFrame):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            "QFrame { background: white; border: 1px solid #dddddd; border-radius: 8px; }"
        )

        title = QLabel(name.replace("_", " ").upper())
        title.setStyleSheet("color: #999999; font-size: 10px; font-weight: bold; border: none;")

        self._value_label = QLabel("—")
        self._value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._value_label.setWordWrap(True)
        self._set_value_style(_VALUE_COLOR)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addStretch()
        layout.addWidget(self._value_label)
        layout.addStretch()

    def set_value(self, vm: DiagnosticsFieldViewModel) -> None:
        self._value_label.setText(vm.display)
        self._set_value_style(_ERROR_COLOR if vm.is_error else _VALUE_COLOR)

    def _set_value_style(self, color: str) -> None:
        self._value_label.setStyleSheet(
            f"font-size: 18px; font-weight: bold; border: none; color: {color};"
        )


class DiagnosticsView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._presenter: DiagnosticsPresenter | None = None
        self._cards: dict[str, _Card] = {}

        self._grid = QGridLayout()
        grid_container = QWidget()
        grid_container.setLayout(self._grid)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(grid_container)
        self._scroll.hide()

        self._placeholder = QLabel(
            "デバイスをスキャンして接続してください\n"
            "（接続すると Diagnostics ダッシュボードがここに表示される）"
        )
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet("color: #999999;")

        outer = QVBoxLayout(self)
        outer.addWidget(self._scroll)
        outer.addWidget(self._placeholder)

    async def bind(self, presenter: DiagnosticsPresenter) -> None:
        """Attach to a freshly connected device: build the grid, load once, then
        subscribe to live updates."""
        self._presenter = presenter
        self._rebuild_grid(presenter.field_names)
        self._placeholder.hide()
        self._scroll.show()

        values = await presenter.load_all()
        for name, vm in values.items():
            self._cards[name].set_value(vm)

        await presenter.start_live_updates(self._on_update)

    async def unbind(self) -> None:
        """Detach on disconnect: stop Notify subscriptions and go back to the
        placeholder."""
        await self.detach()
        self._scroll.hide()
        self._placeholder.show()

    async def detach(self) -> None:
        """Stop Notify subscriptions but keep the last values on screen, for a
        link that dropped and may come back (REQ-CON-022)."""
        if self._presenter is not None:
            await self._presenter.stop_live_updates()
        self._presenter = None

    def _on_update(self, name: str, vm: DiagnosticsFieldViewModel) -> None:
        card = self._cards.get(name)
        if card is not None:
            card.set_value(vm)

    def _rebuild_grid(self, names: list[str]) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards.clear()

        for index, name in enumerate(names):
            row, column = divmod(index, _COLUMNS)
            card = _Card(name)
            self._grid.addWidget(card, row, column)
            self._cards[name] = card
