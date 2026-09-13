"""Translate characteristic payloads between wire bytes and Python values.

The codec walks a :class:`~ble_diag_console.domain.profile.Profile`, applies the
value type of the addressed characteristic, then layers profile metadata on top:
scaling factors, sentinel values, enum labels and fixed constants.
"""

from dataclasses import dataclass

from ..domain.errors import EncodingError, ValueRangeError
from ..domain.profile import Profile
from ..domain.value_types import IntType


@dataclass(frozen=True)
class DecodedValue:
    characteristic: str
    raw: bytes
    value: object
    numeric: int | None = None
    label: str | None = None
    is_sentinel: bool = False
    unit: str | None = None

    def __str__(self) -> str:
        if self.is_sentinel:
            return self.label or "<sentinel>"
        if self.label is not None:
            return self.label if self.numeric is None else f"{self.label} ({self.numeric})"
        value = self.value
        if isinstance(value, float):
            text = f"{value:.2f}"
        elif isinstance(value, (bytes, bytearray)):
            text = value.hex(" ")
        elif isinstance(value, dict):
            text = ", ".join(f"{key}={val}" for key, val in value.items())
        else:
            text = str(value)
        return f"{text} {self.unit}" if self.unit else text


class Codec:
    def __init__(self, profile: Profile) -> None:
        self._profile = profile

    def decode(self, characteristic: str, data: bytes) -> DecodedValue:
        spec = self._profile.characteristic(characteristic)
        raw = bytes(data)
        base = spec.value.decode(raw)

        numeric = base if isinstance(base, int) else None
        value: object = base
        label: str | None = None
        is_sentinel = False

        if isinstance(base, int):
            if base in spec.sentinels:
                is_sentinel = True
                label = spec.sentinels[base]
                value = None
            elif base in spec.enum:
                label = spec.enum[base]
            elif spec.scale is not None:
                value = base * spec.scale

        return DecodedValue(
            characteristic=spec.name,
            raw=raw,
            value=value,
            numeric=numeric,
            label=label,
            is_sentinel=is_sentinel,
            unit=spec.unit,
        )

    def encode(self, characteristic: str, value: object) -> bytes:
        spec = self._profile.characteristic(characteristic)

        if spec.const is not None:
            if value is not None and value != spec.const:
                raise ValueRangeError(value=value, low=spec.const, high=spec.const)
            return spec.value.encode(spec.const)

        if isinstance(value, str) and spec.enum:
            labels = {label: number for number, label in spec.enum.items()}
            if value not in labels:
                raise EncodingError(
                    f"{value!r} is not a known label for {spec.name} "
                    f"(expected one of {sorted(labels)})"
                )
            value = labels[value]

        if isinstance(spec.value, IntType) and spec.scale is not None and isinstance(value, float):
            value = round(value / spec.scale)

        return spec.value.encode(value)
