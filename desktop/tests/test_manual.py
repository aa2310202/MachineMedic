# SPDX-License-Identifier: MIT
"""Manual-analysis foundations: the six-band maths (bands.py), the Measurement setup panel (setup_panel.py) and the
device's Automatic Diagnostic state (device.py: HELLO / EVENT / replies, older firmware)."""
from __future__ import annotations

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also under python -I
import _qt  # noqa: E402
from _qt import make_context, run, wait_until  # noqa: E402

import numpy as np  # noqa: E402

from mmdesk import bands as six  # noqa: E402
from mmdesk import dsp  # noqa: E402


def line_spectrum(f1: float, lines: dict[float, float], df: float = 0.25, fmax: float = 400.0):
    """Velocity spectrum (mm/s RMS per bin) with single-bin lines at the given orders of f1."""
    freqs = np.arange(0, fmax + df / 2, df)
    v = np.zeros_like(freqs)
    for order, amp in lines.items():
        v[int(round(order * f1 / df))] = amp
    return freqs, v


class TestSixBands(unittest.TestCase):
    def test_lines_land_in_their_bands(self):
        f1 = 25.0
        freqs, v = line_spectrum(f1, {1.0: 4.0, 2.0: 2.0, 5.0: 1.0, 0.5: 0.5, 12.0: 0.25})
        b = six.compute(freqs, v, f1, six.DEFAULT_EDGES, 1000.0, enbw=1.0)
        self.assertEqual([x.name for x in b], list(six.BAND_NAMES))
        expect = [0.5, 4.0, 2.0, 0.0, 1.0, 0.25]
        for band, e in zip(b, expect):
            self.assertAlmostEqual(band.rms, e, places=9, msg=band.name)
        self.assertAlmostEqual(b[1].peak_hz, 25.0, places=6)
        self.assertAlmostEqual(b[1].peak_amp, 4.0)
        self.assertAlmostEqual(b[1].peak_order(f1), 1.0)
        tot = sum(e * e for e in expect)
        self.assertAlmostEqual(b[1].pct, 100 * 16 / tot, places=6)
        self.assertAlmostEqual(six.total_rms(b), math.sqrt(tot))
        self.assertEqual(b[0].range_label, "0.2-0.8X")
        self.assertEqual(b[5].range_label, ">10.2X")
        self.assertAlmostEqual(b[5].hi_hz, 400.0)            # spectrum end < vib.hi

    def test_enbw_and_band_rms_match_time_rms(self):
        fs, n, f1 = 800.0, 1 << 14, 24.6
        t = np.arange(n) / fs
        a = 0.05 * np.sin(2 * math.pi * f1 * t) + 0.02 * np.sin(2 * math.pi * 2 * f1 * t)    # g
        f, amp, _ = dsp.welch(a, fs, nfft=4096, win="hann")
        b = six.from_acc_spectrum(f, amp, f1, None, win="hann")
        v1 = 0.05 / math.sqrt(2) * dsp.G_MMS2 / (2 * math.pi * f1)
        v2 = 0.02 / math.sqrt(2) * dsp.G_MMS2 / (2 * math.pi * 2 * f1)
        self.assertAlmostEqual(b[1].rms, v1, delta=0.01 * v1)
        self.assertAlmostEqual(b[2].rms, v2, delta=0.02 * v2)
        self.assertAlmostEqual(b[1].peak_hz, f1, delta=0.1)

    def test_line_reads_its_rms_between_bins_and_band6_stops_at_045_fs(self):
        """As the firmware (dsp::bandRmsPeak): a line half-way between two bins reads its RMS (the largest bin
        alone would read 15 % low with a Hann window), and the bands end at 0.45 fs (kTopFrac)."""
        fs, n, f1 = 800.0, 4096, 24.6
        df = fs / n
        f_tone = 2 * f1 + 0.5 * df                       # worst case: the tone between two bins
        t = np.arange(4 * n) / fs
        f, amp, _ = dsp.welch(0.03 * np.sin(2 * math.pi * f_tone * t), fs, nfft=n, win="hann")
        b = six.from_acc_spectrum(f, amp, f1, None, win="hann", fs=fs)
        v = 0.03 / math.sqrt(2) * dsp.G_MMS2 / (2 * math.pi * f_tone)
        self.assertAlmostEqual(b[2].peak_amp, v, delta=0.01 * v)
        self.assertAlmostEqual(b[2].rms, v, delta=0.01 * v)
        self.assertAlmostEqual(b[2].peak_hz, f_tone, delta=0.1 * df)
        self.assertAlmostEqual(b[5].hi_hz, 0.45 * fs)
        f, amp, _ = dsp.welch(0.03 * np.sin(2 * math.pi * 380.0 * t), fs, nfft=n, win="hann")
        b = six.from_acc_spectrum(f, amp, f1, None, win="hann", fs=fs)
        self.assertLess(six.total_rms(b), 1e-3, "a line above 0.45 fs is in no band")

    def test_band_below_the_velocity_band_is_null_as_on_the_device(self):
        """Firmware: a band without a bin in vib.lo..top is null; a band reaching into it counts from vib.lo."""
        fs, n, f1 = 800.0, 4096, 10.0                   # 600 RPM: band 1 (2-8 Hz) lies below vib.lo = 10 Hz
        t = np.arange(4 * n) / fs
        f, amp, _ = dsp.welch(0.05 * np.sin(2 * math.pi * 1.5 * f1 * t), fs, nfft=n, win="hann")
        b = six.from_acc_spectrum(f, amp, f1, None, win="hann", fs=fs)
        self.assertIsNone(b[0].rms)
        self.assertIsNone(b[0].pct)
        self.assertIsNotNone(b[1].rms)                   # 1X band 8-12 Hz: its bins from 10 Hz
        v = 0.05 / math.sqrt(2) * dsp.G_MMS2 / (2 * math.pi * 1.5 * f1)
        self.assertAlmostEqual(b[2].rms, v, delta=0.01 * v)   # the 1.5X line in band 3 (1.2-2.2X)
        self.assertAlmostEqual(b[2].pct, 100.0, delta=1.0)

    def test_custom_edges_and_no_speed(self):
        freqs, v = line_spectrum(20.0, {1.0: 1.0, 1.5: 3.0})
        b = six.compute(freqs, v, 20.0, (0.2, 0.8, 1.2, 1.7, 3.0, 9.0), 1000.0, enbw=1.0)
        self.assertAlmostEqual(b[2].rms, 3.0)                # 1.5X now in band 3 (1.2-1.7X)
        self.assertIsNone(six.compute(freqs, v, None))
        self.assertIsNone(six.compute(freqs, v, 0.0))

    def test_from_features_firmware_shape(self):
        feat = {"src": "adxl", "bands": {"edges": [0.2, 0.8, 1.2, 2.2, 3.8, 10.2], "hiHz": 1000, "f1": 24.6,
                                         "unit": "mm/s"},
                "axes": {"z": {"bands": [[0.1, 10.0, 0.05], [2.3, 24.6, 2.2], [0.4, 49.2, 0.3], [0.1, None, None],
                                         [0.2, 98.4, 0.1], [None, None, None]]}}}
        b = six.from_features(feat, "z")
        self.assertAlmostEqual(b[1].rms, 2.3)
        self.assertAlmostEqual(b[1].lo_hz, 0.8 * 24.6)
        self.assertIsNone(b[5].rms)
        self.assertIsNone(b[3].peak_hz)
        self.assertIsNone(six.from_features(feat, "x"))
        self.assertIsNone(six.from_features({"src": "adxl"}, "z"))


class TestSetupPanelAndAutodiag(unittest.TestCase):
    def setUp(self):
        _qt.qt_app()

    def test_setup_panel_edits_device_settings(self):
        from mmdesk.device import Device
        from mmdesk.sim import SimLink
        from mmdesk.ui.setup_panel import SetupPanel, derived_text
        store, ctx = make_context()
        panel = SetupPanel(ctx, ("adxl", "analysis", "bands", "speed"))
        self.assertIn("Connect", panel.note.text())
        dev = Device(SimLink("healthy"))
        store.set_device(dev)
        run(dev.open())
        run(wait_until(lambda: "adxl.odr" in panel._editors, 3))
        cb = panel._editors["adxl.odr"]
        i = cb.findData(400)
        self.assertGreaterEqual(i, 0)
        cb.setCurrentIndex(i)
        cb.activated.emit(i)
        run(wait_until(lambda: dev.settings.get("adxl.odr") == "400", 5))
        self.assertIn("fs 400 Hz", derived_text(dev, "adxl"))
        self.assertIn("record", derived_text(dev, "adxl"))
        sp = panel._editors["vib.hi"]
        sp.setValue(9999.0)                                   # above the firmware range: clamped by the spinbox
        sp.editingFinished.emit()
        run(wait_until(lambda: float(dev.settings.get("vib.hi", 0)) == sp.maximum(), 5))
        run(dev.close())

    def test_autodiag_state_from_hello_events_and_old_firmware(self):
        from fakelink import FakeLink
        from mmdesk.device import Device, DeviceError
        store, ctx = make_context()
        seen = []
        store.autodiag.connect(seen.append)
        dev = Device(FakeLink(multi=True))                    # 1.3-style HELLO: no "autodiag"
        store.set_device(dev)
        run(dev.open())
        self.assertFalse(dev.autodiag["supported"])
        self.assertTrue(dev.diagnosing)                       # old firmware always diagnoses
        with self.assertRaises(DeviceError):
            run(dev.autodiag_start("auto"))
        # 1.4.0 behaviour by events / replies
        dev._on_event({"t": "event", "ev": "autodiag", "on": True, "setup": "profile"})
        self.assertEqual(dev.autodiag, {"supported": True, "on": True, "setup": "profile"})
        dev.diag = {"findings": []}
        dev._on_event({"t": "event", "ev": "autodiag", "on": False, "setup": "auto"})
        self.assertFalse(dev.diagnosing)
        self.assertIsNone(dev.diag)
        self.assertGreaterEqual(len(seen), 2)
        run(dev.close())


if __name__ == "__main__":
    unittest.main()
