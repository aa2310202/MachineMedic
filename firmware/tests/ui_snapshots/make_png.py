#!/usr/bin/env python3
# =============================================================================
#  MachineMedic - firmware/tests/ui_snapshots/make_png.py
#  Converts the frames written by ui_snapshots into
#    <out>/<scene>.png        128x64 PBM (OLED): 4x scale, OLED look (lit pixels
#                             with a pixel grid); 128x128 PPM (TFT): 3x scale,
#                             colour, with a faint pixel grid
#    <out>/sheet_<n>.png      labelled contact sheets of the OLED frames
#  and with --docs <dir> copies the PNGs to the documentation folder; for the
#  OLED frames it also writes <dir>/contact-sheet.png, the 4 x 4 overview of
#  live screens at the top of the main README.
#  Needs Python 3 + Pillow.
#
#  Usage: make_png.py <pbm dir> <png dir> [--docs <dir>]
#
#  SPDX-License-Identifier: MIT
# =============================================================================
import os
import shutil
import sys

from PIL import Image, ImageDraw

SCALE = 4
LIT = (232, 240, 255)       # white OLED
LIT_EDGE = (150, 158, 172)  # 1-px grid line inside lit pixels
DARK = (14, 16, 20)
DARK_EDGE = (4, 5, 6)


def read_pbm(path):
    with open(path, "rb") as f:
        data = f.read()
    # header: "P4\n<w> <h>\n"
    parts = data.split(b"\n", 2)
    if parts[0].strip() != b"P4":
        raise ValueError(f"{path}: not a binary PBM")
    w, h = (int(v) for v in parts[1].split())
    raw = parts[2]
    stride = (w + 7) // 8
    px = [[(raw[y * stride + (x >> 3)] >> (7 - (x & 7))) & 1 for x in range(w)] for y in range(h)]
    return w, h, px


def read_ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    parts = data.split(b"\n", 3)              # header "P6", "<w> <h>", "255", then RGB bytes
    if parts[0].strip() != b"P6":
        raise ValueError(f"{path}: not a binary PPM")
    w, h = (int(v) for v in parts[1].split())
    return Image.frombytes("RGB", (w, h), parts[3][: w * h * 3])


def tft_image(img, scale=3):
    w, h = img.size
    big = img.resize((w * scale, h * scale), Image.NEAREST)
    px = big.load()
    for y in range(h * scale):                # darken the last row/column of every pixel
        for x in range(w * scale):
            if x % scale == scale - 1 or y % scale == scale - 1:
                r, g, b = px[x, y]
                px[x, y] = (r * 3 // 4, g * 3 // 4, b * 3 // 4)
    return big


def oled_image(w, h, px):
    img = Image.new("RGB", (w * SCALE, h * SCALE), DARK_EDGE)
    d = ImageDraw.Draw(img)
    for y in range(h):
        for x in range(w):
            x0, y0 = x * SCALE, y * SCALE
            on = px[y][x]
            d.rectangle([x0, y0, x0 + SCALE - 1, y0 + SCALE - 1], fill=LIT_EDGE if on else DARK_EDGE)
            d.rectangle([x0, y0, x0 + SCALE - 2, y0 + SCALE - 2], fill=LIT if on else DARK)
    return img


def plain_image(w, h, px, scale):
    img = Image.new("RGB", (w, h), (0, 0, 0))
    img.putdata([LIT if px[y][x] else (0, 0, 0) for y in range(h) for x in range(w)])
    return img.resize((w * scale, h * scale), Image.NEAREST)


def contact_sheets(names, frames, out_dir, per_sheet=12, cols=3, scale=3):
    label_h = 14
    sheets = []
    for s in range(0, len(names), per_sheet):
        chunk = names[s:s + per_sheet]
        rows = (len(chunk) + cols - 1) // cols
        tw, th = 128 * scale + 8, 64 * scale + label_h + 8
        sheet = Image.new("RGB", (cols * tw, rows * th), (60, 60, 70))
        d = ImageDraw.Draw(sheet)
        for i, n in enumerate(chunk):
            cx, cy = (i % cols) * tw + 4, (i // cols) * th + 4
            w, h, px = frames[n]
            sheet.paste(plain_image(w, h, px, scale), (cx, cy + label_h))
            d.text((cx, cy), n, fill=(255, 255, 160))
        path = os.path.join(out_dir, f"sheet_{len(sheets) + 1}.png")
        sheet.save(path)
        sheets.append(path)
    return sheets


# The 16 live screens of the overview picture at the top of the main README
# (docs/images/oled/contact-sheet.png), row by row.
OVERVIEW = [
    "live_00c_dashboard_manual", "live_01_overview", "live_02_waveform", "live_03b_spectrum_cursor",
    "live_03c_peaks", "live_04_envelope", "live_05_orders", "live_05b_bands",
    "live_07_iso", "live_09_acoustic", "live_10_micspec", "live_11_waterfall",
    "live_12_trend", "live_13_environment", "live_08_diagnosis", "live_15_system",
]


def overview_sheet(png_dir, path, cols=4, gap=6):
    """Unlabelled grid of the OVERVIEW scenes in the OLED look; False if a scene is missing."""
    files = [os.path.join(png_dir, n + ".png") for n in OVERVIEW]
    if not all(os.path.isfile(f) for f in files):
        return False
    tiles = [Image.open(f) for f in files]
    tw, th = tiles[0].size
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw + (cols - 1) * gap, rows * th + (rows - 1) * gap), (24, 28, 36))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * (tw + gap), (i // cols) * (th + gap)))
    sheet.save(path)
    return True


def main(argv):
    if len(argv) < 3:
        print(__doc__ or "usage: make_png.py <pbm dir> <png dir> [--docs <dir>]")
        return 2
    src, dst = argv[1], argv[2]
    docs = argv[argv.index("--docs") + 1] if "--docs" in argv else None
    os.makedirs(dst, exist_ok=True)
    names = sorted(f[:-4] for f in os.listdir(src) if f.endswith(".pbm"))
    frames = {}
    for n in names:
        frames[n] = read_pbm(os.path.join(src, n + ".pbm"))
        oled_image(*frames[n]).save(os.path.join(dst, n + ".png"))
    sheets = contact_sheets(names, frames, dst) if names else []
    colour = sorted(f[:-4] for f in os.listdir(src) if f.endswith(".ppm"))
    for n in colour:
        tft_image(read_ppm(os.path.join(src, n + ".ppm"))).save(os.path.join(dst, n + ".png"))
    names += colour
    print(f"{len(names)} PNGs and {len(sheets)} contact sheets in {dst}")
    if docs:
        os.makedirs(docs, exist_ok=True)
        for n in names:
            shutil.copyfile(os.path.join(dst, n + ".png"), os.path.join(docs, n + ".png"))
        print(f"copied {len(names)} PNGs to {docs}")
        if overview_sheet(dst, os.path.join(docs, "contact-sheet.png")):
            print(f"wrote {os.path.join(docs, 'contact-sheet.png')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
