# SPDX-License-Identifier: MIT
"""The desktop Device decodes the firmware's own wire bytes (firmware/tests/comms_golden/frames/*.bin, recorded from the real
comms layer by firmware/tests/comms_golden) and recovers the values in expected.json: replies, HELLO, LIVE,
DIAG/FEATURES/EVENT documents, assembled spectra and waveforms, trend records and multi-sensor RAW streams."""
from __future__ import annotations

import json
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also under python -I
import _qt  # noqa: E402

import numpy as np  # noqa: E402

from mmdesk.device import Device, parse_stream_reply  # noqa: E402
from mmdesk.links import Link  # noqa: E402
from mmdesk.proto import mp  # noqa: E402

GOLDEN = os.path.join(_qt.ROOT, "firmware", "tests", "comms_golden", "frames")


class _NullLink(Link):
    kind = "serial"


def _get(obj, path: str):
    cur = obj
    if path in ("", "."):
        return cur
    for part in path.split("."):
        if isinstance(cur, (list, tuple, np.ndarray)):
            cur = cur[int(part)]
        elif isinstance(cur, dict):
            cur = cur[part]
        else:
            cur = getattr(cur, part)
    return cur


def _close(a, b, tol) -> bool:
    if b is None:
        return a is None or (isinstance(a, float) and math.isnan(a))
    if isinstance(b, bool) or isinstance(b, str):
        return a == b
    if isinstance(b, (int, float)):
        if a is None:
            return False
        return abs(float(a) - float(b)) <= (tol or 0) + 1e-12 * max(1.0, abs(float(b)))
    if isinstance(b, list):
        a = list(a) if a is not None else None
        return a is not None and len(a) == len(b) and all(_close(x, y, tol) for x, y in zip(a, b))
    if isinstance(b, dict):
        return isinstance(a, dict) and all(k in a and _close(a[k], v, tol) for k, v in b.items())
    return a == b


class TestGolden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _qt.qt_app()
        with open(os.path.join(GOLDEN, "expected.json"), encoding="utf-8") as fh:
            cls.expected = json.load(fh)

    def _replay(self, name: str):
        dev = Device(_NullLink())
        got: list[tuple[int, object]] = []
        raw_frames: list[mp.Frame] = []
        orig = dev._on_frame

        def spy(f):
            raw_frames.append(f)
            orig(f)

        dev._parser.on_frame = spy
        for sig, tag in ((dev.spectrumReceived, "spectrum"), (dev.waveformReceived, "waveform"),
                         (dev.rawReceived, "raw"), (dev.trendReceived, "trend"), (dev.liveReceived, "live")):
            sig.connect(lambda obj, t=tag: got.append((t, obj)))
        with open(os.path.join(GOLDEN, name), "rb") as fh:
            data = fh.read()
        # feed in odd-sized chunks, like BLE notifications / serial reads
        for i in range(0, len(data), 61):
            dev._on_data(data[i:i + 61])
        dev._flush_text()
        return dev, raw_frames, got

    def test_every_file_frame_types_and_checks(self):
        files = self.expected["files"]
        self.assertGreaterEqual(len(files), 18)
        for name, spec in files.items():
            with self.subTest(file=name):
                dev, frames, got = self._replay(name)
                self.assertEqual(dev.stats["crc_errors"], 0)
                want_types = [f["type"] for f in spec["frames"]]
                self.assertEqual([f.type for f in frames], want_types)
                raws = iter([o for t, o in got if t == "raw"])
                lives = iter([o for t, o in got if t == "live"])
                for f, fs in zip(frames, spec["frames"]):
                    checks = fs.get("checks") or []
                    if f.type in (mp.FT_HELLO, mp.FT_JSON, mp.FT_DIAG, mp.FT_FEATURES, mp.FT_EVENT):
                        obj = mp.decode_json(f.payload)
                    elif f.type == mp.FT_LIVE:
                        obj = next(lives)
                    elif f.type == mp.FT_RAW:
                        blk = next(raws)
                        obj = {"sensor": blk.sensor, "channels": blk.channels, "frames": blk.frames, "seq": blk.seq,
                               "fs": blk.fs, "scale": blk.scale,
                               "data": np.rint(blk.data / blk.scale).astype(int).reshape(-1).tolist()}
                    else:
                        continue          # SPECTRUM/WAVEFORM/TREND chunks: checked assembled below
                    for chk in checks:
                        path, value = chk[0], chk[1]
                        tol = chk[2] if len(chk) > 2 else 0
                        try:
                            actual = _get(obj, path)
                        except (KeyError, IndexError, AttributeError):
                            self.fail(f"{name}: missing {path}")
                        self.assertTrue(_close(actual, value, tol), f"{name}: {path} = {actual!r}, want {value!r}")

    def test_assembled_spectra(self):
        for name, spec in self.expected["files"].items():
            if "spectrum" not in spec:
                continue
            with self.subTest(file=name):
                dev, _f, got = self._replay(name)
                specs = [o for t, o in got if t == "spectrum"]
                self.assertEqual(len(specs), 1)
                s, e = specs[0], spec["spectrum"]
                self.assertEqual(s.slot_name, e["slotName"])
                self.assertEqual(s.unit, e["unit"])
                self.assertEqual(len(s.values), e["totalBins"])
                self.assertAlmostEqual(s.df, e["df"], places=5)
                want = np.array([0.0 if c == -32768 else 10 ** (c / 2000) for c in e["cdb"]])
                np.testing.assert_allclose(s.values, want, rtol=1e-9)

    def test_assembled_waveforms(self):
        for name, spec in self.expected["files"].items():
            if "waveform" not in spec:
                continue
            with self.subTest(file=name):
                dev, _f, got = self._replay(name)
                waves = [o for t, o in got if t == "waveform"]
                self.assertEqual(len(waves), 1)
                w, e = waves[0], spec["waveform"]
                self.assertEqual(w.key, e["key"])
                self.assertEqual(w.decimation, e["decimation"])
                self.assertEqual(len(w.samples), e["totalCount"])
                np.testing.assert_allclose(w.samples, np.array(e["values"]), atol=abs(e["scale"]) * 0.51)

    def test_trend_records(self):
        for name, spec in self.expected["files"].items():
            if "trend" not in spec:
                continue
            with self.subTest(file=name):
                dev, _f, got = self._replay(name)
                recs = [r for t, o in got if t == "trend" for r in o["records"]]
                want = spec["trend"]["records"]
                self.assertEqual([r["index"] for r in recs], [r["index"] for r in want])
                for a, b in zip(recs, want):
                    for k, v in b.items():
                        if isinstance(v, float):
                            self.assertAlmostEqual(a[k], v, places=2, msg=f"{name} {k}")
                        else:
                            self.assertEqual(a[k], v, f"{name} {k}")

    def test_multi_stream_reply_and_per_sensor_seq(self):
        spec = self.expected["files"].get("raw_multi_usb.bin")
        if spec is None:
            self.skipTest("firmware golden files without multi-sensor streaming")
        dev, frames, got = self._replay("raw_multi_usb.bin")
        replies = [mp.decode_json(f.payload) for f in frames if f.type == mp.FT_JSON]
        info = parse_stream_reply(replies[0], ["adxl", "imu", "pdm", "xmic"])
        self.assertTrue(info.multi)
        self.assertEqual(info.names, ["adxl", "imu", "pdm", "xmic"])
        self.assertEqual(info.sensors["xmic"].channels, 1)
        self.assertAlmostEqual(info.sensors["imu"].fs, 104.0, places=2)
        info2 = parse_stream_reply(replies[1], ["imu", "adxl"])
        self.assertEqual(info2.names, ["adxl", "imu"])
        # RAW: each sensor's seq is its own counter, contiguous; no gaps counted
        seqs: dict[int, list[int]] = {}
        for t, o in got:
            if t == "raw":
                seqs.setdefault(o.sensor, []).append(o.seq)
        self.assertEqual(set(seqs), {0, 1})
        for s, lst in seqs.items():
            self.assertEqual(lst, list(range(lst[0], lst[0] + len(lst))))
        self.assertEqual(dev.stats["raw_gaps"], 0)

    def test_old_firmware_stream_reply(self):
        r = {"re": "stream", "ok": True, "sensor": "xmic", "fs": 2909.09, "fsIn": 32000, "decim": 11, "channels": 1}
        info = parse_stream_reply(r, ["xmic", "adxl"])
        self.assertFalse(info.multi)
        self.assertEqual(info.names, ["xmic"])
        self.assertEqual(info.sensors["xmic"].decim, 11)


if __name__ == "__main__":
    unittest.main()
