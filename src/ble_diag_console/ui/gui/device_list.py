"""Device list (left side): scan, one row per device, the viewed row highlighted.

Binds to :class:`~ble_diag_console.adapters.presenters.device_presenter.DeviceViewModel`
rows only. Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.device_presenter import DeviceViewModel
from . import theme
from .theme import Palette


def _row_style(p: Palette, viewed: bool) -> str:
    """REQ-UI-004: background, border and a line on the left mark the viewed row."""
    if not viewed:
        return (
            "#row { border: 1px solid transparent; border-left: 4px solid transparent; }"
            f" #row QLabel {{ color: {p.ink}; }}"
        )
    return (
        f"#row {{ background: {p.blue_tint}; border: 1px solid {p.blue};"
        f" border-left: 4px solid {p.blue}; border-radius: 4px; }}"
        f" #row QLabel {{ color: {p.ink}; }}"
    )


class _ElidedLabel(QLabel):
    """A one-line label that shortens its text with … to fit, and shows the whole
    text as a tooltip once shortened. A long name (or a macOS UUID address) then
    no longer pushes the row's button out of the list."""

    def __init__(self) -> None:
        super().__init__()
        self._full = ""

    def setText(self, text: str) -> None:  # Qt override
        self._full = text
        super().setText(text)
        self._sync_tooltip()

    def full_text(self) -> str:
        return self._full

    def elided(self) -> str:
        return self.fontMetrics().elidedText(
            self._full, Qt.TextElideMode.ElideRight, self.contentsRect().width()
        )

    def minimumSizeHint(self) -> QSize:  # Qt override
        return QSize(0, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:  # Qt override
        return QSize(0, super().sizeHint().height())

    def resizeEvent(self, event) -> None:  # Qt override
        super().resizeEvent(event)
        self._sync_tooltip()

    def paintEvent(self, _event: QPaintEvent) -> None:  # Qt override
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        rect = self.contentsRect()
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(rect, flags, self.elided())

    def _sync_tooltip(self) -> None:
        self.setToolTip(self._full if self.elided() != self._full else "")


class _Row(QFrame):
    def __init__(self, panel: DeviceListPanel, row: DeviceViewModel) -> None:
        super().__init__()
        self.setObjectName("row")
        self.address = row.address
        self._panel = panel
        self._name = _ElidedLabel()
        self._name.setStyleSheet("font-weight: bold;")
        self._meta = QLabel()
        self._security = QLabel()
        theme.style(self._security, lambda p: f"color: {p.mute}; font-size: 11px;")
        self._button = QPushButton()
        self._button.clicked.connect(self._clicked)

        info = QVBoxLayout()
        info.setSpacing(1)
        info.addWidget(self._name)
        info.addWidget(self._meta)
        info.addWidget(self._security)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.addLayout(info, 1)
        layout.addWidget(self._button)
        self.row = row
        self.update_row(row)
        self.set_viewed(False)

    def update_row(self, row: DeviceViewModel) -> None:
        self.row = row
        self._name.setText(row.label)
        # REQ-SCN-001, REQ-CON-003: RSSI before connecting, the session state after.
        meta = row.status if row.has_session else row.rssi
        self._meta.setText(meta)
        tone = "green" if row.connected else "red" if row.lost else "mute"
        theme.style(self._meta, lambda p: f"color: {getattr(p, tone)};")
        self._security.setText(row.security)
        self._security.setVisible(bool(row.security))
        # REQ-CON-024, REQ-OTA-010: no 「切断」 while OTA runs.
        self._button.setEnabled(not row.ota_active)
        self._button.setToolTip("OTA の間は切断できません" if row.ota_active else "")
        if row.lost:
            self._button.setText("閉じる")
        elif row.has_session:
            self._button.setText("切断")
        else:
            self._button.setText("接続")

    def update_rssi(self, row: DeviceViewModel) -> None:
        """REQ-SCN-006: refresh only the RSSI text, leaving the rest as it is."""
        self.row = row
        if not row.has_session:
            self._meta.setText(row.rssi)

    def set_viewed(self, viewed: bool) -> None:
        theme.style(self, lambda p: _row_style(p, viewed))

    def set_connect_enabled(self, enabled: bool) -> None:
        if not self.row.has_session:
            self._button.setEnabled(enabled)

    def _clicked(self) -> None:
        if self.row.lost:
            self._panel.close_requested.emit(self.address)
        elif self.row.has_session:
            self._panel.disconnect_requested.emit(self.address)
        else:
            self._panel.connect_requested.emit(self.address)


class DeviceListPanel(QWidget):
    scan_requested = Signal()
    selected = Signal(str)
    connect_requested = Signal(str)
    disconnect_requested = Signal(str)
    close_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumWidth(260)
        self._title = QLabel("デバイス")
        self._title.setStyleSheet("font-weight: bold;")
        self._scan_button = QPushButton("スキャン")
        self._scan_button.clicked.connect(lambda: self.scan_requested.emit())
        self._hint = QLabel()
        self._hint.setWordWrap(True)
        theme.style(self._hint, lambda p: f"color: {p.mute}; padding: 8px;")
        self._list = QListWidget()
        self._list.setSpacing(2)
        # Rows fit the list's width; a long name is shortened, not scrolled to.
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._list.setStyleSheet(
            "QListWidget { border: none; } QListWidget::item { border: none; }"
            " QListWidget::item:selected { background: transparent; }"
        )
        self._list.currentItemChanged.connect(self._current_changed)
        self._rows: dict[str, tuple[QListWidgetItem, _Row]] = {}
        self._viewed: str | None = None

        header = QHBoxLayout()
        header.addWidget(self._title, 1)
        header.addWidget(self._scan_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addLayout(header)
        layout.addWidget(self._hint)
        layout.addWidget(self._list, 1)

    def set_rows(self, rows: list[DeviceViewModel], hint: str, *, scanning: bool) -> None:
        """Replace the rows after a scan round (REQ-SCN-002)."""
        self._list.blockSignals(True)
        self._list.clear()
        self._rows.clear()
        for row in rows:
            item = QListWidgetItem()
            widget = _Row(self, row)
            item.setSizeHint(widget.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, widget)
            self._rows[row.address] = (item, widget)
        self._list.blockSignals(False)
        self.set_viewed(self._viewed)
        self.set_scanning(scanning, hint)

    def set_scanning(self, scanning: bool, hint: str) -> None:
        self._scan_button.setEnabled(not scanning)
        self._hint.setText(hint)
        self._hint.setVisible(bool(hint))
        self._title.setText(f"デバイス（{len(self._rows)}）")
        for _, widget in self._rows.values():
            widget.set_connect_enabled(not scanning)

    def update_row(self, row: DeviceViewModel) -> None:
        if row.address in self._rows:
            item, widget = self._rows[row.address]
            widget.update_row(row)
            # The security line may have appeared or gone.
            item.setSizeHint(widget.sizeHint())

    def update_rssi(self, row: DeviceViewModel) -> None:
        if row.address in self._rows:
            self._rows[row.address][1].update_rssi(row)

    def set_viewed(self, address: str | None) -> None:
        self._viewed = address
        for addr, (item, widget) in self._rows.items():
            widget.set_viewed(addr == address)
            item.setSizeHint(widget.sizeHint())  # the viewed border adds height
            if addr == address:
                self._list.blockSignals(True)
                self._list.setCurrentItem(item)
                self._list.blockSignals(False)

    def row_count(self) -> int:
        return len(self._rows)

    def _current_changed(self, item: QListWidgetItem | None, _previous: object) -> None:
        if item is None:
            return
        widget = self._list.itemWidget(item)
        if isinstance(widget, _Row):
            self.selected.emit(widget.address)
