#!/usr/bin/env python3
"""Make the packaged app icons from ``src/aoitooth/resources/icon/aoitooth.svg``.

Writes into ``icons/``:

- ``aoitooth.icns`` for macOS (needs ``iconutil``, so run this on macOS)
- ``aoitooth.ico`` for Windows (16 to 256 px, PNG-compressed entries)
- ``aoitooth-<size>.png`` at 16 to 1024 px, for previews and Linux

Run again after changing the SVG, and commit the results.
"""

import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication, QImage

from aoitooth.ui.gui.icon import render

OUT = Path(__file__).resolve().parent.parent / "icons"
PNG_SIZES = (16, 32, 48, 64, 128, 256, 512, 1024)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
ICNS_SIZES = (16, 32, 128, 256, 512)  # each also at @2x


def png_bytes(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def write_ico(path: Path) -> None:
    images = [png_bytes(render(size, full_bleed=True)) for size in ICO_SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries, data = b"", b""
    for size, image in zip(ICO_SIZES, images, strict=True):
        # width and height 0 stand for 256
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
        data += image
    path.write_bytes(header + entries + data)


def write_icns(path: Path) -> bool:
    if shutil.which("iconutil") is None:
        print("iconutil not found (macOS only); skipped", path.name, file=sys.stderr)
        return False
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "aoitooth.iconset"
        iconset.mkdir()
        for size in ICNS_SIZES:
            render(size, full_bleed=False).save(str(iconset / f"icon_{size}x{size}.png"))
            render(size * 2, full_bleed=False).save(str(iconset / f"icon_{size}x{size}@2x.png"))
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(path)], check=True)
    return True


def main() -> int:
    _app = QGuiApplication(sys.argv)
    OUT.mkdir(exist_ok=True)
    for size in PNG_SIZES:
        render(size, full_bleed=False).save(str(OUT / f"aoitooth-{size}.png"))
    write_ico(OUT / "aoitooth.ico")
    write_icns(OUT / "aoitooth.icns")
    for path in sorted(OUT.iterdir()):
        print(f"{path.relative_to(OUT.parent)}  {path.stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
