"""Composition root: build the container and launch the GUI.

Validates the configured profile before opening any window, so a broken
bundled profile fails fast with a clear message instead of surfacing midway
through a session (the first time a diagnostics read touches it, after
connecting to a device).
"""

import sys

from .domain.errors import AoiToothError
from .infrastructure.container import Container
from .infrastructure.legacy_settings import migrate_legacy_settings
from .ui.gui.app import main as run_gui


def main() -> int:
    migrate_legacy_settings()
    container = Container()
    try:
        _ = container.profile
    except AoiToothError as exc:
        print(f"bundled profile {container.profile_name!r} is invalid: {exc}", file=sys.stderr)
        return 1
    return run_gui(container)


if __name__ == "__main__":
    raise SystemExit(main())
