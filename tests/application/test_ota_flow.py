"""The OTA procedure (REQ-OTA-005〜010, REQ-DIA-034): transfer, the device's check,
reboot, reconnect and the version check, with the connection session following."""

import asyncio

import pytest

from ble_diag_console.application.connection import ConnectionSession
from ble_diag_console.application.notify_hub import NotifyHub
from ble_diag_console.application.ota import FlowState, OtaFlow, StepState
from ble_diag_console.domain.errors import InvalidTransitionError
from ble_diag_console.domain.session import OtaPhase, Phase
from ble_diag_console.infrastructure.resources import bundled_profile_repository

SUCCESS, ERROR = 2, 3


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


def esp_image(version: bytes) -> bytes:
    head = bytearray(0x60)
    head[0x20:0x24] = (0xABCD5432).to_bytes(4, "little")
    head[0x30 : 0x30 + len(version)] = version
    return bytes(head) + b"\xff" * 100


class Device:
    """A device that takes an image, answers on ota_status and reboots on SUCCESS."""

    def __init__(self, profile, *, result=SUCCESS, boots=b"1.3.0", drop_after=None):
        self.uuid = {c.name: c.uuid for c in profile.characteristics()}
        self.version = b"1.2.0"
        self.result, self.boots, self.drop_after = result, boots, drop_after
        self.subs, self.writes = {}, []
        self.on_disconnect = None
        self.connects = 0
        self.fail_connect = False

    async def connect(self, address, *, on_disconnect=None):
        if self.fail_connect and self.connects:
            raise ConnectionError("not found")
        self.connects += 1
        self.on_disconnect, self.subs = on_disconnect, {}

    async def disconnect(self):
        pass

    async def read(self, uuid):
        return self.version if uuid == self.uuid["firmware_version"] else b"\x01"

    async def write(self, uuid, data, *, response=True):
        self.writes.append((uuid, bytes(data)))
        await asyncio.sleep(0)
        data_writes = [w for w in self.writes if w[0] == self.uuid["ota_data"]]
        if uuid == self.uuid["ota_data"] and self.drop_after == len(data_writes):
            self.on_disconnect()
            raise ConnectionError("link lost")
        if uuid == self.uuid["ota_data"] and sum(len(d) for _, d in data_writes) == self.size:
            asyncio.get_running_loop().call_later(0.01, self.finish)
        if uuid == self.uuid["ota_control"] and data[0] == 1:
            self.size = int.from_bytes(data[1:5], "little")

    def finish(self):
        status = self.subs.get(self.uuid["ota_status"])
        if status is not None:
            status(bytes([self.result]) + self.size.to_bytes(4, "little"))
        if self.result == SUCCESS:
            self.on_disconnect()  # the reboot
            if self.boots is not None:
                self.version = self.boots

    async def subscribe(self, uuid, callback):
        self.subs[uuid] = callback

    async def unsubscribe(self, uuid):
        self.subs.pop(uuid, None)


def setup(profile, *, found=True, **device):
    dev = Device(profile, **device)
    hub = NotifyHub(dev)
    session = ConnectionSession(hub, profile, "AA")
    lines = []

    async def wait(_timeout):
        await asyncio.sleep(0.02)
        return found

    flow = OtaFlow(
        session,
        hub.view(),
        profile,
        wait_advertisement=wait,
        log=lambda level, text: lines.append((level.name, text)),
        chunk_size=64,
        status_timeout=1.0,
    )
    return dev, hub, session, flow, lines


def run(session, flow, image, **kwargs):
    async def scenario():
        await session.connect()
        record = await flow.run(image, name="fw.bin", **kwargs)
        await asyncio.sleep(0.02)  # let the reboot's disconnect callback land
        return record

    return asyncio.run(scenario())


def marks(record):
    return [s.state for s in record.steps]


def test_success_reboots_reconnects_and_checks_the_version(profile):
    dev, hub, session, flow, lines = setup(profile)

    record = run(session, flow, esp_image(b"1.3.0"))

    assert record.state is FlowState.VERIFIED
    assert marks(record) == [StepState.OK] * 5
    assert (record.before, record.expected, record.after) == ("1.2.0", "1.3.0", "1.3.0")
    assert record.message == "新しい firmware 1.3.0 で起動しました"
    assert dev.connects == 2  # the first connection and the one after the reboot
    assert session.state.phase is Phase.CONNECTED and session.state.ota is OtaPhase.NONE
    assert not hub.subscribed(dev.uuid["ota_status"])  # REQ-DIA-034
    assert ("INFO", "再起動を待機（最大 30 秒）。アドバタイズを探します") in lines


def test_the_old_version_after_the_reboot_may_be_a_rollback(profile):  # REQ-OTA-007
    _, _, session, flow, _ = setup(profile, boots=None)

    record = run(session, flow, esp_image(b"1.3.0"))

    assert record.state is FlowState.MISMATCH
    assert record.steps[4].state is StepState.NG
    assert "ロールバックした可能性" in record.message


def test_a_rejected_image_is_a_failure_without_reboot(profile):
    _, _, session, flow, _ = setup(profile, result=ERROR)

    record = run(session, flow, esp_image(b"1.3.0"))

    assert record.state is FlowState.ERROR
    assert marks(record) == [StepState.OK, StepState.NG, StepState.NG, StepState.NG, StepState.NG]
    assert record.steps[2].note == "未実施"
    assert session.state.phase is Phase.CONNECTED and not session.state.ota_active


def test_cancel_sends_abort_and_keeps_the_link(profile):
    dev, _, session, flow, _ = setup(profile)
    calls = iter([False, True])

    record = run(session, flow, esp_image(b"1.3.0"), is_cancelled=lambda: next(calls, True))

    assert record.state is FlowState.ERROR
    assert record.steps[0].note == "キャンセル"
    assert dev.writes[-1] == (dev.uuid["ota_control"], b"\x02")
    assert session.state.phase is Phase.CONNECTED and not session.state.ota_active


def test_a_drop_during_the_transfer_fails_and_reconnects(profile):  # REQ-OTA-009
    _, _, session, flow, _ = setup(profile, drop_after=2)

    async def scenario():
        await session.connect()
        record = await flow.run(esp_image(b"1.3.0"))
        await asyncio.sleep(0.01)
        return record, session.state

    record, state = asyncio.run(scenario())

    assert record.state is FlowState.ERROR
    assert "接続が切れました" in record.message
    assert state.phase in (Phase.RECONNECTING, Phase.CONNECTED)
    assert not state.ota_active


def test_a_device_that_does_not_come_back_is_lost(profile):  # REQ-OTA-008
    _, _, session, flow, lines = setup(profile, found=False)

    record = run(session, flow, esp_image(b"1.3.0"))

    assert record.state is FlowState.LOST
    assert record.steps[2].note == "アドバタイズが見つからない"
    assert "シリアルログ" in record.message
    assert session.state.phase is Phase.LOST and not session.state.ota_active


def test_a_failed_reconnect_after_the_reboot_is_lost(profile):
    dev, _, session, flow, _ = setup(profile)
    dev.fail_connect = True

    record = run(session, flow, esp_image(b"1.3.0"))

    assert record.state is FlowState.LOST
    assert record.steps[3].state is StepState.NG
    assert session.state.phase is Phase.LOST


def test_an_unknown_image_version_checks_for_a_change(profile):
    _, _, session, flow, _ = setup(profile)

    record = run(session, flow, b"\x00" * 300)

    assert record.expected is None
    assert record.state is FlowState.VERIFIED
    assert "変化のみ確認" in record.steps[4].note


def test_a_subscription_the_table_holds_survives_the_ota(profile):  # REQ-DIA-034
    dev, hub, session, flow, _ = setup(profile, result=ERROR)
    table = hub.view()
    heard = []

    async def scenario():
        await session.connect()
        await table.subscribe(dev.uuid["ota_status"], heard.append)
        record = await flow.run(esp_image(b"1.3.0"))
        return record

    asyncio.run(scenario())

    assert hub.subscribed(dev.uuid["ota_status"])
    assert heard  # the table heard the status too, through the same subscription


def test_ota_needs_write_access(profile):
    _, _, session, flow, _ = setup(profile)

    with pytest.raises(InvalidTransitionError):
        asyncio.run(flow.run(esp_image(b"1.3.0")))  # not connected
