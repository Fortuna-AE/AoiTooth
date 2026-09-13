import asyncio

import pytest

from ble_diag_console.adapters.presenters.settings_presenter import SettingsPresenter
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
        if uuid not in self._values:
            raise ConnectionError("simulated read failure")
        return self._values[uuid]

    async def write(self, uuid, data, *, response=True):
        self.writes.append((uuid, bytes(data), response))


def make_presenter(profile, values_by_name: dict[str, bytes]):
    values_by_uuid = {
        profile.characteristic(name).uuid: raw for name, raw in values_by_name.items()
    }
    transport = FakeTransport(values_by_uuid)
    session = SettingsSession(transport, profile)
    return SettingsPresenter(session, profile), transport


def test_field_names_is_writable_settings_only(profile):
    presenter, _ = make_presenter(profile, {})

    # every settings-service characteristic (read+write, or write-only with a
    # const like factory_reset) — but not ota_control/ota_data, which are
    # write-only with no const and shouldn't be exposed as free-text fields.
    assert set(presenter.field_names) == {
        "device_label",
        "power_save_mode",
        "temperature_threshold",
        "connection_priority",
        "rssi_notify_interval",
        "current_time",
        "factory_reset",
    }


def test_load_current_values_decodes_enum_as_plain_label(profile):
    presenter, _ = make_presenter(
        profile,
        {
            "device_label": b"XIAO-01",
            "power_save_mode": b"\x01",
            "temperature_threshold": b"\x06\x09",
            "connection_priority": b"\x00",
            "rssi_notify_interval": b"\x00",
            "current_time": b"\x00\x00\x00\x00",
        },
    )

    values = asyncio.run(presenter.load_current_values())

    assert values["power_save_mode"].current_display == "enabled"
    assert values["power_save_mode"].enum_labels == ("disabled", "enabled")
    assert not values["power_save_mode"].is_action


def test_load_current_values_marks_write_only_const_as_action(profile):
    presenter, _ = make_presenter(profile, {})

    values = asyncio.run(presenter.load_current_values())

    assert values["factory_reset"].is_action
    assert values["factory_reset"].current_display is None


def test_load_current_values_surfaces_read_failure_as_message(profile):
    presenter, _ = make_presenter(profile, {"device_label": b"XIAO-01"})  # everything else fails

    values = asyncio.run(presenter.load_current_values())

    assert values["device_label"].current_display == "XIAO-01"
    assert "simulated read failure" in values["power_save_mode"].current_display


def test_edit_value_round_trips_through_parse_input_for_a_scaled_field(profile):
    # Regression: current_display carries a unit ("23.10 degC"), which would
    # break float() if a line edit were pre-filled with it and Applied unchanged.
    presenter, _ = make_presenter(profile, {"temperature_threshold": b"\x06\x09"})

    values = asyncio.run(presenter.load_current_values())
    vm = values["temperature_threshold"]

    assert vm.current_display == "23.10 degC"
    assert presenter.parse_input("temperature_threshold", vm.edit_value) == pytest.approx(23.10)


def test_all_settings_fields_require_encryption(profile):
    presenter, _ = make_presenter(profile, {})

    values = asyncio.run(presenter.load_current_values())

    assert all(vm.requires_encryption for vm in values.values())


def test_write_encodes_before_delegating_to_the_session(profile):
    presenter, transport = make_presenter(profile, {})

    asyncio.run(presenter.write("power_save_mode", "enabled"))

    uuid = profile.characteristic("power_save_mode").uuid
    assert transport.writes == [(uuid, b"\x01", True)]


def test_reload_field_reflects_a_value_changed_by_write(profile):
    """Regression: the GUI must show the new value after a successful write,
    not the one seen at bind time — reload_field is how it gets that."""

    class WritableTransport(FakeTransport):
        async def write(self, uuid, data, *, response=True):
            await super().write(uuid, data, response=response)
            self._values[uuid] = bytes(data)

    transport = WritableTransport({profile.characteristic("power_save_mode").uuid: b"\x00"})
    presenter = SettingsPresenter(SettingsSession(transport, profile), profile)

    before = asyncio.run(presenter.reload_field("power_save_mode"))
    asyncio.run(presenter.write("power_save_mode", "enabled"))
    after = asyncio.run(presenter.reload_field("power_save_mode"))

    assert before.current_display == "disabled"
    assert after.current_display == "enabled"


def test_write_none_writes_an_actions_fixed_const(profile):
    presenter, transport = make_presenter(profile, {})

    asyncio.run(presenter.write("factory_reset", None))

    uuid = profile.characteristic("factory_reset").uuid
    assert transport.writes == [(uuid, b"\xad\xde", True)]


class TestParseInput:
    def test_enum_field_returns_the_label_unchanged(self, profile):
        presenter, _ = make_presenter(profile, {})
        assert presenter.parse_input("power_save_mode", "enabled") == "enabled"

    def test_scaled_int_field_parses_as_float(self, profile):
        presenter, _ = make_presenter(profile, {})
        assert presenter.parse_input("temperature_threshold", "25.0") == 25.0

    def test_plain_int_field_parses_as_int(self, profile):
        presenter, _ = make_presenter(profile, {})
        assert presenter.parse_input("current_time", "1700000000") == 1700000000

    def test_string_field_returns_text_unchanged(self, profile):
        presenter, _ = make_presenter(profile, {})
        assert presenter.parse_input("device_label", "XIAO-01") == "XIAO-01"
