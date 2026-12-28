"""The time display (REQ-LOG-005) starts as 時刻 and survives a restart."""

from ble_diag_console.adapters.presenters.recording_presenter import TimeAxis
from ble_diag_console.application.ble_log import Level
from ble_diag_console.infrastructure.display_preferences import QSettingsLogLevel, QSettingsTimeAxis


def test_time_axis_defaults_to_clock_and_round_trips(tmp_path):
    path = tmp_path / "prefs.ini"
    assert QSettingsTimeAxis(path).get() is TimeAxis.CLOCK

    QSettingsTimeAxis(path).set(TimeAxis.ELAPSED)

    assert QSettingsTimeAxis(path).get() is TimeAxis.ELAPSED


def test_a_change_of_the_time_axis_reaches_every_listener(tmp_path):
    setting = QSettingsTimeAxis(tmp_path / "prefs.ini")
    heard = []
    setting.subscribe(heard.append)

    setting.set(TimeAxis.ELAPSED)
    setting.set(TimeAxis.ELAPSED)  # unchanged: nobody is told again

    assert heard == [TimeAxis.ELAPSED]


def test_log_level_defaults_to_info_and_round_trips(tmp_path):  # REQ-LOG-002
    path = tmp_path / "prefs.ini"
    assert QSettingsLogLevel(path).get() is Level.INFO

    QSettingsLogLevel(path).set(Level.DEBUG)

    assert QSettingsLogLevel(path).get() is Level.DEBUG
