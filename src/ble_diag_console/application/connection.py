"""Connection use case for one device: connect, auto-reconnect, give up, disconnect.

Drives a :class:`~ble_diag_console.application.ports.BleTransportPort` and feeds each
outcome into the pure :class:`~ble_diag_console.domain.session.SessionState`, which
decides what is allowed next. Requirement IDs refer to
``docs/20-requirements/requirements.md``.

One instance is one session: build a new one (with its own transport) per device.
OTA runs in :class:`~ble_diag_console.application.ota.OtaFlow`, which reports each of
its steps here so the session's state follows it (REQ-OTA-006〜010).
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Sequence

from ..domain.profile import Profile
from ..domain.session import OtaPhase, Phase, SessionState
from .ports import BleTransportPort
from .security import SecuritySession

# Wait before each auto-reconnect attempt, growing each time (REQ-CON-020).
RECONNECT_DELAYS: tuple[float, ...] = (2.0, 4.0, 8.0)

StateListener = Callable[[SessionState], None]
Sleep = Callable[[float], Awaitable[None]]


class ConnectionSession:
    def __init__(
        self,
        transport: BleTransportPort,
        profile: Profile,
        address: str,
        *,
        on_change: StateListener | None = None,
        sleep: Sleep = asyncio.sleep,
        reconnect_delays: Sequence[float] = RECONNECT_DELAYS,
    ) -> None:
        self._transport = transport
        self._security = SecuritySession(transport, profile)
        self.address = address
        self._on_change = on_change
        self._sleep = sleep
        self._delays = tuple(reconnect_delays)
        self._state = SessionState()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._reconnect_task: asyncio.Task[None] | None = None

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def transport(self) -> BleTransportPort:
        """The transport this session connects through, for the per-device use cases
        (diagnostics, settings, OTA)."""
        return self._transport

    # ---- user actions ----

    async def connect(self) -> None:
        """REQ-CON-004: first connection. Raises the transport's error on failure,
        after the session has gone back to idle."""
        self._loop = asyncio.get_running_loop()
        self._set(self._state.user_connect())
        try:
            secure = await self._establish()
        except Exception:
            self._set(self._state.connect_failed())
            await self._drop_link()
            raise
        self._set(self._state.connect_done(secure=secure))

    async def disconnect(self) -> None:
        """REQ-CON-024: end the session; no auto-reconnect follows. Refused while OTA
        runs (raises :class:`~ble_diag_console.domain.errors.InvalidTransitionError`)."""
        self._set(self._state.user_disconnect())
        await self._cancel_reconnect()
        await self._drop_link()

    async def reconnect(self) -> None:
        """REQ-CON-021: 「再接続」 after giving up; starts a new round of attempts."""
        self._set(self._state.user_reconnect())
        self._start_reconnect()

    async def retry_probe(self) -> bool:
        """REQ-CON-013: read security_probe again from the read-only state."""
        ok = await self._read_probe()
        self._set(self._state.probe_read(ok=ok))
        return ok

    async def shutdown(self) -> None:
        """Stop any reconnect attempt and drop the link without going through the
        state machine; for app exit, when the session is discarded anyway."""
        await self._cancel_reconnect()
        await self._drop_link()

    async def wait_reconnect(self) -> None:
        """Wait until the running round of auto-reconnect attempts ends, if any."""
        if self._reconnect_task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._reconnect_task

    # ---- OTA (driven by OtaFlow) ----

    def begin_ota(self) -> None:
        """REQ-OTA-010, REQ-DIA-034. Raises InvalidTransitionError without write access."""
        self._set(self._state.start_ota())

    def ota_aborted(self) -> None:
        self._set(self._state.ota_aborted())

    def ota_verify_failed(self) -> None:
        self._set(self._state.ota_verify_failed())

    def ota_reboot_starts(self) -> None:
        """Called the moment ota_status says SUCCESS, before the reboot drops the link,
        so the drop is not taken for a failed transfer."""
        self._set(self._state.ota_reboot_starts())

    async def ota_reboot_lost(self) -> None:
        """REQ-OTA-008: the device did not come back."""
        self._set(self._state.ota_reboot_lost())
        await self._drop_link()

    async def reconnect_after_reboot(self) -> bool:
        """REQ-OTA-006: one connection to the rebooted device. False gives up."""
        try:
            secure = await self._establish()
        except Exception:
            await self.ota_reboot_lost()
            return False
        if self._state.ota is not OtaPhase.REBOOTING:  # ended meanwhile (app exit)
            await self._drop_link()
            return False
        self._set(self._state.ota_reboot_found(secure=secure))
        return True

    # ---- link loss and auto-reconnect ----

    def _on_disconnect(self) -> None:
        # The transport may call this from outside our task; hop onto the loop.
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._handle_link_lost)

    def _handle_link_lost(self) -> None:
        # A user disconnect has already left CONNECTED, so it is ignored here.
        if self._state.phase is not Phase.CONNECTED:
            return
        self._set(self._state.link_lost())
        self._start_reconnect()

    def _start_reconnect(self) -> None:
        self._reconnect_task = asyncio.get_running_loop().create_task(self._reconnect_loop())

    async def _reconnect_loop(self) -> None:
        while self._state.phase is Phase.RECONNECTING:
            await self._sleep(self._delays[min(self._state.attempts, len(self._delays) - 1)])
            if self._state.phase is not Phase.RECONNECTING:
                return
            try:
                secure = await self._establish()
            except Exception:
                self._set(self._state.reconnect_failed())
                continue
            if self._state.phase is not Phase.RECONNECTING:  # closed while connecting
                await self._drop_link()
                return
            self._set(self._state.reconnect_ok(secure=secure))

    async def _cancel_reconnect(self) -> None:
        task, self._reconnect_task = self._reconnect_task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    # ---- helpers ----

    async def _establish(self) -> bool:
        """Connect and try to establish encryption (REQ-CON-010). Returns whether
        writes are possible."""
        await self._transport.connect(self.address, on_disconnect=self._on_disconnect)
        return await self._read_probe()

    async def _read_probe(self) -> bool:
        # A profile without a probe gives no way to tell; let writes through and let
        # the device's ATT error speak for itself.
        if not self._security.is_supported:
            return True
        return await self._security.warm_up()

    async def _drop_link(self) -> None:
        with contextlib.suppress(Exception):
            await self._transport.disconnect()

    def _set(self, state: SessionState) -> None:
        self._state = state
        if self._on_change is not None:
            self._on_change(state)
