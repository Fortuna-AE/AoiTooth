"""The OTA tab from the transfer to the version check after the reboot (REQ-OTA)."""

import asyncio

import pytest

from ble_diag_console.adapters.presenters.screen_presenter import Tab

from .conftest import A, Device

pytestmark = pytest.mark.gui


class OtaDevice(Device):
    """Takes an image; once it has every byte, reports ``result`` on ota_status.
    On SUCCESS it drops the link, boots ``boots`` and advertises again."""

    result = 2  # SUCCESS; 3 is a rejected image
    boots = b"1.3.0"

    async def connect(self, address, *, on_disconnect=None) -> None:
        await super().connect(address, on_disconnect=on_disconnect)
        self.subscribed = {}
        self.size = self.got = 0

    async def write(self, uuid, data, *, response=True) -> None:
        await super().write(uuid, data, response=response)
        await asyncio.sleep(0.002)
        if uuid == self.uuid["ota_control"] and data[0] == 1:
            self.size, self.got = int.from_bytes(data[1:5], "little"), 0
        if uuid == self.uuid["ota_data"]:
            self.got += len(data)
            if self.got == self.size:
                asyncio.get_running_loop().call_later(0.05, self.finish)

    def finish(self) -> None:
        callback = self.subscribed.get(self.uuid["ota_status"])
        if callback:
            callback(bytes([self.result]) + self.size.to_bytes(4, "little"))
        if self.result == 2:
            self.dropped()
            self.values[self.uuid["firmware_version"]] = self.boots
            asyncio.get_running_loop().call_later(0.2, lambda: self.gui.advertise(A))


def esp_image(version: bytes) -> bytes:
    head = bytearray(0x60)
    head[0x20:0x24] = (0xABCD5432).to_bytes(4, "little")
    head[0x30 : 0x30 + len(version)] = version
    return bytes(head) + b"\xff" * 4000


async def ready(g):
    """Connected, on the OTA tab, with a 1.3.0 image chosen."""
    view = await g.connect()
    view.open_tab(Tab.OTA)
    await g.settle(2)
    ota = view.ota_view
    assert not ota.start_button.isEnabled()  # no file yet
    image = g.tmp / "fw.bin"
    image.write_bytes(esp_image(b"1.3.0"))
    ota.ask_open_path = lambda: image
    ota.browse()
    await g.settle(2)
    return view, ota


def test_ota_through_the_reboot_to_the_version_check(make_gui):
    gui = make_gui(device=OtaDevice)

    async def scenario(g):
        w = g.w
        view, ota = await ready(g)
        assert ota.versions.text() == "現在の firmware: 1.2.3　→　ファイル: 1.3.0"
        assert ota.start_button.isEnabled() and not ota.cancel_button.isEnabled()
        row_button = w.list_panel._rows["AA:AA"][1]._button

        task = asyncio.ensure_future(ota.start())
        await asyncio.sleep(0.01)
        assert ota.cancel_button.isEnabled() and not ota.start_button.isEnabled()
        # REQ-OTA-010, REQ-DIA-036: no disconnecting, no touching ota_status.
        assert not row_button.isEnabled() and not w.device_header.button.isEnabled()
        assert not view.table.row("ota_status").notify_button.isEnabled()

        saw_reboot, rebooting = False, ("<b>再起動待ち</b>", "<b>再接続中</b>")
        for _ in range(200):
            await asyncio.sleep(0.01)
            if not saw_reboot and ota.state_label.text() in rebooting:
                saw_reboot = True
                assert not ota.cancel_button.isEnabled() and not ota.start_button.isEnabled()
                assert "再起動を待機中" in w.list_panel._rows["AA:AA"][1]._meta.text()
            if task.done():
                break
        await g.settle(10)
        assert saw_reboot
        assert [m.text() for m in ota.step_marks] == ["✓"] * 5
        assert ota.message.text() == "新しい firmware 1.3.0 で起動しました"
        assert w.status_message() == ota.message.text()
        assert view.tabs.currentIndex() == 1 and ota.bound  # REQ-OTA-006
        assert view.bound and g.c.device_presenter.device("AA:AA").connected
        assert row_button.isEnabled() and w.device_header.button.isEnabled()
        assert view.table.row("ota_status").notify_button.isEnabled()

        log = "\n".join(e.text for e in g.c.devices.log.entries("AA:AA"))
        assert "再起動を待機（最大 30 秒）" in log and "ota_status を購読（OTA" in log
        assert "→ 新しい firmware 1.3.0 で起動しました" in log
        md = g.c.report_presenter.report_md("AA:AA", "")
        assert "- [OK] バージョン確認: 1.2.3 → 1.3.0（ファイルと一致）" in md

    gui.run(scenario)


def test_cancel_keeps_the_link(make_gui):
    gui = make_gui(device=OtaDevice)

    async def scenario(g):
        _view, ota = await ready(g)
        task = asyncio.ensure_future(ota.start())
        await asyncio.sleep(0.01)
        ota.cancel_button.click()
        await task
        await g.settle(5)
        assert ota.message.text().startswith("キャンセルしました")
        assert g.c.device_presenter.device("AA:AA").connected
        assert g.w.list_panel._rows["AA:AA"][1]._button.isEnabled()
        assert g.dev.writes[-1] == (g.dev.uuid["ota_control"], b"\x02")  # ABORT

    gui.run(scenario)


def test_a_rejected_image_stops_at_the_device_check(make_gui):
    gui = make_gui(device=OtaDevice)

    async def scenario(g):
        _view, ota = await ready(g)
        g.dev.result = 3
        await ota.start()
        await g.settle(5)
        assert "デバイス側の検証に失敗" in ota.message.text()
        assert [m.text() for m in ota.step_marks][:2] == ["✓", "✗"]

    gui.run(scenario)
