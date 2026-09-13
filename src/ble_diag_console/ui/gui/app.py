"""qasync bootstrap: one asyncio+Qt event loop, no thread hops between them.

``python -m ble_diag_console`` is the normal way to launch this (composition
root: ``__main__.py``). Run this module directly for a default-wired instance
without going through the profile pre-flight check there::

    python -m ble_diag_console.ui.gui.app
"""

import asyncio
import sys

import qasync
from PySide6.QtWidgets import QApplication

from ...infrastructure.container import Container
from .main_window import MainWindow


def main(container: Container | None = None) -> int:
    app = QApplication(sys.argv)
    event_loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(event_loop)

    window = MainWindow(container or Container())
    window.show()

    with event_loop:
        event_loop.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
