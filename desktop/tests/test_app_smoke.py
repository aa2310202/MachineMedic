# SPDX-License-Identifier: MIT
"""Whole-app smoke test: the real MainWindow with the simulator. Every page loads (no error cards), is shown in
both themes with live data and in the disconnected state, the units can be switched, and no Python exception is
printed by any slot or paint handler along the way."""
from __future__ import annotations

import asyncio
import io
import os
import sys
import traceback
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also under python -I
import _qt  # noqa: E402
from _qt import run, wait_until  # noqa: E402

EXPECTED_PAGES = ["overview", "vibration", "bands", "acoustic", "testbench", "trends", "machine", "autodiag",
                  "calibration", "settings", "device", "help"]


class _ErrCapture:
    """Collects exceptions that reach sys.excepthook / are printed to stderr by Qt slots."""

    def __init__(self) -> None:
        self.buf = io.StringIO()

    def __enter__(self):
        self._old_hook, self._old_err = sys.excepthook, sys.stderr
        sys.excepthook = lambda t, v, tb: traceback.print_exception(t, v, tb, file=self.buf)
        sys.stderr = _Tee(self._old_err, self.buf)
        return self

    def __exit__(self, *exc):
        sys.excepthook, sys.stderr = self._old_hook, self._old_err
        return False

    def tracebacks(self) -> str:
        text = self.buf.getvalue()
        return text if "Traceback" in text else ""


class _Tee:
    def __init__(self, a, b) -> None:
        self.a, self.b = a, b

    def write(self, s):
        self.b.write(s)
        return self.a.write(s)

    def flush(self):
        self.a.flush()


class TestAppSmoke(unittest.TestCase):
    def setUp(self):
        _qt.qt_app()

    def test_every_page_with_demo_both_themes(self):
        from mmdesk.store import Prefs, Store
        from mmdesk.ui.mainwindow import MainWindow
        from mmdesk.ui.theme import THEME

        app = _qt.qt_app()
        with _ErrCapture() as cap:
            store = Store(Prefs(None))
            win = MainWindow(store, "overview")
            win.resize(1500, 950)
            win.show()
            ids = [getattr(type(v), "view_id", getattr(v, "view_id", "?")) for v in win.views]
            errors = [v.view_id for v in win.views if type(v).__name__ == "_ErrorView"]
            self.assertEqual(errors, [], "pages that failed to build")
            self.assertEqual(ids, EXPECTED_PAGES, "the pages and their order in the navigation")

            def painted_all():
                for vid in ids:
                    win.navigate(vid)
                    yield vid

            async def scenario():
                for vid in ids:                               # disconnected state first
                    win.navigate(vid)
                    await asyncio.sleep(0.05)
                win.connect_demo("bearing_outer")
                # firmware 1.4.0 analyses manually: a capture brings features, spectra and six bands, no diagnosis
                await wait_until(lambda: store.device is not None and store.device.features.get("adxl") is not None,
                                 15)
                await asyncio.sleep(1.5)
                self.assertIsNone(store.device.diag, "no diagnosis while Automatic Diagnostic is off")
                for theme_name in ("dark", "light"):
                    THEME.apply(theme_name, app)
                    for vid in painted_all():
                        await asyncio.sleep(0.6)
                        win.grab()                            # forces a full paint of the page
                # the same pages while Automatic Diagnostic runs (findings, health, alarm banner)
                await store.device.autodiag_start("profile")
                await wait_until(lambda: store.device.diag is not None, 15)
                await asyncio.sleep(1.0)
                for vid in painted_all():
                    await asyncio.sleep(0.4)
                    win.grab()
                await store.device.autodiag_stop()
                await asyncio.sleep(0.5)
                self.assertIsNone(store.device.diag, "Stop clears the findings")
                for k, v in (("units.vel", "in/s"), ("units.acc", "m/s²"), ("units.freq", "CPM"),
                             ("units.temp", "°F")):
                    store.prefs.set(k, v)
                for vid in ids:
                    win.navigate(vid)
                    await asyncio.sleep(0.3)
                    win.grab()
                win.ctx.store.device.link.set_scenario("cavitation")
                await asyncio.sleep(2.0)
                # deleted widgets must not keep theme hooks: remove Test Bench cards, then switch themes
                bench = next((v for v in win.views if getattr(type(v), "view_id", "") == "testbench"), None)
                if bench is not None:
                    win.navigate("testbench")
                    await asyncio.sleep(0.5)
                    for c in list(bench.cards)[:2]:
                        bench.remove_card(c)
                    from mmdesk.ui.views.testbench import default_config
                    bench.add_card(default_config("pdm", "spectrogram"))
                    await asyncio.sleep(0.8)
                    app.processEvents()             # let deleteLater() destroy the removed cards
                    for theme_name in ("light", "dark"):
                        THEME.apply(theme_name, app)
                        await asyncio.sleep(0.2)
                win.navigate("overview")
                await asyncio.sleep(0.5)
                await store.device.close("test")
                await asyncio.sleep(0.3)
                for vid in ids:                               # disconnected again
                    win.navigate(vid)
                    await asyncio.sleep(0.05)
                    win.grab()

            run(scenario(), 180)
            THEME.apply("dark", app)
            win._closing_done = True
            win.close()
        tb = cap.tracebacks()
        self.assertEqual(tb, "", "exceptions while showing pages:\n" + tb[-6000:])


if __name__ == "__main__":
    unittest.main()
