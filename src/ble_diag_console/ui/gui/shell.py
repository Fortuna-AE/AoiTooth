"""The window's frame: the icon rail, the breadcrumb bar, folder-like groups, page
headings and the floating status badge (REQ-UI-001, REQ-UI-005).

Pure widgets with no presenter; the window wires them. Requirement IDs refer to
``docs/20-requirements/requirements.md``.
"""

from PySide6.QtCore import QByteArray, QEvent, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QMouseEvent, QPainter, QPaintEvent, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .theme import Palette

# 24x24 outline icons, stroked in the colour they are drawn with.
_ICONS = {
    "devices": '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
    "scan": (
        '<path d="M5 18a10 10 0 0 1 0-12M19 6a10 10 0 0 1 0 12M8 15a5 5 0 0 1 0-6'
        'M16 9a5 5 0 0 1 0 6"/><circle cx="12" cy="12" r="1.4"/>'
    ),
    "log": '<path d="M4 6h16M4 10h10M4 14h16M4 18h8"/>',
    "report": '<path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4M12 17v.5"/>',
    "folder": '<path d="M3 6h6l2 2h10v11H3z"/>',
    "device": '<rect x="7" y="3" width="10" height="18" rx="2"/><path d="M10 18h4"/>',
}


def pixmap(name: str, color: str, size: int) -> QPixmap:
    """One of the outline icons, ``size`` points square, for the screen's pixel ratio."""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.6" stroke-linecap="round" '
        f'stroke-linejoin="round">{_ICONS[name]}</svg>'
    )
    ratio = 2.0
    image = QPixmap(QSize(round(size * ratio), round(size * ratio)))
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image


class IconLabel(QLabel):
    """An icon in a palette colour, redrawn when the OS appearance switches."""

    def __init__(self, name: str, tone: str = "mute", size: int = 18) -> None:
        super().__init__()
        self._name, self._tone, self._size = name, tone, size
        self.setFixedSize(size, size)
        self.redraw()
        theme.on_change(self.redraw)

    def set_tone(self, tone: str) -> None:
        if tone != self._tone:
            self._tone = tone
            self.redraw()

    def redraw(self) -> None:
        self.setPixmap(pixmap(self._name, getattr(theme.current(), self._tone), self._size))


class ElidedLabel(QLabel):
    """A one-line label that shortens its text with … to fit, and shows the whole
    text as a tooltip once shortened. A long name (or a macOS UUID address) then
    never pushes a row's button out of view."""

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self._full = ""
        self.setText(text)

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
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(self.contentsRect(), flags, self.elided())

    def _sync_tooltip(self) -> None:
        self.setToolTip(self._full if self.elided() != self._full else "")


# ---- folder-like groups ----


class _GroupHeader(QFrame):
    clicked = Signal()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class FolderGroup(QFrame):
    """A titled, bordered group whose body folds away from its header (− / +)."""

    toggled = Signal(bool)  # open

    def __init__(self, title: str, *, tint: str = "panel") -> None:
        super().__init__()
        self.setObjectName("group")
        self._open = True
        self._title = title
        self.header = _GroupHeader()
        self.header.setObjectName("gh")
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.clicked.connect(self.toggle)
        self._icon = IconLabel("folder", size=16)
        self.title = QLabel()
        self.note = QLabel()
        self.mark = QLabel("−")
        head = QHBoxLayout(self.header)
        head.setContentsMargins(12, 7, 12, 7)
        head.setSpacing(8)
        head.addWidget(self._icon)
        head.addWidget(self.title)
        head.addWidget(self.note, 1)
        head.addWidget(self.mark)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(6, 6, 6, 6)
        self.body_layout.setSpacing(0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.body)
        self.set_count(None)
        self._tint = tint
        self._restyle()

    @property
    def is_open(self) -> bool:
        return self._open

    def set_count(self, count: int | None, note: str = "") -> None:
        text = f"<b>{self._title}</b>"
        if count is not None:
            text += f"&nbsp;&nbsp;({count})"
        self.title.setText(text)
        self.note.setText(note)

    def toggle(self) -> None:
        self.set_open(not self._open)

    def set_open(self, open_: bool) -> None:
        if open_ == self._open:
            return
        self._open = open_
        self.body.setVisible(open_)
        self.mark.setText("−" if open_ else "+")
        self._restyle()
        self.toggled.emit(open_)

    def _restyle(self) -> None:
        tint, open_ = self._tint, self._open

        def make(p: Palette) -> str:
            radius = "border-top-left-radius: 6px; border-top-right-radius: 6px;"
            rule = f"border-bottom: 1px solid {p.line};" if open_ else ""
            return (
                f"QFrame#group {{ border: 1px solid {p.line}; border-radius: 6px; }}"
                f" QFrame#gh {{ background: {getattr(p, tint)}; {radius} {rule} }}"
                f" QFrame#gh QLabel {{ color: {p.ink}; background: transparent; }}"
                f" QFrame#gh QLabel#note {{ color: {p.mute}; }}"
            )

        self.note.setObjectName("note")
        theme.style(self, make)


# ---- the icon rail ----


class _RailButton(QToolButton):
    """An icon with a short name under it."""

    def __init__(self, icon: str, text: str, tip: str) -> None:
        super().__init__()
        self._icon = icon
        self.setText(text)
        self.setToolTip(tip)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setFixedSize(RAIL_WIDTH, 56)
        self.setIconSize(QSize(22, 22))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dot = QLabel(self)  # a mark on the icon, e.g. an ERROR while the log is hidden
        self.dot.setFixedSize(8, 8)
        self.dot.move(RAIL_WIDTH // 2 + 9, 7)
        self.dot.hide()
        self.redraw()

    def redraw(self) -> None:
        p = theme.current()
        icon = QIcon(pixmap(self._icon, p.rail_ink, 22))
        icon.addPixmap(pixmap(self._icon, "#ffffff", 22), QIcon.Mode.Active)
        icon.addPixmap(pixmap(self._icon, "#5d6675", 22), QIcon.Mode.Disabled)
        self.setIcon(icon)
        self.dot.setStyleSheet(f"background: {p.red}; border-radius: 4px;")


RAIL_WIDTH = 64


class NavRail(QFrame):
    """REQ-UI-005: the narrow dark column on the left. The upper part holds where to
    go (the index, the viewed device's page), the lower part what acts in place (the
    BLE log, the bug report), with a rule between them."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("rail")
        self.setFixedWidth(RAIL_WIDTH)
        self.devices = _RailButton("devices", "一覧", "デバイス一覧のページ")
        self.device = _RailButton("device", "デバイス", "表示中のデバイスのページ")
        self.log = _RailButton("log", "ログ", "BLE ログの表示・非表示")
        self.log.setCheckable(True)
        self.report = _RailButton("report", "報告", "不具合報告…")
        self.rule = QFrame()
        self.rule.setObjectName("rule")
        self.rule.setFixedHeight(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 6)
        layout.setSpacing(2)
        layout.addWidget(self.devices)
        layout.addWidget(self.device)
        layout.addSpacing(6)
        layout.addWidget(self.rule)
        layout.addSpacing(6)
        layout.addWidget(self.log)
        layout.addWidget(self.report)
        layout.addStretch(1)
        self._buttons = (self.devices, self.device, self.log, self.report)
        self.set_current(index=True, device_name=None)
        theme.on_change(self._redraw)

    def set_current(self, *, index: bool, device_name: str | None) -> None:
        """Mark the page on screen; 「デバイス」 needs a viewed device to lead to."""
        self.devices.setProperty("current", index)
        self.device.setProperty("current", not index)
        self.device.setEnabled(device_name is not None)
        self.device.setToolTip(
            f"表示中のデバイスのページ: {device_name}"
            if device_name
            else "表示中のデバイスのページ（一覧でデバイスを選ぶと開けます）"
        )
        theme.style(self, self._style)

    def _redraw(self) -> None:
        for button in self._buttons:
            button.redraw()

    def _style(self, p: Palette) -> str:
        lit = (
            f"background: rgba(255,255,255,0.08); color: #ffffff; border-left: 3px solid {p.blue};"
        )
        return (
            f"QFrame#rail {{ background: {p.rail}; border: none; }}"
            " QFrame#rail QFrame#rule { background: rgba(255,255,255,0.16); margin: 0 12px; }"
            " QFrame#rail QToolButton { border: none; border-left: 3px solid transparent;"
            f" background: transparent; color: {p.rail_ink}; font-size: 10px; }}"
            " QFrame#rail QToolButton:hover { background: rgba(255,255,255,0.06); color: #ffffff; }"
            " QFrame#rail QToolButton:disabled { color: #5d6675; }"
            " QFrame#rail QToolButton:checked { background: rgba(255,255,255,0.10); }"
            f' QFrame#rail QToolButton[current="true"] {{ {lit} }}'
        )


# ---- the breadcrumb bar ----


class TopBar(QFrame):
    """The breadcrumb on the left, the filter on the right."""

    home_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("top")
        self.setFixedHeight(52)
        self.crumb = QLabel()
        self.crumb.setTextFormat(Qt.TextFormat.RichText)
        self.crumb.linkActivated.connect(lambda _link: self.home_requested.emit())
        self.crumb.setMinimumWidth(0)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 16, 0)
        layout.addWidget(self.crumb, 1)
        layout.addWidget(self.search)
        self._parts: tuple[str | None, str] = (None, "")
        theme.style(
            self,
            lambda p: (
                f"QFrame#top {{ border: none; border-bottom: 1px solid {p.line}; }}"
                f" QLineEdit {{ padding: 5px 8px; border: 1px solid {p.line};"
                f" border-radius: 6px; background: {p.bg}; color: {p.ink}; }}"
            ),
        )
        theme.on_change(self._render)

    def show_index(self) -> None:
        self._parts = (None, "")
        self.search.setPlaceholderText("デバイスを絞り込み")
        self._render()

    def show_device(self, name: str, tab: str) -> None:
        self._parts = (name, tab)
        self.search.setPlaceholderText("characteristic を絞り込み")
        self._render()

    def text(self) -> str:
        """The breadcrumb as plain text, for checks."""
        name, tab = self._parts
        parts = ["ble-diag-console", "デバイス"]
        if name is not None:
            parts.append(f"{name} · {tab}" if tab else name)
        return " / ".join(parts)

    def _render(self) -> None:
        p = theme.current()
        name, tab = self._parts
        link = f"color: {p.ink}; text-decoration: none;"
        sep = f'&nbsp;&nbsp;<span style="color:{p.mute}">/</span>&nbsp;&nbsp;'
        here = f"color: {p.mute}; font-size: 11px; font-weight: bold; letter-spacing: 1px;"
        html = f'<a href="home" style="{link} font-size: 14px;">ble-diag-console</a>{sep}'
        if name is None:
            html += f'<span style="{here}">デバイス</span>'
            self.crumb.setToolTip("")
        else:
            short = self.crumb.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 320)
            here_text = _escape(short) + (f" · {tab.upper()}" if tab else "")
            html += f'<a href="home" style="{link}">デバイス</a>{sep}'
            html += f'<span style="{here}">{here_text}</span>'
            self.crumb.setToolTip(name if short != name else "")
        self.crumb.setText(html)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---- the page heading ----


class PageHeader(QWidget):
    """A page's title, a line under it, and the page's main button on the right."""

    def __init__(self) -> None:
        super().__init__()
        self.title = ElidedLabel()
        self.title.setStyleSheet("font-size: 22px; font-weight: 600;")
        self.sub = QLabel()
        self.sub.setTextFormat(Qt.TextFormat.RichText)
        theme.style(self.sub, lambda p: f"color: {p.mute};")
        self.button = QPushButton()
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(self.title)
        texts.addWidget(self.sub)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 12)
        layout.addLayout(texts, 1)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignBottom)


# ---- the floating status badge ----


class Badge(QFrame):
    """REQ-UI-005: the result of the last operation, as a sentence, with how many
    devices are connected. Floats at the bottom right of ``host``, just above the
    BLE log."""

    MARGIN = 16

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self.setObjectName("badge")
        self._led = QLabel()
        self._led.setFixedSize(9, 9)
        self.count = QLabel()
        self.message = ElidedLabel()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(10)
        layout.addWidget(self._led)
        layout.addWidget(self.count)
        layout.addWidget(self.message, 1)
        self._tone = "mute"
        theme.style(self, self._style)
        host.installEventFilter(self)
        self._place()

    def show_state(self, connected: int, message: str, *, busy: bool = False) -> None:
        self.count.setText(f"接続 {connected}" if connected else "未接続")
        self.message.setText(message)
        self._tone = "amber" if busy else "green" if connected else "mute"
        theme.style(self, self._style)
        self._place()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # Qt override
        if event.type() == QEvent.Type.Resize:
            self._place()
        return False

    def _place(self) -> None:
        host = self.parentWidget()
        if host is None:
            return
        text = self.fontMetrics().horizontalAdvance(self.message.full_text())
        want = self.count.sizeHint().width() + text + 9 + 2 * 10 + 28 + 4
        width = min(want, max(160, int(host.width() * 0.6)))
        height = self.sizeHint().height()
        m = self.MARGIN
        self.setGeometry(host.width() - width - m, host.height() - height - m, width, height)
        self.raise_()

    def _style(self, p: Palette) -> str:
        return (
            f"QFrame#badge {{ background: {p.badge}; border-radius: 6px; }}"
            f" QFrame#badge QLabel {{ color: {p.badge_ink}; background: transparent; }}"
        )

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        super().paintEvent(event)
        painter = QPainter(self)  # the LED
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        led = {"green": "#3fbf7f", "amber": "#f0b45a"}.get(self._tone, theme.current().mute)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(led))
        painter.drawEllipse(QRectF(self._led.geometry()))
