# SPDX-License-Identifier: MIT
"""The Test Bench page end to end with a scripted device (tests/fakelink.py): live streaming of several sensors,
measurements, reference, layout persistence and migration, the old-firmware fallback, and the spectrum
conventions (plain g = peak amplitude, the 0 Hz line = the mean, i.e. gravity)."""
from __future__ import annotations

import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also under python -I
import _qt  # noqa: E402
from _qt import make_context, run, wait_until  # noqa: E402

import numpy as np  # noqa: E402

from fakelink import FakeLink  # noqa: E402
from mmdesk.device import Device  # noqa: E402


class TestTestBench(unittest.TestCase):
    def setUp(self):
        _qt.qt_app()

    def test_bench_live_and_measure(self):
        from mmdesk.ui.views.testbench import TestBenchView, default_config, preset_cards
        store, ctx = make_context()
        view = TestBenchView(ctx)
        view.resize(1300, 900)
        view.show()
        self.assertEqual(len(view.cards), 4)               # first-run preset: both accelerometers, time + spectrum
        dev = Device(FakeLink(multi=True))
        store.set_device(dev)
        run(dev.open())
        view.is_shown = True
        view.on_show()
        run(wait_until(lambda: dev.streaming is not None and set(dev.streaming.names) == {"adxl", "imu"}, 5))
        run(asyncio.sleep(1.2))
        # live cards drew something
        for c in view.cards:
            self.assertTrue(c.info.text(), c.title.text())
        spec = view.cards[1]
        self.assertIn("peaks 24.", spec.info.text())       # the fake machine's 24.6 Hz line ...
        self.assertNotIn(",", spec.info.text().split("peaks")[1])   # ... and no noise peaks labelled
        # add a mic card -> the stream follows
        view.add_card(default_config("xmic", "spectrum"))
        run(wait_until(lambda: dev.streaming is not None and "xmic" in dev.streaming.names, 5))
        # every view type renders without errors
        for v in ("time", "spectrum", "spectrogram", "envelope", "stats"):
            for s, ch in (("adxl", "xyz"), ("adxl", "mag"), ("xmic", "p")):
                view.add_card(default_config(s, v, ch))
        view.add_card(default_config("device", "values"))
        run(asyncio.sleep(1.0))
        for c in view.cards:
            self.assertNotIn("Could not draw", c.info.text(), c.title.text())
        # measure 1 s
        view.dur.setValue(1.0)
        view._on_measure()
        run(wait_until(lambda: view.mode == "measured", 25), 40)
        rec = view.recording
        self.assertIsNotNone(rec, f"mode={view.mode} toasts={ctx.toasts}")
        self.assertEqual(set(rec.sensors), {"adxl", "imu", "xmic"})
        self.assertEqual(len(rec.sensors["adxl"].data), 800)
        # the stream is released after a measurement (the device resumes its analysis)
        run(wait_until(lambda: dev.streaming is None, 5))
        for c in view.cards:
            self.assertNotIn("Could not draw", c.info.text())
        view._pin_reference()
        self.assertIsNotNone(view.reference)
        view._back_to_live()
        run(wait_until(lambda: dev.streaming is not None, 5))
        # layout persisted
        view._save_layout()
        lay = ctx.prefs.get("testbench.layout")
        self.assertEqual(len(lay["cards"]), len(view.cards))
        # presets
        cols, cfgs = preset_cards(1)
        self.assertEqual({c["sensor"] for c in cfgs}, {"xmic", "pdm"})
        view.is_shown = False
        view.on_hide()
        run(wait_until(lambda: dev.streaming is None, 5))
        run(dev.close())
        view.close()

    def test_spectrum_reads_plain_g_with_gravity_at_0_hz(self):
        """Default spectrum card: axis "Acceleration (g)", the 0 Hz line = gravity (1 g on Z), and a line reads like
        the waveform (peak): the fake machine vibrates +-0.05 g at 24.6 Hz on Z."""
        import math
        from mmdesk.ui.views.testbench import TestBenchView, default_config
        store, ctx = make_context()
        view = TestBenchView(ctx)
        for c in list(view.cards):
            view.remove_card(c)
        cfg = default_config("adxl", "spectrum", "z")
        cfg["win"] = "flattop"                     # amplitude-accurate between bins
        cfg["nfft"] = 512
        card = view.add_card(cfg)
        self.assertEqual(card.cfg["quantity"], "acc")
        self.assertEqual(card.cfg["amp"], "peak")
        dev = Device(FakeLink(multi=True))
        store.set_device(dev)
        run(dev.open())
        view.is_shown = True
        view.on_show()
        run(wait_until(lambda: view.hub.buffer("adxl") is not None and view.hub.buffer("adxl").seconds() > 2.0, 8))

        def read():
            card.refresh_live(view.hub, 1e9, force=True)
            f, y = card.plot.curve.getData()
            k = int(np.argmin(np.abs(f - 24.6)))
            return f, y, float(y[max(0, k - 3):k + 4].max())

        f, y, line = read()
        self.assertEqual(f[0], 0.0)
        self.assertAlmostEqual(float(y[0]), 1.0, delta=0.02)            # gravity
        self.assertLess(float(y[1:6].max()), 0.01)                       # no windowed DC smeared next to it
        self.assertAlmostEqual(line, 0.05, delta=0.005)                  # peak = the waveform's +-0.05 g
        self.assertEqual(card.plot._y_label, "Acceleration (g)")
        self.assertIn("DC 1.0", card.info.text())
        card._set("amp", "rms")
        f, y, line = read()
        self.assertAlmostEqual(line, 0.05 / math.sqrt(2), delta=0.004)
        self.assertAlmostEqual(float(y[0]), 1.0, delta=0.02)             # DC is the same in every convention
        self.assertEqual(card.plot._y_label, "Acceleration (g RMS)")
        card._set("show_dc", False)
        f, y, line = read()
        self.assertLess(float(y[0]), 0.01)
        view.on_hide()
        run(dev.close())

    def _bench_with_card(self, cfg):
        from mmdesk.ui.views.testbench import TestBenchView
        store, ctx = make_context()
        view = TestBenchView(ctx)
        view.resize(1300, 900)
        for c in list(view.cards):
            view.remove_card(c)
        card = view.add_card(cfg)
        dev = Device(FakeLink(multi=True))
        store.set_device(dev)
        run(dev.open())
        view.show()
        view.is_shown = True
        view.on_show()
        run(wait_until(lambda: view.hub.buffer(cfg["sensor"]) is not None
                       and view.hub.buffer(cfg["sensor"]).seconds() > 2.5, 8))
        return store, ctx, view, card, dev

    @staticmethod
    def _table(card) -> list[list[str]]:
        t = card.table
        return [[t.item(r, c).text() if t.item(r, c) else "" for c in range(t.columnCount())]
                for r in range(t.rowCount())]

    def test_peak_labels_and_table_give_exact_amplitudes(self):
        """The user's complaint: the live spectrum showed a peak's frequency but not its amplitude."""
        import pyqtgraph as pg
        from mmdesk.ui.views.testbench import default_config
        cfg = default_config("adxl", "spectrum", "z")
        cfg.update(win="flattop", nfft=512)
        store, ctx, view, card, dev = self._bench_with_card(cfg)
        card.refresh_live(view.hub, 1e9, force=True)
        texts = [it.toPlainText() for it in card.plot._peak_items if isinstance(it, pg.TextItem)]
        line = next(t for t in texts if "Hz" in t and "DC" not in t)
        freq_txt, amp_txt = line.split("\n")
        self.assertIn("24.", freq_txt)
        self.assertAlmostEqual(float(amp_txt.split()[0]), 0.05, delta=0.005)      # +-0.05 g swing -> 0.05 g
        self.assertTrue(any(t.startswith("DC 1.0") for t in texts))
        self.assertTrue(card.table.isVisibleTo(card))
        rows = self._table(card)
        peak = next(r for r in rows if r[0] == "Peak 1")
        self.assertAlmostEqual(float(peak[-1]), 0.05, delta=0.005)
        dc = next(r for r in rows if r[0] == "DC")
        self.assertAlmostEqual(float(dc[-1]), 1.0, delta=0.02)
        # pin a cursor on the line: cursor, 2X and 3X rows with exact values
        card.plot.set_cursor(24.6)
        rows = self._table(card)
        cur = next(r for r in rows if r[0] == "Cursor")
        self.assertAlmostEqual(float(cur[-1]), 0.05, delta=0.005)
        self.assertTrue(any(r[0] == "Cursor 2X" for r in rows))
        self.assertLess(float(next(r for r in rows if r[0] == "Cursor 2X")[-1]), 0.005)
        n_rows, h = len(rows), card.table.height()
        card.plot.set_cursor(None)
        rows = self._table(card)
        self.assertEqual(len(rows), n_rows, "unpinning the cursor keeps the rows: nothing jumps")
        self.assertEqual(card.table.height(), h)
        self.assertEqual(next(r for r in rows if r[0] == "Cursor")[-1], "—")
        card._set("table", False)
        self.assertFalse(card.table.isVisibleTo(card))
        view.on_hide()
        run(dev.close())

    def test_table_and_card_keep_their_size_while_the_data_changes(self):
        """The user's complaint: the table grew and shrank with the number of peaks found in each live update,
        which moved the plot and every card below it."""
        from mmdesk.ui.views import testbench as tb
        from mmdesk.ui.views.testbench import default_config
        store, ctx, view, card, dev = self._bench_with_card(default_config("adxl", "spectrum", "z"))
        card.refresh_live(view.hub, 1e9, force=True)
        names = [r[0] for r in self._table(card)]
        self.assertEqual(names, ["DC", "Peak 1", "Peak 2", "Peak 3", "Cursor", "Cursor 2X", "Cursor 3X"])
        run(asyncio.sleep(0.05))
        size0 = (card.table.height(), card.minimumHeight(), card.minimumSizeHint().width(), card.plot.height())
        real = tb.dsp.find_peaks
        lines = [(24.6, 0.05), (49.2, 0.01), (73.8, 0.005)]
        try:
            for i, k in enumerate((0, 1, 3, 2, 3, 0)):        # how many lines each update finds
                tb.dsp.find_peaks = lambda *a, k=k, **kw: lines[:k]
                if i == 3:
                    card.plot.set_cursor(24.6)                 # pin ...
                if i == 5:
                    card.plot.set_cursor(None)                 # ... and unpin a cursor on the way
                card.refresh_live(view.hub, 1e9 + 10 * (i + 1), force=True)
                run(asyncio.sleep(0.02))
                self.assertEqual([r[0] for r in self._table(card)], names, f"update {i}")
                peaks = [r for r in self._table(card) if r[0].startswith("Peak")]
                self.assertEqual(sum(1 for r in peaks if r[-1] != "—"), k)
                size = (card.table.height(), card.minimumHeight(), card.minimumSizeHint().width(), card.plot.height())
                self.assertEqual(size, size0, f"update {i}: table / card / plot size changed")
        finally:
            tb.dsp.find_peaks = real
        self.assertIn("Δf", card.info.text())
        view.on_hide()
        run(dev.close())

    def test_six_band_card(self):
        """0.05 g (peak) at 24.6 Hz = 0.0354 g RMS -> 9806.65*0.0354/(2*pi*24.6) = 2.24 mm/s RMS, all in band 1X."""
        import math
        from mmdesk.ui.views.testbench import default_config
        cfg = default_config("adxl", "bands", "z")
        cfg.update(win="hann", nfft=2048, avg=1)
        store, ctx, view, card, dev = self._bench_with_card(cfg)
        view.speed_hz = lambda: 24.6
        card.refresh_live(view.hub, 1e9, force=True)
        rows = self._table(card)
        self.assertEqual([r[0] for r in rows], ["Sub-sync", "1X", "2X", "3X", "4-10X", ">10X"])
        one = next(r for r in rows if r[0] == "1X")
        expect = 0.05 / math.sqrt(2) * 9806.65 / (2 * math.pi * 24.6)
        self.assertAlmostEqual(float(one[3]), expect, delta=0.03 * expect)
        self.assertTrue(one[4].startswith("99") or one[4].startswith("100"))
        self.assertIn("24.", one[5])
        self.assertIn("1X", card.info.text())
        view.speed_hz = lambda: None
        card.refresh_live(view.hub, 1e9, force=True)
        self.assertIn("No running speed", card.info.text())
        self.assertFalse(card.table.isVisibleTo(card))
        view.on_hide()
        run(dev.close())

    def test_acquisition_change_restarts_the_stream(self):
        from mmdesk.ui.views.testbench import default_config
        store, ctx, view, card, dev = self._bench_with_card(default_config("adxl", "time", "z"))
        link = dev.link
        n0 = len(link.lines)
        r = run(dev.set("adxl.odr", 400))
        self.assertTrue(r.get("ok"))
        run(wait_until(lambda: any(line.endswith("stream off") for line in link.lines[n0:]), 5))
        run(wait_until(lambda: any(" stream " in line and "off" not in line for line in link.lines[n0:]), 5))
        self.assertIsNotNone(dev.streaming)
        view.on_hide()
        run(dev.close())

    def test_old_layout_velocity_spectra_become_acceleration(self):
        from mmdesk.ui.views.testbench import TestBenchView, default_config
        store, ctx = make_context()
        old = default_config("imu", "spectrum", "z")
        old["quantity"] = "vel"
        ctx.prefs.set("testbench.layout", {"columns": 2, "cards": [old]})          # v1: no "version"
        view = TestBenchView(ctx)
        self.assertEqual(view.cards[0].cfg["quantity"], "acc")
        view._save_layout()
        self.assertEqual(ctx.prefs.get("testbench.layout")["version"], 2)

    def test_bench_with_old_firmware_follows_focus(self):
        from mmdesk.ui.views.testbench import TestBenchView
        store, ctx = make_context()
        view = TestBenchView(ctx)
        dev = Device(FakeLink(multi=False))
        store.set_device(dev)
        run(dev.open())
        view.is_shown = True
        view.on_show()
        run(wait_until(lambda: dev.streaming is not None, 5))
        self.assertEqual(dev.streaming.names, ["adxl"])
        self.assertIn("one sensor at a time", view.notice.text())
        imu_card = next(c for c in view.cards if c.cfg["sensor"] == "imu")
        view._on_card_focus(imu_card)
        run(wait_until(lambda: dev.streaming is not None and dev.streaming.names == ["imu"], 5))
        view.on_hide()
        run(dev.close())


if __name__ == "__main__":
    unittest.main()
