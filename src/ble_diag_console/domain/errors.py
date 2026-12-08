"""Domain-level exception hierarchy.

Every error raised by the pure core derives from :class:`BleDiagError` so callers
can distinguish contract/codec problems from unexpected bugs.
"""


class BleDiagError(Exception):
    """Base class for every error raised by the pure core."""


class ProfileError(BleDiagError):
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


class CodecError(BleDiagError):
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


class OtaError(BleDiagError):
    """An OTA helper was called with an argument it cannot honour."""


class InvalidTransitionError(BleDiagError):
    """A session transition was requested in a state where its guard does not hold."""

    def __init__(self, transition: str, phase: str, ota: str) -> None:
        self.transition = transition
        self.phase = phase
        self.ota = ota
        super().__init__(f"{transition} is not allowed in phase={phase}, ota={ota}")
