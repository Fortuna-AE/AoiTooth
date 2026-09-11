"""Access to profiles shipped inside the package.

The profile files live under ``ble_diag_console/resources/profiles`` and are
included as package data, so they are present in a Briefcase-built app bundle.
"""

from importlib.resources import files

from ..adapters.yaml_profile_repository import YamlProfileRepository

_PROFILES_PACKAGE = "ble_diag_console.resources.profiles"


def bundled_profile_repository() -> YamlProfileRepository:
    sources: dict[str, str] = {}
    for entry in files(_PROFILES_PACKAGE).iterdir():
        if entry.name.endswith(".yml"):
            sources[entry.name[: -len(".yml")]] = entry.read_text(encoding="utf-8")
    return YamlProfileRepository(sources)
