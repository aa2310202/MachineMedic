# SPDX-License-Identifier: MIT
"""Settings, Device and Help pages against the simulator (offscreen, no hardware).

* Settings: one editor per schema entry (the right kind, showing the device's value), filters, editing + Apply
  sends ``set``, a value the device rejects shows its reason on the row, local validation blocks Apply, export /
  import round trip, profile switch, defaults;
* Device: console sends a line and shows the JSON reply, history keys, risky commands ask first, the self-test
  checklist runs to completion, sensor switch, device statistics, Bluetooth name, snapshot export;
* Help: builds, glossary search, About follows the connection;
* every page also builds and paints without a device and in the light theme, and no slot raises.

    python -I desktop/tests/test_views_c.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also under python -I
import _qt  # noqa: E402  (adds desktop/ and tools/ to sys.path, offscreen platform)
from _qt import run, wait_until  # noqa: E402


class _Hook:
    """Collects exceptions that reach sys.excepthook (raised in Qt slots / paint handlers)."""

    def __init__(self) -> None:
        self.errors: list[str] = []

    def __enter__(self):
        self._old = sys.excepthook
        sys.excepthook = lambda t, v, tb: self.errors.append("".join(traceback.format_exception(t, v, tb)))
        return self

    def __exit__(self, *exc):
        sys.excepthook = self._old
        return False


class _Base(unittest.TestCase):
    scenario = "healthy"

    def setUp(self) -> None:
        self.app = _qt.qt_app()
        self.store, self.ctx = _qt.make_context()
        self.ctx.confirm = lambda *a, **k: False             # never open a modal dialog in a test

        async def no(*_a, **_k):
            return False

        self.ctx.ask = no
        self.hook = _Hook().__enter__()
        self.tmp = tempfile.TemporaryDirectory()
        self.dev = None

    def tearDown(self) -> None:
        if self.dev is not None and self.dev.is_connected:
            run(self.dev.close("test"), 10)
        from mmdesk.ui.theme import THEME
        THEME.apply("dark", self.app)
        self.hook.__exit__(None, None, None)
        self.tmp.cleanup()
        self.assertEqual(self.hook.errors, [], "exceptions in slots:\n" + "\n".join(self.hook.errors)[-5000:])

    def connect(self, scenario: str | None = None):
        from mmdesk.device import Device
        from mmdesk.sim import SimLink
        self.dev = Device(SimLink(scenario or self.scenario, seed=7))
        self.store.set_device(self.dev)
        run(self.dev.open(), 30)
        self.assertTrue(self.dev.is_connected)
        return self.dev

    def spy_commands(self) -> list[str]:
        """Record every command line the app sends (``Device.command``)."""
        sent: list[str] = []
        orig = self.dev.command

        async def spy(text, *a, **k):
            sent.append(text)
            return await orig(text, *a, **k)

        self.dev.command = spy
        return sent

    def toasts(self, kind: str | None = None) -> list[str]:
        return [m for k, m in self.ctx.toasts if kind is None or k == kind]

    def show(self, view, w: int = 1200, h: int = 900):
        view.resize(w, h)
        view.show()
        view.is_shown = True
        view.on_show()
        self.app.processEvents()
        view.grab()                    # paints every widget once
        return view


# ================================================================= settings ===
class TestSettings(_Base):
    def make(self):
        from mmdesk.ui.views.settings import SettingsView
        return SettingsView(self.ctx)

    def test_not_connected(self):
        v = self.show(self.make())
        self.assertEqual(v.form.fields, {})
        self.assertFalse(v.empty.isHidden())
        self.assertEqual(v.empty.title.text(), "Not connected")
        self.assertFalse(v.btn_apply.isEnabled())
        self.assertFalse(v.btn_defaults.isEnabled())
        self.assertNotEqual(v.btn_defaults.property("variant"), "danger")   # disabled danger buttons look disabled

    def test_builds_every_schema_entry(self):
        from mmdesk.ui.views._kit_c import Combo, FloatSpin, IntSpin, Switch
        from mmdesk.ui.views.settings import same_raw
        from mmdesk.qt import QtWidgets
        dev = self.connect()
        v = self.show(self.make())
        v.rebuild()
        keys = [d["key"] for d in dev.schema if d["key"] != "profile"]
        self.assertGreater(len(keys), 50)
        self.assertEqual(list(v.form.fields), keys, "one row per schema entry, in schema order")
        tops = {str(d.get("group") or "Other").split("/")[0].strip() for d in dev.schema if d["key"] != "profile"}
        self.assertEqual({g.name for g in v.groups}, tops)
        kinds = {"bool": Switch, "enum": Combo, "text": QtWidgets.QLineEdit}
        for k, f in v.form.fields.items():
            d = dev.schema_by_key[k]
            if f.kind == "number":
                self.assertIsInstance(f.editor, FloatSpin if d["type"] == "float" else IntSpin, k)
            else:
                self.assertIsInstance(f.editor, kinds[f.kind], k)
            if f.kind == "enum":
                self.assertEqual(f.editor.count(), len(d.get("options") or []), k)
            raw = dev.settings.get(k)
            if raw is not None and raw != "":
                self.assertTrue(same_raw(d, f.value_text(), raw), f"{k}: editor {f.value_text()!r} vs {raw!r}")
            self.assertEqual(f.readonly, not f.editor.isEnabled(), k)
            self.assertNotIn("novalue", f.badges(), k)
            if "profile" in d["flags"]:
                self.assertIn("profile", f.badges(), k)
        self.assertEqual(v.form.pending, {})
        self.assertIn("settings", v.status.text())
        # filters: advanced rows are hidden by default, a search shows them; non-default shows modified rows only
        adv = [f for f in v.form.fields.values() if "advanced" in f.d["flags"] or "cal" in f.d["flags"]]
        self.assertTrue(adv and all(f.isHidden() for f in adv))
        self.assertIn("advanced hidden", v.status.text())
        v.adv.setChecked(True)
        self.assertFalse(any(f.isHidden() for f in adv))
        self.assertTrue(self.ctx.prefs.get("settings.showAdvanced"))
        v.adv.setChecked(False)
        v.search.setText("odr")
        shown = [k for k, f in v.form.fields.items() if not f.isHidden()]
        self.assertIn("adxl.odr", shown)
        self.assertTrue(all("odr" in v.form.fields[k].hay for k in shown))
        self.assertTrue(v.status.text().endswith("matching settings") or "matching" in v.status.text())
        v.search.setText("")
        v.nondef.setChecked(True)
        self.assertTrue(all(f.modified or k in v.form.pending
                            for k, f in v.form.fields.items() if not f.isHidden()))
        v.nondef.setChecked(False)
        # the profile selector shows the four profiles with the active one
        self.assertEqual(v.profile.count(), 4)
        self.assertEqual(v.profile.currentIndex(), int(dev.settings.get("profile", "1")) - 1)
        v.grab()

    def test_edit_apply_and_device_error(self):
        dev = self.connect()
        v = self.show(self.make())
        v.rebuild()
        sent = self.spy_commands()
        f = v.form.fields["m.rpm"]
        old = int(dev.settings["m.rpm"])
        new = 2950 if old != 2950 else 1480
        f.editor.setValue(new)                                     # user edit -> staged
        self.assertEqual(v.form.pending, {"m.rpm": str(new)})
        self.assertIn("edited", f.badges())
        self.assertEqual(v.btn_apply.text(), "Apply (1)")
        self.assertTrue(v.btn_apply.isEnabled())
        res = run(v.apply_changes(), 15)
        self.assertEqual(res["ok"], ["m.rpm"])
        self.assertIn(f"set m.rpm {new}", sent)
        self.assertEqual(dev.settings["m.rpm"], str(new))
        self.assertEqual(v.form.pending, {})
        self.assertNotIn("edited", f.badges())
        self.assertTrue(any("applied" in m for m in self.toasts("ok")))

        # a value only the device can reject: the reason is shown on the row, the edit stays staged
        v.form.stage("adxl.odr", "123")
        self.assertTrue(v.btn_apply.isEnabled())
        res = run(v.apply_changes(), 15)
        self.assertEqual([k for k, _e in res["failed"]], ["adxl.odr"])
        self.assertIn("set adxl.odr 123", sent)
        row = v.form.fields["adxl.odr"]
        self.assertIn("expected one of", row.error or "")
        self.assertFalse(row.err_row.isHidden())
        self.assertEqual(row.state, "error")
        self.assertIn("adxl.odr", v.form.pending)
        self.assertNotEqual(dev.settings["adxl.odr"], "123")
        self.assertTrue(any("rejected" in m and "adxl.odr" in m for m in self.toasts("error")))
        self.assertIn("expected one of", v.status.text())
        v.grab()
        v.form.revert()
        self.assertEqual(v.form.pending, {})
        self.assertIsNone(row.error)
        self.assertTrue(row.err_row.isHidden())

        # locally invalid values block Apply and are never sent
        d = dev.schema_by_key["m.rpm"]
        n_sent = len(sent)
        v.form.stage("m.rpm", str(int(d["min"]) - 1))
        self.assertIn("minimum", v.form.fields["m.rpm"].error or "")
        self.assertEqual(v.form.invalid_keys(), ["m.rpm"])
        self.assertFalse(v.btn_apply.isEnabled())
        res = run(v.form.apply(), 10)
        self.assertEqual(res["ok"], [])
        self.assertEqual(len(sent), n_sent)
        # staging the device's own value is "no edit"; the reset button stages the default
        v.form.stage("m.rpm", dev.settings["m.rpm"])
        self.assertNotIn("m.rpm", v.form.pending)
        f = v.form.fields["adxl.odr"]
        run(v.form.apply(), 5)
        v.form.stage("adxl.odr", "1600")
        res = run(v.apply_changes(), 15)
        self.assertEqual(res["ok"], ["adxl.odr"])
        self.assertIn("modified", f.badges())
        self.assertFalse(f.reset.isHidden())
        f.reset.click()
        self.assertEqual(v.form.pending.get("adxl.odr"), f.default)

    def test_bool_switch_and_reboot_banner(self):
        dev = self.connect()
        v = self.show(self.make())
        v.rebuild()
        rb = [d["key"] for d in dev.schema if "reboot" in d["flags"] and d["type"] == "bool"
              and "readonly" not in d["flags"]]
        key = rb[0] if rb else next(d["key"] for d in dev.schema if d["type"] == "bool" and "readonly" not in d["flags"])
        f = v.form.fields[key]
        before = dev.settings[key]
        f.editor.click()                                           # the switch
        self.assertEqual(v.form.pending.get(key), "0" if before == "1" else "1")
        res = run(v.apply_changes(), 15)
        self.assertEqual(res["ok"], [key])
        self.assertNotEqual(dev.settings[key], before)
        if rb:
            self.assertIn(key, v.reboot_keys)
            self.assertFalse(v.banner.isHidden())
            v._reboot_later()
            self.assertTrue(v.banner.isHidden())

    def test_export_import_round_trip(self):
        dev = self.connect()
        v = self.show(self.make())
        v.rebuild()
        path = os.path.join(self.tmp.name, "settings.json")
        n = v.export_to(path)
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual(doc["format"], "machinemedic-settings")
        self.assertEqual(doc["version"], 1)
        self.assertEqual(len(doc["settings"]), n)
        self.assertEqual(doc["device"]["name"], dev.hello["name"])
        ro = {d["key"] for d in dev.schema if "readonly" in d["flags"]}
        self.assertFalse(ro & set(doc["settings"]))
        exported = doc["settings"]["m.rpm"]
        run(dev.set("m.rpm", "1234" if exported != "1234" else "1500"), 10)
        asked = []
        counts = v.import_from(path, ask_cal=lambda k, origin: asked.append(k) or False)
        self.assertEqual(counts["staged"], 1, counts)
        self.assertEqual(v.form.pending, {"m.rpm": exported})
        cal = [k for k in doc["settings"] if k.startswith("cal.") or "cal" in dev.schema_by_key[k]["flags"]]
        if cal:
            self.assertEqual(asked, [len(cal)])
            self.assertEqual(counts["skipped"], len(cal))
        res = run(v.apply_changes(), 15)
        self.assertEqual(res["ok"], ["m.rpm"])
        self.assertEqual(dev.settings["m.rpm"], exported)
        # nothing differs any more
        counts = v.import_from(path, ask_cal=lambda *_: False)
        self.assertEqual(counts["staged"], 0)
        self.assertTrue(any("Nothing to import" in m for m in self.toasts("warn")))
        # a plain {key: value} file works too; broken files are reported
        plain = os.path.join(self.tmp.name, "plain.json")
        with open(plain, "w", encoding="utf-8") as fh:
            json.dump({"m.rpm": 2222, "no.such.key": 1}, fh)
        counts = v.import_from(plain)
        self.assertEqual((counts["staged"], counts["unknown"]), (1, 1))
        self.assertEqual(v.form.pending.get("m.rpm"), "2222")
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        v.import_from(bad)
        self.assertTrue(any("Not a valid JSON file" in m for m in self.toasts("error")))

    def test_profile_switch_and_defaults(self):
        dev = self.connect()
        v = self.show(self.make())
        v.rebuild()
        run(v._switch_profile(dev, 1), 15)
        self.assertEqual(dev.settings.get("profile"), "2")
        self.assertEqual(v.profile.currentIndex(), 1)
        run(v._switch_profile(dev, 0), 15)
        run(dev.set("m.rpm", "2222"), 10)
        v.form.stage("adxl.odr", "1600")
        run(v.restore_defaults(True), 20)
        self.assertEqual(v.form.pending, {})
        d = dev.schema_by_key["m.rpm"]
        self.assertEqual(dev.settings["m.rpm"], str(d["def"]))
        self.assertTrue(any("Defaults restored" in m for m in self.toasts("ok")))

    def test_live_refresh_and_theme(self):
        from mmdesk.ui.theme import THEME
        dev = self.connect()
        v = self.show(self.make())
        v.rebuild()
        f = v.form.fields["m.rpm"]
        # another link changed the value: the device re-reads it and the row follows
        from mmdesk.sim import SCHEMA_BY_KEY as SIM_SCHEMA
        fw = dev.link.firmware
        fw._store(SIM_SCHEMA["m.rpm"], 3333)
        fw._evt({"ev": "settings", "keys": ["m.rpm"]})
        run(wait_until(lambda: dev.settings.get("m.rpm") == "3333", 5))
        self.app.processEvents()
        self.assertEqual(f.value_text(), "3333")
        THEME.apply("light", self.app)
        v.grab()
        THEME.apply("dark", self.app)
        # disconnect -> empty state, staged edits are dropped
        v.form.stage("m.rpm", "1500")
        run(dev.close("test"), 10)
        v.rebuild()
        self.assertEqual(v.form.fields, {})
        self.assertFalse(v.empty.isHidden())


# =================================================================== device ===
class TestDevice(_Base):
    def make(self):
        from mmdesk.ui.views.device_view import DeviceView
        return DeviceView(self.ctx)

    def test_not_connected(self):
        v = self.show(self.make())
        self.assertFalse(v.info_empty.isHidden())
        self.assertTrue(v.info.isHidden())
        self.assertFalse(v.btn_send.isEnabled())
        self.assertFalse(v.btn_st.isEnabled())
        self.assertTrue(all(t.chip.text() == "unknown" for t in v.tiles))
        self.assertFalse(v.send_console("help"))
        self.assertIn("Not connected.", v.console_text())

    def test_info_sensors_link(self):
        dev = self.connect()
        v = self.show(self.make())
        v.render_all()
        self.assertTrue(v.info_empty.isHidden())
        self.assertEqual(v.info.value("Name"), dev.hello["name"])
        self.assertIn(dev.hello["fw"], v.info.value("Firmware"))
        self.assertEqual(v.info.value("Address"), dev.hello["addr"])
        self.assertIn("records", v.info.value("Log capacity"))
        self.assertIn("Simulator", v.link_kv.value("Transport"))
        self.assertIn("frames", v.stats_kv.value("Received"))
        states = {t.spec["id"]: t.chip.text() for t in v.tiles}
        self.assertEqual(states["adxl"], "active")
        self.assertIn("connected", v.tiles[3].det.text())             # external mic plugged
        # the IMU switch writes imu.en
        tile = next(t for t in v.tiles if t.spec["id"] == "imu")
        v._toggle_sensor(tile.spec, tile.switch, False)
        run(wait_until(lambda: dev.settings.get("imu.en") == "0", 5))
        run(wait_until(lambda: tile.switch.isEnabled(), 5))
        self.assertEqual(tile.chip.text(), "disabled")
        self.assertFalse(tile.switch.isChecked())
        self.assertTrue(any("Onboard IMU disabled" in m for m in self.toasts("ok")))
        # the device's own link statistics
        r = run(v.read_device_stats(), 10)
        self.assertIn("usb", r)
        self.assertIsNotNone(v.stats_kv.value("Device · USB"))
        run(v._sync(dev), 10)
        self.assertTrue(any("clock synchronised" in m for m in self.toasts("ok")))
        v.grab()

    def test_console_send_and_reply(self):
        from pyqtgraph.Qt import QtTest
        from mmdesk.qt import Qt
        self.connect()
        v = self.show(self.make())
        v.cmd.setText("version")
        self.assertTrue(v.send_console())
        self.assertTrue(run(wait_until(lambda: '"re": "version"' in v.console_text(), 5)))
        self.assertIn("> version", v.console_text())
        self.assertEqual(v.cmd.text(), "")
        self.assertEqual(self.ctx.prefs.get("console.history")[-1], "version")
        v.send_console("get adxl.odr")
        self.assertTrue(run(wait_until(lambda: '"key": "adxl.odr"' in v.console_text(), 5)))
        v.send_console("info")                                       # answered by a HELLO frame
        self.assertTrue(run(wait_until(lambda: "HELLO {" in v.console_text(), 5)))
        # the app's own requests (with an id) stay hidden unless "All JSON" is on
        run(self.dev.get("m.rpm"), 5)
        self.assertNotIn('"key": "m.rpm"', v.console_text())
        # history: Up recalls the last commands, Down returns to the draft
        v.cmd.setText("draft")
        QtTest.QTest.keyClick(v.cmd, Qt.Key.Key_Up)
        self.assertEqual(v.cmd.text(), "info")
        QtTest.QTest.keyClick(v.cmd, Qt.Key.Key_Up)
        self.assertEqual(v.cmd.text(), "get adxl.odr")
        QtTest.QTest.keyClick(v.cmd, Qt.Key.Key_Down)
        QtTest.QTest.keyClick(v.cmd, Qt.Key.Key_Down)
        self.assertEqual(v.cmd.text(), "draft")
        QtTest.QTest.keyClick(v.cmd, Qt.Key.Key_Escape)
        self.assertEqual(v.cmd.text(), "")
        # Enter sends
        v.cmd.setText("log count")
        QtTest.QTest.keyClick(v.cmd, Qt.Key.Key_Return)
        self.assertTrue(run(wait_until(lambda: '"re": "log"' in v.console_text(), 5)))
        # risky commands ask first (declined here: nothing is sent)
        before = v.console_text()
        self.assertFalse(v.send_console("reboot"))
        self.assertEqual(v.console_text(), before)
        self.assertTrue(self.dev.is_connected)
        # events, theme change (re-colours the scrollback), clear
        v.opt_events.setChecked(True)
        run(self.dev.measure(), 10)
        self.assertTrue(run(wait_until(lambda: "event {" in v.console_text(), 10)))
        n = len(v.console_text())
        from mmdesk.ui.theme import THEME
        THEME.apply("light", self.app)
        v.on_theme()
        self.assertEqual(len(v.console_text()), n)
        THEME.apply("dark", self.app)
        v.clear_console()
        self.assertEqual(v.console_text(), "")

    def test_selftest_runs_to_completion(self):
        self.connect()
        v = self.show(self.make())
        v.run_selftest()
        self.assertTrue(v.selftest["running"])
        self.assertFalse(v.btn_st.isEnabled())
        self.assertTrue(run(wait_until(lambda: v.selftest["done"], 20)))
        items = v.selftest["items"]
        self.assertGreaterEqual(len(items), 5)
        self.assertTrue(all(it["status"] in ("pass", "warn", "fail", "skip") for it in items), items)
        self.assertFalse(v.selftest["running"])
        self.assertTrue(v.btn_st.isEnabled())
        self.assertIn("passed", v.st_summary.text())
        self.assertNotIn("running", v.st_summary.text())
        rows = [r for r in v.st_rows if not r.isHidden()]
        self.assertEqual(len(rows), len(items))
        self.assertEqual([r.icon.status for r in rows], [it["status"] for it in items])
        report = v.selftest_report()
        self.assertIn("MachineMedic self-test", report)
        self.assertIn(items[0]["name"], report)
        v.grab()

    def test_name_snapshot_and_wiring(self):
        dev = self.connect()
        v = self.show(self.make())
        run(v._set_name(dev, "Pump-7"), 15)
        self.assertEqual(dev.settings.get("ble.name"), "Pump-7")
        self.assertTrue(any("Pump-7" in m for m in self.toasts("ok")))
        path = os.path.join(self.tmp.name, "snap.json")
        v.export_snapshot(path)
        with open(path, encoding="utf-8") as fh:
            snap = json.load(fh)
        for k in ("hello", "settings", "stats", "app", "link"):
            self.assertIn(k, snap)
        self.assertEqual(snap["app"]["name"], "MachineMedic Desktop")
        self.assertTrue(v.canvas.loaded, "wiring diagram not found")
        s0 = v.canvas.s
        v.canvas.zoom_by(1.25)
        self.assertGreater(v.canvas.s, s0)
        v.canvas.fit_view()
        self.assertAlmostEqual(v.canvas.s, v.canvas.fit)


# ===================================================================== help ===
class TestHelp(_Base):
    def test_help(self):
        from mmdesk.ui.views.help import GLOSSARY, HelpView
        v = self.show(HelpView(self.ctx))
        self.assertEqual(v.fw_label.text(), "not connected")
        self.assertEqual(v._filter_glossary(), len(GLOSSARY))
        v.gloss_search.setText("bearing outer")
        self.assertEqual(v._filter_glossary(), 1)
        v.gloss_search.setText("zzzz")
        self.assertEqual(v._filter_glossary(), 0)
        self.assertFalse(v.gloss_empty.isHidden())
        v.gloss_search.setText("")
        self.assertTrue(HelpView._github("docs/protocol.md").endswith("/blob/main/docs/protocol.md"))
        dev = self.connect()
        self.assertIn(dev.hello["fw"], v.fw_label.text())
        from mmdesk.ui.theme import THEME
        THEME.apply("light", self.app)
        v.grab()


if __name__ == "__main__":
    unittest.main()
