import asyncio

import pytest

from ble_diag_console.adapters.presenters.diagnostics_presenter import DiagnosticsPresenter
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
        if uuid not in self._values:
            raise ConnectionError("simulated read failure")
        return self._values[uuid]

    async def subscribe(self, uuid, callback):
        self.subscriptions[uuid] = callback

    async def unsubscribe(self, uuid):
        self.unsubscribed.append(uuid)
        self.subscriptions.pop(uuid, None)


def make_presenter(profile, values_by_name: dict[str, bytes]):
    values_by_uuid = {
        profile.characteristic(name).uuid: raw for name, raw in values_by_name.items()
    }
    transport = FakeTransport(values_by_uuid)
    session = DiagnosticsSession(transport, profile)
    return DiagnosticsPresenter(session, profile), transport


def test_field_names_is_read_only_telemetry_regardless_of_service(profile):
    presenter, _ = make_presenter(profile, {})

    # 8 diagnostics characteristics + ota_status (read+notify, no write) +
    # security_probe (read-only, no write) — but not any settings characteristic
    # (all read+write) or ota_control/ota_data (write-only).
    assert set(presenter.field_names) == {
        "security_probe",
        "temperature",
        "reset_reason",
        "uptime",
        "free_heap",
        "firmware_version",
        "chip_revision",
        "boot_count",
        "rssi",
        "ota_status",
    }


def test_load_all_decodes_every_field(profile):
    presenter, _ = make_presenter(
        profile,
        {
            "temperature": b"\x2c\x09",
            "reset_reason": b"\x01",
            "uptime": b"\x00\x00\x00\x00",
            "free_heap": b"\x00\x00\x00\x00",
            "firmware_version": b"1.0.0",
            "chip_revision": b"\x04\x00",
            "boot_count": b"\x01\x00\x00\x00",
            "rssi": b"\xd3",
            "ota_status": b"\x00\x00\x00\x00\x00",
        },
    )

    values = asyncio.run(presenter.load_all())

    assert values["temperature"].display == "23.48 degC"
    assert values["temperature"].service == "diagnostics"
    assert not values["temperature"].is_error
    assert values["ota_status"].service == "ota"


def test_load_all_surfaces_read_failure_as_error_field(profile):
    presenter, _ = make_presenter(profile, {"temperature": b"\x2c\x09"})  # every other read fails

    values = asyncio.run(presenter.load_all())

    assert not values["temperature"].is_error
    assert values["uptime"].is_error
    assert "simulated read failure" in values["uptime"].display


def test_live_updates_route_decoded_values_by_name(profile):
    presenter, transport = make_presenter(profile, {})
    received: list[tuple[str, str]] = []

    asyncio.run(presenter.start_live_updates(lambda name, vm: received.append((name, vm.display))))

    temp_uuid = profile.characteristic("temperature").uuid
    transport.subscriptions[temp_uuid](b"\x2c\x09")

    assert received == [("temperature", "23.48 degC")]


def test_stop_live_updates_unsubscribes_every_notifiable_field(profile):
    presenter, transport = make_presenter(profile, {})
    # security_probe is in field_names (read-only) but has no notify property,
    # so it's never subscribed/unsubscribed — only genuinely notifiable fields are.
    expected_uuids = {
        profile.characteristic(name).uuid
        for name in presenter.field_names
        if profile.characteristic(name).notifiable
    }

    asyncio.run(presenter.start_live_updates(lambda name, vm: None))
    asyncio.run(presenter.stop_live_updates())

    assert set(transport.unsubscribed) == expected_uuids
