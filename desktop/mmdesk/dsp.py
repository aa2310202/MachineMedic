# SPDX-License-Identifier: MIT
"""Host-side signal processing for raw streams (numpy), with the firmware's conventions
(``firmware/MachineMedic/src/dsp``):

* periodic ("DFT-even") cosine-sum windows: Hann, Hamming, Blackman, flat-top, rectangular;
* **single-sided RMS amplitude** spectra: ``|X[k]| * sqrt(2) / sum(w)`` for 0 < k < n/2 (DC and Nyquist
  without the sqrt(2)), so a sine of peak A shows A/sqrt(2) at its bin;
* band RMS from an amplitude spectrum: ``sqrt(sum(amp^2) / ENBW_bins)``;
* velocity from acceleration: ``v[mm/s] = a[g] * 9806.65 / (2 pi f)``, zero outside [lo, hi] (dividing by f
  amplifies low-frequency noise into fake peaks).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

G_MMS2 = 9806.65
P_REF = 20e-6

WINDOWS = {
    "hann": (0.5, -0.5),
    "hamming": (0.54, -0.46),
    "blackman": (0.42, -0.5, 0.08),
    "flattop": (0.21557895, -0.41663158, 0.277263158, -0.083578947, 0.006947368),
    "rect": (1.0,),
}
WINDOW_LABELS = {"hann": "Hann", "hamming": "Hamming", "blackman": "Blackman", "flattop": "Flat-top", "rect": "Rectangular"}

_WIN_CACHE: dict[tuple[str, int], np.ndarray] = {}


def window(name: str, n: int) -> np.ndarray:
    """Periodic cosine-sum window of length n (cached)."""
    key = (name, n)
    w = _WIN_CACHE.get(key)
    if w is None:
        b = WINDOWS.get(name, WINDOWS["hann"])
        th = 2.0 * np.pi * np.arange(n) / n
        w = np.zeros(n)
        for k, bk in enumerate(b):
            w += bk * np.cos(k * th)
        if len(_WIN_CACHE) > 64:
            _WIN_CACHE.clear()
        _WIN_CACHE[key] = w
    return w


def enbw_bins(name: str) -> float:
    """Equivalent noise bandwidth in bins (closed form of the periodic window)."""
    b = WINDOWS.get(name, WINDOWS["hann"])
    s1 = b[0]
    s2 = b[0] ** 2 + sum(x * x for x in b[1:]) / 2.0
    return s2 / (s1 * s1)


# ---------------------------------------------------------------- spectra ---
def amplitude_spectrum(x: np.ndarray, fs: float, win: str = "hann", detrend: bool = True
                       ) -> tuple[np.ndarray, np.ndarray]:
    """One FFT of the whole block -> (freqs, RMS amplitude per bin)."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 4:
        return np.zeros(0), np.zeros(0)
    if detrend:
        x = x - x.mean()
    w = window(win, n)
    X = np.fft.rfft(x * w)
    amp = np.abs(X) * (math.sqrt(2.0) / w.sum())
    amp[0] /= math.sqrt(2.0)
    if n % 2 == 0:
        amp[-1] /= math.sqrt(2.0)
    return np.fft.rfftfreq(n, 1.0 / fs), amp


def welch(x: np.ndarray, fs: float, nfft: int = 4096, overlap: float = 0.5, win: str = "hann",
          mode: str = "rms", detrend: bool = True) -> tuple[np.ndarray, np.ndarray, int]:
    """Averaged spectrum over segments of ``nfft`` -> (freqs, RMS amplitude per bin, segments).

    mode: ``rms`` (power average, the usual), ``peak`` (peak hold per bin), ``linear`` (amplitude average).
    Input shorter than nfft: ONE segment of the whole input, not zero-padded (zero padding would widen the
    window's noise bandwidth in output bins and bias :func:`band_rms`); the resolution is then fs / len(x),
    so read the bin width from the returned frequencies."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    nfft = int(max(8, nfft))
    if n < 8:
        return np.zeros(0), np.zeros(0), 0
    if n < nfft:
        f, amp = amplitude_spectrum(x, fs, win, detrend)
        return f, amp, 1
    hop = max(1, int(nfft * (1.0 - overlap)))
    starts = np.arange(0, n - nfft + 1, hop)
    w = window(win, nfft)
    k = math.sqrt(2.0) / w.sum()
    # build the segment matrix without copying more than needed
    idx = starts[:, None] + np.arange(nfft)[None, :]
    seg = x[idx]
    if detrend:
        seg = seg - seg.mean(axis=1, keepdims=True)
    A = np.abs(np.fft.rfft(seg * w, axis=1)) * k
    A[:, 0] /= math.sqrt(2.0)
    A[:, -1] /= math.sqrt(2.0)
    if mode == "peak":
        amp = A.max(axis=0)
    elif mode == "linear":
        amp = A.mean(axis=0)
    else:
        amp = np.sqrt((A * A).mean(axis=0))
    return np.fft.rfftfreq(nfft, 1.0 / fs), amp, len(starts)


def spectrogram(x: np.ndarray, fs: float, nfft: int = 1024, overlap: float = 0.5, win: str = "hann"
                ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """STFT -> (times of segment centres, freqs, RMS amplitude matrix [segments, bins])."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < nfft:
        return np.zeros(0), np.zeros(0), np.zeros((0, 0))
    hop = max(1, int(nfft * (1.0 - overlap)))
    starts = np.arange(0, n - nfft + 1, hop)
    w = window(win, nfft)
    seg = x[starts[:, None] + np.arange(nfft)[None, :]]
    seg = seg - seg.mean(axis=1, keepdims=True)
    A = np.abs(np.fft.rfft(seg * w, axis=1)) * (math.sqrt(2.0) / w.sum())
    A[:, 0] /= math.sqrt(2.0)
    return (starts + nfft / 2) / fs, np.fft.rfftfreq(nfft, 1.0 / fs), A


def band_rms(freqs: np.ndarray, amp: np.ndarray, f_lo: float, f_hi: float, win: str = "hann") -> float:
    """RMS of the band [f_lo, f_hi] from an amplitude spectrum (power sum / ENBW)."""
    if amp.size == 0:
        return math.nan
    m = (freqs >= f_lo) & (freqs <= f_hi)
    if not m.any():
        return 0.0
    return float(math.sqrt(float(np.sum(amp[m] ** 2)) / enbw_bins(win)))


def acc_to_vel_spectrum(freqs: np.ndarray, amp_g: np.ndarray, lo: float = 10.0, hi: float = 1000.0) -> np.ndarray:
    """g RMS/bin -> mm/s RMS/bin, zero outside [lo, hi]."""
    v = np.zeros_like(amp_g)
    m = (freqs >= max(lo, 1e-6)) & (freqs <= hi)
    v[m] = amp_g[m] * G_MMS2 / (2.0 * np.pi * freqs[m])
    return v


def acc_to_disp_spectrum(freqs: np.ndarray, amp_g: np.ndarray, lo: float = 10.0, hi: float = 1000.0) -> np.ndarray:
    """g RMS/bin -> um RMS/bin, zero outside [lo, hi]."""
    v = acc_to_vel_spectrum(freqs, amp_g, lo, hi)
    d = np.zeros_like(v)
    m = v > 0
    d[m] = v[m] * 1000.0 / (2.0 * np.pi * freqs[m])
    return d


def integrate(x: np.ndarray, fs: float, lo: float = 10.0, hi: float | None = None, scale: float = 1.0) -> np.ndarray:
    """Band-limited integration in the frequency domain: X(f) / (j 2 pi f) for lo <= f <= hi, else 0.

    ``scale`` converts units (g -> mm/s: 9806.65).  The block is treated as periodic: use it on a window of
    at least a few periods of ``lo``."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 8:
        return np.zeros(n)
    X = np.fft.rfft(x - x.mean())
    f = np.fft.rfftfreq(n, 1.0 / fs)
    hi = fs / 2 if hi is None else hi
    m = (f >= max(lo, f[1] if len(f) > 1 else 1.0)) & (f <= hi)
    Y = np.zeros_like(X)
    Y[m] = X[m] / (1j * 2.0 * np.pi * f[m])
    return np.fft.irfft(Y, n) * scale


def bandpass(x: np.ndarray, fs: float, lo: float, hi: float) -> np.ndarray:
    """Brick-wall FFT band-pass (zero-phase)."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 8:
        return x.copy()
    X = np.fft.rfft(x - x.mean())
    f = np.fft.rfftfreq(n, 1.0 / fs)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, n)


def envelope(x: np.ndarray, fs: float, lo: float, hi: float) -> np.ndarray:
    """Amplitude envelope of the band [lo, hi] (FFT band-pass + Hilbert magnitude), mean removed."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 8:
        return np.zeros(n)
    X = np.fft.fft(x - x.mean())
    f = np.fft.fftfreq(n, 1.0 / fs)
    H = np.zeros(n)
    band = (f >= lo) & (f <= hi)
    H[band] = 2.0                      # analytic signal: positive frequencies x2, negative removed
    env = np.abs(np.fft.ifft(X * H))
    return env - env.mean()


# ------------------------------------------------------------------- stats ---
@dataclass
class Stats:
    n: int
    mean: float
    rms: float          # AC RMS (mean removed)
    peak: float         # max |x - mean|
    p2p: float
    crest: float
    kurtosis: float     # Pearson (3 = Gaussian)
    skew: float
    min: float
    max: float

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def stats(x: np.ndarray) -> Stats:
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n == 0:
        nan = math.nan
        return Stats(0, nan, nan, nan, nan, nan, nan, nan, nan, nan)
    mean = float(x.mean())
    d = x - mean
    m2 = float(np.mean(d * d))
    rms = math.sqrt(m2)
    peak = float(np.max(np.abs(d)))
    mn, mx = float(x.min()), float(x.max())
    kurt = float(np.mean(d ** 4) / (m2 * m2)) if m2 > 0 else math.nan
    skew = float(np.mean(d ** 3) / (m2 ** 1.5)) if m2 > 0 else math.nan
    return Stats(n, mean, rms, peak, mx - mn, peak / rms if rms > 0 else math.nan, kurt, skew, mn, mx)


def find_peaks(freqs: np.ndarray, amp: np.ndarray, count: int = 5, fmin: float = 0.0, fmax: float | None = None,
               min_rel_db: float = 6.0, within_db: float | None = None) -> list[tuple[float, float]]:
    """Largest local maxima -> [(freq Hz, amplitude)], Gaussian (log-parabolic) frequency interpolation.

    A peak must stand ``min_rel_db`` above the median of its +-16-bin neighbourhood and, with ``within_db``,
    be no more than that many dB below the largest peak found."""
    if amp.size < 5:
        return []
    fmax = freqs[-1] if fmax is None else fmax
    lo = max(1, int(np.searchsorted(freqs, fmin)))
    hi = min(len(amp) - 1, int(np.searchsorted(freqs, fmax, side="right")))
    if hi - lo < 3:
        return []
    a = amp
    seg = a[lo:hi]
    is_max = (seg > a[lo - 1:hi - 1]) & (seg >= a[lo + 1:hi + 1])
    cand = np.nonzero(is_max)[0] + lo
    if cand.size == 0:
        return []
    cand = cand[np.argsort(a[cand])[::-1]][: count * 8]
    out: list[tuple[float, float]] = []
    df = float(freqs[1] - freqs[0]) if len(freqs) > 1 else 1.0
    thr = 10 ** (min_rel_db / 20.0)
    for k in cand:
        k0, k1 = max(0, k - 16), min(len(a), k + 17)
        floor = float(np.median(a[k0:k1]))
        if floor > 0 and a[k] < floor * thr:
            continue
        y0, y1, y2 = (math.log(max(v, 1e-30)) for v in (a[k - 1], a[k], a[k + 1]))
        den = y0 - 2 * y1 + y2
        delta = 0.5 * (y0 - y2) / den if den < 0 else 0.0
        delta = max(-0.5, min(0.5, delta))
        if any(abs(f - (k + delta) * df) < 3 * df for f, _ in out):
            continue
        if within_db is not None and out and a[k] < out[0][1] * 10 ** (-within_db / 20.0):
            break                      # candidates are sorted by amplitude: the rest are smaller still
        out.append(((k + delta) * df, float(a[k])))
        if len(out) >= count:
            break
    return out


# ---------------------------------------------------------------- acoustics ---
def db_spl(pa_rms: float) -> float:
    return 20.0 * math.log10(pa_rms / P_REF) if pa_rms > 0 else math.nan


def a_weight_lin(f: np.ndarray) -> np.ndarray:
    f = np.asarray(f, dtype=float)
    f1, f2, f3, f4 = 20.598997, 107.65265, 737.86223, 12194.217
    ff = f * f
    ra = (f4 * f4 * ff * ff) / ((ff + f1 * f1) * np.sqrt((ff + f2 * f2) * (ff + f3 * f3)) * (ff + f4 * f4))
    k = 1000.0 ** 2
    ra1k = (f4 * f4 * k * k) / ((k + f1 * f1) * math.sqrt((k + f2 * f2) * (k + f3 * f3)) * (k + f4 * f4))
    out = ra / ra1k
    out[f <= 0] = 0.0
    return out


def dba_from_spectrum(freqs: np.ndarray, amp_pa: np.ndarray, win: str = "hann", f_lo: float = 20.0) -> float:
    """A-weighted level from an RMS-amplitude spectrum in Pa."""
    if amp_pa.size == 0:
        return math.nan
    m = freqs >= f_lo
    p2 = float(np.sum((amp_pa[m] * a_weight_lin(freqs[m])) ** 2)) / enbw_bins(win)
    return db_spl(math.sqrt(p2))


OCTAVE_CENTRES = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


def octave_bands(freqs: np.ndarray, amp_pa: np.ndarray, win: str = "hann") -> list[float | None]:
    """dB SPL per full-octave band (centres :data:`OCTAVE_CENTRES`); None above the spectrum."""
    out: list[float | None] = []
    e = enbw_bins(win)
    fmax = float(freqs[-1]) if freqs.size else 0.0
    for fc in OCTAVE_CENTRES:
        lo, hi = fc / math.sqrt(2.0), fc * math.sqrt(2.0)
        if lo >= fmax:
            out.append(None)
            continue
        m = (freqs >= lo) & (freqs < hi)
        p2 = float(np.sum(amp_pa[m] ** 2)) / e
        out.append(db_spl(math.sqrt(p2)) if p2 > 0 else None)
    return out


def to_db(amp: np.ndarray, ref: float = 1.0, floor_db: float = -200.0) -> np.ndarray:
    with np.errstate(divide="ignore"):
        d = 20.0 * np.log10(np.maximum(np.asarray(amp, dtype=float), 1e-30) / ref)
    return np.maximum(d, floor_db)


def next_pow2(n: int) -> int:
    return 1 << max(0, int(n - 1).bit_length())
