"""Charts and recording controls on the Diagnostics tab: the 60-second bar charts
(REQ-DIA-001〜005), the enlarged view of one chart (REQ-DIA-003, REQ-DIA-006) and
the CSV / auto-recording bar (REQ-REC-001, REQ-REC-010). Binds to a
:class:`RecordingPresenter` only. Requirement IDs refer to
``docs/20-requirements/requirements.md``.
"""

from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QKeySequence, QMouseEvent, QPainter, QPaintEvent, QPen, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...adapters.presenters.recording_presenter import (
    WINDOW,
    ChartViewModel,
    TimeAxis,
    axis_label,
    stats_text,
)
from . import theme
from .theme import Palette

_AXIS_MIN_W = 36  # left margin for the y labels, widened to fit them
_X_LABELS_H = 16
_STEP = 8  # px per bar in the enlarged view (6 px bar + 2 px gap)
_LABEL_EVERY = 30  # seconds between x labels in the enlarged view


def _red_button(p: Palette) -> str:
    return (
        f"QPushButton {{ color: {p.bg}; background: {p.red}; border-radius: 4px;"
        " padding: 4px 12px; }"
    )


class BarChart(QWidget):
    """Bars, one per second. ``step`` None fits ``WINDOW`` slots to the width, the
    newest at the right; a number gives that many pixels per bar from the left."""

    clicked = Signal()
    threshold_clicked = Signal()

    def __init__(self, *, step: int | None = None) -> None:
        super().__init__()
        self._step = step
        self._chart: ChartViewModel | None = None
        self._started_at: datetime | None = None
        self._axis = TimeAxis.CLOCK
        self._threshold_box = QRectF()
        self.setMinimumHeight(110)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def show_chart(
        self, chart: ChartViewModel, started_at: datetime | None, axis: TimeAxis
    ) -> None:
        self._chart, self._started_at, self._axis = chart, started_at, axis
        if self._step is not None:
            self.setMinimumWidth(self._axis_width() + len(chart.values) * self._step + 8)
        self.update()

    @property
    def chart(self) -> ChartViewModel | None:
        return self._chart

    def _axis_width(self) -> int:
        if self._chart is None:
            return _AXIS_MIN_W
        metrics = self.fontMetrics()
        widest = max(metrics.horizontalAdvance(_n(v)) for v in (self._chart.low, self._chart.high))
        return max(_AXIS_MIN_W, widest + 10)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt override)
        if (
            self._chart is not None
            and self._chart.threshold_key
            and (self._threshold_box.contains(event.position()))
        ):
            self.threshold_clicked.emit()  # REQ-DIA-004
        else:
            self.clicked.emit()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt override)
        chart = self._chart
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bottom_margin = _X_LABELS_H if self._step is not None else 0
        axis_w = self._axis_width()
        plot = QRectF(axis_w, 6, self.width() - axis_w - 4, self.height() - 10 - bottom_margin)
        palette = theme.current()
        painter.fillRect(plot, palette.q("panel"))
        painter.setPen(QPen(palette.q("line")))
        painter.drawRect(plot)
        if chart is None:
            return
        painter.setPen(QPen(palette.q("mute")))
        painter.drawText(
            QRectF(0, plot.top() - 4, axis_w - 4, 14), Qt.AlignmentFlag.AlignRight, _n(chart.high)
        )
        painter.drawText(
            QRectF(0, plot.bottom() - 10, axis_w - 4, 14),
            Qt.AlignmentFlag.AlignRight,
            _n(chart.low),
        )

        def y_of(value: float) -> float:
            share = (value - chart.low) / (chart.high - chart.low)
            return plot.bottom() - max(0.0, min(1.0, share)) * plot.height()

        values = chart.values
        if self._step is None:
            slot = plot.width() / WINDOW
            first_x = plot.right() - len(values) * slot
        else:
            slot = float(self._step)
            first_x = plot.left()
        width = max(slot * 0.75, 1.0)
        for k, value in enumerate(values):
            x = first_x + k * slot
            if value is None:  # REQ-DIA-005: a gap, never the previous value
                painter.fillRect(QRectF(x, plot.bottom() - 2, width, 2), palette.q("missing"))
                continue
            tone = "red" if chart.over(value) else "blue_strong" if k == len(values) - 1 else "blue"
            color = palette.q(tone)
            top = y_of(value)
            painter.fillRect(QRectF(x, top, width, plot.bottom() - top), color)

        self._threshold_box = QRectF()
        if chart.threshold is not None:
            y = y_of(chart.threshold)
            pen = QPen(palette.q("red"))
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            label = chart.threshold_text
            text_w = painter.fontMetrics().horizontalAdvance(label) + 10
            box = QRectF(plot.right() - text_w - 2, y - 16, text_w, 15)
            painter.fillRect(box, palette.q("bg", 220))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
            self._threshold_box = box.adjusted(-4, -4, 4, 8)

        if self._step is not None and self._started_at is not None:  # REQ-DIA-006
            painter.setPen(QPen(palette.q("mute")))
            for k in range(0, len(values), _LABEL_EVERY):
                index = chart.offset + k
                x = first_x + k * slot
                painter.drawText(
                    QRectF(x - 2, plot.bottom() + 2, 80, _X_LABELS_H),
                    Qt.AlignmentFlag.AlignLeft,
                    axis_label(self._started_at, index, self._axis),
                )


def _n(value: float) -> str:
    return f"{value:g}"


class SmallChart(QWidget):
    """One 60-second chart with its current value (REQ-DIA-001, REQ-DIA-002)."""

    def __init__(self, key: str) -> None:
        super().__init__()
        self.key = key
        self.title = QLabel(f"<b>{key}</b>")
        self.current = QLabel("—")
        self.current.setStyleSheet("font-size: 15px;")
        head = QHBoxLayout()
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.current)
        self.bars = BarChart()
        self.bars.setToolTip("クリックで接続開始から表示")
        caption = QHBoxLayout()
        for text, align in (
            (f"{WINDOW} 秒前", Qt.AlignmentFlag.AlignLeft),
            ("クリックで接続開始から表示", Qt.AlignmentFlag.AlignCenter),
            ("現在", Qt.AlignmentFlag.AlignRight),
        ):
            label = QLabel(text)
            theme.style(label, lambda p: f"color: {p.mute}; font-size: 10px;")
            label.setAlignment(align)
            caption.addWidget(label, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(2)
        layout.addLayout(head)
        layout.addWidget(self.bars, 1)
        layout.addLayout(caption)
        theme.style(
            self,
            lambda p: (
                f"SmallChart {{ background: {p.bg}; border: 1px solid {p.line};"
                " border-radius: 6px; }"
            ),
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)

    def show_chart(self, chart: ChartViewModel, started_at: datetime | None) -> None:
        self.current.setText(chart.current)
        self.bars.show_chart(chart, started_at, TimeAxis.CLOCK)


class ZoomView(QWidget):
    """One chart over the whole recording, scrolled horizontally (REQ-DIA-003)."""

    back_requested = Signal()
    threshold_clicked = Signal(str)
    axis_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.key: str | None = None
        back = QPushButton("← 推移に戻る")
        back.clicked.connect(lambda: self.back_requested.emit())
        self.title = QLabel()
        self.axis = QComboBox()
        self.axis.addItem("時刻", TimeAxis.CLOCK)
        self.axis.addItem("接続からの経過", TimeAxis.ELAPSED)
        self.axis.currentIndexChanged.connect(
            lambda _: self.axis_changed.emit(self.axis.currentData())
        )
        self.current = QLabel()
        self.current.setStyleSheet("font-size: 15px;")
        head = QHBoxLayout()
        head.addWidget(back)
        head.addWidget(self.title)
        head.addSpacing(12)
        head.addWidget(QLabel("目盛り"))
        head.addWidget(self.axis)
        head.addStretch(1)
        head.addWidget(self.current)
        self.stats = QLabel()
        self.bars = BarChart(step=_STEP)
        self.bars.setMinimumHeight(220)
        self.bars.threshold_clicked.connect(
            lambda: self.threshold_clicked.emit(
                self.bars.chart.threshold_key if self.bars.chart else ""
            )
        )
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.bars)
        self.scroll.setWidgetResizable(False)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.scroll.setMinimumHeight(250)
        self.note = QLabel()
        theme.style(self.note, lambda p: f"color: {p.mute};")
        layout = QVBoxLayout(self)
        layout.addLayout(head)
        layout.addWidget(self.stats)
        layout.addWidget(self.scroll)
        layout.addWidget(self.note)
        layout.addStretch(1)
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(self.back_requested.emit)

    def set_axis(self, axis: TimeAxis) -> None:
        self.axis.blockSignals(True)
        self.axis.setCurrentIndex(self.axis.findData(axis))
        self.axis.blockSignals(False)

    def show_chart(self, chart: ChartViewModel, started_at: datetime | None, total: int) -> None:
        self.key = chart.key
        axis = self.axis.currentData()
        bar = self.scroll.horizontalScrollBar()
        at_end = bar.value() >= bar.maximum() - _STEP * 2
        self.title.setText(f"<b>{chart.key}</b>")
        self.current.setText(chart.current)
        self.stats.setText(stats_text(chart, total))
        self.bars.setFixedHeight(self.scroll.viewport().height() or 230)
        self.bars.show_chart(chart, started_at, axis)
        self.bars.resize(self.bars.minimumWidth(), self.bars.height())
        if at_end:  # follow the newest bar only when already looking at it
            bar.setValue(bar.maximum())
        unit = "時刻（時:分:秒）" if axis is TimeAxis.CLOCK else "接続からの経過時間（分:秒）"
        self.note.setText(
            f"横にスクロールすると、接続開始まで遡れます。目盛りは{unit}です。Esc キーで戻ります。"
        )


class RecordingBar(QWidget):
    """「CSV で保存」 and 自動記録 (REQ-REC-001, REQ-REC-010)."""

    save_requested = Signal()
    auto_toggled = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.info = QLabel()
        self.message = QLabel()
        self.save_button = QPushButton("CSV で保存")
        self.save_button.clicked.connect(lambda: self.save_requested.emit())
        self.auto_button = QPushButton("自動記録 OFF")
        self.auto_button.setCheckable(True)
        self.auto_button.clicked.connect(
            lambda: self.auto_toggled.emit(self.auto_button.isChecked())
        )
        self.auto_info = QLabel()
        theme.style(self.auto_info, lambda p: f"color: {p.red};")
        self.auto_info.setWordWrap(True)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(self.info)
        line.addStretch(1)
        line.addWidget(self.message)
        line.addWidget(self.save_button)
        line.addWidget(self.auto_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 2)
        layout.setSpacing(2)
        layout.addLayout(line)
        layout.addWidget(self.auto_info)
        self.auto_info.hide()

    def show_state(self, info: str, auto_on: bool, auto_info: str) -> None:
        self.info.setText(info)
        self.auto_button.setChecked(auto_on)
        self.auto_button.setText("自動記録 ON" if auto_on else "自動記録 OFF")
        theme.style(self.auto_button, lambda p: _red_button(p) if auto_on else "")
        self.auto_button.setToolTip(
            "ファイルへの自動記録を停止します"
            if auto_on
            else "受信した値を 1 秒ごとにファイルへ書き足します"
        )
        self.auto_info.setText(auto_info)
        self.auto_info.setVisible(bool(auto_info))


class ChartsRow(QWidget):
    zoom_requested = Signal(str)
    threshold_clicked = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._charts: dict[str, SmallChart] = {}
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(8, 2, 8, 4)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(180)

    def chart(self, key: str) -> SmallChart:
        return self._charts[key]

    def show_charts(self, charts: list[ChartViewModel], started_at: datetime | None) -> None:
        keys = [c.key for c in charts]
        if keys != list(self._charts):
            self._rebuild(keys)
        for chart in charts:
            self._charts[chart.key].show_chart(chart, started_at)
        self.setVisible(bool(charts))

    def _rebuild(self, keys: list[str]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._charts = {}
        for key in keys:
            small = SmallChart(key)
            small.bars.clicked.connect(_emitter(self.zoom_requested, key))
            small.bars.threshold_clicked.connect(
                lambda s=small: self.threshold_clicked.emit(s.bars.chart.threshold_key or "")
            )
            self._layout.addWidget(small, 1)
            self._charts[key] = small


def _emitter(signal: Signal, value: str) -> Callable[[], None]:  # type: ignore[valid-type]
    return lambda: signal.emit(value)  # type: ignore[attr-defined]
