"""The time display (REQ-LOG-005) starts as 時刻 and survives a restart."""

from ble_diag_console.adapters.presenters.recording_presenter import TimeAxis
from ble_diag_console.infrastructure.display_preferences import QSettingsTimeAxis


def test_time_axis_defaults_to_clock_and_round_trips(tmp_path):
    path = tmp_path / "prefs.ini"
    assert QSettingsTimeAxis(path).get() is TimeAxis.CLOCK

    QSettingsTimeAxis(path).set(TimeAxis.ELAPSED)

    assert QSettingsTimeAxis(path).get() is TimeAxis.ELAPSED
