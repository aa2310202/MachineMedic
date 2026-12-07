# SPDX-License-Identifier: MIT
"""Six-band method: the velocity energy of a spectrum in six bands relative to the running speed (1X).

A manual-analysis aid: which band holds the energy points the analyst to a family of faults (the hints below are a
reference, not a diagnosis).  Firmware 1.4.0 computes the bands itself and sends them in FEATURES
(``bands`` + ``axes.<a>.bands``); :func:`for_axis` uses those and falls back to computing them here from the
acceleration spectrum with the same maths (older firmware, raw streams in the Test Bench):

    band RMS   = sqrt( sum(v_k^2) / ENBW )   over bins with  e_i * f1 <= f_k < e_(i+1) * f1
    band peak  = the band's largest bin: frequency log-parabola interpolated, amplitude = the line's RMS
                 sqrt( sum(v_k^2) / ENBW ) over that bin +- ceil(ENBW) bins inside the band
    band 6     = e5 * f1 .. top, top = min(vib.hi, 0.45 fs) (the firmware's usable bandwidth), inclusive

with ``v`` the velocity spectrum (mm/s RMS per bin, zero outside vib.lo .. top) and ``ENBW`` the window's
equivalent noise bandwidth in bins (``dsp::bandRmsPeak`` and ``sixBands`` in the firmware's VibrationAnalyzer).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

import numpy as np

from . import dsp

DEFAULT_EDGES: tuple[float, ...] = (0.2, 0.8, 1.2, 2.2, 3.8, 10.2)
EDGE_KEYS = tuple(f"band.e{i}" for i in range(6))
BAND_NAMES = ("Sub-sync", "1X", "2X", "3X", "4-10X", ">10X")
BAND_HINTS = (
    "Oil whirl / whip, belt frequencies, rub, cage defect (FTF)",
    "Unbalance, eccentricity, bent shaft, resonance near running speed",
    "Misalignment, mechanical looseness (incl. 1.5X), cracked shaft",
    "Misalignment and looseness harmonics, 3-blade / 3-vane pass",
    "Looseness series, blade / vane pass, bearing defect frequencies (BPFO, BPFI, BSF), low gear mesh",
    "Bearing wear, gear mesh, flow noise and cavitation (up to the accelerometer bandwidth)",
)
WINDOW_BY_INDEX = ("hann", "hamming", "blackman", "flattop", "rect")      # setting fft.win order


@dataclass
class Band:
    index: int                 # 0..5
    lo_order: float
    hi_order: float | None     # None: the last band runs to vib.hi
    lo_hz: float | None
    hi_hz: float | None
    rms: float | None          # mm/s RMS
    peak_hz: float | None
    peak_amp: float | None     # mm/s RMS of the band's largest line
    pct: float | None = None   # share of the six-band energy, %

    @property
    def name(self) -> str:
        return BAND_NAMES[self.index] if 0 <= self.index < len(BAND_NAMES) else f"B{self.index + 1}"

    @property
    def hint(self) -> str:
        return BAND_HINTS[self.index] if 0 <= self.index < len(BAND_HINTS) else ""

    @property
    def range_label(self) -> str:
        lo = _ord(self.lo_order)
        return f"{lo}-{_ord(self.hi_order)}X" if self.hi_order is not None else f">{lo}X"

    def peak_order(self, f1: float | None) -> float | None:
        if self.peak_hz is None or not f1:
            return None
        return self.peak_hz / f1


def _ord(v: float | None) -> str:
    if v is None:
        return ""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return s


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _with_pct(bands: list[Band]) -> list[Band]:
    tot = sum((b.rms or 0.0) ** 2 for b in bands)
    for b in bands:
        b.pct = (100.0 * (b.rms or 0.0) ** 2 / tot) if tot > 0 and b.rms is not None else None
    return bands


# ------------------------------------------------------------------ edges ---
def edges_from(dev) -> tuple[float, ...]:
    """The device's band edges (settings band.e0..e5; defaults when absent), sorted."""
    out = []
    for key, default in zip(EDGE_KEYS, DEFAULT_EDGES):
        v = _num(dev.get_value(key)) if dev is not None else None
        out.append(v if v is not None and v > 0 else default)
    return tuple(sorted(out))


def window_name(dev) -> str:
    try:
        i = int(dev.get_value("fft.win")) if dev is not None else 0
    except (TypeError, ValueError):
        i = 0
    return WINDOW_BY_INDEX[i] if 0 <= i < len(WINDOW_BY_INDEX) else "hann"


def vel_band(dev) -> tuple[float, float]:
    lo = _num(dev.get_value("vib.lo")) if dev is not None else None
    hi = _num(dev.get_value("vib.hi")) if dev is not None else None
    return (lo if lo and lo > 0 else 10.0), (hi if hi and hi > 0 else 1000.0)


# ---------------------------------------------------------------- compute ---
TOP_FRAC = 0.45          # the firmware's usable bandwidth as a fraction of the sample rate (kTopFrac)


def compute(freqs: np.ndarray, vel: np.ndarray, f1: float | None, edges: Sequence[float] = DEFAULT_EDGES,
            hi_hz: float = 1000.0, enbw: float = 1.5, fs: float | None = None,
            lo_hz: float = 0.0) -> list[Band] | None:
    """Six bands of a velocity spectrum (mm/s RMS per bin).  None without a running speed or spectrum.

    ``hi_hz`` / ``lo_hz`` are vib.hi / vib.lo: a band only counts the bins of the velocity band, and a band with
    none of them is None (the firmware's null); with the sample rate ``fs`` the top is also 0.45 fs."""
    f1 = _num(f1)
    if not f1 or f1 <= 0 or freqs is None or len(freqs) < 4 or len(vel) != len(freqs):
        return None
    e = sorted(float(x) for x in edges)[:6]
    if len(e) < 6:
        e = list(DEFAULT_EDGES)
    freqs = np.asarray(freqs, float)
    vel = np.asarray(vel, float)
    fmax = float(freqs[-1])
    top = min(float(hi_hz), fmax)
    fs = _num(fs)
    if fs and fs > 0:
        top = min(top, TOP_FRAC * fs)
    df = float(freqs[1] - freqs[0])
    tol = 1e-4 * df                               # the firmware's ceil(e * f1 / df - 1e-4)
    g = max(1, math.ceil(enbw - 1e-9))            # ceilEnbw: bins on each side of a line
    e_div = max(enbw, 1e-9)
    out: list[Band] = []
    for i in range(6):
        lo = e[i] * f1
        hi = e[i + 1] * f1 if i < 5 else top
        if i == 5 and hi <= lo:
            hi = lo
        m = (freqs > 0) & (freqs >= lo - tol) & (freqs >= lo_hz - tol) & (freqs <= top + tol)
        m &= (freqs < hi - tol) if i < 5 else (freqs <= hi + tol)
        rms = None
        pk_hz = pk_amp = None
        if lo < top and m.any():
            idxs = np.nonzero(m)[0]
            sel = vel[idxs]
            rms = float(math.sqrt(float(np.sum(sel * sel)) / e_div))
            idx = int(idxs[int(np.argmax(sel))])
            if vel[idx] > 0:
                pk_hz = float(freqs[idx])
                a, b, c = (float(vel[j]) for j in (idx - 1, idx, idx + 1)) if 0 < idx < len(vel) - 1 else (0, 0, 0)
                if a > 0 and b > 0 and c > 0:     # log-parabolic (Gaussian) interpolation, as logParabola()
                    y0, y1, y2 = math.log(a), math.log(b), math.log(c)
                    den = y0 - 2 * y1 + y2
                    if den < 0:
                        pk_hz = float(freqs[idx] + df * max(-0.5, min(0.5, 0.5 * (y0 - y2) / den)))
                j0, j1 = max(int(idxs[0]), idx - g), min(int(idxs[-1]), idx + g)
                seg = vel[j0:j1 + 1]
                pk_amp = float(math.sqrt(float(np.sum(seg * seg)) / e_div))    # the line's RMS, not one bin
        out.append(Band(i, e[i], e[i + 1] if i < 5 else None, lo, hi if hi > lo else None, rms, pk_hz, pk_amp))
    return _with_pct(out)


def from_acc_spectrum(freqs: np.ndarray, acc_g: np.ndarray, f1: float | None, dev=None,
                      edges: Sequence[float] | None = None, win: str | None = None,
                      fs: float | None = None) -> list[Band] | None:
    """Bands from an acceleration spectrum (g RMS per bin), with the device's vib.lo/hi, window and edges.
    ``fs``: the capture's sample rate (caps the bands at 0.45 fs as the firmware does); None = no cap."""
    lo, hi = vel_band(dev)
    fs = _num(fs)
    if fs and fs > 0:
        hi = min(hi, TOP_FRAC * fs)
    vel = dsp.acc_to_vel_spectrum(np.asarray(freqs, float), np.asarray(acc_g, float), lo, hi)
    return compute(np.asarray(freqs, float), vel, f1, edges if edges is not None else edges_from(dev), hi,
                   dsp.enbw_bins(win or window_name(dev)), fs, lo)


def from_features(feat: dict | None, axis: str) -> list[Band] | None:
    """Firmware 1.4.0 FEATURES: top-level ``bands`` {edges, hiHz, f1} + ``axes.<axis>.bands`` [[rms, pkHz, pkAmp]]."""
    if not isinstance(feat, dict):
        return None
    meta = feat.get("bands")
    ax = ((feat.get("axes") or {}).get(axis) or {}) if isinstance(feat.get("axes"), dict) else {}
    rows = ax.get("bands") if isinstance(ax, dict) else None
    if not isinstance(meta, dict) or not isinstance(rows, list) or len(rows) < 6:
        return None
    edges = [(_num(x) or d) for x, d in zip(meta.get("edges") or DEFAULT_EDGES, DEFAULT_EDGES)]
    f1 = _num(meta.get("f1"))
    hi_hz = _num(meta.get("hiHz"))
    out = []
    for i in range(6):
        r = rows[i] if isinstance(rows[i], (list, tuple)) else [None, None, None]
        r = list(r) + [None] * (3 - len(r))
        lo_hz = edges[i] * f1 if f1 else None
        hi = (edges[i + 1] * f1 if f1 else None) if i < 5 else hi_hz
        out.append(Band(i, edges[i], edges[i + 1] if i < 5 else None, lo_hz, hi, _num(r[0]), _num(r[1]), _num(r[2])))
    return _with_pct(out)


def speed_hz(dev, sensor: str = "adxl") -> float | None:
    """The 1X the bands use: the sensor's FEATURES speed, else LIVE rpm, else a manual RPM setting."""
    if dev is None:
        return None
    feat = (dev.features or {}).get(sensor) if hasattr(dev, "features") else None
    if isinstance(feat, dict):
        meta = feat.get("bands")
        if isinstance(meta, dict) and _num(meta.get("f1")):
            return _num(meta.get("f1"))
        sp = feat.get("speed") or {}
        if isinstance(sp, dict) and _num(sp.get("hz")):
            return _num(sp.get("hz"))
    live = getattr(dev, "live", None) or {}
    if _num(live.get("rpm")):
        return float(live["rpm"]) / 60.0
    try:
        manual = int(dev.get_value("m.speed") or 0) == 1
    except (TypeError, ValueError):
        manual = False
    rpm = _num(dev.get_value("m.rpm"))
    return rpm / 60.0 if manual and rpm else None


def for_axis(dev, sensor: str = "adxl", axis: str = "z") -> tuple[list[Band] | None, str]:
    """Bands of one axis -> (bands, source) with source 'device' (firmware values) or 'computed' / ''."""
    if dev is None:
        return None, ""
    feat = (dev.features or {}).get(sensor)
    b = from_features(feat, axis)
    if b is not None:
        return b, "device"
    spec = (dev.spectra or {}).get(f"{sensor}_{axis}")
    if spec is None or getattr(spec, "kind_name", "acc") != "acc":
        return None, ""
    f1 = speed_hz(dev, sensor) or _num(getattr(spec, "speed_hz", None))
    fs = _num(feat.get("fs")) if isinstance(feat, dict) else None     # the capture's rate: bands end at 0.45 fs
    return from_acc_spectrum(spec.freqs, spec.values, f1, dev, fs=fs), "computed"


def total_rms(bands: Iterable[Band]) -> float | None:
    vals = [b.rms for b in bands if b.rms is not None]
    return math.sqrt(sum(v * v for v in vals)) if vals else None
