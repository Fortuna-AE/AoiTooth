"""BLE log area at the bottom of the window (REQ-UI-001, REQ-LOG-001〜008).

Binds to a :class:`LogPresenter` only. Requirement IDs refer to
``docs/20-requirements/requirements.md``.
"""

import html
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import Signal
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.log_presenter import (
    FOLLOW,
    LEVEL_CHOICES,
    LineViewModel,
    LogPresenter,
    line,
)
from ...adapters.presenters.recording_presenter import TimeAxis
from ...application.ble_log import MAX_LINES, Level, LogEntry
from . import theme
from .theme import Palette

# Asks where to save the log, given the suggested file name; None = cancelled.
AskSavePath = Callable[[str], Path | None]


class LevelSetting(Protocol):
    def get(self) -> Level: ...
    def set(self, level: Level) -> None: ...


def line_html(vm: LineViewModel, p: Palette | None = None) -> str:
    """REQ-LOG-001: ERROR red, WARN amber; a success green."""
    p = p or theme.current()
    level_color = {Level.ERROR: p.red, Level.WARN: p.amber}.get(vm.level, p.mute)
    text_color = {Level.ERROR: p.red, Level.WARN: p.amber}.get(vm.level, p.green if vm.ok else "")
    text = html.escape(vm.text)
    if text_color:
        text = f'<span style="color:{text_color}">{text}</span>'
    stamp = html.escape(vm.stamp).replace(" ", "&nbsp;")
    level = html.escape(f"{vm.level_text:<5}").replace(" ", "&nbsp;")
    return (
        f'<span style="color:{p.mute}">{stamp}</span>&nbsp;'
        f'<span style="color:{level_color}">{level}</span>&nbsp;{text}'
    )


class LogPane(QWidget):
    axis_changed = Signal(object)  # TimeAxis, chosen here

    def __init__(
        self,
        presenter: LogPresenter,
        *,
        level: LevelSetting,
        axis: TimeAxis,
        ask_save_path: AskSavePath,
    ) -> None:
        super().__init__()
        self._presenter = presenter
        self._level_setting = level
        self._ask_save_path = ask_save_path
        self._viewed: str | None = None
        self._axis = axis

        title = QLabel("<b>BLE ログ</b>")
        self.axis = QComboBox()
        self.axis.addItem("時刻", TimeAxis.CLOCK)
        self.axis.addItem("接続からの経過", TimeAxis.ELAPSED)
        self.axis.setCurrentIndex(self.axis.findData(axis))
        self.axis.currentIndexChanged.connect(lambda _: self._axis_chosen())
        self.device = QComboBox()
        self.device.setMinimumContentsLength(12)
        self.device.currentIndexChanged.connect(lambda _: self.rebuild())
        self.level = QComboBox()
        for value, label in LEVEL_CHOICES:
            self.level.addItem(label, value)
        self.level.setCurrentIndex(self.level.findData(level.get()))
        self.level.currentIndexChanged.connect(lambda _: self._level_chosen())
        self.message = QLabel()
        theme.style(self.message, lambda p: f"color: {p.mute};")
        self.copy_button = QPushButton("コピー")
        self.copy_button.clicked.connect(lambda: self.copy())
        self.save_button = QPushButton("保存")
        self.save_button.clicked.connect(lambda: self.save())

        head = QHBoxLayout()
        head.setContentsMargins(8, 4, 8, 4)
        head.setSpacing(4)
        head.addWidget(title)
        for text, combo in (("時刻", self.axis), ("デバイス", self.device), ("表示", self.level)):
            head.addSpacing(12)
            head.addWidget(QLabel(text))
            head.addWidget(combo)
        head.addStretch(1)
        head.addWidget(self.message)
        head.addWidget(self.copy_button)
        head.addWidget(self.save_button)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(MAX_LINES)  # REQ-LOG-008
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(head)
        layout.addWidget(self.view, 1)

        presenter.subscribe(self._on_entry)
        theme.on_change(self.rebuild)  # the line colours are in the HTML
        self._fill_sources()
        self.rebuild()

    # ---- what is shown ----

    @property
    def shown(self) -> str:
        """The device whose log is on screen (REQ-LOG-004)."""
        choice = self.device.currentData()
        return self._presenter.shown(choice if choice is not None else FOLLOW, self._viewed)

    @property
    def shown_level(self) -> Level:
        return self.level.currentData()

    def set_viewed(self, address: str | None) -> None:
        """「表示中のデバイス」 follows the device on the right."""
        before = self.shown
        self._viewed = address
        self._fill_sources()
        if self.shown != before:
            self.rebuild()

    def set_axis(self, axis: TimeAxis) -> None:
        """REQ-LOG-005: changed here or in the chart's enlarged view."""
        if axis is self._axis:
            return
        self._axis = axis
        self.axis.blockSignals(True)
        self.axis.setCurrentIndex(self.axis.findData(axis))
        self.axis.blockSignals(False)
        self.rebuild()

    def rebuild(self) -> None:
        lines = self._presenter.lines(self.shown, self.shown_level, self._axis)
        self.view.clear()
        for vm in lines:
            self.view.appendHtml(line_html(vm))
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def at_bottom(self) -> bool:
        bar = self.view.verticalScrollBar()
        return bar.value() >= bar.maximum() - 4

    def _on_entry(self, entry: LogEntry) -> None:
        if self.device.findData(entry.device) < 0:
            self._fill_sources()
        if not self._presenter.visible(entry, self.shown, self.shown_level):
            return
        # REQ-LOG-007: follow only when the bottom is in view.
        bar = self.view.verticalScrollBar()
        follow, position = self.at_bottom(), bar.value()
        self.view.appendHtml(line_html(line(entry, self._axis)))
        bar.setValue(bar.maximum() if follow else position)

    def _fill_sources(self) -> None:
        current = self.device.currentData()
        self.device.blockSignals(True)
        self.device.clear()
        for key, label in self._presenter.sources():
            self.device.addItem(label, key)
        index = self.device.findData(current if current is not None else FOLLOW)
        self.device.setCurrentIndex(max(index, 0))
        self.device.blockSignals(False)

    def _axis_chosen(self) -> None:
        self._axis = self.axis.currentData()
        self.rebuild()
        self.axis_changed.emit(self._axis)

    def _level_chosen(self) -> None:
        self._level_setting.set(self.shown_level)  # REQ-LOG-002
        self.rebuild()

    # ---- copy and save (REQ-LOG-006) ----

    def text(self) -> str:
        return self._presenter.export_text(self.shown, self.shown_level, self._axis)

    def copy(self) -> None:
        text = self.text()
        QGuiApplication.clipboard().setText(text)
        self.message.setText(f"{text.count(chr(10))} 行をコピーしました")

    def save(self) -> None:
        path = self._ask_save_path(self._presenter.save_name(self.shown, datetime.now()))
        if path is None:
            return
        try:
            message = self._presenter.save(self.shown, self.shown_level, self._axis, path)
        except OSError as exc:
            message = f"保存できませんでした: {exc}"
        self.message.setText(message)
