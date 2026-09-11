import pytest

from ble_diag_console.domain.errors import OtaError
from ble_diag_console.domain.ota import (
    OtaProgress,
    OtaState,
    build_abort_command,
    build_start_command,
    decode_status,
    is_terminal,
    plan_chunks,
)


def test_start_command_frames_opcode_and_size():
    assert build_start_command(256) == b"\x01\x00\x01\x00\x00"


def test_start_command_rejects_oversized_image():
    with pytest.raises(OtaError):
        build_start_command(0x1_0000_0000)


def test_abort_command():
    assert build_abort_command() == b"\x02"


def test_plan_chunks_covers_whole_image():
    assert list(plan_chunks(500, 200)) == [(0, 200), (200, 200), (400, 100)]


def test_plan_chunks_of_empty_image_is_empty():
    assert list(plan_chunks(0, 200)) == []


def test_plan_chunks_rejects_nonpositive_chunk_size():
    with pytest.raises(OtaError):
        list(plan_chunks(100, 0))


def test_terminal_states():
    assert is_terminal(OtaState.SUCCESS)
    assert is_terminal(OtaState.ERROR)
    assert not is_terminal(OtaState.IN_PROGRESS)


def test_progress_fraction():
    assert OtaProgress(OtaState.IN_PROGRESS, 512, 2048).fraction == pytest.approx(0.25)
    assert OtaProgress(OtaState.IN_PROGRESS, 512, None).fraction is None
    assert OtaProgress(OtaState.SUCCESS, 9000, 2048).fraction == 1.0
    assert OtaProgress(OtaState.SUCCESS, 1, 1).done


def test_decode_status():
    assert decode_status(b"\x01\x10\x00\x00\x00") == (OtaState.IN_PROGRESS, 16)
    assert decode_status(b"\x02\x00\x01\x00\x00") == (OtaState.SUCCESS, 256)


def test_decode_status_rejects_wrong_length():
    with pytest.raises(OtaError):
        decode_status(b"\x01\x10\x00\x00")


def test_decode_status_rejects_unknown_state():
    with pytest.raises(OtaError):
        decode_status(b"\x09\x00\x00\x00\x00")
