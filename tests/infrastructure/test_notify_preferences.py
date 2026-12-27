"""The Notify ON/OFF memory survives a new instance, i.e. an app restart (REQ-DIA-033)."""

from ble_diag_console.infrastructure.notify_preferences import QSettingsNotifyPreferences


def test_choices_round_trip_per_profile(tmp_path):
    path = tmp_path / "prefs.ini"
    first = QSettingsNotifyPreferences(path)
    first.set("xiao-esp32c3", "temperature", False)
    first.set("xiao-esp32c3", "e1a3c0d2-5b7f-4c11-9e2a-3f6d8b0c4a17", True)

    again = QSettingsNotifyPreferences(path)

    assert again.get("xiao-esp32c3", "temperature") is False
    assert again.get("xiao-esp32c3", "e1a3c0d2-5b7f-4c11-9e2a-3f6d8b0c4a17") is True
    assert again.get("xiao-esp32c3", "uptime") is None
    assert again.get("other-profile", "temperature") is None
