"""Display settings remembered across app runs: the time display shared by the
chart's enlarged view and the BLE log (REQ-DIA-006, REQ-LOG-005), and the BLE log's
level (REQ-LOG-002)."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSettings

from ..adapters.presenters.log_presenter import DEFAULT_LEVEL
from ..adapters.presenters.recording_presenter import TimeAxis
from ..application.ble_log import Level
from .notify_preferences import APPLICATION, ORGANIZATION

_TIME_AXIS = "display/time_axis"
_LOG_LEVEL = "display/log_level"


def _settings(path: Path | None) -> QSettings:
    """``path`` stores to an INI file instead, for tests."""
    if path is None:
        return QSettings(ORGANIZATION, APPLICATION)
    return QSettings(str(path), QSettings.Format.IniFormat)


class QSettingsTimeAxis:
    """One setting for every place that shows time; :meth:`subscribe` lets each of
    them follow a change made in another."""

    def __init__(self, path: Path | None = None) -> None:
        self._settings = _settings(path)
        self._listeners: list[Callable[[TimeAxis], None]] = []

    def get(self) -> TimeAxis:
        try:
            return TimeAxis(str(self._settings.value(_TIME_AXIS, TimeAxis.CLOCK.value)))
        except ValueError:
            return TimeAxis.CLOCK  # the initial value (REQ-LOG-005)

    def set(self, axis: TimeAxis) -> None:
        changed = axis is not self.get()
        self._settings.setValue(_TIME_AXIS, axis.value)
        self._settings.sync()
        if changed:
            for listener in self._listeners:
                listener(axis)

    def subscribe(self, listener: Callable[[TimeAxis], None]) -> None:
        self._listeners.append(listener)


class QSettingsLogLevel:
    def __init__(self, path: Path | None = None) -> None:
        self._settings = _settings(path)

    def get(self) -> Level:
        name = str(self._settings.value(_LOG_LEVEL, DEFAULT_LEVEL.name))
        return Level.__members__.get(name, DEFAULT_LEVEL)

    def set(self, level: Level) -> None:
        self._settings.setValue(_LOG_LEVEL, level.name)
        self._settings.sync()
