"""OTA tab: pick a firmware image, compare versions, run the transfer and follow the
five steps to the version check (REQ-OTA-001〜010).

Binds to an :class:`OtaPresenter` only — never touches a use case or port
directly. One presenter per session (see ``Container.new_ota_presenter``); it stays
bound through the reboot and reconnect, so the outcome remains on the tab.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.ota_presenter import (
    STEP_LABELS,
    OtaPresenter,
    OtaProgressViewModel,
    OtaViewModel,
    StepState,
)
from . import theme

StatusCallback = Callable[[str], None]
AskOpenPath = Callable[[], Path | None]


class OtaView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._presenter: OtaPresenter | None = None
        self._running = False
        self._writable = False
        self._ota_active = False
        self._on_status: StatusCallback = lambda _text: None
        self.ask_open_path: AskOpenPath = self._ask_open_path

        self._path_edit = QLineEdit()
        self._path_edit.setReadOnly(True)
        self._path_edit.setPlaceholderText("ファームウェア (.bin) を選択...")
        self._browse_button = QPushButton("ファイルを選択…")
        self._browse_button.clicked.connect(lambda: self.browse())
        file_row = QHBoxLayout()
        file_row.addWidget(self._path_edit, 1)
        file_row.addWidget(self._browse_button)

        self.size_label = QLabel("イメージサイズ: —")
        theme.style(self.size_label, lambda p: f"color: {p.mute}; font-size: 11px;")
        self.versions = QLabel()  # REQ-OTA-003

        self.start_button = QPushButton("Start OTA")
        self.start_button.setEnabled(False)
        self.start_button.clicked.connect(lambda: asyncio.ensure_future(self.start()))
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(lambda: self.cancel())
        button_row = QHBoxLayout()
        button_row.addWidget(self.start_button)
        button_row.addWidget(self.cancel_button)
        button_row.addStretch()

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_text = QLabel()  # REQ-OTA-004
        theme.style(self.progress_text, lambda p: f"color: {p.mute}; font-size: 11px;")

        # REQ-OTA-005: the five steps, each with its outcome.
        steps = QGridLayout()
        steps.setHorizontalSpacing(10)
        self.step_marks: list[QLabel] = []
        self.step_notes: list[QLabel] = []
        for i, label in enumerate(STEP_LABELS):
            mark, title, note = QLabel("・"), QLabel(label), QLabel()
            theme.style(note, lambda p: f"color: {p.mute};")
            steps.addWidget(mark, i, 0)
            steps.addWidget(title, i, 1)
            steps.addWidget(note, i, 2)
            self.step_marks.append(mark)
            self.step_notes.append(note)
        steps.setColumnStretch(2, 1)
        self.state_label = QLabel()
        self.message = QLabel()
        self.message.setWordWrap(True)

        outer = QVBoxLayout(self)
        outer.addLayout(file_row)
        outer.addWidget(self.size_label)
        outer.addWidget(self.versions)
        outer.addLayout(button_row)
        outer.addWidget(self.progress_bar)
        outer.addWidget(self.progress_text)
        outer.addSpacing(8)
        outer.addWidget(self.state_label)
        outer.addLayout(steps)
        outer.addWidget(self.message)
        outer.addStretch()

    @property
    def bound(self) -> bool:
        return self._presenter is not None

    def set_status_callback(self, callback: StatusCallback) -> None:
        self._on_status = callback

    async def bind(self, presenter: OtaPresenter) -> None:
        self._presenter = presenter
        self._path_edit.clear()
        self.progress_bar.setValue(0)
        self.progress_text.setText("")
        self._show(None)
        self._sync()

    async def unbind(self) -> None:
        if self._presenter is not None and self._running:
            self._presenter.request_cancel()
        self._presenter = None
        self._sync()

    def set_state(self, *, writable: bool, ota_active: bool) -> None:
        """REQ-OTA-010: follow the session."""
        self._writable, self._ota_active = writable, ota_active
        self._sync()

    # ---- the image ----

    def _ask_open_path(self) -> Path | None:
        path, _ = QFileDialog.getOpenFileName(
            self, "ファームウェアを選択", "", "Firmware image (*.bin);;All files (*)"
        )
        return Path(path) if path else None

    def browse(self) -> None:
        path = self.ask_open_path()
        if path is None or self._presenter is None:
            return
        try:
            image = path.read_bytes()
        except OSError as exc:
            self._on_status(f"ファイルを読めませんでした: {exc}")
            return
        self._presenter.choose(image, path.name)
        self._path_edit.setText(str(path))
        self._refresh_image()
        self._sync()

    def _refresh_image(self) -> None:
        if self._presenter is not None:
            self.size_label.setText(self._presenter.image_text())
            self.versions.setText(self._presenter.versions_text())

    # ---- the run ----

    async def start(self) -> None:
        presenter = self._presenter
        if presenter is None or not presenter.has_image or self._running:
            return
        self._running = True
        self.progress_bar.setValue(0)
        self._sync()
        self._on_status(
            "OTA を開始しました（初回の Write で OS のペアリングが必要になることがある）"
        )
        try:
            vm = await presenter.run(self._on_progress, self._on_change)
        except Exception as exc:  # could not start (the session refused)
            self._on_status(f"OTA を開始できませんでした: {exc}")
        else:
            self._show(vm)
            self._on_status(vm.message)
        finally:
            self._running = False
            self._refresh_image()
            self._sync()

    def cancel(self) -> None:
        if self._presenter is not None:
            self._presenter.request_cancel()
            self._on_status("キャンセル中…")

    def _on_progress(self, vm: OtaProgressViewModel) -> None:
        self.progress_bar.setValue(vm.percent)
        self.progress_text.setText(f"{vm.display}　{vm.time_text}")

    def _on_change(self, vm: OtaViewModel) -> None:
        self._show(vm)
        self._sync()

    def _show(self, vm: OtaViewModel | None) -> None:
        if vm is None:
            self.state_label.setText("")
            self.message.setText("")
            for mark, note in zip(self.step_marks, self.step_notes, strict=True):
                mark.setText("・")
                note.setText("")
            return
        self.state_label.setText(f"<b>{vm.state_text}</b>")
        self.message.setText(vm.message)
        tone = vm.tone
        theme.style(self.message, lambda p: f"color: {getattr(p, tone)};" if tone else "")
        for step, mark, note in zip(vm.steps, self.step_marks, self.step_notes, strict=True):
            mark.setText(step.mark)
            note.setText(step.note)
            colour = {StepState.OK: "green", StepState.NG: "red"}.get(step.state, "mute")
            theme.style(mark, lambda p, c=colour: f"color: {getattr(p, c)}; font-weight: bold;")

    def _sync(self) -> None:
        presenter = self._presenter
        vm = presenter.view() if presenter is not None else None
        busy = self._running or self._ota_active
        cancellable = self._running and vm is not None and vm.cancellable
        self.start_button.setEnabled(
            presenter is not None and presenter.has_image and self._writable and not busy
        )
        self.cancel_button.setEnabled(cancellable)  # REQ-OTA-010
        self._browse_button.setEnabled(presenter is not None and not busy)
