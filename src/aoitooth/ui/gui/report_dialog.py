"""「不具合報告…」 dialog (REQ-RPT-001〜003): a note on what happened, and the
files the zip will hold. Binds to a :class:`ReportPresenter` only."""

import html
from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.report_presenter import ReportPresenter
from . import theme

AskSavePath = Callable[[str], Path | None]


class ReportDialog(QDialog):
    def __init__(
        self,
        presenter: ReportPresenter,
        address: str | None,
        *,
        ask_save_path: AskSavePath,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._presenter = presenter
        self._address = address
        self._ask_save_path = ask_save_path
        self.saved_message = ""
        self.setWindowTitle("不具合報告を保存")
        self.setModal(True)

        note = QLabel(
            "報告に必要な情報を 1 つの zip にまとめます。firmware 担当にそのまま送ってください。"
        )
        note.setWordWrap(True)
        self.memo = QPlainTextEdit()
        self.memo.setPlaceholderText(
            "例: OTA の 40% 付近で切断され、その後スキャンしても見つからない"
        )
        self.memo.setFixedHeight(90)
        self.files = QLabel()
        self.files.setWordWrap(True)
        self.message = QLabel()
        self.cancel_button = QPushButton("キャンセル")
        self.cancel_button.clicked.connect(lambda: self.reject())
        self.save_button = QPushButton("保存")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(lambda: self.save())

        foot = QHBoxLayout()
        foot.addWidget(self.message, 1)
        foot.addWidget(self.cancel_button)
        foot.addWidget(self.save_button)
        layout = QVBoxLayout(self)
        layout.addWidget(note)
        layout.addWidget(QLabel("起きたこと・直前の操作"))
        layout.addWidget(self.memo)
        layout.addWidget(QLabel("含まれるファイル"))
        layout.addWidget(self.files)
        layout.addLayout(foot)
        self.resize(520, 380)
        self.show_files()
        self.memo.setFocus()

    def show_files(self) -> None:
        items = "".join(
            f"<li><code>{html.escape(f.name)}</code> <small>{f.size_text}</small><br>"
            f"<small>{html.escape(f.description)}</small></li>"
            for f in self._presenter.files(self._address, self.memo.toPlainText())
        )
        self.files.setText(f"<ul style='margin:0'>{items}</ul>")

    def save(self) -> None:
        path = self._ask_save_path(self._presenter.filename(self._address))
        if path is None:
            self.message.setText("保存を取り消しました")
            return
        try:
            self.saved_message = self._presenter.save(self._address, self.memo.toPlainText(), path)
        except OSError as exc:
            self.message.setText(f"保存できませんでした: {exc}")
            theme.style(self.message, lambda p: f"color: {p.red};")
            return
        self.accept()
