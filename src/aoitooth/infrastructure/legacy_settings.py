"""Carry settings over from the name the app had before AoiTooth (``ble-diag-console``).

Runs once at startup: only while the new store is still empty, so a later change is
never overwritten by the old values. The old store is left as it was.
"""

from PySide6.QtCore import QSettings

from .notify_preferences import (
    APPLICATION,
    LEGACY_APPLICATION,
    LEGACY_ORGANIZATION,
    ORGANIZATION,
)


def migrate_legacy_settings(new: QSettings | None = None, old: QSettings | None = None) -> int:
    """Copy every key from the old store into an empty new one; returns how many."""
    new = new if new is not None else QSettings(ORGANIZATION, APPLICATION)
    old = old if old is not None else QSettings(LEGACY_ORGANIZATION, LEGACY_APPLICATION)
    # On macOS a QSettings also reads the system-wide preferences as fallbacks, so
    # without this an unused store would look full and the old one would copy them.
    new.setFallbacksEnabled(False)
    old.setFallbacksEnabled(False)
    if new.allKeys():
        return 0
    keys = old.allKeys()
    for key in keys:
        new.setValue(key, old.value(key))
    new.sync()
    return len(keys)
