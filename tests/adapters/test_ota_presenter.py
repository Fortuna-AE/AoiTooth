import asyncio

import pytest

from ble_diag_console.adapters.presenters.ota_presenter import OtaPresenter
from ble_diag_console.application.ota import OtaSession
from ble_diag_console.domain.errors import OtaError
from ble_diag_console.domain.ota import OtaState
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class FakeTransport:
    """Same shape as tests/application/test_ota.py's fake: records writes and
    lets the test drive OTA Status notifications by hand."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, bytes, bool]] = []
        self._status_callback = None

    async def subscribe(self, uuid, callback):
        self._status_callback = callback

    async def unsubscribe(self, uuid):
        self._status_callback = None

    async def write(self, uuid, data, *, response=True):
        self.writes.append((uuid, bytes(data), response))
        await asyncio.sleep(0)  # a real transport yields control per write; model that here

    def emit_status(self, data: bytes) -> None:
        self._status_callback(data)


def test_run_reports_progress_view_models_with_percent_and_bytes(profile):
    transport = FakeTransport()
    presenter = OtaPresenter(OtaSession(transport, profile, chunk_size=4, status_timeout=1.0))
    events = []

    async def scenario():
        task = asyncio.ensure_future(presenter.run(b"\x01\x02\x03\x04\x05\x06\x07", events.append))
        await asyncio.sleep(0)  # let run() send every chunk and reach the await on `done`
        transport.emit_status(b"\x01\x04\x00\x00\x00")  # IN_PROGRESS, 4 bytes
        transport.emit_status(b"\x02\x07\x00\x00\x00")  # SUCCESS, 7 bytes
        return await task

    result = asyncio.run(scenario())

    assert result.state == OtaState.SUCCESS
    assert [e.state for e in events] == [OtaState.IN_PROGRESS, OtaState.SUCCESS]
    assert events[0].percent == pytest.approx(57, abs=1)  # 4/7
    assert events[0].bytes_written == 4
    assert events[0].image_size == 7
    assert events[1].percent == 100
    assert "4 / 7" in events[0].display


def test_request_cancel_aborts_the_transfer(profile):
    # A real transport yields control between writes (BLE I/O takes real time);
    # FakeTransport.write() models that with asyncio.sleep(0) so this test can
    # call request_cancel() between the START write and the first data chunk,
    # the same way a user's Cancel click lands between two real BLE writes.
    transport = FakeTransport()
    presenter = OtaPresenter(OtaSession(transport, profile, chunk_size=4, status_timeout=1.0))

    async def scenario():
        task = asyncio.ensure_future(
            presenter.run(b"\x01\x02\x03\x04\x05\x06\x07", lambda _vm: None)
        )
        await asyncio.sleep(0)  # let the START control write happen, no further
        presenter.request_cancel()
        await task

    with pytest.raises(OtaError, match="cancelled"):
        asyncio.run(scenario())

    control_uuid = profile.characteristic("ota_control").uuid
    data_uuid = profile.characteristic("ota_data").uuid
    assert transport.writes == [
        (control_uuid, b"\x01\x07\x00\x00\x00", True),  # START
        (control_uuid, b"\x02", True),  # ABORT — no data chunk was ever sent
    ]
    assert data_uuid not in [uuid for uuid, _, _ in transport.writes]


def test_run_propagates_write_failures(profile):
    class FailingTransport(FakeTransport):
        async def write(self, uuid, data, *, response=True):
            if uuid == profile.characteristic("ota_control").uuid and len(self.writes) == 0:
                raise ConnectionError("simulated link loss")
            await super().write(uuid, data, response=response)

    presenter = OtaPresenter(
        OtaSession(FailingTransport(), profile, chunk_size=4, status_timeout=1.0)
    )

    with pytest.raises(ConnectionError):
        asyncio.run(presenter.run(b"\x01\x02\x03\x04", lambda _vm: None))
