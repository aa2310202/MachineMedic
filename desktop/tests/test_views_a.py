# SPDX-License-Identifier: MIT
"""Tests of the knowledge base (mmdesk/kb.py), the shared view helpers (ui/views/_shared.py) and the Overview,
Vibration and Acoustic views (the Diagnosis page became the Automatic Diagnostic page: test_autodiag.py).

The views are built offscreen with a Store + AppContext and fed through the store's signals: first a synthetic
device (deterministic LIVE / DIAG / FEATURES / Spectrum / Waveform objects, including missing values, NaN,
unknown fault keys and empty lists), then the firmware simulator.  Any exception printed by a slot, a paint
handler or a renderer fails the test.

    python -I desktop/tests/test_views_a.py
"""
from __future__ import annotations

import asyncio
import io
import math
import os
import sys
import tempfile
import time
import traceback
import unittest
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
DESKTOP = os.path.dirname(HERE)
for _p in (DESKTOP, os.path.join(os.path.dirname(DESKTOP), "tools"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

import numpy as np  # noqa: E402

import _qt  # noqa: E402
from _qt import run, wait_until  # noqa: E402

from mmdesk import kb, units  # noqa: E402
from mmdesk.proto import mp  # noqa: E402

FW_BEARINGS = ["None", "Custom", "6205-2RS SKF", "6203-2RS SKF", "6000 NSK", "6001 NSK", "6002 NSK", "6200 NSK",
               "6201 NSK", "6202 NSK", "6204 NSK", "6206 NSK", "6207 NSK", "6208 NSK", "6300 NSK", "6302 NSK",
               "6303 NSK", "6304 NSK", "6305 NSK", "6306 NSK"]      # the firmware's m.brg options


# =============================================================================== helpers ===
class _ErrCapture:
    """Collects exceptions printed to stderr (Qt slot errors, the Coalescer's renderer guard) or reaching
    sys.excepthook while the views run."""

    def __enter__(self):
        self.buf = io.StringIO()
        self._hook, self._err = sys.excepthook, sys.stderr
        sys.excepthook = lambda t, v, tb: traceback.print_exception(t, v, tb, file=self.buf)
        sys.stderr = _Tee(self._err, self.buf)
        return self

    def __exit__(self, *exc):
        sys.excepthook, sys.stderr = self._hook, self._err
        return False

    def tracebacks(self) -> str:
        t = self.buf.getvalue()
        return t if "Traceback" in t else ""


class _Tee:
    def __init__(self, a, b) -> None:
        self.a, self.b = a, b

    def write(self, s):
        self.b.write(s)
        return self.a.write(s)

    def flush(self):
        self.a.flush()


def _desc(key, typ, **kw) -> dict:
    from mmdesk.device import normalize_descriptor
    d = {"key": key, "type": typ, "label": key, "group": "Machine"}
    d.update(kw)
    return normalize_descriptor(d)


def make_spectrum(slot: str, df: float, n: int, lines=(), floor: float = 1e-4, speed: float | None = 24.67,
                  cid: int = 1, received_at: float | None = None):
    """A device.Spectrum with Gaussian lines ``[(freq, amplitude)]`` on a noise floor (linear units)."""
    from mmdesk.device import Spectrum
    rng = np.random.default_rng(abs(hash((slot, cid))) % 2**32)
    f = np.arange(n) * df
    v = floor * (0.6 + 0.8 * rng.random(n))
    for fr, a in lines:
        v += a * np.exp(-0.5 * ((f - fr) / (1.2 * df)) ** 2)
    v[0] = 0.0
    src_name = slot.split("_")[0]
    src = mp.SENSORS.index(src_name)
    axis_name = slot.split("_")[1] if "_" in slot and slot.split("_")[1] in ("x", "y", "z") else None
    kind_name = "env" if slot.endswith("_env") else "audio" if src in (2, 3) else "acc"
    kind = {"acc": 0, "env": 2, "audio": 3}[kind_name]
    return Spectrum(slot=mp.SLOTS.index(slot), slot_name=slot, source=src, source_name=src_name,
                    axis=None if axis_name is None else "xyz".index(axis_name), axis_name=axis_name, kind=kind,
                    kind_name=kind_name, capture_id=cid, df=df, speed_hz=speed, averages=1, values=v,
                    unit="Pa" if src in (2, 3) else "g", received_at=received_at or time.time())


def make_waveform(src: str, axis: str | None, fs: float, n: int, amp: float, dc: float = 0.0):
    from mmdesk.device import Waveform
    t = np.arange(n) / fs
    y = dc + amp * np.sin(2 * np.pi * 24.67 * t) + 0.2 * amp * np.sin(2 * np.pi * 88.4 * t)
    sid = mp.SENSORS.index(src)
    return Waveform(source=sid, source_name=src, axis=None if axis is None else "xyz".index(axis), axis_name=axis,
                    capture_id=1, fs=fs, scale=1.0, decimation=1, samples=y, unit="Pa" if sid in (2, 3) else "g")


def make_live(**over) -> dict:
    base = {"version": 1, "mode": 1, "flags": {"capturing": False, "hold": False, "alarmLatched": True,
                                               "xmicPlugged": True, "timeSynced": True},
            "alarmLevel": 3, "uptimeS": 120, "captureCount": 12, "velRms": 0.79, "accRms": 0.064, "accPeak": 0.256,
            "crest": 3.9, "kurtosis": 5.2, "rpm": 1480.0, "speedConf": 0.94, "amp1x": 0.45, "amp2x": 0.07,
            "hfRms": 0.02, "xmicDbA": 71.8, "pdmDbA": 64.0, "tempC": 27.4, "humidity": 42.0, "pressureHpa": 1013.0,
            "battV": 4.01, "battPct": 84, "isoZone": 1, "topFault": 5, "topConf": 80, "health": 42,
            "sensorsPresent": 0x3F, "sensorsEnabled": 0x3F, "activeProfile": 0, "anomaly": None, "progress": None,
            "tiltPitch": 1.0, "tiltRoll": -0.5}
    base.update(over)
    live = mp.decode_live(mp.encode_live(base))          # the real wire format (NaN -> None, flags dict)
    live["receivedAt"] = time.time()
    return live


DIAG = {"t": "diag", "cid": 125, "ms": 1000, "health": 41, "level": 3, "levelName": "alarm", "anomaly": None,
        "sensors": ["adxl", "imu", "pdm", "xmic"],
        "iso": {"zone": "B", "vel": 0.78, "class": "ISO I <15kW", "src": "adxl"},
        "speed": {"rpm": 1476.0, "conf": 0.94, "src": "auto", "hz": 24.6},
        "findings": [
            {"f": "bearing_wear", "name": "Bearing wear / lubrication", "c": 52, "s": 1, "sev": "watch",
             "sens": ["adxl"], "ev": "high-frequency noise floor 23.2 mg", "advice": "Check lubrication"},
            {"f": "bearing_outer", "name": "Bearing outer race", "c": 80, "s": 3, "sev": "alarm",
             "sens": ["adxl", "xmic"], "ev": "BPFO 88.2 Hz +26.7 dB over the floor", "advice": "Plan a replacement"},
            {"f": "mystery_rule", "c": None, "sev": "warning", "sens": [], "ev": None},
        ],
        "na": ["gear_mesh", "rotor_bar", "cavitation"]}

FEAT_ADXL = {"t": "features", "src": "adxl", "cid": 125, "fs": 800, "n": 2048, "df": 0.39, "primary": "z",
             "axial": "x", "speed": {"hz": 24.67, "rpm": 1480, "conf": 0.94, "src": "auto"},
             "axes": {a: {"velRms": v, "orders": [0.03, 0.45, None, 0.06, 0.01, 0.03, 0.004, 0.004, 0.007, 0.007, 0.008,
                                                    0.006, 0.011],
                          "peaks": [[24.6, 0.448, 31.0], [88.3, 0.373, 41.0], [176.9, 0.154, 32.0],
                                    [100.0, 0.04, 21.0]]}
                      for a, v in (("x", 0.32), ("y", 0.61), ("z", 0.80))},
             "env": {"band": [500, 1500], "defects": {"bpfo": [28.0, 2], "bpfi": [None, 0], "bsf": [5.3, 0],
                                                      "ftf": [4.3, 0]}}}
FEAT_XMIC = {"t": "features", "src": "xmic", "cid": 125, "plugged": True, "dbspl": 78.0, "dba": 72.3, "peakdb": 93.7,
             "crest": 6.1, "kurt": 5.9, "octaves": [70, 72, 68, 67, 64, 63, 67, 64, None], "centroid": 864.0,
             "flatness": 0.07, "rolloff": 1398.0, "hum": 7.1, "tonality": 9.1, "cavitation": 0.23, "squeal": 0.0}


def make_device(store, *, with_data: bool = True):
    """A real Device on an unopened link, filled like a connected device (no I/O happens)."""
    from mmdesk.device import Device
    from mmdesk.links import Link

    class _NullLink(Link):
        kind = "sim"

    dev = Device(_NullLink())
    schema = [
        _desc("m.brg", "enum", options=FW_BEARINGS, **{"def": 0}),
        _desc("m.brg.n", "u8", **{"def": 9}), _desc("m.brg.d", "float", **{"def": 7.94}),
        _desc("m.brg.pd", "float", **{"def": 39.04}), _desc("m.brg.ang", "float", **{"def": 0}),
        _desc("m.iso", "enum", options=[c["label"] for c in units.ISO_CLASSES], **{"def": 0}),
        _desc("m.line", "enum16", options=["50", "60"], values=[50, 60], unit="Hz", **{"def": 50}),
        _desc("m.rpm", "float", unit="RPM", **{"def": 1480}), _desc("m.teeth", "u16", **{"def": 0}),
        _desc("m.blades", "u8", **{"def": 0}), _desc("vib.lo", "float", unit="Hz", **{"def": 10}),
        _desc("vib.hi", "float", unit="Hz", **{"def": 1000}),
    ] + [_desc(f"{s}.en", "bool", **{"def": 1}) for s in ("adxl", "imu", "pdm", "xmic", "env")]
    dev.schema = schema
    dev.schema_by_key = {d["key"]: d for d in schema}
    dev.settings = {"m.brg": "2", "m.iso": "0", "m.line": "50", "m.rpm": "1480", "m.teeth": "0", "m.blades": "0",
                    "vib.lo": "10", "vib.hi": "1000", "adxl.en": "1", "imu.en": "1", "pdm.en": "1", "xmic.en": "1",
                    "env.en": "1"}
    dev.hello = {"t": "hello", "name": "MachineMedic-TEST", "fw": "1.3.0", "profiles": ["Pump 1", "Fan 2", "Comp 3",
                                                                                       "Machine 4"], "active": 0,
                 "sensors": {"adxl": {"present": True, "enabled": True, "bus": "I2C 0x53"},
                             "imu": {"present": True, "enabled": True}, "pdm": {"present": True, "enabled": True},
                             "xmic": {"present": True, "enabled": True}, "env": {"present": True, "enabled": True},
                             "batt": {"present": True}}}
    dev.is_connected = True
    dev.state = "connected"
    if with_data:
        dev.live = make_live()
        dev.diag = dict(DIAG)
        dev.features = {"adxl": FEAT_ADXL, "imu": None, "xmic": FEAT_XMIC, "pdm": None}
        sp = {
            "adxl_z": make_spectrum("adxl_z", 0.390625, 1025, [(24.67, 0.0145), (49.3, 0.004), (88.4, 0.035),
                                                               (176.9, 0.03)]),
            "adxl_env": make_spectrum("adxl_env", 0.390625, 513, [(88.4, 0.003), (176.9, 0.0016)], floor=1e-4),
            "xmic": make_spectrum("xmic", 7.8125, 2049, [(100.0, 0.05), (633.0, 0.02), (2350.0, 0.01)], floor=2e-3),
            "xmic_env": make_spectrum("xmic_env", 0.9765625, 513, [(88.1, 0.003)], floor=1e-4),
        }
        dev.spectra = dict(sp)
        dev.waveforms = {"adxl:z": make_waveform("adxl", "z", 800.0, 2048, 0.1, dc=1.0),
                         "xmic": make_waveform("xmic", None, 4000.0, 1024, 0.3)}
    store.set_device(dev)
    return dev


def build_views(ctx):
    from mmdesk.ui.views import acoustic, overview, vibration
    return {"overview": overview.VIEW(ctx), "vibration": vibration.VIEW(ctx), "acoustic": acoustic.VIEW(ctx)}


def show(view) -> None:
    view.is_shown = True
    view.on_show()
    view.redraw.now()


def hide(view) -> None:
    view.is_shown = False
    view.on_hide()


def emit_all(dev) -> None:
    """Replay the device's state through its signals (the Store forwards them to the views)."""
    dev.helloReceived.emit(dev.hello)
    dev.liveReceived.emit(dev.live)
    dev.diagReceived.emit(dev.diag)
    for f in dev.features.values():
        if f:
            dev.featuresReceived.emit(f)
    for s in dev.spectra.values():
        dev.spectrumReceived.emit(s)
    for w in dev.waveforms.values():
        dev.waveformReceived.emit(w)


async def settle(t: float = 0.15) -> None:
    await asyncio.sleep(t)


# ================================================================================== kb ===
class TestKnowledgeBase(unittest.TestCase):
    REQUIRED = ("name", "short", "summary", "signature", "sensors", "actions", "severityHints")

    def test_every_protocol_fault_has_an_entry(self):
        self.assertEqual(kb.ORDER, mp.FAULTS)
        for key in mp.FAULTS:
            self.assertIn(key, kb.FAULTS, key)
            e = kb.get(key)
            for f in self.REQUIRED + ("confirm", "key"):
                self.assertIn(f, e, f"{key}.{f}")
            for f in ("name", "short", "summary", "signature", "severityHints"):
                self.assertTrue(e[f], f"{key}.{f} empty")
            self.assertTrue(e["actions"], f"{key} has no actions")
            self.assertTrue(set(e["sensors"]) <= set(kb.SENSORS), key)
            if key != "none":
                self.assertIn(key, kb.MATRIX, key)
                self.assertIsInstance(kb.not_assessable(key, {})["text"], str)

    def test_get_never_returns_none(self):
        self.assertEqual(kb.get("bearing_foo")["name"], "Bearing foo")
        self.assertEqual(kb.get(None)["name"], "Unknown")
        self.assertEqual(kb.get("")["name"], "Unknown")
        self.assertEqual(kb.get(5)["name"], "Bearing outer race")          # protocol index
        self.assertEqual(kb.get(999)["name"], "Unknown")
        e = kb.get("unbalance")
        e["actions"].append("x")                                          # a copy: the table is untouched
        self.assertNotIn("x", kb.FAULTS["unbalance"]["actions"])
        self.assertTrue(kb.get("unbalance")["confirm"].startswith("Phase"))

    def test_bearing_6205_orders_match_cwru(self):
        o = kb.bearing_orders({"balls": 9, "ballDiaMm": 7.94, "pitchDiaMm": 39.04, "contactDeg": 0})
        self.assertAlmostEqual(o["bpfo"], 3.5848, places=4)
        self.assertAlmostEqual(o["bpfi"], 5.4152, places=4)
        self.assertAlmostEqual(2 * o["bsf"], 4.7135, places=4)
        self.assertAlmostEqual(o["bsf2"], 4.7135, places=4)
        self.assertAlmostEqual(o["ftf"], 0.3983, places=4)
        lib = kb.bearing_from_label("6205-2RS SKF")
        self.assertAlmostEqual(kb.bearing_orders(lib)["bpfo"], 3.5848, places=4)
        self.assertAlmostEqual(kb.bearings.orders(lib)["ftf"], 0.3983, places=4)

    def test_bearing_plausibility_and_resolve(self):
        self.assertIsNone(kb.bearing_orders({"balls": 2, "ballDiaMm": 7.94, "pitchDiaMm": 39.04}))   # firmware: >= 3
        self.assertIsNone(kb.bearing_orders({"balls": 9, "ballDiaMm": 40, "pitchDiaMm": 39.04}))     # d < D
        self.assertIsNone(kb.bearing_orders({"balls": 9, "ballDiaMm": 7.94, "pitchDiaMm": 39.04, "contactDeg": 60}))
        self.assertIsNone(kb.bearing_orders(None))
        settings = {"m.brg": "2"}
        r = kb.resolve_bearing(settings.get, lambda k: FW_BEARINGS)
        self.assertEqual(r["name"], "6205-2RS SKF")
        self.assertAlmostEqual(r["orders"]["bpfi"], 5.4152, places=4)
        r = kb.resolve_bearing({"m.brg": "4"}.get, lambda k: FW_BEARINGS)        # "6000 NSK": Pd = (10 + 26) / 2
        self.assertEqual(r["pitchDiaMm"], 18.0)
        custom = {"m.brg": "1", "m.brg.n": "8", "m.brg.d": "6.7462", "m.brg.pd": "28.499", "m.brg.ang": "0"}
        r = kb.resolve_bearing(custom.get, lambda k: FW_BEARINGS)
        self.assertEqual(r["name"], "Custom")
        self.assertIsNone(kb.resolve_bearing({"m.brg": "0"}.get, lambda k: FW_BEARINGS))
        self.assertIsNone(kb.resolve_bearing({}.get, lambda k: FW_BEARINGS))
        unknown = kb.resolve_bearing({"m.brg": "2"}.get, lambda k: ["None", "Custom", "XYZ 123"])
        self.assertIsNone(unknown["orders"])
        names = [b["name"] for b in kb.bearing_library()]
        self.assertEqual(names[:2], ["6203-2RS (CWRU/SKF)", "6205-2RS (CWRU/SKF)"])

    def test_severity_zones_iso(self):
        self.assertEqual(kb.sev(0)["label"], "OK")
        self.assertEqual(kb.sev(3)["label"], "Alarm")
        self.assertEqual(kb.sev(9)["level"], 3)
        self.assertEqual(kb.sev("warning")["css"], "warn")
        self.assertEqual(kb.sev("warn")["level"], 2)
        self.assertEqual(kb.sev("bogus")["level"], 0)
        self.assertEqual(set(kb.ZONES), {"A", "B", "C", "D"})
        self.assertEqual(kb.iso_zone(0.5, 0), "A")
        self.assertEqual(kb.iso_zone(5.0, 0), "D")
        self.assertIsNone(kb.iso_zone(None, 0))
        self.assertEqual(kb.iso_limits(99)["name"], kb.ISO_CLASSES[0]["name"])
        gz = kb.gauge_zones(1)
        self.assertAlmostEqual(gz["max"], 10.65)
        self.assertEqual([z["label"] for z in gz["zones"]], ["Zone A", "Zone B", "Zone C", "Zone D"])
        for c, u in zip(kb.ISO_CLASSES, units.ISO_CLASSES):        # numbers come from units.py
            self.assertEqual((c["ab"], c["bc"], c["cd"]), (u["ab"], u["bc"], u["cd"]))

    def test_not_assessable_hints(self):
        off = {"enabled": lambda s: False, "plugged": False}
        h = kb.not_assessable("bearing_outer", off)
        self.assertEqual(h["action"], {"label": "Enable ADXL345", "setting": "adxl.en", "value": "1"})
        h = kb.not_assessable("bearing_outer", {})
        self.assertEqual(h["action"]["view"], "machine")
        h = kb.not_assessable("cavitation", {"enabled": {"xmic": True}, "plugged": False})
        self.assertIsNone(h["action"])
        self.assertIn("TRRS", h["text"])
        self.assertIn("Not enough data", kb.not_assessable("no_such_rule", None)["text"])

    def test_matrix_and_glossary(self):
        self.assertEqual(kb.matrix_role("gear_mesh", "xmic"), "P")
        self.assertEqual(kb.matrix.role("cavitation", "adxl"), "S")
        self.assertEqual(kb.matrix_role("unbalance", "pdm"), "")
        self.assertEqual(len(kb.MATRIX_ROWS), len(kb.ORDER) - 1)
        self.assertTrue(all(g["term"] and g["def"] for g in kb.GLOSSARY))
        self.assertAlmostEqual(kb.a_weight_db(1000.0), 0.0, places=6)
        self.assertAlmostEqual(kb.a_weight_db(63.0), -26.2, delta=0.1)
        self.assertAlmostEqual(kb.pole_pass(50, 4, 1470), 4 * (1500 - 1470) / 60)


# ======================================================================= shared helpers ===
class TestSharedHelpers(unittest.TestCase):
    def setUp(self):
        self.store, self.ctx = _qt.make_context()

    def test_convert_spectrum(self):
        from mmdesk.ui.views import _shared as S
        df = 1.0
        g = np.zeros(1001)
        g[100] = 1.0                                     # 1 g RMS at 100 Hz
        g[5] = 1.0                                       # below vib.lo: must vanish
        vel = S.convert_spectrum(g, df, "vel", 10, 1000)
        self.assertAlmostEqual(vel[100], 9806.65 / (2 * math.pi * 100), places=6)
        self.assertEqual(vel[5], 0.0)
        disp = S.convert_spectrum(g, df, "disp", 10, 1000)
        self.assertAlmostEqual(disp[100], 9.80665e6 / (2 * math.pi * 100) ** 2, places=6)
        self.assertIs(S.convert_spectrum(g, df, "acc").dtype, g.dtype)
        self.assertEqual(S.convert_spectrum([], 1.0, "vel").size, 0)

    def test_settings_units_markers(self):
        from mmdesk.ui.views import _shared as S
        self.assertIsNone(S.speed_hz(self.ctx))                   # no device
        self.assertEqual(S.order_lines(self.ctx, None), [])
        dev = make_device(self.store)
        self.assertEqual(S.setting_index(self.ctx, "m.line", -1), 0)    # enum16: index of the value
        self.assertEqual(S.setting_num(self.ctx, "m.rpm"), 1480.0)
        self.assertEqual(S.vel_low(self.ctx), 10.0)
        self.assertAlmostEqual(S.speed_hz(self.ctx, dev.spectra["adxl_z"]), 24.67)
        lines = S.order_lines(self.ctx, 24.67)
        labels = {m["label"]: m for m in lines}
        self.assertTrue({"1X", "10X", "BPFO", "BPFI", "BSF", "FTF", "2×BSF", "2×LF"} <= set(labels))
        self.assertAlmostEqual(labels["BPFO"]["f"], 3.5848 * 24.67, places=2)
        self.assertAlmostEqual(labels["2×LF"]["f"], 100.0)
        self.assertNotIn("GMF", labels)
        dev.settings["m.teeth"] = "13"
        self.assertIn("GMF", {m["label"] for m in S.order_lines(self.ctx, 24.67)})
        self.assertEqual(S.display_factor(self.ctx, "vel"), (1.0, "mm/s"))
        self.store.prefs.set("units.vel", "in/s")
        self.store.prefs.set("units.acc", "m/s²")
        self.assertEqual(S.display_factor(self.ctx, "disp")[1], "mil")
        self.assertAlmostEqual(S.display_factor(self.ctx, "acc")[0], 9.80665)
        self.store.prefs.set("units.freq", "Orders")
        self.assertEqual(S.fmt_freq_pref(self.ctx, 49.34, 24.67), "2.00X")
        self.store.prefs.set("units.freq", "CPM")
        self.assertEqual(S.fmt_freq_pref(self.ctx, 24.67), "1,480 CPM")
        self.assertEqual(S.sev_level({"s": 7}), 3)
        self.assertEqual(S.sev_level({"sev": "watch"}), 1)
        self.assertEqual(S.sev_level({}), 0)

    def test_write_wav(self):
        from mmdesk.ui.views import _shared as S
        path = os.path.join(tempfile.gettempdir(), f"mm-test-{os.getpid()}.wav")
        try:
            x = np.sin(np.arange(4000) / 10.0) * 0.02
            S.write_wav(path, x, 4000.0)
            with wave.open(path, "rb") as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()),
                                 (1, 2, 4000, 4000))
                pcm = np.frombuffer(w.readframes(4000), dtype="<i2")
            self.assertGreater(int(np.max(np.abs(pcm))), 31000)          # normalised to ~0.98 full scale
            y, fs = S.upsample_for_playback(x, 4000.0)
            self.assertEqual((fs, y.size), (8000.0, 8000))
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_spectrum_plot_mouse(self):
        """Real mouse events on SpecPlot: hover snaps to the peak, click pins, a second click unpins, double click
        returns to the home range; log-x (audio) and log-y keep working."""
        from pyqtgraph.Qt import QtTest          # same binding as mmdesk.qt (application code uses mmdesk.qt)
        from mmdesk.qt import QtCore
        from mmdesk.ui.views import _shared as S
        p = S.SpecPlot(y_label="v", min_height=260, peak_labels=3, max_hz=300)
        p.resize(700, 320)
        p.show()
        infos = []
        p.cursorInfo.connect(infos.append)
        f = np.arange(1025) * 0.390625
        v = 0.01 + 0.001 * np.cos(f)
        v[np.argmin(np.abs(f - 100.0))] = 1.0
        p.set_freq_mode("Hz", 25.0)
        p.set_spectrum(f, v, "mm/s")
        p.set_markers([{"f": 100.0, "label": "4X", "color": "series1"}])

        async def scenario():
            await settle(0.1)
            vb = p.plotItem.getViewBox()
            self.assertAlmostEqual(vb.viewRange()[0][1], 300.0, places=3)          # home range = max_hz
            vp = p.viewport()
            pt = p.mapFromScene(vb.mapViewToScene(QtCore.QPointF(100.6, 0.5)))
            QtTest.QTest.mouseMove(vp, pt)
            await settle(0.05)
            self.assertTrue(infos and infos[-1] and abs(infos[-1]["f"] - 100.0) < 0.5, infos[-1:])   # snapped
            self.assertEqual(infos[-1]["marker"]["label"], "4X")
            self.assertIn("Hz", p._readout.toPlainText())
            QtTest.QTest.mouseClick(vp, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, pt)
            await settle(0.05)
            self.assertIsNotNone(p.cursor_hz)
            self.assertTrue(infos[-1]["pinned"])
            QtTest.QTest.mouseClick(vp, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, pt)
            await settle(0.05)
            self.assertIsNone(p.cursor_hz)                                          # second click unpins
            vb.setXRange(80, 120, padding=0)
            p._on_manual_range()
            # Qt 6's QTest.mouseDClick sends no final release, and pyqtgraph emits clicks on release: call the
            # scene-click handler with a double click directly (a real double click goes the same way)
            p._on_mouse_clicked(type("DoubleClick", (), {"double": lambda self: True})())
            await settle(0.1)
            self.assertAlmostEqual(vb.viewRange()[0][1], 300.0, places=3)          # home again
            p.set_log_y(True)
            p.set_log_x(True)
            await settle(0.1)
            QtTest.QTest.mouseMove(vp, QtCore.QPoint(350, 150))
            await settle(0.05)
            p.grab()

        with _ErrCapture() as cap:
            run(scenario(), 20)
        self.assertEqual(cap.tracebacks(), "")
        p.close()


# ================================================================================ views ===
class TestViewsSynthetic(unittest.TestCase):
    """The views with a synthetic device fed through the store signals."""

    def setUp(self):
        self.store, self.ctx = _qt.make_context()
        self.badges = []
        self.ctx.badgeChanged.connect(lambda v, t, k: self.badges.append((v, t, k)))

    def test_view_classes(self):
        from mmdesk.ui import icons
        from mmdesk.ui.views import acoustic, overview, vibration
        for mod, vid, order in ((overview, "overview", 10), (vibration, "vibration", 20), (acoustic, "acoustic", 30)):
            cls = mod.VIEW
            self.assertEqual((cls.view_id, cls.order, cls.icon), (vid, order, vid))
            self.assertIn(cls.icon, icons.names())

    def test_views_without_device(self):
        from mmdesk.ui.theme import THEME
        with _ErrCapture() as cap:
            views = build_views(self.ctx)
            for v in views.values():
                show(v)
            self.assertIn("Connect", views["overview"].vel_sub.text())
            self.assertFalse(views["vibration"].main._freqs.size)
            THEME.apply("light")
            THEME.apply("dark")
            for v in views.values():
                v.on_theme()
                v.redraw.now()
                v.grab()
                hide(v)
        self.assertEqual(cap.tracebacks(), "")

    def test_views_with_data_units_themes(self):
        from mmdesk.ui.theme import THEME

        async def scenario():
            views = build_views(self.ctx)
            dev = make_device(self.store)
            for v in views.values():
                show(v)
            emit_all(dev)
            await settle()
            for v in views.values():
                v.redraw.now()
                v.grab()
            ov, vib, ac = (views[k] for k in ("overview", "vibration", "acoustic"))
            # overview
            self.assertAlmostEqual(ov.gauge.value, dev.live["velRms"], places=4)
            self.assertEqual(ov.kpi["rpm"].value.text(), "1,480")
            self.assertEqual(ov.zone_badge.text(), "Zone B")
            # overview = manual measurement summary: no health ring / findings (Automatic Diagnostic page)
            self.assertFalse(hasattr(ov, "ring") or hasattr(ov, "find_rows") or hasattr(ov, "btn_diag"))
            self.assertEqual(ov.peaks.rowCount(), 4)                                  # the FEATURES peak list
            self.assertEqual([ov.peaks.cell_text(0, c) for c in (1, 2, 3, 4)], ["24.60 Hz", "1.00X", "0.448", "1X"])
            self.assertEqual(ov.peaks.cell_text(1, 4), "BPFO")
            self.assertEqual([ov.params.cell_text(0, c) for c in (0, 1, 2)], ["ADXL345", "800 Hz", "2,048"])
            self.assertEqual(ov.params.cell_text(0, 7), "2.56 s")                    # capture = n / fs
            heights = list(ov.bands_chart.bars.opts["height"])
            self.assertEqual(int(np.argmax(heights)), 1)                              # the 1X band carries most
            self.assertIn("computed from the spectrum", ov.bands_sub.text())          # 1.3 FEATURES: no bands
            self.assertEqual(len(ov.spec._marker_defs), 3)
            self.assertTrue(all(m["label"].split()[0] in ("1X", "2X", "3X") and len(m["label"].split()) == 2
                                for m in ov.spec._marker_defs))                       # 1X / 2X / 3X with amplitude
            self.assertTrue(ov.spec._freqs.size)
            self.assertEqual(ov.btn_record.text(), "Stop recording")
            self.assertTrue(ov.btn_setup.isEnabled())
            dev._set_autodiag(False, True, "profile")                                 # older firmware: always on
            await settle()
            ov.redraw.now()
            self.assertIn("always on", ov.ad_chip.text())
            self.assertIn("Bearing outer race", ov.ad_text.text())                    # top finding by severity
            # vibration
            labels = {m["label"] for m in vib.main._marker_defs}
            self.assertTrue({"1X", "BPFO", "2×LF"} <= labels)
            self.assertGreater(vib.table.rowCount(), 0)
            self.assertEqual(vib.table.item(1, 4).text(), "BPFO")
            self.assertIn("6205-2RS SKF: BPFO 3.58X", vib.marker_note.text())
            self.assertTrue(vib.env._freqs.size)
            self.assertGreaterEqual(vib.wf.count, 1)
            self.assertTrue(vib.wave._has)
            self.assertEqual(vib.cb_source.currentData(), "adxl")
            self.assertEqual(vib.cb_quant.currentText(), "Velocity")
            # cursor read-out: pin the BPFO peak
            vib.main.pin(88.4)
            self.assertIn("(pinned)", vib.readout.text())
            self.assertIn("BPFO", vib.readout.text())
            self.assertEqual(vib.readout_rows()["rows"][0][5], "BPFO")                 # exact read-out table
            self.assertEqual(vib.cursor_table.cell_text(0, 1), f"{vib.main.cursor_hz:.2f} Hz")
            self.assertTrue(vib.btn_setup.isEnabled())
            # acoustic
            self.assertAlmostEqual(ac.gauge.value, FEAT_XMIC["dba"])
            self.assertGreater(float(np.max(ac.spec._vals)), 60.0)
            self.assertEqual(ac.kv._rows[0][1].text(), "864 Hz")
            self.assertTrue(ac.clip is not None and ac.btn_wav.isEnabled())
            self.assertEqual([ac.oct_table.cell_text(0, c) for c in (1, 2, 9)], ["70.0", "72.0", units.DASH])
            self.assertTrue(ac.btn_setup.isEnabled())

            # units: in/s, m/s², CPM, °F -> every view re-renders
            for k, val in (("units.vel", "in/s"), ("units.acc", "m/s²"), ("units.freq", "CPM"), ("units.temp", "°F")):
                self.store.prefs.set(k, val)
            await settle()
            for v in views.values():
                v.redraw.now()
                v.grab()
            self.assertAlmostEqual(ov.gauge.value, dev.live["velRms"] / 25.4, places=5)
            self.assertEqual(ov.kpi["temp"].unit.text(), "°F")
            self.assertEqual(ov.peaks.horizontalHeaderItem(3).text(), "Amp (in/s)")
            self.assertEqual(ov.peaks.cell_text(0, 3), units.fmt_sig(0.448 / 25.4, 3))
            self.assertEqual(ov.peaks.cell_text(0, 1), "1,476 CPM")
            self.assertEqual(vib.main.freq_mode, "CPM")
            self.assertEqual(vib.cb_freq.currentData(), "CPM")
            self.assertTrue(vib.table.horizontalHeaderItem(2).text().endswith("(in/s)"))
            self.store.prefs.set("units.freq", "Orders")
            vib.cb_quant.setCurrentIndex(vib.cb_quant.findData("disp"))
            vib.cb_scale.setCurrentIndex(vib.cb_scale.findData("log"))
            await settle()
            vib.redraw.now()
            self.assertEqual(vib.quant, "disp")
            self.assertTrue(vib.main.log_y())
            # acoustic: A-weighting and linear frequency axis
            ac.chk_aw.setChecked(True)
            ac.cb_x.setCurrentIndex(ac.cb_x.findData("lin"))
            await settle()
            ac.redraw.now()
            self.assertIn("DB(A) SPECTRUM", ac.card_spec.title_label.text())          # card titles are upper case

            # themes
            for name in ("light", "dark"):
                THEME.apply(name)
                await settle(0.05)
                for v in views.values():
                    v.on_theme()
                    v.redraw.now()
                    v.grab()

            # a new DIAG without findings -> healthy banners, badge cleared, cards hidden but kept
            dev.diag = dict(DIAG, findings=[], na=[])
            dev.diagReceived.emit(dev.diag)
            await settle()
            ov.redraw.now()
            self.assertIn("no faults found", ov.ad_text.text())

            # missing values everywhere: em dashes, no exceptions
            nan = float("nan")
            dev.live = make_live(velRms=None, accRms=None, accPeak=None, crest=None, kurtosis=None, rpm=None,
                                 speedConf=None, xmicDbA=None, pdmDbA=None, tempC=None, humidity=None, battV=None,
                                 isoZone=None, anomaly=None)
            dev.liveReceived.emit(dev.live)
            bad = make_spectrum("adxl_z", 0.390625, 1025)
            bad.values[:] = nan
            dev.spectra["adxl_z"] = bad
            dev.spectrumReceived.emit(bad)
            dev.features = {"adxl": {"src": "adxl", "axes": None, "env": None}, "xmic": {"src": "xmic"}, "imu": None,
                            "pdm": None}
            dev.featuresReceived.emit(dev.features["adxl"])
            dev.diag = {"t": "diag", "findings": None, "na": None, "iso": None, "speed": None}
            dev.diagReceived.emit(dev.diag)
            await settle()
            for v in views.values():
                v.redraw.now()
                v.grab()
            self.assertEqual(ov.kpi["acc"].value.text(), units.DASH)
            self.assertEqual(ov.kpi["rpm"].sub.text(), "speed unknown")

            # disconnect: empty states
            dev.is_connected = False
            dev.state = "disconnected"
            dev.disconnected.emit("test")
            self.store.set_device(None)
            await settle()
            for v in views.values():
                v.redraw.now()
                v.grab()
            self.assertIn("Connect", ov.vel_sub.text())
            for v in views.values():
                hide(v)

        with _ErrCapture() as cap:
            run(scenario(), 60)
        self.assertEqual(cap.tracebacks(), "")

    def test_hidden_view_does_not_redraw(self):
        async def scenario():
            from mmdesk.ui.views import vibration
            v = vibration.VIEW(self.ctx)
            dev = make_device(self.store)
            show(v)
            emit_all(dev)
            await settle()
            v.redraw.now()
            before = v.main._vals.copy()
            hide(v)
            s2 = make_spectrum("adxl_z", 0.390625, 1025, [(24.67, 0.05)], cid=2)
            dev.spectra["adxl_z"] = s2
            dev.spectrumReceived.emit(s2)
            await settle()
            self.assertTrue(np.array_equal(before, v.main._vals), "hidden view redrew the spectrum")
            self.assertIn("spectrum", v.redraw.dirty)
            show(v)                                                     # shown again: catches up at once
            self.assertFalse(np.array_equal(before, v.main._vals))
            hide(v)

        run(scenario(), 20)

    def test_file_actions_and_playback(self):
        """CSV and WAV export from plain slots (save dialog stubbed) and playback through a fake winsound."""
        from mmdesk.ui.views import acoustic

        async def scenario():
            views = build_views(self.ctx)
            make_device(self.store)
            vib, ac = views["vibration"], views["acoustic"]
            show(vib)
            show(ac)
            await settle()
            tmp = tempfile.mkdtemp(prefix="mm-views-")
            csv_path = os.path.join(tmp, "spec.csv")
            wav_path = os.path.join(tmp, "clip.wav")
            self.ctx.save_path = lambda caption, name, filters="": csv_path if name.endswith(".csv") else wav_path
            vib._on_csv()
            with open(csv_path, encoding="utf-8") as fh:
                rows = fh.read().splitlines()
            self.assertEqual(rows[0], "frequency_hz,amplitude_mm/s")
            self.assertEqual(len(rows), 1 + 1025)
            ac._save_wav()
            with wave.open(wav_path, "rb") as w:
                self.assertEqual((w.getframerate(), w.getnframes()), (4000, 1024))

            calls = []

            class _FakeWinsound:
                SND_FILENAME, SND_ASYNC, SND_NODEFAULT = 0x20000, 0x1, 0x2

                @staticmethod
                def PlaySound(sound, flags):
                    calls.append((sound, flags))

            old = acoustic.winsound
            acoustic.winsound = _FakeWinsound
            try:
                ac.btn_play.setEnabled(True)
                ac._toggle_play()
                self.assertEqual(ac.btn_play.text(), "Stop")
                played = calls[-1][0]
                self.assertTrue(os.path.exists(played))
                with wave.open(played, "rb") as w:
                    self.assertEqual(w.getframerate(), 8000)                 # 4 kHz clip upsampled for the sound card
                ac._toggle_play()                                           # stop
                self.assertEqual(calls[-1], (None, 0))
                self.assertEqual(ac.btn_play.text(), "Play")
            finally:
                acoustic.winsound = old
                for p in ac._play_files:
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            hide(vib)
            hide(ac)

        with _ErrCapture() as cap:
            run(scenario(), 20)
        self.assertEqual(cap.tracebacks(), "")
        self.assertFalse([t for t in self.ctx.toasts if t[0] == "error"], self.ctx.toasts)


class TestViewsSimulator(unittest.TestCase):
    """The views against the firmware simulator (real frames, real Device, real Store)."""

    def test_simulator_scenarios(self):
        try:
            from mmdesk.sim import SimLink
        except Exception as e:  # pragma: no cover - the simulator is optional while it is being written
            self.skipTest(f"simulator not available: {e}")
        from mmdesk.device import Device
        store, ctx = _qt.make_context()

        async def scenario():
            views = build_views(ctx)
            for v in views.values():
                show(v)
            dev = Device(SimLink("bearing_outer", seed=7))
            store.set_device(dev)
            await dev.open()
            ok = await wait_until(lambda: "adxl_z" in dev.spectra and "xmic" in dev.spectra, 25)
            self.assertTrue(ok, "simulator sent no spectra")
            await settle(0.6)
            for v in views.values():
                v.redraw.now()
                v.grab()
            vib = views["vibration"]
            self.assertTrue(vib.main._freqs.size)
            self.assertTrue(any(m["label"] == "1X" for m in vib.main._marker_defs))
            ov = views["overview"]
            if (dev.hello or {}).get("autodiag") is not None:                   # firmware 1.4.0 simulator
                self.assertIn("off", ov.ad_chip.text())                        # manual analysis by default
                if isinstance((dev.features.get("adxl") or {}).get("bands"), dict):
                    self.assertIn("from the device", ov.bands_sub.text())      # FEATURES carry the six bands
            self.assertEqual(ov.params.cell_text(0, 1), "800 Hz")
            for sc in ("cavitation", "healthy"):
                # (the findings of the scenarios are checked in test_autodiag.py: DIAG frames only come while
                # Automatic Diagnostic runs; here a new capture is enough)
                cid = dev.spectra["adxl_z"].capture_id
                dev.link.set_scenario(sc)
                self.assertTrue(await wait_until(lambda: dev.spectra["adxl_z"].capture_id != cid, 25),
                                f"no new capture for {sc}")
                await settle(0.3)
                for v in views.values():
                    v.redraw.now()
                    v.grab()
            for v in views.values():
                hide(v)
            await dev.close("test")
            await settle(0.2)

        with _ErrCapture() as cap:
            run(scenario(), 120)
        self.assertEqual(cap.tracebacks(), "")


if __name__ == "__main__":
    unittest.main()
