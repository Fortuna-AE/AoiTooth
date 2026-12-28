"""CSV for a recording (REQ-REC-001, REQ-REC-002) and the auto-recording file
(REQ-REC-010〜013).

Columns are ``elapsed_s,timestamp`` and then one per characteristic the profile
marks ``record: true``, in profile order: ``<name>_<unit>`` (``<name>`` without a
unit), or ``<name>_<field>`` for each field of a struct. A value that did not
arrive in that second is an empty cell.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from ..application.recording import Recording
from ..domain.errors import AoiToothError
from ..domain.profile import Characteristic, Profile
from ..domain.value_types import StructType
from .codec import Codec


@dataclass(frozen=True)
class Column:
    name: str
    uuid: str
    cell: Callable[[bytes], str]


def columns(profile: Profile) -> list[Column]:
    codec = Codec(profile)
    out: list[Column] = []
    for c in profile.characteristics():
        if not c.record:
            continue
        if isinstance(c.value, StructType):
            for f in c.value.fields:
                out.append(Column(f"{c.name}_{f.name}", c.uuid, _struct_cell(codec, c, f.name)))
        else:
            name = f"{c.name}_{c.unit}" if c.unit else c.name
            out.append(Column(name, c.uuid, _number_cell(codec, c)))
    return out


def header(cols: list[Column]) -> str:
    return ",".join(["elapsed_s", "timestamp", *(c.name for c in cols)])


def row_text(cols: list[Column], recording: Recording, index: int) -> str:
    row = recording.rows[index]
    when = recording.started_at + timedelta(seconds=index)
    cells = [str(index), when.isoformat(timespec="seconds")]
    for col in cols:
        raw = row.get(col.uuid)
        cells.append("" if raw is None else col.cell(raw))
    return ",".join(cells)


def csv_text(profile: Profile, recording: Recording) -> str:
    cols = columns(profile)
    lines = [header(cols), *(row_text(cols, recording, k) for k in range(len(recording.rows)))]
    return "\n".join(lines) + "\n"


def file_stamp(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H-%M-%S")


def file_part(name: str) -> str:
    """A device name made safe for a file name."""
    return re.sub(r"[^\w.-]+", "-", name)


def _decimals(scale: float | None) -> int:
    if scale is None or scale >= 1:
        return 0
    return max(0, -math.floor(math.log10(scale) + 1e-9))


def _number_cell(codec: Codec, c: Characteristic) -> Callable[[bytes], str]:
    places = _decimals(c.scale)

    def cell(raw: bytes) -> str:
        try:
            decoded = codec.decode(c.name, raw)
        except AoiToothError:
            return ""
        if decoded.is_sentinel or decoded.value is None:
            return ""
        value = decoded.value
        if isinstance(value, float):
            return f"{value:.{places}f}"
        return str(value if decoded.numeric is None else decoded.numeric)

    return cell


def _struct_cell(codec: Codec, c: Characteristic, field: str) -> Callable[[bytes], str]:
    def cell(raw: bytes) -> str:
        try:
            value = codec.decode(c.name, raw).value
        except AoiToothError:
            return ""
        return str(value[field]) if isinstance(value, dict) else ""

    return cell


class AutoRecord:
    """Appends each new row of one device's recording to a CSV file
    (REQ-REC-011). Rows recorded before it started are not written."""

    def __init__(self, profile: Profile, recording: Recording, path: Path) -> None:
        self.path = path
        self._cols = columns(profile)
        self._recording = recording
        self._next = len(recording.rows)
        self.rows = 0
        self.last_write: datetime | None = None
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as f:
            f.write(header(self._cols) + "\n")

    def append_new(self, now: datetime) -> int:
        lines = [
            row_text(self._cols, self._recording, k)
            for k in range(self._next, len(self._recording.rows))
        ]
        if not lines:
            return 0
        with self.path.open("a", encoding="utf-8", newline="") as f:
            f.write("\n".join(lines) + "\n")
        self._next = len(self._recording.rows)
        self.rows += len(lines)
        self.last_write = now
        return len(lines)
