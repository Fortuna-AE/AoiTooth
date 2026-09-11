"""Value types: pure ``bytes`` <-> Python value conversion.

Each type knows only how to serialise one primitive shape. Profile-level
concerns (scaling, sentinels, enum labels) live in :mod:`ble_diag_console.adapters.codec`.

All multi-byte integers are little-endian, matching the firmware GATT contract.
"""

from dataclasses import dataclass

from .errors import EncodingError, ValueLengthError, ValueRangeError

BYTE_ORDER = "little"


@dataclass(frozen=True)
class IntType:
    """A fixed-width little-endian integer."""

    bits: int
    signed: bool

    @property
    def size(self) -> int:
        return self.bits // 8

    @property
    def bounds(self) -> tuple[int, int]:
        if self.signed:
            return -(1 << (self.bits - 1)), (1 << (self.bits - 1)) - 1
        return 0, (1 << self.bits) - 1

    def decode(self, data: bytes) -> int:
        if len(data) != self.size:
            raise ValueLengthError(expected=self.size, actual=len(data))
        return int.from_bytes(data, BYTE_ORDER, signed=self.signed)

    def encode(self, value: object) -> bytes:
        if isinstance(value, bool) or not isinstance(value, int):
            raise EncodingError(f"expected int, got {type(value).__name__}")
        low, high = self.bounds
        if not low <= value <= high:
            raise ValueRangeError(value=value, low=low, high=high)
        return value.to_bytes(self.size, BYTE_ORDER, signed=self.signed)


@dataclass(frozen=True)
class Utf8Type:
    """A variable-length UTF-8 string, optionally capped in bytes."""

    max_bytes: int | None = None

    def decode(self, data: bytes) -> str:
        if self.max_bytes is not None and len(data) > self.max_bytes:
            raise ValueLengthError(expected=self.max_bytes, actual=len(data), exact=False)
        try:
            return bytes(data).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise EncodingError(f"not valid UTF-8: {exc}") from exc

    def encode(self, value: object) -> bytes:
        if not isinstance(value, str):
            raise EncodingError(f"expected str, got {type(value).__name__}")
        raw = value.encode("utf-8")
        if self.max_bytes is not None and len(raw) > self.max_bytes:
            raise ValueLengthError(expected=self.max_bytes, actual=len(raw), exact=False)
        return raw


@dataclass(frozen=True)
class BytesType:
    """A raw byte string, optionally capped in length."""

    max_len: int | None = None

    def decode(self, data: bytes) -> bytes:
        if self.max_len is not None and len(data) > self.max_len:
            raise ValueLengthError(expected=self.max_len, actual=len(data), exact=False)
        return bytes(data)

    def encode(self, value: object) -> bytes:
        if not isinstance(value, (bytes, bytearray)):
            raise EncodingError(f"expected bytes, got {type(value).__name__}")
        if self.max_len is not None and len(value) > self.max_len:
            raise ValueLengthError(expected=self.max_len, actual=len(value), exact=False)
        return bytes(value)


@dataclass(frozen=True)
class StructField:
    name: str
    type: IntType


@dataclass(frozen=True)
class StructType:
    """A fixed layout of named integer fields, in order."""

    fields: tuple[StructField, ...]

    @property
    def size(self) -> int:
        return sum(field.type.size for field in self.fields)

    def decode(self, data: bytes) -> dict[str, int]:
        if len(data) != self.size:
            raise ValueLengthError(expected=self.size, actual=len(data))
        result: dict[str, int] = {}
        offset = 0
        for field in self.fields:
            end = offset + field.type.size
            result[field.name] = field.type.decode(data[offset:end])
            offset = end
        return result

    def encode(self, value: object) -> bytes:
        if not isinstance(value, dict):
            raise EncodingError(f"expected dict, got {type(value).__name__}")
        parts = []
        for field in self.fields:
            if field.name not in value:
                raise EncodingError(f"missing struct field {field.name!r}")
            parts.append(field.type.encode(value[field.name]))
        return b"".join(parts)


ValueType = IntType | Utf8Type | BytesType | StructType

UINT8 = IntType(bits=8, signed=False)
UINT16 = IntType(bits=16, signed=False)
UINT32 = IntType(bits=32, signed=False)
INT8 = IntType(bits=8, signed=True)
INT16 = IntType(bits=16, signed=True)
INT32 = IntType(bits=32, signed=True)

SCALAR_TYPES: dict[str, IntType] = {
    "uint8": UINT8,
    "uint16": UINT16,
    "uint32": UINT32,
    "int8": INT8,
    "int16": INT16,
    "int32": INT32,
}
