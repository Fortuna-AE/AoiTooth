"""OTA use case (REQ-OTA-001〜010): the transfer, and the whole procedure around it.

:class:`OtaSession` is the transfer: it drives a
:class:`~ble_diag_console.application.ports.BleTransportPort` through a firmware upload
using the pure rules in ``domain.ota``, reporting progress via callback. It is ported
from the firmware repository's ``scripts/ble_ota.py`` reference client.

:class:`OtaFlow` is the procedure: the transfer, the device's check of the image,
the reboot, the reconnect and the firmware_version check (REQ-OTA-005), with the
connection session following each step. A transfer can succeed and the new image
still fail to boot — the bootloader then rolls back — so the OTA only ends once the
version is read again. Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Protocol

from ..domain.errors import OtaError
from ..domain.ota import (
    OtaProgress,
    OtaState,
    VersionCheck,
    build_abort_command,
    build_start_command,
    check_version,
    decode_status,
    image_version,
    plan_chunks,
)
from ..domain.profile import Profile
from ..domain.session import OtaPhase, Phase, SessionState
from .ble_log import Level
from .ports import BleTransportPort

ProgressCallback = Callable[[OtaProgress], None]
CancelCheck = Callable[[], bool]
# Logs one line for the device being updated (REQ-LOG-003).
DeviceLog = Callable[[Level, str], None]
WaitAdvertisement = Callable[[float], Awaitable[bool]]

DEFAULT_CHUNK_SIZE = 200
DEFAULT_STATUS_TIMEOUT = 30.0
REBOOT_TIMEOUT = 30.0  # REQ-OTA-006; provisional, to be checked against the firmware
PROGRESS_STEP = 5  # percent between the DEBUG lines of the transfer
VERSION = "firmware_version"


def _no_log(_level: Level, _text: str) -> None:
    pass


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
        log: DeviceLog = _no_log,
    ) -> None:
        self._transport = transport
        self._control_uuid = profile.characteristic("ota_control").uuid
        self._data_uuid = profile.characteristic("ota_data").uuid
        self._status_uuid = profile.characteristic("ota_status").uuid
        self._chunk_size = chunk_size
        self._status_timeout = status_timeout
        self._log = log

    async def run(
        self,
        image: bytes,
        on_progress: ProgressCallback | None = None,
        *,
        is_cancelled: CancelCheck | None = None,
        on_sent: Callable[[], None] | None = None,
    ) -> OtaProgress:
        """Upload ``image`` and wait for the device to report SUCCESS or ERROR.

        Any write failure or a positive ``is_cancelled`` sends OTA Abort before
        the underlying exception (or :class:`OtaError` for a cancellation)
        propagates. Raises :class:`OtaError` if the device does not reach a
        terminal state within ``status_timeout`` seconds of the last byte sent.
        ``on_sent`` is called once the last chunk is written.
        """
        loop = asyncio.get_event_loop()
        done: asyncio.Future[OtaProgress] = loop.create_future()

        def handle_status(data: bytes) -> None:
            state, bytes_written = decode_status(data)
            progress = OtaProgress(state=state, bytes_written=bytes_written, image_size=len(image))
            if on_progress is not None:
                on_progress(progress)
            if progress.done and not done.done():
                done.set_result(progress)

        await self._transport.subscribe(self._status_uuid, handle_status)
        try:
            await self._transport.write(
                self._control_uuid, build_start_command(len(image)), response=True
            )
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
            self._log(Level.INFO, f"ota_data ×{len(chunks)} 送信完了")
            if on_sent is not None:
                on_sent()
            try:
                return await asyncio.wait_for(done, timeout=self._status_timeout)
            except TimeoutError:
                raise OtaError(
                    f"device did not report a terminal OTA status within "
                    f"{self._status_timeout}s of the last byte sent"
                ) from None
        finally:
            # After SUCCESS the device reboots and the link is gone; nothing to undo.
            with contextlib.suppress(Exception):
                await self._transport.unsubscribe(self._status_uuid)


# ---- the procedure (REQ-OTA-005) ----


class FlowState(Enum):
    RUNNING = "転送中"
    VERIFYING = "デバイス側の検証"
    REBOOTING = "再起動待ち"
    RECONNECTING = "再接続中"
    VERIFIED = "完了"
    MISMATCH = "期待と異なる"
    ERROR = "失敗"
    LOST = "戻らない"

    @property
    def finished(self) -> bool:
        return self in (FlowState.VERIFIED, FlowState.MISMATCH, FlowState.ERROR, FlowState.LOST)

    @property
    def cancellable(self) -> bool:
        return self is FlowState.RUNNING  # REQ-OTA-010


class StepState(Enum):
    PENDING = "--"
    RUNNING = ".."
    OK = "OK"
    NG = "NG"


STEP_LABELS = ("転送", "デバイス側の検証", "再起動", "再接続", "バージョン確認")
TRANSFER, VERIFY, REBOOT, RECONNECT, CHECK = range(5)


@dataclass
class OtaStep:
    label: str
    state: StepState = StepState.PENDING
    note: str = ""


@dataclass
class OtaRecord:
    """The course of one OTA, updated in place while it runs. Shown on the OTA tab
    (REQ-OTA-005) and written to the bug report (REQ-RPT-002)."""

    file: str
    size: int
    started_at: datetime
    expected: str | None  # the image's version (REQ-OTA-002); None = 不明
    before: str | None  # firmware_version before the OTA
    after: str | None = None
    steps: list[OtaStep] = field(default_factory=lambda: [OtaStep(s) for s in STEP_LABELS])
    state: FlowState = FlowState.RUNNING
    message: str = ""
    check: VersionCheck | None = None
    sent: int = 0

    def start(self, index: int) -> None:
        self.steps[index].state = StepState.RUNNING

    def ok(self, index: int, note: str = "") -> None:
        self.steps[index].state, self.steps[index].note = StepState.OK, note

    def ng(self, index: int, note: str = "") -> None:
        self.steps[index].state, self.steps[index].note = StepState.NG, note

    def skip_rest(self, after: int) -> None:
        for step in self.steps[after + 1 :]:
            step.state, step.note = StepState.NG, "未実施"


class OtaHost(Protocol):
    """What the flow needs of the device's connection session."""

    @property
    def state(self) -> SessionState: ...

    def begin_ota(self) -> None: ...
    def ota_aborted(self) -> None: ...
    def ota_verify_failed(self) -> None: ...
    def ota_reboot_starts(self) -> None: ...
    async def ota_reboot_lost(self) -> None: ...
    async def reconnect_after_reboot(self) -> bool: ...


class OtaFlow:
    """One device's OTA procedure. Good for any number of runs, one at a time."""

    def __init__(
        self,
        host: OtaHost,
        transport: BleTransportPort,
        profile: Profile,
        *,
        wait_advertisement: WaitAdvertisement,
        log: DeviceLog = _no_log,
        on_record: Callable[[OtaRecord], None] | None = None,
        reboot_timeout: float = REBOOT_TIMEOUT,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        status_timeout: float = DEFAULT_STATUS_TIMEOUT,
        wall_clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._host = host
        self._transport = transport
        self._profile = profile
        self._wait_advertisement = wait_advertisement
        self._log = log
        self._on_record = on_record
        self._reboot_timeout = reboot_timeout
        self._chunk_size = chunk_size
        self._status_timeout = status_timeout
        self._wall_clock = wall_clock
        self.record: OtaRecord | None = None

    async def run(
        self,
        image: bytes,
        *,
        name: str = "",
        on_progress: ProgressCallback | None = None,
        on_change: Callable[[OtaRecord], None] | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> OtaRecord:
        """Run the whole procedure; the outcome is in the returned record, not an
        exception. Raises InvalidTransitionError if OTA cannot start now."""
        changed = on_change or (lambda _record: None)
        before = await self._read_version()
        self._host.begin_ota()  # REQ-OTA-010, REQ-DIA-034
        record = OtaRecord(
            file=name or "(名前なし)",
            size=len(image),
            started_at=self._wall_clock(),
            expected=image_version(image),
            before=before,
        )
        self.record = record
        if self._on_record is not None:
            self._on_record(record)
        self._log(Level.INFO, f"OTA を開始: {record.file}（{len(image):,} B）")
        if self._host.state.ota_added_subscription:
            self._log(Level.INFO, "ota_status を購読（OTA の進行確認に必要なため、OTA の間だけ）")
        record.start(TRANSFER)
        changed(record)

        def progress(p: OtaProgress) -> None:
            record.sent = p.bytes_written
            if on_progress is not None:
                on_progress(p)
            running = self._host.state.ota is OtaPhase.RUNNING
            if p.state is OtaState.SUCCESS and running:
                self._log(Level.INFO, "→ ota_status state=2 (SUCCESS)")
                # Before the reboot drops the link, or the drop reads as a failure.
                self._host.ota_reboot_starts()

        def sent() -> None:
            record.ok(TRANSFER, f"{len(image):,} B")
            record.start(VERIFY)
            record.state = FlowState.VERIFYING
            changed(record)

        cancelled = is_cancelled or (lambda: False)
        transfer = OtaSession(
            self._transport,
            self._profile,
            chunk_size=self._chunk_size,
            status_timeout=self._status_timeout,
            log=self._log,
        )
        try:
            result = await transfer.run(image, progress, is_cancelled=cancelled, on_sent=sent)
        except Exception as exc:
            self._failed(record, exc, cancelled())
            changed(record)
            return record

        if result.state is not OtaState.SUCCESS:
            if self._host.state.ota is OtaPhase.RUNNING:
                self._host.ota_verify_failed()
            record.ng(VERIFY, f"ota_status state={int(result.state)}")
            record.skip_rest(VERIFY)
            self._finish(
                record,
                FlowState.ERROR,
                f"デバイス側の検証に失敗しました（ota_status state={int(result.state)}"
                f" {result.state.name}）",
                Level.ERROR,
            )
            changed(record)
            return record

        record.ok(VERIFY, "SUCCESS")
        await self._after_reboot(record, changed)
        changed(record)
        return record

    # ---- steps ----

    def _failed(self, record: OtaRecord, exc: Exception, cancelled: bool) -> None:
        """The transfer stopped. If the link is still up, OTA Abort was sent."""
        state = self._host.state
        if state.ota is OtaPhase.RUNNING and state.phase is Phase.CONNECTED:
            self._host.ota_aborted()
        index = TRANSFER if record.steps[TRANSFER].state is not StepState.OK else VERIFY
        if cancelled:
            record.ng(index, "キャンセル")
            message = "キャンセルしました。デバイスは待機状態に戻ります"
            level = Level.INFO
        elif state.phase is not Phase.CONNECTED:  # REQ-OTA-009: the link dropped
            record.ng(index, f"{record.sent:,} B で切断")
            message = (
                f"{record.sent:,} B を送信したところで接続が切れました。"
                "再接続後に、最初からやり直してください"
            )
            level = Level.ERROR
        else:
            reason = str(exc) or type(exc).__name__
            record.ng(index, reason)
            message = f"OTA に失敗しました: {reason}"
            level = Level.ERROR
        record.skip_rest(index)
        self._finish(record, FlowState.ERROR, message, level)

    async def _after_reboot(self, record: OtaRecord, changed: Callable[[OtaRecord], None]) -> None:
        """REQ-OTA-006〜008."""
        record.start(REBOOT)
        record.state = FlowState.REBOOTING
        changed(record)
        seconds = f"{self._reboot_timeout:g}"
        self._log(Level.INFO, f"再起動を待機（最大 {seconds} 秒）。アドバタイズを探します")
        if not await self._wait_advertisement(self._reboot_timeout):
            await self._host.ota_reboot_lost()
            record.ng(REBOOT, "アドバタイズが見つからない")
            record.skip_rest(REBOOT)
            self._finish(
                record,
                FlowState.LOST,
                f"{seconds} 秒以内にデバイスが見つかりませんでした。"
                "電源を入れ直し、シリアルログで起動状態を確認してください",
                Level.ERROR,
            )
            return
        self._log(Level.INFO, "→ デバイスを再検出")
        record.ok(REBOOT)
        record.start(RECONNECT)
        record.state = FlowState.RECONNECTING
        changed(record)
        if not await self._host.reconnect_after_reboot():
            record.ng(RECONNECT, "接続できない")
            record.skip_rest(RECONNECT)
            self._finish(
                record,
                FlowState.LOST,
                "再起動したデバイスに再接続できませんでした。電源と距離を確認してください",
                Level.ERROR,
            )
            return
        record.ok(RECONNECT)
        record.start(CHECK)
        changed(record)
        self._check(record, await self._read_version())

    def _check(self, record: OtaRecord, after: str | None) -> None:
        """REQ-OTA-007."""
        before, expected = record.before, record.expected
        if after is None:
            record.ng(CHECK, "firmware_version を読めない")
            self._finish(
                record,
                FlowState.MISMATCH,
                "再接続しましたが、firmware_version を読み取れませんでした",
                Level.WARN,
            )
            return
        record.after = after
        record.check = check = check_version(before, after, expected)
        was = before or "不明"
        if check is VersionCheck.MATCHED:
            record.ok(CHECK, f"{was} → {after}（ファイルと一致）")
            self._finish(
                record, FlowState.VERIFIED, f"新しい firmware {after} で起動しました", Level.INFO
            )
        elif check is VersionCheck.CHANGED:
            record.ok(CHECK, f"{was} → {after}（ファイルのバージョンが不明なため、変化のみ確認）")
            self._finish(
                record, FlowState.VERIFIED, f"firmware が {after} に変わりました", Level.INFO
            )
        elif check is VersionCheck.UNCHANGED:
            note = f"（期待値 {expected}）" if expected else ""
            record.ng(CHECK, f"{after} のまま{note}")
            self._finish(
                record,
                FlowState.MISMATCH,
                f"旧 firmware {after} で起動しています。"
                "新しいイメージの起動に失敗し、ロールバックした可能性があります",
                Level.WARN,
            )
        else:
            record.ng(CHECK, f"{was} → {after}（期待値 {expected}）")
            self._finish(
                record,
                FlowState.MISMATCH,
                f"期待と異なる firmware {after} で起動しています（期待値 {expected}）",
                Level.WARN,
            )

    def _finish(self, record: OtaRecord, state: FlowState, message: str, level: Level) -> None:
        record.state, record.message = state, message
        self._log(level, f"→ {message}")

    async def _read_version(self) -> str | None:
        try:
            c = self._profile.characteristic(VERSION)
            raw = await self._transport.read(c.uuid)
            value = c.value.decode(raw)
        except Exception:
            return None
        return value if isinstance(value, str) else str(value)
