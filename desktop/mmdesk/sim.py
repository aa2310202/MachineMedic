# SPDX-License-Identifier: MIT
"""The demo device: a MachineMedic firmware simulation behind a :class:`~mmdesk.links.Link`.

:class:`SimFirmware` parses the same command lines as the real
firmware (``firmware/MachineMedic/src/comms/Commands.cpp``) and answers with real binary frames, CRC and
all, built by the encoders of ``tools/mmproto.py``; :class:`SimLink` connects it to the app like a serial
port.  The demo (and the tests) therefore exercise the whole protocol path exactly as with a device: frame
parser, assemblers, command queue, schema / settings paging, subscriptions, trend paging, raw streaming.
Nothing outside this module special-cases the simulator.

Machine model (one model feeds spectra, waveforms, raw streams, features and the diagnosis)
------------------------------------------------------------------------------------------
* a 1480 RPM motor-driven machine with a 6205 bearing; per scenario (:data:`SCENARIOS`) spectral lines in
  mm/s RMS per axis (Z radial vertical, Y radial horizontal, X axial), a noise floor, bearing impacts that
  ring a structural resonance, envelope lines and acoustic tones / broadband bands;
* captures as configured: ADXL345 800 Hz x 2048 samples, IMU ~833 Hz x 1024, external mic 32 kHz x 8192,
  onboard mic 16 kHz x 4096;
* raw streams (firmware 1.3.0: up to four sensors at once) synthesise the same model continuously:
  phase-continuous lines, noise shaped like the spectra, impacts at the defect rate, gravity on the
  accelerometers (Z up), the onboard IMU seeing the same vibration a little weaker plus its own noise;
* spectra are amplitude-corrected Hann spectra like the firmware's: a line of RMS A reads A in its bin
  (on-bin; Hann scalloping off-bin) and A as a peak, order or band line (power of +/- 2 bins / ENBW 1.5);
  band values divide power sums by the ENBW (:data:`SPEC_ENBW`).

Firmware 1.4.0: manual analysis first, Automatic Diagnostic optional
-------------------------------------------------------------------
* Captures (``measure``, ``monitor``) always produce the measurement documents (LIVE, FEATURES, SPECTRUM,
  WAVEFORM).  The fault diagnosis (DIAG frames, findings, health, baseline anomaly) and the alarms run only
  while Automatic Diagnostic is on (``autodiag start [auto|profile]`` / ``autodiag stop``, ``"autodiag"``
  events, HELLO ``autodiag``); while it is off LIVE carries alarmLevel / health / topFault / topConf 0,
  anomaly NaN and trend records no diagnosis.  ``diag.auto`` ("Start at power-up") starts it when a session
  opens; setup ``auto`` analyses and diagnoses without machine details (speed estimated, no bearing / gear
  teeth / blades / poles), ``profile`` with the active machine profile.  Entering idle (the recording
  stopped) ends it, like App::enterMode().
* FEATURES of the accelerometers carry the six-band method (``bands`` + ``axes.<a>.bands``).
* ``measure`` honours ``fft.avg``: N captures whose spectra are combined per ``fft.avgmode`` (as the
  firmware's SpectrumStore does for every analysis capture); only the last one is analysed and published,
  progress in LIVE covers all N.

The settings registry is the firmware's (``mmdesk/data/fw_schema.json``, generated from the golden
``schema`` pages by ``desktop/tools/sync_schema.py``); a few settings steer the model (``m.rpm``,
``m.line``, ``adxl.odr``, ``adxl.n``, ``imu.odr``, ``xmic.rate``, ``pdm.rate``, ``audio.fft`` ...).  Keys
that firmware 1.4.0 added (:data:`FW14_DEFAULTS`) work with their documented defaults while the registry
predates them.

Timing
------
Every timer goes through a small scheduler: ``call_later(delay_s, fn) -> handle`` (``handle.cancel()``),
``call_soon(fn)`` and ``time() -> float`` seconds.  :class:`AsyncioScheduler` (the default) runs on the
asyncio loop that opens the link; :class:`ManualScheduler` is virtual time for tests.  Output is queued and
handed to ``Link.on_data`` from a ``call_soon`` callback, never re-entrantly from inside ``write()``.
"""
from __future__ import annotations

import asyncio
import heapq
import json
import math
import os
import re
import sys
import time as _time
from collections import deque
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np

from .links import Link, LinkError
from .proto import mp

# ================================================================== constants ===
FW_VERSION = "1.4.0"
FW_BUILD = "simulator"
SIM_NAME = "MachineMedic-SIM1"
SIM_ADDR = "00:00:00:5e:00:53"
STREAM_MAX = 4                     # sensors one "stream" command may combine (HELLO streamMax)

TWO_PI = 2.0 * math.pi
SQRT2 = math.sqrt(2.0)
G_MMS2 = 9806.65                   # mm/s^2 per g
P_REF = 20e-6                      # Pa, 0 dB SPL

SLOTS = list(mp.SLOTS)
FAULTS = list(mp.FAULTS)
MODES = list(mp.MODES)
SEVERITIES = list(mp.SEVERITIES)
ZONES = list(mp.ZONES)
AXES = ("x", "y", "z")
# Spectrum slot -> (source sensor, axis or None, kind); mirrors SpectrumStore::slotFor.
SLOT_INFO = [(0, 0, 0), (0, 1, 0), (0, 2, 0), (0, 2, 2), (1, 0, 0), (1, 1, 0), (1, 2, 0),
             (2, None, 3), (2, None, 2), (3, None, 3), (3, None, 2)]
# Display names, protocol.md section 5 (firmware faultName()).
FAULT_NAMES = {
    "none": "—", "unbalance": "Unbalance", "misalignment": "Misalignment", "bent_shaft": "Bent shaft",
    "looseness": "Mechanical looseness", "bearing_outer": "Bearing outer race", "bearing_inner": "Bearing inner race",
    "bearing_ball": "Bearing rolling element", "bearing_cage": "Bearing cage", "bearing_wear": "Bearing wear / lubrication",
    "gear_mesh": "Gear mesh", "blade_pass": "Blade / vane pass", "electrical": "Electrical (2× line frequency)",
    "rotor_bar": "Rotor bar", "cavitation": "Cavitation / flow noise", "rub": "Rub / squeal",
    "subsync": "Sub-synchronous (whirl / belt)", "resonance": "Resonance", "anomaly": "Deviation from baseline",
    "sensor": "Measurement quality",
}

ADXL_SCALE = 0.0039                # g per count (ADXL345 full resolution: 3.9 mg/LSB)
IMU_SCALE = 0.0002                 # fallback scale of an all-zero IMU waveform
AUDIO_SCALE = 0.001                # fallback scale of an all-zero audio waveform
IMU_ODR = [104, 208, 416, 833]     # imu.odr options "~100 Hz" .. "~800 Hz"
GRAVITY = (0.021, -0.007, 0.9996)  # g on X, Y, Z: the sensor sits Z up, tilted 1.2 deg / -0.4 deg (FEATURES dc)
AX_IMPACT = {"x": 0.5, "y": 0.75, "z": 1.0}   # bearing impacts are strongest radially (Z)
LOG_CAPACITY = 1536                # storage::logCapacity(): 12 flash pages x 128 records
TREND_DAYS = 7
TREND_STEP_S = 600
TREND_CHUNK = 120                  # records per TREND frame (USB; BLE sends 30)
WAVE_DEFAULT_POINTS = 1024         # "wave" / wave subscriptions: decimate to <= this
SPEC_CHUNK = 2000                  # bins per SPECTRUM frame (USB)
WAVE_CHUNK = 2000                  # samples per WAVEFORM frame (USB)
PAGE_LIMIT = 3700                  # Commands.cpp kPageLimit: every schema / get-all frame stays < 4 KB
MAX_LINE = mp.MAX_COMMAND_LEN      # 190 characters

# Raw streaming (Commands.cpp cmdStream, Comms.cpp): sensors in protocol order; the k streamed sensors
# share the 384-int16 USB staging space, so a RAW chunk holds at most floor(384 / k / channels) frames.
STREAM_SENSORS = ("adxl", "imu", "pdm", "xmic")
STREAM_STAGE = 384
STREAM_TICK_S = 0.02               # synthesis / emission period
STREAM_BACKLOG_S = 2.0             # a GUI stall is caught up (as a serial reader thread would); longer: dropped
STREAM_USAGE = "usage: stream <adxl|imu|pdm|xmic|all>[,...] [csv] | stream off"

# Bearing truth of the simulated machine: SKF 6205-2RS (CWRU factors, x 1X).
BRG = {"bpfo": 3.5848, "bpfi": 5.4152, "bsf2": 4.7135, "ftf": 0.3983}
# Geometry behind the m.brg options 2.. (analysis/Bearings.cpp): balls, ball dia mm, pitch dia mm, angle deg.
BEARING_LIB = [
    (9, 7.94, 39.04, 0), (8, 6.7462, 28.499, 0), (7, 4.762, 18.0, 0), (8, 4.762, 20.0, 0), (9, 4.762, 23.5, 0),
    (8, 4.762, 20.0, 0), (7, 5.953, 22.0, 0), (8, 5.953, 25.0, 0), (8, 7.938, 33.5, 0), (9, 9.525, 46.0, 0),
    (9, 11.112, 53.5, 0), (9, 11.906, 60.0, 0), (6, 7.144, 22.5, 0), (7, 7.938, 28.5, 0), (7, 8.731, 32.0, 0),
    (7, 9.525, 36.0, 0), (8, 10.319, 43.5, 0), (8, 11.906, 51.0, 0),
]
# Zone A/B, B/C, C/D limits in mm/s RMS per m.iso option (ISO 10816-1 classes, ISO 10816-3 groups).
ISO_LIMITS = [[0.71, 1.8, 4.5], [1.12, 2.8, 7.1], [1.8, 4.5, 11.2], [2.8, 7.1, 18], [1.4, 2.8, 4.5],
              [2.3, 4.5, 7.1], [2.3, 4.5, 7.1], [3.5, 7.1, 11.8]]
# Integer settings where 0 is shown (and accepted) as a word (Settings.cpp zeroAlias()).
ZERO_ALIAS = {"disp.dim": "Never", "disp.off": "Never", "pwr.sleep": "Never", "m.teeth": "None", "m.blades": "None"}

COMMANDS = ["help", "info", "version", "status", "schema", "get", "set", "save", "defaults", "profile", "measure",
            "monitor", "autodiag", "hold", "sub", "unsub", "spec", "wave", "stream", "plot", "log", "baseline", "bump",
            "cal", "selftest", "cancel", "ack", "time", "mode", "name", "reboot", "dfu", "sleep", "stats"]

# Automatic Diagnostic (firmware 1.4.0): setups by diag.setup value; usage text of the "autodiag" command.
AUTODIAG_SETUPS = ("auto", "profile")
AUTODIAG_USAGE = "usage: autodiag [status] | autodiag start [auto|profile] | autodiag stop"
# Settings firmware 1.4.0 added or changed, with their defaults: used for keys the registry (fw_schema.json)
# does not hold yet.  diag.auto ("Start at power-up") defaults to 0 since 1.4.0 (the firmware migrates old
# records to 0), so it is 0 here even while an older registry still announces 1.
FW14_DEFAULTS: dict[str, Any] = {
    "diag.auto": 0, "diag.setup": 0,
    "band.e0": 0.20, "band.e1": 0.80, "band.e2": 1.20, "band.e3": 2.20, "band.e4": 3.80, "band.e5": 10.20,
    "view.bands": 1, "view.peaks": 1,
}
BAND_EDGES_DEFAULT = (0.20, 0.80, 1.20, 2.20, 3.80, 10.20)      # band.e0 .. band.e5, orders of 1X
# The spectra are amplitude-corrected like the firmware's Hann spectra (dsp/SpectrumTools.cpp): an on-bin line reads
# its RMS in its bin and half of it in each neighbour, noise bins sit at the ENBW-raised level.  Every power sum is
# therefore divided by the window's equivalent noise bandwidth (band RMS = sqrt(sum(a^2) / ENBW)) and a line's
# amplitude is the power of +/- ceil(ENBW) bins around its largest bin (powerSum(): peaks, orders, six bands).
SPEC_ENBW = 1.5                                                 # Hann, bins
_ENBW_G = max(1, math.ceil(SPEC_ENBW))                          # +/- bins of a line's power sum
# Subscription names in the firmware's order (Commands.cpp writeSubs()).
SUB_FLAGS = ["live", "diag", "features", "events", "log"]
WAVE_SUBS = ["wave:adxl:x", "wave:adxl:y", "wave:adxl:z", "wave:imu:x", "wave:imu:y", "wave:imu:z", "wave:pdm", "wave:xmic"]
SUB_ORDER = SUB_FLAGS + ["spec:" + s for s in SLOTS] + WAVE_SUBS
SUBS_BIN_DEFAULT = ("live", "diag", "events")

# Calibration wizards as App::startCalibration() sets them up: name, steps, the prompt of step 0 and,
# for value steps, the value the user enters (label, min, max, default, step).
CAL_TYPES = {
    "adxl_flat": {"name": "Accel offset (flat)", "steps": 1, "prompt": "Put the sensor on a level, still surface, then confirm"},
    "adxl_6pt": {"name": "Accel 6-point", "steps": 6, "prompt": "Place +Z up (any face order), hold still, confirm"},
    "imu_flat": {"name": "IMU offset (flat)", "steps": 1, "prompt": "Put the device flat and still, then confirm"},
    "xmic_spl": {"name": "Ext mic level", "steps": 1, "prompt": "Expose the ext mic to a known level, enter dB, confirm",
                 "value": ("Ref level dB SPL", 40, 130, 94, 0.5)},
    "pdm_spl": {"name": "Onboard mic level", "steps": 1, "prompt": "Expose the onboard mic to a known level, enter dB, confirm",
                "value": ("Ref level dB SPL", 40, 130, 94, 0.5)},
    "battery": {"name": "Battery voltage", "steps": 1, "prompt": "Measure the battery with a meter, enter volts, confirm",
                "value": ("Battery volts", 3.0, 4.3, 3.9, 0.01)},
    "adxl_ref": {"name": "Accel reference", "steps": 1, "prompt": "Mount on a reference shaker, enter its level, confirm",
                 "value": ("Ref level g RMS", 0.05, 10, 1, 0.01)},
}
CAL_KEYS = list(CAL_TYPES)
CAL_6PT_FACES = ["+Z", "-Z", "+X", "-X", "+Y", "-Y"]


# ==================================================================== schema ===
def _load_schema() -> list[dict]:
    """The firmware's settings registry (``data/fw_schema.json``, next to this module or in a frozen build)."""
    here = os.path.dirname(os.path.abspath(__file__))
    paths = [os.path.join(here, "data", "fw_schema.json")]
    base = getattr(sys, "_MEIPASS", None)
    if base:
        paths.append(os.path.join(base, "mmdesk", "data", "fw_schema.json"))
    for p in paths:
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                return json.load(fh)
    raise FileNotFoundError("mmdesk/data/fw_schema.json is missing (run desktop/tools/sync_schema.py)")


SCHEMA: list[dict] = _load_schema()
SCHEMA_BY_KEY: dict[str, dict] = {d["key"]: d for d in SCHEMA}
ISO_OPTIONS: list[str] = SCHEMA_BY_KEY["m.iso"]["options"] if "m.iso" in SCHEMA_BY_KEY else []
# Calibration the simulated sensors really have: the int16 samples of a raw stream follow these, the
# scale in the RawHeader follows the cal.* settings (a mis-calibration changes the Pa, not the counts).
_CAL_TRUE = {"xmic": float(SCHEMA_BY_KEY.get("cal.xmic.db", {}).get("def", 118.5)),
             "pdm": float(SCHEMA_BY_KEY.get("cal.pdm.db", {}).get("def", 130.0))}


# =================================================================== helpers ===
def _clamp(v: float, a: float, b: float) -> float:
    return a if v < a else b if v > b else v


def _jsround(v: float, d: int = 0) -> float:
    """``Math.round(v * 10^d) / 10^d`` (halves round up, like the JS simulator)."""
    m = 10.0 ** d
    return math.floor(v * m + 0.5) / m


def _iround(v: float) -> int:
    return int(math.floor(v + 0.5))


def _num(v: Any, d: int) -> float | None:
    """A rounded number for a JSON document, ``None`` for n/a."""
    if v is None:
        return None
    v = float(v)
    return _jsround(v, d) if math.isfinite(v) else None


def _to_fixed(v: float, d: int) -> str:
    """JavaScript ``Number.prototype.toFixed`` (exact binary value, halves away from zero)."""
    v = float(v)
    if not math.isfinite(v):
        return "NaN" if v != v else ("Infinity" if v > 0 else "-Infinity")
    if v == 0:
        v = 0.0
    return format(Decimal(v).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP), "f")


def _fmt(v: Any, d: int = 1) -> str:
    if v is None:
        return "-"
    v = float(v)
    return _to_fixed(v, d) if math.isfinite(v) else "-"


def _db20(x: float) -> float:
    return 20.0 * math.log10(max(float(x), 1e-12))


def _spl(pa: float) -> float:
    return _db20(pa / P_REF)


_JS_DEC_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def _js_number(s: str) -> float:
    """JavaScript ``Number(string)``: decimal / exponent / 0x 0o 0b literals, '' -> 0, anything else NaN."""
    t = s.strip()
    if t == "":
        return 0.0
    if _JS_DEC_RE.fullmatch(t):
        return float(t)
    if t in ("Infinity", "+Infinity"):
        return math.inf
    if t == "-Infinity":
        return -math.inf
    m = re.fullmatch(r"0([xXoObB])([0-9a-fA-F]+)", t)
    if m:
        try:
            return float(int(m.group(2), {"x": 16, "o": 8, "b": 2}[m.group(1).lower()]))
        except ValueError:
            return math.nan
    return math.nan


def _parse_u32(s: str | None, default: int | None) -> int | None:
    """``parseU32()``: digits only; ``default`` when missing."""
    if s is None or s == "":
        return default
    return int(s) if re.fullmatch(r"[0-9]+", s) else None


def _jsonable(o: Any) -> Any:
    """Plain JSON values: numpy -> Python, NaN/inf -> null, integral floats -> ints (like the firmware)."""
    if o is None or isinstance(o, (str, bool)):
        return o
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        f = float(o)
        if not math.isfinite(f):
            return None
        return int(f) if f.is_integer() and abs(f) < 1e15 else f
    if isinstance(o, np.ndarray):
        return _jsonable(o.tolist())
    return o


def _amp_to_cdb(amp: np.ndarray) -> list[int]:
    """Vectorised :func:`mmproto.amp_to_cdb` (centi-dB, -32768 = no data)."""
    a = np.asarray(amp, dtype=np.float64)
    out = np.full(a.shape, -32768, dtype=np.int64)
    ok = np.isfinite(a) & (a > 0)
    if ok.any():
        out[ok] = np.clip(np.round(2000.0 * np.log10(a[ok])), -32767, 32767).astype(np.int64)
    return out.tolist()


# ================================================================= scenarios ===
@dataclass
class _Kin:
    """Kinematics of one capture (all Hz): 1X, 2x line, bearing defect rates, gear mesh, vane pass."""
    f1: float
    L2: float
    bpfo: float
    bpfi: float
    bsf2: float
    ftf: float
    gmf: float
    bpf: float


def _healthy_lines(c: _Kin) -> dict:
    return {
        "z": [[c.f1, 0.40], [2 * c.f1, 0.08], [3 * c.f1, 0.04], [c.L2, 0.05]],
        "y": [[c.f1, 0.45], [2 * c.f1, 0.09], [3 * c.f1, 0.04], [c.L2, 0.05]],
        "x": [[c.f1, 0.15], [2 * c.f1, 0.07], [c.L2, 0.03]],
    }


def _orders(c: _Kin, lst: list) -> list:
    return [[o * c.f1, v] for o, v in lst]


def _looseness_lines(c: _Kin) -> dict:
    z = _orders(c, [[0.5, 1.4], [1, 2.0], [1.5, 1.2], [2, 1.8], [2.5, 0.9], [3, 1.3], [4, 0.7], [5, 0.5], [6, 0.4], [7, 0.3]])
    y = [[f, v * 0.9] for f, v in z]
    x = [[f, v * 0.4] for f, v in z]
    z.append([c.L2, 0.05])
    return {"z": z, "y": y, "x": x}


def _outer_lines(c: _Kin) -> dict:
    lines = _healthy_lines(c)
    lines["z"][0][1] = 0.55
    lines["z"] += [[c.bpfo, 0.45], [2 * c.bpfo, 0.22]]
    lines["y"] += [[c.bpfo, 0.3], [2 * c.bpfo, 0.15]]
    lines["x"].append([c.bpfo, 0.2])
    return lines


def _inner_lines(c: _Kin) -> dict:
    lines = _healthy_lines(c)
    lines["z"][0][1] = 0.6
    lines["z"] += [[c.bpfi, 0.5], [c.bpfi - c.f1, 0.25], [c.bpfi + c.f1, 0.25]]
    lines["y"] += [[c.bpfi, 0.35], [c.bpfi + c.f1, 0.18]]
    lines["x"].append([c.bpfi, 0.2])
    return lines


def _cavitation_lines(c: _Kin) -> dict:
    lines = _healthy_lines(c)
    lines["z"][0][1] = 0.5
    lines["z"].append([c.bpf, 0.7])
    lines["y"].append([c.bpf, 0.55])
    lines["x"].append([c.bpf, 0.3])
    return lines


def _gear_lines(c: _Kin) -> dict:
    lines = _healthy_lines(c)
    lines["z"][0][1] = 0.5
    lines["z"] += [[c.gmf, 1.6], [c.gmf - c.f1, 0.7], [c.gmf + c.f1, 0.7]]
    lines["y"] += [[c.gmf, 1.3], [c.gmf - c.f1, 0.55], [c.gmf + c.f1, 0.55]]
    lines["x"] += [[c.gmf, 1.7], [c.gmf - c.f1, 0.6], [c.gmf + c.f1, 0.6]]
    return lines


def _none(c: _Kin) -> list:
    return []


# Spectral lines [Hz, mm/s RMS] per axis; envelope lines [Hz, g]; acoustic tones [Hz, Pa RMS] and bands
# [lo Hz, hi Hz, gain]; impulse = bearing impacts (defect rate, peak g on Z, 1X amplitude modulation).
SCENARIO_LIST: list[dict] = [
    {
        "id": "healthy", "name": "Healthy machine",
        "description": "Smooth running motor-driven machine: low 1X, quiet bearings, normal sound.",
        "fault": "none", "level": 0, "health": 94, "sev": 0, "kurt": 3.05, "crest": 3.4, "mic_crest": 3.6, "mic_kurt": 3.1,
        "lines": _healthy_lines, "noise": {"mult": 1, "hi": 1, "hump": 0}, "env": _none,
        "aco": {"mult": 1, "tones": lambda c: [[c.L2, 0.012], [c.L2 * 2, 0.005], [c.f1 * 4, 0.004]], "bands": []},
        "bump": [152.5, 231.0],
    },
    {
        "id": "unbalance", "name": "Unbalance",
        "description": "Heavy spot on the rotor: dominant 1X in both radial directions, little axial.",
        "fault": "unbalance", "level": 2, "health": 63, "sev": 1, "kurt": 3.0, "crest": 1.6, "mic_crest": 3.6, "mic_kurt": 3.1,
        "lines": lambda c: {
            "z": [[c.f1, 3.4], [2 * c.f1, 0.28], [3 * c.f1, 0.06], [c.L2, 0.05]],
            "y": [[c.f1, 3.8], [2 * c.f1, 0.30], [3 * c.f1, 0.06], [c.L2, 0.05]],
            "x": [[c.f1, 0.70], [2 * c.f1, 0.15], [c.L2, 0.03]],
        },
        "noise": {"mult": 1, "hi": 1, "hump": 0}, "env": _none,
        "aco": {"mult": 1, "tones": lambda c: [[c.L2, 0.012], [c.f1 * 2, 0.01], [c.f1 * 4, 0.004]], "bands": []},
        "bump": [152.5, 231.0],
    },
    {
        "id": "misalignment", "name": "Misalignment",
        "description": "Coupling misalignment: strong axial 1X and 2X, 2X also high radially.",
        "fault": "misalignment", "level": 2, "health": 58, "sev": 1, "kurt": 3.0, "crest": 1.7, "mic_crest": 3.6, "mic_kurt": 3.1,
        "lines": lambda c: {
            "z": [[c.f1, 1.6], [2 * c.f1, 2.4], [3 * c.f1, 0.8], [4 * c.f1, 0.3], [c.L2, 0.05]],
            "y": [[c.f1, 1.4], [2 * c.f1, 2.1], [3 * c.f1, 0.7], [4 * c.f1, 0.3], [c.L2, 0.05]],
            "x": [[c.f1, 2.6], [2 * c.f1, 3.1], [3 * c.f1, 0.6], [4 * c.f1, 0.2], [c.L2, 0.03]],
        },
        "noise": {"mult": 1.2, "hi": 1, "hump": 0}, "env": _none,
        "aco": {"mult": 1, "tones": lambda c: [[c.L2, 0.012], [c.f1 * 2, 0.02], [c.f1 * 4, 0.008]], "bands": []},
        "bump": [152.5, 231.0],
    },
    {
        "id": "bent_shaft", "name": "Bent shaft",
        "description": "Bowed shaft: axial 1X dominates, with a smaller 2X; radial 1X moderate.",
        "fault": "bent_shaft", "level": 2, "health": 52, "sev": 1, "kurt": 3.0, "crest": 1.6, "mic_crest": 3.6, "mic_kurt": 3.1,
        "lines": lambda c: {
            "z": [[c.f1, 1.9], [2 * c.f1, 0.5], [3 * c.f1, 0.08], [c.L2, 0.05]],
            "y": [[c.f1, 2.1], [2 * c.f1, 0.5], [3 * c.f1, 0.08], [c.L2, 0.05]],
            "x": [[c.f1, 3.1], [2 * c.f1, 1.2], [3 * c.f1, 0.3], [c.L2, 0.03]],
        },
        "noise": {"mult": 1, "hi": 1, "hump": 0}, "env": _none,
        "aco": {"mult": 1, "tones": lambda c: [[c.L2, 0.012], [c.f1 * 2, 0.012], [c.f1 * 4, 0.004]], "bands": []},
        "bump": [152.5, 231.0],
    },
    {
        "id": "looseness", "name": "Mechanical looseness",
        "description": "Loose base or bearing housing: harmonics and sub-harmonics (0.5X, 1.5X ...), raised noise floor.",
        "fault": "looseness", "level": 2, "health": 48, "sev": 1, "kurt": 4.4, "crest": 4.1, "mic_crest": 4.6, "mic_kurt": 4.2,
        "lines": _looseness_lines, "noise": {"mult": 1.6, "hi": 3, "hump": 0},
        "env": lambda c: [[c.f1, 0.0016], [2 * c.f1, 0.0018], [3 * c.f1, 0.0010]],
        "aco": {"mult": 1.4, "tones": lambda c: [[c.L2, 0.012], [c.f1 * 2, 0.03], [c.f1 * 3, 0.025], [c.f1 * 4, 0.02]],
                "bands": [[500, 4000, 1.8]]},
        "aco_env": lambda c: [[c.f1, 0.003], [2 * c.f1, 0.0025]],
        "bump": [96.5, 171.0],
    },
    {
        "id": "bearing_outer", "name": "Bearing outer race",
        "description": "Spalled outer race (6205): BPFO and harmonics in the envelope spectrum, high-frequency hump, impulsive.",
        "fault": "bearing_outer", "level": 3, "health": 41, "sev": 1, "kurt": 7.9, "crest": 7.2, "mic_crest": 6.2, "mic_kurt": 6.0,
        "impulse": {"order": "bpfo", "amp": 0.42, "mod": 0},
        "lines": _outer_lines, "noise": {"mult": 1.4, "hi": 1.6, "hump": 4.5, "fc": 280, "bw": 70},
        "env": lambda c: [[c.bpfo, 0.0036], [2 * c.bpfo, 0.0017], [3 * c.bpfo, 0.0009], [4 * c.bpfo, 0.0004], [c.f1, 0.0003]],
        "aco": {"mult": 1.3, "tones": lambda c: [[c.L2, 0.012], [c.f1 * 4, 0.004]], "bands": [[3000, 9000, 2.6]]},
        "aco_env": lambda c: [[c.bpfo, 0.0042], [2 * c.bpfo, 0.0021], [3 * c.bpfo, 0.0011]],
        "bump": [152.5, 231.0],
    },
    {
        "id": "bearing_inner", "name": "Bearing inner race",
        "description": "Inner race defect (6205): BPFI with 1X sidebands (load-zone modulation), impulsive, strong HF.",
        "fault": "bearing_inner", "level": 3, "health": 33, "sev": 1, "kurt": 9.1, "crest": 8.0, "mic_crest": 6.8, "mic_kurt": 6.8,
        "impulse": {"order": "bpfi", "amp": 0.5, "mod": 1},
        "lines": _inner_lines, "noise": {"mult": 1.5, "hi": 1.8, "hump": 5.5, "fc": 290, "bw": 70},
        "env": lambda c: [[c.bpfi, 0.0042], [c.bpfi - c.f1, 0.0021], [c.bpfi + c.f1, 0.0021], [2 * c.bpfi, 0.0018], [c.f1, 0.0006]],
        "aco": {"mult": 1.4, "tones": lambda c: [[c.L2, 0.012], [c.f1 * 4, 0.004]], "bands": [[3000, 9000, 3.1]]},
        "aco_env": lambda c: [[c.bpfi, 0.005], [c.bpfi - c.f1, 0.0025], [c.bpfi + c.f1, 0.0025], [2 * c.bpfi, 0.002]],
        "bump": [152.5, 231.0],
    },
    {
        "id": "cavitation", "name": "Pump cavitation",
        "description": "Starved pump suction: broadband crackle 2-10 kHz, raised vibration noise floor, vane-pass line.",
        "fault": "cavitation", "level": 2, "health": 60, "sev": 1, "kurt": 3.9, "crest": 4.3, "mic_crest": 5.6, "mic_kurt": 5.6,
        "settings": {"m.type": 2, "m.blades": 5},
        "lines": _cavitation_lines, "noise": {"mult": 1.3, "hi": 3.2, "hump": 0}, "env": _none,
        "aco": {"mult": 1.2, "tones": lambda c: [[c.L2, 0.012], [c.bpf, 0.02]], "bands": [[2000, 10000, 7.5], [800, 2000, 2.2]],
                "crackle": True},
        "aco_env": lambda c: [[c.bpf, 0.0025]], "aco_env_floor": 9,
        "bump": [152.5, 231.0],
    },
    {
        "id": "electrical", "name": "Electrical (2x line frequency)",
        "description": "Stator / air-gap problem: strong 100 Hz (2x line) in vibration and sound that does not follow the speed.",
        "fault": "electrical", "level": 2, "health": 66, "sev": 1, "kurt": 3.0, "crest": 1.8, "mic_crest": 3.8, "mic_kurt": 3.2,
        "settings": {"m.poles": 4},
        "lines": lambda c: {
            "z": [[c.f1, 0.50], [2 * c.f1, 0.10], [3 * c.f1, 0.04], [c.L2, 2.2], [2 * c.L2, 0.5]],
            "y": [[c.f1, 0.55], [2 * c.f1, 0.10], [3 * c.f1, 0.04], [c.L2, 2.0], [2 * c.L2, 0.45]],
            "x": [[c.f1, 0.18], [2 * c.f1, 0.07], [c.L2, 0.9], [2 * c.L2, 0.2]],
        },
        "noise": {"mult": 1, "hi": 1, "hump": 0}, "env": _none,
        "aco": {"mult": 1.1, "tones": lambda c: [[c.L2, 0.35], [2 * c.L2, 0.15], [3 * c.L2, 0.07], [c.L2 - 0.6, 0.05],
                                                 [c.L2 + 0.6, 0.05]], "bands": []},
        "bump": [152.5, 231.0],
    },
    {
        "id": "gear_mesh", "name": "Gear mesh wear",
        "description": "Worn gear (13 teeth): gear-mesh line with 1X sidebands in vibration and a clear whine in the sound.",
        "fault": "gear_mesh", "level": 2, "health": 55, "sev": 1, "kurt": 3.4, "crest": 3.9, "mic_crest": 4.4, "mic_kurt": 3.9,
        "settings": {"m.teeth": 13, "m.type": 5},
        "lines": _gear_lines, "noise": {"mult": 1.1, "hi": 1.2, "hump": 0},
        "env": lambda c: [[c.f1, 0.0012], [2 * c.f1, 0.0006]],
        "aco": {"mult": 1.2, "tones": lambda c: [[c.L2, 0.012], [c.gmf, 0.28], [2 * c.gmf, 0.13], [3 * c.gmf, 0.05],
                                                 [c.gmf - c.f1, 0.07], [c.gmf + c.f1, 0.07]], "bands": []},
        "aco_env": lambda c: [[c.f1, 0.002], [2 * c.f1, 0.001]],
        "bump": [152.5, 231.0],
    },
]
SCENARIOS: list[dict] = [{"id": s["id"], "name": s["name"], "description": s["description"]} for s in SCENARIO_LIST]
_SCENARIO_BY_ID: dict[str, dict] = {s["id"]: s for s in SCENARIO_LIST}


# ========================================================== spectral helpers ===
def _hann_amp(d: float) -> float:
    """Amplitude response of an amplitude-corrected Hann window at ``d`` bins from the line: sinc(d) / (1 - d^2)
    (1 on the line, 1/2 one bin away, 0 at 2 bins, side lobes beyond)."""
    if abs(d) < 1e-9:
        return 1.0
    if abs(abs(d) - 1.0) < 1e-9:
        return 0.5
    x = math.pi * d
    return math.sin(x) / x / (1.0 - d * d)


def _add_line(pw: np.ndarray, df: float, f: float, amp: float) -> None:
    """Add a spectral line (RMS ``amp`` at ``f`` Hz) to the power spectrum ``pw`` as an amplitude-corrected Hann
    spectrum shows it: bin k gets (amp * W(k - f/df))^2 over the nearest +/-3 bins, W = :func:`_hann_amp`.  An
    on-bin line reads ``amp`` in its bin; the bins add up to ENBW * amp^2 (1.5 amp^2)."""
    x = f / df
    if not f > 0 or x >= len(pw) - 3:
        return
    kc = _iround(x)
    for k in range(kc - 3, kc + 4):
        if 0 < k < len(pw):
            pw[k] += (amp * _hann_amp(k - x)) ** 2


def _band_rms(a: np.ndarray, df: float, lo: float, hi: float) -> float:
    """RMS of the band [lo, hi] of an amplitude spectrum: sqrt(sum a^2 / ENBW) over its bins (dsp::bandRms)."""
    k0 = max(1, math.ceil(lo / df))
    k1 = min(len(a) - 1, math.floor(hi / df))
    if k1 < k0:
        return 0.0
    s = a[k0:k1 + 1]
    return math.sqrt(float(np.dot(s, s)) / SPEC_ENBW)


def _power_sum(a: np.ndarray, k: int) -> float:
    """RMS of the line whose largest bin is k: sqrt(sum a^2 over k +/- ceil(ENBW) / ENBW) (dsp powerSum())."""
    lo, hi = max(1, k - _ENBW_G), min(len(a) - 1, k + _ENBW_G)
    s = a[lo:hi + 1]
    return math.sqrt(float(np.dot(s, s)) / SPEC_ENBW)


def _log_parabola(a: np.ndarray, k: int) -> float:
    """Fractional bin offset of the peak at bin k: a parabola through the log amplitudes of bins k-1, k, k+1
    ("Gaussian" interpolation, dsp/SpectrumTools.cpp logParabola()), clamped to +/-0.5; 0 where undefined."""
    if k <= 0 or k >= len(a) - 1:
        return 0.0
    y0, y1, y2 = float(a[k - 1]), float(a[k]), float(a[k + 1])
    if not (y0 > 0 and y1 > 0 and y2 > 0):
        return 0.0
    l0, l1, l2 = math.log(y0), math.log(y1), math.log(y2)
    den = l0 - 2.0 * l1 + l2
    if not den < 0:
        return 0.0
    return _clamp(0.5 * (l0 - l2) / den, -0.5, 0.5)


def _velocity_of(a: np.ndarray, df: float) -> np.ndarray:
    v = np.zeros(len(a))
    if len(a) > 1:
        v[1:] = a[1:] * G_MMS2 / (TWO_PI * np.arange(1, len(a)) * df)
    return v


def _median(a: np.ndarray) -> float:
    """``sorted(a)[len // 2]`` (the JS simulator's median); 0 for an empty array."""
    n = len(a)
    if not n:
        return 0.0
    return float(np.partition(np.asarray(a, dtype=float), n // 2)[n // 2])


def _local_floor(a: np.ndarray, k: int, half: int = 20) -> float:
    """RMS of the neighbourhood of bin k without k +/- 2 (a noise bin's maximum sits ~3 dB above it)."""
    lo, hi = max(1, k - half), min(len(a) - 1, k + half)
    if hi < lo:
        return 1e-12
    idx = np.arange(lo, hi + 1)
    sel = a[lo:hi + 1][np.abs(idx - k) > 2]
    if not len(sel):
        return 1e-12
    r = math.sqrt(float(np.dot(sel, sel)) / len(sel))
    return r if r > 0 else 1e-12


def _local_floors(a: np.ndarray, ks: np.ndarray, half: int = 20) -> np.ndarray:
    """:func:`_local_floor` for many bins at once (cumulative sums)."""
    n = len(a)
    sq = a.astype(np.float64) ** 2
    cs = np.concatenate(([0.0], np.cumsum(sq)))
    lo = np.maximum(1, ks - half)
    hi = np.minimum(n - 1, ks + half)
    tot = cs[hi + 1] - cs[lo]
    cnt = hi - lo + 1
    ilo = np.maximum(lo, ks - 2)
    ihi = np.minimum(hi, ks + 2)
    has = ihi >= ilo
    inner = np.where(has, cs[np.maximum(ihi, ilo) + 1] - cs[ilo], 0.0)
    icnt = np.where(has, ihi - ilo + 1, 0)
    s = np.maximum(tot - inner, 0.0)
    m = cnt - icnt
    r = np.sqrt(s / np.maximum(m, 1))
    return np.where((m > 0) & (r > 0), r, 1e-12)


def _peak_near(a: np.ndarray, df: float, f: float, tol: int) -> tuple[float, int]:
    """The line at ``f`` (dsp::toneRms()): the largest bin within +/- ``tol`` bins, and the line's RMS - the power
    sum of +/- ceil(ENBW) bins around it.  Returns (line RMS, bin); (0, -1) if no bin is above 0.  SNRs compare
    the bin itself, ``a[bin]``, with the floor (toneSnrDb())."""
    k = _iround(f / df)
    lo, hi = max(1, k - tol), min(len(a) - 1, k + tol)
    if hi < lo:
        return 0.0, -1
    seg = a[lo:hi + 1]
    j = int(np.argmax(seg))
    if not seg[j] > 0:
        return 0.0, -1
    return _power_sum(a, lo + j), lo + j


def _bin_snr_db(a: np.ndarray, k: int) -> float:
    """Level of bin k over its local floor, dB (-240 dB without a bin)."""
    return _db20((a[k] if k >= 0 else 0.0) / _local_floor(a, max(1, k), 20))


def _find_peaks(a: np.ndarray, df: float, fmin: float, fmax: float, count: int) -> list[list]:
    """Spectral lines ``[Hz, RMS, prominence dB]``, strongest first (dsp::findPeaks()): local maxima whose bin is more
    than 8 dB above the local floor; frequency log-parabola interpolated, amplitude the line's power sum."""
    n = len(a)
    k0 = max(2, math.ceil(fmin / df))
    k1 = min(n - 2, math.floor(fmax / df))
    if k1 < k0:
        return []
    c = a[k0:k1 + 1]
    is_max = (c > a[k0 - 1:k1]) & (c >= a[k0 + 1:k1 + 2])
    ks = np.arange(k0, k1 + 1)[is_max]
    if not len(ks):
        return []
    prom = 20.0 * np.log10(np.maximum(a[ks] / _local_floors(a, ks, 20), 1e-12))
    keep = prom > 8
    ks, prom = ks[keep], prom[keep]
    if not len(ks):
        return []
    rms = np.array([_power_sum(a, int(k)) for k in ks])
    order = np.argsort(-rms, kind="stable")[:count]
    return [[_jsround((int(ks[i]) + _log_parabola(a, int(ks[i]))) * df, 2), float(rms[i]), _jsround(float(prom[i]), 1)]
            for i in order]


def _stats(x: np.ndarray) -> dict:
    n = len(x)
    if not n:
        return {"mean": 0.0, "rms": 0.0, "peak": 0.0, "p2p": 0.0, "crest": 0.0, "kurt": 3.0, "skew": 0.0}
    m = float(np.mean(x))
    d = x - m
    d2 = d * d
    v2 = float(np.mean(d2))
    v3 = float(np.mean(d2 * d))
    v4 = float(np.mean(d2 * d2))
    rms = math.sqrt(v2)
    pk = float(np.max(np.abs(d)))
    return {"mean": m, "rms": rms, "peak": pk, "p2p": float(np.max(x) - np.min(x)), "crest": pk / rms if rms > 0 else 0.0,
            "kurt": v4 / (v2 * v2) if v2 > 0 else 3.0, "skew": v3 / v2 ** 1.5 if v2 > 0 else 0.0}


def _a_weight(f: np.ndarray) -> np.ndarray:
    """IEC 61672 A-weighting in dB."""
    f2 = np.asarray(f, dtype=float) ** 2
    ra = (12194.0 ** 2 * f2 * f2) / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194.0 ** 2))
    return 20.0 * np.log10(np.maximum(ra, 1e-9)) + 2.0


def _floor_band(a: np.ndarray, df: float) -> float:
    return _median(a[math.ceil(20 / df):math.floor(0.4 * len(a))])


def _iso_zone(vel: float, iso_opt: int) -> int:
    lim = ISO_LIMITS[iso_opt] if 0 <= iso_opt < len(ISO_LIMITS) else ISO_LIMITS[0]
    return 0 if vel < lim[0] else 1 if vel < lim[1] else 2 if vel < lim[2] else 3


# ============================================================== noise models ===
def _vib_floor_shape(f: np.ndarray, nz: dict) -> np.ndarray:
    """Amplitude shape of the vibration noise floor: rise below 30 Hz, ``hi`` x above 100 Hz, no DC."""
    f = np.asarray(f, dtype=float)
    m = np.ones_like(f)
    low = (f > 0) & (f < 30)
    m[low] = 1 + (30.0 / f[low] - 1) * 0.35
    m[f > 100] *= nz["hi"]
    m[f <= 0] = 0.0
    return m


def _vib_noise_rms(fs: float, n: int, floor: float, nz: dict) -> float:
    """RMS (g) of the stationary vibration noise of an ``n``-point capture at ``fs`` (the spectrum's floor)."""
    df = fs / n
    f = np.arange(1, n >> 1) * df
    floor0 = floor * math.sqrt(df / 0.390625) * nz["mult"]
    return math.sqrt(float(np.sum((floor0 * _vib_floor_shape(f, nz)) ** 2)))


def _aco_shape(f: np.ndarray, scn: dict) -> np.ndarray:
    """Amplitude shape of the acoustic broadband: ~f^-0.9 above 100 Hz times the scenario's bands, no DC."""
    f = np.asarray(f, dtype=float)
    m = (np.maximum(f, 100.0) / 500.0) ** -0.9
    for b0, b1, gain in scn["aco"]["bands"]:
        edge = np.clip((f - b0) / 200.0, 0.0, 1.0) * np.clip((b1 - f) / 400.0, 0.0, 1.0)
        m = m * (1 + (gain - 1) * edge)
    return np.where(f > 0, m, 0.0)


def _aco_noise_rms(fs: float, fft_n: int, base: float, scn: dict) -> float:
    """Expected RMS (Pa) of the acoustic broadband of a microphone (the spectrum's noise power)."""
    df = fs / fft_n
    f = np.arange(1, min(2048, fft_n >> 1)) * df
    a0 = base * math.sqrt(df / 7.8125) * scn["aco"]["mult"]
    return math.sqrt(float(np.sum((a0 * _aco_shape(f, scn)) ** 2)))


def _resonance(scn: dict, fs: float) -> float:
    """Frequency the bearing impacts ring at: the scenario's resonance hump, else 0.33 fs."""
    fc = scn["noise"].get("fc")
    return float(fc) if fc and fc < 0.4 * fs else 0.33 * fs


# ============================================================ time synthesis ===
_NOISE_TAPS = 255
_NOISE_NFFT = 512


class _ShapedNoise:
    """Gaussian noise with a given amplitude-spectrum shape and RMS: white noise through a linear-phase FIR
    designed by frequency sampling.  ``render`` continues seamlessly from the previous call (the filter
    history is kept), so streamed noise has no seams between chunks."""

    __slots__ = ("h", "hist")

    def __init__(self, shape: Callable[[np.ndarray], np.ndarray], fs: float, rms: float, rng: np.random.Generator) -> None:
        f = np.arange(_NOISE_NFFT // 2 + 1) * (fs / _NOISE_NFFT)
        gains = np.asarray(shape(f), dtype=float)
        gains[0] = 0.0
        h = np.roll(np.fft.irfft(gains, _NOISE_NFFT), _NOISE_TAPS // 2)[:_NOISE_TAPS] * np.hanning(_NOISE_TAPS)
        e = math.sqrt(float(np.dot(h, h)))
        self.h = h * (rms / e) if e > 0 and rms > 0 else np.zeros(_NOISE_TAPS)
        self.hist = rng.standard_normal(_NOISE_TAPS - 1)

    def render(self, rng: np.random.Generator, n: int) -> np.ndarray:
        if n <= 0:
            return np.zeros(0)
        x = np.concatenate((self.hist, rng.standard_normal(n)))
        self.hist = x[n:]
        return np.convolve(x, self.h, mode="valid")


def _sines(fs: float, i0: int, n: int, w: np.ndarray, amp: np.ndarray, ph: np.ndarray) -> np.ndarray:
    """sum_j amp_j sin(w_j t + ph_j) for t = (i0 + i) / fs: phase-continuous for any chunking."""
    if not len(w):
        return np.zeros(n)
    t = (i0 + np.arange(n)) / fs
    return np.sin(np.outer(t, w) + ph) @ amp


def _impulses(fs: float, i0: int, n: int, rate: float, f1: float, mod: int, fr: float, amp: float,
              tau: float = 0.0013) -> np.ndarray:
    """Bearing impacts on samples i0 .. i0+n-1: impact k at (k + 1 % jitter) / rate, each ringing an
    exponentially decaying ``fr`` Hz resonance; ``mod`` adds the inner-race 1X load-zone modulation.
    Deterministic in time, so chunks join without seams and every sensor sees the same impacts."""
    x = np.zeros(n)
    if not (rate > 0) or amp == 0 or n <= 0:
        return x
    t0, t1 = i0 / fs, (i0 + n) / fs
    k = np.arange(math.floor((t0 - 6 * tau) * rate) - 1, math.ceil(t1 * rate) + 1, dtype=np.float64)
    t = (k + 0.01 * np.sin(k * 12.9898)) / rate
    a = amp * (0.75 + 0.5 * np.abs(np.sin(k * 78.233)))
    if mod:
        a = a * (0.6 + 0.4 * np.cos(TWO_PI * f1 * t))
    span = int(math.ceil(6 * tau * fs)) + 2
    idx = np.floor(t * fs).astype(np.int64)[:, None] + np.arange(span)[None, :]
    dt = idx / fs - t[:, None]
    m = (idx >= i0) & (idx < i0 + n) & (idx < np.ceil((t + 6 * tau) * fs)[:, None]) & (dt >= 0)
    if m.any():
        vals = a[:, None] * np.exp(-dt / tau) * np.sin(TWO_PI * fr * dt)
        x += np.bincount(idx[m] - i0, weights=vals[m], minlength=n)[:n]
    return x


def _add_crackle(x: np.ndarray, rng: np.random.Generator, fs: float, noise_rms: float) -> None:
    """Cavitation crackle: ~180 short decaying noise bursts per second."""
    n = len(x)
    for _ in range(int(math.floor(n / fs * 180 + rng.random()))):
        j0 = int(rng.random() * max(1, n - 40))
        span = min(40, n - j0)
        if span > 0:
            x[j0:j0 + span] += noise_rms * (2 + 4 * rng.random()) * np.exp(-np.arange(span) / 6.0) * rng.standard_normal(span)


def _vib_wave(rng: np.random.Generator, sp: dict, fs: float, n: int, scn: dict, c: _Kin, ax: str, scale: float) -> np.ndarray:
    """Capture waveform of one accelerometer axis (g, AC part): the spectrum's lines, noise, impacts."""
    nz = scn["noise"]
    x = _ShapedNoise(lambda f: _vib_floor_shape(f, nz), fs, sp["noiseRms"], rng).render(rng, n)
    if sp["lines"]:
        f, a, ph = (np.array(v, dtype=float) for v in zip(*sp["lines"]))
        x += _sines(fs, 0, n, TWO_PI * f, a * SQRT2, ph)
    imp = scn.get("impulse")
    if imp:
        x += _impulses(fs, 0, n, getattr(c, imp["order"]), c.f1, imp["mod"], _resonance(scn, fs),
                       imp["amp"] * AX_IMPACT[ax] * scale)
    return x


def _audio_wave(rng: np.random.Generator, sp: dict, fs: float, n: int, scn: dict) -> np.ndarray:
    """Capture waveform of a microphone (Pa): broadband shaped like the spectrum, tones, crackle."""
    x = _ShapedNoise(lambda f: _aco_shape(f, scn), fs, sp["noiseRms"], rng).render(rng, n)
    if sp["tones"]:
        f, a, ph = (np.array(v, dtype=float) for v in zip(*sp["tones"]))
        x += _sines(fs, 0, n, TWO_PI * f, a * SQRT2, ph)
    if scn["aco"].get("crackle"):
        _add_crackle(x, rng, fs, sp["noiseRms"])
    return x


class _Phases(dict):
    """Random line phases by key, drawn once: the ADXL and the IMU see the same vibration, both mics the
    same sound field (keys ``(axis, line index)`` and ``("aco", tone index)``)."""

    def __init__(self, rng: np.random.Generator) -> None:
        super().__init__()
        self._rng = rng

    def __missing__(self, key):
        v = self[key] = float(self._rng.random() * TWO_PI)
        return v


class _VibSynth:
    """Continuous signal of an accelerometer (3 axes, g): the scenario's lines at their nominal amplitudes,
    noise shaped like the capture spectra, bearing impacts and gravity."""

    def __init__(self, fs: float, scn: dict, c: _Kin, line_scale: float, floor: float, n_ref: int, phases: _Phases,
                 rng: np.random.Generator) -> None:
        self.fs = fs
        nz = scn["noise"]
        rms = _vib_noise_rms(fs, n_ref, floor, nz)
        lines = scn["lines"](c)
        imp = scn.get("impulse")
        self.imp = (getattr(c, imp["order"]), c.f1, imp["mod"], _resonance(scn, fs)) if imp else None
        self.axes = []
        for j, ax in enumerate(AXES):
            w, a, p = [], [], []
            for idx, (f, vel) in enumerate(lines[ax]):
                if not 0 < f <= 0.46 * fs:
                    continue
                w.append(TWO_PI * f)
                a.append(vel * line_scale * TWO_PI * f / G_MMS2 * SQRT2)
                p.append(phases[(ax, idx)])
            noise = _ShapedNoise(lambda f, nz=nz: _vib_floor_shape(f, nz), fs, rms, rng)
            impact = imp["amp"] * AX_IMPACT[ax] * line_scale if imp else 0.0
            self.axes.append((np.array(w), np.array(a), np.array(p), noise, impact, GRAVITY[j]))

    def render(self, rng: np.random.Generator, i0: int, n: int) -> np.ndarray:
        out = np.empty((n, 3))
        for j, (w, a, p, noise, impact, dc) in enumerate(self.axes):
            x = noise.render(rng, n) + _sines(self.fs, i0, n, w, a, p)
            if impact:
                x += _impulses(self.fs, i0, n, *self.imp, impact)
            out[:, j] = x + dc
        return out


class _MicSynth:
    """Continuous signal of a microphone (Pa): the scenario's tones, broadband shaped like the capture
    spectra (incl. the fault's bands) and, for cavitation, crackle."""

    def __init__(self, fs: float, scn: dict, c: _Kin, base: float, tone_scale: float, phases: _Phases,
                 rng: np.random.Generator) -> None:
        self.fs = fs
        self.noise_rms = _aco_noise_rms(fs, 4096, base, scn)
        w, a, p = [], [], []
        for idx, (f, amp) in enumerate(scn["aco"]["tones"](c)):
            if not 0 < f <= 0.46 * fs:
                continue
            w.append(TWO_PI * f)
            a.append(amp * tone_scale * SQRT2)
            p.append(phases[("aco", idx)])
        self.w, self.a, self.p = np.array(w), np.array(a), np.array(p)
        self.noise = _ShapedNoise(lambda f: _aco_shape(f, scn), fs, self.noise_rms, rng)
        self.crackle = bool(scn["aco"].get("crackle"))

    def render(self, rng: np.random.Generator, i0: int, n: int) -> np.ndarray:
        x = self.noise.render(rng, n) + _sines(self.fs, i0, n, self.w, self.a, self.p)
        if self.crackle:
            _add_crackle(x, rng, self.fs, self.noise_rms)
        return x


# ============================================================ capture spectra ===
def _vib_spectrum(rng: np.random.Generator, scn: dict, c: _Kin, ax: str, o: dict) -> dict:
    """Acceleration spectrum (g RMS per bin, amplitude-corrected Hann) of one axis plus the lines / noise the
    waveform is made of.  Noise bins sit at the ENBW-raised level: sqrt(sum / ENBW) is the noise RMS."""
    fs, n = o["fs"], o["n"]
    df = fs / n
    nb = n >> 1
    nz = scn["noise"]
    f = np.arange(nb) * df
    floor0 = o["floor"] * math.sqrt(df / 0.390625) * nz["mult"]
    m = _vib_floor_shape(f, nz)
    base_p = float(np.sum((floor0 * m) ** 2))
    # The resonance hump of a bearing defect is energy from the impacts (added in the time domain), so it
    # is left out of the stationary noise used for the waveform.
    if nz["hump"]:
        m = m * (1 + nz["hump"] * np.exp(-(((f - nz["fc"]) / nz["bw"]) ** 2)))
    pw = (floor0 * m) ** 2 * rng.standard_exponential(nb) * SPEC_ENBW
    pw[0] = 0.0
    lines = []
    for f0, v0 in scn["lines"](c)[ax]:
        if f0 > 0.46 * fs:
            continue
        a_g = v0 * o["lineScale"] * (1 + 0.03 * rng.standard_normal()) * TWO_PI * f0 / G_MMS2
        _add_line(pw, df, f0, a_g)
        lines.append((f0, a_g, rng.random() * TWO_PI))
    return {"amp": np.sqrt(pw), "df": df, "lines": lines, "noiseRms": math.sqrt(base_p)}


def _env_spectrum(rng: np.random.Generator, scn: dict, c: _Kin, o: dict) -> dict:
    """Envelope spectrum of the accelerometer band: same resolution as the main spectrum, n/4 bins."""
    df = o["fs"] / o["n"]
    nb = o["n"] >> 2
    f = np.arange(nb) * df
    low = (f > 0) & (f < 20)
    m = np.ones(nb)
    m[low] += np.minimum(4.0, (20.0 / f[low] - 1) * 0.8)
    lvl = 0.00007 * (1 + 0.8 * scn["sev"] * (1 if scn.get("impulse") else 0))
    pw = (lvl * m) ** 2 * rng.standard_exponential(nb) * SPEC_ENBW
    pw[0] = 0.0
    for f0, a in scn["env"](c):
        _add_line(pw, df, f0, a * (1 + 0.04 * rng.standard_normal()))
    return {"amp": np.sqrt(pw), "df": df}


def _aco_spectrum(rng: np.random.Generator, scn: dict, c: _Kin, o: dict) -> dict:
    """Welch audio spectrum (Pa RMS per bin, amplitude-corrected Hann) plus the tones / noise the waveform is made of."""
    fs = o["fs"]
    df = fs / o["fftN"]
    nb = min(2048, o["fftN"] >> 1)
    f = np.arange(nb) * df
    a0 = o["base"] * math.sqrt(df / 7.8125) * scn["aco"]["mult"]
    pw = (a0 * _aco_shape(f, scn)) ** 2 * rng.standard_exponential(nb) * SPEC_ENBW
    pw[0] = 0.0
    noise_p = float(np.sum(pw)) / SPEC_ENBW
    tones = []
    for f0, a in scn["aco"]["tones"](c):
        if f0 > 0.46 * fs:
            continue
        amp = a * o["toneScale"] * (1 + 0.04 * rng.standard_normal())
        _add_line(pw, df, f0, amp)
        tones.append((f0, amp, rng.random() * TWO_PI))
    return {"amp": np.sqrt(pw), "df": df, "tones": tones, "noiseRms": math.sqrt(noise_p)}


def _aco_env_spectrum(rng: np.random.Generator, scn: dict, c: _Kin, o: dict) -> dict:
    df = o["fs"] / o["n"]
    nb = 512
    f = np.arange(nb) * df
    fl = 0.00003 * (scn.get("aco_env_floor") or 1) * o["toneScale"]
    pw = (fl * (1 + np.where(f < 30, 2.0, 0.0))) ** 2 * rng.standard_exponential(nb) * SPEC_ENBW
    pw[0] = 0.0
    if scn.get("aco_env"):
        for f0, a in scn["aco_env"](c):
            _add_line(pw, df, f0, a * o["toneScale"] * (1 + 0.05 * rng.standard_normal()))
    return {"amp": np.sqrt(pw), "df": df}


# ================================================================== features ===
ORDERS = [0.5, 1, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 9, 10]          # indexed like FEATURES "orders"
_OI = {o: i for i, o in enumerate(ORDERS)}


def _six_bands(vel: np.ndarray, df: float, lo: float, hi: float, f1: float, edges: list[float]) -> list[tuple]:
    """The six-band method on one axis (VibrationAnalyzer.cpp sixBands(), dsp::bandRmsPeak()):
    ``(rms, peak Hz, peak mm/s)`` per band, NaN where n/a.

    ``vel`` is the velocity spectrum (mm/s RMS per bin), of which only lo..hi counts (the bins the overall
    velocity sums, zero outside).  Band i holds the bins e_i*f1 <= f < e_(i+1)*f1; band 6 runs from e5*f1 up to
    hi, inclusive like the overall, so the six bands add up to velRms when e0*f1 <= lo.  rms = sqrt(sum v^2 /
    ENBW); the peak is the band's largest bin: its frequency log-parabola interpolated, its amplitude the power
    of +/- ceil(ENBW) bins around it (the line's RMS).  A band without a bin in lo..hi is NaN."""
    nb = len(vel)
    k_lo, k_hi = max(1, math.ceil(lo / df)), min(nb - 1, math.floor(hi / df))
    vb = np.zeros(nb)
    if k_hi >= k_lo:
        vb[k_lo:k_hi + 1] = vel[k_lo:k_hi + 1]
    g = _ENBW_G
    nan = math.nan
    out: list[tuple] = []
    for i in range(6):
        k0 = max(k_lo, math.ceil(edges[i] * f1 / df - 1e-4))           # first bin at or above e_i x 1X
        k1 = min(k_hi, math.ceil(edges[i + 1] * f1 / df - 1e-4) - 1) if i < 5 else k_hi
        if k1 < k0:
            out.append((nan, nan, nan))
            continue
        sel = vb[k0:k1 + 1]
        km = k0 + int(np.argmax(sel))
        lobe = vb[max(k0, km - g):min(k1, km + g) + 1]
        out.append((math.sqrt(float(np.dot(sel, sel)) / SPEC_ENBW), (km + _log_parabola(vb, km)) * df,
                    math.sqrt(float(np.dot(lobe, lobe)) / SPEC_ENBW)))
    return out


def _axis_features(sp: dict, wave: np.ndarray, o: dict, c: _Kin) -> dict:
    """Features of one vibration axis from its spectrum + waveform (physical units).  Band values are power sums
    / ENBW, line values the line's RMS (orders, 2xLF, peaks, band peaks: :func:`_power_sum`)."""
    df, amp = sp["df"], sp["amp"]
    vel = _velocity_of(amp, df)
    st = _stats(wave)
    lo, hi = o["lo"], o["hi"]
    vel_rms = _band_rms(vel, df, lo, hi)
    fmax = 0.45 * o["fs"]
    orders, order_bin = [], []
    for k in ORDERS:
        f = k * c.f1
        v, kb = _peak_near(vel, df, f, 2) if lo * 0.5 < f < fmax else (None, -1)
        orders.append(_num(v, 3))
        order_bin.append(float(vel[kb]) if kb >= 0 else None)
    k0, k1 = math.ceil(lo / df), min(len(vel) - 1, math.floor(hi / df))
    ks = np.arange(k0, k1 + 1) if k1 >= k0 else np.arange(0)
    r = ks * df / c.f1
    rr = np.floor(r + 0.5)
    sync = (np.abs(r - rr) * c.f1 < 2.5 * df) & (rr >= 1) & (rr <= 10)
    non_sync = float(np.sum(vel[ks[~sync]] ** 2)) / SPEC_ENBW
    s0, s1 = math.ceil(0.3 * c.f1 / df), math.floor(0.9 * c.f1 / df)
    sub = float(np.sum(vel[s0:s1 + 1] ** 2)) / SPEC_ENBW if s1 >= s0 else 0.0
    # harmonic counts: a line's bin over 3x the median bin (both per-bin levels)
    fl = _median(vel[math.ceil(lo / df):math.floor(hi / df)])
    harm = sum(1 for h in range(1, 11) if order_bin[_OI[h]] is not None and order_bin[_OI[h]] > 3 * fl)
    half = sum(1 for h in (0.5, 1.5, 2.5) if order_bin[_OI[h]] is not None and order_bin[_OI[h]] > 3 * fl)
    disp = float(np.sum((vel[ks] / (TWO_PI * ks * df)) ** 2)) / SPEC_ENBW if len(ks) and ks[0] > 0 else 0.0
    l2 = _peak_near(vel, df, c.L2, 2)[0] if c.L2 < fmax else None
    feat = {
        "dc": 0, "accRms": _num(st["rms"], 4), "accPeak": _num(st["peak"], 4), "p2p": _num(st["p2p"], 4),
        "crest": _num(st["crest"], 2), "kurt": _num(st["kurt"], 2), "skew": _num(st["skew"], 2), "velRms": _num(vel_rms, 3),
        "accBand": _num(_band_rms(amp, df, lo, hi), 4), "hfRms": _num(_band_rms(amp, df, min(o["hf"], hi), fmax), 4),
        "dispP2P": _num(2 * SQRT2 * math.sqrt(disp) * 1000, 1), "floor": _num(_floor_band(amp, df), 5),
        "orders": orders, "subSync": _num(math.sqrt(sub), 3), "line2x": _num(l2, 3), "nonSync": _num(math.sqrt(non_sync), 3),
        "harm": harm, "half": half,
        "peaks": [[p[0], _num(p[1], 3), p[2]] for p in _find_peaks(vel, df, lo, hi, 6)],
    }
    # six-band method (firmware 1.4.0): [rms, peak Hz, peak mm/s] per band; null without a running speed
    rows = _six_bands(vel, df, lo, hi, c.f1, o.get("edges", BAND_EDGES_DEFAULT)) if math.isfinite(c.f1) and c.f1 > 0 else []
    feat["bands"] = ([[_num(r, 3), _num(h, 2), _num(p, 3)] for r, h, p in rows]
                     if any(math.isfinite(r[0]) for r in rows) else None)
    return {"f": feat, "velRms": vel_rms, "vel": vel, "st": st}


def _env_block(env: dict, band: list, fs: float, kurt: float, orders: list | None, c: _Kin) -> dict:
    """The ``env`` block of FEATURES: defect SNRs at the bearing frequencies, 1X sidebands, peaks."""
    df, amp = env["df"], env["amp"]
    fmax = len(amp) * df
    defects = {}
    for i, name in enumerate(("bpfo", "bpfi", "bsf", "ftf")):
        order = orders[i] if orders else None
        if order is None or order * c.f1 * 1.03 >= fmax:
            defects[name] = [None, 0]
            continue
        snr, harm = None, 0
        for h in range(1, 5):
            f = order * c.f1 * h
            if f * 1.03 >= fmax:
                break
            s = _bin_snr_db(amp, _peak_near(amp, df, f, max(2, _iround(0.02 * f / df)))[1])
            if h == 1:
                snr = s
            if s > 6:
                harm += 1
        defects[name] = [_num(snr, 1), harm]
    sb = None
    if orders and orders[1] is not None:
        f = orders[1] * c.f1
        mid = _peak_near(amp, df, f, 2)[0]
        left = _peak_near(amp, df, f - c.f1, 2)[0]
        right = _peak_near(amp, df, f + c.f1, 2)[0]
        if f + c.f1 < fmax:
            sb = _num(_db20((left + right) / 2 / max(mid, 1e-12)), 1)
    return {
        "band": band, "fs": fs, "df": _jsround(df, 4), "rms": _num(_band_rms(amp, df, 5, fmax), 5), "kurt": _num(kurt, 2),
        "defects": defects, "innerSb": sb, "sync": _num(_bin_snr_db(amp, _peak_near(amp, df, c.f1, 2)[1]), 1),
        "peaks": [[p[0], _num(p[1], 5), p[2]] for p in _find_peaks(amp, df, 5, fmax, 5)],
    }


_OCTAVES = [63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


def _acoustic_features(src: str, sp: dict, o: dict, cap: "_Capture", cal: float) -> dict:
    df, a = sp["df"], sp["amp"]
    fs = o["fs"]
    f = np.arange(1, len(a)) * df
    p = a[1:] ** 2 / SPEC_ENBW                 # power per bin with the window's ENBW divided out: sums are band powers
    tot = float(np.sum(p))
    wt = float(np.sum(p * 10.0 ** (_a_weight(f) / 10.0)))
    cent = float(np.sum(f * p))
    lo = float(np.sum(p[f < 2000]))
    hf = float(np.sum(p[f >= 2000]))
    sel = f >= 100
    cnt = int(np.count_nonzero(sel))
    log_sum = float(np.sum(np.log(p[sel] + 1e-18)))
    arith = float(np.sum(p[sel])) / max(1, cnt)
    flat = math.exp(log_sum / max(1, cnt)) / (arith or 1.0)
    cum = np.cumsum(p)
    j = int(np.searchsorted(cum, 0.85 * tot, side="left")) if tot > 0 else len(p)
    rolloff = (j + 1) * df if j < len(p) else 0.0
    octaves = []
    for fc in _OCTAVES:
        f0, f1 = fc / SQRT2, fc * SQRT2
        octaves.append(None if f0 >= fs / 2 else _num(_spl(_band_rms(a, df, f0, min(f1, fs / 2))), 1))
    dbspl = _spl(math.sqrt(tot))
    hum_k = _peak_near(a, df, cap.c.L2, 2)[1]
    k_lo, k_hi = math.ceil(2000 / df), min(len(a) - 1, math.floor(10000 / df))
    cav_e = float(np.sum(a[k_lo:k_hi + 1] ** 2)) / SPEC_ENBW if k_hi >= k_lo else 0.0
    scn, rng = cap.scn, cap.rng
    crest = scn["mic_crest"] * (1 + 0.03 * rng.standard_normal())
    peaks = [[pk[0], _num(_spl(pk[1]), 1), pk[2]] for pk in _find_peaks(a, df, 20, fs / 2, 6)]
    tot_safe = tot if tot > 0 else 1e-30
    feat = {"t": "features", "src": src, "cid": cap.cid, "fs": fs, "n": o["n"], "df": _jsround(df, 4), "fftN": o["fftN"],
            "seg": max(1, (o["n"] // o["fftN"]) * 2 - 1)}
    if src == "xmic":
        feat["plugged"] = True                      # like Payloads.cpp: only the jack has a plug
    feat.update({
        "clipped": False, "dbfs": _num(dbspl - cal, 1), "dbspl": _num(dbspl, 1),
        "dba": _num(10 * math.log10(max(wt, 1e-30) / P_REF / P_REF), 1),
        "peakdb": _num(dbspl + _db20(crest), 1), "crest": _num(crest, 2),
        "kurt": _num(scn["mic_kurt"] * (1 + 0.03 * rng.standard_normal()), 2),
        "octaves": octaves, "centroid": _num(cent / tot_safe, 0), "flatness": _num(flat, 3), "rolloff": _num(rolloff, 0),
        "hfRatio": _num(10 * math.log10(max(hf, 1e-30) / max(lo, 1e-18)), 1),
        "hum": _num(_bin_snr_db(a, hum_k), 1),
        "tonality": _num(peaks[0][2] if peaks else 0, 1),
        "cavitation": _num(_clamp(cav_e / tot_safe * 2.2 - 0.05, 0, 1), 2),
        "squeal": _num(_clamp(((peaks[0][2] - 12) if peaks and peaks[0][0] > 2000 else 0) / 30, 0, 1), 2),
        "peaks": peaks, "env": None,
    })
    return {"feat": feat, "dbspl": dbspl, "dba": feat["dba"], "df": df}


# ================================================================= diagnosis ===
def _build_findings(cap: "_Capture", cfg: dict) -> list[dict]:
    """Findings for the scenario's fault, with evidence built from the numbers of this capture; sorted by
    severity, then confidence (protocol.md section 4.3).  Rules that need machine details stay silent without
    them (``cfg``: bearing orders, gear teeth, blades, poles - Automatic Diagnostic setup "auto" has none)."""
    scn, m, rng = cap.scn, cap.m, cap.rng
    out: list[dict] = []

    def add(key: str, conf: float, s: int, sens: list, ev: str, advice: str) -> None:
        c = int(_clamp(_iround(conf + 3 * rng.standard_normal()), 1, 99))
        out.append({"f": key, "name": FAULT_NAMES.get(key, key), "c": c, "s": s, "sev": SEVERITIES[s], "sens": sens,
                    "ev": ev, "advice": advice})

    def pct(v: float, tot: float) -> int:
        return _iround(100 * v / tot) if tot > 0 else 0

    zo, xo = m.ord["z"], m.ord["x"]
    vz = m.vel["z"]
    fault = scn["fault"]
    if fault == "unbalance":
        add("unbalance", 84, 2, ["adxl"],
            f"1X {_fmt(zo[1])} mm/s = {pct(zo[1], vz)}% of overall, 2X {pct(zo[3], vz)}%; radial 1X is "
            f"{_fmt(zo[1] / max(xo[1], 0.01), 0)}x the axial 1X",
            "Balance the rotor in place (single plane first); check for build-up, a missing weight, or a loose pulley or fan hub")
    elif fault == "misalignment":
        add("misalignment", 77, 2, ["adxl"],
            f"axial 1X {_fmt(xo[1])} mm/s and 2X {_fmt(xo[3])} mm/s; radial 2X {_fmt(zo[3])} mm/s = {pct(zo[3], zo[1])}% of 1X",
            "Check coupling alignment with a dial gauge or laser; look for soft foot and pipe strain; re-measure after correction")
        add("bent_shaft", 43, 1, ["adxl"], "axial 1X is high, but 2X is larger than 1X, which points to misalignment rather than a bent shaft",
            "Rule out after realigning: a bent shaft keeps 1X dominant")
    elif fault == "bent_shaft":
        add("bent_shaft", 72, 2, ["adxl"],
            f"axial 1X {_fmt(xo[1])} mm/s dominates (1X/2X = {_fmt(xo[1] / max(xo[3], 0.01))}); radial 1X only {_fmt(zo[1])} mm/s",
            "Check shaft runout with a dial indicator and straighten or replace the shaft; re-balance afterwards")
        add("misalignment", 41, 1, ["adxl"], f"2X is {pct(xo[3], xo[1])}% of axial 1X", "Verify coupling alignment")
    elif fault == "looseness":
        add("looseness", 79, 2, ["adxl"],
            f"sub-harmonics 0.5X {_fmt(zo[0])} / 1.5X {_fmt(zo[2])} / 2.5X {_fmt(zo[4])} mm/s; {m.harm} harmonics above the "
            f"floor; noise floor raised",
            "Check foundation bolts, bearing housing fit and base cracks; tighten and re-measure")
        add("unbalance", 42, 1, ["adxl"], "1X is elevated, but harmonics and sub-harmonics dominate the spectrum",
            "Fix the looseness first, then re-check balance")
    elif fault in ("bearing_outer", "bearing_inner"):
        outer = fault == "bearing_outer"
        orders = cfg["orders"]
        d = cap.env_f["defects"].get("bpfo" if outer else "bpfi", [None, 0])
        if orders and d[0] is not None and d[0] > 6:
            order_hz = orders[0] if outer else orders[1]
            ev = (("BPFO " if outer else "BPFI ") + f"{_fmt(order_hz * cap.c.f1)} Hz +{_fmt(d[0])} dB over the floor, {d[1]} "
                  "harmonics in the envelope spectrum; "
                  + (f"1X sidebands {_fmt(cap.env_f.get('innerSb'))} dB; " if not outer else "")
                  + f"envelope kurtosis {_fmt(cap.env_f.get('kurt'))}; mic HF {_fmt(cap.hf_ratio)} dB")
            add(fault, 83 if outer else 87, 3, ["adxl", "xmic"], ev,
                "Plan a bearing replacement; check lubrication, mounting fit and shaft currents. Keep monitoring: this defect grows quickly")
            add("bearing_wear", 53 if outer else 58, 1, ["adxl"],
                f"high-frequency noise floor {_fmt(m.hf['z'] * 1000, 1)} mg in the 200-360 Hz band",
                "Check lubrication quantity and type; re-grease if suitable")
        else:                                        # not located: one bearing-wear finding (no duplicate key)
            add("bearing_wear", 64, 2, ["adxl"],
                f"impulsive (kurtosis {_fmt(cap.st['z']['kurt'])}), high-frequency noise floor {_fmt(m.hf['z'] * 1000, 1)} mg "
                "in the 200-360 Hz band, but no defect line at the "
                + ("configured bearing frequencies: check the bearing type (m.brg)" if orders
                   else "bearing frequencies: without machine details (setup Auto) the defect cannot be located"
                   if cfg.get("auto") else "bearing frequencies: select the bearing (m.brg) to locate the defect"),
                "Enter the bearing (Machine details setup) to find the defect frequency; check lubrication"
                if cfg.get("auto") else "Select the correct bearing in the machine profile to find the defect frequency; check lubrication")
    elif fault == "cavitation":
        add("cavitation", 81, 2, ["xmic", "adxl"],
            f"broadband 2-10 kHz {_fmt(cap.cav_db)} dB over a healthy pump; crackle (mic kurtosis {_fmt(scn['mic_kurt'])}); "
            "vibration floor raised above 100 Hz",
            "Check suction conditions: NPSH margin, blocked strainer or valve, air ingress; run closer to the best efficiency point")
        if cfg["blades"]:
            add("blade_pass", 46, 1, ["adxl"], f"vane pass {_fmt(cap.c.bpf)} Hz at {_fmt(m.bpf)} mm/s",
                "Compare with a baseline: a rising vane-pass line means impeller wear or gap changes")
    elif fault == "electrical":
        add("electrical", 78, 2, ["adxl", "xmic"],
            f"2xLF {_fmt(cap.c.L2, 0)} Hz line {_fmt(m.line2x)} mm/s = {pct(m.line2x, vz)}% of overall, present on all axes; "
            f"acoustic hum +{_fmt(cap.hum_db)} dB",
            "Check air-gap eccentricity, winding faults and supply imbalance. Confirm: the line vanishes the instant power is cut during coast-down")
        if cfg["poles"]:
            add("rotor_bar", 36, 1, ["adxl"], "no pole-pass sidebands around 1X", "Not confirmed; a current signature analysis would settle it")
    elif fault == "gear_mesh" and cfg["teeth"]:
        add("gear_mesh", 82, 2, ["adxl", "xmic"],
            f"GMF {cfg['teeth']}x = {_fmt(cap.c.gmf)} Hz {_fmt(m.gmf)} mm/s with +/-1X sidebands; mic tone "
            f"{_fmt(cap.gmf_db)} dB over the floor",
            "Inspect tooth wear, backlash and lubricant; sidebands at 1X point to an eccentric or bent gear")
    anomw = cfg["anomw"]
    if cap.anomaly is not None and cap.anomaly > anomw:
        add("anomaly", _clamp(40 + 8 * (cap.anomaly - anomw), 40, 95), 2 if cap.anomaly > 2 * anomw else 1, ["adxl", "xmic"],
            f"score {_fmt(cap.anomaly)} (limit {_fmt(anomw)}) versus the learned baseline",
            "Compare with the baseline spectrum on the Vibration tab to see what changed")
    out = [f for f in out if f["c"] >= cfg["min_conf"]]
    out.sort(key=lambda f: (-f["s"], -f["c"]))
    return out


class _Capture:
    """Everything one simulated capture produced: spectra, waveforms, features, live summary and - when it was
    analysed while Automatic Diagnostic ran - the diagnosis (``diag``; None otherwise)."""

    def __init__(self, scn: dict, rng: np.random.Generator, c: _Kin, rpm: float, cid: int) -> None:
        self.scn, self.rng, self.c, self.f1, self.rpm, self.cid = scn, rng, c, c.f1, rpm, cid
        self.spectra: list[dict | None] = [None] * len(SLOTS)
        self.waves: dict[str, dict] = {}
        self.src: dict[str, dict] = {}
        self.features: dict[str, dict] = {}
        self.st: dict[str, dict] = {}
        self.m = SimpleNamespace(ord={}, vel={}, hf={}, harm=0, line2x=0.0, bpf=0.0, gmf=0.0)
        self.env_f: dict | None = None
        self.hf_ratio = self.hum_db = self.gmf_db = None
        self.cav_db = 0.0
        self.anomaly: float | None = None
        self.zone = 0
        self.diag: dict | None = None
        self.live: dict = {}


# ================================================================ schedulers ===
class _ManualHandle:
    __slots__ = ("when", "seq", "fn", "cancelled")

    def __init__(self, when: float, seq: int, fn: Callable[[], None]) -> None:
        self.when, self.seq, self.fn, self.cancelled = when, seq, fn, False

    def __lt__(self, other: "_ManualHandle") -> bool:
        return (self.when, self.seq) < (other.when, other.seq)

    def cancel(self) -> None:
        self.cancelled = True


class ManualScheduler:
    """Virtual time for tests: callbacks run only inside :meth:`advance`, in time order (FIFO for equal
    times); ``time()`` returns the virtual clock."""

    def __init__(self, start: float = 0.0) -> None:
        self._now = float(start)
        self._q: list[_ManualHandle] = []
        self._seq = 0

    def time(self) -> float:
        return self._now

    def call_soon(self, fn: Callable[[], None]) -> _ManualHandle:
        return self._push(self._now, fn)

    def call_later(self, delay: float, fn: Callable[[], None]) -> _ManualHandle:
        return self._push(self._now + max(0.0, float(delay)), fn)

    def _push(self, when: float, fn: Callable[[], None]) -> _ManualHandle:
        h = _ManualHandle(when, self._seq, fn)
        self._seq += 1
        heapq.heappush(self._q, h)
        return h

    def advance(self, seconds: float = 0.0) -> None:
        """Move the clock forward by ``seconds``, running every callback that falls due on the way."""
        end = self._now + max(0.0, float(seconds))
        q = self._q
        while q:
            h = q[0]
            if h.cancelled:
                heapq.heappop(q)
                continue
            if h.when > end:
                break
            heapq.heappop(q)
            if h.when > self._now:
                self._now = h.when
            h.fn()
        self._now = end

    def pending(self) -> int:
        """Callbacks still scheduled (cancelled ones excluded)."""
        return sum(1 for h in self._q if not h.cancelled)


class AsyncioScheduler:
    """The scheduler interface on an asyncio loop (the GUI's qasync loop): ``loop.call_later`` & co."""

    def __init__(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self.loop = loop or asyncio.get_running_loop()

    def time(self) -> float:
        return self.loop.time()

    def call_soon(self, fn: Callable[[], None]):
        return self.loop.call_soon(fn)

    def call_later(self, delay: float, fn: Callable[[], None]):
        return self.loop.call_later(max(0.0, float(delay)), fn)


def _cancel(h) -> None:
    if h is not None:
        h.cancel()


# =================================================================== firmware ===
class _Task:
    __slots__ = ("type", "cancel", "progress")

    def __init__(self, type_: str) -> None:
        self.type = type_
        self.cancel: Callable[[], None] | None = None
        self.progress: Callable[[], float] | None = None


class _Cmd:
    """One parsed command line: verb, request id, arguments and the reply helpers."""

    __slots__ = ("fw", "word", "rid", "args", "a0", "text")

    def __init__(self, fw: "SimFirmware", word: str, rid: int | None, args: list[str], text: str) -> None:
        self.fw, self.word, self.rid, self.args, self.text = fw, word, rid, args, text
        self.a0 = args[0].lower() if args else ""

    def ok(self, extra: dict | None = None) -> None:
        self.fw._reply(self.word, True, self.rid, extra)

    def fail(self, err: str) -> None:
        self.fw._reply(self.word, False, self.rid, {"err": err})


class _StreamSource:
    """One sensor of a running raw stream."""

    __slots__ = ("name", "sid", "fs", "ch", "fpc", "scale", "inv_scale", "synth", "produced", "seq", "backlog")

    def __init__(self, name: str, fs: float, ch: int, fpc: int, scale: float, true_scale: float, synth) -> None:
        self.name, self.fs, self.ch, self.fpc, self.scale, self.synth = name, float(fs), ch, fpc, scale, synth
        self.sid = STREAM_SENSORS.index(name)
        self.inv_scale = 1.0 / true_scale
        self.produced = 0                         # samples (frames) emitted since the stream started
        self.seq = 0                              # RawHeader.seq: chunks of this sensor
        self.backlog = max(fpc, int(self.fs * STREAM_BACKLOG_S))


class _Stream:
    __slots__ = ("sources", "t0", "ticks", "csv")

    def __init__(self, sources: list[_StreamSource], t0: float, csv: bool) -> None:
        self.sources, self.t0, self.ticks, self.csv = sources, t0, 0, csv


_ID_RE = re.compile(r"^#(\d+)\s*(.*)$", re.S)


class SimFirmware:
    """The simulated MachineMedic firmware of one link: command parser, machine model, timers and tasks.

    ``output(bytes)`` receives the bytes for the host (from a scheduler callback); ``on_gone(reason)`` is
    called after ``reboot`` / ``dfu`` / ``sleep`` (the device leaves the link, like a USB port that vanishes).
    """

    def __init__(self, scenario: str, scheduler, *, seed: int | None = None, live_ms: int = 0,
                 capture_ms: int = 1300, capture_gap_ms: int = 1300) -> None:
        self.sched = scheduler
        self.seed = 20260101 if seed is None else int(seed)
        self.rng = np.random.default_rng(self.seed)
        self.scn = _SCENARIO_BY_ID.get(scenario, SCENARIO_LIST[0])
        self.live_ms_override = int(live_ms or 0)
        self.gap = capture_gap_ms / 1000.0
        self.dur = capture_ms / 1000.0
        self.output: Callable[[bytes], None] | None = None
        self.on_gone: Callable[[str], None] | None = None
        self.up = False
        self.bin = False
        self._seq = 0
        self._outq: list[bytes] = []
        self._flush_h = None
        self._rxbuf = bytearray()
        self._lines: deque[str] = deque()
        self._line_h = None
        self._timers: set = set()
        self._live_h = None
        self._live_period = 1.0
        self._cap_h = None
        self._cap_done_h = None
        self._stream_h = None
        self.subs: set[str] = set(SUBS_BIN_DEFAULT)
        now = scheduler.time()
        self._boot = now - 5.0
        self._mono0 = now
        self._wall0 = _time.time()
        self._time_base = 0
        self._time_set_at = now
        self.time_synced = False
        self.mode = "idle"
        self.monitor_on = True
        self.hold = False
        self.capturing = False
        self.cap_start = 0.0
        self.cid = 120
        self.capture_count = 0
        self.task: _Task | None = None
        self.alarm_active = False
        self.alarm_acked = False
        self.alarm_level_sent = 0
        self.baseline_valid = False
        self.baseline_count = 0
        self.baseline_target = 10
        self.base_sev = 0
        self.streaming: _Stream | None = None
        self.cal: dict | None = None               # running wizard {type, def, value}
        self.cal_state: dict | None = None         # CalState of the last wizard (kept after it finished)
        self.autodiag_on = False                   # Automatic Diagnostic runs (firmware 1.4.0)
        self._ad_started_rec = False               # ... and started the recording (its stop ends it again)
        self._ad_sent: tuple | None = None         # (on, setup) last announced by an "autodiag" event
        self._single: dict | None = None           # running "measure": {"n": captures, "k": done}
        self._avg: dict[int, dict] = {}            # SpectrumStore averaging per slot: {"amp", "n", "df"}
        self._boot_pending = False
        self._commands: dict[str, Callable[[_Cmd], None]] = {
            "bin": self._cmd_mode, "text": self._cmd_mode, "mode": self._cmd_mode, "info": self._cmd_info,
            "version": self._cmd_version, "help": self._cmd_help, "status": self._cmd_status, "schema": self._cmd_schema,
            "get": self._cmd_get, "set": self._cmd_set, "save": self._cmd_save, "defaults": self._cmd_defaults,
            "profile": self._cmd_profile, "measure": self._cmd_measure, "monitor": self._cmd_monitor,
            "autodiag": self._cmd_autodiag, "hold": self._cmd_hold,
            "sub": self._cmd_sub, "unsub": self._cmd_sub, "spec": self._cmd_spec, "wave": self._cmd_wave,
            "stream": self._cmd_stream, "plot": self._cmd_plot, "log": self._cmd_log, "baseline": self._cmd_baseline,
            "bump": self._cmd_bump, "cal": self._cmd_cal, "selftest": self._cmd_selftest, "cancel": self._cmd_cancel,
            "ack": self._cmd_ack, "time": self._cmd_time, "name": self._cmd_name, "reboot": self._cmd_power,
            "dfu": self._cmd_power, "sleep": self._cmd_power, "stats": self._cmd_stats,
        }
        self._init_settings()
        # A real device starts idle (mon.auto defaults to off since firmware 1.1.0) and waits for Record;
        # the demo device records from power-up so the app's pages fill by themselves.  Like the device it
        # starts in manual analysis (diag.auto 0): Automatic Diagnostic is the user's choice.
        self.g["mon.auto"] = 1
        self._apply_scenario_settings()
        self.cap = self._capture(self.scn)             # something to serve before the first monitor capture
        self.log_records: list[dict] = self._make_trend()

    # ---------------------------------------------------------------- settings ---
    def _init_settings(self) -> None:
        self.g: dict[str, Any] = {}
        self.pf: list[dict[str, Any]] = [{} for _ in range(4)]
        self.active = 0
        for d in SCHEMA:
            if d["key"] == "profile":
                continue
            if "profile" in d["flags"]:
                for i, p in enumerate(self.pf):
                    p[d["key"]] = f"Machine {i + 1}" if d["key"] == "m.name" else d["def"]
            else:
                self.g[d["key"]] = d["def"]
        # firmware 1.4.0 keys an older registry lacks, and diag.auto's new default (see FW14_DEFAULTS)
        for k, v in FW14_DEFAULTS.items():
            if k not in SCHEMA_BY_KEY or k == "diag.auto":
                self._put(k, v)

    def _put(self, key: str, value: Any) -> None:
        """Store a setting by key (one the registry does not hold lives with the global settings)."""
        d = SCHEMA_BY_KEY.get(key)
        if d is not None:
            self._store(d, value)
        else:
            self.g[key] = value

    def band_edges(self) -> list[float]:
        """Six-band edges in orders of 1X (band.e0 .. band.e5), sorted as the analyzer uses them."""
        out = []
        for i, dflt in enumerate(BAND_EDGES_DEFAULT):
            try:
                x = float(self.val(f"band.e{i}"))
            except (TypeError, ValueError):
                x = math.nan
            out.append(x if math.isfinite(x) and x > 0 else dflt)
        return sorted(out)

    def _apply_scenario_settings(self) -> None:
        # The demo machine is a documented 6205-bearing motor; scenarios add their own configuration.
        p = self.pf[0]
        p["m.name"] = ("Demo " + self.scn["name"])[:SCHEMA_BY_KEY["m.name"]["max"]]     # a valid m.name (<= 15)
        p["m.brg"] = 2
        for k, v in self.scn.get("settings", {}).items():
            p[k] = v

    def set_scenario(self, scenario_id: str) -> None:
        """Switch the simulated machine live: new model, new history; the next capture (and a running
        stream, from its next chunk) shows it."""
        s = _SCENARIO_BY_ID.get(scenario_id)
        if s is None:
            raise ValueError(f"unknown scenario {scenario_id!r}")
        self.scn = s
        p = self.pf[0]
        for k in ("m.type", "m.poles", "m.teeth", "m.blades"):
            p[k] = SCHEMA_BY_KEY[k]["def"]
        self._apply_scenario_settings()
        self.alarm_active = False
        self.alarm_acked = False
        self.alarm_level_sent = 0
        self._avg.clear()                           # another machine: fresh spectrum averages
        self.cap = self._capture(self.scn, diagnose=self.autodiag_on, setup=self._diag_setup() if self.autodiag_on else None)
        self.log_records = self._make_trend()
        if self.streaming is not None:
            phases = _Phases(self.rng)
            for src in self.streaming.sources:
                src.synth = self._stream_synth(src.name, phases)
        self._evt({"ev": "settings", "keys": ["m.name", "m.brg", "m.type", "m.poles", "m.teeth", "m.blades"]})

    def val(self, key: str) -> Any:
        d = SCHEMA_BY_KEY.get(key)
        if key == "profile":
            return self.active + 1
        if d is not None and "profile" in d["flags"]:
            return self.pf[self.active].get(key)
        return self.g.get(key)

    # The value helpers follow core/Settings.cpp: settingGetRaw(), settingGetText(), settingSetText()
    # (same accepted forms and the same error texts).
    @staticmethod
    def _raw_value(d: dict, v: Any) -> str:
        if d["type"] == "float":
            return _to_fixed(v, d["dec"])
        return str(v)

    @staticmethod
    def _human_value(d: dict, v: Any) -> str:
        unit = " " + d["unit"] if d["unit"] else ""
        if d["key"] == "pdm.gain":
            db = (float(v) - 40) * 0.5
            return ("+" if db >= 0 else "") + _to_fixed(db, 1) + " dB"
        t = d["type"]
        if t == "bool":
            return "On" if v else "Off"
        if t == "enum":
            opts = d["options"]
            return (opts[v] if isinstance(v, int) and 0 <= v < len(opts) else str(v)) + unit
        if t == "enum16":
            vals = d["values"]
            return (d["options"][vals.index(v)] if v in vals else str(v)) + unit
        if t == "string":
            return "Auto" if d["key"] == "ble.name" and not v else str(v)
        if t == "float":
            return _to_fixed(v, d["dec"]) + unit
        return ZERO_ALIAS[d["key"]] if v == 0 and d["key"] in ZERO_ALIAS else str(v) + unit

    def _parse_value(self, d: dict, text: str) -> dict:
        """Parse + validate like settingSetText(): ``{"v": value}`` or ``{"err": text}``."""
        t = str(text).strip()[:63]
        low = t.lower()

        def bool_word(x: str) -> int | None:
            x = x.lower()
            return 1 if x in ("1", "on", "true", "yes") else 0 if x in ("0", "off", "false", "no") else None

        def unitless(x: str) -> float:
            u = d["unit"]
            if u and x.lower().endswith(u.lower()):
                x = x[:-len(u)].strip()
            return math.nan if x == "" else _js_number(x)

        typ = d["type"]
        if typ == "string":
            if len(t) >= 2 and t[0] == '"' and t[-1] == '"':
                t = t[1:-1]
            return {"v": re.sub(r"[^ -~]", "", t)[:d["max"]]}
        if typ == "bool":
            b = bool_word(t)
            if b is not None:
                return {"v": b}
            n = _js_number(t)
            return {"v": int(n)} if t != "" and n in (0.0, 1.0) else {"err": "expected on/off"}
        if typ == "enum":
            opts = d["options"]
            i = next((k for k, o in enumerate(opts) if o.lower() == low), -1)
            n = _js_number(t)
            if i < 0 and t != "" and math.isfinite(n) and n.is_integer() and 0 <= n < len(opts):
                i = int(n)
            if i < 0 and t:
                pre = [k for k, o in enumerate(opts) if o.lower().startswith(low)]
                if len(pre) == 1:
                    i = pre[0]
            return {"v": i} if i >= 0 else {"err": f"unknown option (index 0..{len(opts) - 1} or a label)"}
        if typ == "enum16":
            opts, vals = d["options"], d["values"]
            i = next((k for k, o in enumerate(opts) if o.lower() == low), -1)
            if i < 0:
                n = unitless(t)
                if math.isfinite(n) and n in vals:
                    i = vals.index(n)
            if i < 0 and re.match(r"[a-z]", t, re.I):
                pre = [k for k, o in enumerate(opts) if o.lower().startswith(low)]
                if len(pre) == 1:
                    i = pre[0]
            return {"v": vals[i]} if i >= 0 else {"err": "expected one of " + ",".join(str(v) for v in vals)}
        n = unitless(t)
        if not math.isfinite(n) and d["key"] == "profile":
            k = next((i for i, p in enumerate(self.pf) if t and str(p.get("m.name") or "").lower() == low), -1)
            if k >= 0:
                n = float(k + 1)
        if not math.isfinite(n) and d["key"] in ZERO_ALIAS and (low == ZERO_ALIAS[d["key"]].lower() or bool_word(t) == 0):
            n = 0.0
        if not math.isfinite(n) and d["key"] == "pdm.gain" and low.endswith("db"):
            n = 40 + 2 * _js_number(t[:-2].strip() or "x")
        if not math.isfinite(n):
            return {"err": "not a number"}
        v: int | float = n if typ == "float" else _iround(n)
        if v < d["min"] or v > d["max"]:
            if typ == "float":
                return {"err": f"out of range ({_to_fixed(d['min'], d['dec'])}..{_to_fixed(d['max'], d['dec'])})"}
            return {"err": f"out of range ({d['min']}..{d['max']})"}
        return {"v": v}

    def _store(self, d: dict, v: Any) -> None:
        if d["key"] == "profile":
            self.active = int(v) - 1
        elif "profile" in d["flags"]:
            self.pf[self.active][d["key"]] = v
        else:
            self.g[d["key"]] = v

    def _value_of(self, d: dict) -> str:
        return str(self.active + 1) if d["key"] == "profile" else self._raw_value(d, self.val(d["key"]))

    def _text_of(self, d: dict) -> str:
        return str(self.active + 1) if d["key"] == "profile" else self._human_value(d, self.val(d["key"]))

    def enabled(self) -> dict[str, bool]:
        return {k: bool(self.val(k + ".en")) for k in ("adxl", "imu", "pdm", "xmic", "env")}

    def bearing_cfg(self) -> list[float] | None:
        """Defect orders [BPFO, BPFI, 2xBSF, FTF] of the configured bearing (x 1X), None without one."""
        sel = self.val("m.brg")
        if not sel:
            return None
        if sel == 1:
            n, d, pd, ang = (float(self.val(k)) for k in ("m.brg.n", "m.brg.d", "m.brg.pd", "m.brg.ang"))
        else:
            n, d, pd, ang = BEARING_LIB[min(sel - 2, len(BEARING_LIB) - 1)]
        r = d / pd * math.cos(ang * math.pi / 180)
        return [n / 2 * (1 - r), n / 2 * (1 + r), pd / (2 * d) * (1 - r * r) * 2, 0.5 * (1 - r)]

    # ------------------------------------------------------------------- clock ---
    def _now(self) -> float:
        return self.sched.time()

    def _wall_now(self) -> float:
        return self._wall0 + (self.sched.time() - self._mono0)

    def clock_unix(self) -> int:
        """Unix seconds: counted from the last ``time`` command (App::setTime), else the PC's clock."""
        if self.time_synced:
            return self._time_base + int(math.floor(self._now() - self._time_set_at))
        return int(math.floor(self._wall_now()))

    def uptime_s(self) -> int:
        return int(max(0.0, self._now() - self._boot))

    # ------------------------------------------------------------------ output ---
    def _frame(self, ftype: int, payload: bytes) -> None:
        if not self.up or not self.bin:
            return
        self._outq.append(mp.build_frame(ftype, self._seq, payload))
        self._seq = (self._seq + 1) & 0xFF
        self._schedule_flush()

    def _text_out(self, text: str) -> None:
        if self.up:
            self._outq.append(text.encode("utf-8"))
            self._schedule_flush()

    def _schedule_flush(self) -> None:
        if self._flush_h is None:
            self._flush_h = self.sched.call_soon(self._flush)

    def _flush(self) -> None:
        self._flush_h = None
        q, self._outq = self._outq, []
        if self.up and q and self.output is not None:
            self.output(b"".join(q))

    @staticmethod
    def _json_bytes(obj: dict) -> bytes:
        return mp.encode_json(_jsonable(obj))

    def _reply(self, word: str, ok: bool, rid: int | None, extra: dict | None = None) -> None:
        o: dict[str, Any] = {"re": word, "ok": ok}
        if rid is not None:
            o["id"] = rid
        if extra:
            o.update(extra)
        self._frame(mp.FT_JSON, self._json_bytes(o))

    def _evt(self, obj: dict) -> None:
        if "events" in self.subs:
            self._frame(mp.FT_EVENT, self._json_bytes({"t": "event", **obj}))

    def _later(self, delay: float, fn: Callable[[], None]):
        """A one-shot timer that dies with the link (cancelled by :meth:`stop`)."""
        box: list = []

        def run() -> None:
            self._timers.discard(box[0])
            if self.up:
                fn()

        h = self.sched.call_later(delay, run)
        box.append(h)
        self._timers.add(h)
        return h

    def _cancel_later(self, h) -> None:
        if h is not None:
            h.cancel()
            self._timers.discard(h)

    # --------------------------------------------------------------- lifecycle ---
    def start(self) -> None:
        """A host session begins (USB: DTR raised): text mode, nothing is sent until the host asks."""
        if self._boot_pending:                      # it rebooted / slept since the last session
            self._boot_pending = False
            now = self._now()
            self._boot = now
            self.subs = set(SUBS_BIN_DEFAULT)
            self.hold = False
            self.alarm_active = self.alarm_acked = False
            self.alarm_level_sent = 0
            self.capture_count = 0
            self.time_synced = False
        self.up = True
        self.bin = False
        self._seq = 0
        self._rxbuf.clear()
        self._lines.clear()
        self.mode = "monitor" if self.val("mon.auto") else "idle"
        self.monitor_on = self.mode == "monitor"
        self._single = None
        # Automatic Diagnostic follows "Start at power-up" (diag.auto) at every session start, as the
        # recording follows mon.auto; started from idle it starts the recording and remembers that it did.
        self.autodiag_on = bool(self.val("diag.auto")) and any(self.enabled()[k] for k in STREAM_SENSORS)
        self._ad_started_rec = self.autodiag_on and not self.monitor_on
        if self._ad_started_rec:
            self.mode = "monitor"
            self.monitor_on = True
        self._reset_alarm()
        self.cap.diag = None                         # no diagnosis result in this session yet
        self._ad_sent = self._autodiag_state()
        self._restart_live()
        if self.monitor_on:
            self._schedule_capture(self.gap)

    def stop(self) -> None:
        """The host session ended: every timer stops, queued output is dropped.  Idempotent."""
        self.up = False
        self.bin = False
        for h in (self._live_h, self._cap_h, self._cap_done_h, self._stream_h, self._flush_h, self._line_h):
            _cancel(h)
        self._live_h = self._cap_h = self._cap_done_h = self._stream_h = self._flush_h = self._line_h = None
        for h in list(self._timers):
            h.cancel()
        self._timers.clear()
        self._outq = []
        self._lines.clear()
        self._rxbuf.clear()
        self.capturing = False
        self.task = None
        self.streaming = None
        self.cal = None
        self._single = None

    def _restart_live(self) -> None:
        _cancel(self._live_h)
        ms = self.live_ms_override or self.val("ble.live") or 1000
        self._live_period = max(0.05, ms / 1000.0)
        self._live_h = self.sched.call_later(self._live_period, self._live_tick)

    def _live_tick(self) -> None:
        self._live_h = None
        if not self.up:
            return
        try:
            if self.bin and "live" in self.subs:
                self._send_live()
        finally:
            if self.up:
                self._live_h = self.sched.call_later(self._live_period, self._live_tick)

    def _set_mode(self, mode: str) -> None:
        if self.mode == mode:
            return
        self.mode = mode
        if mode == "idle":                           # App::enterMode(): the recording ended, so did Automatic
            self._autodiag_stop(stop_recording=False)    # Diagnostic (its events before the mode event)
        self._evt({"ev": "mode", "mode": mode})

    def _idle_mode(self) -> None:
        if self.streaming is not None:              # the stream owns the acquisition until it stops
            return
        self._set_mode("monitor" if self.monitor_on else "idle")
        if self.monitor_on:
            self._schedule_capture(self.gap)

    # ----------------------------------------------------------------- receive ---
    def rx(self, data: bytes) -> None:
        """Bytes from the host: lines end with ``\\n`` (``\\r`` ignored, tabs read as spaces); one line is
        executed at a time, a few ms after it arrived."""
        self._rxbuf += data
        while True:
            i = self._rxbuf.find(b"\n")
            if i < 0:
                break
            raw = bytes(self._rxbuf[:i]).replace(b"\r", b"")
            del self._rxbuf[:i + 1]
            if len(raw) > MAX_LINE:
                self._lines.append("\x00toolong")
            else:
                line = raw.decode("utf-8", errors="replace").replace("\t", " ").strip()
                if line:
                    self._lines.append(line)
        if len(self._rxbuf) > 4096:                 # a runaway line without '\n'
            self._rxbuf.clear()
            self._lines.append("\x00toolong")
        if self._lines and self._line_h is None:
            self._line_h = self.sched.call_later(0.003, self._next_line)

    def _next_line(self) -> None:
        self._line_h = None
        if not self.up or not self._lines:
            return
        line = self._lines.popleft()
        try:
            if line == "\x00toolong":
                if self.bin:
                    self._frame(mp.FT_JSON, self._json_bytes({"re": "error", "ok": False, "err": f"line too long (max {MAX_LINE})"}))
            else:
                self._handle(line)
        finally:
            if self.up and self._lines and self._line_h is None:
                self._line_h = self.sched.call_later(0.003, self._next_line)

    # Command processor: the same words, arguments, reply fields and error texts as
    # firmware/MachineMedic/src/comms/Commands.cpp.
    def _handle(self, line: str) -> None:
        rid = None
        text = line
        m = _ID_RE.match(line)
        if m:
            rid = int(m.group(1))
            text = m.group(2)
        text = text.strip()
        if not text:
            return
        parts = text.split()
        word = parts[0].lower()
        if word.startswith("@"):
            word = word[1:]                          # "@bin": the reply carries the word without '@'
        c = _Cmd(self, word, rid, parts[1:], text)
        to_bin = word == "bin" or (word == "mode" and c.a0 in ("bin", "binary"))
        if not self.bin and not to_bin:
            return                                   # text mode is not simulated
        fn = self._commands.get(word)
        if fn is None:
            c.fail(f"unknown command '{word}' (try help)")
            return
        try:
            fn(c)
        except Exception as e:                       # never leave the host waiting for a reply
            c.fail(f"internal error: {e.__class__.__name__}: {e}")
            raise

    # ------------------------------------------------------- argument parsing ---
    @staticmethod
    def _on_off(s: str) -> bool | None:
        t = str(s).lower()
        if t in ("on", "1", "true", "yes"):
            return True
        if t in ("off", "0", "false", "no"):
            return False
        return None

    @staticmethod
    def _slot(s: str) -> int:
        t = str(s).lower()
        if t in SLOTS:
            return SLOTS.index(t)
        n = _parse_u32(t, None)
        return n if n is not None and n < len(SLOTS) else -1

    @staticmethod
    def _sensor(s: str) -> str | None:
        t = str(s).lower()
        if t in STREAM_SENSORS:
            return t
        if t in ("mic", "ext"):
            return "xmic"
        n = _parse_u32(t, None)
        return STREAM_SENSORS[n] if n is not None and n < 4 else None

    @staticmethod
    def _axis(s: str) -> str | None:
        t = str(s).lower()
        if len(t) == 1 and t in "xyz":
            return t
        n = _parse_u32(t, None)
        return AXES[n] if n is not None and n < 3 else None

    def _busy_text(self) -> str:
        if self.task is not None:
            return "Busy: " + self.mode
        if self.streaming is not None:
            return "Busy: stream"
        return ""

    def _takeover_text(self) -> str:
        """App::takeOver(): tasks start only from idle / monitor."""
        return self._busy_text() or ("Busy: single" if self.mode == "single" else "")

    # ----------------------------------------------------------------- commands ---
    def _cmd_mode(self, c: _Cmd) -> None:
        if c.word == "bin" or (c.word == "mode" and c.a0 in ("bin", "binary")):
            # like setMode(): binary default subscriptions, the reply is the HELLO frame
            self.bin = True
            self.subs = set(SUBS_BIN_DEFAULT)
            self._frame(mp.FT_HELLO, self._json_bytes(self._hello()))
        elif c.word == "text" or c.a0 == "text":
            self.bin = False
            self._text_out("OK text mode\n")
        elif not c.args:
            c.ok({"mode": "bin"})
        else:
            c.fail("usage: mode text|bin")

    def _cmd_info(self, c: _Cmd) -> None:
        self._frame(mp.FT_HELLO, self._json_bytes(self._hello()))

    def _cmd_version(self, c: _Cmd) -> None:
        c.ok({"fw": FW_VERSION, "proto": 1, "build": FW_BUILD})

    def _cmd_help(self, c: _Cmd) -> None:
        c.ok({"cmds": list(COMMANDS)})

    def _cmd_status(self, c: _Cmd) -> None:
        self._send_live()

    def _page(self, start: int, make: Callable[[dict], Any]) -> tuple[list, int | None]:
        items: list = []
        size = 0
        i = start
        while i < len(SCHEMA):
            item = make(SCHEMA[i])
            n = len(json.dumps(item, separators=(",", ":"), ensure_ascii=False)) + 2
            if items and size + n > PAGE_LIMIT:
                break
            items.append(item)
            size += n
            i += 1
        return items, (i if i < len(SCHEMA) else None)

    def _cmd_schema(self, c: _Cmd) -> None:
        start = _parse_u32(c.args[0] if c.args else None, 0)
        if start is None:
            c.fail("usage: schema [from]")
            return
        items, nxt = self._page(start, lambda d: d)
        c.ok({"count": len(SCHEMA), "from": start, "settings": items, "next": nxt})

    def _cmd_get(self, c: _Cmd) -> None:
        if not c.args:
            c.fail("usage: get <key> | get all [from]")
            return
        if c.a0 == "all":
            start = _parse_u32(c.args[1] if len(c.args) > 1 else None, 0)
            if start is None:
                c.fail("usage: get all [from]")
                return
            items, nxt = self._page(start, lambda d: [d["key"], self._value_of(d)])
            c.ok({"count": len(SCHEMA), "from": start, "values": dict(items), "next": nxt})
            return
        d = SCHEMA_BY_KEY.get(c.a0)
        if d is None:
            c.fail(f"unknown key '{c.a0}'")
        else:
            c.ok({"key": d["key"], "value": self._value_of(d), "text": self._text_of(d)})

    def _cmd_set(self, c: _Cmd) -> None:
        if len(c.args) < 2:
            c.fail("usage: set <key> <value>")
            return
        key = c.args[0].lower()
        d = SCHEMA_BY_KEY.get(key)
        if d is None:
            c.fail(f"unknown key '{key}'")
            return
        if key == "profile":                         # switching profiles reloads baseline / bump data
            n = _parse_u32(c.args[1], None)
            if n is None or not 1 <= n <= 4:
                c.fail("out of range (1..4)")
                return
            err = self._select_profile(n - 1)
            if err:
                c.fail(err)
                return
            c.ok({"key": key, "value": str(self.active + 1), "text": str(self.active + 1), "reboot": False})
            return
        if "readonly" in d["flags"]:
            c.fail("read-only")
            return
        r = self._parse_value(d, re.sub(r"^\S+\s+\S+\s*", "", c.text, count=1))
        if "err" in r:
            c.fail(r["err"])
            return
        self._store(d, r["v"])
        c.ok({"key": key, "value": self._value_of(d), "text": self._text_of(d), "reboot": "reboot" in d["flags"]})
        if key == "ble.live":
            self._restart_live()
        elif key.startswith("fft."):
            self._avg.clear()                        # new averaging: the next capture starts a fresh block
        elif key == "diag.setup":
            self._autodiag_announce()
        # the firmware sends {"ev":"settings","keys":[key]} to the OTHER links only: there are none here

    def _cmd_save(self, c: _Cmd) -> None:
        c.ok({"deferred": False})

    def _cmd_defaults(self, c: _Cmd) -> None:
        if c.args and c.a0 != "keepcal":
            c.fail("usage: defaults [keepcal]")
            return
        keep = c.a0 == "keepcal"
        cal = {k: v for k, v in self.g.items() if k.startswith("cal.")}
        self._init_settings()
        if keep:
            self.g.update(cal)
        # the firmware tells the OTHER links ({"ev":"settings","keys":["*"]}); this link has the reply
        c.ok({"keepcal": keep})
        self._restart_live()
        self._avg.clear()
        self._autodiag_announce()                    # diag.setup may be back at "auto"

    def _cmd_profile(self, c: _Cmd) -> None:
        if c.args:
            n = _parse_u32(c.a0, None)
            if n is None or not 1 <= n <= 4:
                c.fail("profile must be 1..4")
                return
            err = self._select_profile(n - 1)
            if err:
                c.fail(err)
                return
        # "active" is the user's 1..4 here; HELLO, LIVE and the "profile" event carry the 0-based index
        c.ok({"active": self.active + 1, "index": self.active, "name": self.pf[self.active]["m.name"]})

    def _select_profile(self, i: int) -> str:
        if self.task is not None and self.task.type in ("bump", "baseline", "cal"):
            return "Finish the running task first"
        if i == self.active:
            return ""
        self.active = i
        self._avg.clear()                            # another machine: fresh spectrum averages
        self._evt({"ev": "profile", "active": self.active, "name": self.pf[self.active]["m.name"]})
        self._autodiag_announce()                    # in case diag.setup is a profile setting
        return ""

    def _cmd_measure(self, c: _Cmd) -> None:
        b = self._busy_text()
        if b:
            c.fail(b)
            return
        if not any(self.enabled()[k] for k in STREAM_SENSORS):
            c.fail("No sensor enabled")
            return
        if self.mode == "single":                    # App::measureOnce(): already measuring
            c.ok()
            return
        _cancel(self._cap_h)
        self._abort_capture()                        # a fresh, user-timed capture
        c.ok()
        self._set_mode("single")
        # Firmware 1.4.0: "Measure once" honours fft.avg - N captures back to back (a capture_done each), their
        # spectra combined per fft.avgmode from a fresh block; the earlier ones only feed the averages, the last
        # one is analysed and published (App::measureOnce / processCapture).  LIVE progress covers all N.
        st = {"n": int(_clamp(int(self.val("fft.avg") or 1), 1, 16)), "k": 0}
        self._single = st
        self._avg.clear()

        def captured(cap: _Capture) -> None:
            if self._single is not st:
                return
            st["k"] += 1
            if st["k"] < st["n"] and self.mode == "single" and self.up:
                self._run_capture(captured)
                return
            self._single = None
            self._idle_mode()

        self._run_capture(captured)

    def _cmd_monitor(self, c: _Cmd) -> None:
        if c.args:
            on = self._on_off(c.a0)
            if on is None:
                c.fail("usage: monitor on|off")
                return
            b = self._busy_text()
            if b:
                c.fail(b)
                return
            if self.mode == "single":                # App::setMonitoring(): applies after this measurement
                self.monitor_on = on
                if not on:                           # no recording to come back to: Automatic Diagnostic ends
                    self._autodiag_stop(stop_recording=False)
            else:
                if not on and self.mode == "monitor":
                    _cancel(self._cap_h)
                    self._abort_capture()
                self.monitor_on = on
                self._idle_mode()                    # entering idle stops Automatic Diagnostic too
        c.ok({"on": self.mode == "monitor"})

    # ------------------------------------------------------ Automatic Diagnostic ---
    # "autodiag [status]" | "autodiag start [auto|profile]" (the argument is stored in diag.setup) | "autodiag
    # stop"; every reply carries {"on", "setup"}, every change sends {"ev":"autodiag","on","setup"} (SPEC 1.4).
    def _cmd_autodiag(self, c: _Cmd) -> None:
        sub = c.a0 or "status"
        if sub == "status":
            c.ok(self._autodiag_info())
            return
        if sub == "start":
            setup = None
            if len(c.args) > 1:
                t = c.args[1].lower()
                if t not in AUTODIAG_SETUPS:
                    c.fail(f"unknown setup '{c.args[1]}' (auto|profile)")
                    return
                setup = AUTODIAG_SETUPS.index(t)
            busy = self._takeover_text()             # App::startAutoDiag(): from idle or record (monitor) only
            if busy:
                c.fail(busy)
                return
            if setup is not None:
                self._put("diag.setup", setup)
            if self.mode == "idle" and not self.autodiag_on and not any(self.enabled()[k] for k in STREAM_SENSORS):
                c.fail("No sensor enabled")          # it would have to start the recording
                self._autodiag_announce()            # (the setup is stored all the same)
                return
            self._autodiag_start()
            c.ok(self._autodiag_info())
            return
        if sub == "stop":
            self._autodiag_stop()
            c.ok(self._autodiag_info())
            return
        c.fail(AUTODIAG_USAGE)

    def _diag_setup(self) -> int:
        """diag.setup: 0 "auto" (no machine details), 1 "profile" (the active machine profile)."""
        return 1 if int(self.val("diag.setup") or 0) == 1 else 0

    def _autodiag_setup(self) -> str:
        return AUTODIAG_SETUPS[self._diag_setup()]

    def _autodiag_state(self) -> tuple:
        return self.autodiag_on, self._autodiag_setup()

    def _autodiag_info(self) -> dict:
        on, setup = self._autodiag_state()
        return {"on": on, "setup": setup}

    def _autodiag_announce(self) -> None:
        """The "autodiag" event, whenever on/off or the setup changed since the last one."""
        st = self._autodiag_state()
        if st != self._ad_sent:
            self._ad_sent = st
            self._evt({"ev": "autodiag", "on": st[0], "setup": st[1]})

    def _autodiag_start(self) -> None:
        """Start Automatic Diagnostic (the caller checked the mode): from idle it starts the recording too."""
        if not self.autodiag_on:
            self.autodiag_on = True
            self.cap.diag = None                     # findings come with its first analysis
            if self.mode == "idle":
                self._ad_started_rec = True
                self.monitor_on = True
                self._idle_mode()                    # -> monitor
        self._autodiag_announce()

    def _autodiag_stop(self, stop_recording: bool = True) -> None:
        """Stop Automatic Diagnostic (App autoDiagOff()): findings cleared, alarm level back to OK ("alarm_clear"
        if one was raised), the "autodiag" event, then the recording stopped if Automatic Diagnostic started it."""
        if not self.autodiag_on:
            self._autodiag_announce()
            return
        self.autodiag_on = False
        started, self._ad_started_rec = self._ad_started_rec, False
        self.cap.diag = None
        raised = self.alarm_active
        self._reset_alarm()
        if raised:
            self._evt({"ev": "alarm_clear"})
        self._autodiag_announce()
        if started and stop_recording:
            self.monitor_on = False                  # single / stream / a task: idle once it is over
            if self.mode == "monitor":
                _cancel(self._cap_h)
                self._cap_h = None
                self._abort_capture()
                self._idle_mode()

    def _reset_alarm(self) -> None:
        self.alarm_active = False
        self.alarm_acked = False
        self.alarm_level_sent = 0

    def _cmd_hold(self, c: _Cmd) -> None:
        if c.args:
            on = self._on_off(c.a0)
            if on is None:
                c.fail("usage: hold [on|off]")
                return
            self.hold = on
        else:
            self.hold = not self.hold
        c.ok({"hold": self.hold})

    def _sub_item(self, tok: str, acc: dict) -> bool:
        """One subscription item (Commands.cpp parseSubItem) -> acc; False if unknown."""
        t = tok.lower()
        if t in SUB_FLAGS:
            acc["items"].append(t)
            return True
        if t == "text":
            acc["items"].append("log")
            return True
        if t in ("all", "none", "default"):
            acc[t] = True
            return True
        kind, sep, rest = t.partition(":")
        if not sep:
            return False
        if kind == "spec":
            if rest == "all":
                acc["items"].extend("spec:" + s for s in SLOTS)
                return True
            i = self._slot(rest)
            if i < 0:
                return False
            acc["items"].append("spec:" + SLOTS[i])
            return True
        if kind == "wave":
            p = rest.split(":")
            if p[0] == "all":
                acc["items"].extend(WAVE_SUBS)
                return True
            src = self._sensor(p[0])
            if not src:
                return False
            if src in ("adxl", "imu"):
                if len(p) < 2 or p[1] == "":
                    acc["items"].extend(f"wave:{src}:{a}" for a in AXES)
                    return True
                a = self._axis(p[1])
                if not a:
                    return False
                acc["items"].append(f"wave:{src}:{a}")
                return True
            if len(p) > 1 and p[1] != "":
                return False
            acc["items"].append("wave:" + src)
            return True
        return False

    def _cmd_sub(self, c: _Cmd) -> None:
        acc: dict = {"items": [], "all": False, "none": False, "default": False}
        for tok in [t for t in re.split(r"[\s,]+", " ".join(c.args)) if t]:
            if not self._sub_item(tok, acc):
                c.fail(f"unknown item '{tok}'")
                return
        s = self.subs
        if c.word == "sub":
            if acc["none"]:
                s.clear()
            if acc["default"]:
                s.clear()
                s.update(SUBS_BIN_DEFAULT)
            if acc["all"]:
                s.update(x for x in SUB_ORDER if x != "log")
            s.update(acc["items"])
        else:
            if acc["all"] or acc["none"]:
                s.clear()
            if acc["default"]:
                s.difference_update(SUBS_BIN_DEFAULT)
            s.difference_update(acc["items"])
        c.ok({"subs": [x for x in SUB_ORDER if x in s]})

    def _cmd_spec(self, c: _Cmd) -> None:
        if not c.args:
            c.fail("usage: spec <slot>  (adxl_x..xmic_env or 0..10)")
            return
        idx = self._slot(c.a0)
        if idx < 0:
            c.fail("unknown slot")
            return
        sp = self.cap.spectra[idx] if self.cap else None
        if not sp:
            c.fail("no spectrum for " + SLOTS[idx])
            return
        c.ok({"slot": SLOTS[idx], "bins": len(sp["amp"]), "cid": self.cap.cid})     # the reply, then the chunks
        self._send_spectrum(self.cap, idx)

    def _cmd_wave(self, c: _Cmd) -> None:
        if not c.args:
            c.fail("usage: wave <adxl|imu|pdm|xmic> [axis] [points]")
            return
        src = self._sensor(c.a0)
        if not src:
            c.fail("unknown sensor")
            return
        ax = None
        nxt = 1
        if src in ("adxl", "imu"):
            ax = "z"                                 # the primary (radial) axis
            a1 = c.args[1] if len(c.args) > 1 else None
            # a single digit 0..2 is an axis, longer numbers are points (Commands.cpp)
            if a1 is not None and not (a1[:1].isdigit() and len(a1) > 1):
                ax = self._axis(a1)
                if not ax:
                    c.fail("unknown axis (x, y or z)")
                    return
                nxt = 2
        pts = WAVE_DEFAULT_POINTS
        if len(c.args) > nxt:
            n = _parse_u32(c.args[nxt], None)
            if n is None:
                c.fail("points must be a number (0 = full)")
                return
            pts = min(65535, n)
        if self.streaming is not None:
            c.fail("not available while streaming")
            return
        if not self._wave_source(self.cap, src, ax):
            c.fail("no waveform captured for this sensor")
            return
        c.ok({"src": src, "axis": ax, "points": pts, "deferred": False})
        self._send_waveform(self.cap, src, ax, pts)

    def _cmd_plot(self, c: _Cmd) -> None:
        c.fail("plot needs text mode (binary links use stream)")

    def _cmd_log(self, c: _Cmd) -> None:
        sub = (c.args[0] if c.args else "count").lower()
        total = len(self.log_records)
        if sub == "count":
            c.ok({"count": total, "capacity": LOG_CAPACITY})
            return
        if sub == "get":
            start = _parse_u32(c.args[1], 0) if len(c.args) > 1 else 0
            n = _parse_u32(c.args[2], 0) if len(c.args) > 2 else 0xFFFF
            if start is None or n is None:
                c.fail("usage: log get <from> <n>")
                return
            start, n = min(start, 0xFFFF), min(n, 0xFFFF)
            # "count" = records in that range that follow as TREND frames (0: none)
            count = 0 if start >= total or not n else min(n, total - start)
            c.ok({"from": start, "count": count, "total": total})
            for s in range(start, start + count, TREND_CHUNK):
                recs = self.log_records[s:min(start + count, s + TREND_CHUNK)]
                self._frame(mp.FT_TREND, mp.encode_trend(total, s, recs))
            return
        if sub == "clear":
            self.log_records = []
            c.ok({"deferred": False, "count": 0})
            return
        if sub == "now":
            self._log_now(self.cap, False)
            c.ok({"count": len(self.log_records), "capacity": LOG_CAPACITY})
            return
        c.fail("usage: log count | log get <from> <n> | log clear | log now")

    def _cmd_cancel(self, c: _Cmd) -> None:
        if self.task is not None and self.task.cancel:
            self.task.cancel()
        if self.streaming is not None:
            self._stop_stream()
        c.ok()

    def _cmd_ack(self, c: _Cmd) -> None:
        if self.alarm_active:
            self.alarm_active = False
            self.alarm_acked = True
            self._evt({"ev": "alarm_clear"})
        c.ok()

    def _cmd_time(self, c: _Cmd) -> None:
        if c.args:
            t = _parse_u32(c.a0, None)
            if t is None or t < 1500000000:
                c.fail("usage: time <unix seconds>")
                return
            self._time_base = t
            self._time_set_at = self._now()
            self.time_synced = True
        c.ok({"time": self.clock_unix() if self.time_synced else 0, "synced": self.time_synced})

    def _cmd_name(self, c: _Cmd) -> None:
        if c.args:
            r = self._parse_value(SCHEMA_BY_KEY["ble.name"], re.sub(r"^\S+\s*", "", c.text, count=1))
            self.g["ble.name"] = r.get("v", "")
        nm = self.g.get("ble.name") or SIM_NAME
        c.ok({"name": nm, "current": nm, "reboot": bool(c.args)})

    def _cmd_power(self, c: _Cmd) -> None:
        c.ok()
        word = c.word
        self._later(0.03, lambda: self._power_off(word))

    def _power_off(self, reason: str) -> None:
        """reboot / dfu / sleep: the device drops off the link; a reopened link finds it freshly booted."""
        self.stop()
        self._boot_pending = True
        if self.on_gone is not None:
            self.on_gone(reason)

    def _cmd_stats(self, c: _Cmd) -> None:
        # link statistics; the simulated link reports itself as a BLE link without losses
        c.ok({
            "usb": {"host": False, "pending": 0, "dropped": 0, "streamDropped": 0},
            "ble": {"ready": True, "connected": True, "subscribed": True, "mtu": 185, "chunk": 182, "pending": 0,
                    "dropped": 0, "streamDropped": 0},
        })

    # ------------------------------------------------------------------ hello ---
    def _hello(self) -> dict:
        en = self.enabled()
        bus = ["I2C 0x53", "I2C 0x53", "SPI"][self.val("adxl.bus")]
        return {
            "t": "hello", "proto": 1, "fw": FW_VERSION, "build": FW_BUILD, "name": self.val("ble.name") or SIM_NAME, "id": "SIM1",
            "board": "Nano 33 BLE Sense", "rev": 2, "link": "sim", "mtu": 185, "storage": True, "mode": self.mode,
            "time": self.clock_unix() if self.time_synced else 0,
            "sensors": {
                "adxl": {"present": True, "enabled": en["adxl"], "bus": bus},
                "imu": {"present": True, "enabled": en["imu"], "chip": "BMI270+BMM150"},
                "pdm": {"present": True, "enabled": en["pdm"]},
                "xmic": {"present": True, "enabled": en["xmic"], "plugged": True},
                "env": {"present": True, "enabled": en["env"], "chips": "HS3003+LPS22HB"},
                "batt": {"present": True},
            },
            "profiles": [p["m.name"] for p in self.pf], "active": self.active, "faults": list(FAULTS), "slots": list(SLOTS),
            "addr": SIM_ADDR, "uptime": self.uptime_s(), "settings": len(SCHEMA), "logCap": LOG_CAPACITY,
            "streamMax": STREAM_MAX, "autodiag": self._autodiag_info(),
        }

    # ---------------------------------------------------------------- capture ---
    def _schedule_capture(self, delay: float) -> None:
        _cancel(self._cap_h)
        self._cap_h = self.sched.call_later(delay, self._capture_due)

    def _capture_due(self) -> None:
        self._cap_h = None
        if not self.up or self.mode != "monitor":
            return
        if self.hold:
            self._schedule_capture(0.5)
            return
        self._run_capture(self._after_monitor_capture)

    def _after_monitor_capture(self, cap: _Capture) -> None:
        if self.mode != "monitor":
            return
        if self.monitor_on:
            self._schedule_capture(self.gap + float(self.val("mon.gap") or 0))
        else:
            self._idle_mode()                        # "monitor off" arrived while this capture was running

    def _run_capture(self, done: Callable[[_Capture], None] | None) -> None:
        if self.capturing:                           # one capture at a time
            self._later(0.06, lambda: self._run_capture(done))
            return
        self.capturing = True
        self.cap_start = self._now()
        self._evt({"ev": "capture_start", "cid": self.cid + 1})
        self._cap_done_h = self._later(self.dur, lambda: self._finish_capture(done))

    def _abort_capture(self) -> None:
        """Acquisition::abort(): a running capture ends without results."""
        self._cancel_later(self._cap_done_h)
        self._cap_done_h = None
        self.capturing = False

    def _finish_capture(self, done: Callable[[_Capture], None] | None) -> None:
        self._cap_done_h = None
        if not self.capturing:
            return
        setup = self._diag_setup() if self.autodiag_on else None
        st = self._single
        if self.mode == "single" and st is not None and st["k"] + 1 < st["n"]:
            # an earlier capture of an averaged Measure only feeds the spectrum averages (App::processCapture)
            self._store_spectra(self._capture(self.scn, setup=setup))
            self.capturing = False
            self._evt({"ev": "capture_done", "cid": self.cid, "ms": _iround((self._now() - self.cap_start) * 1000)})
            if done is not None:
                done(self.cap)
            return
        cap = self._capture(self.scn, diagnose=self.autodiag_on, setup=setup)
        self._store_spectra(cap)
        self.cap = cap
        self.capture_count += 1
        self._emit_results(cap)
        self.capturing = False
        self._evt({"ev": "capture_done", "cid": cap.cid, "ms": _iround((self._now() - self.cap_start) * 1000)})
        if self.autodiag_on:                         # alarms belong to Automatic Diagnostic
            self._alarm_logic(cap)
        if done is not None:
            done(cap)

    def _store_spectra(self, cap: _Capture) -> None:
        """SpectrumStore::store() for every slot of an analysis capture: fft.avg = N captures combined per
        fft.avgmode - Linear: power mean of N, then a new block; Peak hold: per-bin maximum of N, then a new
        block; Exponential: P = (1 - a) P + a P_new with a = 1 / min(k, N), never reset.  Only spectra with the
        same bins and spacing are combined.  ``cap.spectra`` then holds what the device stores and serves."""
        count = int(_clamp(int(self.val("fft.avg") or 1), 1, 16))
        mode = int(self.val("fft.avgmode") or 0)
        for slot, sp in enumerate(cap.spectra):
            if not sp:
                continue
            amp, df = sp["amp"], sp["df"]
            m = self._avg.get(slot)
            combine = (count > 1 and m is not None and m["n"] > 0 and len(m["amp"]) == len(amp)
                       and abs(m["df"] - df) <= 1e-4 * df)
            if combine and mode != 2 and m["n"] >= count:
                combine = False                      # block done
            if not combine:
                new, n = amp, 1
            elif mode == 1:
                new, n = np.maximum(m["amp"], amp), m["n"] + 1
            else:
                n = m["n"] + 1
                if mode == 2 and n > count:
                    n = count
                w = 1.0 / n
                new = np.sqrt((1.0 - w) * m["amp"] ** 2 + w * amp ** 2)
            self._avg[slot] = {"amp": new, "n": n, "df": df}
            cap.spectra[slot] = {"df": df, "amp": new, "averages": n}

    def _alarm_logic(self, cap: _Capture) -> None:
        if cap.diag is None:
            return
        level = cap.diag["level"]
        if not self.val("al.en"):
            return
        if level >= 2:
            if not self.alarm_active or level > self.alarm_level_sent:
                if not self.alarm_acked or level > self.alarm_level_sent:
                    top = cap.diag["findings"][0] if cap.diag["findings"] else None
                    self.alarm_active = True
                    self.alarm_acked = False
                    self.alarm_level_sent = level
                    self._evt({"ev": "alarm", "level": level, "fault": top["f"] if top else "none",
                               "text": f"{top['name']} {top['c']}%" if top else "Vibration above limit"})
                    if self.val("log.alarm"):
                        self._log_now(cap, True)
        elif self.alarm_active and not self.val("al.latch"):
            self.alarm_active = False
            self.alarm_acked = False
            self.alarm_level_sent = 0
            self._evt({"ev": "alarm_clear"})
        elif level < 2:
            self.alarm_acked = False

    # After each analysis, in the firmware's order (Comms::publishResults / pumpOne): DIAG (only while
    # Automatic Diagnostic runs), waveforms (their capture buffer is reused next), FEATURES (ADXL, IMU, PDM,
    # XMIC), spectra, then one LIVE.
    def _emit_results(self, cap: _Capture) -> None:
        if cap.diag is not None and self.autodiag_on and "diag" in self.subs:
            self._frame(mp.FT_DIAG, self._json_bytes(cap.diag))
        for s in WAVE_SUBS:
            if s in self.subs:
                p = s.split(":")
                self._send_waveform(cap, p[1], p[2] if len(p) > 2 else None, WAVE_DEFAULT_POINTS)
        if "features" in self.subs:
            for k in STREAM_SENSORS:
                if k in cap.features:
                    self._frame(mp.FT_FEATURES, self._json_bytes(cap.features[k]))
        for i, name in enumerate(SLOTS):
            if "spec:" + name in self.subs:
                self._send_spectrum(cap, i)
        if "live" in self.subs:
            self._send_live()

    def _send_spectrum(self, cap: _Capture, slot: int) -> bool:
        sp = cap.spectra[slot]
        if not sp:
            return False
        if sp.get("cdb") is None:
            sp["cdb"] = _amp_to_cdb(sp["amp"])
        source, axis, kind = SLOT_INFO[slot]
        for pl in mp.encode_spectrum_chunks(slot, source, axis, kind, cap.cid, sp["df"], cap.f1, int(sp.get("averages", 1)),
                                            sp["cdb"], max_bins=SPEC_CHUNK):
            self._frame(mp.FT_SPECTRUM, pl)
        return True

    def _wave_source(self, cap: _Capture, src: str, ax: str | None) -> dict | None:
        key = f"{src}:{ax or ''}"
        if key in cap.waves:
            return cap.waves[key]
        w = None
        if src in ("adxl", "imu") and src in cap.src and ax in cap.src[src]["axes"]:
            s = cap.src[src]
            i = AXES.index(ax)
            # calibrated acceleration as the firmware sends it: the vibration on top of gravity
            w = {"x": s["axes"][ax]["wave"] + GRAVITY[i], "fs": s["fs"], "scale": ADXL_SCALE if src == "adxl" else IMU_SCALE,
                 "source": STREAM_SENSORS.index(src), "axis": i}
        elif src in ("xmic", "pdm") and src in cap.src:
            s = cap.src[src]
            w = {"x": _audio_wave(cap.rng, s["sp"], s["fs"], s["n"], cap.scn), "fs": s["fs"], "scale": AUDIO_SCALE,
                 "source": STREAM_SENSORS.index(src), "axis": None}
        if w:
            cap.waves[key] = w
        return w

    def _send_waveform(self, cap: _Capture, src: str, ax: str | None, points: int) -> bool:
        """Like Comms.cpp startWave(): average ``decim`` samples so that at most ``points`` remain (0 = all),
        scale = largest |value| / 32000 (full int16 range)."""
        axes = [None] if src in ("xmic", "pdm") else ([ax] if ax else list(AXES))
        sent = False
        for a in axes:
            w = self._wave_source(cap, src, a)
            if not w:
                continue
            x = w["x"]
            n = len(x)
            decim = min(255, -(-n // points) if 0 < points < n else 1)
            total = min(n // decim, points if points > 0 else n, 65535)
            seg = x[:total * decim]
            peak = float(np.max(np.abs(seg))) if total else 0.0
            scale = peak / 32000.0 if peak > 0 else w["scale"]
            means = seg.reshape(total, decim).mean(axis=1) if total else np.zeros(0)
            samples = np.clip(np.floor(means / scale + 0.5), -32767, 32767).astype(np.int64).tolist()
            for pl in mp.encode_waveform_chunks(w["source"], w["axis"], decim, cap.cid, w["fs"] / decim, scale, samples,
                                                max_count=WAVE_CHUNK):
                self._frame(mp.FT_WAVEFORM, pl)
            sent = True
        return sent

    # -------------------------------------------------------------- the model ---
    def _capture(self, scn: dict, diagnose: bool = False, setup: int | None = None) -> _Capture:
        """Synthesise one capture of every enabled sensor from the scenario and analyse it like the firmware:
        the measurement features always, the diagnosis (``cap.diag``: findings, health, anomaly, alarm level)
        only with ``diagnose``.  ``setup`` is the Automatic Diagnostic setup the capture is analysed with (None:
        it does not run): 0 "auto" assumes nothing about the machine - analysis and diagnosis without bearing /
        gear teeth / blades / poles (those rules are ``na``), the speed estimated (App::runAnalysis(),
        applyAutoDiagSetup()); 1 "profile" uses the active machine profile as entered, as does manual analysis."""
        rng = self.rng
        v = self.val
        en = self.enabled()
        generic = setup == 0
        rpm = float(v("m.rpm")) * (1 + 0.0015 * _clamp(rng.standard_normal(), -2, 2))
        f1 = rpm / 60
        c = _Kin(f1=f1, L2=2.0 * v("m.line"), bpfo=BRG["bpfo"] * f1, bpfi=BRG["bpfi"] * f1, bsf2=BRG["bsf2"] * f1,
                 ftf=BRG["ftf"] * f1, gmf=13 * f1, bpf=5 * f1)
        self.cid += 1
        cap = _Capture(scn, rng, c, rpm, self.cid)
        brg = None if generic else self.bearing_cfg()
        edges = self.band_edges()
        iso_opt = v("m.iso")
        axial = AXES[v("m.axial")] if 0 <= v("m.axial") < 3 else None
        manual = v("m.speed") == 1 and not generic
        speed = {"hz": _jsround(f1, 2), "rpm": _jsround(rpm, 1), "conf": 1 if manual else _jsround(0.93 + 0.04 * rng.random(), 2),
                 "src": "manual" if manual else "auto"}
        tilt = {"pitch": _jsround(1.2 + 0.05 * rng.standard_normal(), 2), "roll": _jsround(-0.4 + 0.05 * rng.standard_normal(), 2)}
        m = cap.m

        # --- accelerometers (ADXL345 + onboard IMU share the model; the IMU is noisier and a bit weaker)
        def vib(src: str, o: dict, slots: list[int], with_env: bool) -> None:
            sub = {"fs": o["fs"], "n": o["n"], "o": o, "axes": {}}
            axes_f = {}
            overall = 0.0
            for i, ax in enumerate(AXES):
                sp = _vib_spectrum(rng, scn, c, ax, o)
                wave = _vib_wave(rng, sp, o["fs"], o["n"], scn, c, ax, o["lineScale"])
                r = _axis_features(sp, wave, o, c)
                r["f"]["dc"] = _jsround(GRAVITY[i], 4)
                sub["axes"][ax] = {"sp": sp, "wave": wave}
                cap.spectra[slots[i]] = {"df": sp["df"], "amp": sp["amp"]}
                axes_f[ax] = r["f"]
                overall = max(overall, r["velRms"])
                if src == "adxl":
                    m.ord[ax] = [x or 0 for x in r["f"]["orders"]]
                    m.vel[ax] = r["velRms"]
                    m.hf[ax] = r["f"]["hfRms"] or 0.0
                    cap.st[ax] = r["st"]
            cap.src[src] = sub
            feat = {
                "t": "features", "src": src, "cid": cap.cid, "fs": o["fs"], "n": o["n"], "df": _jsround(o["fs"] / o["n"], 4),
                "fmax": _jsround(0.45 * o["fs"], 0), "primary": "z", "axial": axial, "zone": ZONES[_iso_zone(overall, iso_opt)],
                "overall": _num(overall, 3), "speed": speed, "tilt": tilt, "clipped": False, "overrun": False, "axes": axes_f,
                # six-band method: edges (sorted) in orders of 1X, top of band 6 (vib.hi within the usable band),
                # the 1X the bands use
                "bands": {"edges": [_jsround(e, 2) for e in edges],
                          "hiHz": _num(min(o["hi"], ((o["n"] >> 1) - 1) * o["fs"] / o["n"]), 1),
                          "f1": _num(c.f1, 3) if math.isfinite(c.f1) and c.f1 > 0 else None, "unit": "mm/s"},
            }
            sub["overall"] = overall
            if with_env:
                env = _env_spectrum(rng, scn, c, o)
                cap.spectra[3] = {"df": env["df"], "amp": env["amp"]}
                feat["env"] = _env_block(env, [v("enva.lo"), min(v("enva.hi"), 0.475 * o["fs"])], o["fs"] / 2,
                                         scn["kurt"] * (1 + 0.04 * rng.standard_normal()), brg, c)
                cap.env_f = feat["env"]
            cap.features[src] = feat

        if en["adxl"]:
            fs = min(v("adxl.odr"), 3200 if v("adxl.bus") == 2 else 1600)
            vib("adxl", {"fs": fs, "n": v("adxl.n"), "floor": 0.00012, "lineScale": 1, "lo": v("vib.lo"),
                         "hi": min(v("vib.hi"), 0.45 * fs), "hf": v("vib.hf"), "edges": edges}, [0, 1, 2], True)
        if en["imu"]:
            fs = IMU_ODR[v("imu.odr")]
            vib("imu", {"fs": fs, "n": v("imu.n"), "floor": 0.0004, "lineScale": 0.8, "lo": v("vib.lo"),
                        "hi": min(v("vib.hi"), 0.45 * fs), "hf": v("vib.hf"), "edges": edges}, [4, 5, 6], False)
        if cap.env_f is None:
            cap.env_f = {"defects": {}, "kurt": None, "innerSb": None}
        if not en["adxl"]:
            cap.st["z"] = {"kurt": 3}
            m.ord = {ax: [0] * len(ORDERS) for ax in AXES}
            m.vel = {ax: 0.0 for ax in AXES}
            m.hf = {ax: 0.0 for ax in AXES}
        m.harm = cap.features["adxl"]["axes"]["z"]["harm"] if en["adxl"] else 0
        m.line2x = (cap.features["adxl"]["axes"]["z"]["line2x"] or 0) if en["adxl"] else 0
        zsp = cap.spectra[2]
        if zsp:
            vz = _velocity_of(zsp["amp"], zsp["df"])
            m.bpf = _peak_near(vz, zsp["df"], c.bpf, 2)[0]
            m.gmf = _peak_near(vz, zsp["df"], c.gmf, 2)[0]

        # --- microphones
        def mic(src: str, slot: int, env_slot: int, fs: float, n: int, base: float, tone_scale: float, cal: float) -> dict:
            o = {"fs": fs, "n": n, "fftN": min(v("audio.fft"), n), "base": base, "toneScale": tone_scale}
            sp = _aco_spectrum(rng, scn, c, o)
            env = _aco_env_spectrum(rng, scn, c, {"fs": fs, "n": n, "toneScale": tone_scale})
            cap.spectra[slot] = {"df": sp["df"], "amp": sp["amp"]}
            cap.spectra[env_slot] = {"df": env["df"], "amp": env["amp"]}
            cap.src[src] = {"fs": fs, "n": n, "sp": sp}
            r = _acoustic_features(src, sp, o, cap, cal)
            r["feat"]["env"] = _env_block(env, [v("envm.lo"), min(v("envm.hi"), 0.475 * fs)], fs / 8, scn["mic_kurt"], brg, c)
            cap.features[src] = r["feat"]
            return r

        xr = mic("xmic", 9, 10, v("xmic.rate"), v("xmic.n"), 0.0050, 1.0, float(v("cal.xmic.db"))) if en["xmic"] else None
        pr = mic("pdm", 7, 8, v("pdm.rate"), v("pdm.n"), 0.0043, 0.85, float(v("cal.pdm.db"))) if en["pdm"] else None
        lead = xr or pr
        cap.hf_ratio = lead["feat"]["hfRatio"] if lead else None
        cap.hum_db = lead["feat"]["hum"] if lead else None
        bands = scn["aco"]["bands"]
        cap.cav_db = _db20(bands[0][2] * scn["aco"]["mult"]) if bands else 0.0
        if xr:
            sp = cap.spectra[9]
            cap.gmf_db = _bin_snr_db(sp["amp"], _peak_near(sp["amp"], sp["df"], c.gmf, 2)[1])

        # --- ISO zone (a measurement reference, also in manual analysis)
        vib_src = "adxl" if en["adxl"] else "imu" if en["imu"] else None
        overall = cap.src[vib_src]["overall"] if vib_src else 0.0
        zone = _iso_zone(overall, iso_opt)
        cap.zone = zone
        findings: list[dict] = []
        # --- Automatic Diagnostic only: baseline anomaly, findings, health, alarm level
        if diagnose:
            cfg = {"auto": generic, "orders": brg, "teeth": 0 if generic else v("m.teeth"),
                   "blades": 0 if generic else v("m.blades"), "poles": 0 if generic else v("m.poles"),
                   "anomw": float(v("m.anomw")), "min_conf": v("diag.minconf")}
            cap.anomaly = (max(0.2, 0.5 + 7 * abs(scn["sev"] - self.base_sev) + 0.3 * rng.standard_normal())
                           if self.baseline_valid else None)
            findings = _build_findings(cap, cfg) if en["adxl"] else []
            max_s = max((f["s"] for f in findings), default=0)
            level = max(max_s, 1 if zone == 2 else 2 if zone == 3 else 0) if vib_src else max_s
            health = scn["health"] + 1.5 * rng.standard_normal()
            if cap.anomaly is not None and cap.anomaly > cfg["anomw"]:
                health -= 4
            cap.diag = {
                "t": "diag", "cid": cap.cid, "ms": int((self._now() - self._boot) * 1000), "health": int(_clamp(_iround(health), 1, 100)),
                "level": level, "levelName": SEVERITIES[level], "anomaly": _num(cap.anomaly, 2),
                "sensors": [k for k in STREAM_SENSORS if en[k]],
                "iso": ({"zone": ZONES[zone], "vel": _num(overall, 2), "class": ISO_OPTIONS[iso_opt] if iso_opt < len(ISO_OPTIONS) else "",
                         "src": vib_src} if vib_src else None),
                "speed": ({"rpm": speed["rpm"], "conf": speed["conf"], "src": speed["src"], "hz": speed["hz"]}
                          if vib_src else None),
                "findings": findings,
                "na": [k for k in ("gear_mesh", "rotor_bar", "blade_pass", "bearing_outer", "bearing_inner", "bearing_ball")
                       if not any(f["f"] == k for f in findings)
                       and (not cfg["teeth"] if k == "gear_mesh" else not cfg["poles"] if k == "rotor_bar"
                            else not cfg["blades"] if k == "blade_pass" else not cfg["orders"])],
            }
        z = cap.features["adxl"]["axes"]["z"] if en["adxl"] else None
        top = findings[0] if findings else None
        nan = math.nan

        def zf(key: str) -> float:
            return nan if z is None or z[key] is None else float(z[key])

        cap.live = {
            "velRms": overall if vib_src else nan, "accRms": zf("accRms"), "accPeak": zf("accPeak"), "crest": zf("crest"),
            "kurtosis": zf("kurt"),
            "amp1x": nan if z is None or z["orders"][1] is None else float(z["orders"][1]),
            "amp2x": nan if z is None or z["orders"][3] is None else float(z["orders"][3]),
            "hfRms": zf("hfRms"), "xmicDbA": float(xr["dba"]) if xr and xr["dba"] is not None else nan,
            "pdmDbA": float(pr["dba"]) if pr and pr["dba"] is not None else nan, "rpm": rpm, "speedConf": float(speed["conf"]),
            "isoZone": zone if en["adxl"] else 255, "topFault": FAULTS.index(top["f"]) if top else 0, "topConf": top["c"] if top else 0,
            "health": cap.diag["health"] if cap.diag else 0, "alarmLevel": cap.diag["level"] if cap.diag else 0, "tilt": tilt,
            "anomaly": nan if cap.anomaly is None else cap.anomaly,
        }
        return cap

    def _live_object(self) -> dict:
        cap = self.cap
        L = cap.live
        g = self.rng.standard_normal

        def jit(x: float, p: float) -> float:
            return math.nan if x is None or not math.isfinite(x) else x * (1 + p * g())

        t = self.uptime_s()
        en = self.enabled()

        def mask(e: dict) -> int:
            return (1 if e["adxl"] else 0) | (2 if e["imu"] else 0) | (4 if e["pdm"] else 0) | (8 if e["xmic"] else 0) \
                | (16 if e["env"] else 0) | 32

        batt_v = 4.02 - 0.00003 * t + 0.004 * g()
        # the diagnosis part of LIVE exists only while Automatic Diagnostic runs (and has analysed a capture):
        # otherwise alarm level, health, top fault / confidence 0, anomaly NaN, alarm not latched
        dg = self.autodiag_on and cap.diag is not None
        flags = {
            "capturing": bool(self.capturing or (self.task is not None and self.task.type == "baseline")), "hold": self.hold,
            "alarmLatched": self.alarm_active and self.autodiag_on, "baseline": self.baseline_valid, "usbPower": False,
            "xmicPlugged": en["xmic"], "timeSynced": self.time_synced, "streaming": self.streaming is not None,
        }
        progress = 0.0
        if self.capturing:
            progress = _clamp((self._now() - self.cap_start) / self.dur, 0.0, 1.0) if self.dur > 0 else 1.0
        if self._single is not None and self._single["n"] > 1:          # an averaged "measure": all N captures
            progress = (self._single["k"] + progress) / self._single["n"]
        if self.task is not None and self.task.progress:
            progress = float(self.task.progress())
        return {
            "version": 1, "mode": MODES.index(self.mode), "flags": flags,
            "alarmLevel": cap.diag["level"] if dg else 0,
            "uptimeS": t, "captureCount": self.capture_count,
            "velRms": jit(L["velRms"], 0.012), "accRms": jit(L["accRms"], 0.012), "accPeak": jit(L["accPeak"], 0.02),
            "crest": jit(L["crest"], 0.01), "kurtosis": jit(L["kurtosis"], 0.01), "rpm": L["rpm"] * (1 + 0.0004 * g()),
            "speedConf": L["speedConf"], "amp1x": jit(L["amp1x"], 0.015), "amp2x": jit(L["amp2x"], 0.02), "hfRms": jit(L["hfRms"], 0.02),
            "xmicDbA": L["xmicDbA"] + 0.2 * g(), "pdmDbA": L["pdmDbA"] + 0.2 * g(),
            "tempC": 27.4 + 0.0004 * t + 0.03 * g(), "humidity": 41.5 + 0.1 * g(), "pressureHpa": 1008.7 + 0.05 * g(),
            "battV": batt_v, "battPct": int(_clamp(_iround((batt_v - 3.3) / 0.85 * 100), 0, 100)),
            "isoZone": L["isoZone"], "topFault": L["topFault"] if dg else 0, "topConf": L["topConf"] if dg else 0,
            "health": L["health"] if dg else 0,
            "sensorsPresent": mask({"adxl": 1, "imu": 1, "pdm": 1, "xmic": 1, "env": 1}), "sensorsEnabled": mask(en),
            "activeProfile": self.active, "anomaly": L["anomaly"] if dg else math.nan, "progress": progress,
            "tiltPitch": L["tilt"]["pitch"] + 0.02 * g(), "tiltRoll": L["tilt"]["roll"] + 0.02 * g(),
        }

    def _send_live(self) -> None:
        self._frame(mp.FT_LIVE, mp.encode_live(self._live_object()))

    # ------------------------------------------------------------------ trend ---
    @staticmethod
    def _trend_record(r: dict) -> dict:
        """A LogRecord for mmproto.encode_trend: NaN -> n/a, integer fields as ints, values in range."""
        out = dict(r)
        for k in ("velRms", "accRms", "accPeak", "kurtosis", "crest", "amp1x", "amp2x", "micDbA", "tempC", "anomaly"):
            x = out.get(k)
            out[k] = None if x is None or not math.isfinite(float(x)) else float(x)
        rpm = out.get("rpm")
        out["rpm"] = 0 if rpm is None or not math.isfinite(float(rpm)) else int(_clamp(_iround(float(rpm)), 0, 65534))
        h = out.get("health")
        out["health"] = None if h is None or not math.isfinite(float(h)) else int(_clamp(_iround(float(h)), 0, 100))
        if out["anomaly"] is not None:
            out["anomaly"] = _clamp(out["anomaly"], 0.0, 25.4)
        if out["tempC"] is not None:
            out["tempC"] = _clamp(out["tempC"], -327.0, 327.0)
        for k in ("level", "topFault", "topConf", "profile", "point"):
            out[k] = int(out.get(k) or 0)
        out["time"] = int(out["time"])
        return out

    def _record_from(self, cap: _Capture, t: int, sev: float | None, extra: dict) -> dict:
        """A trend record of ``cap``; made in manual analysis (no diagnosis) it carries the measurements with
        level 0, topFault 0, topConf 0, health n/a and anomaly n/a."""
        L = cap.live
        d = cap.diag if self.autodiag_on else None
        r = {
            "time": t, "timeValid": True, "profile": self.active, "point": self.val("m.point"), "baseline": self.baseline_valid,
            "alarm": bool(d and d["level"] >= 3), "manual": False, "level": d["level"] if d else 0, "velRms": L["velRms"],
            "accRms": L["accRms"], "accPeak": L["accPeak"], "kurtosis": L["kurtosis"], "crest": L["crest"], "rpm": L["rpm"],
            "amp1x": L["amp1x"], "amp2x": L["amp2x"], "topFault": L["topFault"] if d else 0, "topConf": L["topConf"] if d else 0,
            "micDbA": L["xmicDbA"], "tempC": 27.4, "health": d["health"] if d else None,
            "anomaly": None if sev is None or not d else 0.5 + 7 * sev, "micExternal": True,
        }
        r.update(extra)
        return self._trend_record(r)

    def _make_trend(self) -> list[dict]:
        """7 days of 10-minute records; faulty scenarios start healthy and degrade slowly (accelerating).  The
        history was recorded with Automatic Diagnostic (machine details), so it carries health and faults."""
        keep = (self.rng, self.cid, self.baseline_valid)
        self.rng = np.random.default_rng(self.seed ^ 0x51ED)
        self.baseline_valid = False
        try:
            healthy = self._capture(SCENARIO_LIST[0], diagnose=True, setup=1)
            faulty = self._capture(self.scn, diagnose=True, setup=1)
        finally:
            self.rng, self.cid, self.baseline_valid = keep
        n = TREND_DAYS * 24 * 3600 // TREND_STEP_S
        now = math.floor(self._wall_now() / TREND_STEP_S) * TREND_STEP_S
        H, F = healthy.live, faulty.live
        r = np.random.default_rng(self.seed ^ 0x7123)
        i = np.arange(n)
        x = i / (n - 1)
        scn = self.scn
        s = 0.08 + 0.92 * x ** 2.6 if scn["sev"] else np.zeros(n)
        t = now - (n - 1 - i) * TREND_STEP_S
        day = 1 + 0.05 * np.sin(TWO_PI * (t % 86400) / 86400)

        def lerp(a: float, b: float) -> np.ndarray:
            return a + (b - a) * s

        def mix(a: float, b: float, p: float = 0.03) -> np.ndarray:
            return lerp(a, b) * day * (1 + p * r.standard_normal(n))

        lv = scn["level"]
        level = np.where(s < 0.4, 0, np.where(s < 0.65, 1, np.where(s < 0.85, min(2, lv), lv)))
        cols = {
            "velRms": mix(H["velRms"], F["velRms"]), "accRms": mix(H["accRms"], F["accRms"]),
            "accPeak": mix(H["accPeak"], F["accPeak"], 0.05),
            "kurtosis": lerp(H["kurtosis"], F["kurtosis"]) * (1 + 0.03 * r.standard_normal(n)),
            "crest": lerp(H["crest"], F["crest"]) * (1 + 0.03 * r.standard_normal(n)),
            "rpm": 1480 * (1 + 0.002 * r.standard_normal(n)),
            "amp1x": mix(H["amp1x"], F["amp1x"]), "amp2x": mix(H["amp2x"], F["amp2x"]),
            "topFault": np.where(s > 0.4, F["topFault"], 0), "topConf": np.where(s > 0.4, np.floor(100 * s * 0.85 + 0.5), 0),
            "micDbA": lerp(H["xmicDbA"], F["xmicDbA"]) + 0.4 * r.standard_normal(n),
            "tempC": 23.5 + 3.5 * np.sin(TWO_PI * ((t - 36000) % 86400) / 86400) + 4 * s * x + 0.1 * r.standard_normal(n),
            "health": np.floor(lerp(94, scn["health"]) + 1.2 * r.standard_normal(n) + 0.5),
            "anomaly": 0.4 + 6 * s + 0.2 * r.standard_normal(n),
        }
        lists = {k: v.tolist() for k, v in cols.items()}
        level_l, t_l = level.tolist(), t.tolist()
        out = []
        for k in range(n):
            rec = {"time": t_l[k], "timeValid": True, "profile": 0, "point": 0, "baseline": False, "alarm": level_l[k] >= 3,
                   "manual": False, "micExternal": True, "level": level_l[k]}
            for key, col in lists.items():
                rec[key] = col[k]
            out.append(self._trend_record(rec))
        return out

    def _log_now(self, cap: _Capture | None, alarm: bool) -> None:
        rec = self._record_from(cap or self.cap, self.clock_unix(), self.scn["sev"], {"manual": not alarm, "alarm": bool(alarm)})
        self.log_records.append(rec)
        if len(self.log_records) > LOG_CAPACITY:
            del self.log_records[0]

    # ------------------------------------------------------------- raw stream ---
    # "stream <src>[ <src> ...] [csv]" with items separated by spaces or commas, "all" = every sensor
    # (all four are present in the demo), duplicates ignored, the sensors always in protocol order.  The
    # reply describes the first sensor at the top level (what hosts before firmware 1.3.0 read) and every
    # sensor in "sensors".  Captures and analyses pause while the stream runs (mode "stream").
    def _cmd_stream(self, c: _Cmd) -> None:
        if not c.args or c.a0 in ("off", "stop"):
            if c.args:
                self._stop_stream()
            st = self.streaming
            o: dict[str, Any] = {"on": st is not None}
            if st is not None:
                o["sensor"] = st.sources[0].name
            o["sensors"] = [s.name for s in st.sources] if st is not None else []
            c.ok(o)
            return
        want: set[str] = set()
        csv = False
        for tok in ",".join(c.args).split(","):
            t = tok.strip().lower()
            if not t:
                continue
            if t == "csv":
                csv = True
                continue
            if t == "all":
                want.update(STREAM_SENSORS)
                continue
            s = self._sensor(t)
            if not s:
                c.fail(STREAM_USAGE)
                return
            want.add(s)
        names = [n for n in STREAM_SENSORS if n in want]
        if not names:
            c.fail(STREAM_USAGE)
            return
        if csv and len(names) > 1:
            c.fail("csv streams one sensor")
            return
        en = self.enabled()
        for n in names:
            if not en[n]:
                c.fail(n + " is disabled")
                return
        if self.task is not None:
            c.fail("Busy: " + self.mode)
            return
        if self.mode == "single":                    # App::startStream(): only from idle / monitor / stream
            c.fail("Busy: single")
            return
        # App::startStream(): the running capture is aborted, the analysis pauses
        _cancel(self._cap_h)
        self._cap_h = None
        self._abort_capture()
        now = self._now()
        if self.streaming is not None:               # restart cleanly: the old stream's last samples first
            self._stream_emit(self.streaming, now)
        _cancel(self._stream_h)
        self._stream_h = None
        phases = _Phases(self.rng)
        sources = [self._stream_source(n, len(names), phases) for n in names]
        self.streaming = _Stream(sources, now, csv)
        self._set_mode("stream")
        # fs = rate on this link, fsIn = sensor rate, decim = averaging (the firmware averages on BLE above
        # ~6 kB/s; the simulated link takes the full rate); "csv" only exists in text mode

        def info(s: _StreamSource) -> dict:
            return {"sensor": s.name, "fs": _jsround(s.fs, 2), "fsIn": _jsround(s.fs, 2), "decim": 1, "channels": s.ch}

        reply = info(sources[0])
        reply["csv"] = False
        reply["sensors"] = [info(s) for s in sources]
        c.ok(reply)
        self._stream_h = self.sched.call_later(STREAM_TICK_S, self._stream_tick)

    def _stream_rate(self, name: str) -> float:
        v = self.val
        if name == "adxl":
            return float(min(v("adxl.odr"), 3200 if v("adxl.bus") == 2 else 1600))
        if name == "imu":
            return float(IMU_ODR[v("imu.odr")])
        return float(v("pdm.rate") if name == "pdm" else v("xmic.rate"))

    def _stream_synth(self, name: str, phases: _Phases):
        fs = self._stream_rate(name)
        c = self.cap.c
        if name == "adxl":
            return _VibSynth(fs, self.scn, c, 1.0, 0.00012, int(self.val("adxl.n")), phases, self.rng)
        if name == "imu":
            return _VibSynth(fs, self.scn, c, 0.8, 0.0004, int(self.val("imu.n")), phases, self.rng)
        if name == "pdm":
            return _MicSynth(fs, self.scn, c, 0.0043, 0.85, phases, self.rng)
        return _MicSynth(fs, self.scn, c, 0.0050, 1.0, phases, self.rng)

    def _stream_source(self, name: str, k: int, phases: _Phases) -> _StreamSource:
        ch = 3 if name in ("adxl", "imu") else 1
        fpc = max(1, STREAM_STAGE // k // ch)
        if name == "adxl":
            scale = true_scale = ADXL_SCALE
        elif name == "imu":
            scale = true_scale = (2 << int(self.val("imu.range"))) / 32768.0       # g per LSB of the set range
        else:
            # int16 full scale = the calibration level: counts follow the sensor's true sensitivity, the
            # header's Pa per count follows the cal.* setting (as a calibrated device reports it)
            true_scale = P_REF * 10 ** (_CAL_TRUE[name] / 20) / 32768.0
            scale = P_REF * 10 ** (float(self.val("cal." + name + ".db")) / 20) / 32768.0
        return _StreamSource(name, self._stream_rate(name), ch, fpc, scale, true_scale, self._stream_synth(name, phases))

    def _stop_stream(self) -> None:
        _cancel(self._stream_h)
        self._stream_h = None
        st = self.streaming
        if st is None:
            return
        self._stream_emit(st, self._now())           # Comms linkStopStream(): the last partial chunk
        self.streaming = None
        self._idle_mode()

    def _stream_tick(self) -> None:
        self._stream_h = None
        st = self.streaming
        if st is None or not self.up:
            return
        now = self._now()
        try:
            self._stream_emit(st, now)
        finally:
            if self.up and self.streaming is st:
                st.ticks += 1
                when = st.t0 + st.ticks * STREAM_TICK_S
                if when < now - 1.0:                 # the loop stalled (sleep, debugger): resynchronise
                    st.ticks = int((now - st.t0) / STREAM_TICK_S) + 1
                    when = st.t0 + st.ticks * STREAM_TICK_S
                self._stream_h = self.sched.call_later(max(0.0, when - now), self._stream_tick)

    def _stream_emit(self, st: _Stream, now: float) -> None:
        """Synthesise every sample due by ``now`` (exact long-run rates) and send them as RAW chunks of at
        most ``fpc`` frames, one ``seq`` per sensor."""
        elapsed = now - st.t0
        for s in st.sources:
            due = int(math.floor(elapsed * s.fs + 1e-6)) - s.produced
            if due <= 0:
                continue
            if due > s.backlog:                      # far behind: drop like a slow link (gap in RawHeader.seq)
                skip = due - s.backlog
                s.produced += skip
                s.seq += max(1, -(-skip // s.fpc))
                due = s.backlog
            if not self.bin:                         # text mode: the chunks are lost (a gap in seq)
                s.produced += due
                s.seq += -(-due // s.fpc)
                continue
            x = s.synth.render(self.rng, s.produced, due)
            counts = np.rint(x * s.inv_scale)
            np.clip(counts, -32768, 32767, out=counts)
            flat = counts.astype(np.int16).ravel()
            step = s.fpc * s.ch
            for j in range(0, len(flat), step):
                self._frame(mp.FT_RAW, mp.encode_raw(s.sid, s.ch, s.seq & 0xFFFFFFFF, s.fs, s.scale, flat[j:j + step].tolist()))
                s.seq += 1
            s.produced += due

    # ------------------------------------------------------------------ tasks ---
    def _start_task(self, type_: str, mode: str) -> _Task:
        _cancel(self._cap_h)
        self._cap_h = None
        self._abort_capture()                        # App::takeOver() aborts the running capture
        self.task = _Task(type_)
        self._set_mode(mode)
        return self.task

    def _end_task(self) -> None:
        self.task = None
        self._idle_mode()

    def _baseline_reply(self, c: _Cmd) -> None:
        c.ok({"valid": self.baseline_valid, "count": self.baseline_count, "target": self.baseline_target,
              "learning": self.mode == "baseline"})

    def _cmd_baseline(self, c: _Cmd) -> None:
        sub = (c.args[0] if c.args else "status").lower()
        if sub == "clear":
            self.baseline_valid = False
            self.baseline_count = 0
            self._baseline_reply(c)
            return
        if sub == "status":
            self._baseline_reply(c)
            return
        if sub != "learn":
            c.fail("usage: baseline learn [n] | baseline clear | baseline status")
            return
        target = 10
        if len(c.args) > 1:
            n = _parse_u32(c.args[1], None)
            if n is None or not 3 <= n <= 60:
                c.fail("captures must be 3..60")
                return
            target = n
        busy = self._takeover_text()
        if busy:
            c.fail(busy)
            return
        task = self._start_task("baseline", "baseline")
        st = {"count": 0, "cancelled": False}
        self.baseline_count = 0
        self.baseline_target = target

        def evt(done: bool, extra: dict | None = None) -> None:
            self._evt({"ev": "baseline", "count": st["count"], "target": target, "done": done, "valid": self.baseline_valid,
                       **(extra or {})})

        def cancel() -> None:
            st["cancelled"] = True
            self._abort_capture()
            self._end_task()
            evt(False, {"cancelled": True})

        task.progress = lambda: st["count"] / target
        task.cancel = cancel
        self._baseline_reply(c)
        evt(False)

        def captured(cap: _Capture) -> None:
            if st["cancelled"]:
                return
            st["count"] += 1
            self.baseline_count = st["count"]
            done = st["count"] >= target
            if done:
                self.baseline_valid = True
                self.base_sev = self.scn["sev"]
                self._end_task()
            evt(done)
            if not done:
                self._later(0.2, step)

        def step() -> None:
            if not st["cancelled"] and self.up:
                self._run_capture(captured)

        self._later(0.1, step)

    def _cmd_bump(self, c: _Cmd) -> None:
        target = 5
        if c.args:
            n = _parse_u32(c.args[0], None)
            if n is None or not 1 <= n <= 20:
                c.fail("hits must be 1..20")
                return
            target = n
        busy = self._takeover_text()
        if busy:
            c.fail(busy)
            return
        task = self._start_task("bump", "bump")
        st = {"hits": 0, "cancelled": False}

        def evt(freqs: list, done: bool, extra: dict | None = None) -> None:
            self._evt({"ev": "bump", "hits": st["hits"], "target": target, "freqs": freqs, "done": done, **(extra or {})})

        def cancel() -> None:
            st["cancelled"] = True
            self._end_task()
            evt([], False, {"cancelled": True})

        task.progress = lambda: st["hits"] / target
        task.cancel = cancel
        c.ok({"target": target})
        evt([], False)

        def step() -> None:
            if st["cancelled"]:
                return
            st["hits"] += 1
            done = st["hits"] >= target
            freqs = [_jsround(f * (1 + 0.004 * self.rng.standard_normal()), 1) for f in self.scn["bump"]] if done else []
            if done:
                self._end_task()
            evt(freqs, done)
            if not done:
                self._later(1.1, step)

        self._later(1.2, step)

    def _cmd_selftest(self, c: _Cmd) -> None:
        busy = self._takeover_text()
        if busy:
            c.fail(busy)
            return
        en = self.enabled()
        batt_v = 4.02 - 0.00003 * self.uptime_s()
        drv = SCHEMA_BY_KEY["disp.driver"]["options"][self.val("disp.driver")]
        # the items of App.cpp ST_NAMES, in the same order
        items = [
            ("Display", "pass", drv + " on SPI" if drv.startswith("TFT") else drv + " at 0x3C"),
            ("ADXL345", "pass" if en["adxl"] else "skip",
             ["I2C 0x53, ST ok", "I2C 0x53, ST ok", "SPI 0xE5, ST ok"][self.val("adxl.bus")] if en["adxl"] else "disabled"),
            ("IMU", "pass" if en["imu"] else "skip",
             f"BMI270+BMM150, tilt {_fmt(self.cap.live['tilt']['pitch'])} deg" if en["imu"] else "disabled"),
            ("Environment", "pass", "HS3003+LPS22HB"),
            ("PDM mic", "pass" if en["pdm"] else "skip", "signal -52 dBFS" if en["pdm"] else "disabled"),
            ("External mic", "pass" if en["xmic"] else "skip", "connected, AO 1.62 V" if en["xmic"] else "disabled"),
            ("Battery", "warn" if batt_v < 3.5 else "pass", _fmt(batt_v, 2) + " V"),
            ("Encoder", "skip", "not touched"),
            ("BLE", "pass", "advertising " + (self.val("ble.name") or SIM_NAME)),
            ("Flash", "pass", f"settings CRC ok, log {len(self.log_records)} records"),
        ]
        task = self._start_task("selftest", "selftest")
        st = {"i": 0, "cancelled": False}
        task.progress = lambda: st["i"] / len(items)

        def send(running: bool, done: bool) -> None:
            i = st["i"]
            self._evt({"ev": "selftest", "items": [
                {"name": it[0], "status": it[1] if k < i else "running" if k == i and running else "pending",
                 "detail": it[2] if k < i else ""} for k, it in enumerate(items)], "done": done})

        def cancel() -> None:
            st["cancelled"] = True
            self._end_task()
            i = st["i"]
            self._evt({"ev": "selftest", "items": [
                {"name": it[0], "status": it[1] if k < i else "skip", "detail": it[2] if k < i else "cancelled"}
                for k, it in enumerate(items)], "done": True})

        task.cancel = cancel
        c.ok()
        send(False, False)

        def step() -> None:
            if st["cancelled"]:
                return
            if st["i"] >= len(items):
                self._end_task()
                send(False, True)
                return
            send(True, False)

            def advance() -> None:
                if not st["cancelled"]:
                    st["i"] += 1
                    step()

            self._later(0.32, advance)

        self._later(0.15, step)

    # ------------------------------------------------------------ calibration ---
    # CalState like App.cpp: step is 0-based, value steps carry their limits; "cal" replies report it with
    # "passed" (the reply's "ok" is the command status), "cal" events with "ok".
    def _cal_reply(self, c: _Cmd) -> None:
        s = self.cal_state
        o: dict[str, Any] = {"active": self.mode == "calibrate"}
        if s and (o["active"] or s["done"]):
            o.update({k: s[k] for k in ("type", "name", "step", "steps", "prompt", "needsValue", "valueLabel", "valueMin",
                                         "valueMax", "valueDefault", "valueStep", "busy", "done")})
            o["passed"] = s["ok"]
            o["result"] = s["result"]
        c.ok(o)

    def _cal_event(self) -> None:
        s = self.cal_state
        e = {"ev": "cal", "type": s["type"], "name": s["name"], "step": s["step"], "steps": s["steps"], "prompt": s["prompt"],
             "needsValue": s["needsValue"]}
        if s["needsValue"]:
            e.update({k: s[k] for k in ("valueLabel", "valueMin", "valueMax", "valueDefault", "valueStep")})
        e.update({"busy": s["busy"], "done": s["done"], "ok": s["ok"], "result": s["result"]})
        self._evt(e)

    def _cal_finish(self, ok: bool, result: str) -> None:
        s = self.cal_state
        s.update({"busy": False, "done": True, "ok": ok, "result": result, "prompt": "Done" if ok else "Calibration failed"})
        if ok:
            s["step"] = s["steps"]
        self.cal = None
        self._cal_event()                            # calFinish(): emitCal(), then returnToPrev()
        if self.task is not None and self.task.type == "cal":
            self._end_task()

    def _cal_cancel(self) -> None:                   # App::cancelTask() in CALIBRATE
        self.cal_state.update({"busy": False, "done": True, "ok": False, "result": "Cancelled", "prompt": "Cancelled"})
        self.cal = None
        self._cal_event()                            # the "cal" event, then the mode change
        if self.task is not None and self.task.type == "cal":
            self._end_task()

    def _cmd_cal(self, c: _Cmd) -> None:
        sub = (c.args[0] if c.args else "status").lower()
        if sub == "list":
            c.ok({"types": [{"key": k, "name": CAL_TYPES[k]["name"]} for k in CAL_KEYS]})
            return
        if sub == "status":
            self._cal_reply(c)
            return
        if sub == "cancel":
            if self.mode == "calibrate" and self.cal:
                self._cal_cancel()
            self._cal_reply(c)
            return
        if sub == "start":
            t = (c.args[1] if len(c.args) > 1 else "").lower()
            n = _parse_u32(t, None)
            typ = t if t in CAL_TYPES else CAL_KEYS[n] if n is not None and n < len(CAL_KEYS) else None
            if not typ:
                c.fail("usage: cal start <adxl_flat|adxl_6pt|imu_flat|xmic_spl|pdm_spl|battery|adxl_ref>")
                return
            busy = self._takeover_text()
            if busy:
                c.fail(busy)
                return
            d = CAL_TYPES[typ]
            task = self._start_task("cal", "calibrate")
            task.cancel = self._cal_cancel             # "cancel" too ends with the "Cancelled" state
            self.cal = {"type": typ, "def": d, "value": None}
            vs = d.get("value")
            default = (_jsround(self._live_object()["battV"], 2) if typ == "battery" else vs[3]) if vs else 0
            self.cal_state = {
                "type": typ, "name": d["name"], "step": 0, "steps": d["steps"], "prompt": d["prompt"], "needsValue": bool(vs),
                "valueLabel": vs[0] if vs else "", "valueMin": vs[1] if vs else 0, "valueMax": vs[2] if vs else 0,
                "valueDefault": default, "valueStep": vs[4] if vs else 0, "busy": False, "done": False, "ok": False, "result": "",
            }
            self._cal_event()
            self._cal_reply(c)
            return
        if sub == "confirm":
            s = self.cal_state
            value = math.nan
            if len(c.args) > 1:
                value = _js_number(c.args[1])
                if not math.isfinite(value):
                    c.fail("value must be a number")
                    return
            elif s and self.cal and s["needsValue"]:
                c.fail(f"value required: cal confirm <{s['valueLabel']}>")
                return
            if self.mode != "calibrate" or not self.cal:
                if s and s["done"]:
                    self._cal_reply(c)               # final screen acknowledged
                    return
                c.fail("No calibration running")
                return
            if s["busy"]:
                c.fail("Measuring - please wait")
                return
            if s["needsValue"] and not s["valueMin"] <= value <= s["valueMax"]:
                c.fail(f"Value must be {_to_fixed(s['valueMin'], 2)}..{_to_fixed(s['valueMax'], 2)}")
                return
            cal = self.cal
            if s["needsValue"]:
                cal["value"] = value
            if cal["type"] == "battery":             # computed at once, no measurement
                self._cal_finish(True, self._cal_result(cal))
                self._cal_reply(c)
                return
            s["busy"] = True
            self._cal_event()
            self._cal_reply(c)

            def measured() -> None:
                if self.cal is not cal:
                    return
                if cal["type"] == "adxl_6pt" and s["step"] + 1 < s["steps"]:
                    got = CAL_6PT_FACES[s["step"]]
                    s["step"] += 1
                    s["busy"] = False
                    s["prompt"] = f"Got {got} up. Now place {CAL_6PT_FACES[s['step']]} up, hold still, confirm"
                    self._cal_event()
                else:
                    self._cal_finish(True, self._cal_result(cal))

            self._later(0.9, measured)
            return
        c.fail("usage: cal list | cal start <type> | cal confirm [value] | cal cancel | cal status")

    def _cal_result(self, cal: dict) -> str:
        """Apply the calibration like the firmware wizards do (small plausible corrections); calFinish()'s text."""
        g = self.rng.standard_normal

        def put(k: str, v: float) -> None:
            d = SCHEMA_BY_KEY[k]
            self.g[k] = _clamp(_jsround(v, d["dec"]), d["min"], d["max"])

        def sg(x: float) -> str:
            return ("+" if x >= 0 else "") + _to_fixed(x, 3)

        typ = cal["type"]
        if typ == "adxl_flat":
            o = [0.012 + 0.003 * g(), -0.008 + 0.003 * g(), 0.021 + 0.003 * g()]
            for a, x in zip(AXES, o):
                put("cal.ax.o" + a, x)
            return f"Offsets X{sg(o[0])} Y{sg(o[1])} Z{sg(o[2])} g"
        if typ == "adxl_6pt":
            o = [0.011 + 0.002 * g(), -0.007 + 0.002 * g(), 0.019 + 0.002 * g()]
            gn = [1.004 + 0.001 * g(), 0.997 + 0.001 * g(), 0.992 + 0.001 * g()]
            for a, x, y in zip(AXES, o, gn):
                put("cal.ax.o" + a, x)
                put("cal.ax.g" + a, y)
            return f"Gain X{_to_fixed(gn[0], 3)} Y{_to_fixed(gn[1], 3)} Z{_to_fixed(gn[2], 3)}"
        if typ == "imu_flat":
            o = [-0.006 + 0.002 * g(), 0.004 + 0.002 * g(), -0.011 + 0.002 * g()]
            for a, x in zip(AXES, o):
                put("cal.imu.o" + a, x)
            return f"Offsets X{sg(o[0])} Y{sg(o[1])} Z{sg(o[2])} g"
        if typ == "xmic_spl":
            put("cal.xmic.db", 118.5 + 0.3 * g())
            off = self.g["cal.xmic.db"]
            return f"Ext mic {_to_fixed(off, 1)} dB (x4 ref), {_to_fixed(cal['value'] - off, 1)} dBFS"
        if typ == "pdm_spl":
            put("cal.pdm.db", 130 + 0.3 * g())
            off = self.g["cal.pdm.db"]
            return f"PDM mic {_to_fixed(off, 1)} dB at gain {self.val('pdm.gain')}, {_to_fixed(cal['value'] - off, 1)} dBFS"
        if typ == "battery":
            old = float(self.g["cal.batt"])
            put("cal.batt", old * (cal["value"] / max(0.1, 4.02)))
            return f"Divider {_to_fixed(old, 4)} -> {_to_fixed(self.g['cal.batt'], 4)} ({_to_fixed(cal['value'], 2)} V)"
        if typ == "adxl_ref":
            old = float(self.g["cal.ax.gz"])
            put("cal.ax.gz", 1.003 + 0.002 * g())
            return f"Z gain {_to_fixed(old, 3)} -> {_to_fixed(self.g['cal.ax.gz'], 3)} ({_jsround(self.cap.f1, 1)} Hz)"
        return ""


# ======================================================================= link ===
class SimLink(Link):
    """The demo device as a :class:`~mmdesk.links.Link`: bytes written are command lines for a
    :class:`SimFirmware`, its frames come back through ``on_data`` (asynchronously, via the scheduler).

    ``scheduler`` defaults to the asyncio loop that runs :meth:`open`; tests pass a :class:`ManualScheduler`.
    The firmware survives :meth:`close` / :meth:`open` like a real device (settings, log, scenario)."""

    kind = "sim"

    def __init__(self, scenario: str = "healthy", *, seed: int | None = None, scheduler=None) -> None:
        super().__init__()
        self._scenario = scenario if scenario in _SCENARIO_BY_ID else SCENARIO_LIST[0]["id"]
        self._seed = seed
        self._sched = scheduler
        self._auto_sched = scheduler is None
        self._fw: SimFirmware | None = None
        self._open = False
        self.name = f"Demo ({SIM_NAME})"

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def scenario(self) -> str:
        return self._fw.scn["id"] if self._fw is not None else self._scenario

    @property
    def scenario_info(self) -> dict:
        return next(s for s in SCENARIOS if s["id"] == self.scenario)

    @property
    def firmware(self) -> SimFirmware | None:
        """The simulated firmware (created by the first :meth:`open`)."""
        return self._fw

    async def open(self) -> None:
        if self._open:
            return
        if self._auto_sched:
            loop = asyncio.get_running_loop()
            if self._sched is None or self._sched.loop is not loop:
                self._sched = AsyncioScheduler(loop)
                if self._fw is not None:
                    self._fw.sched = self._sched
        if self._fw is None:
            self._fw = SimFirmware(self._scenario, self._sched, seed=self._seed)
        self._fw.output = self._deliver
        self._fw.on_gone = self._gone
        self._open = True
        self._fw.start()

    async def write(self, data: bytes) -> None:
        if not self._open or self._fw is None:
            raise LinkError("not connected")
        self._fw.rx(bytes(data))

    async def close(self) -> None:
        self._open = False
        if self._fw is not None:
            self._fw.stop()

    def set_scenario(self, scenario_id: str) -> None:
        """Switch the simulated machine (one of :data:`SCENARIOS`); raises ``ValueError`` for an unknown id."""
        if scenario_id not in _SCENARIO_BY_ID:
            raise ValueError(f"unknown scenario {scenario_id!r}")
        self._scenario = scenario_id
        if self._fw is not None:
            self._fw.set_scenario(scenario_id)

    def _deliver(self, data: bytes) -> None:
        if self._open:
            self.on_data(data)

    def _gone(self, reason: str) -> None:
        was = self._open
        self._open = False
        if was:
            self.on_close(reason)


__all__ = ["SCENARIOS", "SCHEMA", "SimLink", "SimFirmware", "ManualScheduler", "AsyncioScheduler", "FW_VERSION",
           "STREAM_MAX"]
