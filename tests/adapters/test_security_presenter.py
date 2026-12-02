import asyncio

import pytest

from ble_diag_console.adapters.presenters.security_presenter import SecurityPresenter
from ble_diag_console.application.security import SecuritySession
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class FakeTransport:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def read(self, uuid):
        if self.fail:
            raise ConnectionError("simulated: encryption not established")
        return b"\x01"


def test_warm_up_reports_established_on_success(profile):
    presenter = SecurityPresenter(SecuritySession(FakeTransport(), profile))

    vm = asyncio.run(presenter.warm_up())

    assert vm.supported
    assert vm.established
    assert vm.display == "🔒 セキュア接続: 確立"


def test_warm_up_reports_not_established_on_failure(profile):
    presenter = SecurityPresenter(SecuritySession(FakeTransport(fail=True), profile))

    vm = asyncio.run(presenter.warm_up())

    assert vm.supported
    assert not vm.established
    assert vm.display == "🔓 セキュア接続: 未確立"


def test_warm_up_reports_unsupported_and_shows_nothing_without_a_probe():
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
    presenter = SecurityPresenter(SecuritySession(FakeTransport(), profile_without_probe))

    vm = asyncio.run(presenter.warm_up())

    assert not vm.supported
    assert vm.display == ""
