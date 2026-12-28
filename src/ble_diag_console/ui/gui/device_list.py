"""The device index page: every device found, in two folder-like groups (connected,
found), one row per device; a row opens that device's page.

Binds to :class:`~ble_diag_console.adapters.presenters.device_presenter.DeviceViewModel`
rows only. Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QEnterEvent, QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.device_presenter import DeviceViewModel
from ...adapters.presenters.screen_presenter import matches
from . import theme
from .shell import ElidedLabel, FolderGroup, IconLabel, PageHeader
from .theme import Palette

CONNECTED, FOUND = "connected", "found"


def _row_style(p: Palette, viewed: bool, hover: bool) -> str:
    """REQ-UI-004: background, border and a line on the left mark the viewed row."""
    title = p.blue if hover else p.ink
    labels = f" #row QLabel {{ color: {p.ink}; background: transparent; }}"
    labels += f" #row QLabel#t {{ color: {title}; }}"
    if viewed:
        return (
            f"#row {{ background: {p.blue_tint}; border: 1px solid {p.blue};"
            f" border-left: 4px solid {p.blue}; border-radius: 4px; }}" + labels
        )
    background = p.hover if hover else "transparent"
    return (
        f"#row {{ background: {background}; border: 1px solid transparent;"
        " border-left: 4px solid transparent; border-radius: 4px; }" + labels
    )


class _Row(QFrame):
    def __init__(self, index: DeviceIndex, row: DeviceViewModel) -> None:
        super().__init__()
        self.setObjectName("row")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.address = row.address
        self._index = index
        self._viewed = False
        self._hover = False
        self._icon = IconLabel("device", size=20)
        self._name = ElidedLabel()
        self._name.setObjectName("t")
        font = self._name.font()
        font.setPointSizeF(font.pointSizeF() * 1.3)
        self._name.setFont(font)
        self._meta = ElidedLabel()
        self._meta.setObjectName("meta")
        self._button = QPushButton()
        self._button.setCursor(Qt.CursorShape.ArrowCursor)
        self._button.clicked.connect(self._clicked)

        layout = QGridLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setHorizontalSpacing(12)
        layout.setVerticalSpacing(2)
        layout.addWidget(self._icon, 0, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._name, 0, 1)
        layout.addWidget(self._meta, 1, 1)
        layout.addWidget(self._button, 0, 2, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        layout.setColumnStretch(1, 1)
        self.row = row
        self.update_row(row)
        self._restyle()

    @property
    def group(self) -> str:
        return CONNECTED if self.row.has_session else FOUND

    def update_row(self, row: DeviceViewModel) -> None:
        self.row = row
        self._name.setText(row.label)
        self._show_meta()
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
            self._show_meta()

    def _show_meta(self) -> None:
        row = self.row
        # REQ-SCN-001, REQ-CON-003: RSSI before connecting, the session state after.
        parts = [row.status] if row.has_session else [row.rssi] if row.rssi else []
        if row.security:
            parts.append(row.security)
        parts.append(row.address)
        self._meta.setText(" · ".join(parts))
        tone = "green" if row.connected else "red" if row.lost else "mute"
        theme.style(self._meta, lambda p: f"color: {getattr(p, tone)}; background: transparent;")

    def matches(self, query: str) -> bool:
        return matches(query, self.row.label, self.row.address)

    def set_viewed(self, viewed: bool) -> None:
        self._viewed = viewed
        self._restyle()

    def set_connect_enabled(self, enabled: bool) -> None:
        if not self.row.has_session:
            self._button.setEnabled(enabled)

    def enterEvent(self, event: QEnterEvent) -> None:  # Qt override
        self._hover = True
        self._restyle()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # Qt override
        self._hover = False
        self._restyle()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self._index.selected.emit(self.address)
        super().mouseReleaseEvent(event)

    def _restyle(self) -> None:
        viewed, hover = self._viewed, self._hover
        theme.style(self, lambda p: _row_style(p, viewed, hover))
        self._icon.set_tone("blue" if hover else "mute")

    def _clicked(self) -> None:
        if self.row.lost:
            self._index.close_requested.emit(self.address)
        elif self.row.has_session:
            self._index.disconnect_requested.emit(self.address)
        else:
            self._index.connect_requested.emit(self.address)


class DeviceIndex(QWidget):
    """The index page (REQ-UI-001): the scan button, the hint and the two groups."""

    scan_requested = Signal()
    selected = Signal(str)
    connect_requested = Signal(str)
    disconnect_requested = Signal(str)
    close_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.header = PageHeader()
        self.header.title.setText("デバイス")
        self._title = self.header.title
        self._hint = self.header.sub
        self._scan_button = self.header.button
        self._scan_button.setText("スキャン")
        self._scan_button.clicked.connect(lambda: self.scan_requested.emit())
        self.groups = {
            CONNECTED: FolderGroup("接続中"),
            FOUND: FolderGroup("見つかったデバイス"),
        }
        self._empty = {
            CONNECTED: QLabel("接続中のデバイスはありません"),
            FOUND: QLabel("見つかったデバイスはありません"),
        }
        self._rows: dict[str, tuple[str, _Row]] = {}
        self._viewed: str | None = None
        self._query = ""

        content = QWidget()
        page = QVBoxLayout(content)
        page.setContentsMargins(40, 24, 40, 72)  # room for the badge at the bottom
        page.setSpacing(14)
        page.addWidget(self.header)
        for key, group in self.groups.items():
            empty = self._empty[key]
            theme.style(empty, lambda p: f"color: {p.mute}; padding: 10px 12px;")
            group.body_layout.addWidget(empty)
            page.addWidget(group)
        page.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        # Rows fit the page's width; a long name is shortened, not scrolled to.
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.scroll)
        self._sync_groups()

    def set_rows(self, rows: list[DeviceViewModel], hint: str, *, scanning: bool) -> None:
        """Replace the rows after a scan round (REQ-SCN-002)."""
        for _, widget in self._rows.values():
            widget.setParent(None)
            widget.deleteLater()
        self._rows.clear()
        for row in rows:
            self._place(_Row(self, row))
        self.set_viewed(self._viewed)
        self.set_scanning(scanning, hint)

    def set_scanning(self, scanning: bool, hint: str) -> None:
        self._scan_button.setEnabled(not scanning)
        self._hint.setText(hint or "行を押すと、そのデバイスのページを開きます")
        for _, widget in self._rows.values():
            widget.set_connect_enabled(not scanning)
        self._sync_groups()

    def update_row(self, row: DeviceViewModel) -> None:
        if row.address not in self._rows:
            return
        group, widget = self._rows[row.address]
        widget.update_row(row)
        if widget.group != group:  # connected, or the session ended
            self._place(widget)
        self._sync_groups()

    def update_rssi(self, row: DeviceViewModel) -> None:
        if row.address in self._rows:
            self._rows[row.address][1].update_rssi(row)

    def set_viewed(self, address: str | None) -> None:
        self._viewed = address
        for addr, (_, widget) in self._rows.items():
            widget.set_viewed(addr == address)

    def set_filter(self, query: str) -> None:
        self._query = query
        self._sync_groups()

    def row_count(self) -> int:
        return len(self._rows)

    def connected_count(self) -> int:
        return sum(1 for group, _ in self._rows.values() if group == CONNECTED)

    def visible_addresses(self, group: str) -> list[str]:
        return [a for a, (g, w) in self._rows.items() if g == group and not w.isHidden()]

    def _place(self, widget: _Row) -> None:
        """Put a row at the end of its group: connected first, then found."""
        group = self.groups[widget.group]
        group.body_layout.addWidget(widget)
        self._rows[widget.address] = (widget.group, widget)

    def _sync_groups(self) -> None:
        for key, group in self.groups.items():
            shown = 0
            for g, widget in self._rows.values():
                if g != key:
                    continue
                visible = widget.matches(self._query)
                widget.setVisible(visible)
                shown += visible
            total = sum(1 for g, _ in self._rows.values() if g == key)
            group.set_count(shown, "" if shown == total else f"{total} 台中")
            self._empty[key].setVisible(shown == 0)
            if self._query and shown == 0:
                self._empty[key].setText("絞り込みに合うデバイスはありません")
            else:
                self._empty[key].setText(
                    "接続中のデバイスはありません"
                    if key == CONNECTED
                    else "見つかったデバイスはありません"
                )
