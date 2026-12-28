"""GATT UUID normalisation.

Accepts 128-bit UUIDs (with or without hyphens) and 16-bit short UUIDs (with or
without a ``0x`` prefix), and returns the canonical lowercase hyphenated form.
16-bit UUIDs are expanded with the Bluetooth Base UUID.
"""

import re

_BASE_UUID_SUFFIX = "-0000-1000-8000-00805f9b34fb"
_SHORT_16 = re.compile(r"\A[0-9a-f]{4}\Z")
_SHORT_32 = re.compile(r"\A[0-9a-f]{8}\Z")
_COMPACT_128 = re.compile(r"\A[0-9a-f]{32}\Z")


def normalize_uuid(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"UUID must be a string, got {type(value).__name__}")

    text = value.strip().lower()
    if text.startswith("0x"):
        text = text[2:]

    if _SHORT_16.match(text):
        text = f"0000{text}"
    if _SHORT_32.match(text):
        return f"{text}{_BASE_UUID_SUFFIX}"

    compact = text.replace("-", "")
    if _COMPACT_128.match(compact):
        return f"{compact[0:8]}-{compact[8:12]}-{compact[12:16]}-{compact[16:20]}-{compact[20:32]}"

    raise ValueError(f"not a valid UUID: {value!r}")
