#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render desktop/assets/logo.svg into desktop/assets/icon.ico (16..256 px, PNG-compressed entries)
and desktop/assets/logo-256.png.  Run after changing the logo:  python desktop/tools/make_icon.py"""
from __future__ import annotations

import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DESKTOP = os.path.dirname(HERE)
SRC = os.path.join(DESKTOP, "assets", "logo.svg")
OUT_DIR = os.path.join(DESKTOP, "assets")
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def render_png(svg_path: str, size: int) -> bytes:
    from PySide6 import QtCore, QtGui, QtSvg
    r = QtSvg.QSvgRenderer(svg_path)
    img = QtGui.QImage(size, size, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
    r.render(p, QtCore.QRectF(0, 0, size, size))
    p.end()
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def build_ico(pngs: list[tuple[int, bytes]]) -> bytes:
    """ICONDIR + ICONDIRENTRY[] + PNG blobs (Windows Vista and later read PNG entries)."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in pngs:
        wh = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", wh, wh, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return head + entries + blobs


def main() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    pngs = [(s, render_png(SRC, s)) for s in SIZES]
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "icon.ico"), "wb") as fh:
        fh.write(build_ico(pngs))
    with open(os.path.join(OUT_DIR, "logo-256.png"), "wb") as fh:
        fh.write(pngs[-1][1])
    print(f"wrote {os.path.join(OUT_DIR, 'icon.ico')} ({len(pngs)} sizes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
