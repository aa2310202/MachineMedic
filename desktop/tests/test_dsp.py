# SPDX-License-Identifier: MIT
"""dsp.py: amplitude conventions (same as the firmware), Welch, band RMS, integration, A-weighting, envelope."""
from __future__ import annotations

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also under python -I
import _qt  # noqa: E402,F401  (paths)
import numpy as np  # noqa: E402

from mmdesk import dsp


def sine(f, a, fs, n, phase=0.3):
    t = np.arange(n) / fs
    return a * np.sin(2 * math.pi * f * t + phase)


class TestSpectra(unittest.TestCase):
    def test_bin_centred_sine_reads_rms(self):
        fs, n = 800.0, 2048
        f = 100 * fs / n                     # exactly on bin 100
        for win in dsp.WINDOWS:
            freqs, amp = dsp.amplitude_spectrum(sine(f, 2.0, fs, n), fs, win)
            k = int(np.argmax(amp))
            self.assertAlmostEqual(freqs[k], f, places=6)
            self.assertAlmostEqual(amp[k], 2.0 / math.sqrt(2), delta=1e-6 if win != "rect" else 1e-9, msg=win)

    def test_flattop_between_bins(self):
        fs, n = 1000.0, 4096
        f = 123.4567
        freqs, amp = dsp.amplitude_spectrum(sine(f, 1.0, fs, n), fs, "flattop")
        self.assertAlmostEqual(amp.max(), 1 / math.sqrt(2), delta=0.003)

    def test_enbw_closed_forms(self):
        self.assertAlmostEqual(dsp.enbw_bins("hann"), 1.5, places=6)
        self.assertAlmostEqual(dsp.enbw_bins("rect"), 1.0, places=6)
        self.assertAlmostEqual(dsp.enbw_bins("flattop"), 3.77, delta=0.01)
        w = dsp.window("hamming", 4096)
        self.assertAlmostEqual(dsp.enbw_bins("hamming"), len(w) * np.sum(w * w) / np.sum(w) ** 2, places=6)

    def test_band_rms_matches_time_rms(self):
        fs, n = 3200.0, 1 << 15
        rng = np.random.default_rng(1)
        x = sine(50, 1.0, fs, n) + sine(333, 0.5, fs, n) + 0.05 * rng.standard_normal(n)
        for win in ("hann", "hamming", "flattop"):
            f, a, segs = dsp.welch(x, fs, nfft=4096, win=win)
            self.assertGreater(segs, 10)
            rms_f = dsp.band_rms(f, a, 1.0, fs / 2, win)
            self.assertAlmostEqual(rms_f, float(np.std(x)), delta=0.02 * np.std(x), msg=win)

    def test_welch_short_input_stays_calibrated(self):
        # shorter than nfft: one segment of the whole input; the peak AND the band RMS stay calibrated
        fs = 800.0
        x = sine(24.6, 0.05, fs, 1600)
        f, a, segs = dsp.welch(x, fs, nfft=2048)
        self.assertEqual(segs, 1)
        self.assertAlmostEqual(f[1], fs / 1600, places=9)
        rms = dsp.band_rms(f, a, 1.0, 400.0)
        self.assertAlmostEqual(rms, 0.05 / math.sqrt(2), delta=0.01 * 0.05 / math.sqrt(2))
        v = dsp.band_rms(f, dsp.acc_to_vel_spectrum(f, a, 10.0, 400.0), 10.0, 400.0)
        self.assertAlmostEqual(v, 0.05 / math.sqrt(2) * dsp.G_MMS2 / (2 * math.pi * 24.6), delta=0.03)

    def test_velocity_from_acceleration(self):
        # 1 g RMS at 159.15 Hz -> v = 9806.65 / (2 pi 159.15) = 9.807 mm/s RMS
        f0 = 1000.0 / (2 * math.pi)
        freqs = np.array([0.0, 5.0, f0, 2000.0])
        a = np.array([1.0, 1.0, 1.0, 1.0])
        v = dsp.acc_to_vel_spectrum(freqs, a, 10.0, 1000.0)
        self.assertEqual(v[0], 0.0)
        self.assertEqual(v[1], 0.0)            # below vib.lo
        self.assertEqual(v[3], 0.0)            # above vib.hi
        self.assertAlmostEqual(v[2], 9.80665, places=3)

    def test_integration_of_a_sine(self):
        fs, n, f, ag = 800.0, 8000, 25.0, 0.1     # 0.1 g peak at 25 Hz
        x = sine(f, ag, fs, n)
        v = dsp.integrate(x, fs, 10.0, 400.0, scale=dsp.G_MMS2)
        expect_peak = ag * dsp.G_MMS2 / (2 * math.pi * f)
        self.assertAlmostEqual(float(np.max(np.abs(v[500:-500]))), expect_peak, delta=0.01 * expect_peak)

    def test_a_weighting(self):
        self.assertAlmostEqual(20 * math.log10(dsp.a_weight_lin(np.array([1000.0]))[0]), 0.0, places=6)
        self.assertAlmostEqual(20 * math.log10(dsp.a_weight_lin(np.array([100.0]))[0]), -19.1, delta=0.1)
        self.assertAlmostEqual(20 * math.log10(dsp.a_weight_lin(np.array([10000.0]))[0]), -2.5, delta=0.1)

    def test_db_spl_and_dba(self):
        fs, n = 32000.0, 1 << 15
        p = sine(1000.0, 1.0 * math.sqrt(2), fs, n)      # 1 Pa RMS = 94 dB SPL
        self.assertAlmostEqual(dsp.db_spl(float(np.std(p))), 93.98, delta=0.02)
        f, a, _ = dsp.welch(p, fs, nfft=8192)
        self.assertAlmostEqual(dsp.dba_from_spectrum(f, a), 93.98, delta=0.1)
        bands = dsp.octave_bands(f, a)
        self.assertAlmostEqual(bands[dsp.OCTAVE_CENTRES.index(1000)], 93.98, delta=0.1)

    def test_envelope_finds_modulation(self):
        fs, n = 8000.0, 1 << 15
        t = np.arange(n) / fs
        x = (1 + 0.8 * np.sin(2 * math.pi * 37.0 * t)) * np.sin(2 * math.pi * 1500.0 * t)
        env = dsp.envelope(x, fs, 1000.0, 2000.0)
        f, a, _ = dsp.welch(env, fs, nfft=8192)
        pk = dsp.find_peaks(f, a, 1, fmin=5.0)
        self.assertAlmostEqual(pk[0][0], 37.0, delta=0.5)

    def test_find_peaks_interpolates(self):
        fs, n = 1000.0, 4096
        x = sine(123.4, 1.0, fs, n) + sine(250.0, 0.3, fs, n)
        f, a = dsp.amplitude_spectrum(x, fs)
        pk = dsp.find_peaks(f, a, 2)
        self.assertAlmostEqual(pk[0][0], 123.4, delta=0.05)
        self.assertAlmostEqual(pk[1][0], 250.0, delta=0.05)

    def test_stats(self):
        fs, n = 1000.0, 10000
        x = 1.0 + sine(10, 2.0, fs, n)
        s = dsp.stats(x)
        self.assertAlmostEqual(s.mean, 1.0, places=6)
        self.assertAlmostEqual(s.rms, 2 / math.sqrt(2), places=3)
        self.assertAlmostEqual(s.crest, math.sqrt(2), places=3)
        self.assertAlmostEqual(s.kurtosis, 1.5, places=2)        # sine
        g = np.random.default_rng(3).standard_normal(200000)
        self.assertAlmostEqual(dsp.stats(g).kurtosis, 3.0, delta=0.05)

    def test_spectrogram_shape(self):
        fs = 8000.0
        x = sine(1000.0, 1.0, fs, 8000)
        t, f, A = dsp.spectrogram(x, fs, nfft=512)
        self.assertEqual(A.shape, (len(t), 257))
        self.assertAlmostEqual(f[np.argmax(A.mean(axis=0))], 1000.0, delta=fs / 512)


if __name__ == "__main__":
    unittest.main()
