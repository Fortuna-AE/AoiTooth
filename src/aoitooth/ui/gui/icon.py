"""The app icon, drawn from ``resources/icon/aoitooth.svg``.

macOS draws app icons with a margin around the plate (the 824 px plate on a 1024 px
canvas); Windows and Linux icons fill their square, so there the plate is cropped to
the edges (``full_bleed``). ``scripts/make_icons.py`` draws the packaged icons with
the same function.
"""

import sys
from importlib.resources import files

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PLATE = QRectF(100, 100, 824, 824)  # the plate inside the 1024 px canvas
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def svg() -> bytes:
    return (files("aoitooth.resources.icon") / "aoitooth.svg").read_bytes()


def render(size: int, *, full_bleed: bool) -> QImage:
    renderer = QSvgRenderer(QByteArray(svg()))
    if full_bleed:
        renderer.setViewBox(PLATE)
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    return image


def app_icon() -> QIcon:
    full_bleed = sys.platform != "darwin"
    icon = QIcon()
    for size in SIZES:
        icon.addPixmap(QPixmap.fromImage(render(size, full_bleed=full_bleed)))
    return icon
