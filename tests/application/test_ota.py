import asyncio

import pytest

from ble_diag_console.application.ota import OtaSession
from ble_diag_console.domain.errors import OtaError
from ble_diag_console.domain.ota import OtaState
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class FakeTransport:
    """Records writes and lets the test drive OTA Status notifications by hand."""

    def __init__(self, *, fail_write_at: int | None = None) -> None:
        self.writes: list[tuple[str, bytes, bool]] = []
        self._status_callback = None
        self._fail_write_at = fail_write_at
        self._write_calls = 0

    async def subscribe(self, uuid, callback):
        self._status_callback = callback

    async def unsubscribe(self, uuid):
        self._status_callback = None

    async def write(self, uuid, data, *, response=True):
        call_index = self._write_calls
        self._write_calls += 1
        if self._fail_write_at is not None and call_index == self._fail_write_at:
            raise ConnectionError("simulated link loss")
        self.writes.append((uuid, bytes(data), response))

    def emit_status(self, data: bytes) -> None:
        self._status_callback(data)


def test_run_reports_progress_and_returns_on_success(profile):
    transport = FakeTransport()
    session = OtaSession(transport, profile, chunk_size=4, status_timeout=1.0)
    progress_events = []

    async def scenario():
        task = asyncio.ensure_future(
            session.run(b"\x01\x02\x03\x04\x05\x06\x07", on_progress=progress_events.append)
        )
        await asyncio.sleep(0)  # let run() send every chunk and reach the await on `done`
        transport.emit_status(b"\x01\x04\x00\x00\x00")
        transport.emit_status(b"\x02\x07\x00\x00\x00")
        return await task

    result = asyncio.run(scenario())

    control_uuid = profile.characteristic("ota_control").uuid
    data_uuid = profile.characteristic("ota_data").uuid
    assert transport.writes[0] == (control_uuid, b"\x01\x07\x00\x00\x00", True)
    assert transport.writes[1] == (data_uuid, b"\x01\x02\x03\x04", True)
    assert transport.writes[2] == (data_uuid, b"\x05\x06\x07", True)
    assert result.state == OtaState.SUCCESS
    assert result.bytes_written == 7
    assert [p.state for p in progress_events] == [OtaState.IN_PROGRESS, OtaState.SUCCESS]


def test_run_aborts_on_write_failure(profile):
    transport = FakeTransport(fail_write_at=2)  # fails on the second data chunk
    session = OtaSession(transport, profile, chunk_size=4, status_timeout=1.0)

    with pytest.raises(ConnectionError):
        asyncio.run(session.run(b"\x01\x02\x03\x04\x05\x06\x07"))

    control_uuid = profile.characteristic("ota_control").uuid
    assert transport.writes[-1][0] == control_uuid
    assert transport.writes[-1][1] == b"\x02"  # OTA_OP_ABORT


def test_run_aborts_when_cancelled(profile):
    transport = FakeTransport()
    session = OtaSession(transport, profile, chunk_size=4, status_timeout=1.0)
    calls = 0

    def is_cancelled():
        nonlocal calls
        calls += 1
        return calls > 1  # cancel before the second chunk

    with pytest.raises(OtaError, match="cancelled"):
        asyncio.run(session.run(b"\x01\x02\x03\x04\x05\x06\x07", is_cancelled=is_cancelled))

    control_uuid = profile.characteristic("ota_control").uuid
    assert transport.writes[-1] == (control_uuid, b"\x02", True)


def test_run_times_out_without_terminal_status(profile):
    transport = FakeTransport()
    session = OtaSession(transport, profile, chunk_size=4, status_timeout=0.05)

    with pytest.raises(OtaError, match="terminal OTA status"):
        asyncio.run(session.run(b"\x01\x02\x03\x04"))


def test_run_records_its_steps_and_logs_its_progress(profile):  # REQ-RPT-002, REQ-LOG-003
    from ble_diag_console.application.ble_log import Level
    from ble_diag_console.application.ota import StepState

    transport = FakeTransport()
    records, lines = [], []
    session = OtaSession(
        transport,
        profile,
        chunk_size=4,
        status_timeout=1.0,
        log=lambda level, text: lines.append((level, text)),
        on_record=records.append,
    )

    async def scenario():
        task = asyncio.ensure_future(session.run(b"\x00" * 10, name="fw.bin"))
        await asyncio.sleep(0)
        transport.emit_status(b"\x02\x0a\x00\x00\x00")
        return await task

    asyncio.run(scenario())

    (record,) = records
    assert (record.file, record.size, record.result) == ("fw.bin", 10, "SUCCESS")
    assert [s.state for s in record.steps] == [StepState.OK] * 4
    assert lines[0] == (Level.INFO, "OTA を開始: fw.bin（10 B）")
    assert (Level.DEBUG, "ota_data ×3（10 / 10 B、100%）") in lines
    assert (Level.INFO, "ota_data ×3 送信完了") in lines


def test_a_failed_write_marks_the_transfer_step(profile):
    from ble_diag_console.application.ota import StepState

    transport = FakeTransport(fail_write_at=2)  # START, chunk 1, then chunk 2 fails
    records = []
    session = OtaSession(transport, profile, chunk_size=4, on_record=records.append)

    with pytest.raises(ConnectionError):
        asyncio.run(session.run(b"\x00" * 10))

    steps = records[0].steps
    assert [s.state for s in steps] == [
        StepState.OK,
        StepState.OK,
        StepState.NG,
        StepState.PENDING,
    ]
    assert steps[2].note == records[0].result == "simulated link loss"
