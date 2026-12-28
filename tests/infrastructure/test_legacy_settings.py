"""Settings saved under the old name ``ble-diag-console`` carry over to AoiTooth."""

from PySide6.QtCore import QSettings

from aoitooth.application.ble_log import Level
from aoitooth.infrastructure.display_preferences import QSettingsLogLevel
from aoitooth.infrastructure.legacy_settings import migrate_legacy_settings
from aoitooth.infrastructure.notify_preferences import QSettingsNotifyPreferences


def _ini(path):
    return QSettings(str(path), QSettings.Format.IniFormat)


def test_old_settings_are_copied_into_an_empty_store(tmp_path):
    old_path, new_path = tmp_path / "old.ini", tmp_path / "new.ini"
    QSettingsNotifyPreferences(old_path).set("xiao-esp32c3", "temperature", False)
    QSettingsLogLevel(old_path).set(Level.WARN)

    assert migrate_legacy_settings(_ini(new_path), _ini(old_path)) == 2

    assert QSettingsNotifyPreferences(new_path).get("xiao-esp32c3", "temperature") is False
    assert QSettingsLogLevel(new_path).get() is Level.WARN
    assert _ini(old_path).allKeys()  # the old store is left alone


def test_a_store_already_in_use_is_not_overwritten(tmp_path):
    old_path, new_path = tmp_path / "old.ini", tmp_path / "new.ini"
    QSettingsNotifyPreferences(old_path).set("xiao-esp32c3", "temperature", False)
    QSettingsNotifyPreferences(new_path).set("xiao-esp32c3", "temperature", True)

    assert migrate_legacy_settings(_ini(new_path), _ini(old_path)) == 0
    assert QSettingsNotifyPreferences(new_path).get("xiao-esp32c3", "temperature") is True


def test_nothing_to_copy_without_old_settings(tmp_path):
    assert migrate_legacy_settings(_ini(tmp_path / "new.ini"), _ini(tmp_path / "old.ini")) == 0
