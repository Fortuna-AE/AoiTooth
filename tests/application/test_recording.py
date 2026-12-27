"""Recording: one row per second from connect (REQ-REC-001), gaps for seconds without
a Notify or without a link (REQ-DIA-005, REQ-REC-002, REQ-REC-012), kept after the
session ends until the next connect (REQ-REC-003)."""

import asyncio
from datetime import datetime

from ble_diag_console.application.recording import Recorder
from ble_diag_console.domain.session import Phase, SessionState

T0 = datetime(2026, 12, 28, 9, 0, 0)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class Transport:
    def __init__(self):
        self.callbacks = {}

    async def connect(self, address, *, on_disconnect=None):
        pass

    async def read(self, uuid):
        return b"\x05"

    async def subscribe(self, uuid, callback):
        self.callbacks[uuid] = callback

    async def unsubscribe(self, uuid):
        self.callbacks.pop(uuid)


def state(phase):
    return SessionState(phase=phase)


def setup():
    clock = Clock()
    recorder = Recorder(clock=clock, wall_clock=lambda: T0, sleep=_never)
    recorder.begin("A")
    transport = Transport()
    wrapped = recorder.wrap("A", transport)
    return recorder, clock, transport, wrapped


async def _never(_seconds):
    await asyncio.Event().wait()


def test_a_row_holds_the_last_notify_of_its_second():
    async def scenario():
        recorder, clock, transport, wrapped = setup()
        await wrapped.subscribe("t", lambda raw: None)
        recorder.on_state("A", state(Phase.CONNECTED))
        transport.callbacks["t"](b"\x01")
        transport.callbacks["t"](b"\x02")
        clock.now += 1
        recorder.tick()
        clock.now += 1
        recorder.tick()  # nothing arrived in this second
        rows = recorder.recording("A").rows
        await recorder.shutdown()
        return rows

    assert asyncio.run(scenario()) == [{"t": b"\x02"}, {}]


def test_reads_update_the_latest_value_but_not_the_rows():
    async def scenario():
        recorder, clock, _, wrapped = setup()
        recorder.on_state("A", state(Phase.CONNECTED))
        await wrapped.read("thr")
        clock.now += 1
        recorder.tick()
        recording = recorder.recording("A")
        await recorder.shutdown()
        return recording

    recording = asyncio.run(scenario())
    assert recording.latest == {"thr": b"\x05"}
    assert recording.rows == [{}]


def test_reconnecting_seconds_are_empty_and_given_up_seconds_are_padded():
    async def scenario():
        recorder, clock, transport, wrapped = setup()
        await wrapped.subscribe("t", lambda raw: None)
        recorder.on_state("A", state(Phase.CONNECTED))
        transport.callbacks["t"](b"\x01")
        recorder.on_state("A", state(Phase.RECONNECTING))
        clock.now += 1
        recorder.tick()  # REQ-REC-012: still a row, but empty
        recorder.on_state("A", state(Phase.LOST))
        clock.now += 3
        recorder.tick()  # given up: no rows
        stalled = len(recorder.recording("A").rows)
        recorder.on_state("A", state(Phase.CONNECTED))
        transport.callbacks["t"](b"\x09")
        clock.now += 1
        recorder.tick()
        rows = recorder.recording("A").rows
        await recorder.shutdown()
        return stalled, rows

    stalled, rows = asyncio.run(scenario())
    assert stalled == 1
    assert rows == [{}, {}, {}, {}, {"t": b"\x09"}]


def test_recording_outlives_the_session_until_the_next_connect():
    async def scenario():
        recorder, clock, transport, wrapped = setup()
        await wrapped.subscribe("t", lambda raw: None)
        recorder.on_state("A", state(Phase.CONNECTED))
        transport.callbacks["t"](b"\x01")
        clock.now += 1
        recorder.tick()
        recorder.on_state("A", state(Phase.IDLE))
        transport.callbacks["t"](b"\x02")  # late Notify after the end: ignored
        clock.now += 5
        recorder.tick()
        before = recorder.recording("A")
        recorder.begin("A")
        after = recorder.recording("A")
        await recorder.shutdown()
        return before, after

    before, after = asyncio.run(scenario())
    assert before.rows == [{"t": b"\x01"}]
    assert before.ended_at == T0
    assert after is not before and after.rows == []


def test_listeners_hear_about_new_rows():
    async def scenario():
        recorder, clock, _, _ = setup()
        heard = []
        recorder.subscribe(heard.append)
        recorder.on_state("A", state(Phase.CONNECTED))
        recorder.tick()  # less than a second: nothing
        clock.now += 1
        recorder.tick()
        await recorder.shutdown()
        return heard

    assert asyncio.run(scenario()) == ["A"]


def test_the_ticker_adds_rows_on_its_own():
    clock = Clock()

    async def sleep(_seconds):
        clock.now += 1
        await asyncio.sleep(0)

    async def scenario():
        recorder = Recorder(clock=clock, wall_clock=lambda: T0, sleep=sleep)
        recorder.begin("A")
        recorder.on_state("A", state(Phase.CONNECTED))
        for _ in range(5):
            await asyncio.sleep(0)
        rows = len(recorder.recording("A").rows)
        await recorder.shutdown()
        return rows

    assert asyncio.run(scenario()) >= 3
