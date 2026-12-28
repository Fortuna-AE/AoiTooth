"""OTA tab: pick a firmware image, start the transfer, watch progress, cancel.

Binds to an :class:`OtaPresenter` only — never touches a use case or port
directly. A new presenter is expected per upload attempt (see
``Container.new_ota_presenter``), so :meth:`bind` is called again to retry
after a failure.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.ota_presenter import OtaPresenter, OtaProgressViewModel
from . import theme

StatusCallback = Callable[[str], None]


class OtaView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._presenter: OtaPresenter | None = None
        self._image: bytes | None = None
        self._running = False
        self._on_status: StatusCallback = lambda _text: None

        self._path_edit = QLineEdit()
        self._path_edit.setReadOnly(True)
        self._path_edit.setPlaceholderText("ファームウェア (.bin) を選択...")
        self._browse_button = QPushButton("ファイルを選択…")
        self._browse_button.clicked.connect(self._on_browse_clicked)

        file_row = QHBoxLayout()
        file_row.addWidget(self._path_edit, 1)
        file_row.addWidget(self._browse_button)

        self._size_label = QLabel("イメージサイズ: —")
        theme.style(self._size_label, lambda p: f"color: {p.mute}; font-size: 11px;")

        self._start_button = QPushButton("Start OTA")
        self._start_button.setEnabled(False)
        self._start_button.clicked.connect(self._on_start_clicked)
        self._cancel_button = QPushButton("Cancel")
        self._cancel_button.setEnabled(False)
        self._cancel_button.clicked.connect(self._on_cancel_clicked)

        button_row = QHBoxLayout()
        button_row.addWidget(self._start_button)
        button_row.addWidget(self._cancel_button)
        button_row.addStretch()

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._state_label = QLabel("IDLE")
        theme.style(self._state_label, lambda p: f"color: {p.mute}; font-size: 11px;")

        outer = QVBoxLayout(self)
        outer.addLayout(file_row)
        outer.addWidget(self._size_label)
        outer.addLayout(button_row)
        outer.addWidget(self._progress_bar)
        outer.addWidget(self._state_label)
        outer.addStretch()

    def set_status_callback(self, callback: StatusCallback) -> None:
        self._on_status = callback

    async def bind(self, presenter: OtaPresenter) -> None:
        self._presenter = presenter
        self._reset()

    async def unbind(self) -> None:
        if self._presenter is not None and self._running:
            self._presenter.request_cancel()
        self._presenter = None
        self._reset()

    def _reset(self) -> None:
        self._image = None
        self._path_edit.clear()
        self._size_label.setText("イメージサイズ: —")
        self._start_button.setEnabled(False)
        self._cancel_button.setEnabled(False)
        self._progress_bar.setValue(0)
        self._state_label.setText("IDLE")

    def _on_browse_clicked(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "ファームウェアを選択", "", "Firmware image (*.bin);;All files (*)"
        )
        if not path:
            return
        with open(path, "rb") as f:
            image = f.read()
        self._image = image
        self._path_edit.setText(path)
        self._size_label.setText(f"イメージサイズ: {len(image):,} バイト")
        self._start_button.setEnabled(bool(image))

    def _on_start_clicked(self) -> None:
        asyncio.ensure_future(self._start())

    async def _start(self) -> None:
        if self._presenter is None or not self._image:
            return
        self._running = True
        self._start_button.setEnabled(False)
        self._browse_button.setEnabled(False)
        self._cancel_button.setEnabled(True)
        self._on_status(
            "OTA を開始しました（初回の Write で OS のペアリングが必要になることがある）"
        )

        try:
            name = Path(self._path_edit.text()).name
            result = await self._presenter.run(self._image, self._on_progress, name=name)
        except Exception as exc:
            self._state_label.setText(f"ERROR: {exc}")
            self._on_status(f"OTA に失敗しました: {exc}")
        else:
            self._state_label.setText(f"状態: {result.state.name}")
            self._on_status(
                "OTA が完了しました。デバイスが再起動します"
                if result.state.name == "SUCCESS"
                else f"OTA が失敗しました: {result.state.name}"
            )
        finally:
            self._running = False
            self._cancel_button.setEnabled(False)
            self._browse_button.setEnabled(True)
            self._start_button.setEnabled(bool(self._image))

    def _on_progress(self, vm: OtaProgressViewModel) -> None:
        self._progress_bar.setValue(vm.percent)
        self._state_label.setText(f"状態: {vm.state.name} ・ {vm.display}")

    def _on_cancel_clicked(self) -> None:
        if self._presenter is not None:
            self._presenter.request_cancel()
            self._on_status("キャンセル中...")
