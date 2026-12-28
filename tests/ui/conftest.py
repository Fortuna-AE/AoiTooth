"""Drive the real MainWindow offscreen against fake devices.

Every test gets its own window, Container and qasync event loop. Settings and files
go to the test's ``tmp_path``, never to the user's. An exception raised inside a Qt
slot or an asyncio task fails the test instead of only being printed. These tests
carry the ``gui`` marker: CI runs ``pytest -m "not gui"``.
"""

import asyncio
import os
import sys
import traceback
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PySide6")
pytest.importorskip("qasync")

import qasync  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ble_diag_console.adapters.codec import Codec  # noqa: E402
from ble_diag_console.adapters.presenters.recording_presenter import (  # noqa: E402
    RecordingPresenter,
)
from ble_diag_console.application.ble_log import BleLog  # noqa: E402
from ble_diag_console.application.connection import ConnectionSession  # noqa: E402
from ble_diag_console.application.devices import DeviceManager  # noqa: E402
from ble_diag_console.application.ports import DiscoveredDevice  # noqa: E402
from ble_diag_console.application.recording import Recorder  # noqa: E402
from ble_diag_console.infrastructure.container import Container  # noqa: E402
from ble_diag_console.infrastructure.display_preferences import (  # noqa: E402
    QSettingsLogLevel,
    QSettingsTimeAxis,
)
from ble_diag_console.ui.gui.main_window import MainWindow  # noqa: E402
from tests.adapters.test_characteristic_presenter import (  # noqa: E402
    FakeDevice,
    MemoryPreferences,
)

A = DiscoveredDevice("AA:AA", "XIAO-A", -50, connectable=True)
B = DiscoveredDevice("BB:BB", "XIAO-B", -70)
T0 = datetime(2026, 12, 28, 9, 0, 0)


class Scanner:
    """Continuous scan: the test calls ``found`` to hand in an advertisement."""

    def __init__(self) -> None:
        self.found: Callable[[DiscoveredDevice], None] | None = None

    async def start(self, callback) -> None:
        self.found = callback

    async def stop(self) -> None:
        pass


class Device(FakeDevice):
    """One link to a fake device. ``gui.fail[address] = n`` makes the next n
    connection attempts to that address fail."""

    gui: Gui

    def __init__(self, profile) -> None:
        super().__init__(profile)
        self.dropped: Callable[[], None] | None = None

    async def connect(self, address, *, on_disconnect=None) -> None:
        if self.gui.fail.get(address):
            self.gui.fail[address] -= 1
            raise ConnectionError("not found")
        self.dropped = on_disconnect
        self.gui.links[address] = self

    async def disconnect(self) -> None:
        pass

    async def is_connected(self) -> bool:
        return True


async def _never(_seconds: float) -> None:
    await asyncio.Event().wait()


async def _fast(_seconds: float) -> None:
    await asyncio.sleep(0)


class Gui:
    """A window wired to fakes, and the means to drive it."""

    def __init__(
        self,
        app: QApplication,
        tmp_path,
        *,
        advertised: tuple[DiscoveredDevice, ...] = (A,),
        device: type[Device] = Device,
        reduce_motion: bool = False,
        size: tuple[int, int] = (1280, 900),
    ) -> None:
        self.app = app
        self.tmp = tmp_path
        self.advertised = advertised
        self.scanner = Scanner()
        self.fail: dict[str, int] = {}
        self.links: dict[str, Device] = {}
        self.made: list[Device] = []
        self.clock = 0.0
        self.errors: list[str] = []
        self.recorder = Recorder(
            clock=lambda: self.clock,
            wall_clock=lambda: T0 + timedelta(seconds=self.clock),
            sleep=_never,
        )
        c = self.c = Container()
        device_class = type(device.__name__, (device,), {"gui": self})

        def transport():
            made = device_class(c.profile)
            self.made.append(made)
            return made

        async def during_round(_timeout: float) -> None:
            for ad in self.advertised:
                self.advertise(ad)
            await asyncio.sleep(0)

        codec = Codec(c.profile)

        def describe(uuid: str, raw: bytes) -> str | None:
            try:
                return str(codec.decode(c.profile.characteristic(uuid).name, raw))
            except Exception:
                return None

        def session(*args, **kwargs):
            return ConnectionSession(*args, sleep=_fast, **kwargs)

        prefs = tmp_path / "prefs.ini"
        c.__dict__["devices"] = DeviceManager(
            self.scanner,
            transport,
            c.profile,
            sleep=during_round,
            session_factory=session,
            recorder=self.recorder,
            log=BleLog(),
            describe=describe,
        )
        c.__dict__["notify_preferences"] = MemoryPreferences()
        c.__dict__["reduce_motion"] = reduce_motion
        c.__dict__["time_axis"] = QSettingsTimeAxis(prefs)
        c.__dict__["log_level"] = QSettingsLogLevel(prefs)
        c.__dict__["recording_presenter"] = RecordingPresenter(
            c.devices,
            c.profile,
            directory=tmp_path / "auto",
            now=lambda: T0 + timedelta(seconds=self.clock),
        )
        self.w = MainWindow(c)
        self.w.resize(*size)
        self.w.show()

    # ---- driving ----

    @property
    def dev(self) -> Device:
        """The newest link."""
        return self.made[-1]

    def advertise(self, ad: DiscoveredDevice) -> None:
        assert self.scanner.found is not None
        self.scanner.found(ad)

    async def settle(self, rounds: int = 10) -> None:
        for _ in range(rounds):
            await asyncio.sleep(0.01)

    async def connect(self, address: str = "AA:AA"):
        """Scan, open the device's page and connect; returns its DeviceView."""
        await self.w.scan()
        self.w.select(address)
        await self.w.connect_device(address)
        await self.settle()
        return self.w._views[address]

    def second(self, dev: Device | None = None, *, temp: int | None = None, rssi=None) -> None:
        """One recorded second, after the given Notify values."""
        dev = dev or self.dev
        if temp is not None:
            dev.notify("temperature", temp.to_bytes(2, "little", signed=True))
        if rssi is not None:
            dev.notify("rssi", rssi.to_bytes(1, "little", signed=True))
        self.clock += 1
        self.recorder.tick()

    def log_text(self) -> str:
        return self.w.log_pane.view.toPlainText()

    def run(self, scenario: Callable[[Gui], Awaitable[None]]) -> None:
        loop = qasync.QEventLoop(self.app)
        asyncio.set_event_loop(loop)
        loop.set_exception_handler(lambda _loop, ctx: self.errors.append(str(ctx)))
        hook = sys.excepthook
        sys.excepthook = lambda *exc: self.errors.append("".join(traceback.format_exception(*exc)))
        try:
            loop.run_until_complete(self._run(scenario))
        finally:
            sys.excepthook = hook
            self.w.close()
            self.w.deleteLater()
            loop.run_until_complete(asyncio.sleep(0))
            asyncio.set_event_loop(None)
            loop.close()
        assert not self.errors, "\n".join(self.errors)

    async def _run(self, scenario) -> None:
        try:
            await scenario(self)
        finally:
            await self.c.devices.shutdown()
            await self.settle(2)


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication([])


@pytest.fixture
def make_gui(qapp, tmp_path) -> Callable[..., Gui]:
    """``make_gui(**options)`` builds a fresh window; options as :class:`Gui`."""
    return lambda **options: Gui(qapp, tmp_path, **options)
