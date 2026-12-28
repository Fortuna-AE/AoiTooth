"""Colours that follow the OS appearance (REQ-UI-006).

The offscreen platform has no colour scheme, so the tests stand in for the OS by
replacing ``theme.current`` and calling what a scheme change calls.
"""

import pytest

from ble_diag_console.ui.gui import theme

pytestmark = pytest.mark.gui


def test_dark_then_light_follows(make_gui, monkeypatch):
    scheme = {"palette": theme.DARK}
    monkeypatch.setattr(theme, "current", lambda: scheme["palette"])
    gui = make_gui()

    async def scenario(g):
        w = g.w
        await g.connect()
        g.c.devices.log.error("write(device_label) → ATT 0x0F Insufficient Encryption", "AA:AA")
        await g.settle(2)
        row = w.list_panel._rows["AA:AA"][1]
        assert theme.DARK.blue_tint in row.styleSheet()  # the viewed row (REQ-UI-004)
        assert theme.DARK.red in w.log_pane.view.document().toHtml()
        assert theme.DARK.rail in w.rail.styleSheet()
        assert theme.DARK.badge in w.badge.styleSheet()

        scheme["palette"] = theme.LIGHT
        theme._apply()  # what colorSchemeChanged runs
        await g.settle(5)
        assert theme.LIGHT.blue_tint in row.styleSheet()
        assert theme.LIGHT.red in w.log_pane.view.document().toHtml()
        assert theme.LIGHT.rail in w.rail.styleSheet()

    gui.run(scenario)
