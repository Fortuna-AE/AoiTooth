"""The GATT profile domain model.

A :class:`Profile` is the tool's single point of device specialisation: UUIDs,
properties, value encodings and access requirements, loaded from a machine-readable
file. Nothing here performs I/O or parsing; construction is the repository's job.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum

from .errors import UnknownCharacteristicError
from .uuids import normalize_uuid
from .value_types import ValueType


class Property(StrEnum):
    READ = "read"
    WRITE = "write"
    WRITE_NO_RESPONSE = "write_no_response"
    NOTIFY = "notify"
    INDICATE = "indicate"


class AccessRequirement(StrEnum):
    NONE = "none"
    ENCRYPTION = "encryption"


@dataclass(frozen=True)
class Chart:
    """How a characteristic is charted (REQ-DIA-001). ``low`` / ``high`` bound the
    plot in display units (after ``scale``); None fits the plot to the data.
    ``threshold`` names another characteristic whose value is drawn as a line
    (REQ-DIA-004)."""

    low: float | None = None
    high: float | None = None
    threshold: str | None = None


@dataclass(frozen=True)
class Characteristic:
    name: str
    uuid: str
    properties: frozenset[Property]
    value: ValueType
    read_requirement: AccessRequirement = AccessRequirement.NONE
    write_requirement: AccessRequirement = AccessRequirement.NONE
    scale: float | None = None
    unit: str | None = None
    enum: dict[int, str] = field(default_factory=dict)
    sentinels: dict[int, str] = field(default_factory=dict)
    const: int | None = None
    chart: Chart | None = None  # charted, and Notify starts on (REQ-DIA-032)
    record: bool = False  # a CSV column (REQ-REC-001)

    @property
    def readable(self) -> bool:
        return Property.READ in self.properties

    @property
    def writable(self) -> bool:
        return bool(self.properties & {Property.WRITE, Property.WRITE_NO_RESPONSE})

    @property
    def notifiable(self) -> bool:
        return bool(self.properties & {Property.NOTIFY, Property.INDICATE})


@dataclass(frozen=True)
class Service:
    name: str
    uuid: str
    characteristics: tuple[Characteristic, ...]


@dataclass(frozen=True)
class Profile:
    name: str
    services: tuple[Service, ...]
    byte_order: str = "little"
    description: str = ""
    targets_firmware_contract: str | None = None

    def characteristics(self) -> Iterator[Characteristic]:
        for service in self.services:
            yield from service.characteristics

    def characteristic(self, key: str) -> Characteristic:
        """Look a characteristic up by exact name or by (normalised) UUID."""
        for characteristic in self.characteristics():
            if characteristic.name == key:
                return characteristic
        try:
            wanted = normalize_uuid(key)
        except ValueError:
            raise UnknownCharacteristicError(key) from None
        for characteristic in self.characteristics():
            if characteristic.uuid == wanted:
                return characteristic
        raise UnknownCharacteristicError(key)
