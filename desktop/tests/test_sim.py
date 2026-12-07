# SPDX-License-Identifier: MIT
"""Tests of the demo device (mmdesk.sim) without Qt: the simulator is driven in virtual time
(ManualScheduler) and its bytes are decoded with tools/mmproto.py, exactly as a host would.

Run:  python -I desktop/tests/test_sim.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DESKTOP = os.path.abspath(os.path.join(HERE, ".."))
ROOT = os.path.abspath(os.path.join(DESKTOP, ".."))
sys.path.insert(0, DESKTOP)

import asyncio  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402

import numpy as np  # noqa: E402

from mmdesk import dsp, sim  # noqa: E402
from mmdesk.links import LinkError  # noqa: E402
from mmdesk.proto import mp  # noqa: E402
from mmdesk.sim import SCENARIOS, ManualScheduler, SimLink  # noqa: E402

GOLDEN = os.path.join(ROOT, "firmware", "tests", "comms_golden", "frames")
SCHEMA_JSON = os.path.join(DESKTOP, "mmdesk", "data", "fw_schema.json")
G_MMS2 = 9806.65
HANN_ENBW = dsp.enbw_bins("hann")               # 1.5 bins: the firmware's default window (fft.win Hann)
NA_KEYS =["gear_mesh", "rotor_bar", "blade_pass", "bearing_outer", "bearing_inner", "bearing_ball"]
# Top finding of Automatic Diagnostic setup "auto" (no machine details) where it differs from the scenario's fault:
# without a bearing the defect cannot be located, without gear teeth gear mesh is not assessable.
AUTO_TOP = {"bearing_outer": "bearing_wear", "bearing_inner": "bearing_wear", "gear_mesh": "none"}


# ===================================================================== rig ===
def drive(coro):
    """Run a coroutine that must finish without suspending (SimLink with a ManualScheduler)."""
    try:
        coro.send(None)
    except StopIteration as e:
        return e.value
    coro.close()
    raise AssertionError("coroutine suspended")


class Recorder(mp.Collector):
    """mp.Collector that also keeps every frame (type order, frame seq)."""

    def __post_init__(self):
        super().__post_init__()
        self.frames = []

    def handle(self, f):
        self.frames.append(f)
        super().handle(f)


class Rig:
    """A SimLink on virtual time with a Collector on its output."""

    def __init__(self, scenario="healthy", seed=7, binary=True):
        self.sched = ManualScheduler()
        self.link = SimLink(scenario, seed=seed, scheduler=self.sched)
        self.col = Recorder()
        self.chunks = []
        self.closed = []
        self.link.on_data = self._data
        self.link.on_close = self.closed.append
        self.next_id = 100
        drive(self.link.open())
        if binary:
            self.send("mode bin")
            self.run(0.05)
            assert self.col.hello, "HELLO after mode bin"

    def _data(self, b):
        self.chunks.append(b)
        self.col.push(b)

    def send(self, line):
        drive(self.link.write((line + "\n").encode()))

    def run(self, seconds):
        self.sched.advance(seconds)

    def cmd(self, text, wait=0.05):
        """Send ``#id text`` and return the JSON reply with that id (None if there is none)."""
        self.next_id += 1
        rid = self.next_id
        self.send(f"#{rid} {text}")
        self.run(wait)
        for r in self.col.responses:
            if r.get("id") == rid:
                return r
        return None

    def ok(self, text, wait=0.05):
        r = self.cmd(text, wait)
        assert r is not None and r.get("ok") is True, f"{text!r} -> {r}"
        return r

    def events(self, ev=None):
        return [e for e in self.col.events if ev is None or e.get("ev") == ev]

    def raw_by_sensor(self, since=0):
        out = {}
        for r in self.col.raw[since:]:
            out.setdefault(mp.SENSORS[r.sensor], []).append(r)
        return out

    def close(self):
        drive(self.link.close())


def raw_samples(chunks):
    """Physical samples of RAW chunks: (frames, channels) float array."""
    ch = chunks[0].channels
    return np.concatenate([np.asarray(c.data, dtype=float).reshape(-1, ch) * c.scale for c in chunks])


def json_frames(name):
    frames = []
    p = mp.FrameParser(frames.append)
    with open(os.path.join(GOLDEN, name), "rb") as fh:
        p.push(fh.read())
    return [mp.decode_json(f.payload) for f in frames if f.type in (mp.FT_HELLO, mp.FT_JSON, mp.FT_DIAG, mp.FT_FEATURES, mp.FT_EVENT)]


def _jtype(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    return "object"


def shape_diff(a, b, path="", out=None, extra_ok=()):
    """Structure of JSON values: keys + value types; null matches
    any scalar.  Keys of ``a`` named in ``extra_ok`` may be missing from ``b`` (documented 1.3.0 additions)."""
    out = [] if out is None else out
    ta, tb = _jtype(a), _jtype(b)
    if ta == "null" or tb == "null":
        if ta != "null" and tb != "null" and (ta in ("object", "array")) != (tb in ("object", "array")):
            out.append(f"{path}: {ta} vs {tb}")
        return out
    if ta != tb:
        out.append(f"{path}: {ta} vs {tb}")
        return out
    if ta == "array":
        if a and b:
            shape_diff(a[0], b[0], path + "[]", out, extra_ok)
        return out
    if ta != "object":
        return out
    for k in b:
        if k not in a:
            out.append(f"{path}.{k} missing")
    for k in a:
        if k not in b and k not in extra_ok:
            out.append(f"{path}.{k} extra")
    for k in b:
        if k in a:
            shape_diff(a[k], b[k], f"{path}.{k}", out, extra_ok)
    return out


def load_sync_script():
    spec = importlib.util.spec_from_file_location("mm_sync_schema", os.path.join(DESKTOP, "tools", "sync_schema.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def put_setting(rig, key, value):
    """``set <key> <value>`` when the firmware registry (fw_schema.json) holds the key; a key firmware 1.4.0 added
    that an older registry lacks goes straight into the simulated firmware (it works there with its default)."""
    if key in sim.SCHEMA_BY_KEY:
        return rig.ok(f"set {key} {value}")
    rig.link.firmware._put(key, value)
    return None


def spectra_of(rig, slot, since=0):
    """Every complete spectrum of ``slot`` sent since frame ``since``, in order (the Collector keeps the last)."""
    asm = mp.SpectrumAssembler()
    out = []
    for f in rig.col.frames[since:]:
        if f.type == mp.FT_SPECTRUM:
            s = asm.push(mp.decode_spectrum_chunk(f.payload))
            if s is not None and s.slot_name == slot:
                out.append(s)
    return out


def bands_from_spectrum(spec, f1, lo, hi, edges, enbw):
    """SPEC 1.4 section 3, computed here from a received acceleration SPECTRUM: velocity (mm/s) zero outside lo..hi,
    band i = the bins e_i*f1 <= f < e_(i+1)*f1 (band 6 from e5*f1 up to hi), rms = sqrt(sum v^2 / ENBW); the peak is the
    band's largest bin, its frequency log-parabola interpolated, its amplitude the power of +/- ceil(ENBW) bins around
    it / ENBW (dsp::bandRmsPeak()).  Rows [rms, peak Hz, peak mm/s, near_tie] (None = n/a); near_tie: another bin of
    the band is within 0.5 % of the largest (0.01 dB steps can swap them)."""
    a = np.asarray(spec.values, dtype=float)
    df, nb = spec.df, len(a)
    f = np.arange(nb) * df
    v = np.zeros(nb)
    k_lo, k_hi = max(1, math.ceil(lo / df)), min(nb - 1, math.floor(hi / df))
    v[k_lo:k_hi + 1] = a[k_lo:k_hi + 1] * G_MMS2 / (2 * math.pi * f[k_lo:k_hi + 1])
    g = max(1, math.ceil(enbw))
    rows = []
    for i in range(6):
        k0 = max(k_lo, math.ceil(edges[i] * f1 / df - 1e-4))
        k1 = min(k_hi, math.ceil(edges[i + 1] * f1 / df - 1e-4) - 1) if i < 5 else k_hi
        if k1 < k0:
            rows.append([None, None, None, False])
            continue
        sel = v[k0:k1 + 1]
        order = np.argsort(-sel, kind="stable")
        k = k0 + int(order[0])
        off = 0.0
        if 0 < k < nb - 1 and min(v[k - 1], v[k], v[k + 1]) > 0:
            y0, y1, y2 = (math.log(x) for x in v[k - 1:k + 2])
            den = y0 - 2 * y1 + y2
            if den < 0:
                off = max(-0.5, min(0.5, 0.5 * (y0 - y2) / den))
        lobe = v[max(k0, k - g):min(k1, k + g) + 1]
        rows.append([math.sqrt(float(np.sum(sel ** 2)) / enbw), (k + off) * df, math.sqrt(float(np.sum(lobe ** 2)) / enbw),
                     len(sel) > 1 and sel[order[1]] > 0.995 * sel[order[0]]])
    return rows


# =============================================================== scheduler ===
class SchedulerTests(unittest.TestCase):
    def test_manual_scheduler_runs_in_time_order_and_cancels(self):
        s = ManualScheduler()
        seen = []
        s.call_later(0.2, lambda: seen.append(("b", s.time())))
        s.call_later(0.1, lambda: seen.append(("a", s.time())))
        h = s.call_later(0.15, lambda: seen.append("cancelled"))
        s.call_soon(lambda: seen.append(("soon", s.time())))
        s.call_later(0.1, lambda: s.call_soon(lambda: seen.append(("nested", s.time()))))
        h.cancel()
        self.assertEqual(s.pending(), 4)
        s.advance(0.05)
        self.assertEqual(seen, [("soon", 0.0)])
        s.advance(1.0)
        self.assertEqual(seen, [("soon", 0.0), ("a", 0.1), ("nested", 0.1), ("b", 0.2)])
        self.assertAlmostEqual(s.time(), 1.05)
        self.assertEqual(s.pending(), 0)

    def test_output_is_asynchronous(self):
        rig = Rig(binary=False)
        rig.send("mode bin")
        self.assertEqual(rig.chunks, [], "nothing is delivered from inside write()")
        rig.run(0.0)
        self.assertEqual(rig.chunks, [], "commands run a few ms after they arrived")
        rig.run(0.01)
        self.assertTrue(rig.col.hello)

    def test_default_scheduler_runs_on_the_asyncio_loop(self):
        async def main():
            link = SimLink("unbalance", seed=3)
            col = mp.Collector()
            link.on_data = col.push
            await link.open()
            self.assertTrue(link.is_open)
            await link.write(b"mode bin\n#1 stream adxl\n")
            await asyncio.sleep(0.3)
            await link.write(b"#2 stream off\n")
            await asyncio.sleep(0.05)
            await link.close()
            await link.close()                      # idempotent
            return col

        col = asyncio.run(main())
        self.assertEqual(col.hello["link"], "sim")
        self.assertEqual([r["id"] for r in col.responses], [1, 2])
        self.assertGreater(sum(r.frames for r in col.raw), 100, "RAW frames streamed in real time")


# ================================================================== schema ===
class SchemaTests(unittest.TestCase):
    def test_sync_script_output_equals_committed_json(self):
        mod = load_sync_script()
        with open(SCHEMA_JSON, encoding="utf-8", newline="") as fh:
            committed = fh.read().replace("\r\n", "\n")
        self.assertEqual(mod.render(mod.read_schema()), committed,
                         "fw_schema.json is out of date: run python desktop/tools/sync_schema.py")

    def test_schema_is_the_firmware_registry(self):
        with open(SCHEMA_JSON, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(sim.SCHEMA, data)
        self.assertEqual([d["id"] for d in data], list(range(len(data))))
        with open(os.path.join(GOLDEN, "expected.json"), encoding="utf-8") as fh:
            expected = json.load(fh)
        self.assertEqual(len(data), expected["files"]["schema.bin"]["settingsCount"])
        by = {d["key"]: d for d in data}
        self.assertEqual(by["adxl.odr"]["values"], [100, 200, 400, 800, 1600, 3200])
        self.assertEqual(by["xmic.n"]["def"], 8192)


# =============================================================== scenarios ===
class ScenarioTests(unittest.TestCase):
    def test_unknown_scenario_falls_back_and_set_scenario_validates(self):
        link = SimLink("no-such-machine", scheduler=ManualScheduler())
        self.assertEqual(link.scenario, SCENARIOS[0]["id"])
        self.assertEqual(link.kind, "sim")
        self.assertIn("MachineMedic-SIM1", link.name)
        link.set_scenario("electrical")
        self.assertEqual(link.scenario, "electrical")
        with self.assertRaises(ValueError):
            link.set_scenario("no-such-machine")

    def test_every_scenario_diagnoses_its_fault_in_automatic_diagnostic(self):
        """Setup "profile" (the machine details of the demo profile): each scenario's fault, as before 1.4.0."""
        for s in sim.SCENARIO_LIST:
            with self.subTest(scenario=s["id"]):
                rig = Rig(s["id"], seed=11)
                rig.ok("sub diag")
                rig.ok("monitor off")
                rig.ok("measure", wait=2.0)
                self.assertIsNone(rig.col.diag, "manual analysis: no DIAG")
                r = rig.ok("autodiag start profile")
                self.assertEqual((r["on"], r["setup"]), (True, "profile"))
                self.assertEqual(rig.events("autodiag")[-1], {"t": "event", "ev": "autodiag", "on": True, "setup": "profile"})
                self.assertEqual(rig.events("mode")[-1]["mode"], "monitor", "started from idle: it records")
                rig.ok("measure", wait=2.0)
                d = rig.col.diag
                self.assertIsNotNone(d, "DIAG arrived")
                if s["fault"] == "none":
                    self.assertEqual(d["findings"], [])
                    self.assertEqual(d["level"], 0)
                else:
                    self.assertTrue(d["findings"], "findings")
                    self.assertEqual(d["findings"][0]["f"], s["fault"])
                    self.assertEqual(d["level"], s["level"])
                    self.assertGreaterEqual(d["findings"][0]["c"], 60)
                self.assertEqual(len({f["f"] for f in d["findings"]}), len(d["findings"]), "a fault is reported once")
                rig.send("status")
                rig.run(0.05)
                self.assertEqual(rig.col.live["topFaultKey"], s["fault"])
                self.assertEqual(rig.col.live["alarmLevel"], d["level"])
                self.assertGreater(rig.col.live["health"], 0)
                # stop: findings cleared, alarm back to OK (alarm_clear when one was raised), recording ends
                raised = bool(rig.events("alarm"))
                self.assertEqual(raised, d["level"] >= 2)
                n_clear = len(rig.events("alarm_clear"))
                r = rig.ok("autodiag stop")
                self.assertEqual((r["on"], r["setup"]), (False, "profile"))
                self.assertEqual(rig.events("autodiag")[-1]["on"], False)
                self.assertEqual(len(rig.events("alarm_clear")), n_clear + (1 if raised else 0))
                self.assertEqual(rig.events("mode")[-1]["mode"], "idle", "Automatic Diagnostic started the recording")
                rig.send("status")
                rig.run(0.05)
                live = rig.col.live
                self.assertEqual((live["alarmLevel"], live["health"], live["topFault"], live["topConf"]), (0, 0, 0, 0))
                self.assertFalse(live["flags"]["alarmLatched"])

    def test_auto_setup_needs_no_machine_details(self):
        """Setup "auto": the analysis and the diagnosis assume no bearing / teeth / blades / poles (those rules are
        n/a) and estimate the speed (App::runAnalysis() applyAutoDiagSetup())."""
        for s in sim.SCENARIO_LIST:
            with self.subTest(scenario=s["id"]):
                rig = Rig(s["id"], seed=11)
                rig.ok("set m.speed 1")                  # a manual speed in the profile: Auto still estimates it
                rig.ok("sub diag features")
                rig.ok("measure", wait=2.0)
                self.assertEqual(rig.col.features["adxl"]["speed"]["src"], "manual", "manual analysis: the profile")
                self.assertIsNotNone(rig.col.features["adxl"]["env"]["defects"]["bpfo"][0], "the profile's bearing")
                rig.ok("autodiag start auto")             # from recording (the demo records from power-up)
                rig.ok("measure", wait=2.0)
                d = rig.col.diag
                want = AUTO_TOP.get(s["id"], s["fault"])
                self.assertEqual(d["findings"][0]["f"] if d["findings"] else "none", want)
                self.assertEqual(d["na"], NA_KEYS, "every rule that needs machine details")
                self.assertEqual(d["speed"]["src"], "auto")
                feat = rig.col.features["adxl"]
                self.assertEqual(feat["cid"], d["cid"])
                self.assertEqual(feat["speed"]["src"], "auto", "the features of the Auto setup estimate the speed too")
                self.assertEqual(feat["env"]["defects"]["bpfo"], [None, 0], "... and know no bearing")
                if s["id"] == "gear_mesh":
                    self.assertEqual(d["level"], 1, "only the ISO zone (C) remains")
                if s["id"].startswith("bearing"):
                    self.assertEqual(d["level"], 2)
                    self.assertIn("Auto", d["findings"][0]["ev"])
                rig.ok("autodiag stop")
                self.assertEqual(rig.events("mode")[-1]["mode"], "monitor", "it did not start the recording")

    def test_set_scenario_live(self):
        rig = Rig("healthy")
        rig.ok("monitor off")
        rig.ok("autodiag start profile")
        rig.link.set_scenario("bearing_inner")
        rig.run(0.05)
        self.assertEqual(rig.events("settings")[-1]["keys"], ["m.name", "m.brg", "m.type", "m.poles", "m.teeth", "m.blades"])
        rig.ok("measure", wait=2.0)
        self.assertEqual(rig.col.diag["findings"][0]["f"], "bearing_inner")
        self.assertEqual(rig.ok("get m.name")["value"], "Demo Bearing in")


# ================================================================ protocol ===
class ProtocolTests(unittest.TestCase):
    def test_no_output_until_the_host_speaks(self):
        rig = Rig(binary=False)
        rig.run(10.0)
        self.assertEqual(rig.chunks, [])

    def test_handshake_hello(self):
        rig = Rig("bearing_outer")
        h = rig.col.hello
        self.assertEqual((h["link"], h["fw"], h["streamMax"], h["proto"]), ("sim", "1.4.0", 4, 1))
        self.assertEqual(h["autodiag"], {"on": False, "setup": "auto"}, "manual analysis by default")
        self.assertEqual(h["settings"], len(sim.SCHEMA))
        self.assertEqual(h["logCap"], 1536)
        self.assertEqual(h["faults"], mp.FAULTS)
        self.assertEqual(h["slots"], mp.SLOTS)
        self.assertEqual(h["mode"], "monitor")
        fw = json_frames("hello_usb.bin")[0]
        self.assertEqual(shape_diff(h, fw, "hello", extra_ok=("streamMax", "autodiag")), [])
        # "@bin" is an alias; "info" also answers with HELLO; "version" reports 1.4.0
        n = sum(1 for f in rig.col.frames if f.type == mp.FT_HELLO)
        rig.send("@bin")
        rig.send("info")
        rig.run(0.05)
        self.assertEqual(sum(1 for f in rig.col.frames if f.type == mp.FT_HELLO), n + 2)
        self.assertEqual(rig.ok("version")["fw"], "1.4.0")
        cmds = rig.ok("help")["cmds"]
        self.assertIn("autodiag", cmds)
        golden = json_frames("replies.bin")[1]["cmds"]
        if "autodiag" in golden:                     # golden frames of firmware 1.4.0
            self.assertEqual(cmds, golden)
        else:
            self.assertEqual([c for c in cmds if c != "autodiag"], golden)

    def test_frames_are_valid_and_seq_increments(self):
        rig = Rig("unbalance")
        rig.ok("sub all")
        rig.run(6.0)                                 # two monitor captures with every document
        self.assertEqual(rig.col.parser.crc_errors, 0)
        seqs = [f.seq for f in rig.col.frames]
        self.assertGreater(len(seqs), 60)
        self.assertTrue(all((b - a) & 0xFF == 1 for a, b in zip(seqs, seqs[1:])), "frame seq increments by one")
        self.assertEqual(rig.col.texts, [])

    def test_time(self):
        rig = Rig()
        r = rig.ok("time")
        self.assertEqual((r["time"], r["synced"]), (0, False))
        r = rig.ok("time 1795600123")
        self.assertEqual((r["time"], r["synced"]), (1795600123, True))
        rig.run(10.0)
        self.assertEqual(rig.ok("time")["time"], 1795600133)
        self.assertEqual(rig.cmd("time 12345")["err"], "usage: time <unix seconds>")
        rig.send("info")
        rig.run(0.05)
        self.assertEqual(rig.col.hello["time"], 1795600133)
        rig.send("status")
        rig.run(0.05)
        self.assertTrue(rig.col.live["flags"]["timeSynced"])

    def test_schema_paging(self):
        rig = Rig()
        start, pages, entries = 0, 0, []
        while start is not None:
            r = rig.ok(f"schema {start}")
            self.assertEqual(r["count"], len(sim.SCHEMA))
            self.assertEqual(r["from"], start)
            entries.extend(r["settings"])
            start = r["next"]
            pages += 1
            self.assertLess(pages, 50)
        self.assertGreater(pages, 1)
        with open(SCHEMA_JSON, encoding="utf-8") as fh:
            self.assertEqual(entries, json.load(fh))
        self.assertEqual(len(entries), len(sim.SCHEMA))
        sizes = [len(f.payload) for f in rig.col.frames if f.type == mp.FT_JSON]
        self.assertLess(max(sizes), 4096, "every frame stays < 4 KB")
        self.assertEqual(rig.cmd("schema x")["err"], "usage: schema [from]")
        self.assertEqual(rig.ok("schema 999")["settings"], [])

    def test_get_all_paging(self):
        rig = Rig("unbalance")
        start, values = 0, {}
        while start is not None:
            r = rig.ok(f"get all {start}")
            self.assertEqual(r["count"], len(sim.SCHEMA))
            values.update(r["values"])
            start = r["next"]
        self.assertEqual(list(values), [d["key"] for d in sim.SCHEMA])
        self.assertEqual(values["adxl.odr"], "800")
        self.assertEqual(values["vib.lo"], "10.0")
        self.assertEqual(values["pwr.cutoff"], "3.40")
        self.assertEqual(values["profile"], "1")
        self.assertEqual(values["m.name"], "Demo Unbalance")
        self.assertEqual(values["m.brg"], "2")
        self.assertEqual(values["mon.auto"], "1")
        self.assertEqual(values["diag.auto"], "0", "Start at power-up: off by default since 1.4.0")
        self.assertEqual(values["ble.name"], "")
        self.assertEqual(rig.cmd("get all x")["err"], "usage: get all [from]")

    def test_set_get_and_validation(self):
        rig = Rig()
        r = rig.ok("get adxl.odr")
        self.assertEqual((r["key"], r["value"], r["text"]), ("adxl.odr", "800", "800 Hz"))
        cases = [
            ("set m.rpm 2950", "2950", "2950 RPM", False),
            ("set adxl.odr 1600 Hz", "1600", "1600 Hz", False),
            ("set pwr.cutoff 3.456", "3.46", "3.46 V", False),
            ("set fft.win flat", "3", "Flat-top", False),
            ("set disp.dim never", "0", "Never", False),
            ("set pdm.gain -5dB", "30", "-5.0 dB", False),
            ("set imu.en off", "0", "Off", False),
            ("set m.name \"Pump 7\"", "Pump 7", "Pump 7", False),
            ("set ble.name Golden Unit", "Golden Unit", "Golden Unit", True),
            ("set adxl.bus spi", "2", "SPI", True),
            ("set m.line 60", "60", "60 Hz", False),
        ]
        for line, value, text, reboot in cases:
            with self.subTest(line=line):
                r = rig.ok(line)
                self.assertEqual((r["value"], r["text"], r["reboot"]), (value, text, reboot))
        self.assertEqual(rig.ok("get m.rpm")["value"], "2950")
        self.assertEqual(rig.ok("get ble.name")["text"], "Golden Unit")
        errors = [
            ("set adxl.odr 123", "expected one of 100,200,400,800,1600,3200"),
            ("set vib.hi 99999", "out of range (50..1600)"),
            ("set pwr.cutoff 9", "out of range (3.00..3.70)"),
            ("set m.teeth 501", "out of range (0..500)"),
            ("set m.teeth abc", "not a number"),
            ("set fft.win 9", "unknown option (index 0..4 or a label)"),
            ("set imu.en maybe", "expected on/off"),
            ("set nosuch.key 1", "unknown key 'nosuch.key'"),
            ("set ble.name", "usage: set <key> <value>"),
            ("get nosuch.key", "unknown key 'nosuch.key'"),
            ("get", "usage: get <key> | get all [from]"),
            ("set profile 5", "out of range (1..4)"),
        ]
        for line, err in errors:
            with self.subTest(line=line):
                r = rig.cmd(line)
                self.assertEqual((r["ok"], r["err"]), (False, err))
        self.assertEqual(rig.ok("get m.rpm")["value"], "2950", "a failed set changes nothing")

    def test_profiles(self):
        rig = Rig()
        r = rig.ok("profile")
        self.assertEqual((r["active"], r["index"], r["name"]), (1, 0, "Demo Healthy ma"))
        r = rig.ok("profile 3")
        self.assertEqual((r["active"], r["index"], r["name"]), (3, 2, "Machine 3"))
        self.assertEqual(rig.events("profile")[-1], {"t": "event", "ev": "profile", "active": 2, "name": "Machine 3"})
        self.assertEqual(rig.ok("get m.name")["value"], "Machine 3", "profile settings follow the active profile")
        r = rig.ok("set profile 1")
        self.assertEqual((r["value"], r["text"]), ("1", "1"))
        self.assertEqual(rig.cmd("profile 9")["err"], "profile must be 1..4")

    def test_subscriptions_follow_the_firmware(self):
        rig = Rig()
        rig.ok("unsub live")
        golden = json_frames("replies.bin")
        with open(os.path.join(GOLDEN, "expected.json"), encoding="utf-8") as fh:
            cmds = json.load(fh)["files"]["replies.bin"]["commands"]
        for i, c in enumerate(cmds):
            text = c.split(" ", 1)[1]
            if not text.startswith(("sub ", "unsub ")):
                continue
            with self.subTest(cmd=text):
                r = rig.cmd(text)
                want = golden[i]
                self.assertEqual(r["ok"], want["ok"])
                self.assertEqual(r.get("subs"), want.get("subs"))
                self.assertEqual(r.get("err"), want.get("err"))
        self.assertEqual(rig.ok("sub text")["subs"], ["events", "log"])
        self.assertEqual(rig.ok("sub none")["subs"], [])
        self.assertEqual(rig.ok("sub wave:imu:y,spec:3")["subs"], ["spec:adxl_env", "wave:imu:y"])

    def test_measure_delivers_every_document(self):
        rig = Rig("unbalance")
        rig.ok("sub diag features spec:all wave:all")
        rig.ok("monitor off")
        n0 = len(rig.col.frames)
        r = rig.ok("measure", wait=2.0)
        self.assertEqual(r, {"re": "measure", "ok": True, "id": rig.next_id})
        types = [f.type for f in rig.col.frames[n0:]]
        for t in (mp.FT_FEATURES, mp.FT_SPECTRUM, mp.FT_WAVEFORM, mp.FT_LIVE, mp.FT_EVENT):
            self.assertIn(t, types)
        self.assertNotIn(mp.FT_DIAG, types, "manual analysis: no DIAG")
        first = {t: types.index(t) for t in (mp.FT_WAVEFORM, mp.FT_FEATURES, mp.FT_SPECTRUM)}
        self.assertLess(first[mp.FT_WAVEFORM], first[mp.FT_FEATURES])
        self.assertLess(first[mp.FT_FEATURES], first[mp.FT_SPECTRUM])
        # with Automatic Diagnostic the DIAG frame leads the results, as before 1.4.0
        rig.ok("autodiag start profile")
        n0 = len(rig.col.frames)
        rig.ok("measure", wait=2.0)
        types = [f.type for f in rig.col.frames[n0:]]
        first = {t: types.index(t) for t in (mp.FT_DIAG, mp.FT_WAVEFORM, mp.FT_FEATURES, mp.FT_SPECTRUM)}
        self.assertLess(first[mp.FT_DIAG], first[mp.FT_WAVEFORM])
        self.assertLess(first[mp.FT_WAVEFORM], first[mp.FT_FEATURES])
        self.assertLess(first[mp.FT_FEATURES], first[mp.FT_SPECTRUM])
        col = rig.col
        self.assertEqual(sorted(col.features), ["adxl", "imu", "pdm", "xmic"])
        self.assertEqual(sorted(col.spectra), sorted(mp.SLOTS), "every slot complete")
        z = col.spectra["adxl_z"]
        self.assertEqual(len(z.values), 1024)
        self.assertAlmostEqual(z.df, 800 / 2048, places=6)
        kmax = int(np.argmax(z.values[1:])) + 1
        self.assertAlmostEqual(kmax * z.df, 1480 / 60, delta=0.8, msg="strongest line is 1X")
        self.assertEqual(len(col.spectra["xmic"].values), 2048)
        self.assertEqual(col.spectra["xmic"].unit, "Pa")
        self.assertEqual(sorted(col.waveforms), ["adxl:x", "adxl:y", "adxl:z", "imu:x", "imu:y", "imu:z", "pdm", "xmic"])
        wz = col.waveforms["adxl:z"]
        self.assertEqual(len(wz.samples), 1024)
        self.assertAlmostEqual(float(np.mean(wz.samples)), 1.0, delta=0.02, msg="gravity on Z")
        cid = col.diag["cid"]
        self.assertTrue(all(f["cid"] == cid for f in col.features.values()))
        self.assertEqual(col.spectra["adxl_z"].capture_id, cid)
        ev = [e["ev"] for e in col.events]
        self.assertIn("capture_start", ev)
        self.assertIn("capture_done", ev)
        done = rig.events("capture_done")[-1]
        self.assertEqual((done["cid"], done["ms"]), (cid, 1300))
        self.assertEqual(col.diag["iso"]["src"], "adxl")
        self.assertGreater(col.live["velRms"], 1.0)
        self.assertAlmostEqual(col.live["rpm"], 1480, delta=15)

    def test_spec_and_wave_commands(self):
        rig = Rig("bearing_outer")
        rig.run(3.0)                                 # one monitor capture
        r = rig.ok("spec adxl_env")
        self.assertEqual((r["slot"], r["bins"]), ("adxl_env", 512))
        env = rig.col.spectra["adxl_env"]
        k0 = math.ceil(10 / env.df)
        kmax = k0 + int(np.argmax(env.values[k0:]))
        self.assertAlmostEqual(kmax * env.df, 3.5848 * 1480 / 60, delta=1.5, msg="envelope peak at BPFO")
        r = rig.ok("wave adxl z 512")
        self.assertEqual((r["src"], r["axis"], r["points"], r["deferred"]), ("adxl", "z", 512, False))
        w = rig.col.waveforms["adxl:z"]
        self.assertEqual(len(w.samples), 512)
        self.assertEqual(w.fs, 200.0)
        r = rig.ok("wave xmic 0")
        self.assertIsNone(r["axis"])
        self.assertEqual(len(rig.col.waveforms["xmic"].samples), 8192)
        self.assertEqual(rig.cmd("wave adxl q")["err"], "unknown axis (x, y or z)")
        self.assertEqual(rig.cmd("spec 11")["err"], "unknown slot")
        self.assertEqual(rig.cmd("wave foo")["err"], "unknown sensor")

    def test_trend_log(self):
        rig = Rig("looseness")
        r = rig.ok("log count")
        self.assertEqual(r["capacity"], 1536)
        self.assertTrue(1008 <= r["count"] <= 1012, r)
        total = r["count"]
        r = rig.ok("log get 0 300", wait=0.1)
        self.assertEqual((r["from"], r["count"], r["total"]), (0, 300, total))
        recs = list(rig.col.trend)
        self.assertEqual([x["index"] for x in recs], list(range(300)))
        self.assertEqual(recs[1]["time"] - recs[0]["time"], 600)
        self.assertTrue(recs[0]["timeValid"])
        frames = [f for f in rig.col.frames if f.type == mp.FT_TREND]
        self.assertEqual([mp.decode_trend(f.payload)["count"] for f in frames], [120, 120, 60])
        rig.col.trend.clear()
        rig.ok("log get 1000 8")
        self.assertGreater(rig.col.trend[-1]["velRms"], recs[0]["velRms"] * 2, "the fault grows over the week")
        r = rig.ok("log get 5000 5")
        self.assertEqual(r["count"], 0)
        self.assertEqual(rig.ok("log now")["count"], total + 1)
        self.assertEqual(rig.ok("log clear")["count"], 0)
        self.assertEqual(rig.ok("log count")["count"], 0)
        self.assertEqual(rig.cmd("log get x")["err"], "usage: log get <from> <n>")

    def test_replies_have_the_firmware_shapes(self):
        """The command list of the golden replies.bin, answered by the simulator."""
        rig = Rig("bearing_outer")
        with open(os.path.join(GOLDEN, "expected.json"), encoding="utf-8") as fh:
            cmds = json.load(fh)["files"]["replies.bin"]["commands"]
        fw = json_frames("replies.bin")
        skip = {"spec imu_x", "wave imu"}          # the golden device had no IMU data
        errs = []
        for i, c in enumerate(cmds):
            text = c.split(" ", 1)[1]
            if text in skip:
                continue
            got = rig.cmd(text)
            want = fw[i]
            if got is None:
                errs.append(f"{text!r}: no reply")
                continue
            if got["ok"] != want["ok"]:
                errs.append(f"{text!r}: ok {got['ok']} ({got.get('err')}), firmware {want['ok']}")
                continue
            got = {k: v for k, v in got.items() if k != "id"}
            want = {k: v for k, v in want.items() if k != "id"}
            shape_diff(got, want, repr(text), errs, extra_ok=("sensors",))
            if "err" in want and got.get("err") != want["err"]:
                errs.append(f"{text!r}: err {got.get('err')!r}, firmware {want['err']!r}")
        self.assertEqual(errs, [])
        rig.ok("sub diag features")
        rig.ok("autodiag start profile")             # DIAG frames come with Automatic Diagnostic only
        rig.run(3.0)
        self.assertIsNotNone(rig.col.diag)
        docs = json_frames("results_usb.bin")
        errs = shape_diff(rig.col.diag, docs[0], "diag") \
            + shape_diff(rig.col.features["adxl"], docs[1], "features.adxl", extra_ok=("bands",)) \
            + shape_diff(rig.col.features["xmic"], docs[2], "features.xmic")
        self.assertEqual(errs, [])

    def test_events_have_the_firmware_shapes(self):
        rig = Rig("unbalance")
        rig.ok("autodiag start")                     # alarms belong to Automatic Diagnostic
        rig.run(3.0)                                 # a monitor capture: capture_start/_done, alarm
        rig.ok("monitor off")                        # also stops Automatic Diagnostic: autodiag, alarm_clear
        rig.ok("cal start adxl_6pt")
        rig.ok("cal confirm", wait=1.0)
        self.assertTrue(any(e["step"] == 1 and not e["busy"] for e in rig.events("cal")))
        r = rig.ok("cal cancel")
        self.assertEqual((r["active"], r["done"], r["passed"], r["result"]), (False, True, False, "Cancelled"))
        rig.ok("cal start xmic_spl")
        self.assertEqual(rig.cmd("cal confirm")["err"], "value required: cal confirm <Ref level dB SPL>")
        self.assertEqual(rig.ok("cal confirm 94")["busy"], True)
        rig.run(1.0)
        fin = rig.events("cal")[-1]
        self.assertTrue(fin["done"] and fin["ok"] and fin["step"] == 1 and fin["result"].startswith("Ext mic "), fin)
        r = rig.ok("cal status")
        self.assertEqual((r["active"], r["done"], r["passed"]), (False, True, True))
        self.assertEqual(rig.ok("bump 1")["target"], 1)
        rig.run(2.0)
        self.assertTrue(rig.events("bump")[-1]["done"])
        self.assertEqual(len(rig.events("bump")[-1]["freqs"]), 2)
        rig.ok("baseline learn 3")
        rig.run(6.0)
        last = rig.events("baseline")[-1]
        self.assertEqual((last["count"], last["done"], last["valid"]), (3, True, True))
        rig.ok("selftest")
        rig.run(5.0)
        st = rig.events("selftest")[-1]
        self.assertTrue(st["done"])
        self.assertTrue(len(st["items"]) >= 8 and all(i["status"] in ("pass", "skip") for i in st["items"]), st)
        rig.ok("profile 3")
        rig.ok("profile 1")
        variants = {}
        for e in json_frames("events_ble.bin"):
            variants.setdefault(e["ev"], []).append(e)
        # firmware 1.4.0's "autodiag" event (SPEC 1.4 section 2), until the golden frames carry one
        variants.setdefault("autodiag", [{"t": "event", "ev": "autodiag", "on": True, "setup": "auto"}])
        errs, kinds = [], set()
        for e in rig.col.events:
            kinds.add(e["ev"])
            vs = variants.get(e["ev"])
            if not vs:
                errs.append(f"event {e['ev']!r} is not a firmware event")
                continue
            tries = [shape_diff(e, v, e["ev"]) for v in vs]
            if not any(not d for d in tries):
                errs.append("; ".join(min(tries, key=len)))
        for k in ("cal", "bump", "baseline", "selftest", "profile", "capture_start", "capture_done", "mode", "alarm",
                  "alarm_clear", "autodiag"):
            if k not in kinds:
                errs.append(f"no {k!r} event seen")
        self.assertEqual(sorted(set(errs)), [])
        self.assertEqual([(e["on"], e["setup"]) for e in rig.events("autodiag")], [(True, "auto"), (False, "auto")])

    def test_tasks_and_busy(self):
        rig = Rig()
        rig.ok("monitor off")
        rig.ok("bump 3")
        self.assertEqual(rig.cmd("measure")["err"], "Busy: bump")
        self.assertEqual(rig.cmd("selftest")["err"], "Busy: bump")
        self.assertEqual(rig.cmd("stream adxl")["err"], "Busy: bump")
        self.assertEqual(rig.cmd("profile 2")["err"], "Finish the running task first")
        rig.ok("cancel")
        self.assertTrue(rig.events("bump")[-1].get("cancelled"))
        self.assertEqual(rig.events("mode")[-1]["mode"], "idle")
        rig.ok("measure")
        self.assertEqual(rig.cmd("bump")["err"], "Busy: single", "tasks start only from idle / monitor")
        rig.ok("measure")                           # already measuring: accepted, no second capture
        rig.run(2.0)
        self.assertEqual(len(rig.events("capture_done")), 1)
        self.assertEqual(rig.events("mode")[-1]["mode"], "idle")
        self.assertEqual(rig.ok("hold on")["hold"], True)
        self.assertEqual(rig.ok("hold")["hold"], False)
        self.assertEqual(rig.ok("monitor on")["on"], True)
        rig.run(3.0)
        self.assertGreaterEqual(len(rig.events("capture_done")), 2, "monitoring captures again")

    def test_misc_commands(self):
        rig = Rig()
        self.assertEqual(rig.ok("mode")["mode"], "bin")
        self.assertEqual(rig.cmd("mode foo")["err"], "usage: mode text|bin")
        self.assertEqual(rig.cmd("frobnicate 1")["err"], "unknown command 'frobnicate' (try help)")
        self.assertEqual(rig.cmd("plot adxl")["err"], "plot needs text mode (binary links use stream)")
        r = rig.ok("name")
        self.assertEqual((r["name"], r["current"], r["reboot"]), ("MachineMedic-SIM1", "MachineMedic-SIM1", False))
        self.assertEqual(rig.ok("name Lab Bench")["reboot"], True)
        self.assertEqual(rig.ok("get ble.name")["value"], "Lab Bench")
        self.assertEqual(rig.ok("save")["deferred"], False)
        self.assertIn("ble", rig.ok("stats"))
        self.assertEqual(rig.ok("defaults keepcal")["keepcal"], True)
        self.assertEqual(rig.ok("get ble.name")["value"], "")
        self.assertEqual(rig.cmd("defaults now")["err"], "usage: defaults [keepcal]")
        self.assertEqual(rig.ok("cal list")["types"][0], {"key": "adxl_flat", "name": "Accel offset (flat)"})
        r = rig.ok("baseline status")
        self.assertEqual(r, {"re": "baseline", "ok": True, "id": rig.next_id, "valid": False, "count": 0, "target": 10,
                             "learning": False})
        self.assertEqual(rig.cmd("baseline learn 2")["err"], "captures must be 3..60")
        self.assertEqual(rig.cmd("bump 21")["err"], "hits must be 1..20")
        rig.send("x" * 200)
        rig.run(0.05)
        self.assertEqual(rig.col.responses[-1], {"re": "error", "ok": False, "err": "line too long (max 190)"})
        rig.send("\r\n\t version\r")               # CR ignored, tab = space, blank lines skipped
        rig.send("")
        rig.run(0.05)
        self.assertEqual(rig.col.responses[-1]["re"], "version")
        rig.send("#77 status")
        rig.run(0.05)
        self.assertEqual(rig.col.frames[-1].type, mp.FT_LIVE)

    def test_live_packets(self):
        rig = Rig("unbalance")
        n = len([f for f in rig.col.frames if f.type == mp.FT_LIVE])
        rig.run(3.05)
        lives = [f for f in rig.col.frames if f.type == mp.FT_LIVE]
        self.assertGreaterEqual(len(lives) - n, 3, "LIVE every ble.live ms (1 s) and after each analysis")
        live = rig.col.live
        self.assertEqual(live["modeName"], "monitor")
        self.assertEqual(live["sensorsPresent"], 0x3F)
        self.assertEqual(live["sensorsEnabled"], 0x3F)
        self.assertGreater(live["velRms"], 1.0)
        self.assertIsNotNone(live["tempC"])
        rig.ok("set ble.live 200")
        k = len(rig.col.frames)
        rig.run(1.0)
        self.assertGreaterEqual(sum(1 for f in rig.col.frames[k:] if f.type == mp.FT_LIVE), 4)

    def test_text_mode(self):
        rig = Rig()
        rig.send("mode text")
        rig.run(0.05)
        self.assertEqual(rig.col.texts[-1], "OK text mode\n")
        n = len(rig.chunks)
        rig.send("version")
        rig.run(2.0)
        self.assertEqual(len(rig.chunks), n, "text mode is not simulated: no frames")
        rig.send("mode bin")
        rig.run(0.05)
        self.assertEqual(rig.ok("version")["fw"], "1.4.0")


# ================================================================== stream ===
class StreamTests(unittest.TestCase):
    def start(self, rig, text):
        r = rig.ok(text)
        rig.run(0.5)                                 # settle
        return r

    def measure_rate(self, rig, seconds=2.0):
        before = {k: sum(c.frames for c in v) for k, v in rig.raw_by_sensor().items()}
        rig.run(seconds)
        after = {k: sum(c.frames for c in v) for k, v in rig.raw_by_sensor().items()}
        return {k: (after[k] - before.get(k, 0)) / seconds for k in after}

    def check_seq(self, chunks):
        self.assertEqual([c.seq for c in chunks], list(range(len(chunks))), "seq per sensor from 0, contiguous")

    def test_stream_adxl_imu(self):
        rig = Rig("healthy")
        n0 = len(rig.col.raw)
        r = self.start(rig, "stream adxl imu")
        self.assertEqual((r["sensor"], r["fs"], r["fsIn"], r["decim"], r["channels"], r["csv"]), ("adxl", 800, 800, 1, 3, False))
        self.assertEqual(r["sensors"], [{"sensor": "adxl", "fs": 800, "fsIn": 800, "decim": 1, "channels": 3},
                                        {"sensor": "imu", "fs": 833, "fsIn": 833, "decim": 1, "channels": 3}])
        rates = self.measure_rate(rig, 2.0)
        self.assertEqual(sorted(rates), ["adxl", "imu"])
        for name, fs in (("adxl", 800), ("imu", 833)):
            self.assertAlmostEqual(rates[name], fs, delta=0.01 * fs, msg=f"{name} sample rate")
        by = rig.raw_by_sensor(n0)
        for name, sid, fs in (("adxl", 0, 800.0), ("imu", 1, 833.0)):
            chunks = by[name]
            self.check_seq(chunks)
            self.assertTrue(all(c.sensor == sid and c.channels == 3 and c.fs == fs for c in chunks))
            self.assertLessEqual(max(c.frames for c in chunks), 384 // 2 // 3)
        a = raw_samples(by["adxl"])
        self.assertAlmostEqual(a[:, 2].mean(), 1.0, delta=0.02, msg="ADXL Z carries +1 g (Z up)")
        self.assertAlmostEqual(a[:, 0].mean(), 0.021, delta=0.01)
        self.assertAlmostEqual(a[:, 1].mean(), -0.007, delta=0.01)
        self.assertLess(a[:, 2].std(), 0.05, "healthy machine: small vibration")
        self.assertAlmostEqual(by["adxl"][0].scale, 0.0039, places=6)
        u = raw_samples(by["imu"])
        self.assertAlmostEqual(u[:, 2].mean(), 1.0, delta=0.02, msg="IMU Z carries +1 g")
        rig.ok("stream off")

    def test_stream_pdm_xmic(self):
        rig = Rig("healthy")
        n0 = len(rig.col.raw)
        r = self.start(rig, "stream pdm,xmic")
        self.assertEqual([s["sensor"] for s in r["sensors"]], ["pdm", "xmic"])
        self.assertEqual((r["sensor"], r["fs"], r["channels"]), ("pdm", 16000, 1))
        self.assertEqual((r["sensors"][1]["fs"], r["sensors"][1]["channels"]), (32000, 1))
        rates = self.measure_rate(rig, 2.0)
        self.assertAlmostEqual(rates["pdm"], 16000, delta=160)
        self.assertAlmostEqual(rates["xmic"], 32000, delta=320)
        by = rig.raw_by_sensor(n0)
        for name in ("pdm", "xmic"):
            chunks = by[name]
            self.check_seq(chunks)
            self.assertLessEqual(max(c.frames for c in chunks), 384 // 2)
            self.assertEqual(max(c.frames for c in chunks), 192, "full chunks at audio rates")
            counts = np.concatenate([np.asarray(c.data) for c in chunks])
            self.assertLess(np.abs(counts).max(), 32767, "no clipping")
            x = raw_samples(chunks)[:, 0]
            rms = float(np.sqrt(np.mean(x ** 2)))
            self.assertTrue(0.02 < rms < 2.0, f"{name} RMS {rms} Pa")
            self.assertLess(abs(x.mean()), 0.01)
        rig.ok("stream off")

    def test_single_sensor_reply_keeps_the_old_fields(self):
        rig = Rig()
        n0 = len(rig.col.raw)
        r = self.start(rig, "stream adxl")
        for k in ("sensor", "fs", "fsIn", "decim", "channels", "csv"):
            self.assertIn(k, r)
        self.assertEqual(r["sensor"], "adxl")
        self.assertEqual(r["sensors"], [{"sensor": "adxl", "fs": 800, "fsIn": 800, "decim": 1, "channels": 3}])
        rig.run(1.0)
        chunks = rig.raw_by_sensor(n0)["adxl"]
        self.check_seq(chunks)
        self.assertLessEqual(max(c.frames for c in chunks), 128)
        self.assertEqual(rig.ok("stream adxl csv")["csv"], False, "csv is a text-mode format; binary links get RAW")
        rig.ok("stream off")

    def test_query_off_and_errors(self):
        rig = Rig()
        r = rig.ok("stream")
        self.assertEqual((r["on"], r["sensors"]), (False, []))
        self.assertNotIn("sensor", r)
        rig.ok("stream xmic adxl,adxl")
        r = rig.ok("stream")
        self.assertEqual((r["on"], r["sensor"], r["sensors"]), (True, "adxl", ["adxl", "xmic"]))
        rig.run(0.5)
        r = rig.ok("stream off")
        self.assertEqual((r["on"], r["sensors"]), (False, []))
        n = len(rig.col.raw)
        rig.run(1.0)
        self.assertEqual(len(rig.col.raw), n, "no RAW after stream off")
        self.assertEqual(rig.ok("stream stop")["on"], False)
        for text, err in (("stream adxl imu csv", "csv streams one sensor"),
                          ("stream all csv", "csv streams one sensor"),
                          ("stream adxl foo", sim.STREAM_USAGE),
                          ("stream ,", sim.STREAM_USAGE),
                          ("stream env", sim.STREAM_USAGE)):
            with self.subTest(text=text):
                r = rig.cmd(text)
                self.assertEqual((r["ok"], r["err"]), (False, err))
        r = rig.ok("stream all")
        self.assertEqual([s["sensor"] for s in r["sensors"]], ["adxl", "imu", "pdm", "xmic"])
        rig.ok("stream off")
        rig.ok("set imu.en 0")
        self.assertEqual(rig.cmd("stream adxl imu")["err"], "imu is disabled")

    def test_captures_pause_while_streaming(self):
        rig = Rig("unbalance")
        rig.ok("autodiag start profile")
        rig.run(3.0)                                 # monitoring with Automatic Diagnostic
        self.assertTrue(rig.events("capture_done"))
        rig.ok("stream adxl imu")
        self.assertEqual(rig.events("mode")[-1]["mode"], "stream")
        self.assertEqual(rig.cmd("autodiag start")["err"], "Busy: stream")
        n_cap = len(rig.events("capture_start"))
        n_diag = sum(1 for f in rig.col.frames if f.type == mp.FT_DIAG)
        self.assertGreater(n_diag, 0)
        rig.run(6.0)
        self.assertEqual(len(rig.events("capture_start")), n_cap, "no captures while streaming")
        self.assertEqual(sum(1 for f in rig.col.frames if f.type == mp.FT_DIAG), n_diag)
        rig.send("status")
        rig.run(0.05)
        self.assertEqual(rig.col.live["modeName"], "stream")
        self.assertTrue(rig.col.live["flags"]["streaming"])
        self.assertEqual(rig.cmd("measure")["err"], "Busy: stream")
        self.assertEqual(rig.cmd("wave adxl")["err"], "not available while streaming")
        self.assertEqual(rig.cmd("monitor off")["err"], "Busy: stream")
        self.assertTrue(rig.ok("spec adxl_z"), "the last spectra are still served")
        rig.ok("stream off")
        self.assertEqual(rig.events("mode")[-1]["mode"], "monitor")
        rig.run(3.0)
        self.assertGreater(len(rig.events("capture_start")), n_cap, "monitoring resumes after the stream")
        self.assertGreater(sum(1 for f in rig.col.frames if f.type == mp.FT_DIAG), n_diag, "and so does the diagnosis")
        rig.send("status")
        rig.run(0.05)
        self.assertFalse(rig.col.live["flags"]["streaming"])

    def test_restart_and_cancel(self):
        rig = Rig()
        rig.ok("stream adxl")
        rig.run(0.5)
        n0 = len(rig.col.raw)
        r = rig.ok("stream imu xmic")               # restart with other sensors: new seq counters
        self.assertEqual([s["sensor"] for s in r["sensors"]], ["imu", "xmic"])
        rig.run(0.5)
        by = rig.raw_by_sensor(n0)
        self.assertLessEqual(len(by.get("adxl", [])), 1, "the ADXL stopped (after its last partial chunk)")
        self.check_seq(by["imu"])
        self.check_seq(by["xmic"])
        rig.ok("cancel")
        self.assertEqual(rig.ok("stream")["on"], False)
        self.assertEqual(rig.events("mode")[-1]["mode"], "monitor")

    def test_scenario_physics(self):
        def stream(scenario, text, seconds=2.0):
            rig = Rig(scenario, seed=5)
            rig.ok("monitor off")
            n0 = len(rig.col.raw)
            rig.ok(text)
            rig.run(seconds)
            rig.ok("stream off")
            return rig.raw_by_sensor(n0)

        def spectrum(x, fs):
            x = x - x.mean()
            a = np.abs(np.fft.rfft(x * np.hanning(len(x))))
            return np.fft.rfftfreq(len(x), 1 / fs), a

        f1 = 1480 / 60
        # unbalance: strong 1X on the radial axes, little axial
        by = stream("unbalance", "stream adxl imu")
        a = raw_samples(by["adxl"])
        f, sp = spectrum(a[:, 1], 800.0)
        self.assertAlmostEqual(f[np.argmax(sp)], f1, delta=0.6, msg="unbalance: 1X dominates")
        self.assertGreater(a[:, 1].std(), 3 * a[:, 0].std(), "radial >> axial")
        u = raw_samples(by["imu"])
        ratio = u[:, 1].std() / a[:, 1].std()
        self.assertTrue(0.6 < ratio < 1.0, f"the IMU sees the vibration somewhat attenuated ({ratio:.2f})")
        corr = np.corrcoef(a[:1600, 1], np.interp(np.arange(1600) / 800.0, np.arange(len(u)) / 833.0, u[:, 1]))[0, 1]
        self.assertGreater(corr, 0.8, "ADXL and IMU see the same (coherent) vibration")
        # bearing outer race: impacts at BPFO ringing a resonance -> impulsive, envelope line at BPFO
        z_out = raw_samples(stream("bearing_outer", "stream adxl", 4.0)["adxl"])[:, 2]
        z_ok = raw_samples(stream("healthy", "stream adxl", 4.0)["adxl"])[:, 2]

        def kurt(x):
            d = x - x.mean()
            return float(np.mean(d ** 4) / np.mean(d ** 2) ** 2)

        self.assertGreater(kurt(z_out), kurt(z_ok) + 0.5, "bearing impacts make the signal impulsive")
        spec = np.fft.rfft(z_out - z_out.mean())
        freqs = np.fft.rfftfreq(len(z_out), 1 / 800.0)
        spec[(freqs < 200) | (freqs > 380)] = 0             # the resonance band (enva.lo..hi)
        env = np.abs(np.fft.ifft(np.concatenate([2 * spec, np.zeros(len(z_out) - len(spec))])))   # analytic signal
        fe, se = spectrum(env, 800.0)
        band = (fe > 30) & (fe < 200)
        self.assertAlmostEqual(fe[band][np.argmax(se[band])], 3.5848 * f1, delta=1.5, msg="envelope peak at BPFO")
        # electrical: 100 Hz (2x line) hum in the sound
        x = raw_samples(stream("electrical", "stream xmic", 1.0)["xmic"])[:, 0]
        f, sp = spectrum(x, 32000.0)
        self.assertAlmostEqual(f[np.argmax(sp)], 100.0, delta=2.0, msg="electrical: 2x line hum")

        # cavitation: broadband 2-10 kHz far above a healthy machine
        def hf_rms(x):
            f, sp = spectrum(x, 32000.0)
            return float(np.sqrt(np.sum(sp[(f > 2000) & (f < 10000)] ** 2)))

        cav = raw_samples(stream("cavitation", "stream xmic", 1.0)["xmic"])[:, 0]
        ok = raw_samples(stream("healthy", "stream xmic", 1.0)["xmic"])[:, 0]
        self.assertGreater(hf_rms(cav), 4 * hf_rms(ok), "cavitation broadband 2-10 kHz")

    def test_signals_are_continuous_across_chunks(self):
        rig = Rig("unbalance", seed=2)
        rig.ok("monitor off")
        n0 = len(rig.col.raw)
        rig.ok("stream adxl")
        rig.run(1.0)
        rig.ok("stream off")
        chunks = rig.raw_by_sensor(n0)["adxl"]
        y = raw_samples(chunks)[:, 1]
        edges = np.cumsum([c.frames for c in chunks])[:-1]
        d = np.abs(np.diff(y))
        self.assertLess(d[edges - 1].mean(), 2.0 * d.mean(), "no jumps where chunks join")

    def test_set_scenario_while_streaming(self):
        rig = Rig("healthy", seed=4)
        n0 = len(rig.col.raw)
        rig.ok("stream adxl")
        rig.run(1.0)
        quiet = raw_samples(rig.raw_by_sensor(n0)["adxl"])[:, 1].std()
        rig.link.set_scenario("unbalance")
        n1 = len(rig.col.raw)
        rig.run(1.0)
        loud = raw_samples(rig.raw_by_sensor(n1)["adxl"])[:, 1].std()
        self.assertGreater(loud, 3 * quiet, "the stream follows the new machine at once")
        self.check_seq(rig.raw_by_sensor(n0)["adxl"])
        self.assertEqual(rig.ok("stream")["on"], True)

    def test_mic_scale_follows_calibration(self):
        rig = Rig()
        rig.ok("set cal.xmic.db 112.5")
        n0 = len(rig.col.raw)
        rig.ok("stream xmic")
        rig.run(0.2)
        c = rig.raw_by_sensor(n0)["xmic"][0]
        self.assertAlmostEqual(c.scale, 20e-6 * 10 ** (112.5 / 20) / 32768, delta=1e-9)
        self.assertEqual(c.fs, 32000.0)

    def test_stream_cpu_budget(self):
        rig = Rig("bearing_inner", binary=True)
        sink = []
        rig.link.on_data = lambda b: sink.append(len(b))         # measure the simulator, not the decoder
        rig.send("#1 stream all")
        rig.run(0.1)
        t0 = time.process_time()
        rig.run(10.0)
        cpu = (time.process_time() - t0) / 10.0
        self.assertGreater(sum(sink), 10 * 2 * (800 * 3 + 833 * 3 + 16000 + 32000), "all four sensors streamed")
        self.assertLess(cpu, 0.10, f"4-sensor stream costs {cpu:.1%} of a core")


# ========================================================== manual analysis ===
class ManualAnalysisTests(unittest.TestCase):
    """Firmware 1.4.0's default: every measurement, no diagnosis and no alarms."""

    def test_manual_measure_has_measurements_but_no_diagnosis(self):
        rig = Rig("unbalance")
        rig.ok("sub all")
        rig.ok("monitor off")
        n0, e0 = len(rig.col.frames), len(rig.col.events)
        rig.ok("measure", wait=2.0)
        types = [f.type for f in rig.col.frames[n0:]]
        self.assertNotIn(mp.FT_DIAG, types)
        self.assertIsNone(rig.col.diag)
        for t in (mp.FT_FEATURES, mp.FT_SPECTRUM, mp.FT_WAVEFORM, mp.FT_LIVE):
            self.assertIn(t, types)
        self.assertEqual(sorted(rig.col.features), ["adxl", "imu", "pdm", "xmic"])
        evs = [e["ev"] for e in rig.col.events[e0:]]
        self.assertIn("capture_done", evs)
        self.assertNotIn("alarm", evs, "no alarms in manual analysis")
        live = rig.col.live
        self.assertEqual((live["alarmLevel"], live["health"], live["topFault"], live["topConf"]), (0, 0, 0, 0))
        self.assertIsNone(live["anomaly"])
        self.assertFalse(live["flags"]["alarmLatched"])
        self.assertEqual(live["isoZoneName"], "C", "the ISO zone stays: a measurement reference")
        self.assertEqual(rig.col.features["adxl"]["zone"], "C")
        self.assertGreater(live["velRms"], 2.0)
        # recording in manual analysis: captures, but no diagnosis and no alarm
        rig.ok("monitor on")
        rig.run(6.0)
        self.assertGreaterEqual(len(rig.events("capture_done")), 3)
        self.assertNotIn(mp.FT_DIAG, [f.type for f in rig.col.frames])
        self.assertEqual(rig.events("alarm"), [])
        # a learned baseline brings no anomaly score without Automatic Diagnostic
        rig.ok("monitor off")
        rig.ok("baseline learn 3")
        rig.run(6.0)
        self.assertTrue(rig.events("baseline")[-1]["valid"])
        rig.ok("measure", wait=2.0)
        self.assertTrue(rig.col.live["flags"]["baseline"])
        self.assertIsNone(rig.col.live["anomaly"])
        self.assertIsNone(rig.col.diag)

    def test_manual_frames_have_the_firmware_shapes(self):
        """golden manual_usb.bin (firmware 1.4.0, Automatic Diagnostic off): LIVE without diagnosis, FEATURES with
        the six bands, HELLO with autodiag off."""
        if not os.path.exists(os.path.join(GOLDEN, "manual_usb.bin")):
            self.skipTest("golden manual_usb.bin (firmware 1.4.0) not present")
        frames = []
        parser = mp.FrameParser(frames.append)
        with open(os.path.join(GOLDEN, "manual_usb.bin"), "rb") as fh:
            parser.push(fh.read())
        g_feat = {d["src"]: d for d in (mp.decode_json(f.payload) for f in frames if f.type == mp.FT_FEATURES)}
        g_live = [mp.decode_live(f.payload) for f in frames if f.type == mp.FT_LIVE][-1]
        g_hello = [mp.decode_json(f.payload) for f in frames if f.type == mp.FT_HELLO][-1]
        self.assertNotIn(mp.FT_DIAG, [f.type for f in frames])
        rig = Rig("unbalance")
        rig.ok("sub features")
        rig.ok("monitor off")
        rig.ok("measure", wait=2.0)
        rig.send("status")
        rig.run(0.05)
        live = rig.col.live
        for k in ("alarmLevel", "health", "topFault", "topConf", "anomaly"):
            self.assertEqual(live[k], g_live[k], k)
        self.assertEqual(live["flags"]["alarmLatched"], g_live["flags"]["alarmLatched"])
        self.assertEqual(rig.col.hello["autodiag"], g_hello["autodiag"] | {"setup": "auto"})
        errs = shape_diff(rig.col.hello, g_hello, "hello", extra_ok=("streamMax",))
        for src in sorted(g_feat):
            errs += shape_diff(rig.col.features[src], g_feat[src], "features." + src)
        self.assertEqual(errs, [])
        self.assertEqual(sorted(rig.col.features["adxl"]["bands"]), sorted(g_feat["adxl"]["bands"]))

    def test_trend_records_in_manual_mode(self):
        rig = Rig("looseness")
        rig.ok("monitor off")
        n = rig.ok("log count")["count"]
        rig.ok("measure", wait=2.0)
        self.assertEqual(rig.ok("log count")["count"], n, "no log-on-alarm without alarms")
        total = rig.ok("log now")["count"]
        rig.ok(f"log get {total - 1} 1")
        rec = rig.col.trend[-1]
        self.assertEqual((rec["index"], rec["manual"], rec["alarm"], rec["level"]), (total - 1, True, False, 0))
        self.assertEqual((rec["topFaultKey"], rec["topConf"]), ("none", 0))
        self.assertIsNone(rec["health"], "health n/a (0xFF)")
        self.assertIsNone(rec["anomaly"], "anomaly n/a (0xFF)")
        self.assertGreater(rec["velRms"], 1.0, "the measurements are logged")
        self.assertIsNotNone(rec["kurtosis"])
        # with Automatic Diagnostic a record carries the diagnosis (and an alarm logs one by itself)
        rig.ok("autodiag start profile")
        rig.ok("measure", wait=2.0)
        self.assertEqual(rig.ok("log count")["count"], total + 1, "log on alarm")
        total = rig.ok("log now")["count"]
        rig.ok(f"log get {total - 2} 2")
        alarm_rec, rec = rig.col.trend[-2:]
        self.assertTrue(alarm_rec["alarm"])
        self.assertEqual((rec["topFaultKey"], rec["level"]), ("looseness", 2))
        self.assertGreater(rec["topConf"], 0)
        self.assertIsNotNone(rec["health"])
        self.assertIsNotNone(rec["anomaly"])


# ===================================================== automatic diagnostic ===
class AutodiagTests(unittest.TestCase):
    def test_status_start_stop_and_events(self):
        rig = Rig("unbalance")
        self.assertEqual(rig.ok("autodiag")["on"], False)
        r = rig.ok("autodiag status")
        self.assertEqual({k: r[k] for k in ("re", "ok", "on", "setup")}, {"re": "autodiag", "ok": True, "on": False, "setup": "auto"})
        self.assertEqual(rig.events("autodiag"), [])
        # started while recording (the demo records from power-up): the stop leaves the recording running
        n_mode = len(rig.events("mode"))
        r = rig.ok("autodiag start")
        self.assertEqual((r["on"], r["setup"]), (True, "auto"))
        self.assertEqual(rig.events("autodiag"), [{"t": "event", "ev": "autodiag", "on": True, "setup": "auto"}])
        rig.ok("autodiag start auto")
        self.assertEqual(len(rig.events("autodiag")), 1, "no change, no event")
        self.assertEqual(rig.ok("autodiag start profile")["setup"], "profile")
        self.assertEqual(rig.events("autodiag")[-1], {"t": "event", "ev": "autodiag", "on": True, "setup": "profile"})
        self.assertEqual(rig.link.firmware.val("diag.setup"), 1, "the argument is stored in diag.setup")
        if "diag.setup" in sim.SCHEMA_BY_KEY:
            self.assertEqual(rig.ok("get diag.setup")["value"], "1")
            rig.ok("set diag.setup 0")
            self.assertEqual(rig.events("autodiag")[-1]["setup"], "auto", "a changed setup is announced")
            rig.ok("autodiag start profile")
        rig.run(3.0)                                 # a monitor capture: DIAG and an alarm (unbalance: warning)
        self.assertIsNotNone(rig.col.diag)
        self.assertEqual(rig.events("alarm")[-1]["fault"], "unbalance")
        rig.send("status")
        rig.run(0.05)
        self.assertTrue(rig.col.live["flags"]["alarmLatched"])
        self.assertEqual(rig.col.live["topFaultKey"], "unbalance")
        n_clear, n_ad = len(rig.events("alarm_clear")), len(rig.events("autodiag"))
        n_ev = len(rig.col.events)
        r = rig.ok("autodiag stop")
        self.assertEqual((r["on"], r["setup"]), (False, "profile"))
        self.assertEqual([e["ev"] for e in rig.col.events[n_ev:]], ["alarm_clear", "autodiag"], "the raised alarm is cleared")
        self.assertEqual(len(rig.events("autodiag")), n_ad + 1)
        self.assertEqual(len(rig.events("alarm_clear")), n_clear + 1)
        self.assertEqual(len(rig.events("mode")), n_mode, "it had not started the recording")
        rig.send("status")
        rig.run(0.05)
        live = rig.col.live
        self.assertEqual(live["modeName"], "monitor")
        self.assertEqual((live["alarmLevel"], live["health"], live["topFault"], live["topConf"]), (0, 0, 0, 0))
        self.assertIsNone(live["anomaly"])
        self.assertFalse(live["flags"]["alarmLatched"])
        n_diag = sum(1 for f in rig.col.frames if f.type == mp.FT_DIAG)
        n_cap = len(rig.events("capture_done"))
        rig.run(3.0)
        self.assertGreater(len(rig.events("capture_done")), n_cap, "still recording")
        self.assertEqual(sum(1 for f in rig.col.frames if f.type == mp.FT_DIAG), n_diag, "no DIAG after the stop")
        rig.ok("autodiag stop")
        self.assertEqual(len(rig.events("autodiag")), n_ad + 1, "already off: no event")

    def test_start_from_idle_records_and_stopping_the_recording_stops_it(self):
        rig = Rig("misalignment")
        rig.ok("monitor off")
        self.assertEqual(rig.events("mode")[-1]["mode"], "idle")
        rig.ok("autodiag start profile")
        self.assertEqual(rig.events("mode")[-1]["mode"], "monitor", "it started the recording")
        rig.run(3.0)
        self.assertTrue(rig.events("alarm"))
        n_clear = len(rig.events("alarm_clear"))
        self.assertEqual(rig.ok("monitor off")["on"], False)   # stopping the recording stops Automatic Diagnostic
        self.assertEqual([e["ev"] for e in rig.col.events[-3:]], ["alarm_clear", "autodiag", "mode"], "firmware order")
        self.assertEqual(rig.events("autodiag")[-1], {"t": "event", "ev": "autodiag", "on": False, "setup": "profile"})
        self.assertEqual(len(rig.events("alarm_clear")), n_clear + 1)
        self.assertEqual(rig.ok("autodiag")["on"], False)
        # started from idle, then "autodiag stop": the recording it started ends too
        rig.ok("autodiag start")
        self.assertEqual(rig.events("mode")[-1]["mode"], "monitor")
        rig.ok("autodiag stop")
        self.assertEqual(rig.events("mode")[-1]["mode"], "idle")
        n_cap = len(rig.events("capture_start"))
        rig.run(3.0)
        self.assertEqual(rig.ok("monitor")["on"], False)
        self.assertEqual(len(rig.events("capture_start")), n_cap, "no recording after the stop")

    def test_busy_and_errors(self):
        rig = Rig()
        rig.ok("monitor off")
        self.assertEqual(rig.cmd("autodiag start x")["err"], "unknown setup 'x' (auto|profile)")
        self.assertEqual(rig.cmd("autodiag frob")["err"], sim.AUTODIAG_USAGE)
        rig.ok("bump 3")
        self.assertEqual(rig.cmd("autodiag start")["err"], "Busy: bump")
        self.assertEqual(rig.ok("autodiag stop")["on"], False, "stopping is always possible")
        rig.ok("cancel")
        rig.ok("measure")
        self.assertEqual(rig.cmd("autodiag start auto")["err"], "Busy: single")
        rig.run(2.0)
        rig.ok("stream adxl")
        self.assertEqual(rig.cmd("autodiag start")["err"], "Busy: stream")
        rig.ok("stream off")
        for k in ("adxl", "imu", "pdm", "xmic"):
            rig.ok(f"set {k}.en 0")
        self.assertEqual(rig.cmd("autodiag start")["err"], "No sensor enabled")
        self.assertEqual(rig.events("autodiag"), [], "nothing changed, nothing announced")
        self.assertEqual(rig.ok("autodiag")["on"], False)

    def test_start_at_power_up(self):
        rig = Rig("bearing_outer")
        self.assertEqual(rig.ok("get diag.auto")["value"], "0", "off by default")
        rig.ok("set diag.auto 1")
        rig.ok("set mon.auto 0")
        self.assertEqual(rig.ok("autodiag")["on"], False, "the setting acts at the next start")

        def reopen():
            rig.close()
            drive(rig.link.open())
            rig.send("mode bin")
            rig.run(0.05)
            return rig.col.hello

        h = reopen()
        self.assertEqual(h["autodiag"], {"on": True, "setup": "auto"})
        self.assertEqual(h["mode"], "monitor", "Automatic Diagnostic started the recording")
        rig.run(3.0)
        self.assertEqual(rig.col.diag["findings"][0]["f"], "bearing_wear", "setup auto: no bearing details")
        rig.ok("autodiag stop")
        self.assertEqual(rig.events("mode")[-1]["mode"], "idle", "the recording it started ends with it")
        rig.ok("set mon.auto 1")                     # recording at power-up too: the stop leaves it running
        h = reopen()
        self.assertEqual((h["mode"], h["autodiag"]["on"]), ("monitor", True))
        rig.ok("autodiag stop")
        self.assertEqual(rig.ok("monitor")["on"], True)
        rig.ok("set diag.auto 0")
        self.assertEqual(reopen()["autodiag"], {"on": False, "setup": "auto"})

    def test_settings_added_by_1_4(self):
        rig = Rig()
        fw = rig.link.firmware
        for key, default in sim.FW14_DEFAULTS.items():
            with self.subTest(key=key):
                self.assertAlmostEqual(float(fw.val(key)), float(default), msg="spec default (registry or fallback)")
                if key in sim.SCHEMA_BY_KEY:
                    self.assertAlmostEqual(float(rig.ok(f"get {key}")["value"]), float(default))
        self.assertEqual(fw.band_edges(), [0.2, 0.8, 1.2, 2.2, 3.8, 10.2])


# ================================================================ six bands ===
class SixBandTests(unittest.TestCase):
    SUBS = "features spec:adxl_x spec:adxl_y spec:adxl_z spec:imu_z"

    def measure(self, scenario, seed=11):
        rig = Rig(scenario, seed=seed)
        rig.ok("monitor off")
        rig.ok("sub " + self.SUBS)
        rig.ok("measure", wait=2.0)
        return rig

    @staticmethod
    def bands(rig, ax="z"):
        f = rig.col.features["adxl"]
        return f["bands"]["f1"], f["axes"][ax]["bands"]

    def test_features_carry_the_six_bands(self):
        rig = self.measure("unbalance")
        for src, hi in (("adxl", 360.0), ("imu", 374.9)):
            f = rig.col.features[src]
            meta = f["bands"]
            self.assertEqual(sorted(meta), ["edges", "f1", "hiHz", "unit"])
            self.assertEqual(meta["edges"], [0.2, 0.8, 1.2, 2.2, 3.8, 10.2])
            self.assertEqual(meta["unit"], "mm/s")
            self.assertEqual(meta["hiHz"], hi, "band 6 ends at vib.hi within the usable band (0.45 fs)")
            self.assertAlmostEqual(meta["f1"], f["speed"]["hz"], delta=0.006, msg="the 1X the orders use")
            for ax in "xyz":
                rows = f["axes"][ax]["bands"]
                self.assertEqual([len(r) for r in rows], [3] * 6)
                total = math.sqrt(sum(r[0] ** 2 for r in rows))
                self.assertAlmostEqual(total, f["axes"][ax]["velRms"], delta=0.004 + 0.002 * total,
                                       msg="the six bands add up to the overall velocity")
        self.assertNotIn("bands", rig.col.features["xmic"])

    def test_bands_point_to_the_fault_family(self):
        f1, z = self.bands(self.measure("unbalance"))
        rms = [r[0] for r in z]
        self.assertEqual(int(np.argmax(rms)), 1, "unbalance: the 1X band")
        self.assertGreater(rms[1], 5 * max(rms[:1] + rms[2:]))
        self.assertAlmostEqual(z[1][1] / f1, 1.0, delta=0.02)
        rig = self.measure("misalignment")
        for ax in ("z", "x"):
            f1, b = self.bands(rig, ax)
            self.assertEqual(int(np.argmax([r[0] for r in b])), 2, f"misalignment: the 2X band is strongest ({ax})")
            self.assertAlmostEqual(b[2][1] / f1, 2.0, delta=0.02)
        healthy = self.bands(self.measure("healthy"))[1]
        f1, z = self.bands(self.measure("bearing_outer"))
        # the 6205's BPFO is 3.58X: the 3X band (2.2-3.8X) holds it, the 4-10X band its 2nd harmonic
        self.assertAlmostEqual(z[3][1] / f1, 3.5848, delta=0.03, msg="BPFO")
        self.assertAlmostEqual(z[4][1] / f1, 2 * 3.5848, delta=0.03, msg="BPFO series in the 4-10X band")
        self.assertGreater(z[4][0], 3 * healthy[4][0])
        self.assertGreater(z[5][0], 5 * healthy[5][0], ">10X: the resonance the impacts ring")
        f1, z = self.bands(self.measure("bearing_inner"))
        self.assertAlmostEqual(z[4][1] / f1, 5.4152, delta=0.03, msg="BPFI in the 4-10X band")
        self.assertGreater(z[4][0], 5 * healthy[4][0])
        f1, z = self.bands(self.measure("gear_mesh"))
        self.assertEqual(int(np.argmax([r[0] for r in z])), 5)
        self.assertAlmostEqual(z[5][1] / f1, 13.0, delta=0.05, msg="gear mesh (13 teeth) above 10X")

    def test_bands_follow_from_the_sent_spectrum(self):
        for scenario in ("unbalance", "bearing_outer", "looseness"):
            rig = self.measure(scenario)
            lo, vhi = float(rig.ok("get vib.lo")["value"]), float(rig.ok("get vib.hi")["value"])
            for src, axes in (("adxl", "xyz"), ("imu", "z")):
                f = rig.col.features[src]
                meta = f["bands"]
                for ax in axes:
                    with self.subTest(scenario=scenario, src=src, axis=ax):
                        sp = rig.col.spectra[f"{src}_{ax}"]
                        self.assertEqual(sp.capture_id, f["cid"])
                        calc = bands_from_spectrum(sp, sp.speed_hz, lo, min(vhi, 0.45 * f["fs"]), meta["edges"], HANN_ENBW)
                        for got, want in zip(f["axes"][ax]["bands"], calc):
                            self.assertAlmostEqual(got[0], want[0], delta=0.0006 + 0.002 * want[0])
                            if not want[3]:                     # no near-tie: the same peak bin
                                self.assertAlmostEqual(got[1], want[1], delta=0.02)
                                self.assertAlmostEqual(got[2], want[2], delta=0.0006 + 0.002 * want[2])
        # the peak amplitude is the line's RMS: unbalance 1X (3.4 mm/s on Z in the model) within its band
        rig = self.measure("unbalance")
        z = rig.col.features["adxl"]["axes"]["z"]["bands"]
        self.assertAlmostEqual(z[1][2], 3.4, delta=0.25)
        self.assertLessEqual(z[1][2], z[1][0] + 0.001)

    def test_band_edges_follow_the_settings(self):
        rig = Rig("unbalance", seed=11)
        rig.ok("monitor off")
        rig.ok("sub features spec:adxl_z")
        put_setting(rig, "band.e1", 1.3)             # e1 > e2: not increasing, the analyzer sorts them
        put_setting(rig, "band.e2", 0.9)
        put_setting(rig, "band.e5", 30.0)            # band 6 would start above vib.hi
        rig.ok("measure", wait=2.0)
        f = rig.col.features["adxl"]
        self.assertEqual(f["bands"]["edges"], [0.2, 0.9, 1.3, 2.2, 3.8, 30])
        z = f["axes"]["z"]["bands"]
        self.assertEqual(z[5], [None, None, None], "band 6 lies above vib.hi: not measured")
        total = math.sqrt(sum(r[0] ** 2 for r in z[:5]))
        self.assertAlmostEqual(total, f["axes"]["z"]["velRms"], delta=0.004 + 0.002 * total)
        sp = rig.col.spectra["adxl_z"]
        calc = bands_from_spectrum(sp, sp.speed_hz, 10.0, 360.0, f["bands"]["edges"], HANN_ENBW)
        self.assertEqual(calc[5][0], None)
        for got, want in zip(z[:5], calc[:5]):
            self.assertAlmostEqual(got[0], want[0], delta=0.0006 + 0.002 * want[0])


# =================================================== spectrum amplitudes ===
class SpectrumAmplitudeTests(unittest.TestCase):
    """Amplitude-corrected Hann spectra (ENBW 1.5) like the firmware's (dsp/SpectrumTools.cpp): one spectral line reads
    one amplitude - its bin (on-bin), the peak list, the orders and the six-band largest line (powerSum, toneRms)."""

    @staticmethod
    def line_1x(rig):
        """1X of ADXL Z in mm/s: (peak list entry, orders[1X], band 2 row, SPECTRUM bin -> velocity, 1X Hz, bin offset)."""
        z = rig.col.features["adxl"]["axes"]["z"]
        sp = rig.col.spectra["adxl_z"]
        f1, df = sp.speed_hz, sp.df
        kc = int(round(f1 / df))
        k = max(range(kc - 2, kc + 3), key=lambda kk: sp.values[kk])
        vbin = sp.values[k] * G_MMS2 / (2 * math.pi * k * df)
        peak = next(p for p in z["peaks"] if abs(p[0] - f1) < 0.5 * df)
        return peak, z["orders"][1], z["bands"][1], vbin, f1, k - f1 / df

    def test_one_line_reads_one_amplitude(self):
        # the demo machine (SimLink's default seed), bearing outer race: 1X 0.55 mm/s on Z in the model (+/-3 % jitter)
        rig = Rig("bearing_outer", seed=None)
        rig.ok("monitor off")
        rig.ok("sub features spec:adxl_z")
        for _ in range(3):
            rig.ok("measure", wait=2.0)
            peak, order, band, vbin, f1, off = self.line_1x(rig)
            with self.subTest(f1=f1):
                self.assertLess(abs(off), 0.2, "the demo's 1X sits near a bin centre")
                for name, v in (("peak list", peak[1]), ("band's largest line", band[2]), ("SPECTRUM bin", vbin)):
                    self.assertAlmostEqual(v, order, delta=0.02 * order, msg=f"{name} vs orders[1X]")
                self.assertAlmostEqual(order, 0.55, delta=0.05, msg="the line's RMS")
                self.assertAlmostEqual(peak[0], f1, delta=0.05, msg="interpolated peak frequency")
                self.assertAlmostEqual(band[1], f1, delta=0.05)

    def test_bins_follow_the_hann_window(self):
        """Off-centre lines show the Hann scalloping in their bin (W(d) = sinc(d) / (1 - d^2)); the line RMS does not."""
        self.assertEqual((sim._hann_amp(0.0), sim._hann_amp(1.0), sim._hann_amp(-1.0)), (1.0, 0.5, 0.5))
        self.assertAlmostEqual(sim._hann_amp(0.5), 0.8488, places=4)        # -1.42 dB at half a bin
        pw = np.zeros(64)
        sim._add_line(pw, 1.0, 20.3, 2.0)
        self.assertAlmostEqual(float(np.sum(pw)), HANN_ENBW * 4.0, delta=0.002, msg="sum = ENBW x amp^2")
        self.assertAlmostEqual(sim._power_sum(np.sqrt(pw), 20), 2.0, delta=0.002, msg="powerSum = the line's RMS")
        for seed in (7, 11, 3):
            rig = Rig("bearing_outer", seed=seed)
            rig.ok("monitor off")
            rig.ok("sub features spec:adxl_z")
            rig.ok("measure", wait=2.0)
            peak, order, band, vbin, f1, off = self.line_1x(rig)
            with self.subTest(seed=seed):
                self.assertAlmostEqual(vbin, order * sim._hann_amp(off), delta=0.015 * order)
                self.assertAlmostEqual(peak[1], order, delta=0.002)
                self.assertAlmostEqual(band[2], order, delta=0.002)

    def test_band_power_and_noise_level(self):
        """Band values are sqrt(sum a^2 / ENBW) with the Hann ENBW (1.5); noise bins sit at the ENBW-raised level, so
        a pure-noise band keeps the model's noise RMS (ADXL345: 0.12 mg per 0.39 Hz bin)."""
        self.assertEqual(sim.SPEC_ENBW, HANN_ENBW)
        rig = Rig("healthy", seed=5)
        rig.ok("monitor off")
        rig.ok("sub features spec:adxl_x spec:adxl_y spec:adxl_z spec:xmic")
        rig.ok("measure", wait=2.0)
        lo, hi = float(rig.ok("get vib.lo")["value"]), 0.45 * 800
        for ax in "xyz":
            with self.subTest(axis=ax):
                sp = rig.col.spectra["adxl_" + ax]
                a = np.asarray(sp.values)
                f = np.arange(len(a)) * sp.df
                m = (f >= lo) & (f <= hi)
                vel = a[m] * G_MMS2 / (2 * math.pi * f[m])
                self.assertAlmostEqual(math.sqrt(float(np.sum(vel ** 2)) / HANN_ENBW),
                                       rig.col.features["adxl"]["axes"][ax]["velRms"], delta=0.01 * 0.5)
                noise = (f > 120) & (f < 350)           # no line of the healthy machine up there
                self.assertAlmostEqual(math.sqrt(float(np.mean(a[noise] ** 2)) / HANN_ENBW), 0.00012, delta=0.1 * 0.00012)
        a = np.asarray(rig.col.spectra["xmic"].values)
        spl = 20 * math.log10(math.sqrt(float(np.sum(a[1:] ** 2)) / HANN_ENBW) / 20e-6)
        self.assertAlmostEqual(spl, rig.col.features["xmic"]["dbspl"], delta=0.15, msg="the SPL the FEATURES report")


# ================================================================ averaging ===
class AveragingTests(unittest.TestCase):
    def measure(self, avg, mode=0, scenario="healthy", seed=3):
        """measure with fft.avg / fft.avgmode; returns (rig, first frame, first event, [(mode, progress) / 0.5 s])."""
        rig = Rig(scenario, seed=seed)
        rig.ok("monitor off")
        rig.ok(f"set fft.avg {avg}")
        rig.ok(f"set fft.avgmode {mode}")
        rig.ok("sub spec:adxl_z features")
        n0, e0 = len(rig.col.frames), len(rig.col.events)
        rig.ok("measure")
        prog = []
        for _ in range(int(avg * 1.3 / 0.5) + 4):
            rig.run(0.5)
            rig.send("status")
            rig.run(0.01)
            prog.append((rig.col.live["modeName"], rig.col.live["progress"]))
        return rig, n0, e0, prog

    @staticmethod
    def scatter(s):
        """Coefficient of variation of the noise power 110..350 Hz (a healthy machine has no line there)."""
        a = np.asarray(s.values)
        f = np.arange(len(a)) * s.df
        p = a[(f > 110) & (f < 350)] ** 2
        return float(p.std() / p.mean())

    def test_measure_combines_fft_avg_captures(self):
        rig, n0, e0, prog = self.measure(4)
        done = [e for e in rig.col.events[e0:] if e["ev"] == "capture_done"]
        self.assertEqual(len(done), 4, "four captures for one measurement")
        self.assertEqual(len({e["cid"] for e in done}), 4)
        self.assertEqual([e["mode"] for e in rig.col.events[e0:] if e["ev"] == "mode"], ["single", "idle"])
        running = [p for m, p in prog if m == "single"]
        self.assertGreaterEqual(len(running), 9)
        self.assertTrue(all(b > a for a, b in zip(running, running[1:])), f"progress rises over all four: {running}")
        self.assertLess(running[0], 0.2)
        self.assertGreater(running[-1], 0.85)
        # the earlier captures only feed the averages: one published result, its spectra combining all four
        sp = spectra_of(rig, "adxl_z", n0)
        self.assertEqual([s.averages for s in sp], [4])
        self.assertEqual(sp[0].capture_id, done[-1]["cid"])
        feats = [mp.decode_json(f.payload) for f in rig.col.frames[n0:] if f.type == mp.FT_FEATURES]
        self.assertEqual([f["cid"] for f in feats if f["src"] == "adxl"], [done[-1]["cid"]])
        self.assertEqual(rig.col.live["captureCount"], 1, "one analysis")
        self.assertLess(self.scatter(sp[0]), 0.65, "linear mean of 4: noise power CV ~ 1/2")
        rig, n0, e0, _ = self.measure(1)
        self.assertEqual(len([e for e in rig.col.events[e0:] if e["ev"] == "capture_done"]), 1)
        sp = spectra_of(rig, "adxl_z", n0)
        self.assertEqual([s.averages for s in sp], [1])
        self.assertGreater(self.scatter(sp[0]), 0.8, "one capture: exponential noise power (CV 1)")

    def test_peak_hold_exponential_and_monitor_blocks(self):
        # the same seed and timeline give the same three captures: the modes differ only in how they combine
        res = {}
        for mode in (0, 1, 2):
            rig, n0, _, _ = self.measure(3, mode=mode)
            sp = spectra_of(rig, "adxl_z", n0)
            self.assertEqual([s.averages for s in sp], [3])
            res[mode] = np.asarray(sp[0].values)
        lin, peak, expo = res[0], res[1], res[2]
        self.assertTrue(np.array_equal(expo, lin), "a fresh exponential average is the linear mean")
        self.assertTrue(np.all(peak >= lin), "peak hold >= mean in every bin")
        self.assertGreater(float(np.mean(peak / np.maximum(lin, 1e-12))), 1.1)
        # recording: linear blocks of N start over, the exponential average runs on (SpectrumStore)
        for mode, want in ((0, [1, 2, 1, 2]), (2, [1, 2, 2, 2])):
            rig = Rig("healthy", seed=3)
            rig.ok("set fft.avg 2")
            rig.ok(f"set fft.avgmode {mode}")
            rig.ok("sub spec:adxl_z")
            n0 = len(rig.col.frames)
            rig.run(10.8)
            self.assertEqual([s.averages for s in spectra_of(rig, "adxl_z", n0)], want)


# ==================================================================== link ===
class LinkTests(unittest.TestCase):
    def test_close_stops_every_timer(self):
        rig = Rig("unbalance")
        rig.ok("sub all")
        rig.ok("stream all")
        self.assertEqual(rig.cmd("bump 3")["err"], "Busy: stream")
        rig.run(0.3)
        rig.ok("stream off")
        rig.ok("bump 3")                             # a task with its own timers ...
        rig.run(2.0)                                 # ... and a monitor capture after it
        rig.close()
        self.assertFalse(rig.link.is_open)
        self.assertEqual(rig.sched.pending(), 0, "no timer left after close()")
        n = len(rig.chunks)
        rig.run(10.0)
        self.assertEqual(len(rig.chunks), n)
        rig.close()                                  # idempotent
        with self.assertRaises(LinkError):
            drive(rig.link.write(b"version\n"))

    def test_reopen_keeps_the_device_state(self):
        rig = Rig()
        rig.ok("set m.rpm 2950")
        rig.ok("log clear")
        rig.close()
        drive(rig.link.open())
        n = len(rig.chunks)
        rig.run(3.0)
        self.assertEqual(len(rig.chunks), n, "a new session starts in text mode, silent")
        rig.send("mode bin")
        rig.run(0.05)
        self.assertEqual(rig.ok("get m.rpm")["value"], "2950")
        self.assertEqual(rig.ok("log count")["count"], 0)

    def test_dfu_and_reboot_leave_the_link(self):
        for word in ("dfu", "reboot", "sleep"):
            with self.subTest(word=word):
                rig = Rig()
                rig.ok("time 1795600123")
                rig.run(20.0)
                rig.ok(word)
                rig.run(0.1)
                self.assertEqual(rig.closed, [word])
                self.assertFalse(rig.link.is_open)
                self.assertEqual(rig.sched.pending(), 0)
                drive(rig.link.open())
                rig.send("mode bin")
                rig.run(0.05)
                h = rig.col.hello
                self.assertEqual(h["time"], 0, "the clock is lost by a restart")
                self.assertLess(h["uptime"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
