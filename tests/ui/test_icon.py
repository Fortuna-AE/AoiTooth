"""The app icon is drawn from the packaged SVG, with or without the macOS margin."""

import pytest

from aoitooth.ui.gui.icon import SIZES, app_icon, render

pytestmark = pytest.mark.gui


def test_the_icon_has_every_size(qapp):
    icon = app_icon()

    assert not icon.isNull()
    assert {size.width() for size in icon.availableSizes()} == set(SIZES)


def test_the_macos_icon_keeps_a_margin_and_the_others_fill_the_square(qapp):
    with_margin = render(256, full_bleed=False)
    full = render(256, full_bleed=True)

    # 12 px in from the corner: outside the plate on macOS, on the plate elsewhere
    assert with_margin.pixelColor(12, 128).alpha() == 0
    assert full.pixelColor(12, 128).alpha() == 255
    # the crown of the blue tooth, above the pulse line
    crown = with_margin.pixelColor(128, 100)
    assert crown.blue() > 200 and crown.red() < 100
