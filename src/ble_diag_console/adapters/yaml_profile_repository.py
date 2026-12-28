"""Build :class:`~ble_diag_console.domain.profile.Profile` objects from YAML.

The YAML schema is documented in ``docs/gatt-profile-format.md``. This module is
the only place that parses profile documents, and it validates every rule the
domain model assumes.
"""

from collections.abc import Iterable, Mapping
from pathlib import Path

import yaml

from ..domain.errors import BleDiagError, ProfileValidationError
from ..domain.profile import (
    AccessRequirement,
    Characteristic,
    Chart,
    Profile,
    Property,
    Service,
)
from ..domain.uuids import normalize_uuid
from ..domain.value_types import (
    SCALAR_TYPES,
    BytesType,
    IntType,
    StructField,
    StructType,
    Utf8Type,
    ValueType,
)


class YamlProfileRepository:
    """A :class:`~ble_diag_console.application.ports.ProfileRepositoryPort` over YAML text."""

    def __init__(self, sources: Mapping[str, str]) -> None:
        self._sources = dict(sources)
        self._cache: dict[str, Profile] = {}

    @classmethod
    def from_paths(cls, paths: Iterable[Path]) -> YamlProfileRepository:
        sources: dict[str, str] = {}
        for path in paths:
            sources[path.stem] = path.read_text(encoding="utf-8")
        return cls(sources)

    @classmethod
    def from_directory(cls, directory: Path) -> YamlProfileRepository:
        return cls.from_paths(sorted(directory.glob("*.yml")))

    def available(self) -> list[str]:
        return sorted(self._sources)

    def get(self, name: str) -> Profile:
        if name not in self._cache:
            if name not in self._sources:
                raise ProfileValidationError(f"no such profile {name!r}")
            self._cache[name] = self.loads(self._sources[name], source=name)
        return self._cache[name]

    @classmethod
    def loads(cls, text: str, *, source: str = "<string>") -> Profile:
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ProfileValidationError(f"invalid YAML: {exc}", path=source) from exc
        if not isinstance(data, dict):
            raise ProfileValidationError("top level must be a mapping", path=source)
        return _build_profile(data, source=source)


def _build_profile(data: dict, *, source: str) -> Profile:
    name = _require_str(data, "name", source)

    byte_order = data.get("byte_order", "little")
    if byte_order != "little":
        raise ProfileValidationError(
            f"only little-endian is supported, got {byte_order!r}", path=source
        )

    raw_services = data.get("services")
    if not isinstance(raw_services, list) or not raw_services:
        raise ProfileValidationError("'services' must be a non-empty list", path=source)

    seen_names: set[str] = set()
    seen_uuids: set[str] = set()
    services: list[Service] = []
    for index, raw_service in enumerate(raw_services):
        services.append(
            _build_service(raw_service, f"{source}.services[{index}]", seen_names, seen_uuids)
        )

    _check_thresholds(services, source)
    return Profile(
        name=name,
        services=tuple(services),
        byte_order=byte_order,
        description=str(data.get("description", "")),
        targets_firmware_contract=_optional_str(data.get("targets_firmware_contract")),
    )


def _build_service(raw: object, path: str, seen_names: set[str], seen_uuids: set[str]) -> Service:
    if not isinstance(raw, dict):
        raise ProfileValidationError("service must be a mapping", path=path)

    name = _require_str(raw, "name", path)
    uuid = _normalize(raw.get("uuid"), f"{path}.uuid")
    write_default = _parse_requirement(raw.get("write_requirement"), f"{path}.write_requirement")
    read_default = _parse_requirement(raw.get("read_requirement"), f"{path}.read_requirement")

    raw_chars = raw.get("characteristics")
    if not isinstance(raw_chars, list) or not raw_chars:
        raise ProfileValidationError("'characteristics' must be a non-empty list", path=path)

    characteristics: list[Characteristic] = []
    for index, raw_char in enumerate(raw_chars):
        characteristic = _build_characteristic(
            raw_char, f"{path}.characteristics[{index}]", write_default, read_default
        )
        if characteristic.name in seen_names:
            raise ProfileValidationError(
                f"duplicate characteristic name {characteristic.name!r}", path=path
            )
        if characteristic.uuid in seen_uuids:
            raise ProfileValidationError(
                f"duplicate characteristic UUID {characteristic.uuid}", path=path
            )
        seen_names.add(characteristic.name)
        seen_uuids.add(characteristic.uuid)
        characteristics.append(characteristic)

    return Service(name=name, uuid=uuid, characteristics=tuple(characteristics))


def _build_characteristic(
    raw: object,
    path: str,
    write_default: AccessRequirement,
    read_default: AccessRequirement,
) -> Characteristic:
    if not isinstance(raw, dict):
        raise ProfileValidationError("characteristic must be a mapping", path=path)

    name = _require_str(raw, "name", path)
    uuid = _normalize(raw.get("uuid"), f"{path}.uuid")
    properties = frozenset(
        _parse_property(item, f"{path}.properties") for item in raw.get("properties", [])
    )
    value = _parse_value(raw.get("value"), f"{path}.value")

    writable = bool(properties & {Property.WRITE, Property.WRITE_NO_RESPONSE})
    readable = Property.READ in properties
    write_requirement = (
        _parse_requirement(raw["write_requirement"], f"{path}.write_requirement")
        if "write_requirement" in raw
        else write_default
    )
    read_requirement = (
        _parse_requirement(raw["read_requirement"], f"{path}.read_requirement")
        if "read_requirement" in raw
        else read_default
    )
    if not writable:
        write_requirement = AccessRequirement.NONE
    if not readable:
        read_requirement = AccessRequirement.NONE

    scale = raw.get("scale")
    if scale is not None:
        if not isinstance(value, IntType):
            raise ProfileValidationError("'scale' only applies to integer types", path=path)
        scale = float(scale)

    enum = {int(key): str(val) for key, val in (raw.get("enum") or {}).items()}
    sentinels = _parse_sentinels(raw.get("sentinels"), f"{path}.sentinels")

    const = raw.get("const")
    if const is not None:
        if not isinstance(const, int):
            raise ProfileValidationError(f"'const' must be an integer, got {const!r}", path=path)
        try:
            value.encode(const)
        except BleDiagError as exc:
            raise ProfileValidationError(
                f"'const' invalid for value type: {exc}", path=path
            ) from exc

    chart = _parse_chart(raw.get("chart", False), value, f"{path}.chart")
    record = raw.get("record", False)
    if not isinstance(record, bool):
        raise ProfileValidationError(f"'record' must be true or false, got {record!r}", path=path)
    if record and not isinstance(value, (IntType, StructType)):
        raise ProfileValidationError("'record' only applies to integer and struct types", path=path)

    return Characteristic(
        name=name,
        uuid=uuid,
        properties=properties,
        value=value,
        read_requirement=read_requirement,
        write_requirement=write_requirement,
        scale=scale,
        unit=_optional_str(raw.get("unit")),
        enum=enum,
        sentinels=sentinels,
        const=const,
        chart=chart,
        record=record,
    )


def _parse_chart(raw: object, value: ValueType, path: str) -> Chart | None:
    if raw is False:
        return None
    if not isinstance(value, IntType):
        raise ProfileValidationError("'chart' only applies to integer types", path=path)
    if raw is True:
        return Chart()
    if not isinstance(raw, dict):
        raise ProfileValidationError(
            f"'chart' must be true, false or a mapping, got {raw!r}", path=path
        )
    unknown = set(raw) - {"low", "high", "threshold"}
    if unknown:
        raise ProfileValidationError(f"unknown keys {sorted(unknown)}", path=path)
    low, high = raw.get("low"), raw.get("high")
    for key, bound in (("low", low), ("high", high)):
        if bound is not None and (isinstance(bound, bool) or not isinstance(bound, (int, float))):
            raise ProfileValidationError(f"'{key}' must be a number, got {bound!r}", path=path)
    if low is not None and high is not None and not low < high:
        raise ProfileValidationError("'low' must be less than 'high'", path=path)
    threshold = raw.get("threshold")
    if threshold is not None and not isinstance(threshold, str):
        raise ProfileValidationError(
            f"'threshold' must be a characteristic name, got {threshold!r}", path=path
        )
    return Chart(
        low=None if low is None else float(low),
        high=None if high is None else float(high),
        threshold=threshold,
    )


def _check_thresholds(services: list[Service], source: str) -> None:
    """A threshold must name a readable integer characteristic of the same profile."""
    by_name = {c.name: c for s in services for c in s.characteristics}
    for c in by_name.values():
        if c.chart is None or c.chart.threshold is None:
            continue
        target = by_name.get(c.chart.threshold)
        if target is None:
            raise ProfileValidationError(
                f"{c.name}: threshold {c.chart.threshold!r} is not a characteristic", path=source
            )
        if not target.readable or not isinstance(target.value, IntType):
            raise ProfileValidationError(
                f"{c.name}: threshold {target.name!r} must be a readable integer", path=source
            )


def _parse_value(spec: object, path: str) -> ValueType:
    if not isinstance(spec, dict) or "type" not in spec:
        raise ProfileValidationError("value must be a mapping with a 'type'", path=path)
    kind = spec["type"]
    if kind in SCALAR_TYPES:
        return SCALAR_TYPES[kind]
    if kind == "utf8":
        return Utf8Type(max_bytes=_optional_int(spec.get("max_bytes"), f"{path}.max_bytes"))
    if kind == "bytes":
        return BytesType(max_len=_optional_int(spec.get("max_len"), f"{path}.max_len"))
    if kind == "struct":
        raw_fields = spec.get("fields")
        if not isinstance(raw_fields, list) or not raw_fields:
            raise ProfileValidationError("struct requires a non-empty 'fields' list", path=path)
        fields: list[StructField] = []
        for index, raw_field in enumerate(raw_fields):
            field_path = f"{path}.fields[{index}]"
            if not isinstance(raw_field, dict):
                raise ProfileValidationError("struct field must be a mapping", path=field_path)
            field_type = raw_field.get("type")
            if field_type not in SCALAR_TYPES:
                raise ProfileValidationError(
                    f"struct fields must be integer types, got {field_type!r}", path=field_path
                )
            fields.append(
                StructField(
                    name=_require_str(raw_field, "name", field_path),
                    type=SCALAR_TYPES[field_type],
                )
            )
        return StructType(fields=tuple(fields))
    raise ProfileValidationError(f"unknown value type {kind!r}", path=path)


def _parse_property(raw: object, path: str) -> Property:
    try:
        return Property(raw)
    except ValueError:
        raise ProfileValidationError(f"unknown property {raw!r}", path=path) from None


def _parse_requirement(raw: object, path: str) -> AccessRequirement:
    if raw is None:
        return AccessRequirement.NONE
    try:
        return AccessRequirement(raw)
    except ValueError:
        raise ProfileValidationError(f"unknown access requirement {raw!r}", path=path) from None


def _parse_sentinels(raw: object, path: str) -> dict[int, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ProfileValidationError("'sentinels' must be a mapping", path=path)
    result: dict[int, str] = {}
    for key, val in raw.items():
        meaning = val.get("meaning", "") if isinstance(val, dict) else val
        result[int(key)] = str(meaning)
    return result


def _require_str(mapping: dict, key: str, path: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value:
        raise ProfileValidationError(
            f"'{key}' is required and must be a non-empty string", path=path
        )
    return value


def _optional_str(value: object) -> str | None:
    return None if value is None else str(value)


def _optional_int(value: object, path: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise ProfileValidationError(f"expected an integer, got {value!r}", path=path)
    return value


def _normalize(value: object, path: str) -> str:
    if not isinstance(value, str):
        raise ProfileValidationError("'uuid' is required and must be a string", path=path)
    try:
        return normalize_uuid(value)
    except ValueError as exc:
        raise ProfileValidationError(str(exc), path=path) from exc
