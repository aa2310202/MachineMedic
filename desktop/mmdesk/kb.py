# SPDX-License-Identifier: MIT
"""The fault knowledge base and the small amount of domain maths the views share (the
baseline is on the desktop's
Automatic Diagnostic page, not on the Machine page).

* :data:`FAULTS` / :func:`get` - per fault key: ``name, short, summary, signature, sensors, actions,
  severityHints, confirm`` (``get`` never returns None: unknown keys get a readable stub);
* :data:`ORDER` - fault keys in protocol order (``mmproto.FAULTS``), :data:`SENSORS`, :data:`SEVERITY` /
  :func:`sev`, :data:`ZONES`, ISO zone helpers (:func:`iso_limits`, :func:`iso_zone`, :func:`gauge_zones`);
* bearing defect frequencies (:func:`bearing_orders`, :func:`bearing_from_label`, :func:`resolve_bearing`,
  :func:`resolve_bearing_for_device`, :func:`bearing_library`) with the formulas and plausibility limits of
  ``firmware/MachineMedic/src/analysis/Bearings.cpp``;
* :data:`MATRIX` (fault -> sensor role ``P`` primary / ``S`` supporting), :data:`GLOSSARY`,
  :func:`not_assessable` (why a rule could not run and what to change).

The JavaScript namespaces are mirrored as :data:`iso`, :data:`bearings`, :data:`phys` and :data:`matrix`
(``kb.bearings.orders(g)``, ``kb.matrix.role(fault, sensor)`` ...).  ISO limits, A-weighting and unit
conversion come from :mod:`mmdesk.units`.

Content is written for practitioners: signatures and actions follow the sources listed in
docs/diagnostics.md (ISO 2372 / 10816 / 20816, SKF CM5003, Bruel & Kjaer BO0210, Bently Nevada, CWRU bearing
data, NSK catalogue).  Numbers that are engineering defaults rather than published limits are labelled as such.
"""
from __future__ import annotations

import copy
import math
import re
from types import SimpleNamespace
from typing import Any, Callable, Mapping

from . import units

# ----------------------------------------------------------------- sensors ---
SENSORS: dict[str, dict] = {
    "adxl": {"name": "ADXL345 accelerometer", "short": "ADXL",
             "role": "Primary vibration sensor on the mounting nut (Z radial, X axial)"},
    "imu": {"name": "Onboard IMU", "short": "IMU",
            "role": "Second accelerometer inside the case: low-frequency backup, tilt for mounting"},
    "xmic": {"name": "External microphone", "short": "Ext mic",
             "role": "KY-037 microphone module on short leads, aimed at the area of interest"},
    "pdm": {"name": "Onboard microphone", "short": "PDM mic",
            "role": "Digital mic on the Nano: ambient sound, up to ~20 kHz at 41.7 kHz rate"},
    "env": {"name": "Environment", "short": "Env", "role": "Temperature, humidity and pressure inside the enclosure"},
    "batt": {"name": "Battery monitor", "short": "Batt", "role": "Li-ion voltage and charge estimate"},
}

# ---------------------------------------------------------------- severity ---
# ``css`` / ``color`` are theme tokens (mmdesk.ui.theme): ok | watch | warn | alarm.
SEVERITY: dict[str, dict] = {
    "info": {"key": "info", "level": 0, "label": "OK", "css": "ok", "color": "ok", "meaning": "No action needed"},
    "watch": {"key": "watch", "level": 1, "label": "Watch", "css": "watch", "color": "watch",
              "meaning": "Developing: trend it at a shorter interval"},
    "warning": {"key": "warning", "level": 2, "label": "Warning", "css": "warn", "color": "warn",
                "meaning": "Plan corrective maintenance"},
    "alarm": {"key": "alarm", "level": 3, "label": "Alarm", "css": "alarm", "color": "alarm",
              "meaning": "Act now: risk of damage or failure"},
}
SEV_KEYS = ["info", "watch", "warning", "alarm"]
_SEV_ALIASES = {"ok": "info", "warn": "warning", "none": "info"}


def sev(s: Any) -> dict:
    """Severity entry by key (``info``/``watch``/``warning``/``alarm``, also ``ok``/``warn``) or level 0..3."""
    if isinstance(s, bool):
        s = int(s)
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        lv = int(s) if math.isfinite(float(s)) else 0
        return dict(SEVERITY[SEV_KEYS[max(0, min(3, lv))]])
    try:  # numpy integers, numeric strings
        if s is not None and str(s).strip().lstrip("-").isdigit():
            return sev(int(str(s).strip()))
    except (TypeError, ValueError):
        pass
    key = str(s).lower() if s is not None else "info"
    key = _SEV_ALIASES.get(key, key)
    return dict(SEVERITY.get(key, SEVERITY["info"]))


ZONES: dict[str, dict] = {
    "A": {"label": "A", "title": "Good", "color": "zoneA", "meaning": "Typical of newly commissioned machines"},
    "B": {"label": "B", "title": "Acceptable", "color": "zoneB",
          "meaning": "Acceptable for unrestricted long-term operation"},
    "C": {"label": "C", "title": "Unsatisfactory", "color": "zoneC",
          "meaning": "Not suitable for long-term continuous operation; plan remedial action"},
    "D": {"label": "D", "title": "Unacceptable", "color": "zoneD", "meaning": "Vibration severe enough to cause "
                                                                              "damage"},
}

# ISO velocity zone boundaries (mm/s RMS, 10..1000 Hz), index = setting m.iso.  Classes I-IV: ISO 2372 /
# ISO 10816-1:1995 Annex B (legacy guidance, superseded by ISO 20816-1).  Groups: ISO 10816-3 (now 20816-3).
# The numbers are units.ISO_CLASSES; the long titles are the knowledge base's.
_ISO_TITLES = [
    "Class I - small machines (motors up to 15 kW)",
    "Class II - medium machines 15-75 kW, or up to 300 kW on special foundations",
    "Class III - large machines on rigid, heavy foundations",
    "Class IV - large machines on soft foundations (e.g. turbo sets)",
    "ISO 10816-3 Group 2 (15-300 kW), rigid support",
    "ISO 10816-3 Group 2 (15-300 kW), flexible support",
    "ISO 10816-3 Group 1 (300 kW-50 MW), rigid support",
    "ISO 10816-3 Group 1 (300 kW-50 MW), flexible support",
]
ISO_CLASSES: list[dict] = [
    {"key": c["key"], "name": c["label"], "label": c["label"], "title": t, "ab": c["ab"], "bc": c["bc"], "cd": c["cd"]}
    for c, t in zip(units.ISO_CLASSES, _ISO_TITLES)
]


def iso_limits(class_index: Any) -> dict:
    """Zone limits of an ISO class index (setting ``m.iso``); unknown / out of range -> Class I."""
    try:
        i = int(class_index)
    except (TypeError, ValueError):
        i = 0
    return dict(ISO_CLASSES[i] if 0 <= i < len(ISO_CLASSES) else ISO_CLASSES[0])


def iso_zone(vel: Any, class_index: Any) -> str | None:
    """``'A'``..``'D'`` for a velocity (mm/s RMS); None if it is not a number."""
    if not units.is_num(vel):
        return None
    lim = iso_limits(class_index)
    v = float(vel)
    return "A" if v < lim["ab"] else "B" if v < lim["bc"] else "C" if v < lim["cd"] else "D"


def gauge_zones(class_index: Any) -> dict:
    """Gauge scale: same as the firmware (0 .. 1.5 x C/D) with the four zones."""
    lim = iso_limits(class_index)
    return {
        "min": 0.0, "max": round(lim["cd"] * 1.5, 2),
        "zones": [
            {"to": lim["ab"], "color": "zoneA", "label": "Zone A", "title": "A · Good"},
            {"to": lim["bc"], "color": "zoneB", "label": "Zone B", "title": "B · Acceptable"},
            {"to": lim["cd"], "color": "zoneC", "label": "Zone C", "title": "C · Unsatisfactory"},
            {"to": lim["cd"] * 1.5, "color": "zoneD", "label": "Zone D", "title": "D · Unacceptable"},
        ],
    }


iso = SimpleNamespace(classes=ISO_CLASSES, limits=iso_limits, zone=iso_zone, gauge_zones=gauge_zones,
                      gaugeZones=gauge_zones)

# ---------------------------------------------------------------- bearings ---
# Geometries mirror the firmware library (analysis/Bearings.cpp, see docs/diagnostics.md).  CWRU entries
# reproduce the published CWRU factors exactly (6205: BPFO 3.5848, BPFI 5.4152, FTF 0.3983, 2 x BSF 4.7135);
# NSK entries use the NSK ball count + diameter and Pd = (d + D) / 2.  The 6203 numbers are the firmware's
# (0.2656 in / 1.122 in), rounded here to 6.746 / 28.50 mm.
CWRU: dict[str, dict] = {
    "6205": {"balls": 9, "ballDiaMm": 7.94, "pitchDiaMm": 39.04, "contactDeg": 0.0,
             "source": "CWRU bearing data centre (SKF 6205-2RS JEM)"},
    "6203": {"balls": 8, "ballDiaMm": 6.7462, "pitchDiaMm": 28.499, "contactDeg": 0.0,
             "source": "CWRU bearing data centre (SKF 6203-2RS JEM)"},
}
# balls, ball dia (mm), bore d, outer D (mm)
NSK: dict[str, tuple] = {
    "6000": (7, 4.762, 10, 26), "6001": (8, 4.762, 12, 28), "6002": (9, 4.762, 15, 32),
    "6200": (8, 4.762, 10, 30), "6201": (7, 5.953, 12, 32), "6202": (8, 5.953, 15, 35),
    "6203": (8, 6.747, 17, 40), "6204": (8, 7.938, 20, 47), "6205": (9, 7.938, 25, 52),
    "6206": (9, 9.525, 30, 62), "6207": (9, 11.112, 35, 72), "6208": (9, 11.906, 40, 80),
    "6300": (6, 7.144, 10, 35), "6302": (7, 7.938, 15, 42), "6303": (7, 8.731, 17, 47),
    "6304": (7, 9.525, 20, 52), "6305": (8, 10.319, 25, 62), "6306": (8, 11.906, 30, 72),
}
NSK_SOURCE = "NSK catalogue, Pd = (d+D)/2"


def _num(v: Any) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return math.nan
    return x


def bearing_plausible(balls: Any, ball_dia: Any, pitch_dia: Any, contact_deg: Any = 0.0) -> bool:
    """The firmware's limits (Bearings.cpp ``plausible``): 3..100 balls, 0 < d < D, 0 <= angle < 60 deg."""
    n, d, pd, a = _num(balls), _num(ball_dia), _num(pitch_dia), _num(contact_deg)
    return 3 <= n <= 100 and d > 0 and pd > d and 0 <= a < 60          # comparisons are False for NaN


def bearing_orders(g: Mapping | None) -> dict | None:
    """Defect frequencies as orders of shaft speed (same formulas as firmware analysis/Bearings.h)::

        BPFO = n/2 (1 - d/D cos a)      BPFI = n/2 (1 + d/D cos a)
        BSF  = D/(2d) (1 - (d/D cos a)^2)  (a ball defect strikes the races at 2 x BSF)
        FTF  = 1/2 (1 - d/D cos a)

    -> ``{bpfo, bpfi, bsf, bsf2, ftf}`` or None for a missing / implausible geometry."""
    if not g:
        return None
    balls, d, pd = _num(g.get("balls")), _num(g.get("ballDiaMm")), _num(g.get("pitchDiaMm"))
    ang = _num(g.get("contactDeg") or 0.0)
    if not bearing_plausible(balls, d, pd, ang):
        return None
    r = (d / pd) * math.cos(math.radians(ang))
    bsf = (pd / (2.0 * d)) * (1.0 - r * r)
    return {"bpfo": balls / 2.0 * (1.0 - r), "bpfi": balls / 2.0 * (1.0 + r), "bsf": bsf, "bsf2": 2.0 * bsf,
            "ftf": 0.5 * (1.0 - r)}


_LABEL_RE = re.compile(r"\b(6[0-3]\d\d)\b")
_CWRU_RE = re.compile(r"cwru|skf|2rs|jem", re.IGNORECASE)


def bearing_from_label(label: Any) -> dict | None:
    """Geometry from a library label such as ``"6205-2RS SKF"`` or ``"6204 NSK"``; None when unknown."""
    text = "" if label is None else str(label)
    m = _LABEL_RE.search(text)
    if not m:
        return None
    bid = m.group(1)
    if _CWRU_RE.search(text) and bid in CWRU:
        return dict(CWRU[bid], name=text)
    n = NSK.get(bid)
    if n:
        return {"name": text, "balls": n[0], "ballDiaMm": n[1], "pitchDiaMm": (n[2] + n[3]) / 2.0, "contactDeg": 0.0,
                "source": NSK_SOURCE}
    if bid in CWRU:
        return dict(CWRU[bid], name=text)
    return None


def resolve_bearing(get: Callable[[str], Any], options: Callable[[str], Any] | None = None) -> dict | None:
    """The active profile's bearing from device settings.

    ``get(key)`` returns the raw setting text (or None), ``options(key)`` the enum option labels of the schema.
    -> ``{name, source, balls, ballDiaMm, pitchDiaMm, contactDeg, orders}``; ``orders`` is None for a library
    entry the dashboard does not know; None when no bearing is selected or the custom geometry is invalid."""
    raw = get("m.brg")
    if raw is None or str(raw).strip() == "":
        return None
    opts = list((options("m.brg") if options else None) or [])
    try:
        idx = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        idx = opts.index(str(raw)) if str(raw) in opts else -1
    if not idx >= 1:          # 0 = none
        return None
    if idx == 1:
        g = {"name": "Custom", "source": "machine profile", "balls": _num(get("m.brg.n")),
             "ballDiaMm": _num(get("m.brg.d")), "pitchDiaMm": _num(get("m.brg.pd")),
             "contactDeg": _num(get("m.brg.ang"))}
        if not math.isfinite(g["contactDeg"]):
            g["contactDeg"] = 0.0
    else:
        label = opts[idx] if idx < len(opts) else None
        g = bearing_from_label(label)
        if not g:
            return {"name": label or f"Library #{idx - 2}", "source": "unknown to the dashboard", "orders": None}
    o = bearing_orders(g)
    return dict(g, orders=o) if o else None


def resolve_bearing_for_device(dev: Any) -> dict | None:
    """:func:`resolve_bearing` with a :class:`~mmdesk.device.Device` (settings + schema); None without one."""
    if dev is None:
        return None
    settings = getattr(dev, "settings", None) or {}
    schema = getattr(dev, "schema_by_key", None) or {}
    return resolve_bearing(lambda k: settings.get(k), lambda k: (schema.get(k) or {}).get("options"))


def bearing_library() -> list[dict]:
    """The geometries the knowledge base knows (CWRU/SKF first, then NSK), each with its ``orders``."""
    out = []
    for bid, g in sorted(CWRU.items()):          # ascending, as JavaScript iterates numeric keys
        e = dict(g, name=f"{bid}-2RS (CWRU/SKF)")
        e["orders"] = bearing_orders(e)
        out.append(e)
    for bid, n in sorted(NSK.items()):
        e = {"name": f"{bid} (NSK)", "balls": n[0], "ballDiaMm": n[1], "pitchDiaMm": (n[2] + n[3]) / 2.0,
             "contactDeg": 0.0, "source": NSK_SOURCE}
        e["orders"] = bearing_orders(e)
        out.append(e)
    return out


bearings = SimpleNamespace(orders=bearing_orders, from_label=bearing_from_label, fromLabel=bearing_from_label,
                           resolve=resolve_bearing, for_device=resolve_bearing_for_device, library=bearing_library,
                           plausible=bearing_plausible)

# ----------------------------------------------------------------- physics ---
G = units.G
P_REF = units.P_REF
OCTAVES = [63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]          # FEATURES octaves[] band centres
ORDERS = [0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 9, 10]                 # FEATURES orders[] axis
ORDER_LABELS = ["0.5X", "1X", "1.5X", "2X", "2.5X", "3X", "4X", "5X", "6X", "7X", "8X", "9X", "10X"]


def acc_to_vel(g: float, f: float) -> float:
    """Acceleration amplitude (g) at f Hz -> velocity (mm/s); 0 for f <= 0."""
    return units.acc_to_vel(g, f) if f > 0 else 0.0


def acc_to_disp(g: float, f: float) -> float:
    """Acceleration amplitude (g) at f Hz -> displacement (um, same RMS/peak basis); 0 for f <= 0."""
    return units.acc_to_disp(g, f) if f > 0 else 0.0


def db_spl(pa: float) -> float | None:
    """Pa -> dB SPL (None for a non-positive pressure)."""
    return units.pa_to_db_spl(pa) if units.is_num(pa) and pa > 0 else None


def a_weight_gain(f: float) -> float:
    """A-weighting gain (linear) at f Hz, 1.0 at 1 kHz (IEC 61672-1)."""
    return float(units.a_weight_lin(f)) if f > 0 else 0.0


def a_weight_db(f: float) -> float:
    """A-weighting in dB at f Hz (-inf for f <= 0)."""
    return float(units.a_weight_db(f)) if f > 0 else -math.inf


def pole_pass(line_hz: Any, poles: Any, rpm: Any) -> float | None:
    """Pole-pass frequency (Hz) of an induction motor: Fp = poles x slip frequency."""
    lh, p, r = _num(line_hz), _num(poles), _num(rpm)
    if not (lh > 0) or not (p >= 2) or not (r > 0):
        return None
    ns = 120.0 * lh / p            # synchronous rpm
    slip = (ns - r) / 60.0         # slip frequency, Hz
    return slip * p if slip > 0 else None


phys = SimpleNamespace(G=G, P_REF=P_REF, OCTAVES=OCTAVES, ORDERS=ORDERS, acc_to_vel=acc_to_vel,
                       acc_to_disp=acc_to_disp, db_spl=db_spl, a_weight_gain=a_weight_gain, a_weight_db=a_weight_db,
                       pole_pass=pole_pass, accToVel=acc_to_vel, accToDisp=acc_to_disp, dbSpl=db_spl,
                       aWeightGain=a_weight_gain, aWeightDb=a_weight_db, polePass=pole_pass)

# ------------------------------------------------------------------ faults ---
# sensors: which inputs the firmware fuses for this rule (first = primary).
FAULTS: dict[str, dict] = {
    "none": {
        "name": "No significant fault", "short": "OK",
        "summary": "The vibration and sound signature looks like a healthy, well-running machine.",
        "signature": "Low overall velocity (ISO zone A/B), spectrum dominated by a modest 1X, few harmonics, kurtosis "
                     "near 3, "
                     "crest factor below ~4, no tonal or broadband acoustic anomalies.",
        "sensors": ["adxl", "imu", "xmic", "pdm"],
        "actions": [
            "Learn a baseline now (Automatic Diagnostic ▸ Baseline) so later changes are detected early.",
            "Measure the same marked points at a fixed interval (weekly for critical machines) and watch the trend, "
            "not single readings.",
            "Record the operating condition (speed, load, temperature) with each measurement.",
        ],
        "severityHints": "Nothing to act on. A healthy reading is most valuable as the reference for the next one.",
    },
    "unbalance": {
        "name": "Unbalance", "short": "UNBALANCE",
        "summary": "The rotor's mass centre is off its axis of rotation, producing a centrifugal force once per "
                   "revolution.",
        "signature": "Dominant 1X in the radial directions; harmonics (except blade/vane pass) below about 15 % of 1X; "
                     "a "
                     "clean, sinusoidal waveform (crest factor ≈ 1.4); similar amplitude horizontally and vertically "
                     "(often somewhat higher horizontally); low axial 1X unless the rotor is overhung. Amplitude grows "
                     "roughly with the square of speed below the first critical speed.",
        "sensors": ["adxl", "imu"],
        "actions": [
            "Inspect and clean the rotor first: product build-up, erosion, broken or missing blades and loose balance "
            "weights all show as unbalance.",
            "Confirm the pattern: measure horizontal, vertical and axial at both bearings; unbalance is "
            "radial-dominant and "
            "similar on both sides for static unbalance.",
            "Rule out looseness (many harmonics) and resonance (bump test, speed sensitivity) before balancing - "
            "balancing "
            "a resonant or loose machine does not hold.",
            "Field-balance in one plane (narrow rotors) or two planes (long rotors) to the rotor's ISO 21940-11 "
            "balance "
            "grade.",
            "Re-measure after the correction and learn a new baseline.",
        ],
        "severityHints": "Severity follows the overall velocity (ISO zone) and the 1X amplitude trend. Zone C: plan "
                         "balancing; zone D: act promptly - unbalance overloads bearings and fatigues the foundation.",
        "confirm": "Phase: horizontal and vertical 1X about 90° apart, no phase shift across the coupling (needs a "
                   "tachometer; MachineMedic reports probability instead).",
    },
    "misalignment": {
        "name": "Misalignment", "short": "MISALIGN",
        "summary": "The shaft centrelines of coupled machines are offset (parallel) or at an angle (angular), so the "
                   "coupling forces the shafts every revolution.",
        "signature": "High 2X (and 1X): 2X/1X below 50 % is usually acceptable, 50-150 % makes coupling damage likely, "
                     "above 150 % is severe misalignment. Angular: strong axial 1X/2X, axial comparable to or higher "
                     "than "
                     "radial. Parallel: radial 2X. Severe cases add 3X-10X harmonics. Higher vertical than horizontal "
                     "vibration also points to misalignment rather than unbalance.",
        "sensors": ["adxl", "imu"],
        "actions": [
            "Take an axial reading at both coupling-side bearings (set Machine ▸ Axial axis so the X arrow points "
            "along "
            "the shaft).",
            "Check for soft foot before aligning: loosen each foot bolt in turn with a dial indicator on the foot - "
            "more "
            "than ~0.05 mm movement needs shimming.",
            "Align with a laser system or reverse dial indicators to the coupling manufacturer's tolerance, allowing "
            "for "
            "thermal growth at operating temperature.",
            "Inspect the coupling elements and the bearings nearest the coupling; check pipe strain on pumps and "
            "compressors.",
        ],
        "severityHints": "2X/1X tiers (SKF CM5003): < 0.5 watch, 0.5-1.5 warning, > 1.5 alarm - combined with the ISO "
                         "zone "
                         "of the overall level.",
        "confirm": "Phase: ~180° across the coupling (axial for angular, radial for parallel offset).",
    },
    "bent_shaft": {
        "name": "Bent shaft", "short": "BENT SHAFT",
        "summary": "The shaft is bowed (permanently, or thermally after a rub or uneven heating), producing a strong "
                   "once-per-revolution axial response.",
        "signature": "Dominant 1X with high axial 1X (axial is the primary plane); 2X appears when the bend is close "
                     "to "
                     "the coupling. In the spectrum it looks like misalignment - phase is needed to tell them apart "
                     "(axial 1X ~180° out of phase across the machine).",
        "sensors": ["adxl", "imu"],
        "actions": [
            "Measure shaft run-out (TIR) with a dial indicator while turning the shaft slowly by hand.",
            "Run uncoupled (if possible): a bent motor shaft keeps its axial 1X, misalignment disappears.",
            "Check for thermal bow: vibration that changes with temperature or after a restart.",
            "Straighten or replace the shaft and inspect the bearings for overload damage.",
        ],
        "severityHints": "Confidence is limited without phase; treat as \"misalignment or bent shaft\" until run-out "
                         "has "
                         "been checked.",
    },
    "looseness": {
        "name": "Mechanical looseness", "short": "LOOSENESS",
        "summary": "Loss of stiffness at the feet, base, bearing housing or a rotating fit; the structure responds "
                   "non-linearly and produces many harmonics.",
        "signature": "Three or more running-speed harmonics (2X-10X) above ~20 % of 1X; half orders (0.5X, 1.5X, 2.5X) "
                     "for "
                     "rotating looseness; a raised noise floor and a truncated, non-repeating waveform; strongly "
                     "directional. Structural looseness (type A) shows mainly 1X, loose bolts or a cracked pedestal "
                     "(type B) 2X, loose fits (type C) a cluttered spectrum. The microphone often hears rattling or "
                     "knocking.",
        "sensors": ["adxl", "imu", "xmic", "pdm"],
        "actions": [
            "Check and torque hold-down bolts, bearing-cap bolts and the base; look for cracked feet, grout and "
            "pedestals.",
            "Check the bearing fit in the housing and on the shaft (fretting rust, polished seats).",
            "Make sure the MachineMedic nut itself is tight on a clean, flat surface - a loose sensor looks exactly "
            "like "
            "looseness.",
            "Map the amplitude around the joint: the highest reading and a phase jump locate the loose interface.",
        ],
        "severityHints": "The number and level of harmonics drive severity; half-order components (rotating looseness) "
                         "are "
                         "more serious than structural looseness.",
    },
    "bearing_outer": {
        "name": "Bearing outer race", "short": "BRG OUTER",
        "summary": "A spall or crack on the stationary outer race; every rolling element strikes it as it passes.",
        "signature": "Envelope spectrum lines at BPFO and its harmonics (2×, 3× BPFO), normally without 1X sidebands "
                     "because the defect stays in the load zone; later, non-synchronous lines (typically 3-5X) in the "
                     "velocity spectrum, rising high-frequency energy and kurtosis above 3.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Check that the bearing in the machine profile is right - BPFO is computed from its geometry.",
            "Shorten the measurement interval and trend the envelope BPFO amplitude and the HF RMS.",
            "Check lubrication: correct grease, quantity and interval (over-greasing also overheats bearings).",
            "Plan replacement at the next opportunity; inspect the removed bearing - the spall position confirms the "
            "diagnosis.",
            "Look for root causes: misalignment, overload, contamination, electrical discharge (fluting) on "
            "inverter-fed "
            "motors.",
        ],
        "severityHints": "Envelope lines only: watch and plan. Harmonics, sidebands and a raised noise floor: warning. "
                         "Visible in the velocity spectrum, broadband noise, rising temperature: alarm - by then less "
                         "than "
                         "~10 % of the residual life is left (SKF).",
    },
    "bearing_inner": {
        "name": "Bearing inner race", "short": "BRG INNER",
        "summary": "A defect on the rotating inner race; its impacts are amplitude-modulated as the defect passes in "
                   "and "
                   "out of the load zone.",
        "signature": "Envelope lines at BPFI and harmonics with sidebands spaced at 1X; BPFI is a higher, non-integer "
                     "order than BPFO (about 0.6 × balls × 1X for deep-groove bearings). Often weaker than an "
                     "outer-race "
                     "defect at the same stage because the impact travels through the rolling elements.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Confirm with the ±1X sidebands around BPFI in the envelope spectrum.",
            "Trend envelope and HF levels at a shorter interval and plan replacement.",
            "Check the shaft fit (inner-ring creep) and, on inverter-driven motors, for electrical discharge damage.",
            "Check lubrication and contamination.",
        ],
        "severityHints": "Growing number of 1X sidebands = progressing damage; any BPFI line in the velocity spectrum "
                         "= "
                         "late stage.",
    },
    "bearing_ball": {
        "name": "Bearing rolling element", "short": "BRG BALL",
        "summary": "A spall on a ball or roller; the defect strikes the inner and outer race once per spin revolution.",
        "signature": "Envelope lines at 2×BSF (the impact rate, often listed as \"ball defect\" frequency) and/or BSF, "
                     "with sidebands at the cage frequency (FTF); often intermittent because the ball's spin axis "
                     "wanders.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Trend closely: rolling-element damage can progress quickly once the cage is involved.",
            "Check lubrication and contamination (particles are the usual cause).",
            "Plan replacement; keep the old bearing for inspection.",
        ],
        "severityHints": "FTF sidebands around 2×BSF and a growing FTF line indicate that the cage is affected as "
                         "well.",
    },
    "bearing_cage": {
        "name": "Bearing cage", "short": "BRG CAGE",
        "summary": "Cage (separator) wear or damage, or rolling elements that are no longer evenly spaced.",
        "signature": "A line at FTF (≈ 0.35-0.45X, sub-synchronous) and its harmonics, plus FTF sidebands on the other "
                     "bearing frequencies; usually appears late, together with rolling-element damage.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Plan replacement soon - cage failures can seize a bearing suddenly.",
            "Check for lubrication starvation, excessive speed or misalignment.",
            "Rule out belt frequency and oil whirl, which are also sub-synchronous.",
        ],
        "severityHints": "A clear FTF line is a late-stage indication: treat as warning or higher.",
    },
    "bearing_wear": {
        "name": "Bearing wear / lubrication", "short": "BRG WEAR",
        "summary": "General bearing distress - poor lubrication, wear or distributed damage - without one clean defect "
                   "frequency.",
        "signature": "Raised high-frequency acceleration (HF RMS), kurtosis rising above ~3.5 and a rising crest "
                     "factor "
                     "(impulsiveness), a raised non-synchronous noise floor (\"haystack\"); acoustically more "
                     "high-frequency noise and impulses. Very late: kurtosis and crest fall back while the RMS keeps "
                     "rising.",
        "sensors": ["adxl", "xmic", "pdm", "imu"],
        "actions": [
            "Lubricate with the specified grease and quantity and re-measure after ~30 minutes: if the HF level drops, "
            "lubrication was the issue.",
            "Check the grease condition, seals and contamination.",
            "If the levels do not drop after lubrication, plan replacement.",
            "Compare with the baseline and with the other bearing of the same machine.",
        ],
        "severityHints": "Judge against the machine's own baseline, not absolute numbers. \"Kurtosis > 1.5 × baseline "
                         "and "
                         "> 3.5\" is an engineering default, not a published limit.",
    },
    "gear_mesh": {
        "name": "Gear mesh", "short": "GEAR MESH",
        "summary": "Problems in a gear pair: tooth wear, eccentricity, backlash, cracked or broken teeth, misaligned "
                   "gears.",
        "signature": "Gear mesh frequency GMF = teeth × shaft speed and its harmonics rising, with sidebands spaced at "
                     "the "
                     "shaft speed of the faulty gear (more and stronger sidebands = more damage). Gear whine at GMF in "
                     "the microphone. GMF is often above the accelerometer's bandwidth - then only the microphone can "
                     "see it.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Enter the tooth count of the gear on the measured shaft (Machine ▸ Gear teeth).",
            "Check the oil level and condition (particles, magnetic plug, water).",
            "Inspect the tooth contact pattern and backlash.",
            "Trend GMF amplitude and the number of sidebands; loose bearing housings also modulate GMF.",
        ],
        "severityHints": "Rising sidebands matter more than the GMF amplitude itself, which also changes with load.",
    },
    "blade_pass": {
        "name": "Blade / vane pass", "short": "BLADE PASS",
        "summary": "Hydraulic or aerodynamic forcing at the blade/vane pass frequency in fans, pumps and compressors.",
        "signature": "BPF = blades × 1X (and harmonics) high; grows with off-design operation (recirculation, "
                     "throttling), an impeller too close to the cut-water/volute, or uneven gaps. Audible as a tone.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Check the operating point against the pump/fan curve (throttled valves, closed dampers, clogged filters).",
            "Check the impeller-to-cut-water / volute gap and the impeller for damage.",
            "Check inlet conditions (vortices, obstructions, ducting).",
            "If BPF coincides with a natural frequency (bump test), expect amplification.",
        ],
        "severityHints": "Compare with the baseline at the same operating point - flow changes alter BPF levels.",
    },
    "electrical": {
        "name": "Electrical (2× line frequency)", "short": "ELECTRICAL",
        "summary": "Magnetic forces in an AC motor: uneven air gap (static eccentricity), stator problems, soft foot, "
                   "unbalanced supply.",
        "signature": "Vibration at exactly 2 × line frequency (100 Hz / 120 Hz), distinct from 2X running speed "
                     "(resolving "
                     "them on a 2-pole motor needs ~0.25 Hz resolution); 100/120 Hz magnetostriction hum in the "
                     "microphone; disappears the instant the power is cut, while mechanical vibration decays with "
                     "speed.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Power-off test: watch the vibration when the power is cut - an immediate drop means electrical.",
            "Check supply voltage balance and the current in each phase.",
            "Check for soft foot - a distorted frame changes the air gap and raises 2×LF.",
            "Have the air gap and stator checked by a motor shop if 2×LF persists.",
        ],
        "severityHints": "2×LF depends on load and soft foot; compare with the baseline at the same load.",
    },
    "rotor_bar": {
        "name": "Rotor bar", "short": "ROTOR BAR",
        "summary": "Broken or cracked rotor bars or end rings in an induction motor, causing a pulsating torque.",
        "signature": "1X (and 2X) with sidebands at the pole-pass frequency Fp = poles × slip frequency (typically "
                     "0.5-4 "
                     "Hz); an audible beat or \"wow\" at Fp. Needs the number of motor poles and a fine resolution "
                     "(long "
                     "capture).",
        "sensors": ["adxl", "imu"],
        "actions": [
            "Set Machine ▸ Motor poles and use the longest capture (adxl.n) for the finest resolution.",
            "Confirm with motor current signature analysis (sidebands at line frequency ± Fp in the current spectrum).",
            "Rule out a cyclic load (reciprocating compressors, crushers), which also modulates 1X.",
            "Plan a motor repair - broken bars spread and can damage the stator.",
        ],
        "severityHints": "The higher and more numerous the Fp sidebands, the more bars are affected.",
    },
    "cavitation": {
        "name": "Cavitation / flow noise", "short": "CAVITATION",
        "summary": "Vapour bubbles form in low-pressure regions of a pump and collapse violently, eroding the "
                   "impeller.",
        "signature": "Random, broadband high-frequency noise and vibration without discrete peaks; a \"gravel\" sound; "
                     "high "
                     "spectral flatness in the microphone; envelope spectrum without clear periodicity (unlike "
                     "bearings); "
                     "strongly dependent on flow and suction pressure.",
        "sensors": ["xmic", "pdm", "adxl"],
        "actions": [
            "Check NPSH available against NPSH required: suction pressure, clogged suction strainer, throttled suction "
            "valve, liquid temperature.",
            "Run closer to the best-efficiency point; avoid low-flow recirculation.",
            "Check for air entrainment and vortexing at the suction.",
            "Inspect the impeller for pitting at the next opportunity.",
        ],
        "severityHints": "Continuous cavitation erodes an impeller within weeks; intermittent cavitation is a watch "
                         "item. "
                         "Point the external mic at the pump casing near the suction for the best signal.",
    },
    "rub": {
        "name": "Rub / squeal", "short": "RUB",
        "summary": "A rotating part contacts a stationary one (seal, shroud, guard, wear ring) - or a belt slips.",
        "signature": "Sub-harmonics (½X, ⅓X) and harmonics, a truncated (clipped) waveform, 1X changes from thermal "
                     "bow "
                     "(Newkirk effect); acoustically a squeal or screech (narrow-band high-frequency tone). On belt "
                     "drives: squeal = slip, chirp = pulley misalignment.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Hold the external mic module close to seals, guards, couplings and belts to localise the sound.",
            "Check for bent guards, thermal growth, worn bearings letting the shaft drop.",
            "On belt drives check tension and pulley alignment (a short water spray silences a slipping belt).",
            "Stop and inspect if the rub comes with a rising 1X (thermal bow).",
        ],
        "severityHints": "A continuous full rub is serious; a light, intermittent rub (e.g. at start-up) is a watch "
                         "item.",
    },
    "subsync": {
        "name": "Sub-synchronous (whirl / belt)", "short": "SUBSYNC",
        "summary": "Vibration below running speed: oil whirl in journal bearings, belt problems, cage frequency or "
                   "rub.",
        "signature": "A line between ~0.2X and 0.8X. Oil whirl 0.38-0.49X (journal bearings only); belt frequency "
                     "(always "
                     "below 1X) and its harmonics on belt drives; FTF 0.35-0.45X on rolling bearings; an exact 0.5X "
                     "usually means looseness or rub instead.",
        "sensors": ["adxl", "imu"],
        "actions": [
            "Belt drive: compute the belt frequency (π × pulley diameter × rpm / belt length) and inspect belt "
            "condition "
            "and tension.",
            "Journal bearings: check oil temperature and viscosity, bearing clearance and load.",
            "Check whether the frequency tracks speed (whirl, belt) or locks onto a natural frequency (oil whip - "
            "dangerous).",
            "Compare with the FTF of the configured bearing.",
        ],
        "severityHints": "Oil whip (locked to the first critical speed) is an alarm; belt-frequency peaks are usually "
                         "watch/warning.",
    },
    "resonance": {
        "name": "Resonance", "short": "RESONANCE",
        "summary": "A forcing frequency (1X, 2X, blade pass, gear mesh) coincides with a natural frequency of the "
                   "structure "
                   "and is amplified.",
        "signature": "Very high amplitude at one frequency, a narrow peak, strongly directional, very sensitive to "
                     "small "
                     "speed changes; a bump test shows a natural frequency within about ±20 % of the forcing frequency "
                     "(a support counts as rigid when its natural frequency is at least 25 % above the excitation).",
        "sensors": ["adxl", "imu"],
        "actions": [
            "Run a bump test with the machine stopped (Machine ▸ Bump test): tap the structure near the sensor 3-5 "
            "times.",
            "If possible change the speed by ±10 % and see whether the amplitude drops sharply.",
            "Detune: add stiffness (bracing) or mass, or move the operating speed away from the natural frequency.",
            "Do not balance a machine that runs at resonance before it is detuned - the result will not hold.",
        ],
        "severityHints": "Severity follows the amplitude (ISO zone); the fix is structural, not balancing.",
    },
    "anomaly": {
        "name": "Deviation from baseline", "short": "ANOMALY",
        "summary": "The machine's signature differs from its learned healthy baseline, even though no specific fault "
                   "rule "
                   "fired.",
        "signature": "Anomaly score = RMS of the z-scores of ~24 features (velocity, orders, HF level, kurtosis, "
                     "acoustic "
                     "level, octave bands) against the baseline learned on this profile and point. ~1 is normal "
                     "scatter, "
                     "above the threshold (default 3) is a significant change.",
        "sensors": ["adxl", "xmic", "pdm"],
        "actions": [
            "Look at which features deviate most (shown in the evidence) and inspect them in the Vibration and "
            "Acoustic "
            "views.",
            "Make sure the measurement point, mounting, speed and load match the baseline conditions.",
            "After maintenance (balancing, alignment, bearing change) learn a new baseline.",
        ],
        "severityHints": "Configurable threshold (Machine ▸ Thresholds ▸ anomaly). A slowly rising trend is more "
                         "meaningful "
                         "than a single high score.",
    },
    "sensor": {
        "name": "Measurement quality", "short": "SENSOR",
        "summary": "The measurement itself is questionable: clipping, data gaps, loose mounting, microphone not "
                   "connected "
                   "or a signal near the noise floor.",
        "signature": "Samples at full scale (clipping), FIFO overruns, an unusual gravity vector (tilted or loose "
                     "mount), a "
                     "spectrum dominated by a mounting resonance, or levels near the sensor's noise floor.",
        "sensors": ["adxl", "imu", "xmic", "pdm"],
        "actions": [
            "If clipped, increase the accelerometer range (Sensors ▸ ADXL345 ▸ Range).",
            "Tighten the mounting nut on a clean, flat, paint-free surface (or use a stud / magnet pad).",
            "Check the external mic module wiring and the gain (Sensors ▸ External mic ▸ Gain).",
            "Keep the device still and away from knocks during a capture.",
        ],
        "severityHints": "Diagnoses from a flagged capture are unreliable - fix the measurement first.",
    },
}

ORDER = ["none", "unbalance", "misalignment", "bent_shaft", "looseness", "bearing_outer", "bearing_inner",
         "bearing_ball", "bearing_cage", "bearing_wear", "gear_mesh", "blade_pass", "electrical", "rotor_bar",
         "cavitation", "rub", "subsync", "resonance", "anomaly", "sensor"]

_ENTRY_KEYS = ("name", "short", "summary", "signature", "sensors", "actions", "severityHints", "confirm")


def get(key: Any) -> dict:
    """Entry for a fault key or protocol index (never None): ``key, name, short, summary, signature, sensors,
    actions, severityHints, confirm``.  Unknown keys get a readable stub (``bearing_foo`` -> ``Bearing foo``)."""
    if isinstance(key, bool):
        key = None
    elif not isinstance(key, str) and key is not None:
        try:
            i = int(key)                       # protocol index (int, numpy int, float)
            key = ORDER[i] if 0 <= i < len(ORDER) else None
        except (TypeError, ValueError):
            key = str(key)
    if key and key in FAULTS:
        e = copy.deepcopy(FAULTS[key])
        e["key"] = key
        e.setdefault("confirm", "")
        return e
    if key:
        s = str(key).replace("_", " ")
        name = s[:1].upper() + s[1:]
    else:
        name = "Unknown"
    return {"key": key, "name": name, "short": name.upper(), "summary": "", "signature": "", "sensors": [],
            "actions": [], "severityHints": "", "confirm": ""}


def fault_name(key: Any) -> str:
    """Display name of a fault key (``get(key)['name']``)."""
    return get(key)["name"]


# --------------------------------------------------- fault-to-sensor matrix ---
# 'P' primary evidence, 'S' supporting / confirming.
MATRIX_SENSORS = ["adxl", "imu", "xmic", "pdm"]
MATRIX: dict[str, dict[str, str]] = {
    "unbalance": {"adxl": "P", "imu": "S"},
    "misalignment": {"adxl": "P", "imu": "S"},
    "bent_shaft": {"adxl": "P", "imu": "S"},
    "looseness": {"adxl": "P", "imu": "S", "xmic": "S", "pdm": "S"},
    "bearing_outer": {"adxl": "P", "xmic": "S", "pdm": "S"},
    "bearing_inner": {"adxl": "P", "xmic": "S", "pdm": "S"},
    "bearing_ball": {"adxl": "P", "xmic": "S", "pdm": "S"},
    "bearing_cage": {"adxl": "P", "xmic": "S", "pdm": "S"},
    "bearing_wear": {"adxl": "P", "imu": "S", "xmic": "S", "pdm": "S"},
    "gear_mesh": {"adxl": "P", "xmic": "P", "pdm": "S"},
    "blade_pass": {"adxl": "P", "xmic": "S", "pdm": "S"},
    "electrical": {"adxl": "P", "xmic": "S", "pdm": "S"},
    "rotor_bar": {"adxl": "P", "imu": "S"},
    "cavitation": {"xmic": "P", "pdm": "S", "adxl": "S"},
    "rub": {"adxl": "P", "xmic": "P", "pdm": "S"},
    "subsync": {"adxl": "P", "imu": "S"},
    "resonance": {"adxl": "P", "imu": "S"},
    "anomaly": {"adxl": "P", "xmic": "P", "pdm": "S"},
    "sensor": {"adxl": "P", "imu": "S", "xmic": "S", "pdm": "S"},
}
MATRIX_ROWS: list[dict] = [dict({"fault": k}, **MATRIX.get(k, {})) for k in ORDER if k != "none"]


def matrix_role(fault: Any, sensor: Any) -> str:
    """``'P'`` (primary), ``'S'`` (supporting) or ``''``."""
    return (MATRIX.get(str(fault)) or {}).get(str(sensor), "")


matrix = SimpleNamespace(sensors=MATRIX_SENSORS, rows=MATRIX_ROWS, role=matrix_role)


# ---------------------------------------------------- not assessable hints ---
def not_assessable(key: Any, ctx: Mapping | Any = None) -> dict | None:
    """Why a rule could not run and what to change -> ``{"text": str, "action": dict | None}``.

    ``ctx`` (dict or object): ``enabled`` = callable ``sensor_id -> bool | None`` or a mapping ``{sensor_id: bool}``
    (False = disabled; None/missing = unknown), ``plugged`` = external mic plugged (bool | None).
    An ``action`` is ``{"label", "setting", "value"}`` (change a device setting) or ``{"label", "view"}``
    (open a page)."""
    def pick(name: str) -> Any:
        if ctx is None:
            return None
        if isinstance(ctx, Mapping):
            return ctx.get(name)
        return getattr(ctx, name, None)

    enabled = pick("enabled")
    plugged = pick("plugged")

    def off(sid: str) -> bool:
        try:
            if callable(enabled):
                v = enabled(sid)
            elif isinstance(enabled, Mapping):
                v = enabled.get(sid)
            else:
                v = None
        except Exception:
            v = None
        return v is False or (isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0) or v == "0"

    def hint(text: str, action: dict | None = None) -> dict:
        return {"text": text, "action": action}

    def sensor_action(sid: str, label: str) -> dict:
        return {"label": "Enable " + label, "setting": sid + ".en", "value": "1"}

    def machine(label: str | None = None) -> dict:
        return {"label": label or "Open machine profile", "view": "machine"}

    k = str(key) if key is not None else ""
    adxl = sensor_action("adxl", "ADXL345")
    xmic = sensor_action("xmic", "external mic")
    if k in ("unbalance", "misalignment", "bent_shaft", "looseness", "subsync"):
        if off("adxl") and off("imu"):
            return hint("Needs an accelerometer: enable the ADXL345 (or the onboard IMU).", adxl)
        return hint("Needs the running speed: set the RPM (Machine ▸ RPM) or let auto speed detection lock onto 1X.",
                    machine("Set RPM"))
    if k in ("bearing_outer", "bearing_inner", "bearing_ball", "bearing_cage"):
        if off("adxl"):
            return hint("Bearing envelope analysis needs the ADXL345.", adxl)
        return hint("Select the bearing of this measuring point (Machine ▸ Bearing) so BPFO/BPFI/BSF/FTF can be "
                    "computed; the running speed must be known.", machine("Select bearing"))
    if k == "bearing_wear":
        return hint("Needs the ADXL345 (HF level, kurtosis) and ideally a microphone.", adxl)
    if k == "gear_mesh":
        return hint("Enter the number of gear teeth on the measured shaft (Machine ▸ Gear teeth). Above the "
                    "accelerometer bandwidth GMF is checked with a microphone.", machine("Set gear teeth"))
    if k == "blade_pass":
        return hint("Enter the number of fan blades or pump vanes (Machine ▸ Blades/vanes).", machine("Set blades"))
    if k == "electrical":
        if off("adxl"):
            return hint("Needs the ADXL345 to resolve 2× line frequency.", adxl)
        return hint("Needs the line frequency (Machine ▸ Line freq) and a resolution fine enough to separate 2×LF "
                    "from 2X (longer capture).", machine("Set line frequency"))
    if k == "rotor_bar":
        return hint("Set the number of motor poles (Machine ▸ Motor poles) and use the longest accelerometer "
                    "capture for ~0.1 Hz resolution.", machine("Set motor poles"))
    if k == "cavitation":
        if off("xmic") and off("pdm"):
            return hint("Cavitation is detected acoustically: enable a microphone (external mic preferred).", xmic)
        if plugged is False:
            return hint("Plug the external microphone into the TRRS jack and point it at the pump casing.", None)
        return hint("Mainly meaningful for pumps (Machine ▸ Type = Pump) with the external mic near the suction.",
                    machine("Set machine type"))
    if k == "rub":
        if off("xmic") and off("pdm"):
            return hint("Squeal detection needs a microphone; sub-harmonics need the running speed.", xmic)
        return hint("Needs the running speed (Machine ▸ RPM or auto speed).", machine("Set RPM"))
    if k == "resonance":
        return hint("Run a bump test (Machine ▸ Bump test) with the machine stopped; resonance is then checked "
                    "against 1X, 2X, BPF and GMF.", {"label": "Open bump test", "view": "machine"})
    if k == "anomaly":
        return hint("Learn a baseline while the machine is known to be healthy (Automatic Diagnostic ▸ Baseline, "
                    "~10 captures).", {"label": "Learn baseline", "view": "autodiag"})
    if k == "sensor":
        return hint("Measurement-quality checks need at least one enabled sensor.", adxl)
    return hint("Not enough data or configuration for this rule.", None)


notAssessable = not_assessable

# ---------------------------------------------------------------- glossary ---
GLOSSARY: list[dict] = [
    {"term": "1X, 2X … (orders)", "def": "Multiples of the shaft running speed. 1X at 1480 RPM is 24.7 Hz; 2X is 49.3 "
                                         "Hz. "
                                         "Order analysis makes spectra comparable across speeds."},
    {"term": "CPM", "def": "Cycles per minute = Hz × 60. Common in vibration practice because 1X in CPM equals the "
                           "RPM."},
    {"term": "RMS / peak / peak-to-peak", "def": "RMS is the energy-equivalent level used by ISO standards; peak is "
                                                 "the "
                                                 "largest excursion from the mean; peak-to-peak is max − min (used for "
                                                 "displacement)."},
    {"term": "Velocity RMS (overall)", "def": "Broadband vibration velocity in mm/s RMS over 10-1000 Hz - the quantity "
                                              "ISO "
                                              "10816/20816 severity zones are based on."},
    {"term": "Acceleration / velocity / displacement", "def": "The same vibration seen three ways: displacement "
                                                              "emphasises "
                                                              "low frequencies, velocity is flat for most machinery "
                                                              "faults, "
                                                              "acceleration emphasises high frequencies (bearings, "
                                                              "gears)."},
    {"term": "ISO zones A-D", "def": "A: new machine, B: unrestricted long-term operation, C: limited operation only, "
                                     "D: "
                                     "damage likely. Limits depend on machine class or group and foundation "
                                     "stiffness."},
    {"term": "Crest factor", "def": "Peak ÷ RMS. 1.41 for a pure sine; higher values mean impacts (bearing damage, "
                                    "looseness, cavitation). Falls again in very late bearing damage."},
    {"term": "Kurtosis", "def": "Fourth statistical moment of the waveform: 3 for random (Gaussian) vibration, higher "
                                "when "
                                "impulsive. A sensitive early indicator of bearing damage."},
    {"term": "Envelope (demodulation)", "def": "The signal is band-pass filtered around a structural resonance, "
                                               "rectified "
                                               "and low-pass filtered; repetitive impacts (bearing defects) then show "
                                               "as "
                                               "clear lines at their repetition rate."},
    {"term": "BPFO / BPFI", "def": "Ball pass frequency of the outer / inner race: the rate at which rolling elements "
                                   "pass a "
                                   "point on the race. Computed from ball count, ball and pitch diameters and contact "
                                   "angle."},
    {"term": "BSF / 2×BSF", "def": "Ball spin frequency. A defect on a ball hits both races, so it shows at 2×BSF (the "
                                   "\"ball defect\" frequency in many tables)."},
    {"term": "FTF", "def": "Fundamental train (cage) frequency, about 0.4X - the speed of the cage."},
    {"term": "GMF", "def": "Gear mesh frequency = number of teeth × shaft speed of that gear."},
    {"term": "BPF", "def": "Blade (or vane) pass frequency = number of blades × shaft speed."},
    {"term": "2×LF", "def": "Twice the mains (line) frequency: 100 Hz in 50 Hz countries, 120 Hz in 60 Hz countries. "
                            "Magnetic forces in AC motors and transformers vibrate and hum at 2×LF."},
    {"term": "Pole-pass frequency", "def": "Fp = number of poles × slip frequency of an induction motor; sidebands at "
                                           "±Fp "
                                           "around 1X indicate broken rotor bars."},
    {"term": "Harmonics / sidebands", "def": "Harmonics are integer multiples of a frequency; sidebands are lines "
                                             "spaced "
                                             "evenly on both sides of a carrier (e.g. ±1X around BPFI), caused by "
                                             "modulation."},
    {"term": "Sub-synchronous", "def": "Below running speed (< 1X): oil whirl, belt frequencies, cage frequency, "
                                       "rubs."},
    {"term": "Noise floor", "def": "The broadband level between discrete peaks. A rising floor indicates looseness, "
                                   "late "
                                   "bearing damage or cavitation."},
    {"term": "Natural frequency / resonance", "def": "A frequency at which a structure vibrates freely. When a forcing "
                                                     "frequency coincides with it, small forces cause large "
                                                     "vibration."},
    {"term": "Bump test", "def": "An impact test: tap the stopped machine and measure the ringing to find natural "
                                 "frequencies."},
    {"term": "Baseline / anomaly score", "def": "A statistical fingerprint of the healthy machine; the anomaly score "
                                                "measures how many standard deviations the current signature is away "
                                                "from "
                                                "it."},
    {"term": "dB SPL / dB(A)", "def": "Sound pressure level re 20 µPa. dB(A) applies the A-weighting curve that "
                                      "approximates "
                                      "human hearing (−26 dB at 63 Hz, 0 dB at 1 kHz)."},
    {"term": "Octave bands", "def": "Frequency bands one octave wide (63, 125 … 16k Hz centres, IEC 61260). Band "
                                    "levels "
                                    "summarise the shape of a sound spectrum."},
    {"term": "Spectral flatness", "def": "0 for a pure tone, 1 for white noise. High flatness with high HF level "
                                         "suggests "
                                         "cavitation or flow noise."},
    {"term": "Waterfall", "def": "A stack of spectra over time; reveals frequencies that drift with speed, come and "
                                 "go, or "
                                 "grow."},
    {"term": "Soft foot", "def": "A machine foot that does not sit flat; tightening it distorts the frame, causing "
                                 "misalignment-like and electrical (2×LF) vibration."},
    {"term": "NPSH", "def": "Net positive suction head. If the available NPSH falls below the pump's requirement, the "
                            "liquid "
                            "boils at the impeller eye: cavitation."},
]

# lower-case aliases (the JavaScript names: MM.kb.faults, .order, .sensors, .severity, .zones, .glossary)
faults = FAULTS
order = ORDER
sensors = SENSORS
severity = SEVERITY
zones = ZONES
glossary = GLOSSARY

__all__ = [
    "SENSORS", "SEVERITY", "SEV_KEYS", "sev", "ZONES", "ISO_CLASSES", "iso_limits", "iso_zone", "gauge_zones", "iso",
    "CWRU", "NSK", "bearing_plausible", "bearing_orders", "bearing_from_label", "resolve_bearing",
    "resolve_bearing_for_device", "bearing_library", "bearings", "G", "P_REF", "OCTAVES", "ORDERS", "ORDER_LABELS",
    "acc_to_vel", "acc_to_disp", "db_spl", "a_weight_gain", "a_weight_db", "pole_pass", "phys", "FAULTS", "ORDER",
    "get", "fault_name", "MATRIX_SENSORS", "MATRIX", "MATRIX_ROWS", "matrix_role", "matrix", "not_assessable",
    "GLOSSARY",
]
