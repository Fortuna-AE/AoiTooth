"""qasync bootstrap: one asyncio+Qt event loop, no thread hops between them.

Not wired into ``__main__.py`` yet — ``python -m ble_diag_console`` still runs
the profile-validation smoke check so CI stays headless. Launch this directly
for real-hardware/manual runs::

    python -m ble_diag_console.ui.gui.app
"""

import asyncio
import sys

import qasync
from PySide6.QtWidgets import QApplication

from ...infrastructure.container import Container
from .main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    event_loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(event_loop)

    container = Container()
    window = MainWindow(container)
    window.show()

    with event_loop:
        event_loop.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
