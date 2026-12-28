"""The Characteristic table on the Diagnostics tab: reading and writing in one table,
split by service. Binds to a :class:`CharacteristicPresenter` only.

Rows are built once per table layout and updated in place, so a write or a Notify on
one row never clears what is typed into another (REQ-WRT-001). Requirement IDs refer
to ``docs/20-requirements/requirements.md``.
"""

import asyncio
from collections.abc import Awaitable, Callable

from PySide6.QtCore import Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.characteristic_presenter import (
    CharacteristicPresenter,
    InputKind,
    RowViewModel,
    SectionViewModel,
    WriteKind,
)
from ...adapters.presenters.screen_presenter import matches
from . import theme
from .shell import IconLabel
from .theme import Palette

StatusCallback = Callable[[str], None]
_Call = Callable[[CharacteristicPresenter], Awaitable[RowViewModel]]

OTA_STATUS = "ota_status"
_FLASH_MS = 900
_MARK_MS = 1500


def _notify_on_style(p: Palette) -> str:
    return (
        f"QPushButton {{ color: {p.bg}; background: {p.green}; border-radius: 4px;"
        " padding: 4px 12px; }"
    )


class _Row:
    """The widgets of one table row, across the three columns."""

    def __init__(self, table: CharacteristicTable, vm: RowViewModel) -> None:
        self.table = table
        self.key = vm.key
        self.vm = vm
        self._busy = False
        self._writable = False
        self._bound = False
        self._choice_set = False
        self._locked = False  # the ota_status Notify, while OTA runs
        self.rule: QFrame | None = None  # the line under the row

        # Column 1: what the characteristic is (REQ-DIA-011).
        self.head = QWidget()
        head = QVBoxLayout(self.head)
        head.setContentsMargins(4, 6, 4, 6)
        head.setSpacing(1)
        self.title = QLabel(vm.title)
        tone = "ink" if vm.known else "amber"
        theme.style(self.title, lambda p: f"font-weight: bold; color: {getattr(p, tone)};")
        self.uuid = _small(vm.uuid)
        self.uuid.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.properties = _small(vm.properties)
        self.type = _small(vm.type_text)
        for widget in (self.title, self.uuid, self.properties, self.type):
            head.addWidget(widget)

        # Column 2: the value and where it came from (REQ-DIA-012), Read / Notify.
        self.value_box = QWidget()
        box = QVBoxLayout(self.value_box)
        box.setContentsMargins(4, 6, 4, 6)
        box.setSpacing(1)
        self.value = QLabel()
        self.value.setWordWrap(True)
        self.raw = _small("")
        self.updated = _small("")
        self.read_button = QPushButton("Read")
        self.read_button.clicked.connect(lambda: self._run(self._read()))
        self.notify_button = QPushButton("Notify OFF")
        self.notify_button.setCheckable(True)
        self.notify_button.clicked.connect(lambda on: self._run(self._notify(on)))
        controls = QHBoxLayout()
        controls.setContentsMargins(0, 2, 0, 0)
        controls.addWidget(self.read_button)
        controls.addWidget(self.notify_button)
        controls.addStretch(1)
        self.read_button.setVisible(vm.can_read)
        self.notify_button.setVisible(vm.can_notify)
        for widget in (self.value, self.raw, self.updated):
            box.addWidget(widget)
        box.addLayout(controls)
        self._flash = QVariantAnimation(self.value)  # dies with the label
        self._flash.setDuration(_FLASH_MS)
        self._flash.setStartValue(1.0)
        self._flash.setEndValue(0.0)
        self._flash.valueChanged.connect(lambda t: self._style_value(flash=float(t)))
        self._marked = False

        # Column 3: writing (REQ-WRT).
        self.write_box = QWidget()
        self._build_write(vm)

        self.update(vm)

    # ---- write controls ----

    def _build_write(self, vm: RowViewModel) -> None:
        outer = QVBoxLayout(self.write_box)
        outer.setContentsMargins(4, 6, 4, 6)
        outer.setSpacing(3)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.note = _small(vm.hex_note)
        self.note.setWordWrap(True)
        self.hex_edit: QLineEdit | None = None
        self.value_edit: QLineEdit | QComboBox | None = None
        self.mode_buttons: tuple[QPushButton, QPushButton] | None = None
        self.write_button: QPushButton | None = None
        self.hex_write_button: QPushButton | None = None
        self.reset_button: QPushButton | None = None
        self.confirm: QWidget | None = None
        self.pages: QStackedWidget | None = None
        if vm.write is WriteKind.NONE:
            outer.addStretch(1)
            return

        controls = QWidget()
        line = QHBoxLayout(controls)
        line.setContentsMargins(0, 0, 0, 0)
        self.hex_edit = QLineEdit()
        self.hex_edit.setPlaceholderText(vm.hex_placeholder)
        self.hex_edit.returnPressed.connect(self._write_hex_clicked)

        if vm.write is WriteKind.HEX_ONLY:
            self.hex_write_button = QPushButton("書き込み")
            self.hex_write_button.clicked.connect(self._write_hex_clicked)
            line.addWidget(self.hex_edit, 1)
            line.addWidget(self.hex_write_button)
            outer.addWidget(controls)
            outer.addWidget(self.message)
            outer.addWidget(self.note)
            return

        first = "定型" if vm.write is WriteKind.RESET else "値"
        mode_a, mode_b = QPushButton(first), QPushButton("hex")
        group = QButtonGroup(self.write_box)
        for index, button in enumerate((mode_a, mode_b)):
            button.setCheckable(True)
            button.setFixedWidth(48)
            group.addButton(button, index)
            line.addWidget(button)
        mode_a.setChecked(True)
        group.idClicked.connect(self._mode_changed)
        self.mode_buttons = (mode_a, mode_b)

        self.pages = QStackedWidget()
        typed = QWidget()
        typed_line = QHBoxLayout(typed)
        typed_line.setContentsMargins(0, 0, 0, 0)
        if vm.write is WriteKind.RESET:
            self.reset_button = QPushButton("初期化…")
            theme.style(self.reset_button, lambda p: f"color: {p.red};")
            self.reset_button.clicked.connect(self._ask_reset)
            typed_line.addWidget(self.reset_button)
            typed_line.addStretch(1)
        else:
            self.value_edit = _value_editor(vm)
            if isinstance(self.value_edit, QLineEdit):
                self.value_edit.returnPressed.connect(self._write_value_clicked)
            self.write_button = QPushButton("書き込み")
            self.write_button.clicked.connect(self._write_value_clicked)
            typed_line.addWidget(self.value_edit, 1)
            typed_line.addWidget(self.write_button)
        hex_page = QWidget()
        hex_line = QHBoxLayout(hex_page)
        hex_line.setContentsMargins(0, 0, 0, 0)
        self.hex_write_button = QPushButton("書き込み")
        self.hex_write_button.clicked.connect(self._write_hex_clicked)
        hex_line.addWidget(self.hex_edit, 1)
        hex_line.addWidget(self.hex_write_button)
        self.pages.addWidget(typed)
        self.pages.addWidget(hex_page)
        line.addWidget(self.pages, 1)
        outer.addWidget(controls)
        self._controls = controls

        if vm.write is WriteKind.RESET:  # REQ-WRT-011
            self.confirm = QWidget()
            confirm = QHBoxLayout(self.confirm)
            confirm.setContentsMargins(0, 0, 0, 0)
            question = QLabel("すべての設定が初期値に戻ります。よろしいですか？")
            question.setWordWrap(True)
            self.confirm_yes = QPushButton("初期化する")
            theme.style(self.confirm_yes, lambda p: f"color: {p.red};")
            self.confirm_no = QPushButton("キャンセル")
            self.confirm_yes.clicked.connect(self._confirmed)
            self.confirm_no.clicked.connect(self._cancel_reset)
            confirm.addWidget(question, 1)
            confirm.addWidget(self.confirm_yes)
            confirm.addWidget(self.confirm_no)
            self.confirm.hide()
            outer.addWidget(self.confirm)
            self._pending_reset: str | None = None
        outer.addWidget(self.message)
        outer.addWidget(self.note)
        self.note.setVisible(False)
        if vm.write is WriteKind.RESET:
            self.extra_note = _small("すべての設定を初期値に戻し、デバイスを再起動します")
            outer.addWidget(self.extra_note)

    @property
    def hex_mode(self) -> bool:
        if self.vm.write is WriteKind.HEX_ONLY:
            return True
        return self.mode_buttons is not None and self.mode_buttons[1].isChecked()

    def _mode_changed(self, index: int) -> None:
        if self.pages is not None:
            self.pages.setCurrentIndex(index)
        self.note.setVisible(index == 1)

    def _write_value_clicked(self) -> None:
        editor = self.value_edit
        text = editor.currentText() if isinstance(editor, QComboBox) else editor.text()  # type: ignore[union-attr]
        self._run(self._write(lambda p: p.write_value(self.key, text)))

    def _write_hex_clicked(self) -> None:
        assert self.hex_edit is not None
        text = self.hex_edit.text()
        presenter = self.table.presenter
        resetting = self.vm.write is WriteKind.RESET and presenter is not None
        if resetting and presenter.needs_confirmation(self.key, text):  # type: ignore[union-attr]
            self._ask_reset(text)
            return
        self._run(self._write(lambda p: p.write_hex(self.key, text)))

    def _ask_reset(self, hex_value: str | None = None) -> None:
        assert self.confirm is not None
        self._pending_reset = hex_value if isinstance(hex_value, str) else None
        self._controls.hide()
        self.confirm.show()

    def _cancel_reset(self) -> None:
        assert self.confirm is not None
        self.confirm.hide()
        self._controls.show()

    def _confirmed(self) -> None:
        self._cancel_reset()
        self._run(self._write(lambda p: p.reset(self.key)))

    # ---- actions ----

    def _run(self, action: Awaitable[None]) -> None:
        asyncio.ensure_future(action)

    async def _read(self) -> None:
        await self._call(lambda p: p.read(self.key))

    async def _notify(self, on: bool) -> None:
        await self._call(lambda p: p.set_notify(self.key, on))

    async def _write(self, call: _Call) -> None:
        vm = await self._call(call)
        if vm is not None and vm.message:
            self.table.say(f"{vm.title}: {vm.message}")
            if vm.message_ok and isinstance(self.value_edit, QComboBox):
                self._set_choice(vm.value)

    async def _call(self, call: _Call) -> RowViewModel | None:
        presenter = self.table.presenter
        if presenter is None or self._busy:
            return None
        self._busy = True
        self._sync_enabled()
        try:
            vm = await call(presenter)
        finally:
            self._busy = False
        self.update(vm)
        return vm

    # ---- display ----

    def update(self, vm: RowViewModel) -> None:
        self.vm = vm
        self.value.setText(vm.value)
        self.raw.setText(vm.raw)
        self.updated.setText(vm.updated)
        self.notify_button.setChecked(vm.notify_on)
        self.notify_button.setText("Notify ON" if vm.notify_on else "Notify OFF")
        on = vm.notify_on
        theme.style(self.notify_button, lambda p: _notify_on_style(p) if on else "")
        self.notify_button.setToolTip(
            "Notify を受信中です。クリックで停止します"
            if vm.notify_on
            else "Notify は停止中です。クリックで受信を再開します"
        )
        if self.hex_edit is not None and vm.hex_placeholder:
            self.hex_edit.setPlaceholderText(vm.hex_placeholder)
        if isinstance(self.value_edit, QComboBox) and not self._choice_set and vm.updated:
            self._set_choice(vm.value)
        self.message.setText(vm.message)
        tone = "green" if vm.message_ok else "red"
        theme.style(self.message, lambda p: f"color: {getattr(p, tone)};")
        if vm.changed:
            self._show_change()
        else:
            self._style_value()
        self._sync_enabled()

    def _set_choice(self, value: str) -> None:
        assert isinstance(self.value_edit, QComboBox)
        label = value.rsplit(" (", 1)[0]  # the codec shows "label (number)"
        index = self.value_edit.findText(label)
        if index >= 0:
            self.value_edit.setCurrentIndex(index)
            self._choice_set = True

    def _show_change(self) -> None:
        """REQ-DIA-014: a short glow, or a static mark when the OS reduces motion."""
        if self.table.reduce_motion:
            self._marked = True
            self._style_value()
            # Tied to the label, so a row deleted meanwhile (a disconnect) never fires.
            QTimer.singleShot(_MARK_MS, self.value, self._unmark)
        else:
            self._flash.stop()
            self._flash.start()

    def _unmark(self) -> None:
        self._marked = False
        self._style_value()

    @property
    def flashing(self) -> bool:
        return self._flash.state() == QVariantAnimation.State.Running or self._marked

    def _style_value(self, flash: float = 0.0) -> None:
        vm, marked = self.vm, self._marked
        tone = "red" if vm.is_error else "green" if vm.notify_on else "ink"

        def make(p: Palette) -> str:
            style = f"font-size: 15px; color: {getattr(p, tone)}; padding: 1px 3px;"
            if flash > 0:
                green = p.q("green")
                style += (
                    f" background: rgba({green.red()}, {green.green()}, {green.blue()},"
                    f" {0.38 * flash:.3f});"
                )
            if marked:
                style += f" border-bottom: 2px dotted {p.green};"
            return style

        theme.style(self.value, make)

    def matches(self, query: str) -> bool:
        return matches(query, self.vm.title, self.key)

    def set_shown(self, shown: bool) -> None:
        for widget in (self.head, self.value_box, self.write_box, self.rule):
            if widget is not None:
                widget.setVisible(shown)

    def set_state(self, *, bound: bool, writable: bool, ota_active: bool = False) -> None:
        self._bound, self._writable = bound, writable
        self._locked = ota_active and self.key == OTA_STATUS  # REQ-DIA-036
        self._sync_enabled()

    def _sync_enabled(self) -> None:
        live = self._bound and not self._busy
        self.read_button.setEnabled(live)
        self.notify_button.setEnabled(live and not self._locked)
        self.notify_button.setToolTip(
            "OTA の間は、進捗を受け取るため切り替えられません" if self._locked else ""
        )
        can_write = live and self._writable  # REQ-WRT-002
        self.write_box.setEnabled(can_write)


class CharacteristicTable(QWidget):
    def __init__(self, *, reduce_motion: bool = False) -> None:
        super().__init__()
        self.reduce_motion = reduce_motion
        self.presenter: CharacteristicPresenter | None = None
        self._rows: dict[str, _Row] = {}
        self._layout_keys: list[list[str]] = []
        self._writable = False
        self._ota_active = False
        self._on_status: StatusCallback | None = None
        self._sections: list[tuple[_SectionHeader, list[str]]] = []
        self._query = ""

        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(8, 8, 8, 8)
        self._grid.setHorizontalSpacing(12)
        self._grid.setVerticalSpacing(0)
        self._grid.setColumnStretch(1, 1)
        self._grid.setColumnMinimumWidth(0, 260)
        self._grid.setColumnMinimumWidth(2, 360)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidget(self._grid_host)

        self._placeholder = QLabel("接続すると、characteristic の一覧がここに表示されます")
        theme.style(self._placeholder, lambda p: f"color: {p.mute};")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._scroll)
        outer.addWidget(self._placeholder)
        self._scroll.hide()

    def set_status_callback(self, callback: StatusCallback) -> None:
        self._on_status = callback

    def say(self, text: str) -> None:
        if self._on_status is not None:
            self._on_status(text)

    def row(self, key: str) -> _Row:
        return self._rows[key]

    def focus_row(self, key: str) -> None:
        """Scroll to a row's write field and put the cursor in it (REQ-DIA-004)."""
        row = self._rows.get(key)
        if row is None:
            return
        if row.mode_buttons is not None and not row.mode_buttons[0].isChecked():
            row.mode_buttons[0].click()
        self._scroll.ensureWidgetVisible(row.write_box)
        editor = row.value_edit or row.hex_edit
        if editor is not None:
            editor.setFocus()

    @property
    def row_keys(self) -> list[str]:
        return list(self._rows)

    async def bind(self, presenter: CharacteristicPresenter) -> None:
        """Attach to a freshly connected device. After a reconnect the same layout
        keeps its row widgets, so typed input survives the reconnect."""
        self.presenter = presenter
        sections = await presenter.load(self._on_row)
        if self.presenter is not presenter:
            return  # detached while loading
        keys = [[row.key for row in s.rows] for s in sections]
        if keys != self._layout_keys:
            self._rebuild(sections)
            self._layout_keys = keys
        else:
            for section in sections:
                for vm in section.rows:
                    self._rows[vm.key].update(vm)
        self._placeholder.hide()
        self._scroll.show()
        self._sync()

    async def detach(self) -> None:
        """Stop Notify but keep the last values on screen (REQ-CON-022)."""
        presenter, self.presenter = self.presenter, None
        if presenter is not None:
            await presenter.stop()
            for key, row in self._rows.items():
                row.update(presenter.row(key))
        self._sync()

    async def unbind(self) -> None:
        await self.detach()
        self._clear()
        self._layout_keys = []
        self._scroll.hide()
        self._placeholder.show()

    def set_writable(self, writable: bool, *, ota_active: bool = False) -> None:
        self._writable, self._ota_active = writable, ota_active
        self._sync()

    def _on_row(self, vm: RowViewModel) -> None:
        row = self._rows.get(vm.key)
        if row is not None:
            row.update(vm)

    def _sync(self) -> None:
        bound = self.presenter is not None
        for row in self._rows.values():
            row.set_state(bound=bound, writable=self._writable, ota_active=self._ota_active)

    def _clear(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._rows.clear()
        self._sections.clear()

    def _rebuild(self, sections: list[SectionViewModel]) -> None:
        self._clear()
        line = 0
        for section in sections:
            header = _SectionHeader(section)
            header.clicked.connect(self._apply_filter)
            self._grid.addWidget(header, line, 0, 1, 3)
            line += 1
            keys: list[str] = []
            for vm in section.rows:
                row = _Row(self, vm)
                self._grid.addWidget(row.head, line, 0)
                self._grid.addWidget(row.value_box, line, 1)
                self._grid.addWidget(row.write_box, line, 2)
                line += 1
                row.rule = QFrame()
                row.rule.setFrameShape(QFrame.Shape.HLine)
                theme.style(row.rule, lambda p: f"color: {p.line};")
                self._grid.addWidget(row.rule, line, 0, 1, 3)
                line += 1
                self._rows[vm.key] = row
                keys.append(vm.key)
            self._sections.append((header, keys))
        self._grid.setRowStretch(line, 1)
        self._apply_filter()

    # ---- folding and filtering (the top bar's filter) ----

    def set_filter(self, query: str) -> None:
        self._query = query
        self._apply_filter()

    def section(self, title: str) -> _SectionHeader:
        return next(h for h, _ in self._sections if h.title == title)

    def visible_keys(self) -> list[str]:
        return [k for k, row in self._rows.items() if not row.head.isHidden()]

    def _apply_filter(self) -> None:
        for header, keys in self._sections:
            hits = [k for k in keys if self._rows[k].matches(self._query)]
            header.setVisible(bool(hits) or not self._query)
            header.show_count(len(hits), len(keys))
            for key in keys:
                self._rows[key].set_shown(header.is_open and key in hits)


class _SectionHeader(QFrame):
    """One service, as the header of a folder-like group; a click folds its rows
    (REQ-UI-003)."""

    clicked = Signal()

    def __init__(self, section: SectionViewModel) -> None:
        super().__init__()
        self.setObjectName("sh")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title = section.title
        self.is_open = True
        self._label = QLabel()
        self._uuid = _small(section.uuid)
        self._mark = QLabel("−")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(8)
        layout.addWidget(IconLabel("folder", size=16))
        layout.addWidget(self._label)
        layout.addWidget(self._uuid, 1)
        layout.addWidget(self._mark)
        tint = "panel" if section.known else "amber_tint"
        theme.style(
            self,
            lambda p, t=tint: (
                f"QFrame#sh {{ background: {getattr(p, t)}; border: 1px solid {p.line};"
                " border-radius: 6px; margin-top: 10px; }"
                f" QFrame#sh QLabel {{ color: {p.ink}; background: transparent; }}"
            ),
        )

    def show_count(self, shown: int, total: int) -> None:
        count = f"{shown}/{total}" if shown != total else str(total)
        self._label.setText(f"<b>{self.title}</b>&nbsp;&nbsp;({count})")

    def toggle(self) -> None:
        self.is_open = not self.is_open
        self._mark.setText("−" if self.is_open else "+")
        self.clicked.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle()
        super().mousePressEvent(event)


def _small(text: str) -> QLabel:
    label = QLabel(text)
    theme.style(label, lambda p: f"color: {p.mute}; font-size: 11px;")
    return label


def _value_editor(vm: RowViewModel) -> QLineEdit | QComboBox:
    """REQ-WRT-004: an input that fits the type."""
    if vm.input is InputKind.CHOICE:
        combo = QComboBox()
        combo.addItems(list(vm.choices))
        return combo
    edit = QLineEdit()
    if vm.input is InputKind.INTEGER:
        edit.setPlaceholderText("整数")
    elif vm.input is InputKind.DECIMAL:
        edit.setPlaceholderText("数値")
    elif vm.max_bytes:
        edit.setPlaceholderText(f"{vm.max_bytes} バイトまで")
    return edit
