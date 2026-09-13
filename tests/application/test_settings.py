import asyncio

import pytest

from ble_diag_console.application.settings import SettingsSession
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class FakeTransport:
    def __init__(self, values: dict[str, bytes]) -> None:
        self._values = values
        self.writes: list[tuple[str, bytes, bool]] = []

    async def read(self, uuid):
        return self._values[uuid]

    async def write(self, uuid, data, *, response=True):
        self.writes.append((uuid, bytes(data), response))


def test_read_looks_up_uuid_by_characteristic_name(profile):
    uuid = profile.characteristic("device_label").uuid
    transport = FakeTransport({uuid: b"XIAO-01"})
    session = SettingsSession(transport, profile)

    assert asyncio.run(session.read("device_label")) == b"XIAO-01"


def test_write_looks_up_uuid_and_always_requests_a_response(profile):
    transport = FakeTransport({})
    session = SettingsSession(transport, profile)

    asyncio.run(session.write("device_label", b"NEW-LABEL"))

    uuid = profile.characteristic("device_label").uuid
    assert transport.writes == [(uuid, b"NEW-LABEL", True)]


def test_requires_encryption_reflects_the_profile(profile):
    session = SettingsSession(FakeTransport({}), profile)

    # every settings characteristic in the bundled profile requires encryption...
    assert session.requires_encryption("device_label")
    assert session.requires_encryption("factory_reset")
    # ...unlike a read-only diagnostics characteristic.
    assert not session.requires_encryption("temperature")
