"""qasync bootstrap: one asyncio+Qt event loop, no thread hops between them.

``python -m aoitooth`` is the normal way to launch this (composition
root: ``__main__.py``). Run this module directly for a default-wired instance
without going through the profile pre-flight check there::

    python -m aoitooth.ui.gui.app
"""

import asyncio
import sys

import qasync
from PySide6.QtWidgets import QApplication

from ...infrastructure.container import Container
from .icon import app_icon
from .main_window import MainWindow


def main(container: Container | None = None) -> int:
    _use_own_taskbar_entry()
    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())  # the Dock on macOS, the taskbar and title bar on Windows
    event_loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(event_loop)

    window = MainWindow(container or Container())
    window.show()

    with event_loop:
        event_loop.run_forever()
    return 0


def _use_own_taskbar_entry() -> None:
    """Run from ``python`` on Windows, the taskbar groups the app with Python and
    shows Python's icon; an app ID of its own gives it its own entry and icon."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AoiTooth")


if __name__ == "__main__":
    raise SystemExit(main())
