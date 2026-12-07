#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Draw the manual's diagrams and plots into docs/manual/fig/*.svg.

    python docs/manual/tools/make_figures.py [name ...] [--sheet out.pdf] [--no-fit]

Without names every figure is drawn.  After drawing, every figure is measured in the browser (the same engine and
fonts that print the manual) and its frame is widened to hold all of its lettering, so that nothing is cut off at
an edge; the report names the figures that needed it.  ``--sheet`` also prints all figures on pages of one PDF,
for proof-reading.  Needs matplotlib, numpy and scipy, and Edge or Chrome.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import figkit  # noqa: E402

MODULES = os.environ.get("MM_FIG_MODULES", "figs_system,figs_signal,figs_use,figs_interact,figs_build").split(",")

_MEASURE_JS = """
const out = {};
for (const div of document.querySelectorAll('div[data-name]')) {
  const svg = div.querySelector('svg');
  const vb = svg.viewBox.baseVal, r = svg.getBoundingClientRect();
  const k = vb.width / r.width;
  let x0 = vb.x, y0 = vb.y, x1 = vb.x + vb.width, y1 = vb.y + vb.height;
  for (const t of svg.querySelectorAll('text')) {
    const b = t.getBoundingClientRect();
    if (!b.width) continue;
    x0 = Math.min(x0, vb.x + (b.left - r.left) * k); y0 = Math.min(y0, vb.y + (b.top - r.top) * k);
    x1 = Math.max(x1, vb.x + (b.right - r.left) * k); y1 = Math.max(y1, vb.y + (b.bottom - r.top) * k);
  }
  out[div.dataset.name] = [vb.x, vb.y, vb.width, vb.height, x0, y0, x1, y1];
}
document.getElementById('out').textContent = JSON.stringify(out);
"""


def fit(names: list[str]) -> None:
    """Measure the lettering of each figure in the browser and widen its frame where text reaches past it."""
    import build
    page = ['<!DOCTYPE html><meta charset="utf-8"><body style="margin:0">']
    for n in names:
        with open(os.path.join(figkit.FIG_DIR, n + ".svg"), encoding="utf-8") as f:
            svg = f.read()
        svg = svg[svg.index("<svg"):]
        page.append(f'<div data-name="{n}" style="width:1360px">{svg}</div>')
    page.append(f'<pre id="out"></pre><script>{_MEASURE_JS}</script>')
    p = os.path.join(figkit.FIG_DIR, "_measure.html")
    with open(p, "w", encoding="utf-8") as f:
        f.write("".join(page))
    url = "file:///" + p.replace("\\", "/").replace(" ", "%20")
    try:
        dom = subprocess.run([build.find_browser(), "--headless=new", "--disable-gpu", "--virtual-time-budget=4000",
                              "--dump-dom", url], capture_output=True, timeout=300).stdout.decode("utf-8", "replace")
    finally:
        os.remove(p)
    m = re.search(r'<pre id="out">(.*?)</pre>', dom, re.S)
    if not m or not m.group(1).strip():
        print("  (could not measure the figures: no browser output)")
        return
    data = json.loads(m.group(1).replace("&quot;", '"'))
    widened = []
    for n, (vx, vy, vw, vh, x0, y0, x1, y1) in data.items():
        pad = 3.0 if vw > 600 else 1.5                 # drawings are 680 units wide, plots are in points
        nx0, ny0 = min(vx - pad, x0 - 1), min(vy - pad, y0 - 1)
        nx1, ny1 = max(vx + vw + pad, x1 + 1), max(vy + vh + pad, y1 + 1)
        path = os.path.join(figkit.FIG_DIR, n + ".svg")
        with open(path, encoding="utf-8") as f:
            svg = f.read()
        head_end = svg.index(">", svg.index("<svg"))
        head = svg[svg.index("<svg"):head_end]
        unit = "pt" if re.search(r'width="[\d.]+pt"', head) else ""
        new = re.sub(r'viewBox="[^"]*"', f'viewBox="{nx0:.2f} {ny0:.2f} {nx1 - nx0:.2f} {ny1 - ny0:.2f}"', head)
        new = re.sub(r'\bwidth="[^"]*"', f'width="{nx1 - nx0:.2f}{unit}"', new, count=1)
        new = re.sub(r'\bheight="[^"]*"', f'height="{ny1 - ny0:.2f}{unit}"', new, count=1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg.replace(head, new, 1))
        over = max(vx - x0, x1 - (vx + vw), vy - y0, y1 - (vy + vh))
        if over > 0.5:
            widened.append(f"{n} (+{over:.0f})")
    print(f"  fitted {len(data)} figures" + (f"; lettering reached past the frame in: {', '.join(widened)}"
                                              if widened else "; all lettering was inside its frame"))


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sheet = None
    if "--sheet" in sys.argv:
        i = sys.argv.index("--sheet")
        sheet = sys.argv[i + 1]
        args = [a for a in args if a != sheet]
    for m in MODULES:
        if os.path.exists(os.path.join(HERE, m + ".py")):
            __import__(m)
    done = []
    for name, fn in figkit.registry():
        if args and name not in args:
            continue
        figkit.save(name, fn())
        done.append(name)
    print(f"{len(done)} figures -> docs/manual/fig")
    if "--no-fit" not in sys.argv:
        fit(done)
    if sheet:
        import build
        html = ['<!DOCTYPE html><meta charset="utf-8"><style>@page{size:A4;margin:14mm 24mm}'
                'body{font:9pt "Segoe UI";margin:0}div{break-inside:avoid;margin-bottom:8mm}'
                'img{width:162mm;display:block;border:.2mm dashed #ccd}</style>']
        for name in done:
            html.append(f'<div><b>{name}</b><img src="{name}.svg"></div>')
        p = os.path.join(figkit.FIG_DIR, "_sheet.html")
        with open(p, "w", encoding="utf-8") as f:
            f.write("".join(html))
        build.print_pdf(p, os.path.abspath(sheet))
        os.remove(p)
        print("sheet:", sheet)
    return 0


if __name__ == "__main__":
    sys.exit(main())
