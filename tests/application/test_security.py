import asyncio

import pytest

from ble_diag_console.application.security import SecuritySession
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class FakeTransport:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.reads: list[str] = []

    async def read(self, uuid):
        self.reads.append(uuid)
        if self.fail:
            raise ConnectionError("simulated: encryption not established")
        return b"\x01"


def test_is_supported_true_when_profile_declares_the_probe(profile):
    session = SecuritySession(FakeTransport(), profile)
    assert session.is_supported


def test_is_supported_false_for_a_profile_without_a_probe():
    from ble_diag_console.adapters.yaml_profile_repository import YamlProfileRepository

    minimal_yaml = """
    name: minimal
    services:
      - name: diagnostics
        uuid: 0000AAAA-0000-1000-8000-00805f9b34fb
        characteristics:
          - name: value
            uuid: 0000BBBB-0000-1000-8000-00805f9b34fb
            properties: [read]
            value: {type: uint8}
    """
    profile_without_probe = YamlProfileRepository.loads(minimal_yaml)
    session = SecuritySession(FakeTransport(), profile_without_probe)

    assert not session.is_supported
    assert asyncio.run(session.warm_up()) is False


def test_warm_up_reads_the_probe_characteristic_by_uuid(profile):
    transport = FakeTransport()
    session = SecuritySession(transport, profile)

    result = asyncio.run(session.warm_up())

    assert result is True
    assert transport.reads == [profile.characteristic("security_probe").uuid]


def test_warm_up_returns_false_when_the_read_fails(profile):
    session = SecuritySession(FakeTransport(fail=True), profile)
    assert asyncio.run(session.warm_up()) is False
