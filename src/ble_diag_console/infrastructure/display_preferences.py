"""The time display shared by the chart's enlarged view and the BLE log
(REQ-DIA-006, REQ-LOG-005), remembered across app runs."""

from pathlib import Path

from PySide6.QtCore import QSettings

from ..adapters.presenters.recording_presenter import TimeAxis
from .notify_preferences import APPLICATION, ORGANIZATION

_KEY = "display/time_axis"


class QSettingsTimeAxis:
    def __init__(self, path: Path | None = None) -> None:
        """``path`` stores to an INI file instead, for tests."""
        if path is None:
            self._settings = QSettings(ORGANIZATION, APPLICATION)
        else:
            self._settings = QSettings(str(path), QSettings.Format.IniFormat)

    def get(self) -> TimeAxis:
        try:
            return TimeAxis(str(self._settings.value(_KEY, TimeAxis.CLOCK.value)))
        except ValueError:
            return TimeAxis.CLOCK  # the initial value (REQ-LOG-005)

    def set(self, axis: TimeAxis) -> None:
        self._settings.setValue(_KEY, axis.value)
        self._settings.sync()
