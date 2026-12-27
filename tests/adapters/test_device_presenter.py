import asyncio

from ble_diag_console.adapters.presenters.device_presenter import (
    DevicePresenter,
    describe,
    describe_advertisement,
    list_hint,
    security_text,
    status_text,
)
from ble_diag_console.application.devices import DeviceEntry, DeviceManager
from ble_diag_console.application.ports import DiscoveredDevice
from ble_diag_console.domain.session import SessionState
from ble_diag_console.infrastructure.resources import bundled_profile_repository


def connected(*, secure=True):
    return SessionState().user_connect().connect_done(secure=secure)


def test_status_text_follows_the_session():
    assert status_text(None) == "未接続"
    assert status_text(connected()) == "接続中"
    lost = connected().link_lost()
    assert status_text(lost) == "再接続中（1/3）"
    assert status_text(lost.reconnect_failed()) == "再接続中（2/3）"
    for _ in range(3):
        lost = lost.reconnect_failed()
    assert status_text(lost) == "再接続できませんでした"


def test_security_text_only_while_connected():
    assert security_text(connected(secure=True)) == "🔒 暗号化: 確立"
    assert "読み取りのみ" in security_text(connected(secure=False))
    assert security_text(connected().link_lost()) == ""


class StubSession:
    def __init__(self, state):
        self.state = state


def test_describe_labels_by_name_falling_back_to_address():
    named = describe(DeviceEntry(DiscoveredDevice("AA", "XIAO-BLE-1234", -55)))
    unnamed = describe(DeviceEntry(DiscoveredDevice("CC:DD")))
    assert (named.label, named.rssi) == ("XIAO-BLE-1234", "-55 dBm")
    assert (unnamed.label, unnamed.rssi) == ("CC:DD", "")
    assert not named.has_session


def test_describe_marks_reconnecting_and_lost_rows():
    state = connected().link_lost()
    row = describe(DeviceEntry(DiscoveredDevice("AA"), StubSession(state)))
    assert row.reconnecting and row.has_session and not row.connected
    for _ in range(3):
        state = state.reconnect_failed()
    assert describe(DeviceEntry(DiscoveredDevice("AA"), StubSession(state))).lost


class FakeScanner:
    async def start(self, on_advertisement):
        self.callback = on_advertisement

    async def stop(self):
        pass


class FakeTransport:
    async def connect(self, address, *, on_disconnect=None):
        pass

    async def disconnect(self):
        pass

    async def read(self, uuid):
        return b"\x01"


def test_presenter_reports_row_changes():
    profile = bundled_profile_repository().get("xiao-esp32c3")
    scanner = FakeScanner()

    async def during_round(_timeout):
        scanner.callback(DiscoveredDevice("AA", "XIAO-A", -50))

    manager = DeviceManager(scanner, FakeTransport, profile, sleep=during_round)
    presenter = DevicePresenter(manager)
    rows = []
    presenter.subscribe(rows.append)

    async def scenario():
        await presenter.scan()
        await presenter.connect("AA")
        await presenter.disconnect("AA")

    asyncio.run(scenario())
    assert [r.status for r in rows] == ["接続処理中", "接続中", "未接続"]


# ---- advertisement detail and list hint (REQ-SCN-004, REQ-SCN-005) ----


def test_advertisement_shows_what_was_advertised():
    adv = describe_advertisement(
        DiscoveredDevice(
            "AA:BB",
            "XIAO-A",
            -61,
            connectable=True,
            tx_power=4,
            service_uuids=("0000180f-0000-1000-8000-00805f9b34fb",),
            manufacturer_data=((0x02E5, b"\x01\x00\x09\x00\x00"),),
            service_data=(("0000180f-0000-1000-8000-00805f9b34fb", b"\x64"),),
        ),
        (-70, -61),
    )
    assert (adv.rssi, adv.connectable, adv.tx_power) == ("-61 dBm", "可", "4 dBm")
    assert adv.manufacturer_data == ("0x02E5: 01 00 09 00 00",)
    assert adv.service_data == ("0000180f-0000-1000-8000-00805f9b34fb: 64",)
    assert adv.rssi_history == (-70, -61)
    assert adv.address_note == ""


def test_advertisement_marks_missing_fields():
    adv = describe_advertisement(DiscoveredDevice("AA:BB"))
    assert (adv.rssi, adv.tx_power, adv.connectable) == ("—", "—", "不明")
    assert adv.service_uuids == () and adv.manufacturer_data == ()
    assert adv.firmware.startswith("—")  # REQ-SCN-007 waits for the format


def test_advertisement_explains_a_macos_uuid_address():
    adv = describe_advertisement(DiscoveredDevice("5F3C2B1A-0000-4000-8000-00805F9B34FB"))
    assert "macOS" in adv.address_note


def test_list_hint():
    assert list_hint(scanning=False, scanned=False, count=0).startswith("スキャンすると")
    assert list_hint(scanning=True, scanned=True, count=2) == "スキャン中…"
    assert "電源と距離" in list_hint(scanning=False, scanned=True, count=0)
    assert list_hint(scanning=False, scanned=True, count=1) == ""
