"""Pure state machine of one device's connection session.

Mirrors ``docs/20-requirements/formal/session.qnt`` transition for transition, so the
invariants checked there with Quint can be checked here with pytest too. Requirement
IDs refer to ``docs/20-requirements/requirements.md``.

Every transition is a method that returns a new :class:`SessionState`, or raises
:class:`InvalidTransitionError` when its guard does not hold. Nothing here does I/O;
``application/connection.py`` drives the transport and feeds the outcomes in.

Only the ``ota_status`` subscription is tracked, because OTA subscribes it for itself
(REQ-DIA-034, REQ-DIA-036). Notify choices for other characteristics are not session
state.
"""

from dataclasses import dataclass, replace
from enum import Enum

from .errors import InvalidTransitionError

MAX_RETRY = 3  # REQ-CON-020


class Phase(Enum):
    IDLE = "idle"  # no session
    CONNECTING = "connecting"  # first connection in progress
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"  # after an unintended disconnect, or the OTA reboot
    LOST = "lost"  # auto-reconnect gave up (REQ-CON-021)


class OtaPhase(Enum):
    """OTA as far as it touches the session."""

    NONE = "none"
    RUNNING = "running"  # transferring, until the device reports SUCCESS or ERROR
    REBOOTING = "rebooting"  # waiting for the device to come back after SUCCESS


@dataclass(frozen=True)
class SessionState:
    phase: Phase = Phase.IDLE
    secure: bool = False  # the security_probe Read succeeded (REQ-CON-010)
    attempts: int = 0  # auto-reconnect attempts since the last unintended disconnect
    ota: OtaPhase = OtaPhase.NONE
    ota_subscribed: bool = False  # ota_status is subscribed
    ota_notify_pref: bool = False  # remembered Notify choice for ota_status (REQ-DIA-033)
    ota_added_subscription: bool = False  # OTA subscribed ota_status for itself

    # ---- derived ----

    @property
    def ota_active(self) -> bool:
        return self.ota is not OtaPhase.NONE  # REQ-OTA-010

    @property
    def can_write(self) -> bool:
        return self.phase is Phase.CONNECTED and self.secure  # REQ-CON-011, REQ-WRT-002

    @property
    def read_only(self) -> bool:
        return self.phase is Phase.CONNECTED and not self.secure  # REQ-CON-011

    # ---- user actions ----

    def user_connect(self) -> SessionState:
        """REQ-CON-004: the user presses 「接続」."""
        _require(self.phase is Phase.IDLE, "connect", self)
        return replace(self, phase=Phase.CONNECTING, secure=False, attempts=0)

    def user_disconnect(self) -> SessionState:
        """REQ-CON-024: 「切断」 / 「閉じる」 end the session; not while OTA runs."""
        _require(self.phase is not Phase.IDLE and not self.ota_active, "disconnect", self)
        return SessionState(ota_notify_pref=self.ota_notify_pref)

    def user_reconnect(self) -> SessionState:
        """REQ-CON-021: 「再接続」 after giving up starts a new round of attempts."""
        _require(self.phase is Phase.LOST, "reconnect", self)
        return replace(self, phase=Phase.RECONNECTING, secure=False, attempts=0)

    def probe_read(self, *, ok: bool) -> SessionState:
        """REQ-CON-013: reading security_probe again may establish encryption."""
        _require(self.read_only, "probe_read", self)
        return replace(self, secure=ok)

    def toggle_ota_notify(self) -> SessionState:
        """REQ-DIA-031, REQ-DIA-033, REQ-DIA-036: toggling Notify on the ota_status row
        also updates the remembered choice; not allowed while OTA runs."""
        _require(self.phase is Phase.CONNECTED and not self.ota_active, "toggle_ota_notify", self)
        on = not self.ota_subscribed
        return replace(self, ota_subscribed=on, ota_notify_pref=on)

    def start_ota(self) -> SessionState:
        """REQ-OTA-010, REQ-DIA-034: needs write access; subscribes ota_status if needed."""
        _require(self.can_write and not self.ota_active, "start_ota", self)
        return replace(
            self,
            ota=OtaPhase.RUNNING,
            ota_subscribed=True,
            ota_added_subscription=not self.ota_subscribed,
        )

    # ---- environment: the device and the radio ----

    def connect_done(self, *, secure: bool) -> SessionState:
        """The first connection completed, with or without encryption."""
        _require(self.phase is Phase.CONNECTING, "connect_done", self)
        return replace(
            self,
            phase=Phase.CONNECTED,
            secure=secure,
            attempts=0,
            ota_subscribed=self.ota_notify_pref,
            ota_added_subscription=False,
        )

    def connect_failed(self) -> SessionState:
        _require(self.phase is Phase.CONNECTING, "connect_failed", self)
        return replace(self, phase=Phase.IDLE, secure=False, attempts=0)

    def link_lost(self) -> SessionState:
        """REQ-CON-020: an unintended disconnect. A drop during the transfer fails the OTA
        and gives the subscription back (REQ-OTA-009, REQ-DIA-034)."""
        _require(
            self.phase is Phase.CONNECTED and self.ota is not OtaPhase.REBOOTING,
            "link_lost",
            self,
        )
        restore = self.ota is OtaPhase.RUNNING and self.ota_added_subscription
        return replace(
            self,
            phase=Phase.RECONNECTING,
            secure=False,
            attempts=0,
            ota=OtaPhase.NONE,
            ota_subscribed=self.ota_notify_pref if restore else self.ota_subscribed,
            ota_added_subscription=False,
        )

    def reconnect_ok(self, *, secure: bool) -> SessionState:
        """REQ-CON-020: one auto-reconnect attempt succeeded."""
        self._require_reconnect_attempt("reconnect_ok")
        return replace(self, phase=Phase.CONNECTED, secure=secure, attempts=self.attempts + 1)

    def reconnect_failed(self) -> SessionState:
        """REQ-CON-020, REQ-CON-021: one attempt failed; the last one gives up."""
        self._require_reconnect_attempt("reconnect_failed")
        attempts = self.attempts + 1
        phase = Phase.LOST if attempts == MAX_RETRY else Phase.RECONNECTING
        return replace(self, phase=phase, secure=False, attempts=attempts)

    def ota_verify_failed(self) -> SessionState:
        """The device rejected the image (ota_status ERROR)."""
        _require(
            self.ota is OtaPhase.RUNNING and self.phase is Phase.CONNECTED,
            "ota_verify_failed",
            self,
        )
        return self._end_ota()

    def ota_aborted(self) -> SessionState:
        """「Cancel」, or a Write the device refused, while the link stays up. OTA Abort
        has been sent; the subscription goes back (REQ-DIA-034)."""
        _require(
            self.ota is OtaPhase.RUNNING and self.phase is Phase.CONNECTED,
            "ota_aborted",
            self,
        )
        return self._end_ota()

    def ota_reboot_starts(self) -> SessionState:
        """The device accepted the image (ota_status SUCCESS) and reboots."""
        _require(
            self.ota is OtaPhase.RUNNING and self.phase is Phase.CONNECTED,
            "ota_reboot_starts",
            self,
        )
        return replace(
            self, phase=Phase.RECONNECTING, secure=False, attempts=0, ota=OtaPhase.REBOOTING
        )

    def ota_reboot_found(self, *, secure: bool) -> SessionState:
        """REQ-OTA-006, REQ-OTA-007: the device came back; the version check ends the OTA."""
        _require(self.ota is OtaPhase.REBOOTING, "ota_reboot_found", self)
        return replace(self._end_ota(), phase=Phase.CONNECTED, secure=secure, attempts=0)

    def ota_reboot_lost(self) -> SessionState:
        """REQ-OTA-008: the device did not come back in time. The subscription goes back
        as well (REQ-DIA-034)."""
        _require(self.ota is OtaPhase.REBOOTING, "ota_reboot_lost", self)
        return replace(self._end_ota(), phase=Phase.LOST, secure=False)

    # ---- helpers ----

    def _require_reconnect_attempt(self, name: str) -> None:
        _require(
            self.phase is Phase.RECONNECTING
            and self.ota is not OtaPhase.REBOOTING
            and self.attempts < MAX_RETRY,
            name,
            self,
        )

    def _end_ota(self) -> SessionState:
        return replace(
            self,
            ota=OtaPhase.NONE,
            ota_subscribed=(
                self.ota_notify_pref if self.ota_added_subscription else self.ota_subscribed
            ),
            ota_added_subscription=False,
        )


def _require(guard: bool, transition: str, state: SessionState) -> None:
    if not guard:
        raise InvalidTransitionError(transition, state.phase.value, state.ota.value)
