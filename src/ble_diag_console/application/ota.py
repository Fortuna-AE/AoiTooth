"""OTA orchestration: drives a :class:`~ble_diag_console.application.ports.BleTransportPort`
through a firmware upload using the pure rules in ``domain.ota``, reporting progress
via callback.

Ported from the firmware repository's ``scripts/ble_ota.py`` reference client, with
the wire-level framing delegated to ``domain.ota`` and the transport delegated to
whatever :class:`~ble_diag_console.application.ports.BleTransportPort` is injected.
"""

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from ..domain.errors import OtaError
from ..domain.ota import (
    OtaProgress,
    OtaState,
    build_abort_command,
    build_start_command,
    decode_status,
    plan_chunks,
)
from ..domain.profile import Profile
from .ble_log import Level
from .ports import BleTransportPort

ProgressCallback = Callable[[OtaProgress], None]
CancelCheck = Callable[[], bool]
# Logs one line for the device being updated (REQ-LOG-003).
DeviceLog = Callable[[Level, str], None]

DEFAULT_CHUNK_SIZE = 200
DEFAULT_STATUS_TIMEOUT = 30.0
PROGRESS_STEP = 5  # percent between the DEBUG lines of the transfer


class StepState(Enum):
    PENDING = "--"
    RUNNING = ".."
    OK = "OK"
    NG = "NG"


@dataclass
class OtaStep:
    label: str
    state: StepState = StepState.PENDING
    note: str = ""


@dataclass
class OtaRecord:
    """The course of one upload, for the bug report (REQ-RPT-002). Updated in place
    while the upload runs. The steps after the reboot come with REQ-OTA-006."""

    file: str
    size: int
    started_at: datetime
    steps: list[OtaStep] = field(
        default_factory=lambda: [
            OtaStep("ota_status を購読"),
            OtaStep("開始（ota_control START）"),
            OtaStep("転送（ota_data）"),
            OtaStep("完了の通知を待つ（ota_status）"),
        ]
    )
    result: str = "実行中"

    def _start(self, index: int) -> None:
        self.steps[index].state = StepState.RUNNING

    def _done(self, index: int, note: str = "") -> None:
        self.steps[index].state = StepState.OK
        self.steps[index].note = note

    def _fail(self, note: str) -> None:
        for step in self.steps:
            if step.state is StepState.RUNNING:
                step.state, step.note = StepState.NG, note
        self.result = note


class OtaSession:
    """Runs one firmware upload over an already-connected transport.

    One instance is good for one upload attempt; build a new one to retry.
    """

    def __init__(
        self,
        transport: BleTransportPort,
        profile: Profile,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        status_timeout: float = DEFAULT_STATUS_TIMEOUT,
        log: DeviceLog | None = None,
        on_record: Callable[[OtaRecord], None] | None = None,
        wall_clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._transport = transport
        self._log: DeviceLog = log or (lambda _level, _text: None)
        self._on_record = on_record
        self._wall_clock = wall_clock
        self._control_uuid = profile.characteristic("ota_control").uuid
        self._data_uuid = profile.characteristic("ota_data").uuid
        self._status_uuid = profile.characteristic("ota_status").uuid
        self._chunk_size = chunk_size
        self._status_timeout = status_timeout

    async def run(
        self,
        image: bytes,
        on_progress: ProgressCallback | None = None,
        *,
        is_cancelled: CancelCheck | None = None,
        name: str = "",
    ) -> OtaProgress:
        """Upload ``image`` and wait for the device to report SUCCESS or ERROR.

        Any write failure or a positive ``is_cancelled`` sends OTA Abort before
        the underlying exception (or :class:`OtaError` for a cancellation)
        propagates. Raises :class:`OtaError` if the device does not reach a
        terminal state within ``status_timeout`` seconds of the last byte sent.
        ``name`` is the image's file name, for the log and the record.
        """
        record = OtaRecord(name or "(名前なし)", len(image), self._wall_clock())
        if self._on_record is not None:
            self._on_record(record)
        self._log(Level.INFO, f"OTA を開始: {record.file}（{len(image):,} B）")
        try:
            result = await self._run(image, on_progress, is_cancelled, record)
        except Exception as exc:
            record._fail(str(exc) or type(exc).__name__)
            self._log(Level.ERROR, f"→ OTA に失敗: {record.result}")
            raise
        record.result = result.state.name
        if result.state is OtaState.SUCCESS:
            record._done(3, "SUCCESS")
            self._log(Level.INFO, "→ OTA が完了しました（SUCCESS）。デバイスが再起動します")
        else:
            record._fail(result.state.name)
            self._log(Level.ERROR, f"→ OTA が失敗しました: {result.state.name}")
        return result

    async def _run(
        self,
        image: bytes,
        on_progress: ProgressCallback | None,
        is_cancelled: CancelCheck | None,
        record: OtaRecord,
    ) -> OtaProgress:
        loop = asyncio.get_event_loop()
        done: asyncio.Future[OtaProgress] = loop.create_future()

        def handle_status(data: bytes) -> None:
            state, bytes_written = decode_status(data)
            progress = OtaProgress(state=state, bytes_written=bytes_written, image_size=len(image))
            if on_progress is not None:
                on_progress(progress)
            if progress.done and not done.done():
                done.set_result(progress)

        record._start(0)
        await self._transport.subscribe(self._status_uuid, handle_status)
        record._done(0)
        try:
            record._start(1)
            await self._transport.write(
                self._control_uuid, build_start_command(len(image)), response=True
            )
            record._done(1)
            record._start(2)
            chunks = list(plan_chunks(len(image), self._chunk_size))
            next_percent = PROGRESS_STEP
            try:
                for count, (offset, length) in enumerate(chunks, start=1):
                    if is_cancelled is not None and is_cancelled():
                        raise OtaError("OTA cancelled by caller")
                    chunk = image[offset : offset + length]
                    await self._transport.write(self._data_uuid, chunk, response=True)
                    sent = offset + length
                    percent = sent * 100 // len(image)
                    if percent >= next_percent:  # REQ-LOG-003
                        self._log(
                            Level.DEBUG,
                            f"ota_data ×{count}（{sent:,} / {len(image):,} B、{percent}%）",
                        )
                        next_percent = (percent // PROGRESS_STEP + 1) * PROGRESS_STEP
            except Exception:
                with contextlib.suppress(Exception):
                    await self._transport.write(
                        self._control_uuid, build_abort_command(), response=True
                    )
                raise
            record._done(2, f"{len(image):,} B")
            self._log(Level.INFO, f"ota_data ×{len(chunks)} 送信完了")

            record._start(3)
            try:
                return await asyncio.wait_for(done, timeout=self._status_timeout)
            except TimeoutError:
                raise OtaError(
                    f"device did not report a terminal OTA status within "
                    f"{self._status_timeout}s of the last byte sent"
                ) from None
        finally:
            await self._transport.unsubscribe(self._status_uuid)
