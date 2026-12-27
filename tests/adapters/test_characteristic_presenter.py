"""Characteristic table presenter: row texts (REQ-DIA-011〜014, 035), Read / Notify
(REQ-DIA-030, 031) and writing (REQ-WRT)."""

import asyncio
from datetime import datetime

import pytest

from ble_diag_console.adapters.codec import Codec
from ble_diag_console.adapters.presenters.characteristic_presenter import (
    CharacteristicPresenter,
    InputKind,
    WriteKind,
    parse_hex,
)
from ble_diag_console.application.characteristics import CharacteristicSession
from ble_diag_console.application.ports import DiscoveredCharacteristic, DiscoveredService
from ble_diag_console.domain.errors import AttError
from ble_diag_console.infrastructure.resources import bundled_profile_repository

EXTRA_CHAR = "e1a3c0d2-5b7f-4c11-9e2a-3f6d8b0c4a17"
EXTRA_SERVICE = "f0e1d2c3-b4a5-4697-8877-665544332211"
EXTRA_SERVICE_CHAR = "0a1b2c3d-4e5f-4061-8293-a4b5c6d7e8f9"
NOW = datetime(2026, 12, 27, 10, 20, 30)


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class MemoryPreferences:
    def __init__(self):
        self.values = {}

    def get(self, profile, key):
        return self.values.get((profile, key))

    def set(self, profile, key, on):
        self.values[(profile, key)] = on


class FakeDevice:
    """A transport whose characteristic values live in a dict keyed by UUID."""

    def __init__(self, profile):
        uuid = {c.name: c.uuid for c in profile.characteristics()}
        self.uuid = uuid
        self.values = {
            uuid["temperature"]: (2512).to_bytes(2, "little", signed=True),
            uuid["reset_reason"]: b"\x01",
            uuid["uptime"]: (90).to_bytes(4, "little"),
            uuid["free_heap"]: (200_000).to_bytes(4, "little"),
            uuid["firmware_version"]: b"1.2.3",
            uuid["chip_revision"]: b"\x03\x00",
            uuid["boot_count"]: b"\x07\x00\x00\x00",
            uuid["rssi"]: (-60).to_bytes(1, "little", signed=True),
            uuid["security_probe"]: b"\x01",
            uuid["device_label"]: b"lab",
            uuid["power_save_mode"]: b"\x00",
            uuid["temperature_threshold"]: (3000).to_bytes(2, "little", signed=True),
            uuid["connection_priority"]: b"\x00",
            uuid["rssi_notify_interval"]: b"\x00",
            uuid["current_time"]: b"\x00\x00\x00\x00",
            uuid["ota_status"]: b"\x00\x00\x00\x00\x00",
            EXTRA_CHAR: b"\x01\x02\x03\x04",
            EXTRA_SERVICE_CHAR: b"\x01\x00\x7f\x3c\x00\x00",
        }
        self.services = [
            DiscoveredService(
                s.uuid,
                tuple(
                    DiscoveredCharacteristic(c.uuid, frozenset(p.value for p in c.properties))
                    for c in s.characteristics
                )
                + (
                    (DiscoveredCharacteristic(EXTRA_CHAR, frozenset({"read", "notify"})),)
                    if s.name == "diagnostics"
                    else ()
                ),
            )
            for s in profile.services
        ] + [
            DiscoveredService(
                EXTRA_SERVICE,
                (DiscoveredCharacteristic(EXTRA_SERVICE_CHAR, frozenset({"read", "write"})),),
            )
        ]
        self.subscribed = {}
        self.writes = []
        self.reads = []
        self.write_error = None

    async def discover(self):
        return self.services

    async def read(self, uuid):
        self.reads.append(uuid)
        return self.values[uuid]

    async def write(self, uuid, data, *, response=True):
        if self.write_error is not None:
            raise self.write_error
        self.writes.append((uuid, bytes(data)))
        self.values[uuid] = bytes(data)

    async def subscribe(self, uuid, callback):
        self.subscribed[uuid] = callback

    async def unsubscribe(self, uuid):
        self.subscribed.pop(uuid, None)

    def notify(self, name, data):
        self.values[self.uuid[name]] = data
        self.subscribed[self.uuid[name]](data)


def make(profile, *, writable=True, preferences=None):
    device = FakeDevice(profile)
    session = CharacteristicSession(device, profile, preferences or MemoryPreferences())
    presenter = CharacteristicPresenter(
        session,
        Codec(profile),
        can_write=lambda: writable,
        security=lambda: "🔒 暗号化: 確立",
        clock=lambda: NOW,
    )
    updates = []
    sections = asyncio.run(presenter.load(updates.append))
    return presenter, device, sections, updates


def run(coro):
    return asyncio.run(coro)


# ---- the table and its row texts ----


def test_sections_carry_service_uuid_and_undeclared_titles(profile):
    _, _, sections, _ = make(profile)

    assert sections[0].title == "diagnostics"
    assert sections[0].uuid == "b4729bf7-3ada-4b0b-9181-b980131e6466"
    assert sections[-1].title == "プロファイルに未定義の service"
    assert not sections[-1].known
    extra = sections[0].rows[-1]
    assert extra.title == "プロファイルに未定義"
    assert extra.type_text == "型不明（生の値のみ）"
    assert extra.value == "01 02 03 04"
    assert extra.raw == "4 B"


def test_row_heading_lists_properties_with_encryption_and_type(profile):
    presenter, *_ = make(profile)

    assert presenter.row("temperature").properties == "Read, Notify"
    assert presenter.row("temperature").type_text == "int16, scale 0.01"
    assert presenter.row("security_probe").properties == "Read（暗号化必須）"
    assert presenter.row("device_label").properties == "Read, Write（暗号化必須）"
    assert presenter.row("device_label").type_text == "utf8, max 16 B"
    assert presenter.row("power_save_mode").type_text == "uint8, enum"
    assert presenter.row("factory_reset").type_text == "uint16, const 0xDEAD"
    assert presenter.row("ota_status").type_text == "struct { uint8 state, uint32 bytes_written }"


def test_value_raw_and_last_update_are_shown(profile):
    presenter, *_ = make(profile)

    row = presenter.row("temperature")
    assert row.value == "25.12 degC"
    assert row.raw == "D0 09"
    assert row.updated == "Read 10:20:30"


def test_rows_with_notify_off_say_so(profile):
    presenter, *_ = make(profile)

    assert presenter.row("uptime").updated == "Read 10:20:30（Notify 停止中）"
    assert not presenter.row("uptime").notify_on
    assert presenter.row("device_label").updated == "Read 10:20:30"


def test_security_probe_shows_the_encryption_state(profile):
    presenter, *_ = make(profile)

    assert presenter.row("security_probe").value == "🔒 暗号化: 確立"


def test_notify_starts_for_charted_items_and_marks_only_real_changes(profile):
    presenter, device, _, updates = make(profile)

    assert set(device.subscribed) == {device.uuid[n] for n in ("temperature", "free_heap", "rssi")}
    device.notify("temperature", (2600).to_bytes(2, "little", signed=True))
    device.notify("temperature", (2600).to_bytes(2, "little", signed=True))

    assert [u.changed for u in updates] == [True, False]
    assert updates[0].value == "26.00 degC"
    assert updates[0].updated == "Notify 10:20:30"
    assert updates[0].notify_on


def test_read_button_reads_again(profile):
    presenter, device, *_ = make(profile)
    device.values[device.uuid["boot_count"]] = b"\x08\x00\x00\x00"

    row = run(presenter.read("boot_count"))

    assert row.value == "8"
    assert row.changed


def test_notify_toggle_subscribes_and_is_remembered(profile):
    preferences = MemoryPreferences()
    presenter, device, *_ = make(profile, preferences=preferences)

    on = run(presenter.set_notify("uptime", True))
    off = run(presenter.set_notify("temperature", False))

    assert on.notify_on and device.uuid["uptime"] in device.subscribed
    assert not off.notify_on and device.uuid["temperature"] not in device.subscribed
    assert preferences.values == {
        ("xiao-esp32c3", "uptime"): True,
        ("xiao-esp32c3", "temperature"): False,
    }
    _, again, *_ = make(profile, preferences=preferences)
    assert again.uuid["uptime"] in again.subscribed
    assert again.uuid["temperature"] not in again.subscribed


# ---- writing ----


def test_write_kinds_and_inputs_follow_the_type(profile):
    presenter, *_ = make(profile)

    assert presenter.row("temperature").write is WriteKind.NONE
    assert presenter.row("power_save_mode").input is InputKind.CHOICE
    assert presenter.row("power_save_mode").choices == ("disabled", "enabled")
    assert presenter.row("temperature_threshold").input is InputKind.DECIMAL
    assert presenter.row("current_time").input is InputKind.INTEGER
    assert presenter.row("device_label").input is InputKind.TEXT
    assert presenter.row("device_label").max_bytes == 16
    assert presenter.row("factory_reset").write is WriteKind.RESET
    assert presenter.row(EXTRA_SERVICE_CHAR).write is WriteKind.HEX_ONLY


def test_value_write_encodes_then_reads_back(profile):
    presenter, device, *_ = make(profile)

    row = run(presenter.write_value("temperature_threshold", "31.5"))

    assert device.writes == [(device.uuid["temperature_threshold"], (3150).to_bytes(2, "little"))]
    assert row.value == "31.50 degC"
    assert row.updated == "Write → Read 10:20:30"
    assert row.message == "書き込みました" and row.message_ok


@pytest.mark.parametrize(
    ("key", "text", "message"),
    [
        ("current_time", "", "値を入力してください"),
        ("current_time", "abc", "整数で入力してください"),
        ("current_time", "-1", "0〜4294967295 の範囲で入力してください"),
        ("temperature_threshold", "400", "-327.68〜327.67 の範囲で入力してください"),
        ("device_label", "x" * 17, "16 バイト以内で入力してください（UTF-8 で 17 バイト）"),
        ("power_save_mode", "maybe", "選択肢から選んでください"),
    ],
)
def test_value_input_that_does_not_fit_is_not_sent(profile, key, text, message):
    presenter, device, *_ = make(profile)

    row = run(presenter.write_value(key, text))

    assert device.writes == []
    assert row.message == message and not row.message_ok


def test_hex_write_sends_bytes_as_is_even_with_a_wrong_length(profile):
    presenter, device, *_ = make(profile)

    run(presenter.write_hex("power_save_mode", "0x01, 02:03"))

    assert device.writes == [(device.uuid["power_save_mode"], b"\x01\x02\x03")]


def test_hex_input_shows_the_current_value_and_the_type_size(profile):
    presenter, *_ = make(profile)

    row = presenter.row("temperature_threshold")
    assert row.hex_placeholder == "B8 0B"
    assert row.hex_note == (
        "リトルエンディアンのバイト列（型は 2 バイト固定）。型と合わない長さもそのまま送信します"
    )
    assert "1〜16 バイト、UTF-8" in presenter.row("device_label").hex_note


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "バイト列を入力してください"),
        ("zz", "0–9 と A–F 以外の文字が含まれています"),
        ("123", "桁数が奇数です。1 バイトは 2 桁で入力してください"),
        ("00" * 513, "512 バイト以内で入力してください"),
    ],
)
def test_hex_that_cannot_be_read_is_rejected(text, message):
    with pytest.raises(ValueError, match=message):
        parse_hex(text)


def test_att_errors_are_shown_with_code_and_name(profile):
    presenter, device, *_ = make(profile)
    device.write_error = AttError(0x0D)

    row = run(presenter.write_hex("power_save_mode", "01 02"))

    assert row.message == "ATT 0x0D Invalid Attribute Value Length"
    assert not row.message_ok


def test_undeclared_characteristics_take_hex_only(profile):
    presenter, device, *_ = make(profile)

    value = run(presenter.write_value(EXTRA_SERVICE_CHAR, "1"))
    hexed = run(presenter.write_hex(EXTRA_SERVICE_CHAR, "AA BB"))

    assert not value.message_ok
    assert device.writes == [(EXTRA_SERVICE_CHAR, b"\xaa\xbb")]
    assert hexed.value == "AA BB"


def test_factory_reset_asks_only_for_the_resetting_value(profile):
    presenter, device, *_ = make(profile)

    assert presenter.needs_confirmation("factory_reset", "AD DE")
    assert presenter.needs_confirmation("factory_reset", "0xad,0xde")
    assert not presenter.needs_confirmation("factory_reset", "DE AD")
    assert not presenter.needs_confirmation("power_save_mode", "AD DE")

    row = run(presenter.reset("factory_reset"))
    assert device.writes == [(device.uuid["factory_reset"], b"\xad\xde")]
    assert row.message == "初期化を送信しました。デバイスが再起動します"


def test_nothing_is_written_while_read_only(profile):
    presenter, device, *_ = make(profile, writable=False)

    row = run(presenter.write_hex("power_save_mode", "01"))

    assert device.writes == []
    assert row.message == "読み取りのみのため、書き込めません"


def test_writing_one_row_leaves_the_others_alone(profile):
    presenter, *_ = make(profile)
    before = presenter.row("device_label")

    run(presenter.write_value("current_time", "5"))

    assert presenter.row("device_label") == before


def test_stop_unsubscribes_and_keeps_the_values(profile):
    presenter, device, *_ = make(profile)

    run(presenter.stop())

    assert device.subscribed == {}
    assert presenter.row("temperature").value == "25.12 degC"
    assert presenter.row("temperature").updated == "Read 10:20:30（Notify 停止中）"
