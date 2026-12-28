"""``QSettings``-backed :class:`~aoitooth.application.ports.NotifyPreferencesPort`.

Stored under ``notify/<profile>/<key>``, so every device on the same profile starts
alike (REQ-DIA-033). QSettings keeps it in the platform's usual place (a plist on
macOS, the registry on Windows).
"""

from pathlib import Path

from PySide6.QtCore import QSettings

ORGANIZATION = "AoiTooth"
APPLICATION = "AoiTooth"
# Where settings were kept before the rename to AoiTooth (0.10.0).
LEGACY_ORGANIZATION = "ble-diag-console"
LEGACY_APPLICATION = "ble-diag-console"


class QSettingsNotifyPreferences:
    def __init__(self, path: Path | None = None) -> None:
        """``path`` stores to an INI file instead, for tests."""
        if path is None:
            self._settings = QSettings(ORGANIZATION, APPLICATION)
        else:
            self._settings = QSettings(str(path), QSettings.Format.IniFormat)

    def get(self, profile: str, key: str) -> bool | None:
        name = _key(profile, key)
        if not self._settings.contains(name):
            return None
        # INI and plist return different types for the same stored value.
        return str(self._settings.value(name)).lower() in ("true", "1")

    def set(self, profile: str, key: str, on: bool) -> None:
        self._settings.setValue(_key(profile, key), "true" if on else "false")
        self._settings.sync()


def _key(profile: str, key: str) -> str:
    # QSettings treats "/" as a group separator; characteristic names and UUIDs
    # contain none.
    return f"notify/{profile}/{key}"
