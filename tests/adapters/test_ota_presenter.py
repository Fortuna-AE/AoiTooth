"""OTA presenter: the image's version next to the running one (REQ-OTA-002, 003),
progress with time (REQ-OTA-004) and the steps (REQ-OTA-005)."""

import asyncio

import pytest

from ble_diag_console.adapters.presenters.ota_presenter import OtaPresenter
from ble_diag_console.application.connection import ConnectionSession
from ble_diag_console.application.notify_hub import NotifyHub
from ble_diag_console.application.ota import FlowState, OtaFlow
from ble_diag_console.infrastructure.resources import bundled_profile_repository
from tests.application.test_ota_flow import Device, esp_image


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        self.now += 1.0
        return self.now


def presenter_for(profile, current="1.2.0"):
    dev = Device(profile)
    hub = NotifyHub(dev)
    session = ConnectionSession(hub, profile, "AA")

    async def wait(_timeout):
        return True

    flow = OtaFlow(session, hub.view(), profile, wait_advertisement=wait, chunk_size=64)
    return session, OtaPresenter(flow, current_version=lambda: current, clock=Clock())


def test_versions_are_shown_side_by_side(profile):
    _, presenter = presenter_for(profile)
    presenter.choose(esp_image(b"1.3.0"), "fw.bin")
    assert presenter.versions_text() == "現在の firmware: 1.2.0　→　ファイル: 1.3.0"
    assert presenter.image_text() == f"イメージサイズ: {len(esp_image(b'1.3.0')):,} バイト"

    presenter.choose(b"\x00" * 10, "other.bin")
    assert presenter.versions_text().endswith("ファイル: 不明")


def test_a_run_reports_progress_and_every_step(profile):
    session, presenter = presenter_for(profile)
    presenter.choose(esp_image(b"1.3.0"), "fw.bin")
    progress, changes = [], []

    async def scenario():
        await session.connect()
        return await presenter.run(progress.append, changes.append)

    vm = asyncio.run(scenario())

    assert vm.state is FlowState.VERIFIED and vm.tone == "green"
    assert not vm.running and not vm.cancellable
    assert [s.mark for s in vm.steps] == ["✓"] * 5
    assert changes[0].cancellable  # during the transfer only (REQ-OTA-010)
    assert any(c.state is FlowState.REBOOTING and c.running for c in changes)
    assert progress[-1].percent == 100
    assert progress[-1].time_text.startswith("経過 0:0")
    assert presenter.view() == vm


def test_remaining_time_is_estimated_from_the_share_sent():
    from ble_diag_console.adapters.presenters.ota_presenter import OtaProgressViewModel
    from ble_diag_console.domain.ota import OtaState

    vm = OtaProgressViewModel(OtaState.IN_PROGRESS, 50, 100, 50, 30.0, 30.0)
    assert vm.time_text == "経過 0:30、残り 約 0:30"
    assert "50 / 100" in vm.display
