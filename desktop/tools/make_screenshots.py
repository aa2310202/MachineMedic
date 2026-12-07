#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render the desktop app's pages in the demo into docs/images/desktop/*.png (offscreen, no display needed).

    python desktop/tools/make_screenshots.py [--out DIR] [--only testbench,overview] [--theme dark|light|both]

Every picture is the real program: MainWindow + the simulator (scenario bearing_outer), so the docs follow the
code.  The Test Bench pictures use its presets; one shows a finished 5 s measurement.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DESKTOP = os.path.dirname(HERE)
ROOT = os.path.dirname(DESKTOP)
sys.path[:0] = [DESKTOP, os.path.join(ROOT, "tools")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

# manual analysis (firmware 1.4.0's default); "autodiag" is shot afterwards with Automatic Diagnostic running
PAGES = ["overview", "vibration", "bands", "acoustic", "trends", "machine", "calibration", "settings", "device", "help"]


async def _shoot(win, bench, out_dir: str, theme_name: str, only: set[str] | None) -> list[str]:
    from mmdesk.ui.views import testbench as tb
    saved = []

    def want(name: str) -> bool:
        return only is None or name in only

    async def grab(name: str, delay: float = 1.2) -> None:
        await asyncio.sleep(delay)
        path = os.path.join(out_dir, f"{name}-{theme_name}.png")
        win.grab().save(path)
        saved.append(path)

    win.connect_demo("bearing_outer")
    for _ in range(100):
        await asyncio.sleep(0.1)
        d = win.store.device
        if d is not None and d.is_connected and d.features.get("adxl") is not None:
            break
    await asyncio.sleep(3.0)                      # a few captures: spectra, waterfall, trends
    win.banner.hide()
    for page in PAGES:
        if want(page) and page in win._view_by_id:
            win.navigate(page)
            await grab(page)
            win.banner.hide()
    d = win.store.device
    if want("autodiag") and "autodiag" in win._view_by_id and d is not None and d.autodiag.get("supported"):
        win.navigate("autodiag")
        await d.autodiag_start("profile")         # Machine details: the demo profile knows the bearing
        for _ in range(150):
            await asyncio.sleep(0.1)
            if d.diag is not None:
                break
        await asyncio.sleep(2.5)                  # a few results for the history
        win.banner.hide()
        await grab("autodiag")
        await d.autodiag_stop()
        await asyncio.sleep(0.5)
    if bench is not None and any(want(n) for n in ("testbench", "testbench-mics", "testbench-measured",
                                                   "testbench-bands")):
        def preset(i: int) -> None:
            cols, cfgs = tb.preset_cards(i)
            for c in list(bench.cards):
                bench.remove_card(c)
            bench.columns = cols
            for cfg in cfgs:
                bench.add_card(cfg)
            bench._reflow()

        win.navigate("testbench")
        if want("testbench"):
            preset(0)
            await grab("testbench", 4.0)
        if want("testbench-mics"):
            preset(1)
            await grab("testbench-mics", 4.0)
        if want("testbench-bands"):
            preset(4)                             # Six-band method: ADXL345 and onboard IMU
            await grab("testbench-bands", 5.0)
        if want("testbench-measured"):
            preset(2)
            await asyncio.sleep(2.0)
            bench.dur.setValue(5.0)
            bench._on_measure()
            for _ in range(150):
                await asyncio.sleep(0.1)
                if bench.mode == "measured":
                    break
            await grab("testbench-measured", 1.5)
    return saved


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "images", "desktop"))
    ap.add_argument("--only", default="")
    ap.add_argument("--theme", default="dark", choices=["dark", "light", "both"])
    args = ap.parse_args()
    only = {x.strip() for x in args.only.split(",") if x.strip()} or None
    os.makedirs(args.out, exist_ok=True)

    from mmdesk.qt import QtWidgets
    import qasync
    from mmdesk.store import Prefs, Store
    from mmdesk.ui.mainwindow import MainWindow
    from mmdesk.ui.theme import THEME

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)
    saved: list[str] = []
    themes = ["dark", "light"] if args.theme == "both" else [args.theme]

    async def run_all():
        for th in themes:
            THEME.apply(th, app)
            store = Store(Prefs(None))
            win = MainWindow(store, "overview")
            win.resize(1600, 1000)
            win.show()
            bench = next((v for v in win.views if getattr(type(v), "view_id", "") == "testbench"), None)
            saved.extend(await _shoot(win, bench, args.out, th, only))
            d = store.device
            if d is not None:
                await d.close("screenshots")
            win._closing_done = True
            win.hide()
            win.deleteLater()
        loop.stop()

    app.setQuitOnLastWindowClosed(False)
    asyncio.ensure_future(run_all())
    with loop:
        loop.run_forever()
    for p in saved:
        print("wrote", os.path.relpath(p, ROOT))
    return 0 if saved else 1


if __name__ == "__main__":
    sys.exit(main())
