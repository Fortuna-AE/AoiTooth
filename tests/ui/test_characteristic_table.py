"""The Characteristic table on the Diagnostics tab (REQ-DIA, REQ-WRT)."""

import asyncio
from dataclasses import replace

import pytest

pytestmark = pytest.mark.gui


def test_tabs_and_rows_after_connecting(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        table = view.table
        assert [view.tabs.tabText(i) for i in range(view.tabs.count())] == ["Diagnostics", "OTA"]
        assert len(table.row_keys) == 19  # 17 declared + 2 undeclared
        # Charted rows start subscribed (REQ-DIA-034), the rest do not.
        assert table.row("temperature").notify_button.isChecked()
        assert not table.row("uptime").notify_button.isChecked()

    gui.run(scenario)


def test_a_write_keeps_what_is_typed_elsewhere(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        table, dev = view.table, g.dev
        label = table.row("device_label").value_edit
        label.setText("typed-label")
        current_time = table.row("current_time")
        current_time.value_edit.setText("5")
        current_time.write_button.click()
        await g.settle()
        assert (dev.uuid["current_time"], (5).to_bytes(4, "little")) in dev.writes
        assert current_time.message.text() == "書き込みました"
        assert label.text() == "typed-label"  # REQ-WRT-001

        current_time.value_edit.setText("-1")
        current_time.write_button.click()
        await g.settle()
        assert "範囲" in current_time.message.text() and len(dev.writes) == 1

    gui.run(scenario)


def test_read_only_disables_writing_but_not_reading(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        table = view.table
        row_vm = g.c.device_presenter.device("AA:AA")
        view.update_state(replace(row_vm, read_only=True))  # REQ-WRT-002
        await g.settle(2)
        assert not table.row("current_time").write_box.isEnabled()
        assert table.row("temperature").read_button.isEnabled()
        view.update_state(row_vm)
        await g.settle(2)
        assert table.row("current_time").write_box.isEnabled()

    gui.run(scenario)


def test_notify_choice_and_input_survive_a_reconnect(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        table = view.table
        label = table.row("device_label").value_edit
        label.setText("typed-label")
        uptime = table.row("uptime")
        uptime.notify_button.click()
        await g.settle()
        assert uptime.notify_button.isChecked()
        assert "background" in uptime.notify_button.styleSheet()

        rows = {key: table.row(key) for key in table.row_keys}
        g.dev.dropped()
        await g.settle(2)
        await g.c.devices.session("AA:AA").wait_reconnect()
        await g.settle(20)
        dev = g.dev
        wanted = {dev.uuid[n] for n in ("temperature", "free_heap", "rssi", "uptime")}
        assert view.bound and set(dev.subscribed) == wanted
        assert table.row("uptime").notify_button.isChecked()
        assert all(table.row(k) is r for k, r in rows.items())
        assert label.text() == "typed-label"

    gui.run(scenario)


def test_factory_reset_asks_before_writing(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        dev, reset = g.dev, view.table.row("factory_reset")
        before = len(dev.writes)
        reset.reset_button.click()
        await g.settle(2)
        assert reset.confirm.isVisible()
        reset.confirm_no.click()
        await g.settle()
        assert len(dev.writes) == before and not reset.confirm.isVisible()

        reset.mode_buttons[1].click()
        reset.hex_edit.setText("AD DE")
        reset.hex_write_button.click()
        await g.settle(2)
        assert reset.confirm.isVisible() and len(dev.writes) == before
        reset.confirm_yes.click()
        await g.settle()
        assert dev.writes[-1] == (dev.uuid["factory_reset"], b"\xad\xde")

        reset.hex_edit.setText("01 02")
        reset.hex_write_button.click()
        await g.settle()
        assert dev.writes[-1] == (dev.uuid["factory_reset"], b"\x01\x02")

    gui.run(scenario)


def test_a_changed_value_glows_unless_motion_is_reduced(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        temp = view.table.row("temperature")
        await asyncio.sleep(1.0)  # past the mark left by the first read
        g.dev.notify("temperature", (2700).to_bytes(2, "little", signed=True))
        await g.settle(1)
        assert temp.flashing and temp.value.text() == "27.00 degC"
        await asyncio.sleep(1.0)
        g.dev.notify("temperature", (2700).to_bytes(2, "little", signed=True))
        await g.settle(1)
        assert not temp.flashing  # the same value does not glow

        view.table.reduce_motion = True
        g.dev.notify("temperature", (2800).to_bytes(2, "little", signed=True))
        await g.settle(1)
        assert temp._marked and "dotted" in temp.value.styleSheet()
        assert temp._flash.state().name != "Running"

    gui.run(scenario)
