# SPDX-License-Identifier: MIT
"""Tests of the Automatic Diagnostic page (``mmdesk/ui/views/autodiag.py``).

* Synthetic: a real :class:`~mmdesk.device.Device` on an unopened link, fed with real protocol frames (HELLO with
  and without ``autodiag``, ``autodiag`` events, DIAG, LIVE), so ``dev.autodiag`` / ``dev.diag`` / ``dev.last_diag``
  and the store signals follow the production code paths: not connected, off, running (findings, badge, units,
  themes, missing values), stopped (last run greyed, badge cleared), older firmware, link states, setup choice and
  the "not assessable" actions.
* End to end with the firmware simulator (``Device(SimLink(...))``, skipped when its HELLO has no ``autodiag``):
  Start Auto -> findings and badge, Stop -> greyed / cleared; Machine details with a changed RPM (staged edit
  applied by Start); switching the setup while it runs; scenarios; Acknowledge; profile switch; the healthy
  baseline (moved here from the Machine page tests).

Any Python exception printed by a slot, a paint handler or a renderer fails the test.

    python -I desktop/tests/test_autodiag.py
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import time
import traceback
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DESKTOP = os.path.dirname(HERE)
for _p in (DESKTOP, os.path.join(os.path.dirname(DESKTOP), "tools"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

import _qt  # noqa: E402  (offscreen QApplication + one qasync loop)
from _qt import run, wait_until  # noqa: E402

from mmdesk import kb, units  # noqa: E402
from mmdesk.proto import mp  # noqa: E402

SCHEMA_PATH = os.path.join(DESKTOP, "mmdesk", "data", "fw_schema.json")
SENSORS = {"adxl": {"present": True, "enabled": True, "bus": "I2C 0x53"}, "imu": {"present": True, "enabled": True},
           "pdm": {"present": True, "enabled": True}, "xmic": {"present": True, "enabled": True},
           "env": {"present": True, "enabled": True}, "batt": {"present": True}}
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


# =============================================================================== helpers ===
class _ErrCapture:
    """Collects exceptions printed to stderr (Qt slot errors, the Coalescer's renderer guard) or reaching
    sys.excepthook while the page runs."""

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


async def settle(t: float = 0.12) -> None:
    await asyncio.sleep(t)


def live_obj(**over) -> dict:
    base = {"version": 1, "mode": 1, "flags": {"capturing": False, "hold": False, "alarmLatched": False,
                                               "xmicPlugged": True, "timeSynced": True},
            "alarmLevel": 0, "uptimeS": 120, "captureCount": 12, "velRms": 0.79, "accRms": 0.064, "accPeak": 0.256,
            "crest": 3.9, "kurtosis": 5.2, "rpm": 1480.0, "speedConf": 0.94, "amp1x": 0.45, "amp2x": 0.07,
            "hfRms": 0.02, "xmicDbA": 71.8, "pdmDbA": 64.0, "tempC": 27.4, "humidity": 42.0, "pressureHpa": 1013.0,
            "battV": 4.01, "battPct": 84, "isoZone": 1, "topFault": 0, "topConf": 0, "health": 0,
            "sensorsPresent": 0x3F, "sensorsEnabled": 0x3F, "activeProfile": 0, "anomaly": None, "progress": None,
            "tiltPitch": 1.0, "tiltRoll": -0.5}
    base.update(over)
    return base


class Feeder:
    """Real protocol frames into a Device (its parser, state and signals; nothing goes over a link)."""

    def __init__(self, dev) -> None:
        self.dev = dev
        self.seq = 0

    def frame(self, ftype: int, payload: bytes) -> None:
        self.dev._on_data(mp.build_frame(ftype, self.seq, payload))
        self.seq = (self.seq + 1) & 0xFF

    def hello(self, autodiag: dict | None, fw: str = "1.4.0") -> None:
        h = {"t": "hello", "proto": 1, "fw": fw, "name": "MachineMedic-TEST", "id": "TEST1",
             "profiles": ["Pump 1", "Fan 2", "Comp 3", "Machine 4"], "active": 0, "sensors": SENSORS}
        if autodiag is not None:
            h["autodiag"] = autodiag
        self.frame(mp.FT_HELLO, json.dumps(h).encode())

    def event(self, **ev) -> None:
        self.frame(mp.FT_EVENT, json.dumps(dict(ev, t="event")).encode())

    def autodiag(self, on: bool, setup: str = "auto") -> None:
        self.event(ev="autodiag", on=on, setup=setup)

    def diag(self, d: dict) -> None:
        self.frame(mp.FT_DIAG, json.dumps(d).encode())

    def live(self, **over) -> None:
        self.frame(mp.FT_LIVE, mp.encode_live(live_obj(**over)))


def load_schema() -> list[dict]:
    from mmdesk.device import normalize_descriptor
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        return [normalize_descriptor(d) for d in json.load(fh)]


def make_device(store, autodiag: dict | None = None, fw: str = "1.4.0"):
    """A Device on an unopened link, connected through real HELLO frames; ``autodiag`` None = older firmware."""
    from mmdesk.device import Device
    from mmdesk.links import Link
    from mmdesk.ui.views import _kit_b as kit

    class _NullLink(Link):
        kind = "sim"

    dev = Device(_NullLink())
    schema = load_schema()
    dev.schema = schema
    dev.schema_by_key = {d["key"]: d for d in schema}
    dev.settings = {d["key"]: kit.default_raw(d) for d in schema if kit.default_raw(d) is not None}
    dev.settings.update({"profile": "1", "m.brg": "2", "m.name": "Pump 1"})
    store.set_device(dev)
    feed = Feeder(dev)
    feed.hello(autodiag, fw)
    dev.is_connected = True
    dev.state = "connected"
    dev.stateChanged.emit("connected")
    dev.connected.emit({"hello": dev.hello, "reconnected": False})
    feed.live()
    return dev, feed


def show(v) -> None:
    v.resize(1250, 900)
    v.show()
    v.is_shown = True
    v.on_show()
    v.redraw.now()


def hide(v) -> None:
    v.is_shown = False
    v.on_hide()


def visible_cards(v) -> list[str]:
    return [v.find_lay.itemAt(i).widget().key for i in range(v.find_lay.count())
            if v.find_lay.itemAt(i).widget() is not None and v.find_lay.itemAt(i).widget().isVisibleTo(v)]


def na_texts(v) -> list[str]:
    from mmdesk.qt import QtWidgets
    return [lb.text() for lb in v.na_box.findChildren(QtWidgets.QLabel)]


# ========================================================================== synthetic ===
class TestAutoDiagSynthetic(unittest.TestCase):
    def setUp(self):
        self.store, self.ctx = _qt.make_context()
        self.badges: list[tuple] = []
        self.ctx.badgeChanged.connect(lambda vid, t, k: self.badges.append((vid, t, k)))
        self.navigated: list[str] = []
        self.ctx.navigateRequested.connect(self.navigated.append)
        self.confirms: list[str] = []
        self.ctx.confirm = lambda text, *a, **k: (self.confirms.append(text), True)[1]

    def make_view(self):
        from mmdesk.ui.views import autodiag
        return autodiag.VIEW(self.ctx)

    def test_view_class_and_registry(self):
        from mmdesk.ui import icons
        from mmdesk.ui.views import VIEW_MODULES, autodiag
        cls = autodiag.VIEW
        self.assertEqual((cls.view_id, cls.title, cls.icon, cls.order), ("autodiag", "Automatic Diagnostic",
                                                                         "diagnosis", 65))
        self.assertTrue(cls.subtitle)
        self.assertIn(cls.icon, icons.names())
        self.assertIn("autodiag", VIEW_MODULES)
        self.assertNotIn("diagnosis", VIEW_MODULES)
        self.assertFalse(os.path.exists(os.path.join(DESKTOP, "mmdesk", "ui", "views", "diagnosis.py")),
                         "the old Diagnosis page should be gone (its content lives in autodiag.py)")

    def test_not_connected_explains_both_modes(self):
        from mmdesk.ui.theme import THEME
        with _ErrCapture() as cap:
            v = self.make_view()
            show(v)
            self.assertEqual(v.st_badge.text(), "Not connected")
            self.assertIn("Connect a device", v.st_detail.text())
            self.assertFalse(v.mode_manual.isHidden() or v.mode_auto.isHidden())       # the two modes explained
            self.assertTrue(v.opts["auto"].isVisibleTo(v) and v.opts["profile"].isVisibleTo(v))
            self.assertFalse(v.opts["auto"].isEnabled() or v.opts["profile"].isEnabled())
            self.assertIn("don't know", v.opts["auto"].tag.text())
            self.assertFalse(v.btn_start.isEnabled())
            self.assertTrue(v.btn_stop.isHidden())
            self.assertTrue(v.res_empty.isVisibleTo(v))
            self.assertTrue(v.results_box.isHidden())
            self.assertIn("Connect", v.res_empty_text.text())
            self.assertIn("Connect a device", v.form_empty.text())
            for card in (v.card_alarms, v.card_baseline, v.card_thr, v.card_hist):
                self.assertTrue(card.isHidden())
            self.assertEqual(self.badges[-1], ("autodiag", "", ""))
            v._start()                                   # no device: a hint, no crash
            v._stop()
            v._on_profile_click("2")
            self.assertTrue(any("Connect" in m for _k, m in self.ctx.toasts))
            for name in ("light", "dark"):
                THEME.apply(name)
                v.on_theme()
                v.redraw.now()
                v.grab()
            hide(v)
        self.assertEqual(cap.tracebacks(), "")

    def test_off_running_stopped(self):
        """1.4.0: Off -> Running (Auto) -> results, badge, units, themes, missing values -> Stopped (greyed)."""
        from mmdesk.ui.theme import THEME

        async def scenario():
            v = self.make_view()
            show(v)
            dev, feed = make_device(self.store, {"on": False, "setup": "auto"})
            await settle()
            v.redraw.now()
            # ---- off: manual analysis
            self.assertEqual(dev.autodiag, {"supported": True, "on": False, "setup": "auto"})
            self.assertEqual(v.st_badge.text(), "Off")
            self.assertTrue(v.btn_start.isEnabled())
            self.assertEqual(v.btn_start.text(), "Start · Auto")
            self.assertTrue(v.btn_stop.isHidden())
            self.assertTrue(v.old_note.isHidden())
            self.assertEqual(v.res_empty_title.text(), "No results yet")
            self.assertTrue(v.btn_measure.isHidden())     # 1.4.0 off: a capture gives no diagnosis
            self.assertEqual(v.mode_manual_badge.text(), "active")
            self.assertTrue(v.mode_auto_badge.isHidden())
            self.assertIn("m.rpm", v.form.fields)
            self.assertEqual(v.form.fields["diag.auto"].title.text(), "Start at power-up")
            self.assertNotIn("diag.setup", v.form.fields)         # the setup cards are the selector
            self.assertIn("last Start (now: Auto)", v.opt_note.text())
            self.assertTrue(v.auto_box.isVisibleTo(v))           # Auto: no machine details asked
            self.assertTrue(v.sections["speed"].isHidden())
            self.assertFalse(v.sections["common"].isHidden())    # ISO class + line frequency: both setups
            self.assertEqual(self.badges[-1], ("autodiag", "", ""))
            self.assertIn("Alarms are raised only while Automatic Diagnostic runs", v.al_note.text())
            # ---- started (from the device or another link: the event)
            feed.autodiag(True, "auto")
            await settle()
            v.redraw.now()
            self.assertEqual(v.st_badge.text(), "Running")
            self.assertIn("Auto setup", v.st_title.text())
            self.assertIn("since", v.st_detail.text())
            self.assertFalse(v.btn_stop.isHidden())
            self.assertTrue(v.btn_start.isHidden())
            self.assertEqual(v.res_empty_title.text(), "Waiting for the first analysis")
            self.assertEqual(v.opts["auto"].badge.text(), "in use")
            self.assertFalse(v._details_open, "the setup details fold away while it runs")
            # ---- first analysis
            feed.diag(DIAG)
            await settle()
            v.redraw.now()
            v.grab()
            self.assertTrue(v.results_box.isVisibleTo(v))
            self.assertIsNone(v._fx)
            self.assertEqual(v.res_badge.text(), "Live")
            self.assertIn("capture #125", v.res_meta.text())
            self.assertEqual(visible_cards(v), ["bearing_outer", "mystery_rule", "bearing_wear"])   # severity first
            self.assertEqual(v.find_lay.itemAt(1).widget().name.text(), "Mystery rule")         # "warning" by name
            self.assertEqual(sum(r.isVisibleTo(v) for r in v.top_rows), 3)
            self.assertEqual(v.top_rows[0].name.text(), "Bearing outer race")                    # by confidence
            self.assertEqual(v.ring.value, 41)
            self.assertEqual(v.ring.caption, "Poor")
            self.assertIn("Alarm", v.health_sub.text())
            self.assertEqual(v.tiles["iso"].value.text(), "B")
            self.assertEqual(v.tiles["speed"].value.text(), "1,476")
            self.assertEqual(v.tiles["anom"].sub.text(), "no baseline yet")
            self.assertTrue(v.card_na.isVisibleTo(v))
            self.assertEqual(v.na_lay.count(), 3)
            texts = na_texts(v)
            self.assertTrue(any(t.startswith("Skipped in the Auto setup") and "gear teeth" in t for t in texts), texts)
            self.assertFalse(any(t.startswith("Skipped") and "pump" in t.lower() for t in texts))  # cavitation: no
            self.assertEqual(self.badges[-1], ("autodiag", "3", "alarm"))
            self.assertIn("1 analysis", v.st_detail.text())
            # knowledge-base section of the first card open, and it stays open across results
            first = v._cards["bearing_outer"]
            self.assertTrue(first.expanded)
            first.toggle.set_expanded(False, True)
            feed.diag(dict(DIAG, cid=126))
            await settle()
            v.redraw.now()
            self.assertFalse(v._cards["bearing_outer"].expanded)
            self.assertIn("2 analyses", v.st_detail.text())
            # ---- units and themes
            self.store.prefs.set("units.vel", "in/s")
            await settle()
            v.redraw.now()
            self.assertIn("in/s", v.tiles["iso"].sub.text())
            for name in ("light", "dark"):
                THEME.apply(name)
                await settle(0.05)
                v.on_theme()
                v.redraw.now()
                v.grab()
            # ---- healthy analysis: banner, badge cleared, cards hidden but kept
            feed.diag(dict(DIAG, cid=127, findings=[], na=[]))
            await settle()
            v.redraw.now()
            self.assertTrue(v.healthy.isVisibleTo(v))
            self.assertTrue(v.top_healthy.isVisibleTo(v))
            self.assertEqual(visible_cards(v), [])
            self.assertEqual(self.badges[-1], ("autodiag", "", ""))
            self.assertFalse(v.card_na.isVisibleTo(v))
            # ---- missing values everywhere: em dashes, no exceptions
            feed.diag({"t": "diag", "findings": None, "na": None, "iso": None, "speed": None, "health": None})
            feed.live(velRms=None, alarmLevel=3, anomaly=None, flags={"alarmLatched": True})
            await settle()
            v._live_at = 0.0
            v.redraw.now()
            v.grab()
            self.assertEqual(v.tiles["iso"].value.text(), units.DASH)
            self.assertEqual(v.tiles["speed"].value.text(), units.DASH)
            self.assertIsNone(v.ring.value)
            self.assertTrue(v.top_empty.isVisibleTo(v))
            # alarm state from LIVE while it runs
            v.render_alarms()
            self.assertEqual(v.al_badge.text(), "Alarm")
            self.assertIn("acknowledge", v.al_text.text())
            self.assertTrue(v.btn_ack.isEnabled())
            # ---- a run with findings, then stopped: the last run stays, greyed; the badge is cleared
            feed.diag(dict(DIAG, cid=130))
            await settle()
            self.assertEqual(self.badges[-1], ("autodiag", "3", "alarm"))
            feed.autodiag(False, "auto")
            await settle()
            v.redraw.now()
            v.grab()
            self.assertIsNone(dev.diag)
            self.assertEqual(dev.last_diag["cid"], 130)
            self.assertEqual(v.st_badge.text(), "Off")
            self.assertIn("Stopped at", v.st_detail.text())
            self.assertEqual(self.badges[-1], ("autodiag", "", ""))
            self.assertIsNotNone(v._fx, "the last run is greyed")
            self.assertEqual(v.res_badge.text(), "Last run")
            self.assertIn("not updated", v.res_meta.text())
            self.assertEqual(visible_cards(v), ["bearing_outer", "mystery_rule", "bearing_wear"])
            self.assertTrue(v._details_open, "the setup details open again once it stopped")
            self.assertEqual(v.al_badge.text(), "OK")                  # no alarms in manual analysis
            self.assertFalse(v.btn_ack.isEnabled())
            # history: one point per analysis of the session, the line breaks at the stop
            v.render_history()
            hist = list(v._hist)
            self.assertEqual([h for _t, h, _a in hist[:3]], [41.0, 41.0, 41.0])
            self.assertTrue(all(x != x for x in hist[-1][1:]), "no break after the stop")    # NaN
            self.assertIn("One point per analysis", v.hist_note.text())
            # ---- started again: fresh run, greying removed, old results not shown as live
            feed.autodiag(True, "profile")
            await settle()
            v.redraw.now()
            self.assertIsNone(v._fx)
            self.assertEqual(v.res_empty_title.text(), "Waiting for the first analysis")
            self.assertEqual(v.setup, "profile")
            self.assertIn("Machine details setup", v.st_title.text())
            self.assertIn("0 analyses", v.st_detail.text())
            hide(v)

        with _ErrCapture() as cap:
            run(scenario(), 60)
        self.assertEqual(cap.tracebacks(), "")

    def test_old_firmware_always_diagnoses(self):
        async def scenario():
            v = self.make_view()
            show(v)
            dev, feed = make_device(self.store, None, fw="1.3.0")
            await settle()
            v.redraw.now()
            self.assertEqual(dev.autodiag, {"supported": False, "on": True, "setup": "profile"})
            self.assertEqual(v.st_badge.text(), "Always on")
            self.assertTrue(v.old_note.isVisibleTo(v))
            self.assertIn("1.4.0", v.old_note_text.text())
            self.assertIn("1.3.0", v.old_note_text.text())
            self.assertTrue(v.btn_start.isHidden())
            self.assertFalse(v.btn_stop.isHidden())
            self.assertFalse(v.btn_stop.isEnabled())
            self.assertFalse(v.opts["auto"].isEnabled())
            self.assertTrue(v.opts["profile"].isEnabled())
            self.assertIn("1.4.0", v.opts["auto"].note.text())
            self.assertEqual(v.setup, "profile")
            v._pick_setup("auto")                         # refused: this firmware has no Auto setup
            self.assertEqual(v.setup, "profile")
            self.assertEqual(v.res_empty_title.text(), "No diagnosis yet")
            self.assertTrue(v.btn_measure.isVisibleTo(v))  # it diagnoses each capture: measure once
            self.assertEqual(v.form.fields["diag.auto"].title.text(),           # no 1.4.0 wording: its own label
                             dev.schema_by_key["diag.auto"]["label"])
            self.assertTrue(v.opt_note.isHidden())
            feed.diag(DIAG)
            await settle()
            v.redraw.now()
            v.grab()
            self.assertTrue(v.btn_measure.isHidden())
            self.assertEqual(v.res_badge.text(), "Live")
            self.assertIsNone(v._fx)
            self.assertEqual(len(visible_cards(v)), 3)
            self.assertEqual(self.badges[-1], ("autodiag", "3", "alarm"))
            self.assertFalse(any(t.startswith("Skipped in the Auto setup") for t in na_texts(v)))
            self.assertIn("checks the alarms after every capture", v.al_note.text())
            v._start()
            v._stop()
            self.assertEqual(sum("1.4.0" in m for k, m in self.ctx.toasts if k == "warn"), 2)
            # link lost: the results stay, greyed; the badge is cleared
            dev.is_connected = False
            dev.state = "reconnecting"
            dev.stateChanged.emit("reconnecting")
            await settle()
            v.redraw.now()
            self.assertEqual(v.st_badge.text(), "Reconnecting…")
            self.assertIsNotNone(v._fx)
            self.assertIn("not connected", v.res_meta.text())
            self.assertEqual(self.badges[-1], ("autodiag", "", ""))
            # device gone
            self.store.set_device(None)
            await settle()
            v.redraw.now()
            v.grab()
            self.assertEqual(v.st_badge.text(), "Not connected")
            self.assertTrue(v.results_box.isHidden())
            hide(v)

        with _ErrCapture() as cap:
            run(scenario(), 30)
        self.assertEqual(cap.tracebacks(), "")

    def test_setup_choice_and_not_assessable_actions(self):
        async def scenario():
            v = self.make_view()
            show(v)
            dev, feed = make_device(self.store, {"on": True, "setup": "auto"})
            feed.diag(dict(DIAG, na=["bearing_outer", "anomaly", "resonance", "gear_mesh"]))
            await settle()
            v.redraw.now()
            self.assertEqual(v.setup, "auto")
            self.assertTrue(v._since_joined, "it was running when the page saw the device connect")
            self.assertIn("already running", v.st_detail.text())
            # the Machine details choice shows the editor; while running it offers to switch
            v._pick_setup("profile")
            await settle()
            self.assertTrue(v._details_open)
            for sid in ("machine", "speed", "drive", "bearing"):
                self.assertFalse(v.sections[sid].isHidden(), sid)
            self.assertTrue(v.auto_box.isHidden())
            self.assertFalse(v.btn_switch.isHidden())
            self.assertEqual(v.btn_switch.text(), "Switch to Machine details")
            self.assertTrue(v.geo.isHidden())             # a library bearing: no custom geometry
            v.form.stage("m.brg", "1")
            self.assertFalse(v.geo.isHidden())
            v.form.revert()
            v._pick_setup("auto")
            self.assertTrue(v.btn_switch.isHidden())
            self.assertTrue(v.sections["bearing"].isHidden())
            # "Select bearing" on a bearing rule skipped by Auto: Machine details, the bearing field
            rows = {}
            from mmdesk.qt import QtWidgets
            for b in v.na_box.findChildren(QtWidgets.QPushButton):
                rows[b.text()] = b
            self.assertIn("Select bearing", rows)
            rows["Select bearing"].click()
            await settle()
            self.assertEqual(v.setup, "profile")
            self.assertFalse(v.sections["bearing"].isHidden())
            self.assertIsNone(v._pending_focus)           # focused / scrolled to the field
            # anomaly: the baseline card on this page; resonance: the bump test on the Machine page
            rows["Learn baseline"].click()
            rows["Open bump test"].click()
            self.assertEqual(self.navigated, ["machine"])
            # the staged details are summarised while the editor is folded
            v.form.stage("m.rpm", "1800")
            v._set_details_expanded(False)
            v.redraw.now()
            self.assertIn("1800 RPM", v.details_summary.text())
            self.assertFalse(v.apply_bar.isHidden())
            self.assertEqual(v.ab_badge.text(), "1 unapplied change")
            self.assertEqual(v.ab_text.text(), "Profile 1")
            v.form.stage("al.buzzer", "1")
            self.assertEqual(v.ab_text.text(), "Profile 1 and device settings")
            v.form.stage("m.rpm", "abc")
            self.assertIn("invalid", v.ab_text.text())
            v._start_with("profile")                      # invalid staged value: not started
            self.assertTrue(any("invalid" in m for k, m in self.ctx.toasts if k == "warn"))
            v.form.revert()
            self.assertTrue(v.apply_bar.isHidden())
            # dims follow the choices
            v.form.stage("m.speed", "1")
            self.assertIsNotNone(v.form.fields["m.rpmtol"]._dim)
            self.assertIn("exact", v.speed_note.text())
            self.assertIsNotNone(v.form.fields["m.velw"]._dim, "ISO zone mode ignores the custom velocity limits")
            v.form.stage("m.alarm", "1")
            self.assertIsNone(v.form.fields["m.velw"]._dim)
            v.form.revert()
            # matrix: built on demand
            v._toggle_matrix()
            self.assertEqual(v.btn_matrix.text(), "Hide")
            self.assertGreater(v.matrix_grid.count(), len(kb.MATRIX_ROWS))
            v._toggle_matrix()
            v.grab()
            hide(v)

        with _ErrCapture() as cap:
            run(scenario(), 30)
        self.assertEqual(cap.tracebacks(), "")

    def test_hidden_page_keeps_the_badge(self):
        async def scenario():
            v = self.make_view()                          # never shown
            dev, feed = make_device(self.store, {"on": True, "setup": "profile"})
            feed.diag(DIAG)
            await settle()
            self.assertEqual(self.badges[-1], ("autodiag", "3", "alarm"))
            self.assertIn("findings", v.redraw.dirty)
            self.assertEqual(v._cards, {})                # nothing rendered while hidden
            show(v)                                        # shown: catches up at once
            self.assertEqual(len(visible_cards(v)), 3)
            feed.autodiag(False, "profile")
            await settle()
            self.assertEqual(self.badges[-1], ("autodiag", "", ""))
            hide(v)

        with _ErrCapture() as cap:
            run(scenario(), 20)
        self.assertEqual(cap.tracebacks(), "")


# ========================================================================== simulator ===
class _SimPageTest(unittest.TestCase):
    """The page with a connected simulator; ``self.v`` the view, ``self.dev`` the device, ``self.ctx.toasts``."""

    SCENARIO = "bearing_outer"

    def setUp(self):
        _qt.qt_app()
        self.cap = _ErrCapture().__enter__()
        try:
            from mmdesk.device import Device
            from mmdesk.sim import SimLink
        except Exception as e:  # pragma: no cover - the simulator is optional
            self.cap.__exit__(None, None, None)
            self.skipTest(f"simulator not available: {e}")
        self.store, self.ctx = _qt.make_context()
        self.confirms: list[str] = []
        self.ctx.confirm = lambda text, *a, **k: (self.confirms.append(text), True)[1]
        self.badges: list[tuple] = []
        self.ctx.badgeChanged.connect(lambda vid, t, k: self.badges.append((vid, t, k)))
        self.dev = Device(SimLink(self.SCENARIO, seed=7))
        self.store.set_device(self.dev)
        run(self.dev.open(), 20)
        if "autodiag" not in (self.dev.hello or {}):
            run(self.dev.close("test"), 10)
            self.cap.__exit__(None, None, None)
            self.skipTest("the simulator does not implement Automatic Diagnostic yet (no 'autodiag' in its HELLO)")
        from mmdesk.ui.views import autodiag
        self.v = autodiag.VIEW(self.ctx)
        self.v.resize(1250, 900)
        self.v.show()
        self.v.is_shown = True
        self.v.on_show()
        self.pump(0.3)

    def tearDown(self):
        try:
            self.v.grab()
            if self.dev.is_connected:
                run(self.dev.close("test"), 10)
            self.v.is_shown = False
            self.v.on_hide()
            self.v.hide()
            self.v.deleteLater()
            self.pump(0.1)
        finally:
            self.cap.__exit__(None, None, None)
        tb = self.cap.tracebacks()
        self.assertEqual(tb, "", "exceptions while the page ran:\n" + tb[-6000:])

    # helpers ------------------------------------------------------------------
    def pump(self, seconds: float = 0.05) -> None:
        run(asyncio.sleep(seconds), seconds + 10)

    def until(self, pred, timeout: float = 10.0, msg: str = "") -> None:
        ok = run(wait_until(pred, timeout), timeout + 10)
        self.assertTrue(ok, msg or "condition not met in time")

    def has_toast(self, text: str, kind: str | None = None) -> bool:
        return any(text in m for k, m in self.ctx.toasts if kind is None or k == kind)

    def start(self, setup: str) -> None:
        v = self.v
        v._pick_setup(setup)
        v._start()
        self.until(lambda: self.dev.autodiag.get("on") and self.dev.autodiag.get("setup") == setup, 10,
                   f"Automatic Diagnostic ({setup}) did not start")
        self.until(lambda: self.dev.diag is not None, 25, "no analysis after Start")
        self.pump(0.2)
        v.redraw.now()


class TestAutoDiagSimulator(_SimPageTest):
    def test_start_auto_findings_badge_then_stop(self):
        v, dev = self.v, self.dev
        self.assertEqual(v.st_badge.text(), "Off")
        self.assertIsNone(dev.diag, "manual analysis by default: no DIAG")
        self.assertEqual(v.setup, "auto")
        self.start("auto")
        self.assertTrue(self.has_toast("Automatic Diagnostic started (Auto setup)", "ok"), self.ctx.toasts)
        self.assertEqual(v.st_badge.text(), "Running")
        self.assertEqual(v.res_badge.text(), "Live")
        keys = [f.get("f") for f in (dev.diag.get("findings") or [])]
        self.assertEqual(sorted(visible_cards(v)), sorted(set(keys)))
        self.assertEqual(self.badges[-1][:2], ("autodiag", str(len(set(keys))) if keys else ""))
        self.assertNotIn("bearing_outer", keys, "Auto skips the rules that need the bearing")
        self.assertTrue(any(t.startswith("Skipped in the Auto setup") and "bearing" in t for t in na_texts(v)))
        self.assertEqual(v.tiles["iso"].value.text(), dev.diag["iso"]["zone"])
        # stop: findings cleared on the device, last run greyed here, badge cleared, no more DIAG
        v._stop()
        self.until(lambda: not dev.autodiag.get("on"), 10, "did not stop")
        self.pump(0.2)
        v.redraw.now()
        self.assertTrue(self.has_toast("Automatic Diagnostic stopped", "ok"))
        self.assertIsNone(dev.diag)
        self.assertEqual(v.st_badge.text(), "Off")
        self.assertIsNotNone(v._fx)
        self.assertEqual(v.res_badge.text(), "Last run")
        self.assertEqual(self.badges[-1], ("autodiag", "", ""))
        cid = dev.last_diag.get("cid")
        self.pump(3.0)
        self.assertEqual(dev.last_diag.get("cid"), cid, "a DIAG arrived after the stop")

    def test_machine_details_with_changed_rpm(self):
        v, dev = self.v, self.dev
        v._pick_setup("profile")
        self.assertFalse(v.sections["speed"].isHidden())
        f = v.form.fields["m.rpm"]
        f.input.setText("1800")
        f._user_input()
        self.assertEqual(v.form.pending, {"m.rpm": "1800"})
        self.assertFalse(v.apply_bar.isHidden())
        self.start("profile")
        self.assertTrue(any("Apply 1 unapplied change" in c for c in self.confirms), self.confirms)
        self.assertEqual(dev.settings.get("m.rpm"), "1800")
        self.assertEqual(v.form.pending, {})
        self.assertTrue(v.apply_bar.isHidden())
        self.assertTrue(self.has_toast("Automatic Diagnostic started (Machine details setup)", "ok"))
        self.assertIn("Machine details setup", v.st_title.text())
        self.assertAlmostEqual(dev.diag["speed"]["rpm"], 1800, delta=30)
        self.assertAlmostEqual(float(v.tiles["speed"].value.text().replace(",", "")), 1800, delta=30)
        self.assertIn("bearing_outer", visible_cards(v))
        self.assertEqual(v.opts["profile"].badge.text(), "in use")
        v._set_details_expanded(False)
        v.redraw.now()
        self.assertIn("1800 RPM", v.details_summary.text())

    def test_switch_setup_while_running_and_scenarios(self):
        v, dev = self.v, self.dev
        self.start("auto")
        v._pick_setup("profile")
        self.assertFalse(v.btn_switch.isHidden())
        v._switch_setup()
        self.until(lambda: dev.autodiag.get("setup") == "profile", 10, "setup not switched")
        self.assertTrue(dev.autodiag.get("on"))
        self.until(lambda: self.has_toast("now uses the Machine details setup", "ok"), 5)
        self.pump(0.1)
        v.redraw.now()
        self.assertTrue(v.btn_switch.isHidden())
        for sc in ("cavitation", "healthy"):
            cid = (dev.diag or {}).get("cid")
            dev.link.set_scenario(sc)
            self.until(lambda: dev.diag is not None and dev.diag.get("cid") != cid, 25, f"no new DIAG for {sc}")
            self.pump(0.3)
            v.redraw.now()
            v.grab()
            found = [f.get("f") for f in (dev.diag.get("findings") or [])]
            self.assertEqual(sorted(visible_cards(v)), sorted(set(found)), sc)
            self.assertEqual(v.healthy.isVisibleTo(v), not found, sc)
            self.assertEqual(self.badges[-1][1], str(len(set(found))) if found else "", sc)

    def test_alarm_and_acknowledge(self):
        v, dev = self.v, self.dev
        self.start("profile")                       # bearing_outer: an alarm-level finding

        def ack_ready() -> bool:
            v.render_alarms()
            return v.btn_ack.isEnabled()

        self.until(ack_ready, 20, "no alarm to acknowledge")
        self.assertIn(v.al_badge.text(), ("Warning", "Alarm"))
        v._ack()
        self.until(lambda: self.has_toast("Alarm acknowledged"), 10, "no acknowledge reply")
        self.until(lambda: not ((dev.live or {}).get("flags") or {}).get("alarmLatched"), 10, "alarm still latched")

    def test_profile_switch(self):
        v, dev = self.v, self.dev
        self.assertTrue(v.prof_buttons["0"].isChecked())
        self.assertTrue(v.prof_buttons["0"].text().startswith("1 · "))
        v.form.stage("m.rpm", "2000")
        v._on_profile_click("1")
        self.assertTrue(any("Discard 1 unapplied change" in c for c in self.confirms))
        self.until(lambda: v._active_profile() == 1, 10, "profile 2 not active")
        self.until(lambda: self.has_toast("Profile 2 active", "ok"), 5)
        self.assertEqual(v.form.pending, {})
        v.redraw.now()
        self.assertTrue(v.prof_buttons["1"].isChecked())
        self.assertIn("profile 2", v.prof_hint.text())
        self.assertIn("PROFILE 2", v.card_thr.title_label.text())
        v._on_profile_click("0")
        self.until(lambda: v._active_profile() == 0, 10)

    def test_baseline_learn_and_clear(self):
        """Moved here from the Machine page tests (the baseline belongs to the Automatic Diagnostic)."""
        v = self.v
        self.until(lambda: v.baseline["valid"] is not None, 5, "baseline status not read")
        v.bl_n.setValue(3)
        v._learn_baseline()
        self.assertTrue(v.baseline["learning"])
        self.assertFalse(v.bl_cancel.isHidden())
        self.assertFalse(v.bl_learn.isEnabled())
        self.until(lambda: (v.baseline["count"] or 0) >= 1, 15, "no baseline progress event")
        self.assertFalse(v.bl_prog.isHidden())
        self.assertIn("of 3", v.bl_prog_text.text())
        self.until(lambda: v.baseline["valid"] is True and not v.baseline["learning"], 30, "baseline not learned")
        self.assertTrue(self.has_toast("Baseline learned from 3 captures", "ok"), self.ctx.toasts)
        self.assertTrue(v.bl_prog.isHidden())
        status = dict(v.bl_status.items)["Status"]
        self.assertEqual(status.text(), "learned")
        v._clear_baseline()
        self.assertTrue(any("Delete the learned baseline of profile 1" in c for c in self.confirms))
        self.until(lambda: self.has_toast("Baseline cleared", "ok"), 10)
        self.assertIs(v.baseline["valid"], False)
        r = run(self.dev.baseline("status"))
        self.assertFalse(r.get("valid"))

    def test_disconnect_keeps_the_last_run(self):
        v, dev = self.v, self.dev
        self.start("auto")
        run(dev.close("test"), 10)
        self.pump(0.2)
        v.redraw.now()
        self.assertEqual(v.st_badge.text(), "Disconnected")
        self.assertIsNotNone(v._fx)
        self.assertIn("not connected", v.res_meta.text())
        self.assertEqual(self.badges[-1], ("autodiag", "", ""))
        self.assertFalse(v.btn_stop.isEnabled())
        self.assertFalse(v.opts["auto"].isEnabled())


if __name__ == "__main__":
    unittest.main()
