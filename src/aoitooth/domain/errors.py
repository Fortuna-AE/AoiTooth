"""Domain-level exception hierarchy.

Every error raised by the pure core derives from :class:`AoiToothError` so callers
can distinguish contract/codec problems from unexpected bugs.
"""


class AoiToothError(Exception):
    """Base class for every error raised by the pure core."""


class ProfileError(AoiToothError):
    """A problem with a GATT profile definition or a lookup against it."""


class ProfileValidationError(ProfileError):
    """A profile document is structurally invalid or violates a rule."""

    def __init__(self, message: str, *, path: str | None = None) -> None:
        self.path = path
        super().__init__(f"{path}: {message}" if path else message)


class UnknownCharacteristicError(ProfileError):
    """No characteristic in the profile matches the given name or UUID."""

    def __init__(self, key: str) -> None:
        self.key = key
        super().__init__(f"no characteristic matches {key!r}")


class CodecError(AoiToothError):
    """A value could not be encoded to or decoded from its wire form."""


class ValueLengthError(CodecError):
    """A byte string has the wrong length for its value type."""

    def __init__(self, *, expected: int, actual: int, exact: bool = True) -> None:
        self.expected = expected
        self.actual = actual
        self.exact = exact
        qualifier = "exactly" if exact else "at most"
        super().__init__(f"expected {qualifier} {expected} bytes, got {actual}")


class ValueRangeError(CodecError):
    """A numeric value is outside the range its value type can represent."""

    def __init__(self, *, value: object, low: int, high: int) -> None:
        self.value = value
        self.low = low
        self.high = high
        super().__init__(f"value {value!r} out of range [{low}, {high}]")


class EncodingError(CodecError):
    """A value has the wrong Python type, or text is not valid UTF-8."""


class OtaError(AoiToothError):
    """An OTA helper was called with an argument it cannot honour."""


class InvalidTransitionError(AoiToothError):
    """A session transition was requested in a state where its guard does not hold."""

    def __init__(self, transition: str, phase: str, ota: str) -> None:
        self.transition = transition
        self.phase = phase
        self.ota = ota
        super().__init__(f"{transition} is not allowed in phase={phase}, ota={ota}")


# Names as the Bluetooth Core Specification (Vol 3, Part F, 3.4.1.1) gives them,
# plus the common profile error codes (Core Specification Supplement, Part B).
ATT_ERROR_NAMES: dict[int, str] = {
    0x01: "Invalid Handle",
    0x02: "Read Not Permitted",
    0x03: "Write Not Permitted",
    0x04: "Invalid PDU",
    0x05: "Insufficient Authentication",
    0x06: "Request Not Supported",
    0x07: "Invalid Offset",
    0x08: "Insufficient Authorization",
    0x09: "Prepare Queue Full",
    0x0A: "Attribute Not Found",
    0x0B: "Attribute Not Long",
    0x0C: "Encryption Key Size Too Short",
    0x0D: "Invalid Attribute Value Length",
    0x0E: "Unlikely Error",
    0x0F: "Insufficient Encryption",
    0x10: "Unsupported Group Type",
    0x11: "Insufficient Resources",
    0x12: "Database Out Of Sync",
    0x13: "Value Not Allowed",
    0xFC: "Write Request Rejected",
    0xFD: "Client Characteristic Configuration Descriptor Improperly Configured",
    0xFE: "Procedure Already in Progress",
    0xFF: "Out of Range",
}


class AttError(AoiToothError):
    """The peer answered a GATT request with an ATT error response."""

    def __init__(self, code: int) -> None:
        self.code = code
        self.name = ATT_ERROR_NAMES.get(code, "Unknown Error")
        super().__init__(f"ATT 0x{code:02X} {self.name}")
