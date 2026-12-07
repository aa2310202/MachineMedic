# SPDX-License-Identifier: MIT
"""Device handshake + multi-sensor streaming (firmware 1.3.0 and the 1.2 fallback), StreamHub recordings and
calibration, and the real simulator behind the Device (reboot + reconnect).  The Test Bench page: test_testbench.py."""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also under python -I
import _qt  # noqa: E402
from _qt import make_context, run, wait_until  # noqa: E402

import numpy as np  # noqa: E402

from fakelink import FakeLink  # noqa: E402
from mmdesk.device import Device  # noqa: E402
from mmdesk.streams import StreamHub  # noqa: E402


class TestDeviceStreaming(unittest.TestCase):
    def setUp(self):
        _qt.qt_app()

    def _open(self, link):
        store, ctx = make_context()
        dev = Device(link)
        store.set_device(dev)
        run(dev.open())
        return store, ctx, dev

    def test_handshake_and_multi_stream(self):
        store, _ctx, dev = self._open(FakeLink(multi=True))
        hub = StreamHub(store)
        self.assertTrue(dev.is_connected)
        self.assertEqual(dev.stream_max, 4)
        info = run(dev.start_stream(["imu", "adxl", "xmic"]))
        self.assertTrue(info.multi)
        self.assertEqual(info.names, ["adxl", "imu", "xmic"])           # canonical order
        self.assertEqual(info.sensors["xmic"].channels, 1)

        async def wait():
            await wait_until(lambda: all(hub.buffer(s) and hub.buffer(s).seconds() > 1.0 for s in info.names), 6)
        run(wait())
        a = hub.buffer("adxl")
        _t, d = a.latest(800)
        self.assertEqual(d.shape[1], 3)
        self.assertAlmostEqual(float(d[:, 2].mean()), 1.0, delta=0.02)          # gravity on Z
        self.assertEqual(a.gaps, 0)
        self.assertEqual(dev.stats["raw_gaps"], 0)
        run(dev.stop_stream())
        self.assertIsNone(dev.streaming)
        run(dev.close())

    def test_old_firmware_streams_one_sensor(self):
        _store, _ctx, dev = self._open(FakeLink(multi=False))
        self.assertEqual(dev.stream_max, 1)
        info = run(dev.start_stream(["adxl", "imu"]))
        self.assertFalse(info.multi)
        self.assertEqual(info.names, ["adxl"])
        run(dev.close())

    def test_dropped_chunks_are_counted(self):
        store, _ctx, dev = self._open(FakeLink(multi=True, drop_every=4))
        hub = StreamHub(store)
        run(dev.start_stream(["xmic"]))
        run(wait_until(lambda: hub.buffer("xmic") is not None and hub.buffer("xmic").gaps >= 3, 5))
        self.assertGreaterEqual(dev.stats["raw_gaps_by_sensor"].get("xmic", 0), 3)
        run(dev.close())

    def test_recording_and_exports(self):
        store, _ctx, dev = self._open(FakeLink(multi=True))
        hub = StreamHub(store)
        info = run(dev.start_stream(["adxl", "pdm"]))
        done = []
        hub.recordingDone.connect(done.append)
        hub.start_recording(1.0, info.names, {s: v.fs for s, v in info.sensors.items()})
        run(wait_until(lambda: bool(done), 6))
        rec = done[0]
        self.assertEqual(len(rec.sensors["adxl"].data), 800)
        self.assertEqual(len(rec.sensors["pdm"].data), 16000)
        self.assertEqual(rec.gaps, 0)
        with tempfile.TemporaryDirectory() as d:
            files = rec.save_csv(os.path.join(d, "m.csv"))
            self.assertEqual(len(files), 2)
            with open(files[0], encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            self.assertTrue(lines[0].startswith("# MachineMedic"))
            self.assertIn("t_s,x_g,y_g,z_g", lines)
            wavs = rec.save_wav(os.path.join(d, "m.wav"))
            self.assertEqual(len(wavs), 1)
            rec.save_npz(os.path.join(d, "m.npz"))
            with np.load(os.path.join(d, "m.npz")) as z:
                self.assertEqual(z["adxl"].shape, (800, 3))
        run(dev.close())


class TestSimulatorDevice(unittest.TestCase):
    """The real simulator behind the Device: reboot -> automatic reconnect, settings and streaming."""

    def setUp(self):
        _qt.qt_app()

    def test_reboot_reconnects_and_streams_four_sensors(self):
        from mmdesk.sim import SimLink
        store, _ctx, = make_context()
        dev = Device(SimLink("unbalance"))
        store.set_device(dev)
        run(dev.open())
        self.assertEqual(dev.stream_max, 4)
        self.assertGreater(len(dev.schema), 100)
        r = run(dev.set("m.rpm", 2950))
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(dev.get_value("m.rpm"), 2950)
        bad = run(dev.set("m.rpm", 999999))
        self.assertFalse(bad.get("ok"))
        events = []
        dev.connected.connect(events.append)
        run(dev.reboot())
        run(wait_until(lambda: any(e.get("reconnected") for e in events), 15), 20)
        self.assertTrue(dev.is_connected)
        hub = StreamHub(store)
        info = run(dev.start_stream(["adxl", "imu", "pdm", "xmic"]))
        self.assertEqual(info.names, ["adxl", "imu", "pdm", "xmic"])
        run(wait_until(lambda: all(hub.buffer(s) and hub.buffer(s).seconds() > 0.5 for s in info.names), 8))
        self.assertEqual(dev.stats["raw_gaps"], 0)
        run(dev.close())


class TestStreamCalibration(unittest.TestCase):
    """Raw streams carry only the LSB scale; the hub applies the device's ADXL/IMU calibration like the firmware does
    for its own captures: (raw - offset) * gain."""

    def setUp(self):
        _qt.qt_app()

    def test_adxl_offset_and_gain_are_applied(self):
        from mmdesk.sim import SimLink
        store, _ctx = make_context()
        dev = Device(SimLink("healthy"))
        store.set_device(dev)
        run(dev.open())
        hub = StreamHub(store)
        run(dev.start_stream(["adxl"]))
        run(wait_until(lambda: hub.buffer("adxl") is not None and hub.buffer("adxl").seconds() > 1.0, 6))
        z0 = float(hub.buffer("adxl").latest(800)[1][:, 2].mean())
        self.assertAlmostEqual(z0, 1.0, delta=0.05)                   # gravity, identity calibration
        run(dev.stop_stream())
        for k, v in (("cal.ax.oz", 0.25), ("cal.ax.gz", 2.0)):
            r = run(dev.set(k, v))
            self.assertTrue(r.get("ok"), r)
        cal = hub.calibration("adxl")
        self.assertIsNotNone(cal)
        run(dev.start_stream(["adxl"]))
        run(wait_until(lambda: hub.buffer("adxl").seconds() > 1.0 and hub.buffer("adxl").last_seq is not None, 6))
        run(asyncio.sleep(1.2))
        z1 = float(hub.buffer("adxl").latest(400)[1][:, 2].mean())
        self.assertAlmostEqual(z1, (z0 - 0.25) * 2.0, delta=0.08)
        self.assertIsNone(hub.calibration("xmic"))
        run(dev.close())


if __name__ == "__main__":
    unittest.main()
