"""Characteristic table use case: table layout (REQ-DIA-010, REQ-DIA-020) and
Notify initial state and memory (REQ-DIA-032, REQ-DIA-033)."""

import asyncio

import pytest

from ble_diag_console.application.characteristics import (
    CharacteristicSession,
    TableRow,
    build_table,
)
from ble_diag_console.application.ports import DiscoveredCharacteristic, DiscoveredService
from ble_diag_console.infrastructure.resources import bundled_profile_repository

EXTRA_CHAR = "e1a3c0d2-5b7f-4c11-9e2a-3f6d8b0c4a17"
EXTRA_SERVICE = "f0e1d2c3-b4a5-4697-8877-665544332211"
EXTRA_SERVICE_CHAR = "0a1b2c3d-4e5f-4061-8293-a4b5c6d7e8f9"


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


def discovered(profile, *, extra=True):
    services = []
    for service in profile.services:
        chars = [
            DiscoveredCharacteristic(c.uuid, frozenset(p.value for p in c.properties))
            for c in service.characteristics
        ]
        if extra and service.name == "diagnostics":
            extra_props = frozenset({"read", "notify"})
            chars.append(DiscoveredCharacteristic(EXTRA_CHAR.upper(), extra_props))
        services.append(DiscoveredService(service.uuid, tuple(chars)))
    if extra:
        services.append(
            DiscoveredService(
                EXTRA_SERVICE,
                (DiscoveredCharacteristic(EXTRA_SERVICE_CHAR, frozenset({"read", "write"})),),
            )
        )
    return services


class MemoryPreferences:
    def __init__(self):
        self.values = {}

    def get(self, profile, key):
        return self.values.get((profile, key))

    def set(self, profile, key, on):
        self.values[(profile, key)] = on


class FakeTransport:
    def __init__(self, services):
        self.services = services
        self.subscribed = {}
        self.writes = []

    async def discover(self):
        return self.services

    async def read(self, uuid):
        return b"\x00"

    async def write(self, uuid, data, *, response=True):
        self.writes.append((uuid, data, response))

    async def subscribe(self, uuid, callback):
        self.subscribed[uuid] = callback

    async def unsubscribe(self, uuid):
        self.subscribed.pop(uuid)


def test_table_follows_profile_order_by_service_without_ota_transfer(profile):
    sections = build_table(profile, discovered(profile, extra=False))

    assert [s.name for s in sections] == ["diagnostics", "security", "settings", "ota"]
    names = [row.key for s in sections for row in s.rows]
    ota_transfer = ("ota_control", "ota_data")
    expected = [c.name for c in profile.characteristics() if c.name not in ota_transfer]
    assert names == expected
    assert [row.key for row in sections[-1].rows] == ["ota_status"]


def test_undeclared_characteristics_go_to_the_end_of_their_service_or_table(profile):
    sections = build_table(profile, discovered(profile))

    diagnostics = sections[0]
    assert diagnostics.rows[-1].characteristic is None
    assert diagnostics.rows[-1].uuid == EXTRA_CHAR
    assert sections[-1].name is None
    assert sections[-1].uuid == EXTRA_SERVICE
    assert [r.uuid for r in sections[-1].rows] == [EXTRA_SERVICE_CHAR]
    assert sections[-1].rows[0].writable and sections[-1].rows[0].readable


def test_declared_characteristic_missing_on_the_device_is_still_listed(profile):
    sections = build_table(profile, [])

    assert sum(len(s.rows) for s in sections) == len(list(profile.characteristics())) - 2


def test_write_without_response_is_used_only_when_write_is_absent():
    assert TableRow("u", None, frozenset({"write"})).write_response
    assert not TableRow("u", None, frozenset({"write-without-response"})).write_response


def test_notify_starts_on_only_for_charted_items(profile):
    session = CharacteristicSession(FakeTransport([]), profile, MemoryPreferences())
    rows = {r.key: r for s in build_table(profile, []) for r in s.rows}

    on = {key for key, row in rows.items() if session.initial_notify(row)}

    assert on == {"temperature", "free_heap", "rssi"}


def test_a_toggle_is_remembered_per_profile_and_wins_over_the_default(profile):
    preferences = MemoryPreferences()
    session = CharacteristicSession(FakeTransport([]), profile, preferences)
    rows = {r.key: r for s in build_table(profile, []) for r in s.rows}

    session.remember_notify(rows["temperature"], False)
    session.remember_notify(rows["uptime"], True)

    again = CharacteristicSession(FakeTransport([]), profile, preferences)
    assert not again.initial_notify(rows["temperature"])
    assert again.initial_notify(rows["uptime"])
    assert preferences.values == {
        ("xiao-esp32c3", "temperature"): False,
        ("xiao-esp32c3", "uptime"): True,
    }


def test_undeclared_rows_are_remembered_by_uuid(profile):
    preferences = MemoryPreferences()
    session = CharacteristicSession(FakeTransport([]), profile, preferences)
    row = TableRow(EXTRA_CHAR, None, frozenset({"notify"}))

    assert not session.initial_notify(row)
    session.remember_notify(row, True)

    assert session.initial_notify(row)
    assert ("xiao-esp32c3", EXTRA_CHAR) in preferences.values


def test_unsubscribe_all_ignores_a_dead_link(profile):
    class DeadTransport(FakeTransport):
        async def unsubscribe(self, uuid):
            raise ConnectionError("gone")

    transport = DeadTransport([])
    session = CharacteristicSession(transport, profile, MemoryPreferences())
    row = TableRow("u", None, frozenset({"notify"}))

    async def scenario():
        await session.subscribe(row, lambda _: None)
        await session.unsubscribe_all()

    asyncio.run(scenario())
    assert not session.is_subscribed(row)
