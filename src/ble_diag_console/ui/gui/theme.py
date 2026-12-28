"""Colours that follow the OS appearance, light or dark (REQ-UI-006).

The pairs are the prototype's ``light-dark()`` palette. Widgets never write a
colour directly: a style sheet is set through :func:`style`, which remembers how
to build it and builds it again when the OS switches; a painted widget reads
:func:`current` while painting; anything else registers with :func:`on_change`.
"""

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget


@dataclass(frozen=True)
class Palette:
    dark: bool
    bg: str  # page background
    ink: str  # body text
    mute: str  # secondary text
    line: str  # rules and borders
    panel: str  # raised surfaces: chart plots, section headers
    blue: str
    red: str
    amber: str
    green: str
    blue_tint: str  # background of the viewed device's row (REQ-UI-004)
    amber_tint: str  # notices, undeclared characteristics
    red_tint: str  # errors
    missing: str  # chart bars of seconds without a value
    blue_strong: str  # the newest chart bar
    hover: str  # a row under the pointer
    rail: str  # the icon rail on the left (REQ-UI-001)
    rail_ink: str
    badge: str  # the floating status badge (REQ-UI-005)
    badge_ink: str

    def q(self, name: str, alpha: int = 255) -> QColor:
        color = QColor(getattr(self, name))
        color.setAlpha(alpha)
        return color


LIGHT = Palette(
    dark=False,
    bg="#ffffff",
    ink="#14161a",
    mute="#5b616b",
    line="#d9dce1",
    panel="#f4f5f7",
    blue="#2457d6",
    red="#c8321e",
    amber="#a15c00",
    green="#1d7a4c",
    blue_tint="#e3eefc",
    amber_tint="#fff4e5",
    red_tint="#fdecea",
    missing="#c8c8c8",
    blue_strong="#0b3fa8",
    hover="#f7f8fa",
    rail="#2a3140",
    rail_ink="#c6ccd6",
    badge="#1b1f26",
    badge_ink="#e9ebef",
)
DARK = Palette(
    dark=True,
    bg="#121417",
    ink="#e9ebef",
    mute="#a0a6b0",
    line="#2c3036",
    panel="#1a1d21",
    blue="#7ea2ff",
    red="#ff8a78",
    amber="#f0b45a",
    green="#6fd3a0",
    blue_tint="#1e2a45",
    amber_tint="#33270f",
    red_tint="#3a1c18",
    missing="#4a4f57",
    blue_strong="#c3d3ff",
    hover="#1f2328",
    rail="#0b0d10",
    rail_ink="#c6ccd6",
    badge="#e9ebef",
    badge_ink="#14161a",
)

StyleMaker = Callable[[Palette], str]
_styled: dict[int, tuple[QWidget, StyleMaker]] = {}
_listeners: list[Callable[[], None]] = []
_watching = False


def current() -> Palette:
    app = QGuiApplication.instance()
    if app is None:
        return LIGHT
    scheme = QGuiApplication.styleHints().colorScheme()
    return DARK if scheme is Qt.ColorScheme.Dark else LIGHT


def style(widget: QWidget, make: StyleMaker) -> None:
    """Set ``widget``'s style sheet from the palette, now and on every switch.
    Calling again replaces how it is built (for styles that follow a state)."""
    _watch()
    key = id(widget)
    if key not in _styled:
        widget.destroyed.connect(lambda *_args, k=key: _styled.pop(k, None))
    _styled[key] = (widget, make)
    widget.setStyleSheet(make(current()))


def on_change(listener: Callable[[], None]) -> None:
    """For what is not a style sheet: HTML text, cached colours."""
    _watch()
    _listeners.append(listener)


def _watch() -> None:
    global _watching
    if _watching or QApplication.instance() is None:
        return
    _watching = True
    QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _scheme: _apply())


def _apply() -> None:
    palette = current()
    for key, (widget, make) in list(_styled.items()):
        try:
            widget.setStyleSheet(make(palette))
        except RuntimeError:  # deleted on the C++ side
            _styled.pop(key, None)
    for listener in list(_listeners):
        try:
            listener()
        except RuntimeError:
            _listeners.remove(listener)
    for widget in QApplication.topLevelWidgets():
        widget.update()
