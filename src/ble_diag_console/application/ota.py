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

from ..domain.errors import OtaError
from ..domain.ota import (
    OtaProgress,
    build_abort_command,
    build_start_command,
    decode_status,
    plan_chunks,
)
from ..domain.profile import Profile
from .ports import BleTransportPort

ProgressCallback = Callable[[OtaProgress], None]
CancelCheck = Callable[[], bool]

DEFAULT_CHUNK_SIZE = 200
DEFAULT_STATUS_TIMEOUT = 30.0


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
    ) -> None:
        self._transport = transport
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
    ) -> OtaProgress:
        """Upload ``image`` and wait for the device to report SUCCESS or ERROR.

        Any write failure or a positive ``is_cancelled`` sends OTA Abort before
        the underlying exception (or :class:`OtaError` for a cancellation)
        propagates. Raises :class:`OtaError` if the device does not reach a
        terminal state within ``status_timeout`` seconds of the last byte sent.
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
            try:
                for offset, length in plan_chunks(len(image), self._chunk_size):
                    if is_cancelled is not None and is_cancelled():
                        raise OtaError("OTA cancelled by caller")
                    chunk = image[offset : offset + length]
                    await self._transport.write(self._data_uuid, chunk, response=True)
            except Exception:
                with contextlib.suppress(Exception):
                    await self._transport.write(
                        self._control_uuid, build_abort_command(), response=True
                    )
                raise

            try:
                return await asyncio.wait_for(done, timeout=self._status_timeout)
            except TimeoutError:
                raise OtaError(
                    f"device did not report a terminal OTA status within "
                    f"{self._status_timeout}s of the last byte sent"
                ) from None
        finally:
            await self._transport.unsubscribe(self._status_uuid)
