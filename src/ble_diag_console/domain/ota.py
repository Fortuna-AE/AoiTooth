"""Pure client-side OTA rules: state, progress, and command framing.

The transfer loop itself (write, await notification, retry) is an application
concern; this module only holds the parts that can be tested without a radio.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum, IntEnum

from .errors import OtaError

OTA_OP_START = 0x01
OTA_OP_ABORT = 0x02

_UINT32_MAX = 0xFFFFFFFF


class OtaState(IntEnum):
    """Mirrors the ``state`` byte of the OTA Status characteristic."""

    IDLE = 0
    IN_PROGRESS = 1
    SUCCESS = 2
    ERROR = 3


_TERMINAL = frozenset({OtaState.SUCCESS, OtaState.ERROR})


def is_terminal(state: OtaState) -> bool:
    return state in _TERMINAL


@dataclass(frozen=True)
class OtaProgress:
    state: OtaState
    bytes_written: int
    image_size: int | None = None

    @property
    def fraction(self) -> float | None:
        if not self.image_size:
            return None
        return min(1.0, self.bytes_written / self.image_size)

    @property
    def done(self) -> bool:
        return is_terminal(self.state)


def build_start_command(image_size: int) -> bytes:
    """``0x01`` followed by the little-endian uint32 image size."""
    if not 0 <= image_size <= _UINT32_MAX:
        raise OtaError(f"image size {image_size} does not fit in uint32")
    return bytes([OTA_OP_START]) + image_size.to_bytes(4, "little")


def build_abort_command() -> bytes:
    """``0x02`` with no payload."""
    return bytes([OTA_OP_ABORT])


def decode_status(data: bytes) -> tuple[OtaState, int]:
    """Parse the OTA Status characteristic: ``[state:1][bytes_written:4]``."""
    if len(data) != 5:
        raise OtaError(f"OTA status frame must be 5 bytes, got {len(data)}")
    try:
        state = OtaState(data[0])
    except ValueError:
        raise OtaError(f"unknown OTA state byte: {data[0]}") from None
    bytes_written = int.from_bytes(data[1:5], "little")
    return state, bytes_written


def plan_chunks(image_size: int, chunk_size: int) -> Iterator[tuple[int, int]]:
    """Yield ``(offset, length)`` pairs covering an image of ``image_size`` bytes."""
    if chunk_size <= 0:
        raise OtaError(f"chunk size must be positive, got {chunk_size}")
    for offset in range(0, image_size, chunk_size):
        yield offset, min(chunk_size, image_size - offset)


# REQ-OTA-002: an ESP-IDF app image carries esp_app_desc_t right after the image and
# segment headers, at 0x20; its 32-byte version string starts 16 bytes in.
APP_DESC_OFFSET = 0x20
APP_DESC_MAGIC = 0xABCD5432
_VERSION_OFFSET = APP_DESC_OFFSET + 16
_VERSION_LENGTH = 32


def image_version(image: bytes) -> str | None:
    """The version an ESP-IDF app image says it is, or None if it does not say."""
    if len(image) < _VERSION_OFFSET + _VERSION_LENGTH:
        return None
    magic = int.from_bytes(image[APP_DESC_OFFSET : APP_DESC_OFFSET + 4], "little")
    if magic != APP_DESC_MAGIC:
        return None
    raw = image[_VERSION_OFFSET : _VERSION_OFFSET + _VERSION_LENGTH].split(b"\0", 1)[0]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text or None


class VersionCheck(Enum):
    """REQ-OTA-007: what the firmware_version read after the reboot means."""

    MATCHED = "matched"  # the image's version
    CHANGED = "changed"  # the image's version was unknown, and the version changed
    UNCHANGED = "unchanged"  # still the old one: possibly rolled back
    UNEXPECTED = "unexpected"  # changed, but not to the image's version

    @property
    def ok(self) -> bool:
        return self in (VersionCheck.MATCHED, VersionCheck.CHANGED)


def check_version(before: str | None, after: str, expected: str | None) -> VersionCheck:
    if expected is not None and after == expected:
        return VersionCheck.MATCHED
    if after == before:
        return VersionCheck.UNCHANGED
    return VersionCheck.UNEXPECTED if expected is not None else VersionCheck.CHANGED
