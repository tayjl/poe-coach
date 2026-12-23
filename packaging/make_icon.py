"""Write the app's own star (ui/art.py) as a Windows .ico: `python make_icon.py OUT.ico`."""

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication, QPixmap  # noqa: E402

from poecoach.ui.art import ICON_SIZES, star_pixmap  # noqa: E402

DIR, ENTRY = 6, 16  # sizes of the .ico header and of one directory entry


def _encoded(pm: QPixmap, fmt: str) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pm.save(buf, fmt):
        raise RuntimeError(f"Qt could not write {fmt}")
    return bytes(buf.data().data())


def ico_bytes() -> bytes:
    images = []
    for px in ICON_SIZES:
        pm = star_pixmap(px)
        # Qt writes one-image .ico files: keep the bitmap after its header. 256 px is PNG by custom.
        images.append(_encoded(pm, "PNG") if px == 256 else _encoded(pm, "ICO")[DIR + ENTRY :])
    entries, at = b"", DIR + ENTRY * len(images)
    for px, data in zip(ICON_SIZES, images, strict=True):
        entries += struct.pack("<BBBBHHII", px % 256, px % 256, 0, 0, 1, 32, len(data), at)
        at += len(data)
    return struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(images)


if __name__ == "__main__":
    app = QGuiApplication([])
    Path(sys.argv[1]).write_bytes(ico_bytes())
