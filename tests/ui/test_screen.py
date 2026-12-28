"""The page layout: the device index, a device's page, the rail and the breadcrumb
(REQ-UI-001〜005), and several devices side by side (REQ-CON-002, 004)."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QStatusBar

from ble_diag_console.application.ports import DiscoveredDevice
from ble_diag_console.ui.gui import theme

from .conftest import A, B

pytestmark = pytest.mark.gui

LONG = "とても長いデバイスの名前を付けたテスト用の試作機（第 3 版）と、さらに長い説明"
MAC_UUID = "74D36553-41E5-CA5B-9E2C-01A3F8B7D210"
FOUR = (
    A,
    DiscoveredDevice("BB:BB", "XIAO-BLE-7EE1EA", -60),
    DiscoveredDevice("CC:CC", LONG, -64),
    DiscoveredDevice(MAC_UUID, None, -71),
)


def inside_horizontally(child, viewport) -> bool:
    return child.mapTo(viewport, child.rect().bottomRight()).x() <= viewport.width()


def test_opens_on_the_index_with_the_log_under_it(make_gui):
    gui = make_gui()

    async def scenario(g):
        w = g.w
        assert w.pages.currentWidget() is w.list_panel
        assert w.top.text() == "ble-diag-console / デバイス"
        assert w.findChild(QStatusBar) is None  # the badge replaces it
        assert w.log_pane.isVisible() and w.log_button.isChecked()
        assert "スキャンすると" in w.list_panel._hint.text()
        await w.scan()
        await g.settle()
        log_top = w.log_pane.mapTo(w, w.log_pane.rect().topLeft()).y()
        assert w.badge.isVisible()
        assert w.badge.mapTo(w, w.badge.rect().bottomLeft()).y() <= log_top

    gui.run(scenario)


def test_index_groups_folds_and_filters(make_gui):
    gui = make_gui(advertised=FOUR, size=(1180, 820))

    async def scenario(g):
        w, idx = g.w, g.w.list_panel
        await w.scan()
        await g.settle()
        assert idx.visible_addresses("found") == [d.address for d in FOUR]
        assert idx.visible_addresses("connected") == []
        assert "(4)" in idx.groups["found"].title.text()
        assert "(0)" in idx.groups["connected"].title.text()

        found = idx.groups["found"]
        QTest.mouseClick(found.header, Qt.MouseButton.LeftButton)
        await g.settle(2)
        assert not found.body.isVisible() and found.mark.text() == "+"
        QTest.mouseClick(found.header, Qt.MouseButton.LeftButton)
        await g.settle(2)

        w.top.search.setText("7ee1")
        await g.settle(2)
        assert idx.visible_addresses("found") == ["BB:BB"]
        assert "4 台中" in found.note.text()
        w.top.search.setText("")
        await g.settle(2)
        assert len(idx.visible_addresses("found")) == 4
        assert idx.scroll.horizontalScrollBar().maximum() == 0

    gui.run(scenario)


def test_long_names_are_shortened_in_a_narrow_window(make_gui):
    gui = make_gui(advertised=FOUR, size=(800, 640))

    async def scenario(g):
        idx = g.w.list_panel
        await g.w.scan()
        await g.settle(3)
        viewport = idx.scroll.viewport()
        assert idx.scroll.horizontalScrollBar().maximum() == 0
        assert all(inside_horizontally(r._button, viewport) for _, r in idx._rows.values())
        row = idx._rows["CC:CC"][1]
        assert row._name.elided().endswith("…")
        assert row._name.toolTip() == LONG

        g.w.select("CC:CC")
        await g.settle()
        assert g.w.device_header.title.elided().endswith("…")
        assert g.w.top.crumb.toolTip() == LONG

    gui.run(scenario)


def test_a_row_opens_the_device_page_on_its_advertisement(make_gui):
    gui = make_gui()

    async def scenario(g):
        w = g.w
        await w.scan()
        w.top.search.setText("xiao")
        await g.settle(2)
        QTest.mouseClick(w.list_panel._rows["AA:AA"][1], Qt.MouseButton.LeftButton)
        await g.settle()
        assert w.pages.currentWidget() is w.device_page
        assert w.stack.currentWidget() is w.advertisement_view
        assert w.top.search.text() == ""  # a page change clears the filter
        assert w.top.text() == "ble-diag-console / デバイス / XIAO-A"
        assert w.device_header.title.full_text() == "XIAO-A"
        assert w.device_header.button.text() == "接続"

        # REQ-SCN-006: the advertisement keeps updating.
        g.advertise(DiscoveredDevice("AA:AA", "XIAO-A", -40, connectable=True))
        await g.settle()
        assert w.advertisement_view._rssi.text() == "-40 dBm"
        assert len(w.advertisement_view._trend._samples) == 2

    gui.run(scenario)


def test_connecting_from_the_page_heading(make_gui):
    gui = make_gui()

    async def scenario(g):
        w, idx = g.w, g.w.list_panel
        await w.scan()
        w.select("AA:AA")
        await g.settle()
        w.device_header.button.click()
        await g.settle(20)
        view = w._views["AA:AA"]
        assert w.stack.currentWidget() is view and view.tab_name() == "Diagnostics"
        assert w.top.text() == "ble-diag-console / デバイス / XIAO-A · Diagnostics"
        assert "接続中" in w.device_header.sub.text()
        assert w.device_header.button.text() == "切断"
        assert idx.visible_addresses("connected") == ["AA:AA"]
        assert w.badge.count.text() == "接続 1"
        assert "接続しました" in w.badge.message.full_text()

        view.tabs.setCurrentIndex(1)
        await g.settle(2)
        assert w.top.text().endswith("· OTA")

        await w.disconnect_device("AA:AA")
        await g.settle(20)
        assert w.stack.currentWidget() is w.advertisement_view
        assert w.device_header.button.text() == "接続"
        assert "AA:AA" in idx.visible_addresses("found")

    gui.run(scenario)


def test_the_rail_leads_to_the_index_and_back_to_the_device(make_gui):
    gui = make_gui()

    async def scenario(g):
        w, rail = g.w, g.w.rail
        assert [b.text() for b in rail._buttons] == ["一覧", "デバイス", "ログ", "報告"]
        assert not hasattr(rail, "scan")  # scanning lives on the index page
        rule = rail.rule.geometry()
        assert rail.device.geometry().bottom() < rule.top() < rail.log.geometry().top()
        assert not rail.device.isEnabled() and rail.devices.property("current")

        view = await g.connect()
        assert rail.device.property("current") and not rail.devices.property("current")
        assert "XIAO-A" in rail.device.toolTip()

        rail.devices.click()
        await g.settle(2)
        assert w.pages.currentWidget() is w.list_panel and rail.devices.property("current")
        row_style = w.list_panel._rows["AA:AA"][1].styleSheet()
        assert "border-left: 4px solid" in row_style and theme.current().blue in row_style
        rail.device.click()
        await g.settle(2)
        assert w.pages.currentWidget() is w.device_page and w.stack.currentWidget() is view

        # REQ-UI-002: the shortcut goes between the two pages.
        w.activateWindow()
        await g.settle(2)
        QTest.keySequence(w, QKeySequence("Ctrl+\\"))
        await g.settle(2)
        assert w.pages.currentWidget() is w.list_panel
        QTest.keySequence(w, QKeySequence("Ctrl+\\"))
        await g.settle(2)
        assert w.pages.currentWidget() is w.device_page and "XIAO-A" in w.top.text()

    gui.run(scenario)


def test_an_error_while_the_log_is_hidden_marks_the_rail(make_gui):
    gui = make_gui()

    async def scenario(g):
        w = g.w
        await g.connect()
        w.log_button.click()
        await g.settle(2)
        assert not w.log_pane.isVisible()
        g.c.devices.log.error("write(device_label) → ATT 0x0F Insufficient Encryption", "AA:AA")
        await g.settle(2)
        assert w.log_button.dot.isVisible()
        w.log_button.click()
        await g.settle(2)
        assert w.log_pane.isVisible() and not w.log_button.dot.isVisible()

    gui.run(scenario)


def test_characteristic_services_fold_and_filter(make_gui):
    gui = make_gui()

    async def scenario(g):
        view = await g.connect()
        table = view.table
        everything = len(table.visible_keys())
        header, keys = table._sections[0]
        QTest.mouseClick(header, Qt.MouseButton.LeftButton)
        await g.settle(2)
        assert not header.is_open
        assert len(table.visible_keys()) == everything - len(keys)
        QTest.mouseClick(header, Qt.MouseButton.LeftButton)
        await g.settle(2)

        g.w.top.search.setText("temp")
        await g.settle(2)
        shown = table.visible_keys()
        assert shown == ["temperature", "temperature_threshold"]
        # REQ-UI-003: a service with no hit hides with its header.
        assert [h.isVisible() for h, _ in table._sections] == [
            any(k in shown for k in ks) for _, ks in table._sections
        ]
        g.w.top.search.setText("")
        await g.settle(2)
        assert len(table.visible_keys()) == everything

    gui.run(scenario)


def test_each_device_keeps_its_page_and_input(make_gui):
    gui = make_gui(advertised=(A, B))

    async def scenario(g):
        w = g.w
        va = await g.connect("AA:AA")
        assert w.stack.currentWidget() is va and va.tabs.currentIndex() == 0
        edit = va.table.findChildren(QLineEdit)[0]
        edit.setText("typed-in-A")
        await w.connect_device("BB:BB")
        await g.settle()
        assert w.stack.currentWidget() is w._views["BB:BB"]  # REQ-CON-004
        w.select("AA:AA")
        await g.settle()
        assert w._views["AA:AA"] is va and edit.text() == "typed-in-A"  # REQ-CON-002

    gui.run(scenario)


def test_another_device_dropping_leaves_the_viewed_one_alone(make_gui):
    gui = make_gui(advertised=(A, B))

    async def scenario(g):
        w, c = g.w, g.c
        va = await g.connect("AA:AA")
        await w.connect_device("BB:BB")
        await g.settle()
        w.select("AA:AA")
        await g.settle()

        g.fail["BB:BB"] = 1
        g.links["BB:BB"].dropped()
        await g.settle(2)
        assert w.stack.currentWidget() is va and w._views["AA:AA"] is va
        await c.devices.session("BB:BB").wait_reconnect()
        await g.settle()
        assert c.device_presenter.device("BB:BB").connected
        assert w._screen.is_viewed("AA:AA")  # auto-reconnect never switches

    gui.run(scenario)


def test_a_lost_device_keeps_its_last_values_until_closed(make_gui):
    gui = make_gui(advertised=(A, B))

    async def scenario(g):
        w, c = g.w, g.c
        await g.connect("BB:BB")
        g.fail["BB:BB"] = 3
        g.links["BB:BB"].dropped()
        await g.settle(2)
        await c.devices.session("BB:BB").wait_reconnect()
        await g.settle()
        w.select("BB:BB")
        await g.settle()
        vb = w._views["BB:BB"]
        assert vb.table._scroll.isVisible() and vb.table._rows  # REQ-CON-022
        assert "切断前" in vb._banner_text.text()
        assert not vb.table.row("current_time").write_box.isEnabled()
        assert vb._reconnect_button.isVisible() and vb._close_button.isVisible()
        assert w.list_panel._rows["BB:BB"][1]._button.text() == "閉じる"
        assert w.device_header.button.text() == "閉じる"

        await w.disconnect_device("BB:BB")
        await g.settle()
        assert "BB:BB" not in w._views
        assert w.list_panel._rows["BB:BB"][1]._button.text() == "接続"
        assert w.stack.currentWidget() is w.advertisement_view

    gui.run(scenario)
