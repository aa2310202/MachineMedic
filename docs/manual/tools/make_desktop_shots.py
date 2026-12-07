#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Screenshots of the desktop app for the handbook (docs/manual/img/desktop).

    python docs/manual/tools/make_desktop_shots.py [--only overview,bands] [--scale 2]

Every picture is the real program (MainWindow + the built-in simulator, scenario "bearing outer race"), rendered
offscreen at twice the screen resolution so it prints sharply.  For each page three files are written:

    <page>.png         the whole window
    <page>-full.png    the whole page, also the part below the fold (scrollable pages)
    <page>.json        where the cards and buttons are (logical pixels), for crops and call-outs

Run it with a Python that has the desktop app's requirements (desktop/requirements.txt).  Preferences are kept in
memory: the user's saved layout is not touched.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MANUAL = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(MANUAL))
sys.path[:0] = [os.path.join(ROOT, "desktop"), os.path.join(ROOT, "tools")]

PAGES = ["overview", "vibration", "bands", "acoustic", "trends", "machine", "calibration", "settings", "device",
         "help"]
WIN_W, WIN_H = 1440, 900
BENCH_W, BENCH_H = 1600, 960          # the Test Bench toolbar needs the width


def _geometry(win, view, full: bool) -> dict:
    """Rectangles of cards and buttons, in logical pixels of the window (or of the page when ``full``)."""
    from mmdesk.qt import QtCore, QtWidgets
    from mmdesk.ui.widgets import Card
    ref = view if full else win

    def rect(w) -> list[int]:
        p = w.mapTo(ref, QtCore.QPoint(0, 0))
        return [p.x(), p.y(), w.width(), w.height()]

    out: dict = {"cards": [], "buttons": [], "size": [ref.width(), ref.height()]}
    root = view if full else win
    for c in root.findChildren(Card):
        if c.isVisibleTo(ref) and c.width() > 0:
            out["cards"].append({"title": c.title_label.text(), "rect": rect(c)})
    for b in root.findChildren(QtWidgets.QAbstractButton):
        if b.isVisibleTo(ref) and b.text().strip():
            out["buttons"].append({"text": b.text().strip(), "rect": rect(b)})
    if not full:
        out["nav"] = rect(win.nav)
        out["page"] = rect(view)
    return out


async def _shoot(win, out_dir: str, only: set[str] | None) -> list[str]:
    from mmdesk.ui.views import testbench as tb
    saved: list[str] = []

    def want(name: str) -> bool:
        return only is None or name in only

    async def grab(name: str, view=None, delay: float = 1.2, full: bool = True) -> None:
        await asyncio.sleep(delay)
        win.banner.hide()
        await asyncio.sleep(0.05)
        path = os.path.join(out_dir, f"{name}.png")
        win.grab().save(path)
        saved.append(path)
        meta = {}
        if view is not None:
            meta["window"] = _geometry(win, view, False)
            if full and view.height() > win.pages.height() + 4:
                view.grab().save(os.path.join(out_dir, f"{name}-full.png"))
                meta["full"] = _geometry(win, view, True)
        with open(os.path.join(out_dir, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=1)

    def view_of(page: str):
        i = win._view_by_id.get(page)
        return None if i is None else win.views[i]

    if want("disconnected"):
        win.navigate("overview")
        await grab("disconnected", view_of("overview"), 0.8, full=False)

    win.connect_demo("bearing_outer")
    for _ in range(100):
        await asyncio.sleep(0.1)
        d = win.store.device
        if d is not None and d.is_connected and d.features.get("adxl") is not None:
            break
    await asyncio.sleep(3.0)                      # a few captures: spectra, waterfall, trends
    d = win.store.device

    for page in PAGES:
        if want(page) and page in win._view_by_id:
            win.navigate(page)
            await grab(page, view_of(page))

    if want("vibration-harmonic") and "vibration" in win._view_by_id:
        v = view_of("vibration")
        win.navigate("vibration")
        await asyncio.sleep(1.0)
        def cursor_mode(mode: str) -> None:           # through the selector, so that it shows the mode too
            i = v.cb_cursor.findData(mode)
            if i >= 0:
                v.cb_cursor.setCurrentIndex(i)
            v._on_cursor_mode(mode)

        cursor_mode("harmonic")
        f1 = None
        try:
            f1 = float(d.features["adxl"]["speed"]["hz"])
        except Exception:
            pass
        v.main.click_at(f1 or 24.65)
        await grab("vibration-harmonic", v, 1.0)
        cursor_mode("sideband")
        v.main.clear_cursors()
        v.main.click_at(88.4)
        if f1:
            v.main.set_spacing(f1)
        await grab("vibration-sideband", v, 1.0)
        v.main.clear_cursors()
        cursor_mode("single")

    if want("setup") and "vibration" in win._view_by_id:
        from mmdesk.ui.setup_panel import show_setup
        v = view_of("vibration")
        dlg = show_setup(v.ctx, v)
        await asyncio.sleep(1.5)
        dlg.grab().save(os.path.join(out_dir, "setup.png"))
        saved.append(os.path.join(out_dir, "setup.png"))
        dlg.close()

    if want("autodiag") and "autodiag" in win._view_by_id and d is not None and d.autodiag.get("supported"):
        win.navigate("autodiag")
        await grab("autodiag-off", view_of("autodiag"), 1.0)
        await d.autodiag_start("profile")         # Machine details: the demo profile knows the bearing
        for _ in range(150):
            await asyncio.sleep(0.1)
            if d.diag is not None:
                break
        await asyncio.sleep(2.5)                  # a few results for the history
        await grab("autodiag", view_of("autodiag"))
        if want("overview"):
            win.navigate("overview")
            await grab("overview-autodiag", view_of("overview"), 1.5)
        await d.autodiag_stop()
        await asyncio.sleep(0.5)

    bench = view_of("testbench")
    if bench is not None and any(want(n) for n in ("testbench", "testbench-mics", "testbench-measured",
                                                   "testbench-bands", "testbench-bearing")):
        def preset(i: int) -> None:
            cols, cfgs = tb.preset_cards(i)
            for c in list(bench.cards):
                bench.remove_card(c)
            bench.columns = cols
            for cfg in cfgs:
                bench.add_card(cfg)
            bench._reflow()

        win.resize(BENCH_W, BENCH_H)
        win.navigate("testbench")
        if want("testbench"):
            preset(0)
            await grab("testbench", bench, 4.0)
        if want("testbench-mics"):
            preset(1)
            await grab("testbench-mics", bench, 4.0)
        if want("testbench-bands"):
            preset(4)                             # Six-band method: ADXL345 and onboard IMU
            await grab("testbench-bands", bench, 5.0)
        if want("testbench-bearing"):
            preset(5)                             # Bearing check: envelopes + spectrogram
            await grab("testbench-bearing", bench, 6.0)
        if want("testbench-measured"):
            preset(2)
            await asyncio.sleep(2.0)
            bench.dur.setValue(5.0)
            bench._on_measure()
            for _ in range(150):
                await asyncio.sleep(0.1)
                if bench.mode == "measured":
                    break
            await grab("testbench-measured", bench, 6.0)      # after the toast
    return saved


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(MANUAL, "img", "desktop"))
    ap.add_argument("--only", default="")
    ap.add_argument("--scale", default="2")
    ap.add_argument("--theme", default="dark", choices=["dark", "light"])
    args = ap.parse_args()
    only = {x.strip() for x in args.only.split(",") if x.strip()} or None
    os.makedirs(args.out, exist_ok=True)

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ["QT_SCALE_FACTOR"] = args.scale
    if sys.platform == "win32":
        os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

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

    async def run_all():
        try:
            THEME.apply(args.theme, app)
            store = Store(Prefs(None))                # in-memory preferences
            win = MainWindow(store, "overview")
            win.resize(WIN_W, WIN_H)
            win.show()
            saved.extend(await _shoot(win, args.out, only))
            d = store.device
            if d is not None:
                await d.close("screenshots")
            win._closing_done = True
            win.hide()
            win.deleteLater()
        finally:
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
