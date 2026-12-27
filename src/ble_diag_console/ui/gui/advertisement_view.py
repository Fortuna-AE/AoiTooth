"""Advertisement detail (right side, before connecting): REQ-SCN-005, REQ-SCN-006.

Binds to :class:`~ble_diag_console.adapters.presenters.device_presenter.AdvertisementViewModel`
only.
"""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QFormLayout, QLabel, QVBoxLayout, QWidget

from ...adapters.presenters.device_presenter import AdvertisementViewModel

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
        painter.fillRect(self.rect(), QColor("#f5f5f5"))
        if len(self._samples) < 2:
            return
        w, h, n = self.width(), self.height(), len(self._samples)
        span = _RSSI_CEIL - _RSSI_FLOOR

        def point(i: int, rssi: int) -> QPointF:
            level = (min(max(rssi, _RSSI_FLOOR), _RSSI_CEIL) - _RSSI_FLOOR) / span
            return QPointF(i * (w - 1) / (n - 1), (h - 4) * (1 - level) + 2)

        painter.setPen(QPen(QColor("#1f6feb"), 1.5))
        points = [point(i, r) for i, r in enumerate(self._samples)]
        for a, b in zip(points, points[1:], strict=False):
            painter.drawLine(a, b)


class AdvertisementView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._title = QLabel()
        self._title.setStyleSheet("font-size: 16px; font-weight: bold;")
        self._note = QLabel("接続せずに得られる情報（アドバタイズ）")
        self._note.setStyleSheet("color: #666666;")
        self._rssi = QLabel()
        self._trend = RssiTrend()
        self._address = QLabel()
        self._address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._address_note = QLabel()
        self._address_note.setStyleSheet("color: #666666; font-size: 11px;")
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
        layout.addWidget(self._title)
        layout.addWidget(self._note)
        layout.addLayout(form)
        layout.addStretch()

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
