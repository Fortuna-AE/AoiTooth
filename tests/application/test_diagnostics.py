import asyncio

import pytest

from ble_diag_console.application.diagnostics import DiagnosticsSession
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class FakeTransport:
    def __init__(self, values: dict[str, bytes]) -> None:
        self._values = values
        self.subscriptions: dict[str, object] = {}
        self.unsubscribed: list[str] = []

    async def read(self, uuid):
        return self._values[uuid]

    async def subscribe(self, uuid, callback):
        self.subscriptions[uuid] = callback

    async def unsubscribe(self, uuid):
        self.unsubscribed.append(uuid)
        self.subscriptions.pop(uuid, None)


def test_read_looks_up_uuid_by_characteristic_name(profile):
    uuid = profile.characteristic("temperature").uuid
    transport = FakeTransport({uuid: b"\x2c\x09"})
    session = DiagnosticsSession(transport, profile)

    assert asyncio.run(session.read("temperature")) == b"\x2c\x09"


def test_read_many_reads_every_requested_characteristic(profile):
    temp_uuid = profile.characteristic("temperature").uuid
    heap_uuid = profile.characteristic("free_heap").uuid
    transport = FakeTransport({temp_uuid: b"\x2c\x09", heap_uuid: b"\x00\x10\x00\x00"})
    session = DiagnosticsSession(transport, profile)

    result = asyncio.run(session.read_many(["temperature", "free_heap"]))

    assert result == {"temperature": b"\x2c\x09", "free_heap": b"\x00\x10\x00\x00"}


def test_subscribe_and_unsubscribe_by_characteristic_name(profile):
    uuid = profile.characteristic("temperature").uuid
    transport = FakeTransport({})
    session = DiagnosticsSession(transport, profile)

    def callback(data: bytes) -> None:
        pass

    asyncio.run(session.subscribe("temperature", callback))
    assert transport.subscriptions[uuid] is callback

    asyncio.run(session.unsubscribe("temperature"))
    assert transport.unsubscribed == [uuid]
