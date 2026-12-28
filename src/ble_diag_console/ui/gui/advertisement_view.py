"""Advertisement detail (the device page, before connecting): REQ-SCN-005, REQ-SCN-006.

Binds to :class:`~ble_diag_console.adapters.presenters.device_presenter.AdvertisementViewModel`
only.
"""

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ...adapters.presenters.device_presenter import AdvertisementViewModel
from . import theme

# Scale of the RSSI trend; BLE RSSI practically stays within this range.
_RSSI_FLOOR = -100
_RSSI_CEIL = -30


class RssiTrend(QWidget):
    """A small line of the recent RSSI samples, oldest on the left."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(240, 48)
        self._samples: tuple[int, ...] = ()

    def set_samples(self, samples: tuple[int, ...]) -> None:
        self._samples = samples
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = theme.current()
        painter.fillRect(self.rect(), palette.q("panel"))
        if len(self._samples) < 2:
            return
        w, h, n = self.width(), self.height(), len(self._samples)
        span = _RSSI_CEIL - _RSSI_FLOOR

        def point(i: int, rssi: int) -> QPointF:
            level = (min(max(rssi, _RSSI_FLOOR), _RSSI_CEIL) - _RSSI_FLOOR) / span
            return QPointF(i * (w - 1) / (n - 1), (h - 4) * (1 - level) + 2)

        painter.setPen(QPen(palette.q("blue"), 1.5))
        points = [point(i, r) for i, r in enumerate(self._samples)]
        for a, b in zip(points, points[1:], strict=False):
            painter.drawLine(a, b)


class AdvertisementView(QWidget):
    save_previous_requested = Signal()

    def __init__(self, *, show_title: bool = True) -> None:
        super().__init__()
        # REQ-REC-003: the last connection's recording, until the next connect.
        self.previous_info = QLabel()
        self.previous_info.setWordWrap(True)
        self.previous_message = QLabel()
        self.previous_save = QPushButton("CSV で保存")
        self.previous_save.clicked.connect(lambda: self.save_previous_requested.emit())
        self.previous = QWidget()
        previous = QHBoxLayout(self.previous)
        previous.setContentsMargins(8, 6, 8, 6)
        previous.addWidget(self.previous_info, 1)
        previous.addWidget(self.previous_message)
        previous.addWidget(self.previous_save)
        self.previous.setObjectName("previous")
        theme.style(
            self.previous,
            lambda p: f"QWidget#previous {{ background: {p.blue_tint}; border-radius: 4px; }}",
        )
        self.previous.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.previous.hide()
        self._title = QLabel()
        self._title.setStyleSheet("font-size: 16px; font-weight: bold;")
        self._title.setVisible(show_title)  # the device page names it in its heading
        self._note = QLabel("接続せずに得られる情報（アドバタイズ）")
        theme.style(self._note, lambda p: f"color: {p.mute};")
        self._rssi = QLabel()
        self._trend = RssiTrend()
        self._address = QLabel()
        self._address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._address_note = QLabel()
        theme.style(self._address_note, lambda p: f"color: {p.mute}; font-size: 11px;")
        self._address_note.setWordWrap(True)
        self._fields = {
            key: QLabel()
            for key in (
                "connectable",
                "tx_power",
                "service_uuids",
                "firmware",
                "manufacturer_data",
                "service_data",
            )
        }
        for label in self._fields.values():
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setWordWrap(True)

        form = QFormLayout()
        # macOS centres a form and keeps fields narrow, which cut wrapped text short.
        form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("RSSI", self._rssi)
        form.addRow("直近の推移", self._trend)
        form.addRow("アドレス", self._address)
        form.addRow("", self._address_note)
        form.addRow("接続可否", self._fields["connectable"])
        form.addRow("TX Power", self._fields["tx_power"])
        form.addRow("Service UUID", self._fields["service_uuids"])
        form.addRow("firmware", self._fields["firmware"])
        form.addRow("Manufacturer data", self._fields["manufacturer_data"])
        form.addRow("Service data", self._fields["service_data"])
        layout = QVBoxLayout(self)
        layout.addWidget(self.previous)
        layout.addWidget(self._title)
        layout.addWidget(self._note)
        layout.addLayout(form)
        layout.addStretch()

    def show_previous(self, info: str | None) -> None:
        if self.previous_info.text() != (info or ""):
            self.previous_message.setText("")
        self.previous_info.setText(info or "")
        self.previous.setVisible(bool(info))

    def show_advertisement(self, adv: AdvertisementViewModel) -> None:
        self._title.setText(adv.label)
        self._rssi.setText(adv.rssi)
        self._trend.set_samples(adv.rssi_history)
        self._address.setText(adv.address)
        self._address_note.setText(adv.address_note)
        self._address_note.setVisible(bool(adv.address_note))
        self._fields["connectable"].setText(adv.connectable)
        self._fields["tx_power"].setText(adv.tx_power)
        self._fields["service_uuids"].setText("\n".join(adv.service_uuids) or "—")
        self._fields["firmware"].setText(adv.firmware)
        self._fields["manufacturer_data"].setText("\n".join(adv.manufacturer_data) or "—")
        self._fields["service_data"].setText("\n".join(adv.service_data) or "—")
