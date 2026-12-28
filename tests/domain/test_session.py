"""Tests for the session state machine.

The random walk at the bottom checks the invariants of
``docs/20-requirements/formal/session.qnt`` the way ``quint run`` does.
"""

import contextlib
import random

import pytest

from ble_diag_console.domain.errors import InvalidTransitionError
from ble_diag_console.domain.session import MAX_RETRY, OtaPhase, Phase, SessionState


def connected(*, secure: bool = True, pref: bool = False) -> SessionState:
    return SessionState(ota_notify_pref=pref).user_connect().connect_done(secure=secure)


# ---- connect and disconnect ----


def test_connect_reaches_connected_and_follows_the_ota_notify_choice():
    state = connected(pref=True)
    assert state.phase is Phase.CONNECTED
    assert state.ota_subscribed


def test_connect_without_encryption_is_read_only():
    state = connected(secure=False)
    assert state.read_only
    assert not state.can_write


def test_probe_read_again_makes_it_writable():
    assert connected(secure=False).probe_read(ok=True).can_write


def test_probe_read_is_only_for_the_read_only_state():
    with pytest.raises(InvalidTransitionError):
        connected(secure=True).probe_read(ok=True)


def test_first_connection_failure_goes_back_to_idle():
    assert SessionState().user_connect().connect_failed().phase is Phase.IDLE


def test_user_disconnect_ends_the_session_but_keeps_the_notify_choice():
    state = connected(pref=True).user_disconnect()
    assert state == SessionState(ota_notify_pref=True)


def test_user_disconnect_is_refused_while_ota_runs():
    with pytest.raises(InvalidTransitionError):
        connected().start_ota().user_disconnect()


# ---- auto-reconnect ----


def test_link_lost_starts_reconnecting():
    state = connected().link_lost()
    assert state.phase is Phase.RECONNECTING
    assert state.attempts == 0


def test_reconnect_succeeds_within_the_limit():
    state = connected().link_lost().reconnect_failed().reconnect_ok(secure=True)
    assert state.phase is Phase.CONNECTED
    assert state.attempts == 2


def test_three_failures_give_up():
    state = connected().link_lost()
    for _ in range(MAX_RETRY):
        state = state.reconnect_failed()
    assert state.phase is Phase.LOST
    with pytest.raises(InvalidTransitionError):
        state.reconnect_failed()


def test_user_reconnect_after_giving_up_starts_a_new_round():
    state = connected().link_lost()
    for _ in range(MAX_RETRY):
        state = state.reconnect_failed()
    state = state.user_reconnect()
    assert state.phase is Phase.RECONNECTING
    assert state.attempts == 0


# ---- OTA and the ota_status subscription ----


def test_start_ota_needs_write_access():
    with pytest.raises(InvalidTransitionError):
        connected(secure=False).start_ota()


def test_start_ota_subscribes_ota_status_for_itself():
    state = connected(pref=False).start_ota()
    assert state.ota is OtaPhase.RUNNING
    assert state.ota_subscribed
    assert state.ota_added_subscription


def test_ota_notify_cannot_be_toggled_during_ota():
    with pytest.raises(InvalidTransitionError):
        connected().start_ota().toggle_ota_notify()


@pytest.mark.parametrize(
    "finish",
    [
        pytest.param(lambda s: s.ota_verify_failed(), id="verify-failed"),
        pytest.param(lambda s: s.ota_aborted(), id="aborted"),
        pytest.param(lambda s: s.link_lost(), id="link-lost"),
        pytest.param(lambda s: s.ota_reboot_starts().ota_reboot_found(secure=True), id="found"),
        pytest.param(lambda s: s.ota_reboot_starts().ota_reboot_lost(), id="reboot-lost"),
    ],
)
def test_every_way_out_of_ota_gives_the_subscription_back(finish):
    state = finish(connected(pref=False).start_ota())
    assert state.ota is OtaPhase.NONE
    assert not state.ota_subscribed


def test_ota_keeps_a_subscription_the_user_had_chosen():
    state = connected(pref=True).start_ota()
    assert not state.ota_added_subscription
    assert state.ota_verify_failed().ota_subscribed


def test_auto_reconnect_is_not_used_for_the_ota_reboot():
    state = connected().start_ota().ota_reboot_starts()
    assert state.phase is Phase.RECONNECTING
    with pytest.raises(InvalidTransitionError):
        state.reconnect_ok(secure=True)


# ---- invariants (docs/20-requirements/formal/session.qnt) ----


def inv_retry_bound(s: SessionState) -> bool:
    return s.attempts <= MAX_RETRY


def inv_ota_needs_session(s: SessionState) -> bool:
    return not s.ota_active or s.phase in (Phase.CONNECTED, Phase.RECONNECTING)


def inv_ota_subscribed_while_running(s: SessionState) -> bool:
    return s.ota is not OtaPhase.RUNNING or s.ota_subscribed


def inv_sub_restored_after_ota(s: SessionState) -> bool:
    if s.ota is OtaPhase.NONE and s.phase is Phase.CONNECTED:
        return s.ota_subscribed == s.ota_notify_pref
    return True


INVARIANTS = [
    inv_retry_bound,
    inv_ota_needs_session,
    inv_ota_subscribed_while_running,
    inv_sub_restored_after_ota,
]

STEPS = [
    ("user_connect", lambda s, ok: s.user_connect()),
    ("user_disconnect", lambda s, ok: s.user_disconnect()),
    ("user_reconnect", lambda s, ok: s.user_reconnect()),
    ("probe_read", lambda s, ok: s.probe_read(ok=ok)),
    ("toggle_ota_notify", lambda s, ok: s.toggle_ota_notify()),
    ("start_ota", lambda s, ok: s.start_ota()),
    ("connect_done", lambda s, ok: s.connect_done(secure=ok)),
    ("connect_failed", lambda s, ok: s.connect_failed()),
    ("link_lost", lambda s, ok: s.link_lost()),
    ("reconnect_ok", lambda s, ok: s.reconnect_ok(secure=ok)),
    ("reconnect_failed", lambda s, ok: s.reconnect_failed()),
    ("ota_verify_failed", lambda s, ok: s.ota_verify_failed()),
    ("ota_aborted", lambda s, ok: s.ota_aborted()),
    ("ota_reboot_starts", lambda s, ok: s.ota_reboot_starts()),
    ("ota_reboot_found", lambda s, ok: s.ota_reboot_found(secure=ok)),
    ("ota_reboot_lost", lambda s, ok: s.ota_reboot_lost()),
]


def enabled(state: SessionState, ok: bool) -> list[tuple[str, SessionState]]:
    out = []
    for name, step in STEPS:
        with contextlib.suppress(InvalidTransitionError):
            out.append((name, step(state, ok)))
    return out


def test_random_walks_keep_every_invariant():
    rng = random.Random(0)
    for _ in range(2000):
        state, trace = SessionState(), ["init"]
        for _ in range(40):
            choices = enabled(state, rng.random() < 0.5)
            assert choices, f"deadlock after {trace}"
            name, state = rng.choice(choices)
            trace.append(name)
            for inv in INVARIANTS:
                assert inv(state), f"{inv.__name__} violated after {trace}"


def test_every_transition_is_reached_by_the_random_walk():
    rng, seen = random.Random(1), set()
    for _ in range(500):
        state = SessionState()
        for _ in range(40):
            name, state = rng.choice(enabled(state, rng.random() < 0.5))
            seen.add(name)
    assert seen == {name for name, _ in STEPS}
