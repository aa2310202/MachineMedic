# SPDX-License-Identifier: MIT
"""Formatting, unit conversion and small physics helpers.

The firmware always sends mm/s, g, um, Hz, Pa and degrees C; the display units are a user preference:

* ``vel``  : ``mm/s`` | ``in/s``
* ``acc``  : ``g`` | ``m/s²``
* ``temp`` : ``°C`` | ``°F``
* ``freq`` : ``Hz`` | ``CPM`` | ``Orders``
"""
from __future__ import annotations

import math
import time
from typing import Any

import numpy as np

DASH = "—"
G = 9.80665                  # m/s^2 per g
G_MMS2 = G * 1000.0          # mm/s^2 per g
P_REF = 20e-6                # Pa, 0 dB SPL
TWO_PI = 2.0 * math.pi


def is_num(v: Any) -> bool:
    return isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool) and math.isfinite(float(v))


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


# ------------------------------------------------------------- formatting ---
def fmt(v: Any, dec: int = 2, unit: str = "") -> str:
    if not is_num(v):
        return DASH
    s = f"{float(v):,.{dec}f}"
    return f"{s} {unit}" if unit else s


def fmt_sig(v: Any, digits: int = 3, unit: str = "") -> str:
    """Significant digits: 0.000123 -> 0.000123, 1234.5 -> 1,235, 12.345 -> 12.3."""
    if not is_num(v):
        return DASH
    x = float(v)
    if x == 0:
        s = "0"
    else:
        mag = math.floor(math.log10(abs(x)))
        dec = max(0, digits - 1 - mag)
        s = f"{x:,.{dec}f}"
    return f"{s} {unit}" if unit else s


def fmt_int(v: Any, unit: str = "") -> str:
    if not is_num(v):
        return DASH
    s = f"{round(float(v)):,}"
    return f"{s} {unit}" if unit else s


def fmt_pct(v: Any, dec: int = 0) -> str:
    return f"{float(v):.{dec}f} %" if is_num(v) else DASH


def fmt_db(v: Any, unit: str = "dB") -> str:
    return f"{float(v):.1f} {unit}" if is_num(v) else DASH


def fmt_bytes(n: Any) -> str:
    if not is_num(n):
        return DASH
    n = float(n)
    if n < 1024:
        return f"{n:.0f} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1048576:.2f} MB"


def fmt_signed(v: Any, dec: int = 1, unit: str = "") -> str:
    if not is_num(v):
        return DASH
    return ("+" if float(v) > 0 else "") + fmt(v, dec, unit)


def fmt_freq(hz: Any, mode: str = "Hz", speed_hz: float | None = None, dec: int | None = None) -> str:
    if not is_num(hz):
        return DASH
    hz = float(hz)
    m = (mode or "Hz").lower()
    if m == "cpm":
        return f"{round(hz * 60):,} CPM"
    if m.startswith("ord") and is_num(speed_hz) and speed_hz > 0:
        return f"{hz / speed_hz:.{2 if dec is None else dec}f}×"
    d = dec if dec is not None else (0 if hz >= 1000 else 1 if hz >= 100 else 2)
    return f"{hz / 1000:.2f} kHz" if hz >= 10000 else f"{hz:.{d}f} Hz"


def fmt_hz(hz: Any, dec: int | None = None) -> str:
    return fmt_freq(hz, "Hz", None, dec)


def fmt_rpm(rpm: Any) -> str:
    return f"{round(float(rpm)):,} RPM" if is_num(rpm) else DASH


def _to_struct(t: Any):
    if not is_num(t):
        return None
    t = float(t)
    return time.localtime(t / 1000.0 if t >= 1e11 else t)


def fmt_time(t: Any) -> str:
    s = _to_struct(t)
    return time.strftime("%H:%M:%S", s) if s else DASH


def fmt_date(t: Any) -> str:
    s = _to_struct(t)
    return time.strftime("%Y-%m-%d", s) if s else DASH


def fmt_datetime(t: Any) -> str:
    s = _to_struct(t)
    return time.strftime("%Y-%m-%d %H:%M", s) if s else DASH


def fmt_duration(s: Any) -> str:
    """Seconds -> ``1 h 02 min``, ``3 min 05 s``, ``42 s``."""
    if not is_num(s):
        return DASH
    s = max(0, round(float(s)))
    d, h, m, x = s // 86400, (s % 86400) // 3600, (s % 3600) // 60, s % 60
    if d:
        return f"{d} d {h} h"
    if h:
        return f"{h} h {m:02d} min"
    if m:
        return f"{m} min {x:02d} s"
    return f"{x} s"


def fmt_ago(ts: Any) -> str:
    """``just now``, ``12 s ago`` for a time.time() timestamp (seconds)."""
    if not is_num(ts):
        return DASH
    s = time.time() - float(ts)
    if s < 2:
        return "just now"
    if s < 60:
        return f"{round(s)} s ago"
    if s < 3600:
        return f"{round(s / 60)} min ago"
    if s < 86400:
        return f"{round(s / 3600)} h ago"
    return f"{round(s / 86400)} d ago"


def file_stamp(t: float | None = None) -> str:
    """File-name friendly local timestamp: ``20261128-153012``."""
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() if t is None else t))


# ---------------------------------------------------------------- physics ---
def acc_to_vel(g: float, f: float) -> float:
    """g (RMS) at f Hz -> mm/s (RMS)."""
    return g * G_MMS2 / (TWO_PI * f) if f > 0 else math.nan


def vel_to_acc(v: float, f: float) -> float:
    return v * TWO_PI * f / G_MMS2


def vel_to_disp(v: float, f: float) -> float:
    """mm/s -> um (same RMS/peak convention as the input)."""
    return v * 1000.0 / (TWO_PI * f) if f > 0 else math.nan


def acc_to_disp(g: float, f: float) -> float:
    return vel_to_disp(acc_to_vel(g, f), f)


def c_to_f(c: float) -> float:
    return c * 9.0 / 5.0 + 32.0


def pa_to_db_spl(p: float) -> float:
    return 20.0 * math.log10(p / P_REF) if p > 0 else math.nan


def db_spl_to_pa(db: float) -> float:
    return P_REF * 10.0 ** (db / 20.0)


def amp_to_db(a: float, ref: float = 1.0) -> float:
    return 20.0 * math.log10(a / ref) if a > 0 else math.nan


# IEC 61672-1 A-weighting with the exact pole frequencies (ANSI S1.42), 0 dB at 1 kHz.
_AW = (20.598997, 107.65265, 737.86223, 12194.217)


def _aweight_raw(f):
    f = np.asarray(f, dtype=float)
    f2 = f * f
    f1, fb, fc, f4 = _AW
    return (f4 * f4 * f2 * f2) / ((f2 + f1 * f1) * np.sqrt((f2 + fb * fb) * (f2 + fc * fc)) * (f2 + f4 * f4))


_AW_1K = float(_aweight_raw(1000.0))


def a_weight_lin(f):
    """Linear A-weighting gain (array or scalar); 0 at f <= 0."""
    f = np.asarray(f, dtype=float)
    out = np.where(f > 0, _aweight_raw(np.maximum(f, 1e-9)) / _AW_1K, 0.0)
    return float(out) if out.ndim == 0 else out


def a_weight_db(f):
    with np.errstate(divide="ignore"):
        return 20.0 * np.log10(a_weight_lin(f))


# ------------------------------------------------------------ preferences ---
UNITS = {
    "vel": [{"label": "mm/s", "k": 1.0, "dec": 2}, {"label": "in/s", "k": 1 / 25.4, "dec": 3}],
    "acc": [{"label": "g", "k": 1.0, "dec": 3}, {"label": "m/s²", "k": G, "dec": 2}],
    "temp": [{"label": "°C", "dec": 1}, {"label": "°F", "dec": 1}],
    "freq": ["Hz", "CPM", "Orders"],
}


def unit_index(kind: str, u: Any) -> int:
    if u is None:
        return 0
    if isinstance(u, int):
        return u
    s = str(u).lower().replace("²", "2")
    if kind == "vel":
        return 1 if s.startswith("in") else 0
    if kind == "acc":
        return 1 if s.startswith("m") else 0
    if kind == "temp":
        return 1 if "f" in s else 0
    if kind == "freq":
        return 1 if s.startswith("cpm") else 2 if s.startswith("ord") else 0
    return 0


def convert(kind: str, v: Any, u: Any) -> float | None:
    if not is_num(v):
        return None
    i = unit_index(kind, u)
    if kind == "temp":
        return c_to_f(float(v)) if i == 1 else float(v)
    return float(v) * UNITS[kind][i]["k"]


def unit_label(kind: str, u: Any) -> str:
    i = unit_index(kind, u)
    d = UNITS[kind][i]
    return d if isinstance(d, str) else d["label"]


def fmt_vel(v: Any, u: Any = "mm/s", dec: int | None = None) -> str:
    d = UNITS["vel"][unit_index("vel", u)]
    return fmt(float(v) * d["k"], d["dec"] if dec is None else dec, d["label"]) if is_num(v) else DASH


def fmt_acc(g: Any, u: Any = "g", dec: int | None = None) -> str:
    d = UNITS["acc"][unit_index("acc", u)]
    return fmt(float(g) * d["k"], d["dec"] if dec is None else dec, d["label"]) if is_num(g) else DASH


def fmt_temp(c: Any, u: Any = "°C", dec: int | None = None) -> str:
    i = unit_index("temp", u)
    if not is_num(c):
        return DASH
    v = c_to_f(float(c)) if i == 1 else float(c)
    return fmt(v, UNITS["temp"][i]["dec"] if dec is None else dec, UNITS["temp"][i]["label"])


# -------------------------------------------------------------- ISO zones ---
# ISO 10816-1 (classes I-IV, ISO 2372 table) and ISO 10816-3 groups, in the order of the m.iso setting.
# Zone boundaries A/B, B/C, C/D in mm/s RMS (10-1000 Hz).
ISO_CLASSES = [
    {"key": "I", "label": "ISO I <15kW", "ab": 0.71, "bc": 1.8, "cd": 4.5},
    {"key": "II", "label": "ISO II 15-75kW", "ab": 1.12, "bc": 2.8, "cd": 7.1},
    {"key": "III", "label": "ISO III large rigid", "ab": 1.8, "bc": 4.5, "cd": 11.2},
    {"key": "IV", "label": "ISO IV large soft", "ab": 2.8, "bc": 7.1, "cd": 18.0},
    {"key": "G2R", "label": "G2 rigid", "ab": 1.4, "bc": 2.8, "cd": 4.5},
    {"key": "G2F", "label": "G2 flexible", "ab": 2.3, "bc": 4.5, "cd": 7.1},
    {"key": "G1R", "label": "G1 rigid", "ab": 2.3, "bc": 4.5, "cd": 7.1},
    {"key": "G1F", "label": "G1 flexible", "ab": 3.5, "bc": 7.1, "cd": 11.0},
]
ZONES = ["A", "B", "C", "D"]
ZONE_MEANING = ["Good", "Acceptable", "Unsatisfactory", "Unacceptable"]
SEVERITY_LABEL = ["OK", "Watch", "Warning", "Alarm"]
SEVERITY_KEYS = ["info", "watch", "warning", "alarm"]


def iso_limits(cls: Any) -> dict:
    try:
        i = int(cls)
    except (TypeError, ValueError):
        i = 0
    c = ISO_CLASSES[int(clamp(i, 0, len(ISO_CLASSES) - 1))]
    return {"ab": c["ab"], "bc": c["bc"], "cd": c["cd"], "label": c["label"]}


def iso_zone_of(vel: Any, cls: Any) -> int | None:
    """0..3 (A..D) or None."""
    if not is_num(vel):
        return None
    lim = iso_limits(cls)
    v = float(vel)
    return 0 if v < lim["ab"] else 1 if v < lim["bc"] else 2 if v < lim["cd"] else 3


def severity_level(s: Any) -> int:
    if isinstance(s, (int, np.integer)):
        return int(clamp(int(s), 0, 3))
    try:
        return SEVERITY_KEYS.index(str(s).lower())
    except ValueError:
        return 0


def health_level(h: Any) -> int | None:
    """Health 0..100 -> severity-like level 0..3 (>= 80 ok, >= 60 watch, >= 40 warning, else alarm)."""
    if not is_num(h):
        return None
    h = float(h)
    return 0 if h >= 80 else 1 if h >= 60 else 2 if h >= 40 else 3
