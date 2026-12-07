#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Device screen pictures for the handbook (docs/manual/img/device).

    python docs/manual/tools/make_device_screens.py [frames dir]

Reads the raw frames that the firmware's display snapshot program writes (firmware/tests/ui_snapshots: build.bat
or build.sh, output in firmware/tests/out/ui_snapshots/pbm and /ppm) and enlarges each one eight times without
smoothing, so every display pixel is a crisp square in print.  The frames are drawn by the real firmware UI code;
nothing is redrawn here.  Needs Pillow and numpy.
"""
from __future__ import annotations

import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
MANUAL = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(MANUAL))
SCALE = 8
LIT = (236, 244, 255)          # white OLED
DARK = (6, 9, 13)


def read_pbm(path: str) -> np.ndarray:
    data = open(path, "rb").read()
    magic, dims, raw = data.split(b"\n", 2)
    if magic.strip() != b"P4":
        raise ValueError(f"{path}: not a binary PBM")
    w, h = (int(v) for v in dims.split())
    stride = (w + 7) // 8
    bits = np.unpackbits(np.frombuffer(raw[: stride * h], dtype=np.uint8).reshape(h, stride), axis=1)[:, :w]
    return bits.astype(bool)


def read_ppm(path: str) -> Image.Image:
    data = open(path, "rb").read()
    magic, dims, _maxv, raw = data.split(b"\n", 3)
    if magic.strip() != b"P6":
        raise ValueError(f"{path}: not a binary PPM")
    w, h = (int(v) for v in dims.split())
    return Image.frombytes("RGB", (w, h), raw[: w * h * 3])


def main() -> int:
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "firmware", "tests", "out", "ui_snapshots")
    out = os.path.join(MANUAL, "img", "device")
    os.makedirs(out, exist_ok=True)
    n = 0
    pbm = os.path.join(src, "pbm")
    for name in sorted(os.listdir(pbm)) if os.path.isdir(pbm) else []:
        if not name.endswith(".pbm"):
            continue
        on = read_pbm(os.path.join(pbm, name))
        rgb = np.where(on[..., None], np.array(LIT, np.uint8), np.array(DARK, np.uint8)).astype(np.uint8)
        img = Image.fromarray(rgb).resize((on.shape[1] * SCALE, on.shape[0] * SCALE), Image.NEAREST)
        img.save(os.path.join(out, name[:-4] + ".png"), optimize=True)
        n += 1
    ppm = os.path.join(src, "ppm")
    for name in sorted(os.listdir(ppm)) if os.path.isdir(ppm) else []:
        if not name.endswith(".ppm"):
            continue
        img = read_ppm(os.path.join(ppm, name))
        img = img.resize((img.width * SCALE, img.height * SCALE), Image.NEAREST)
        img.save(os.path.join(out, name[:-4] + ".png"), optimize=True)
        n += 1
    print(f"{n} device screens -> {os.path.relpath(out, ROOT)}")
    return 0 if n else 1


if __name__ == "__main__":
    sys.exit(main())
