"""Whether the OS asks apps to reduce motion (REQ-DIA-014). Qt exposes no API for
this, so it is read from the platform directly. Anything unreadable counts as
"not reduced", which keeps the normal animation."""

import subprocess
import sys


def reduce_motion() -> bool:
    try:
        if sys.platform == "darwin":
            return _macos()
        if sys.platform == "win32":
            return _windows()
    except Exception:
        return False
    return False


def _macos() -> bool:
    result = subprocess.run(
        ["defaults", "read", "com.apple.universalaccess", "reduceMotion"],
        capture_output=True,
        text=True,
        timeout=2,
        check=False,
    )
    return result.returncode == 0 and result.stdout.strip() == "1"


def _windows() -> bool:
    import ctypes

    spi_getclientareaanimation = 0x1042
    enabled = ctypes.c_bool(True)
    ok = ctypes.windll.user32.SystemParametersInfoW(  # type: ignore[attr-defined]
        spi_getclientareaanimation, 0, ctypes.byref(enabled), 0
    )
    return bool(ok) and not enabled.value
