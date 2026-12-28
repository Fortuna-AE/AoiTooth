"""Recording use case: one row per second from connect, per device (REQ-REC-001).

Values are taken where they arrive — the transport — so a Notify started by any
part of the app (the Characteristic table, OTA's own ``ota_status``) is recorded.
A second in which a value did not arrive by Notify stays empty for it, and a second
spent disconnected is empty for all (REQ-DIA-005, REQ-REC-002). The recording of
a device outlives its session and is dropped when the user connects to it again
(REQ-REC-003). Deals only in raw bytes; formatting is an adapter's job.
Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from datetime import datetime

from ..domain.session import Phase, SessionState
from .ports import BleTransportPort, DisconnectCallback, DiscoveredService, NotifyCallback

TICK = 1.0  # seconds per row

Row = dict[str, bytes]  # characteristic UUID → the last value notified in that second
RecordListener = Callable[[str], None]  # called with the address after rows are added
Sleep = Callable[[float], Awaitable[None]]


class Recording:
    """One connection's history. Row ``k`` covers seconds ``[k, k+1)`` after
    ``started_at``."""

    def __init__(self, started_at: datetime, start: float) -> None:
        self.started_at = started_at
        self._start = start
        self.rows: list[Row] = []
        self.latest: dict[str, bytes] = {}  # last value seen by Read or Notify
        self.updated: dict[str, datetime] = {}  # when each latest value arrived
        self.services: list[DiscoveredService] = []  # the last discover result
        self._current: Row = {}
        self.ended_at: datetime | None = None

    def value(self, uuid: str, raw: bytes, *, notified: bool, at: datetime | None = None) -> None:
        self.latest[uuid] = raw
        if at is not None:
            self.updated[uuid] = at
        if notified:
            self._current[uuid] = raw

    def tick(self, now: float, *, live: bool) -> int:
        """Close every second that has passed by ``now``. Seconds missed while no
        tick ran (the session had given up) are padded as empty. Returns how many
        rows were added."""
        due = int(now - self._start)
        added = 0
        while len(self.rows) < due:
            last = len(self.rows) == due - 1
            self.rows.append(dict(self._current) if live and last else {})
            added += 1
        if added:
            self._current = {}
        return added


class RecordingTransport:
    """Wraps a transport and hands every value read or notified to the device's
    recording."""

    def __init__(
        self,
        inner: BleTransportPort,
        sink: Callable[[str, bytes, bool], None],
        on_discover: Callable[[list[DiscoveredService]], None] | None = None,
    ) -> None:
        self._inner = inner
        self._sink = sink
        self._on_discover = on_discover

    async def connect(
        self, address: str, *, on_disconnect: DisconnectCallback | None = None
    ) -> None:
        await self._inner.connect(address, on_disconnect=on_disconnect)

    async def disconnect(self) -> None:
        await self._inner.disconnect()

    async def is_connected(self) -> bool:
        return await self._inner.is_connected()

    async def discover(self) -> list[DiscoveredService]:
        services = await self._inner.discover()
        if self._on_discover is not None:
            self._on_discover(services)
        return services

    async def read(self, uuid: str) -> bytes:
        raw = await self._inner.read(uuid)
        self._sink(uuid, raw, False)
        return raw

    async def write(self, uuid: str, data: bytes, *, response: bool = True) -> None:
        await self._inner.write(uuid, data, response=response)

    async def subscribe(self, uuid: str, callback: NotifyCallback) -> None:
        def tapped(raw: bytes) -> None:
            self._sink(uuid, raw, True)
            callback(raw)

        await self._inner.subscribe(uuid, tapped)

    async def unsubscribe(self, uuid: str) -> None:
        await self._inner.unsubscribe(uuid)


class Recorder:
    """Keeps each device's recording and adds a row per second while its session
    is connected or reconnecting (REQ-REC-012)."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = datetime.now,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._clock = clock
        self._wall_clock = wall_clock
        self._sleep = sleep
        self._recordings: dict[str, Recording] = {}
        self._phases: dict[str, Phase] = {}
        self._listeners: list[RecordListener] = []
        self._task: asyncio.Task[None] | None = None

    def subscribe(self, listener: RecordListener) -> None:
        self._listeners.append(listener)

    def recording(self, address: str) -> Recording | None:
        return self._recordings.get(address)

    def begin(self, address: str) -> None:
        """A new session: drop the previous recording of this device (REQ-REC-003)."""
        self._recordings[address] = Recording(self._wall_clock(), self._clock())

    def wrap(self, address: str, transport: BleTransportPort) -> BleTransportPort:
        def sink(uuid: str, raw: bytes, notified: bool) -> None:
            recording = self._recordings.get(address)
            if recording is not None and recording.ended_at is None:
                recording.value(uuid, raw, notified=notified, at=self._wall_clock())

        def discovered(services: list[DiscoveredService]) -> None:
            recording = self._recordings.get(address)
            if recording is not None:
                recording.services = list(services)

        return RecordingTransport(transport, sink, discovered)

    def on_state(self, address: str, state: SessionState) -> None:
        recording = self._recordings.get(address)
        if recording is None:
            return
        if state.phase is Phase.IDLE:
            self._phases.pop(address, None)
            if recording.ended_at is None:
                recording.ended_at = self._wall_clock()
        else:
            self._phases[address] = state.phase
        self._run_ticker()

    def tick(self) -> None:
        """Add the rows that are due. The ticker calls this every second."""
        now = self._clock()
        for address, phase in list(self._phases.items()):
            if phase not in (Phase.CONNECTED, Phase.RECONNECTING):
                continue  # connecting for the first time, or given up
            recording = self._recordings[address]
            if recording.tick(now, live=phase is Phase.CONNECTED):
                for listener in self._listeners:
                    listener(address)

    async def shutdown(self) -> None:
        self._phases.clear()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def _run_ticker(self) -> None:
        if not self._phases or self._task is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no event loop (a synchronous caller); tick() can still be called
        self._task = loop.create_task(self._ticker())

    async def _ticker(self) -> None:
        try:
            while self._phases:
                await self._sleep(TICK)
                self.tick()
        finally:
            self._task = None
