import asyncio

from ble_diag_console.adapters.presenters.device_presenter import (
    DevicePresenter,
    describe,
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
    async def scan(self, timeout=10.0):
        return [DiscoveredDevice("AA", "XIAO-A", -50)]


class FakeTransport:
    async def connect(self, address, *, on_disconnect=None):
        pass

    async def disconnect(self):
        pass

    async def read(self, uuid):
        return b"\x01"


def test_presenter_reports_row_changes():
    profile = bundled_profile_repository().get("xiao-esp32c3")
    presenter = DevicePresenter(DeviceManager(FakeScanner(), FakeTransport, profile))
    rows = []
    presenter.subscribe(rows.append)

    async def scenario():
        await presenter.scan()
        await presenter.connect("AA")
        await presenter.disconnect("AA")

    asyncio.run(scenario())
    assert [r.status for r in rows] == ["接続処理中", "接続中", "未接続"]
