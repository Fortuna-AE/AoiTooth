"""Smoke entry point for the pure core.

Loads every bundled profile, builds a codec for it, and prints a one-line
summary. Exits non-zero if any profile fails to validate. The real command-line
interface will live in ``ble_diag_console.ui.cli`` once the BLE layer exists.
"""

import sys

from .adapters.codec import Codec
from .domain.errors import BleDiagError
from .infrastructure.resources import bundled_profile_repository


def main() -> int:
    repository = bundled_profile_repository()
    names = repository.available()
    if not names:
        print("no bundled profiles found", file=sys.stderr)
        return 1

    status = 0
    for name in names:
        try:
            profile = repository.get(name)
        except BleDiagError as exc:
            print(f"{name}: INVALID - {exc}", file=sys.stderr)
            status = 1
            continue
        Codec(profile)
        characteristic_count = sum(len(service.characteristics) for service in profile.services)
        print(
            f"{name}: {len(profile.services)} services, "
            f"{characteristic_count} characteristics "
            f"(firmware contract {profile.targets_firmware_contract or 'unknown'})"
        )
    return status


if __name__ == "__main__":
    raise SystemExit(main())
