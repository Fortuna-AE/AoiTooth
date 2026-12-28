"""Characteristic table use case: what the Diagnostics tab lists, and Read / Write /
Notify on any row of it, profiled or not.

The device's discover result only carries UUIDs and properties; names and value
types come from matching it against the profile. A characteristic the profile
does not declare is still listed and operable by UUID (REQ-DIA-020, REQ-WRT-003).
Deals only in raw bytes — decoding and input parsing are a presenter's job.
Requirement IDs refer to ``docs/20-requirements/requirements.md``.
"""

import contextlib
from dataclasses import dataclass

from ..domain.profile import Characteristic, Profile, Property
from ..domain.uuids import normalize_uuid
from .ports import BleTransportPort, DiscoveredService, NotifyCallback, NotifyPreferencesPort

# Handled by the OTA tab, not listed in the table (REQ-DIA-010).
OTA_ONLY = frozenset({"ota_control", "ota_data"})

# bleak's property strings, for characteristics the profile does not declare.
_READ = "read"
_WRITE = "write"
_WRITE_NO_RESPONSE = "write-without-response"
_NOTIFY = frozenset({"notify", "indicate"})


@dataclass(frozen=True)
class TableRow:
    uuid: str
    characteristic: Characteristic | None = None  # None: not in the profile
    discovered: frozenset[str] = frozenset()  # properties as discover reported them

    @property
    def key(self) -> str:
        return self.characteristic.name if self.characteristic else self.uuid

    @property
    def readable(self) -> bool:
        if self.characteristic:
            return self.characteristic.readable
        return _READ in self.discovered

    @property
    def writable(self) -> bool:
        if self.characteristic:
            return self.characteristic.writable
        return bool(self.discovered & {_WRITE, _WRITE_NO_RESPONSE})

    @property
    def notifiable(self) -> bool:
        if self.characteristic:
            return self.characteristic.notifiable
        return bool(self.discovered & _NOTIFY)

    @property
    def write_response(self) -> bool:
        """Write with response unless the characteristic only allows without."""
        if self.characteristic:
            return Property.WRITE in self.characteristic.properties
        return _WRITE in self.discovered


@dataclass(frozen=True)
class TableSection:
    uuid: str
    name: str | None  # None: a service the profile does not declare
    rows: tuple[TableRow, ...]


def build_table(profile: Profile, discovered: list[DiscoveredService]) -> list[TableSection]:
    """Profile order, one section per service (REQ-DIA-010). Undeclared
    characteristics go at the end of their service, undeclared services at the end
    of the table (REQ-DIA-020). A declared characteristic the device lacks is still
    listed; how to point that out is undecided."""
    found = {normalize_uuid(s.uuid): s for s in discovered}
    declared = {c.uuid for c in profile.characteristics()}
    sections: list[TableSection] = []
    for service in profile.services:
        rows = [
            TableRow(c.uuid, c, _discovered_properties(found.get(service.uuid), c.uuid))
            for c in service.characteristics
            if c.name not in OTA_ONLY
        ]
        rows += _undeclared(found.get(service.uuid), declared)
        if rows:
            sections.append(TableSection(service.uuid, service.name, tuple(rows)))
    known_services = {s.uuid for s in profile.services}
    for uuid, service in found.items():
        if uuid not in known_services:
            rows = _undeclared(service, declared)
            if rows:
                sections.append(TableSection(uuid, None, tuple(rows)))
    return sections


def _discovered_properties(service: DiscoveredService | None, uuid: str) -> frozenset[str]:
    for c in service.characteristics if service else ():
        if normalize_uuid(c.uuid) == uuid:
            return c.properties
    return frozenset()


def _undeclared(service: DiscoveredService | None, declared: set[str]) -> list[TableRow]:
    if service is None:
        return []
    return [
        TableRow(normalize_uuid(c.uuid), None, c.properties)
        for c in service.characteristics
        if normalize_uuid(c.uuid) not in declared
    ]


class CharacteristicSession:
    """Read / Write / Notify by row, on an already-connected transport."""

    def __init__(
        self,
        transport: BleTransportPort,
        profile: Profile,
        preferences: NotifyPreferencesPort,
    ) -> None:
        self._transport = transport
        self._profile = profile
        self._preferences = preferences
        self._subscribed: set[str] = set()

    async def load_table(self) -> list[TableSection]:
        return build_table(self._profile, await self._transport.discover())

    async def read(self, row: TableRow) -> bytes:
        return await self._transport.read(row.uuid)

    async def write(self, row: TableRow, data: bytes) -> None:
        await self._transport.write(row.uuid, data, response=row.write_response)

    def initial_notify(self, row: TableRow) -> bool:
        """The user's remembered choice, else ON only for charted items (REQ-DIA-032)."""
        if not row.notifiable:
            return False
        remembered = self._preferences.get(self._profile.name, row.key)
        if remembered is not None:
            return remembered
        return row.characteristic is not None and row.characteristic.chart is not None

    def is_subscribed(self, row: TableRow) -> bool:
        return row.uuid in self._subscribed

    async def subscribe(self, row: TableRow, callback: NotifyCallback) -> None:
        if row.uuid in self._subscribed:
            return
        await self._transport.subscribe(row.uuid, callback)
        self._subscribed.add(row.uuid)

    async def unsubscribe(self, row: TableRow) -> None:
        if row.uuid not in self._subscribed:
            return
        self._subscribed.discard(row.uuid)
        await self._transport.unsubscribe(row.uuid)

    def remember_notify(self, row: TableRow, on: bool) -> None:
        """Called only for a toggle the user made on the row (REQ-DIA-033)."""
        self._preferences.set(self._profile.name, row.key, on)

    async def unsubscribe_all(self) -> None:
        """Stop every subscription. Also called after the link dropped, when the
        transport can no longer answer, so failures are ignored."""
        for uuid in list(self._subscribed):
            self._subscribed.discard(uuid)
            with contextlib.suppress(Exception):
                await self._transport.unsubscribe(uuid)
