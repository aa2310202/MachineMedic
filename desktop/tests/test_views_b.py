# SPDX-License-Identifier: MIT
"""End-to-end tests of the Trends, Machine and Calibration pages against the simulator.

Each test builds the page with a Store + AppContext, connects ``Device(SimLink(...))`` (real protocol path, real
time), drives the page through its slots as a user would (dialogs answered by stubs) and checks the UI state,
the device state and the toasts.  Any Python exception printed by a slot or a paint handler fails the test.

Run:  python -I desktop/tests/test_views_b.py
"""
from __future__ import annotations

import asyncio
import csv
import io
import os
import sys
import tempfile
import time
import traceback
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.dirname(_HERE), os.path.join(os.path.dirname(os.path.dirname(_HERE)), "tools")):
    if _p not in sys.path:                    # tests/, desktop/ (mmdesk) and tools/ (mmproto); also under python -I
        sys.path.insert(0, _p)
import _qt  # noqa: E402  (offscreen QApplication + one qasync loop)
from _qt import run, wait_until  # noqa: E402


class _ErrCapture:
    """Collects exceptions that reach sys.excepthook or are printed to stderr (Qt slots, paint handlers)."""

    def __init__(self) -> None:
        self.buf = io.StringIO()

    def __enter__(self):
        self._hook, self._err = sys.excepthook, sys.stderr
        sys.excepthook = lambda t, v, tb: traceback.print_exception(t, v, tb, file=self.buf)
        sys.stderr = _Tee(self._err, self.buf)
        return self

    def __exit__(self, *exc):
        sys.excepthook, sys.stderr = self._hook, self._err
        return False

    def tracebacks(self) -> str:
        text = self.buf.getvalue()
        return text if "Traceback" in text else ""


class _Tee:
    def __init__(self, a, b) -> None:
        self.a, self.b = a, b

    def write(self, s):
        self.b.write(s)
        return self.a.write(s)

    def flush(self):
        self.a.flush()


class _PageTest(unittest.TestCase):
    """A page with a connected simulator; ``self.v`` the view, ``self.dev`` the device, ``self.ctx.toasts``."""

    VIEW_MODULE = ""
    SCENARIO = "bearing_outer"

    def setUp(self):
        _qt.qt_app()
        self.cap = _ErrCapture().__enter__()
        from mmdesk.device import Device
        from mmdesk.sim import SimLink
        self.store, self.ctx = _qt.make_context()
        self.confirms: list[str] = []
        self.ctx.confirm = lambda text, *a, **k: (self.confirms.append(text), True)[1]
        self.dev = Device(SimLink(self.SCENARIO, seed=7))
        self.store.set_device(self.dev)
        run(self.dev.open(), 20)
        mod = __import__(f"mmdesk.ui.views.{self.VIEW_MODULE}", fromlist=["VIEW"])
        self.v = mod.VIEW(self.ctx)
        self.v.resize(1200, 900)
        self.v.show()
        self.v.is_shown = True
        self.v.on_show()
        self.pump(0.3)

    def tearDown(self):
        try:
            self.v.grab()                       # one full paint of the final state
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

    def toast_texts(self, kind: str | None = None) -> list[str]:
        return [m for k, m in self.ctx.toasts if kind is None or k == kind]

    def has_toast(self, text: str, kind: str | None = None) -> bool:
        return any(text in m for m in self.toast_texts(kind))


def kit_same(v, key: str, want: str) -> bool:
    from mmdesk.ui.views import _kit_b as k
    return k.same_raw(v.form.descriptor(key), v.form.current(key), want)


# ================================================================== trends ===
class TestTrends(_PageTest):
    VIEW_MODULE = "trends"

    def chart(self, key):
        return next(c for m, c, _card, _stat in self.v.charts if m.key == key)

    def test_session_then_device_log_download_export(self):
        v = self.v
        # this session: the live stream fills the charts (throttled redraw)
        self.until(lambda: len(self.store.live_history) >= 2, 10, "no live data")
        v.refresh()
        self.assertEqual(v.source, "session")
        self.assertTrue(self.chart("velRms").has_data())
        self.assertIn("live samples from this session", v.summary.text())
        self.assertFalse(v.btn_dl.isVisible())
        # device log: nothing downloaded yet
        v._set_source("device")
        self.assertIn("has not been downloaded yet", v.summary.text())
        self.assertFalse(self.chart("velRms").has_data())
        self.assertTrue(v.btn_dl.isVisible() and v.btn_dl.isEnabled())
        # download with progress
        v._on_download()
        self.assertTrue(v.busy)
        self.assertEqual(v.btn_dl.text(), "Cancel download")
        self.assertFalse(v.btn_clear.isEnabled())
        self.assertFalse(v.prog_box.isHidden())
        self.until(lambda: not v.busy, 30, "download did not finish")
        # the device may log a new record meanwhile: compare with what the download announced
        done = [m for m in self.toast_texts("ok") if m.startswith("Downloaded ")]
        self.assertEqual(len(done), 1, self.ctx.toasts)
        total = int(done[0].split()[1])
        self.assertGreaterEqual(total, 1008)            # the demo log: 7 days of 10-minute records
        self.assertEqual(len(v.log), total)
        self.assertEqual([r["index"] for r in v.log], list(range(total)))
        self.assertTrue(v.prog_box.isHidden())
        self.assertEqual(v.btn_dl.text(), "Download log")
        self.assertIn(f"{total} of {total} records shown", v.summary.text())
        vel = self.chart("velRms")
        self.assertTrue(vel.has_data())
        self.assertTrue(vel._time_mode, "timed records use the date axis")
        self.assertTrue(vel._limits, "the ISO zone limits of the active profile are drawn")
        for key in ("accRms", "kurtosis", "crest", "rpm", "amp1x", "amp2x", "micDbA", "tempC", "health", "anomaly"):
            self.assertTrue(self.chart(key).has_data(), key)
        # the faulty scenario degrades into alarm: onset markers + the alarm table
        self.assertTrue(vel._marks)
        self.assertGreater(v.alarm_table.row_count, 0)
        self.assertLessEqual(v.alarm_table.row_count, 12)
        self.assertFalse(v.alarm_table.isHidden())
        # filters: the demo log holds one profile and one point; a filter value without records falls back to all
        self.assertEqual(v.cb_profile.count(), 2)
        self.assertTrue(v.cb_profile.itemText(1).startswith("Profile 1"))
        v._on_filter("profile", 0)
        self.assertIn(f"{total} of {total} records shown", v.summary.text())
        self.assertEqual(v.cb_profile.currentData(), 0)
        v._on_filter("profile", 3)
        self.assertEqual(v.profile, "all")
        # CSV export
        path = os.path.join(tempfile.mkdtemp(prefix="mm-trends-"), "trend.csv")
        self.ctx.save_path = lambda *a, **k: path
        v._on_export()
        self.assertTrue(self.has_toast("Exported", "ok"))
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        from mmdesk.proto import mp
        from mmdesk.ui.views.trends import CSV_COLUMNS
        self.assertEqual(rows[0], CSV_COLUMNS)
        self.assertTrue(set(mp.TREND_COLUMNS) <= set(rows[0]) and "time_iso" in rows[0])
        self.assertEqual(len(rows) - 1, total)
        i_alarm, i_iso, i_vel = rows[0].index("alarm"), rows[0].index("time_iso"), rows[0].index("velRms")
        self.assertTrue(all(r[i_alarm] in ("0", "1") for r in rows[1:]))
        self.assertTrue(rows[1][i_iso].endswith("Z"))
        self.assertGreater(float(rows[-1][i_vel]), 0)

    def test_cancel_download_keeps_records(self):
        v = self.v
        v._set_source("device")
        orig = self.dev.log_get
        texts = []

        async def log_get(*a, **k):                   # the user clicks "Cancel download" during the first page
            if not v._cancel:
                v._on_download()
                texts.append(v.btn_dl.text())
            return await orig(*a, **k)

        self.dev.log_get = log_get
        v._on_download()
        self.until(lambda: not v.busy, 30)
        self.assertEqual(texts, ["Cancelling…"])
        self.assertTrue(self.has_toast("Download canceled - kept 64 records.", "warn"), self.ctx.toasts)
        self.assertEqual(len(v.log), 64)
        self.assertIn(f"64 of 64 records shown", v.summary.text())

    def test_log_now_and_clear(self):
        v = self.v
        v._set_source("device")
        v._on_download()
        self.until(lambda: not v.busy, 30)
        n = len(v.log)
        v._on_log_now()
        self.until(lambda: len(v.log) == n + 1, 10, "the new record was not appended")
        self.assertTrue(self.has_toast("Trend record written", "ok"))
        self.assertTrue(v.log[-1].get("manual"))
        v._on_clear()
        self.assertTrue(any("Erase the trend log" in c for c in self.confirms))
        self.until(lambda: self.has_toast("Device log cleared.", "ok"), 10)
        self.assertEqual(v.log, [])
        self.assertEqual(int(run(self.dev.log_count())["count"]), 0)
        self.assertIn("has not been downloaded yet", v.summary.text())

    def test_untimed_records_use_record_numbers_and_units(self):
        v = self.v
        v._set_source("device")
        base = {"profile": 0, "point": 1, "level": 0, "alarm": False, "accRms": 0.1, "kurtosis": 3.0, "crest": 3.2,
                "rpm": 1480, "amp1x": 1.0, "amp2x": 0.2, "micDbA": 70.0, "tempC": 25.0, "health": 90, "anomaly": 1.0,
                "topFaultKey": "none", "topConf": 0}
        recs = []
        for i in range(20):
            r = dict(base, index=i, time=1000 + 60 * i, timeValid=i >= 5, velRms=2.0 + 0.1 * i)
            if i == 15:
                r.update(alarm=True, level=3, topFaultKey="bearing_outer")
            recs.append(r)
        v.log, v.loaded_at = recs, time.time()
        v.refresh()
        vel = self.chart("velRms")
        self.assertFalse(vel._time_mode, "records without a clock: the x axis is the record number")
        self.assertEqual(list(vel._x[:3]), [1.0, 2.0, 3.0])
        self.assertIn("record number", v.summary.text())
        self.assertEqual(v.alarm_table.row_count, 1)
        self.assertEqual(vel._marks, [15])
        # point filter: the m.point option name
        self.assertEqual(v.cb_point.count(), 2)
        self.assertEqual(v.cb_point.itemText(1), self.dev.schema_by_key["m.point"]["options"][1])
        # display units: in/s and °F
        self.ctx.prefs.set("units.vel", "in/s")
        self.ctx.prefs.set("units.temp", "°F")
        v.refresh()
        _m, vel, card, stat = next(x for x in v.charts if x[0].key == "velRms")
        self.assertIn("in/s", card.title_label.text())
        self.assertAlmostEqual(float(vel._y[0]), 2.0 / 25.4, places=6)
        temp = self.chart("tempC")
        self.assertAlmostEqual(float(temp._y[0]), 77.0, places=4)
        self.assertTrue(stat.text().startswith("last "))


# ================================================================= machine ===
class TestMachine(_PageTest):
    VIEW_MODULE = "machine"

    def setUp(self):
        super().setUp()
        self.until(lambda: "m.rpm" in self.v.form.fields, 10, "profile editor not built")

    def type_into(self, key: str, text: str) -> None:
        f = self.v.form.fields[key]
        if hasattr(f.input, "setText"):
            f.input.setText(text)
        f._user_input()

    def test_editor_stage_validate_apply_revert(self):
        v, f = self.v, self.v.form
        self.assertFalse(v.editor_box.isHidden())
        self.assertTrue(v.editor_empty.isHidden())
        for k in ("m.name", "m.type", "m.point", "m.speed", "m.iso", "m.alarm", "m.velw"):
            self.assertIn(k, f.fields)
        self.assertTrue({"m.brg", "m.brg.n"} <= set(f.fields))          # bearing fields share the form
        self.assertTrue(v.apply_bar.isHidden())
        self.type_into("m.rpm", "2950")
        self.assertEqual(f.pending, {"m.rpm": "2950"})
        self.assertFalse(v.apply_bar.isHidden())
        self.assertEqual(v.ab_badge.text(), "1 unapplied change")
        self.assertTrue(f.fields["m.rpm"].badges["edited"].isVisibleTo(f.fields["m.rpm"]))
        # an invalid value blocks Apply and shows its error
        self.type_into("m.teeth", "abc")
        self.assertIn("not a number", f.fields["m.teeth"].err.text())
        self.assertFalse(v.btn_apply.isEnabled())
        self.assertIn("invalid", v.ab_text.text())
        self.type_into("m.teeth", "0")                 # back to the device value = no edit
        self.assertNotIn("m.teeth", f.pending)
        self.assertTrue(v.btn_apply.isEnabled())
        # dimmed settings follow the mode
        self.assertIsNotNone(f.fields["m.velw"]._dim, "ISO mode ignores the custom velocity limits")
        f.stage("m.alarm", "1")
        self.assertIsNone(f.fields["m.velw"]._dim)
        f.unstage("m.alarm")
        # apply
        v._apply()
        self.until(lambda: not f.pending and not f.busy, 10)
        self.assertEqual(self.dev.settings.get("m.rpm"), "2950")
        self.assertTrue(self.has_toast("Profile 1: 1 setting(s) applied", "ok"), self.ctx.toasts)
        self.assertTrue(v.apply_bar.isHidden())
        # revert
        self.type_into("m.blades", "6")
        self.assertIn("Blade pass (6)", [x["name"] for x in v._forcing_list()])
        v.form.revert()
        self.assertEqual(f.pending, {})
        self.assertEqual(f.fields["m.blades"].get_raw(), "0")

    def test_device_rejects_a_value(self):
        v, f = self.v, self.v.form
        f.stage("m.name", "x" * 15)                    # valid here, the device takes it
        f.stage("m.rpm", "10")                         # below the minimum -> stays staged with its error
        self.assertIn("minimum", f.fields["m.rpm"].err.text())
        f.unstage("m.rpm")
        v._apply()
        self.until(lambda: not f.pending and not f.busy, 10)
        self.assertEqual(self.dev.settings.get("m.name"), "x" * 15)

    def test_profile_switch(self):
        v = self.v
        self.assertTrue(v.profile_buttons[0].active)
        self.type_into("m.rpm", "2000")
        v._switch_profile(1)
        self.assertTrue(any("Discard 1 unapplied change" in c for c in self.confirms))
        self.until(lambda: v._active_profile() == 1, 10, "profile 2 not active")
        self.until(lambda: self.has_toast("Profile 2 active", "ok"), 5)
        self.assertEqual(v.form.pending, {})
        self.assertTrue(v.profile_buttons[1].active and not v.profile_buttons[0].active)
        self.assertIn("profile 2", v.profile_hint.text())
        v._switch_profile(0)
        self.until(lambda: v._active_profile() == 0, 10)

    def test_bearing_calculator_and_forcing(self):
        from mmdesk.ui.views.machine import bearing_orders, ref_geometry
        g = ref_geometry("6205-2RS SKF")
        self.assertEqual((g["n"], g["d"], g["D"]), (9, 7.94, 39.04))
        o = bearing_orders(9, 7.94, 39.04, 0)
        self.assertAlmostEqual(o["bpfo"], 3.585, places=3)
        self.assertAlmostEqual(o["bpfi"], 5.415, places=3)
        self.assertAlmostEqual(o["bsf"], 2.357, places=3)
        self.assertAlmostEqual(o["ftf"], 0.398, places=3)
        self.assertIsNone(bearing_orders(2, 7.94, 39.04, 0))
        self.assertEqual(ref_geometry("6304 NSK")["src"].split()[0], "NSK")
        v = self.v
        b = v._current_bearing()
        self.assertTrue(b["library"])
        self.assertEqual(v.brg_table.row_count, 5)
        self.assertFalse(v.brg_ref.isHidden())
        # a typed speed drives the calculators
        v.rpm_input.setText("1800")
        v._on_rpm_typed("1800")
        self.assertEqual(v.rpm_mode, "manual")
        self.assertAlmostEqual(v._calc_rpm(), 1800.0)
        lst = {x["name"]: x for x in v._forcing_list()}
        self.assertAlmostEqual(lst["BPFO"]["f"], o["bpfo"] * 30, places=6)
        self.assertAlmostEqual(lst["1X running speed"]["f"], 30.0)
        self.assertIn("2× line frequency", lst)
        self.assertFalse(v.btn_rpm_auto.isHidden())
        v._rpm_auto()
        self.assertEqual(v.rpm_mode, "auto")
        # copy the library geometry to a custom bearing (staged)
        v._copy_geo()
        self.assertEqual(v.form.pending.get("m.brg"), "1")
        for k, want in (("m.brg.n", "9"), ("m.brg.d", "7.94"), ("m.brg.pd", "39.04"), ("m.brg.ang", "0")):
            self.assertTrue(kit_same(v, k, want), k)   # staged, or already the device's value
        self.assertTrue(v._current_bearing()["custom"])
        self.assertFalse(v.geo_box.isHidden())
        v.form.stage("m.brg.n", "2")                   # impossible geometry
        self.assertIsNone(v._current_bearing()["orders"])
        self.assertIn("valid geometry", v.brg_note.text())
        v.form.revert()
        # ISO helper: "Use" stages the class
        v.form.stage("m.iso", "2")
        self.assertEqual(v.form.pending.get("m.iso"), "2")
        v.form.revert()

    def test_bump_test_result_table_and_cache(self):
        v = self.v
        v.b_hits.setValue(2)
        v._start_bump()
        self.assertTrue(any("switched off" in c for c in self.confirms))
        self.assertTrue(v.bump["running"])
        self.assertFalse(v.b_state.isHidden())
        self.assertIn("Tap 1 of 2", v.b_step.text())
        self.until(lambda: v.bump["hits"] >= 1, 10, "no bump event")
        self.until(lambda: v.bump["result"] is not None, 15, "no bump result")
        freqs = [x["f"] for x in v.bump["result"]["freqs"]]
        self.assertEqual(len(freqs), 2)
        self.assertTrue(self.has_toast("Bump test: 2 natural frequencies found", "ok"), self.ctx.toasts)
        self.assertFalse(v.bump["running"])
        self.assertTrue(v.b_state.isHidden())
        self.assertEqual(v.b_table.row_count, 2)
        self.assertEqual(len(v.reso.nat), 2)
        self.assertIn("Result from", v.b_meta.text())
        cached = self.ctx.prefs.get(v._bump_cache_key())
        self.assertEqual([x["f"] for x in cached["freqs"]], freqs)
        self.assertIn("Bump test: lowest natural frequency", v.iso_rigid.text())
        # a fresh page for the same device and profile finds the cached result
        from mmdesk.ui.views.machine import MachineView
        v2 = MachineView(self.ctx)
        self.assertEqual([x["f"] for x in v2.bump["result"]["freqs"]], freqs)
        v2.deleteLater()

    def test_bump_cancel(self):
        v = self.v
        v.b_hits.setValue(5)
        v._start_bump()
        self.until(lambda: v.bump["hits"] >= 1, 10)
        v._cancel_task()
        self.until(lambda: not v.bump["running"], 10)
        self.pump(0.5)
        self.assertFalse(v.bump["running"])
        self.assertIsNone(v.bump["result"])
        self.assertTrue(v.b_start.isEnabled())


class TestMachineOffline(unittest.TestCase):
    def test_not_connected_state(self):
        with _ErrCapture() as cap:
            store, ctx = _qt.make_context()
            from mmdesk.ui.views.machine import MachineView
            v = MachineView(ctx)
            v.resize(1200, 900)
            v.show()
            v.is_shown = True
            v.on_show()
            v.grab()
            self.assertFalse(v.editor_empty.isHidden())
            self.assertEqual(v.ee_title.text(), "Not connected")
            self.assertTrue(all(not b.isEnabled() for b in v.profile_buttons))
            self.assertFalse(v.b_start.isEnabled())
            self.assertIn("Connect a device", v.profile_hint.text())
            v.deleteLater()
        self.assertEqual(cap.tracebacks(), "")


# ============================================================= calibration ===
class TestCalibration(_PageTest):
    VIEW_MODULE = "calibration"

    def setUp(self):
        super().setUp()
        self.until(lambda: self.v.list_source == "device", 10, "cal list not loaded")

    def test_list_and_value_wizard(self):
        v = self.v
        self.assertEqual(len(v.wizards), 7)
        self.assertEqual(set(v._tiles), {"adxl_flat", "adxl_6pt", "imu_flat", "xmic_spl", "pdm_spl", "battery",
                                         "adxl_ref"})
        self.assertTrue(v.run_card.isHidden())
        v._start_wizard("xmic_spl")
        self.until(lambda: v.cal and v.cal["needsValue"] and not v.cal["busy"], 10, "wizard did not start")
        self.assertFalse(v.run_card.isHidden())
        self.assertEqual(v.value_input.text(), "94")
        self.assertIn("40", v.value_range.text())
        self.assertEqual(v.btn_confirm.text().replace("&&", "&"), "Confirm & finish")
        self.until(lambda: not v.live_wrap.isHidden(), 5, "the live dB(A) reading is shown")
        self.assertIn("dB(A)", v.live_value.text())
        tile = v._tiles["xmic_spl"]
        self.assertEqual(tile._mm_btn.text(), "Running…")
        self.assertFalse(v._tiles["battery"]._mm_btn.isEnabled())
        # validation before sending
        v.value_input.setText("")
        v._confirm()
        self.assertTrue(self.has_toast("Enter the reference value first", "warn"))
        v.value_input.setText("200")
        v._confirm()
        self.assertTrue(self.has_toast("Value must be between 40 and 130", "warn"))
        self.assertFalse(v.cal["busy"])
        v.value_input.setText("94")
        v._confirm()
        self.assertTrue(v.cal["busy"])
        self.assertFalse(v.busy_box.isHidden())
        self.until(lambda: v.cal and v.cal["done"], 10, "wizard did not finish")
        self.assertTrue(v.cal["ok"])
        self.assertTrue(self.has_toast("Calibration finished", "ok"), self.ctx.toasts)
        self.assertFalse(v.result_box.isHidden())
        self.assertEqual(v.result_badge.text(), "Calibration saved")
        self.assertIn("Ext mic", v.result_text.text())
        self.assertEqual(v.run_step.text(), "finished")
        v._set_state(None)                              # Close
        self.assertTrue(v.run_card.isHidden())
        self.assertTrue(v._tiles["battery"]._mm_btn.isEnabled())

    def test_six_point_steps_and_cancel(self):
        v = self.v
        v._start_wizard("adxl_6pt")
        self.until(lambda: v.cal and v.cal["steps"] == 6 and not v.cal["busy"], 10)
        self.assertEqual(v.run_step.text(), "step 1 of 6")
        self.assertTrue(v.value_row.isHidden())
        self.until(lambda: "Tilt" in v.live_name.text(), 5, "the live tilt reading is shown")
        v._confirm()
        self.until(lambda: v.cal and v.cal["step"] == 1 and not v.cal["busy"], 10, "no step 2")
        self.assertEqual(v.run_step.text(), "step 2 of 6")
        self.assertEqual((v.step_bar.steps, v.step_bar.step), (6, 1))
        self.assertIn("Got", v.prompt.text())
        v._cancel_wizard()
        self.until(lambda: self.has_toast("Calibration cancelled", "info"), 10)
        self.pump(0.5)                                  # the device's final "Cancelled" state must not re-open it
        self.assertIsNone(v.cal)
        self.assertTrue(v.run_card.isHidden())
        self.assertFalse(any("Calibration failed" in m for m in self.toast_texts()))
        self.assertEqual(run(self.dev.cal("status")).get("active"), False)

    def test_wizard_started_on_the_device(self):
        v = self.v
        run(self.dev.cal("start", "imu_flat"))         # as if started from the device menu
        self.until(lambda: v.cal is not None and v.cal["type"] == "imu_flat", 10, "runner did not follow")
        self.assertFalse(v.run_card.isHidden())
        self.assertIn("IMU", v.run_card.title_label.text().upper())
        run(self.dev.cal("confirm"))
        self.until(lambda: v.cal and v.cal["done"], 10)
        self.assertTrue(v.cal["ok"])

    def test_values_table_and_editor(self):
        v = self.v
        keys = [d["key"] for d in v._cal_descriptors()]
        self.assertIn("cal.batt", keys)
        self.assertEqual(v.val_table.row_count, len(keys))
        self.assertTrue(v.edit_toggle.isEnabled())
        v._toggle_edit()
        self.assertTrue(v.editing)
        self.assertEqual(set(v.edit_form.fields), set(keys))
        f = v.edit_form.fields["cal.batt"]
        f.input.setText("2.031")
        f._user_input()
        self.assertEqual(v.btn_e_apply.text(), "Apply (1)")
        v._apply_edit()
        self.assertTrue(any("Write 1 calibration value" in c for c in self.confirms))
        self.until(lambda: not v.edit_form.pending and not v.edit_form.busy, 10)
        self.assertEqual(self.dev.settings.get("cal.batt"), "2.031")
        self.assertTrue(self.has_toast("1 calibration value(s) written", "ok"))
        row = next(r for r in v.val_table._body.findChildren(type(v.result_badge)) if r.text() == "calibrated")
        self.assertIsNotNone(row)
        v._stage_defaults()
        self.assertEqual(v.edit_form.pending.get("cal.batt"), "2")
        v._toggle_edit()                                # closing the editor drops the staged edits
        self.assertFalse(v.editing)
        self.assertEqual(v.edit_form.pending, {})


class TestCalibrationOffline(unittest.TestCase):
    def test_not_connected_state(self):
        with _ErrCapture() as cap:
            store, ctx = _qt.make_context()
            from mmdesk.ui.views.calibration import CAL_KEYS, CalibrationView
            v = CalibrationView(ctx)
            v.resize(1200, 900)
            v.show()
            v.is_shown = True
            v.on_show()
            v.grab()
            self.assertEqual(list(v._tiles), CAL_KEYS)
            self.assertTrue(all(not t._mm_btn.isEnabled() for t in v._tiles.values()))
            self.assertIn("Connect the device", v.wiz_note.text())
            self.assertEqual(v.val_empty.text(), "Not connected.")
            v.deleteLater()
        self.assertEqual(cap.tracebacks(), "")


# ====================================================== protocol helpers ===
class TestHelpers(unittest.TestCase):
    def test_cal_state_normalisation(self):
        from mmdesk.ui.views.calibration import norm_state, parse_list, rejected
        st = norm_state({"ev": "cal", "type": 1, "step": 2, "steps": 6, "prompt": "p", "busy": False, "done": False})
        self.assertEqual((st["type"], st["step"], st["steps"], st["active"]), ("adxl_6pt", 2, 6, True))
        st = norm_state({"re": "cal", "ok": True, "passed": False, "done": True, "type": "battery", "result": "x"})
        self.assertFalse(st["ok"])
        self.assertIsNone(norm_state({"re": "cal", "ok": True, "active": False}))
        st = norm_state({"type": "xmic_spl", "needsValue": True, "valueLabel": "Ref", "valueMin": 40, "valueMax": 130,
                         "valueDefault": 94, "valueStep": 0.5, "prompt": "q"})
        self.assertEqual((st["vmin"], st["vmax"], st["vdef"], st["vstep"]), (40.0, 130.0, 94.0, 0.5))
        self.assertEqual(parse_list({"types": ["adxl_flat", {"key": "battery", "name": "Batt"}, 2]}),
                         [{"key": "adxl_flat", "name": None}, {"key": "battery", "name": "Batt"},
                          {"key": "imu_flat", "name": None}])
        self.assertIsNone(parse_list({"ok": True}))
        self.assertTrue(rejected({"accepted": False}))
        self.assertFalse(rejected({"accepted": True, "ok": False, "err": "Cancelled"}))
        self.assertTrue(rejected({"ok": False, "err": "Busy"}))

    def test_bump_parsing(self):
        from mmdesk.ui.views.machine import parse_bump
        r = parse_bump({"hits": 5, "freqs": [112.3, 37.4]})
        self.assertEqual([x["f"] for x in r["freqs"]], [37.4, 112.3])
        r = parse_bump({"freqs": [[37.4, 0.2, 3.1], {"f": 50, "amp": 0.1, "damping": 2}]})
        self.assertEqual((r["freqs"][0]["amp"], r["freqs"][0]["damp"], r["freqs"][1]["damp"]), (0.2, 3.1, 2.0))
        self.assertEqual(parse_bump({"freqs": [], "done": True})["freqs"], [])

    def test_schema_helpers(self):
        from mmdesk.ui.views import _kit_b as k
        f = {"key": "m.rpm", "type": "float", "dec": 0, "min": 30, "max": 60000, "unit": "RPM", "def": 1480}
        self.assertTrue(k.same_raw(f, "1480", "1480.2"))
        self.assertFalse(k.same_raw(f, "1480", ""))
        self.assertEqual(k.validate(f, "10"), "minimum 30")
        self.assertEqual(k.validate(f, "x"), "not a number")
        self.assertEqual(k.validate({"type": "u8", "min": 0, "max": 64}, "1.5"), "whole numbers only")
        self.assertEqual(k.validate({"type": "string", "max": 15}, "x" * 16), "at most 15 characters")
        e16 = {"type": "enum16", "options": ["50", "60"], "values": [50, 60], "unit": "Hz"}
        self.assertEqual(k.format_raw(e16, "60"), "60 Hz")
        self.assertEqual(k.format_raw({"type": "enum", "options": ["Auto", "Manual"]}, "1"), "Manual")
        self.assertEqual(k.format_raw({"type": "bool"}, "1"), "On")
        self.assertEqual(k.default_raw(f), "1480")
        self.assertEqual(k.range_text(f), "30…60000 RPM")
        self.assertEqual(k.iso_utc(0), "1970-01-01T00:00:00.000Z")


if __name__ == "__main__":
    unittest.main()
