# SPDX-License-Identifier: MIT
"""Tests of the manual-analysis views: the Six Bands page (ui/views/bands.py) with firmware 1.4.0 FEATURES
(``bands``) and computed from a synthetic spectrum (older firmware), the no-speed state, the unit switch and the
session history; the exact cursor read-outs of the Vibration page (single, harmonic, sideband, delta) on a
synthetic spectrum; peak labels that carry the amplitude; the simulator end to end.  Any exception printed by a
slot, a paint handler or a renderer fails the test.

    python -I desktop/tests/test_bands_view.py
"""
from __future__ import annotations

import asyncio
import csv
import io
import math
import os
import sys
import tempfile
import time
import traceback
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also under python -I
import _qt  # noqa: E402
from _qt import run, wait_until  # noqa: E402

import numpy as np  # noqa: E402

from mmdesk import units  # noqa: E402
from mmdesk.proto import mp  # noqa: E402

G_MMS2 = 9806.65
EDGES = [0.2, 0.8, 1.2, 2.2, 3.8, 10.2]


# =============================================================================== helpers ===
class _Tee:
    def __init__(self, a, b) -> None:
        self.a, self.b = a, b

    def write(self, s):
        self.b.write(s)
        return self.a.write(s)

    def flush(self):
        self.a.flush()


class _ErrCapture:
    """Collects exceptions printed to stderr (Qt slots, the Coalescer's renderer guard) or reaching excepthook."""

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


def _desc(key, typ, **kw) -> dict:
    from mmdesk.device import normalize_descriptor
    d = {"key": key, "type": typ, "label": key, "group": "Analysis"}
    d.update(kw)
    return normalize_descriptor(d)


def spectrum(slot: str, df: float, values, speed: float | None, cid: int = 1):
    """A device.Spectrum (linear g RMS per bin) of an accelerometer slot."""
    from mmdesk.device import Spectrum
    src_name, _, axis_name = slot.partition("_")
    return Spectrum(slot=mp.SLOTS.index(slot), slot_name=slot, source=mp.SENSORS.index(src_name),
                    source_name=src_name, axis="xyz".index(axis_name), axis_name=axis_name, kind=0, kind_name="acc",
                    capture_id=cid, df=df, speed_hz=speed, averages=1, values=np.asarray(values, dtype=float),
                    unit="g", received_at=time.time())


def hann_lines_vel(n: int, df: float, lines: dict[float, float], floor: float = 0.0) -> np.ndarray:
    """Velocity spectrum (mm/s RMS per bin) with Hann-shaped lines: peak V at the line's bin and V/2 in both
    neighbours, so sqrt(sum v^2 / 1.5) = V (the window's ENBW)."""
    v = np.full(n, float(floor))
    v[0] = 0.0
    for f, amp in lines.items():
        k = int(round(f / df))
        v[k] = amp
        v[k - 1] = amp / 2
        v[k + 1] = amp / 2
    return v


def vel_to_acc(v: np.ndarray, df: float) -> np.ndarray:
    f = np.arange(v.size) * df
    a = np.zeros_like(v)
    a[1:] = v[1:] * 2 * np.pi * f[1:] / G_MMS2
    return a


def make_device(store, *, features=None, spectra=None, live=None, extra_settings=None):
    """A real Device on an unopened link, filled like a connected 1.4.0 device (no I/O happens)."""
    from mmdesk.device import Device
    from mmdesk.links import Link

    class _NullLink(Link):
        kind = "sim"

    dev = Device(_NullLink())
    schema = [
        _desc("m.brg", "enum", options=["None", "Custom", "6205-2RS SKF"], **{"def": 0}),
        _desc("m.iso", "enum", options=[c["label"] for c in units.ISO_CLASSES], **{"def": 0}),
        _desc("m.line", "enum16", options=["50", "60"], values=[50, 60], unit="Hz", **{"def": 50}),
        _desc("m.speed", "enum", options=["Auto", "Manual"], **{"def": 0}),
        _desc("m.rpm", "float", unit="RPM", min=30, max=60000, **{"def": 1480}),
        _desc("m.teeth", "u16", **{"def": 0}), _desc("m.blades", "u8", **{"def": 0}),
        _desc("vib.lo", "float", unit="Hz", **{"def": 10}), _desc("vib.hi", "float", unit="Hz", **{"def": 1000}),
        _desc("fft.win", "enum", options=["Hann", "Hamming", "Blackman", "Flat-top", "Rect"], **{"def": 0}),
        _desc("fft.avg", "u8", min=1, max=16, **{"def": 1}),
    ] + [_desc(f"band.e{i}", "float", min=0.05, max=50, **{"def": e}) for i, e in enumerate(EDGES)] \
      + [_desc(f"{s}.en", "bool", **{"def": 1}) for s in ("adxl", "imu", "pdm", "xmic", "env")]
    dev.schema = schema
    dev.schema_by_key = {d["key"]: d for d in schema}
    dev.settings = {"m.brg": "0", "m.iso": "0", "m.line": "50", "m.speed": "0", "m.rpm": "1500", "m.teeth": "0",
                    "m.blades": "0", "vib.lo": "10", "vib.hi": "1000", "fft.win": "0", "fft.avg": "1",
                    "adxl.en": "1", "imu.en": "1", "pdm.en": "1", "xmic.en": "1", "env.en": "1"}
    dev.settings.update({f"band.e{i}": str(e) for i, e in enumerate(EDGES)})
    dev.settings.update(extra_settings or {})
    dev.hello = {"t": "hello", "name": "MachineMedic-TEST", "fw": "1.4.0", "autodiag": {"on": False, "setup": "auto"}}
    dev.autodiag = {"supported": True, "on": False, "setup": "auto"}
    dev.is_connected = True
    dev.state = "connected"
    dev.live = live
    dev.features = {"adxl": None, "imu": None, "xmic": None, "pdm": None}
    dev.features.update(features or {})
    dev.spectra = dict(spectra or {})
    dev.waveforms = {}
    store.set_device(dev)
    return dev


def fake_io(dev, sent: list) -> None:
    """dev.set / request_spectrum / measure / monitor without a link: recorded in ``sent``; ``set`` applies the
    value like the device (settings + settingsChanged)."""
    async def _set(key, value):
        raw = str(int(value)) if isinstance(value, bool) else str(value)
        sent.append(("set", key, value))
        dev.settings[key] = raw
        dev.settingsChanged.emit({"changed": [key]})
        return {"re": "set", "ok": True, "key": key, "value": raw}

    async def _spec(slot):
        sent.append(("spec", slot))

    async def _measure():
        sent.append(("measure",))
        return {"re": "measure", "ok": True}

    async def _monitor(on):
        sent.append(("monitor", bool(on)))
        return {"re": "monitor", "ok": True}

    dev.set, dev.request_spectrum, dev.measure, dev.monitor = _set, _spec, _measure, _monitor


def add_settings(dev, descs: list, values: dict) -> None:
    for d in descs:
        dev.schema.append(d)
        dev.schema_by_key[d["key"]] = d
    dev.settings.update(values)
    dev.schemaChanged.emit(dev.schema)


def live(**over) -> dict:
    base = {"version": 1, "mode": 0, "flags": {"capturing": False, "hold": False}, "alarmLevel": 0, "uptimeS": 10,
            "captureCount": 1, "velRms": 0.8, "accRms": 0.06, "accPeak": 0.2, "crest": 3.5, "kurtosis": 3.1,
            "rpm": 1500.0, "speedConf": 0.95, "amp1x": 0.45, "amp2x": 0.07, "hfRms": 0.02, "xmicDbA": 70.0,
            "pdmDbA": 64.0, "tempC": 27.0, "humidity": 40.0, "pressureHpa": 1010.0, "battV": 4.0, "battPct": 80,
            "isoZone": 1, "topFault": 0, "topConf": 0, "health": 0, "sensorsPresent": 0x3F, "sensorsEnabled": 0x3F,
            "activeProfile": 0, "anomaly": None, "progress": None, "tiltPitch": 0.0, "tiltRoll": 0.0}
    base.update(over)
    lv = mp.decode_live(mp.encode_live(base))
    lv["receivedAt"] = time.time()
    return lv


# FEATURES of firmware 1.4.0: rows [rms, peak Hz, peak mm/s] per band and axis
BANDS_Z = [[0.020, 12.3, 0.015], [0.450, 24.6, 0.440], [0.070, 49.2, 0.066], [0.030, 73.8, 0.029],
           [0.370, 88.3, 0.365], [0.050, 300.0, 0.020]]
BANDS_X = [[0.010, 10.0, 0.008], [0.200, 24.6, 0.190], [0.150, 49.2, 0.140], [0.020, 73.8, 0.010],
           [0.100, 88.3, 0.090], [0.030, 280.0, 0.010]]
BANDS_Y = [[0.015, 11.0, 0.010], [0.300, 24.6, 0.290], [0.050, 49.2, 0.040], [0.025, 73.8, 0.020],
           [0.200, 88.3, 0.190], [0.040, 250.0, 0.015]]


def feat14(f1: float | None = 24.6, rows=None) -> dict:
    rows = rows or {"x": BANDS_X, "y": BANDS_Y, "z": BANDS_Z}
    return {"t": "features", "src": "adxl", "cid": 7, "fs": 800, "n": 2048, "df": 0.3906, "fmax": 360,
            "primary": "z", "axial": "x", "zone": "B", "overall": 0.8,
            "speed": {"hz": f1, "rpm": f1 * 60 if f1 else None, "conf": 0.95 if f1 else 0, "src": "auto"},
            "bands": {"edges": list(EDGES), "hiHz": 360.0, "f1": f1, "unit": "mm/s"},
            "axes": {a: {"velRms": 0.5, "bands": r if f1 else None,
                         "peaks": [[24.6, 0.44, 30.0], [88.3, 0.365, 40.0]]} for a, r in rows.items()},
            "receivedAt": time.time()}


def show(view, w: int = 1360, h: int = 2200) -> None:
    view.resize(w, h)
    view.show()
    view.is_shown = True
    view.on_show()
    view.redraw.now()


def hide(view) -> None:
    view.is_shown = False
    view.on_hide()
    view.hide()


async def settle(t: float = 0.2) -> None:
    await asyncio.sleep(t)


# ============================================================================ six bands ===
class TestBandsView(unittest.TestCase):
    def setUp(self):
        self.store, self.ctx = _qt.make_context()

    def test_view_class(self):
        from mmdesk.ui import icons
        from mmdesk.ui.views import VIEW_MODULES, bands
        cls = bands.VIEW
        self.assertEqual((cls.view_id, cls.title, cls.order), ("bands", "Six Bands", 25))
        self.assertIn(cls.icon, icons.names())
        self.assertIn("bands", VIEW_MODULES)

    def test_firmware_bands_units_axes_csv(self):
        """1.4.0 FEATURES carry the bands: the page shows the device's numbers exactly, in mm/s and in/s."""
        from mmdesk.ui.views import bands

        async def scenario():
            view = bands.VIEW(self.ctx)
            n, df = 1025, 0.390625
            vel = hann_lines_vel(n, df, {24.6: 0.44, 88.3: 0.365, 49.2: 0.066}, floor=0.002)
            dev = make_device(self.store, features={"adxl": feat14()}, live=live(rpm=1476.0),
                              spectra={"adxl_z": spectrum("adxl_z", df, vel_to_acc(vel, df), 24.6)})
            self.store.features.emit(dev.features["adxl"])          # history entry of capture 7
            show(view)
            await settle(0.3)
            view.redraw.now()
            m = view.model
            self.assertEqual(m["source"], "device")
            self.assertAlmostEqual(m["f1"], 24.6, places=6)
            self.assertFalse(m["no_speed"])
            self.assertFalse(view.warn.isVisibleTo(view))
            self.assertEqual([round(v, 6) for v in view.chart.values()[0]], [r[0] for r in BANDS_Z])
            self.assertIn("0.450", view.chart.label_texts())
            t = view.table
            self.assertEqual(t.rowCount(), 7)                      # six bands + the total
            self.assertEqual(t.cell_text(1, 0), "2 · 1X")
            self.assertEqual(t.cell_text(1, 1), "0.8-1.2X")
            self.assertEqual(t.cell_text(1, 2), "19.7–29.5")         # 0.8 * 24.6 .. 1.2 * 24.6 Hz
            self.assertEqual(t.cell_text(1, 3), "0.450")
            tot = math.sqrt(sum(r[0] ** 2 for r in BANDS_Z))
            self.assertEqual(t.cell_text(1, 4), f"{100 * 0.45 ** 2 / tot ** 2:.1f} %")
            self.assertEqual(t.cell_text(4, 5), "88.3")               # band 5's largest line
            self.assertEqual(t.cell_text(4, 6), f"{88.3 / 24.6:.2f}X")
            self.assertEqual(t.cell_text(4, 7), "0.365")
            self.assertIn("Looseness", t.cell_text(4, 8))
            self.assertEqual(t.cell_text(6, 3), units.fmt_sig(tot, 3))
            self.assertIn("1X = 24.60 Hz", view.speed_line.text())
            # the spectrum: band overlay with values, the band's largest lines labelled with frequency AND amplitude
            labels = [b["label"] for b in view.spec._overlay_defs]
            self.assertIn("1X 0.450 mm/s", labels)
            self.assertEqual(len(labels), 6)
            texts = view.spec.peak_label_texts()
            self.assertTrue(texts, "no peak labels on the band spectrum")
            self.assertTrue(all("Hz" in x and "mm/s" in x for x in texts), texts)
            self.assertTrue(any("0.440 mm/s" in x for x in texts), texts)
            # history: one capture with the device's band values
            self.assertEqual(len(view.history._rows), 1)
            self.assertEqual(view.history._rows[0][2], [r[0] for r in BANDS_Z])

            # unit switch: in/s everywhere
            self.store.prefs.set("units.vel", "in/s")
            await settle()
            view.redraw.now()
            self.assertEqual(view.cb_unit.currentData(), "in/s")
            self.assertEqual(t.horizontalHeaderItem(3).text(), "RMS (in/s)")
            self.assertEqual(t.cell_text(1, 3), units.fmt_sig(0.45 / 25.4, 3))
            self.assertAlmostEqual(view.chart.values()[0][1], 0.45 / 25.4, places=9)
            self.assertIn(f"1X {units.fmt_sig(0.45 / 25.4, 3)} in/s", [b["label"] for b in view.spec._overlay_defs])
            self.assertAlmostEqual(view.history._rows[0][2][1], 0.45 / 25.4, places=9)
            view.cb_unit.setCurrentIndex(view.cb_unit.findData("mm/s"))       # the page's own unit selector
            await settle()
            view.redraw.now()
            self.assertEqual(self.store.prefs.get("units.vel"), "mm/s")
            self.assertEqual(t.cell_text(1, 3), "0.450")

            # all axes: three series with a legend, per-axis columns
            view.cb_axis.setCurrentIndex(view.cb_axis.findData("all"))
            await settle()
            view.redraw.now()
            vals = view.chart.values()
            self.assertEqual(len(vals), 3)
            self.assertEqual([round(v, 6) for v in vals[0]], [r[0] for r in BANDS_X])   # x, y, z order
            self.assertTrue(view.legend.isVisibleTo(view))
            heads = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
            self.assertIn("X RMS (mm/s)", heads)
            self.assertIn("Z %", heads)
            self.assertEqual(t.cell_text(1, heads.index("Y RMS (mm/s)")), "0.300")
            self.assertIn("(Z)", t.cell_text(1, heads.index("Largest line (Hz · order · mm/s)")))

            # CSV: one row per axis and band, exact numbers
            path = os.path.join(tempfile.mkdtemp(prefix="mm-bands-"), "bands.csv")
            self.ctx.save_path = lambda caption, name, filters="": path
            view._on_csv()
            with open(path, encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
            self.assertEqual(rows[0][:4], ["sensor", "axis", "band", "name"])
            self.assertEqual(len(rows), 1 + 18)
            z1 = next(r for r in rows[1:] if r[1] == "z" and r[2] == "2")
            self.assertAlmostEqual(float(z1[rows[0].index("rms_mm/s")]), 0.45)
            self.assertAlmostEqual(float(z1[rows[0].index("lo_hz")]), 0.8 * 24.6)
            self.assertEqual(z1[rows[0].index("source")], "device")
            view.cb_axis.setCurrentIndex(view.cb_axis.findData("z"))
            for name in ("light", "dark"):
                from mmdesk.ui.theme import THEME
                THEME.apply(name)
                await settle(0.05)
                view.on_theme()
                view.redraw.now()
                view.grab()
            hide(view)

        with _ErrCapture() as cap:
            run(scenario(), 60)
        self.assertEqual(cap.tracebacks(), "")
        self.assertFalse([x for x in self.ctx.toasts if x[0] == "error"], self.ctx.toasts)

    def test_computed_from_spectrum(self):
        """Older firmware (no bands in FEATURES): computed from the acceleration spectrum; lines at 1X, 2X and 5X
        land in bands 2, 3 and 5 with their RMS."""
        from mmdesk.ui.views import bands

        async def scenario():
            view = bands.VIEW(self.ctx)
            n, df, f1 = 1025, 0.390625, 25.0                      # 1X, 2X and 5X on exact bins
            v1, v2, v5 = 0.5, 0.2, 0.3
            vel = hann_lines_vel(n, df, {f1: v1, 2 * f1: v2, 5 * f1: v5})
            acc = vel_to_acc(vel, df)
            f13 = {"t": "features", "src": "adxl", "cid": 3, "fs": 800, "n": 2048, "df": df, "primary": "z",
                   "speed": {"hz": f1, "rpm": 1500.0, "conf": 0.9, "src": "auto"}, "axes": {"z": {"velRms": 0.62}}}
            dev = make_device(self.store, features={"adxl": f13}, live=live(),
                              spectra={"adxl_z": spectrum("adxl_z", df, acc, f1, cid=3)})
            show(view)
            dev.spectrumReceived.emit(dev.spectra["adxl_z"])          # history: computed from this capture
            await settle(0.3)
            view.redraw.now()
            m = view.model
            self.assertEqual(m["source"], "computed")
            b = m["bands"]["z"]
            self.assertIsNotNone(b)
            self.assertAlmostEqual(m["f1"], f1, places=9)
            expect = [0.0, v1, v2, 0.0, v5, 0.0]
            for band, e in zip(b, expect):
                self.assertAlmostEqual(band.rms, e, places=9, msg=band.name)
            self.assertAlmostEqual(b[1].peak_hz, f1, places=6)
            self.assertAlmostEqual(b[2].peak_hz, 2 * f1, places=6)
            self.assertAlmostEqual(b[4].peak_hz, 5 * f1, places=6)
            self.assertAlmostEqual(b[4].peak_amp, v5, places=9)
            self.assertAlmostEqual(b[1].pct, 100 * v1 ** 2 / (v1 ** 2 + v2 ** 2 + v5 ** 2), places=6)
            t = view.table
            self.assertEqual(t.cell_text(1, 3), "0.500")
            self.assertEqual(t.cell_text(2, 3), "0.200")
            self.assertEqual(t.cell_text(4, 3), "0.300")
            self.assertEqual(t.cell_text(1, 2), "20.0–30.0")
            self.assertEqual(t.cell_text(4, 5), "125.0")
            self.assertEqual(t.cell_text(4, 6), "5.00X")
            self.assertIn("computed", view.src_chip.text())
            self.assertEqual(len(view.history._rows), 1)
            self.assertAlmostEqual(view.history._rows[0][2][1], v1, places=9)
            # edges follow the device's settings (band.e*): a wider 1X band takes the 2X line too
            dev.settings["band.e2"] = "2.5"
            dev.settingsChanged.emit({"changed": ["band.e2"]})
            await settle()
            view.redraw.now()
            b = view.model["bands"]["z"]
            self.assertAlmostEqual(b[1].rms, math.sqrt(v1 ** 2 + v2 ** 2), places=9)
            self.assertEqual(view.table.cell_text(1, 1), "0.8-2.2X")      # sorted edges: 0.8, 2.2, 2.5 ...
            hide(view)

        with _ErrCapture() as cap:
            run(scenario(), 40)
        self.assertEqual(cap.tracebacks(), "")

    def test_no_speed(self):
        """Without a running speed the bands are null: a warning points to Measurement setup ▸ Running speed."""
        from mmdesk.ui.views import bands

        async def scenario():
            view = bands.VIEW(self.ctx)
            n, df = 1025, 0.390625
            acc = vel_to_acc(hann_lines_vel(n, df, {25.0: 0.5}), df)
            dev = make_device(self.store, features={"adxl": feat14(None)}, live=live(rpm=None, speedConf=None),
                              spectra={"adxl_z": spectrum("adxl_z", df, acc, None)})
            show(view)
            await settle()
            view.redraw.now()
            self.assertTrue(view.model["no_speed"])
            self.assertTrue(view.warn.isVisibleTo(view))
            self.assertIn("Running speed", view.warn.text.text())
            self.assertIn("no running speed", view.speed_line.text())
            self.assertIn("No running speed", view.chart._empty.text())
            self.assertTrue(view.chart._empty.isVisibleTo(view))
            self.assertEqual(view.table.cell_text(1, 3), units.DASH)
            self.assertEqual(view.table.cell_text(1, 1), "0.8-1.2X")       # orders are known without a speed
            self.assertEqual(view.table.cell_text(1, 2), units.DASH)
            self.assertEqual(view.spec._overlay_defs, [])
            # a manual speed fixes it (Speed mode Manual + RPM): computed from the spectrum
            dev.settings.update({"m.speed": "1", "m.rpm": "1500"})
            dev.settingsChanged.emit({"changed": ["m.speed", "m.rpm"]})
            await settle()
            view.redraw.now()
            self.assertFalse(view.model["no_speed"])
            self.assertFalse(view.warn.isVisibleTo(view))
            self.assertAlmostEqual(view.model["bands"]["z"][1].rms, 0.5, places=9)
            self.assertIn("manual RPM setting", view.speed_line.text())
            # disconnected: empty states, no exceptions
            dev.is_connected = False
            dev.state = "disconnected"
            self.store.set_device(None)
            await settle()
            view.redraw.now()
            self.assertIn("Connect", view.chart._empty.text())
            hide(view)

        with _ErrCapture() as cap:
            run(scenario(), 30)
        self.assertEqual(cap.tracebacks(), "")

    def test_no_speed_offers_the_strongest_line_and_the_cursor_as_1x(self):
        """The user's case: the machine runs outside the Auto search window (1500 RPM +- 20 %), so the device finds
        no 1X. The page says where it looked, names the strongest line and sets it as 1X in one click."""
        from mmdesk.ui.views import bands

        async def scenario():
            view = bands.VIEW(self.ctx)
            n, df = 1025, 0.390625
            acc = vel_to_acc(hann_lines_vel(n, df, {48.83: 0.6, 146.5: 0.2}, floor=0.002), df)
            dev = make_device(self.store, features={"adxl": feat14(None)}, live=live(rpm=None, speedConf=None),
                              spectra={"adxl_z": spectrum("adxl_z", df, acc, None)})
            sent: list = []
            fake_io(dev, sent)
            show(view)
            await settle()
            view.redraw.now()
            self.assertTrue(view.model["no_speed"])
            f0 = view.model["strongest"][0]
            self.assertAlmostEqual(f0, 48.83, delta=df / 2)
            msg = view.warn.text.text()
            self.assertIn("between 1,200 and 1,800 RPM", msg)
            self.assertIn(f"{f0:.2f} Hz", msg)
            self.assertIn("Running speed", msg)
            self.assertTrue(view.btn_use_line.isEnabled())
            self.assertIn(f"{f0:.2f} Hz", view.btn_use_line.text())
            self.assertTrue(view.spec.peak_label_texts(), "no bands yet: the strongest lines are labelled")
            view._use_strongest()
            await settle(0.3)
            view.redraw.now()
            self.assertIn(("set", "m.rpm", round(f0 * 60)), sent)
            self.assertIn(("set", "m.speed", 1), sent)
            self.assertFalse(view.model["no_speed"])
            self.assertFalse(view.warn.isVisibleTo(view))
            b = view.model["bands"]["z"]
            self.assertAlmostEqual(b[1].rms, 0.6, delta=0.01)          # the 48.8 Hz line is now 1X ...
            self.assertAlmostEqual(b[3].rms, 0.2, delta=0.01)          # ... and 146.5 Hz its 3X
            self.assertIn("manual RPM setting", view.speed_line.text())
            # a pinned cursor works the same way
            self.assertFalse(view.btn_use_cursor.isEnabled())
            view.spec.pin(146.48)
            await settle(0.1)
            self.assertTrue(view.btn_use_cursor.isEnabled())
            fc = view._cursor_hz()
            view._use_cursor()
            await settle(0.3)
            self.assertIn(("set", "m.rpm", round(fc * 60)), sent)
            hide(view)

        with _ErrCapture() as cap:
            run(scenario(), 30)
        self.assertEqual(cap.tracebacks(), "")

    def test_both_accelerometers_side_by_side(self):
        """Both accelerometers at once: two bar series, a column group per sensor, one spectrum per sensor; the
        band chart and the spectrum share one row (both graphs visible together)."""
        from mmdesk.ui.views import bands

        async def scenario():
            view = bands.VIEW(self.ctx)
            n, df = 1025, 0.390625
            imu_z = [[round(r[0] * 0.5, 6), r[1], r[2] * 0.5] for r in BANDS_Z]
            fa = feat14()
            fi = feat14(rows={"x": BANDS_X, "y": BANDS_Y, "z": imu_z})
            fi["src"] = "imu"
            va = hann_lines_vel(n, df, {24.6: 0.44, 88.3: 0.365}, floor=0.002)
            vi = hann_lines_vel(n, df, {24.6: 0.22, 88.3: 0.18}, floor=0.002)
            make_device(self.store, features={"adxl": fa, "imu": fi}, live=live(rpm=1476.0),
                        spectra={"adxl_z": spectrum("adxl_z", df, vel_to_acc(va, df), 24.6, cid=7),
                                 "imu_z": spectrum("imu_z", df, vel_to_acc(vi, df), 24.6, cid=7)})
            show(view)
            view.cb_sensor.setCurrentIndex(view.cb_sensor.findData("both"))
            await settle()
            view.redraw.now()
            m = view.model
            self.assertEqual(m["series"], [("adxl", "z"), ("imu", "z")])
            self.assertEqual(set(m["bands"]), {"adxl_z", "imu_z"})
            vals = view.chart.values()
            self.assertEqual(len(vals), 2)
            self.assertEqual([round(v, 6) for v in vals[0]], [r[0] for r in BANDS_Z])
            self.assertEqual([round(v, 6) for v in vals[1]], [r[0] for r in imu_z])
            self.assertTrue(view.legend.isVisibleTo(view))
            t = view.table
            heads = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
            self.assertIn("ADXL345 Z RMS (mm/s)", heads)
            self.assertIn("IMU Z RMS (mm/s)", heads)
            self.assertEqual(t.cell_text(1, heads.index("IMU Z RMS (mm/s)")), "0.225")
            self.assertTrue(view.spec2.isVisibleTo(view))
            self.assertIsNotNone(m["spectrum"])
            self.assertIsNotNone(m["spectrum2"])
            self.assertEqual(m["spectrum2"]["slot"], "imu_z")
            self.assertEqual(len(view.csv_rows()), 1 + 12)
            # 'All axes' belongs to one sensor
            self.assertFalse(view.cb_axis.model().item(view.cb_axis.findData("all")).isEnabled())
            # both graphs in one row
            self.assertEqual(view.card_chart.geometry().top(), view.card_spec.geometry().top())
            self.assertLess(view.card_chart.geometry().right(), view.card_spec.geometry().left())
            view.cb_sensor.setCurrentIndex(view.cb_sensor.findData("imu"))
            await settle()
            view.redraw.now()
            self.assertFalse(view.spec2.isVisibleTo(view))
            self.assertEqual([round(v, 6) for v in view.chart.values()[0]], [r[0] for r in imu_z])
            hide(view)

        with _ErrCapture() as cap:
            run(scenario(), 30)
        self.assertEqual(cap.tracebacks(), "")

    def test_measurement_time_record_interval_and_averaged_bands(self):
        """Measurement time -> fft.avg captures (2048 samples at 800 Hz = 2.56 s each); a Measure of several
        captures is evaluated from the averaged spectrum; the record interval is mon.gap."""
        from mmdesk.ui.views import bands

        async def scenario():
            view = bands.VIEW(self.ctx)
            n, df = 1025, 0.390625
            spec = spectrum("adxl_z", df, vel_to_acc(hann_lines_vel(n, df, {24.6: 0.5}, floor=0.001), df), 24.6,
                            cid=7)
            spec.averages = 4
            dev = make_device(self.store, features={"adxl": feat14()}, live=live(rpm=1476.0),
                              spectra={"adxl_z": spec})
            add_settings(dev, [_desc("adxl.odr", "enum16", options=["400", "800", "1600"], values=[400, 800, 1600],
                                     unit="Hz", **{"def": 800}),
                               _desc("adxl.n", "enum16", options=["1024", "2048", "4096"], values=[1024, 2048, 4096],
                                     **{"def": 2048}),
                               _desc("mon.gap", "u16", min=0, max=3600, unit="s", **{"def": 0})],
                         {"adxl.odr": "800", "adxl.n": "2048", "mon.gap": "0"})
            sent: list = []
            fake_io(dev, sent)
            show(view)
            await settle()
            view.redraw.now()
            # a Measure of 4 captures: the bands of the averaged spectrum (FEATURES hold the last capture only)
            self.assertEqual(view.model["source"], "averaged")
            self.assertAlmostEqual(view.model["bands"]["z"][1].rms, 0.5, delta=0.01)
            self.assertIn("averaged over 4 captures", view.src_chip.text())
            # measurement time: 10 s -> 4 captures of 2.56 s
            self.assertIn("1 capture × 2.56 s", view.time_note.text())
            view.sp_time.setValue(10.0)
            view._on_time()
            await settle(0.3)
            view.redraw.now()
            self.assertIn(("set", "fft.avg", 4), sent)
            self.assertIn("4 captures × 2.56 s", view.time_note.text())
            self.assertAlmostEqual(view.sp_time.value(), 10.24, places=2)
            view.sp_time.setValue(100.0)                  # longer than 16 captures: the longest, with a hint
            view._on_time()
            await settle(0.3)
            self.assertIn(("set", "fft.avg", 16), sent)
            self.assertTrue(any("longest Measure" in msg for _k, msg in self.ctx.toasts), self.ctx.toasts)
            # record interval (mon.gap) and the recording state
            self.assertIsNotNone(view.f_gap.editor)
            view.f_gap.editor.setValue(30)
            view.f_gap.editor.editingFinished.emit()
            await settle(0.3)
            self.assertIn(("set", "mon.gap", 30), sent)
            dev.live = live(mode=1, progress=0.5)      # monitor
            dev.liveReceived.emit(dev.live)
            await settle()
            view.redraw.now()
            self.assertIn("then 30 s pause", view.status.text())
            self.assertIn("50 %", view.status.text())
            self.assertEqual(view.btn_record.text(), "Stop recording")
            view._on_record()
            await settle(0.2)
            self.assertIn(("monitor", False), sent)
            view._on_measure()
            await settle(0.2)
            self.assertIn(("measure",), sent)
            hide(view)

        with _ErrCapture() as cap:
            run(scenario(), 30)
        self.assertEqual(cap.tracebacks(), "")

    def test_spectra_are_fetched_after_each_analysis_over_bluetooth(self):
        """Bluetooth pushes only the ADXL345 Z spectrum: the page asks for the others after every analysis, and for
        a pushed one again when it did not arrive (lost frames)."""
        from mmdesk.ui.views import bands

        async def scenario():
            view = bands.VIEW(self.ctx)
            view._link_open = lambda d: True              # the fake link counts as open
            dev = make_device(self.store, features={"adxl": feat14()}, live=live(rpm=1476.0), spectra={})
            dev.subs = {"live", "diag", "features", "events", "spec:adxl_z"}
            sent: list = []
            fake_io(dev, sent)
            view.cb_sensor.setCurrentIndex(view.cb_sensor.findData("both"))
            show(view)
            await settle()
            self.assertIn(("spec", "imu_z"), sent)        # missing at the start: asked for
            sent.clear()
            fa, fi = feat14(), feat14()
            fa["cid"] = fi["cid"] = 9
            fi["src"] = "imu"
            dev.features.update({"adxl": fa, "imu": fi})
            self.store.features.emit(fa)
            self.store.features.emit(fi)
            await settle()
            self.assertIn(("spec", "imu_z"), sent)        # not pushed on this link: asked for at once
            self.assertNotIn(("spec", "adxl_z"), sent)    # pushed: not asked for ...
            self.assertIn("adxl_z", view._checks)
            view._checks["adxl_z"] = (9, 0.0)             # ... unless it has not arrived when due
            view._check_spectra()
            await settle()
            self.assertIn(("spec", "adxl_z"), sent)
            self.assertFalse(view._checks)
            hide(view)

        with _ErrCapture() as cap:
            run(scenario(), 30)
        self.assertEqual(cap.tracebacks(), "")

    def test_refresh_spectra_helper(self):
        """Vibration / Acoustic: a spectrum this link is not pushed is fetched again when it is older than the
        last analysis; pushed ones and current ones are left alone; missing ones only when asked to."""
        from mmdesk.ui.views import _shared as S
        sp = lambda slot, cid: spectrum(slot, 0.39, np.ones(64), 24.6, cid=cid)  # noqa: E731
        dev = make_device(self.store, spectra={"adxl_z": sp("adxl_z", 5), "imu_z": sp("imu_z", 5),
                                               "adxl_x": sp("adxl_x", 6)})
        type(dev.link).is_open = property(lambda _s: True)       # this test's own link class
        dev.subs = {"live", "features", "spec:adxl_z", "spec:adxl_env", "spec:xmic"}
        sent: list = []
        fake_io(dev, sent)
        coros: list = []

        class _View:
            ctx = self.ctx

            def run(self, coro, *_a, **_k):
                coros.append(coro)

        S.refresh_spectra(_View(), ["adxl_z", "imu_z", "adxl_x", "imu_x"], 6, missing=False)
        S.refresh_spectra(_View(), ["imu_x"], 6)
        for c in coros:
            run(c)
        self.assertEqual(sent, [("spec", "imu_z"), ("spec", "imu_x")])

    def test_simulator(self):
        """The firmware simulator end to end: bands from the device (1.4.0) or computed, history grows."""
        try:
            from mmdesk.sim import SimLink
        except Exception as e:  # pragma: no cover
            self.skipTest(f"simulator not available: {e}")
        from mmdesk.device import Device
        from mmdesk.ui.views import bands

        async def scenario():
            view = bands.VIEW(self.ctx)
            show(view)
            dev = Device(SimLink("misalignment", seed=3))
            self.store.set_device(dev)
            await dev.open()
            ok = await wait_until(lambda: isinstance(dev.features.get("adxl"), dict) and "adxl_z" in dev.spectra, 25)
            self.assertTrue(ok, "simulator sent no FEATURES / spectrum")
            await settle(0.5)
            view.redraw.now()
            self.assertIn(view.model["source"], ("device", "computed"))
            b = view.model["bands"]["z"]
            self.assertIsNotNone(b, "no bands from the simulator")
            self.assertTrue(all(x.rms is not None for x in b[1:5]))
            self.assertNotEqual(view.table.cell_text(1, 3), units.DASH)
            self.assertGreaterEqual(len(view.history._rows), 1)
            n0 = len(view.history._rows)
            await dev.measure()
            await wait_until(lambda: len(view.hist["adxl"]) > n0, 15)
            view.redraw.now()
            self.assertGreater(len(view.history._rows), n0 - 1)
            hide(view)
            await dev.close("test")
            await settle(0.2)

        with _ErrCapture() as cap:
            run(scenario(), 90)
        self.assertEqual(cap.tracebacks(), "")


# ======================================================================= cursor read-outs ===
def cursor_spectrum(n: int = 801, df: float = 0.5) -> np.ndarray:
    """g RMS per bin: 0.001 floor; 25 Hz 0.1, 50 Hz 0.05, 75 Hz 0.025 (harmonics); a 200 Hz carrier 0.08 with
    sidebands 175 / 225 Hz (0.02 / 0.04) and 150 / 250 Hz (0.01 / 0.01)."""
    v = np.full(n, 0.001)
    v[0] = 0.0
    for f, a in {25: 0.1, 50: 0.05, 75: 0.025, 200: 0.08, 175: 0.02, 225: 0.04, 150: 0.01, 250: 0.01}.items():
        v[int(round(f / df))] = a
    return v


class TestCursorReadouts(unittest.TestCase):
    def setUp(self):
        self.store, self.ctx = _qt.make_context()

    def test_readout_maths(self):
        from mmdesk.ui.views import _shared as S
        df = 0.5
        v = cursor_spectrum()
        f = np.arange(v.size) * df
        r = S.cursor_row(f, v, 25.0, 25.0)
        self.assertEqual((r["f"], r["amp"], r["bin"]), (25.0, 0.1, 50))
        self.assertAlmostEqual(r["order"], 1.0)
        self.assertAlmostEqual(r["cpm"], 1500.0)
        h = S.harmonic_table(f, v, 25.0, 10, 25.0)
        self.assertEqual([x["n"] for x in h], list(range(1, 11)))
        self.assertEqual([x["amp"] for x in h[:3]], [0.1, 0.05, 0.025])
        self.assertAlmostEqual(h[1]["pct"], 50.0)
        self.assertAlmostEqual(h[2]["db"], 20 * math.log10(0.25))
        self.assertEqual(h[7]["f"], 200.0)                       # 8X: the carrier line at 200 Hz
        h_off = S.harmonic_table(f, v, 25.2, 3, None)            # a cursor slightly off: the window finds the lines
        self.assertEqual([x["f"] for x in h_off], [25.0, 50.0, 75.0])
        sb = S.sideband_table(f, v, 200.0, 25.0, 5, 25.0)
        by_k = {x["k"]: x for x in sb}
        self.assertEqual(sorted(by_k), list(range(-5, 6)))
        self.assertEqual((by_k[-1]["f"], by_k[-1]["amp"]), (175.0, 0.02))
        self.assertEqual((by_k[1]["f"], by_k[1]["amp"]), (225.0, 0.04))
        self.assertAlmostEqual(by_k[1]["db"], 20 * math.log10(0.5))
        self.assertAlmostEqual(by_k[-2]["amp"], 0.01)
        self.assertIsNone(by_k[0]["db"])
        self.assertEqual(by_k[-5]["f"], 75.0)                    # 200 - 5 x 25 = the 75 Hz harmonic line
        self.assertEqual([x["k"] for x in S.sideband_table(f, v, 200.0, None)], [0])
        d = S.delta_table(f, v, 25.0, 75.0, 25.0)
        self.assertAlmostEqual(d["df"], 50.0)
        self.assertAlmostEqual(d["dorders"], 2.0)
        self.assertAlmostEqual(d["dcpm"], 3000.0)
        self.assertAlmostEqual(d["ratio"], 0.25)
        self.assertAlmostEqual(d["db"], 20 * math.log10(0.25))
        self.assertIsNone(S.delta_table(f, v, 25.0, None)["b"])
        self.assertIsNone(S.peak_in_window(f, v, 900.0, 2))       # outside the spectrum
        nanv = v.copy()
        nanv[:] = np.nan
        self.assertIsNone(S.cursor_row(f, nanv, 25.0))
        self.assertEqual(S.harmonic_table(f, v, 0.0), [])

    def test_vibration_page_cursors_and_labels(self):
        """The Vibration page: exact read-outs in the table for every cursor mode, peak labels with amplitude,
        detection (peak = RMS x sqrt 2), the six-band overlay and the Measurement setup window."""
        from mmdesk.ui.views import vibration

        async def scenario():
            self.store.prefs.set("vib.quant", "acc")
            self.store.prefs.set("vib.cursor", "single")
            self.store.prefs.set("vib.fmax", "0")
            view = vibration.VIEW(self.ctx)
            df = 0.5
            dev = make_device(self.store, live=live(), features={"adxl": feat14(25.0)},
                              spectra={"adxl_z": spectrum("adxl_z", df, cursor_spectrum(), 25.0)})
            show(view)
            await settle(0.3)
            view.redraw.now()
            p = view.main
            # single
            p.pin(25.0)
            r = view.readout_rows()
            self.assertEqual(r["mode"], "single")
            self.assertEqual(r["headers"][4], "Amplitude (g)")
            self.assertEqual(r["rows"][0], ["A", "25.00 Hz", "1,500", "1.000X", "0.1000", "1X"])
            self.assertTrue(view.cursor_table.isVisibleTo(view))
            self.assertEqual(view.cursor_table.cell_text(0, 4), "0.1000")
            self.assertIn("(pinned)", view.readout.text())
            # harmonic
            view.cb_cursor.setCurrentIndex(view.cb_cursor.findData("harmonic"))
            r = view.readout_rows()
            self.assertEqual(r["mode"], "harmonic")
            self.assertEqual(r["rows"][0][:5], ["1×", "25.00 Hz", "1.000X", "0.1000", "100.0 %"])
            self.assertEqual(r["rows"][1][:6], ["2×", "50.00 Hz", "2.000X", "0.05000", "50.0 %", "-6.0 dB"])
            self.assertEqual(r["rows"][2][4:6], ["25.0 %", "-12.0 dB"])
            self.assertEqual(len(p._cursor_harm), 9)                    # x2..x10 ticks
            # sideband: carrier 200 Hz, the next click on 225 Hz sets the spacing
            view.cb_cursor.setCurrentIndex(view.cb_cursor.findData("sideband"))
            self.assertTrue(view.sb_box.isVisibleTo(view))
            p.pin(200.0)
            p.click_at(225.0)
            self.assertAlmostEqual(p.sb_spacing, 25.0)
            self.assertAlmostEqual(view.sp_spacing.value(), 25.0)
            r = view.readout_rows()
            rows = {row[0]: row for row in r["rows"]}
            self.assertEqual(rows["Carrier"][1:4], ["200.00 Hz", "8.000X", "0.08000"])
            self.assertEqual(rows["+1"][1:5], ["225.00 Hz", "9.000X", "0.04000", "-6.0 dB"])
            self.assertEqual(rows["−1"][1:5], ["175.00 Hz", "7.000X", "0.02000", "-12.0 dB"])
            self.assertEqual(rows["+2"][3], "0.01000")
            self.assertEqual(len(p._cursor_harm), 10)                   # +-1 .. +-5 lines
            view._spacing_2lf()
            self.assertAlmostEqual(p.sb_spacing, 100.0)                  # 2 x 50 Hz line frequency
            view._spacing_1x()
            self.assertAlmostEqual(p.sb_spacing, 25.0)
            # delta: A at 25 Hz, B at 75 Hz
            view.cb_cursor.setCurrentIndex(view.cb_cursor.findData("delta"))
            p.pin(25.0)
            p.click_at(75.0)
            r = view.readout_rows()
            self.assertEqual([row[0] for row in r["rows"]], ["A", "B", "B − A"])
            self.assertEqual(r["rows"][2][1:4], ["+50.00 Hz", "+3,000", "+2.000X"])
            self.assertEqual(r["rows"][2][4], "×0.2500 (-12.04 dB)")
            p.click_at(75.0, near_b=True)                                # a click on B removes it
            self.assertIsNone(p.cursor_b_hz)
            # peak labels: frequency AND amplitude
            await settle(0.2)
            texts = p.peak_label_texts()
            self.assertTrue(texts, "no peak labels")
            self.assertTrue(all("Hz" in t and t.strip().endswith(" g") for t in texts), texts)
            self.assertIn("25.0 Hz\n0.100 g", texts)
            # detection: peak = RMS x sqrt 2 in the plot, the labels and the read-outs
            view.cb_det.setCurrentIndex(view.cb_det.findData("pk"))
            await settle()
            view.redraw.now()
            await settle(0.1)
            self.assertAlmostEqual(float(p._vals[50]), 0.1 * math.sqrt(2), places=12)
            self.assertIn("g pk", p._unit)
            self.assertEqual(view.readout_rows()["rows"][0][4], units.fmt_sig(0.1 * math.sqrt(2), 4))
            self.assertTrue(any(t.endswith("g pk") for t in p.peak_label_texts()), p.peak_label_texts())
            view.cb_det.setCurrentIndex(view.cb_det.findData("rms"))
            # velocity: the firmware peak list feeds the labels and the table (same numbers)
            view.cb_quant.setCurrentIndex(view.cb_quant.findData("vel"))
            await settle()
            view.redraw.now()
            await settle(0.1)
            self.assertEqual(view.table.item(0, 2).text(), "0.440")
            self.assertIn("24.6 Hz\n0.440 mm/s", p.peak_label_texts())
            # six-band overlay
            view.btn_bands.setChecked(True)
            await settle()
            view.redraw.now()
            self.assertIn("1X 0.450 mm/s", [b["label"] for b in p._overlay_defs])
            view.btn_bands.setChecked(False)
            await settle()
            view.redraw.now()
            self.assertEqual(p._overlay_defs, [])
            # Measurement setup: a non-modal window with the sensor / analysis / speed sections
            view._on_setup()
            dlg = getattr(view, "_mm_setup_dialog_adxl_imu_analysis_speed", None)
            self.assertIsNotNone(dlg)
            self.assertTrue(dlg.isVisible())
            dlg.close()
            # clear and copy
            view._on_clear_cursors()
            self.assertIsNone(p.cursor_hz)
            self.assertFalse(view.cursor_table.isVisibleTo(view))
            hide(view)
            dev.is_connected = False

        with _ErrCapture() as cap:
            run(scenario(), 40)
        self.assertEqual(cap.tracebacks(), "")
        self.assertFalse([x for x in self.ctx.toasts if x[0] == "error"], self.ctx.toasts)

    def test_acoustic_peak_labels_and_octaves(self):
        from mmdesk.device import Spectrum
        from mmdesk.ui.views import acoustic

        async def scenario():
            view = acoustic.VIEW(self.ctx)
            df = 5.0
            v = np.full(2049, 2e-3)
            v[0] = 0.0
            for fr, a in ((100.0, 0.05), (630.0, 0.02), (2350.0, 0.01)):
                v[int(round(fr / df))] = a
            sp = Spectrum(slot=mp.SLOTS.index("xmic"), slot_name="xmic", source=3, source_name="xmic", axis=None,
                          axis_name=None, kind=3, kind_name="audio", capture_id=1, df=df, speed_hz=24.6, averages=1,
                          values=v, unit="Pa", received_at=time.time())
            octs = [70.0, 72.0, 68.0, 67.0, 64.0, 63.0, 67.0, 64.0, None]
            make_device(self.store, live=live(), spectra={"xmic": sp},
                        features={"xmic": {"t": "features", "src": "xmic", "dba": 72.3, "dbspl": 78.0,
                                           "octaves": octs}})
            show(view)
            await settle(0.3)
            view.redraw.now()
            await settle(0.1)
            texts = view.spec.peak_label_texts()
            self.assertTrue(texts)
            self.assertTrue(all("Hz" in t and "dB SPL" in t for t in texts), texts)
            self.assertTrue(any(t.startswith("100.0 Hz") for t in texts), texts)
            ot = view.oct_table
            self.assertEqual(ot.cell_text(0, 1), "70.0")
            self.assertEqual(ot.cell_text(0, 9), units.DASH)
            self.assertEqual(ot.cell_text(1, 5), f"{64.0 + float(units.a_weight_db(1000.0)):.1f}")
            self.assertEqual(ot.cell_text(1, 1), f"{70.0 + float(units.a_weight_db(63.0)):.1f}")
            view._on_setup()
            dlg = getattr(view, "_mm_setup_dialog_xmic_pdm_analysis", None)
            self.assertIsNotNone(dlg)
            dlg.close()
            hide(view)

        with _ErrCapture() as cap:
            run(scenario(), 30)
        self.assertEqual(cap.tracebacks(), "")


if __name__ == "__main__":
    unittest.main()
