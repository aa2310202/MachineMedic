# SPDX-License-Identifier: MIT
"""Pure-Python tests for mmproto.py (no hardware, no third-party packages).

Run:  python -I tools/test_mmproto.py      (``-I`` = isolated mode, as CI does)
"""
import math
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I does not add the script directory

import mmproto as mp  # noqa: E402


def ref_crc(data: bytes, crc: int = 0xFFFF) -> int:
    """Bitwise CRC-16/CCITT-FALSE, written independently of the table-driven implementation."""
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def ref_frame(ftype: int, seq: int, payload: bytes) -> bytes:
    body = bytes([ftype, seq, len(payload) & 0xFF, len(payload) >> 8]) + payload
    crc = ref_crc(body)
    return b"\xa5\x5a" + body + bytes([crc & 0xFF, crc >> 8])


def parse(data: bytes, sizes=(1000000,)):
    frames, text = [], []
    p = mp.FrameParser(frames.append, text.append)
    pos, i = 0, 0
    while pos < len(data):
        n = sizes[i % len(sizes)]
        p.push(data[pos:pos + n])
        pos += n
        i += 1
    return frames, "".join(text), p


class TestCrcAndFrames(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(mp.crc16(b"123456789"), 0x29B1)
        self.assertEqual(ref_crc(b"123456789"), 0x29B1)

    def test_crc_fast_path_matches_reference(self):
        # crc16() uses binascii.crc_hqx; it must equal the bitwise reference on any input, any start value
        import random
        rnd = random.Random(1234)
        for n in (0, 1, 2, 7, 64, 1000, 4104):
            data = bytes(rnd.randrange(256) for _ in range(n))
            for init in (0xFFFF, 0x0000, 0x1D0F):
                self.assertEqual(mp.crc16(data, init), ref_crc(data, init))
                self.assertEqual(mp.crc16(memoryview(bytearray(data)), init), mp.crc16_py(data, init))

    def test_build_frame_matches_reference(self):
        payload = b'{"re":"x"}'
        self.assertEqual(mp.build_frame(mp.FT_JSON, 7, payload), ref_frame(3, 7, payload))
        f = mp.build_frame(mp.FT_JSON, 7, payload)
        self.assertEqual(f[:4], b"\xa5\x5a\x03\x07")
        self.assertEqual(struct.unpack_from("<H", f, 4)[0], len(payload))

    def test_split_and_merged_chunks(self):
        frames = [ref_frame(1, 0, b'{"t":"hello","proto":1}'), ref_frame(2, 1, b"hi"), ref_frame(3, 2, b'{"re":"get","ok":true}'),
                  ref_frame(0x17, 3, b'{"t":"event","ev":"alarm_clear"}')]
        blob = b"".join(frames)
        for sizes in ((1,), (3, 7, 1, 20), (5,), (len(blob),)):
            got, text, _ = parse(blob, sizes)
            self.assertEqual([f.type for f in got], [1, 2, 3, 0x17], sizes)
            self.assertEqual([f.seq for f in got], [0, 1, 2, 3])
            self.assertEqual(text, "")
        self.assertEqual(mp.decode_json(got[0].payload)["proto"], 1)

    def test_garbage_text_and_bad_crc(self):
        good1 = ref_frame(3, 10, b'{"re":"a"}')
        good2 = ref_frame(3, 11, b'{"re":"b"}')
        bad = bytearray(good1)
        bad[-3] ^= 0x55
        noise = bytes([0xA5, 0x00, 0x5A, 0xA5, 0xA5, 0x5A, 0xFF, 0xFF, 0x10])
        blob = b"OK get\r\n" + good1 + noise + bytes(bad) + good2 + b"tail\n"
        got, text, p = parse(blob, (4, 9, 2))
        self.assertEqual([f.seq for f in got], [10, 11])
        self.assertTrue(text.startswith("OK get"))
        self.assertIn("tail", text)
        self.assertGreaterEqual(p.crc_errors, 1)
        # a frame right after a truncated one is still found
        got, _, _ = parse(good1[:-4] + good2, (6,))
        self.assertEqual([f.seq for f in got], [11])


class TestDecoders(unittest.TestCase):
    def test_live_packet(self):
        b = bytearray(100)
        struct.pack_into("<BBBBII", b, 0, 1, 1, 0b01100101, 2, 86400, 123456)
        vals = [2.31, 0.21, 0.63, 3.0, 3.1, 1478.2, 0.92, 2.1, 0.4, 0.05, 84.1, float("nan"), 26.5, 44.0, 1009.5, 3.91]
        struct.pack_into("<16f", b, 12, *vals)
        struct.pack_into("<8B", b, 76, 77, 1, 5, 81, 64, 0x3F, 0x3B, 2)
        struct.pack_into("<4f", b, 84, float("nan"), 0.5, 1.5, -0.25)
        d = mp.decode_live(bytes(b))
        self.assertEqual((d["modeName"], d["uptimeS"], d["captureCount"]), ("monitor", 86400, 123456))
        self.assertAlmostEqual(d["velRms"], 2.31, places=5)
        self.assertAlmostEqual(d["rpm"], 1478.2, places=1)
        self.assertIsNone(d["pdmDbA"])
        self.assertIsNone(d["anomaly"])
        self.assertTrue(d["flags"]["capturing"] and d["flags"]["alarmLatched"] and d["flags"]["xmicPlugged"] and d["flags"]["timeSynced"])
        self.assertFalse(d["flags"]["hold"] or d["flags"]["streaming"])
        self.assertEqual((d["alarmLevelName"], d["isoZoneName"], d["topFaultKey"], d["topConf"]), ("warning", "B", "bearing_outer", 81))
        self.assertEqual((d["health"], d["battPct"], d["activeProfile"]), (64, 77, 2))
        self.assertTrue(d["sensors"]["imu"]["enabled"] and not d["sensors"]["pdm"]["enabled"])
        self.assertAlmostEqual(d["tiltRoll"], -0.25)
        with self.assertRaises(mp.ProtocolError):
            mp.decode_live(bytes(b)[:60])
        # the test encoder round-trips
        again = mp.decode_live(mp.encode_live(d))
        self.assertEqual(again["velRms"], d["velRms"])
        self.assertEqual(again["flagsRaw"], d["flagsRaw"])
        self.assertIsNone(again["pdmDbA"])

    def test_spectrum_multi_chunk(self):
        total = 2600
        amps = [0.0] + [0.001 * (1 + k % 17) for k in range(1, total)]
        cdb = [-32768] + [round(100 * 20 * math.log10(a)) for a in amps[1:]]
        chunks = mp.encode_spectrum_chunks(9, 3, None, 3, 4242, 7.8125, None, 3, cdb)
        self.assertEqual(len(chunks), 2)
        asm = mp.SpectrumAssembler()
        c = [mp.decode_spectrum_chunk(x) for x in chunks]
        self.assertEqual((c[0].slot_name, c[0].axis, c[0].total_bins, c[1].start_bin, c[0].speed_hz), ("xmic", None, 2600, 2000, None))
        self.assertIsNone(asm.push(c[1]))
        s = asm.push(c[0])
        self.assertIsNotNone(s)
        self.assertEqual((len(s.values), s.unit, s.values[0]), (total, "Pa", 0.0))
        for k in (1, 100, 1999, 2000, 2599):
            self.assertAlmostEqual(s.values[k], amps[k], delta=amps[k] * 0.0012)
        self.assertAlmostEqual(mp.cdb_to_amp(-6000), 0.001, places=9)
        self.assertEqual(mp.amp_to_cdb(0.001), -6000)

    def test_waveform_chunks(self):
        samples = [round(1000 * math.sin(i / 7)) for i in range(1500)]
        chunks = [mp.decode_waveform_chunk(x) for x in mp.encode_waveform_chunks(0, 2, 1, 77, 800.0, 0.0039, samples)]
        self.assertEqual((len(chunks), chunks[0].total_count, chunks[1].start_index), (2, 1500, 1000))
        asm = mp.WaveformAssembler()
        self.assertIsNone(asm.push(chunks[0]))
        w = asm.push(chunks[1])
        self.assertEqual((w.key, len(w.samples)), ("adxl:z", 1500))
        self.assertAlmostEqual(w.samples[100], samples[100] * 0.0039, places=5)

    def test_raw_chunk(self):
        data = [1, -2, 3, 100, -200, 300, 32767, -32768, 0]
        r = mp.decode_raw(mp.encode_raw(0, 3, 99, 1600.0, 0.0039, data))
        self.assertEqual((r.channels, r.frames, r.seq), (3, 3, 99))
        self.assertEqual(list(r.data), data)
        rows = list(r.rows())
        self.assertAlmostEqual(rows[1][1], 200 * -0.0039, places=6)

    def test_trend_records(self):
        recs = [
            dict(time=1700000000, profile=1, point=2, flags=0b10011, level=2, velRms=2.31, accRms=0.211, accPeak=0.633, kurtosis=3.45,
                 crest=4.12, rpm=1478, amp1x=2.1, amp2x=0.45, topFault=5, topConf=81, micDbA=84.3, tempC=-3.25, health=64, anomaly=1.3),
            dict(time=12, velRms=0.5, accRms=0.01, accPeak=0.03, kurtosis=3, crest=3, rpm=3000, amp1x=0.4, amp2x=0.1,
                 micDbA=None, tempC=None, health=95, anomaly=None),
        ]
        payload = mp.encode_trend(1008, 40, recs)
        self.assertEqual(len(payload), 8 + 64)
        t = mp.decode_trend(payload)
        self.assertEqual((t["total"], t["start"], t["count"]), (1008, 40, 2))
        r, n = t["records"]
        self.assertEqual((r["index"], r["time"], r["timeValid"], r["alarm"], r["micExternal"], r["topFaultKey"]), (40, 1700000000, True, True, True, "bearing_outer"))
        self.assertAlmostEqual(r["velRms"], 2.31)
        self.assertAlmostEqual(r["accRms"], 0.211)
        self.assertAlmostEqual(r["tempC"], -3.25)
        self.assertAlmostEqual(r["anomaly"], 1.3)
        self.assertEqual((n["timeValid"], n["micDbA"], n["tempC"], n["anomaly"], n["index"]), (False, None, None, None, 41))

    def test_json_and_commands(self):
        self.assertIsNone(mp.decode_json(b'{"t":"diag","anomaly":nan,"findings":[]}')["anomaly"])
        self.assertEqual(mp.decode_json(b'{"re":"set","ok":false,"id":8}')["id"], 8)
        self.assertEqual(mp.format_command("set m.rpm 2950", 5), b"#5 set m.rpm 2950\n")
        self.assertEqual(mp.format_command("get all"), b"get all\n")
        with self.assertRaises(ValueError):
            mp.format_command("x" * 200)

    def test_collector(self):
        c = mp.Collector()
        stream = (ref_frame(1, 0, mp.encode_json({"t": "hello", "name": "MachineMedic-1A2B"}))
                  + ref_frame(3, 1, mp.encode_json({"re": "get", "ok": True, "id": 3}))
                  + ref_frame(0x10, 2, mp.encode_live({"mode": 1, "velRms": 1.5, "isoZone": 0}))
                  + b"".join(ref_frame(0x11, 3 + i, x) for i, x in enumerate(
                      mp.encode_spectrum_chunks(2, 0, 2, 0, 5, 0.39, 24.6, 1, [-4000] * 1024))))
        c.push(stream[:50])
        c.push(stream[50:])
        self.assertEqual(c.hello["name"], "MachineMedic-1A2B")
        self.assertTrue(c.responses[0]["ok"])
        self.assertAlmostEqual(c.live["velRms"], 1.5, places=5)
        self.assertEqual(len(c.spectra["adxl_z"].values), 1024)


class FakeLink:
    """In-memory device: answers `mode bin` with HELLO and a few commands with JSON frames."""

    name = "fake"

    def __init__(self):
        self.on_data = lambda b: None
        self.on_close = lambda r: None
        self.seq = 0
        self.buf = b""
        self.written = []

    async def open(self):
        pass

    async def close(self):
        pass

    def _send(self, ftype, payload):
        f = mp.build_frame(ftype, self.seq, payload)
        self.seq += 1
        for i in range(0, len(f), 20):               # 20-byte notifications, like a BLE link
            self.on_data(f[i:i + 20])

    async def write(self, data):
        self.written.append(data)
        self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            text = line.decode().strip()
            if not text:
                continue
            rid = None
            if text.startswith("#"):
                head, text = text.split(" ", 1)
                rid = int(head[1:])
            if text in ("mode bin", "@bin"):
                self._send(mp.FT_HELLO, mp.encode_json({"t": "hello", "name": "MachineMedic-TEST", "fw": "1.0.0"}))
            elif text == "get all 0":
                self._send(mp.FT_JSON, mp.encode_json({"re": "get", "ok": True, "id": rid, "from": 0, "next": None,
                                                       "values": {"m.rpm": "1480", "adxl.odr": "800"}}))
            elif text.startswith("set m.rpm"):
                self._send(mp.FT_JSON, mp.encode_json({"re": "set", "ok": False, "id": rid, "err": "out of range (30..60000)"}))


class TestCli(unittest.TestCase):
    def test_serial_never_1200_baud(self):
        import mm_cli
        with self.assertRaises(mm_cli.CliError):
            mm_cli.SerialLink("COM1", 1200)

    def test_session_command_roundtrip(self):
        import asyncio
        import contextlib
        import io
        import mm_cli

        async def run():
            link = FakeLink()
            s = mm_cli.Session(link)
            hello = await s.open(timeout=2)
            self.assertEqual(hello["name"], "MachineMedic-TEST")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                await mm_cli.cmd_get(s, type("A", (), {"key": "all"})())
            self.assertIn("m.rpm = 1480", out.getvalue())
            with self.assertRaises(mm_cli.CliError):
                await s.ok("set m.rpm 99999")
            return link

        link = asyncio.run(run())
        self.assertTrue(all(len(w) <= 190 for w in link.written))

    def test_stream_sources(self):
        import mm_cli
        self.assertEqual(mm_cli.stream_sources(["imu,ADXL", "imu"]), ["imu", "adxl"])
        self.assertEqual(mm_cli.stream_sources(["all"]), ["all"])
        with self.assertRaises(mm_cli.CliError):
            mm_cli.stream_sources(["adxl", "gyro"])
        with self.assertRaises(mm_cli.CliError):
            mm_cli.stream_sources([","])
        self.assertEqual(mm_cli.per_sensor_path(os.path.join("d", "raw.csv"), "imu"), os.path.join("d", "raw_imu.csv"))

    def test_stream_several_sensors_one_csv_each(self):
        """`stream adxl imu`: one CSV per sensor; RAW seq gaps are counted per sensor (firmware 1.3.0)."""
        import asyncio
        import contextlib
        import io
        import tempfile
        import mm_cli

        class StreamLink(FakeLink):
            async def write(self, data):
                self.written.append(data)
                for line in data.decode().splitlines():
                    rid, text = None, line.strip()
                    if text.startswith("#"):
                        head, text = text.split(" ", 1)
                        rid = int(head[1:])
                    if text in ("mode bin", "@bin"):
                        self._send(mp.FT_HELLO, mp.encode_json({"t": "hello", "fw": "1.3.0", "streamMax": 4}))
                    elif text == "stream adxl imu":
                        ent = [{"sensor": "adxl", "fs": 800, "fsIn": 800, "decim": 1, "channels": 3},
                               {"sensor": "imu", "fs": 104, "fsIn": 104, "decim": 1, "channels": 3}]
                        self._send(mp.FT_JSON, mp.encode_json(dict({"re": "stream", "ok": True, "id": rid, "csv": False},
                                                                   **ent[0], sensors=ent)))
                        # interleaved chunks, each sensor counting its own; adxl chunk 2 was dropped
                        for sensor, seq, fs, scale, first in ((0, 0, 800.0, 0.0039, 0), (1, 0, 104.0, 0.0002, 100),
                                                              (0, 1, 800.0, 0.0039, 2), (1, 1, 104.0, 0.0002, 102),
                                                              (0, 3, 800.0, 0.0039, 6)):
                            vals = [first + k for k in range(6)]              # 2 xyz frames
                            self._send(mp.FT_RAW, mp.encode_raw(sensor, 3, seq, fs, scale, vals))
                    elif text == "stream off":
                        self._send(mp.FT_JSON, mp.encode_json({"re": "stream", "ok": True, "id": rid, "on": False,
                                                               "sensors": []}))

        async def run(out):
            s = mm_cli.Session(StreamLink())
            await s.open(timeout=2)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                await mm_cli.cmd_stream(s, type("A", (), {"source": ["adxl", "imu"], "seconds": 0.05, "output": out})())
            return err.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            log = asyncio.run(run(os.path.join(tmp, "raw.csv")))
            self.assertFalse(os.path.exists(os.path.join(tmp, "raw.csv")))
            with open(os.path.join(tmp, "raw_adxl.csv"), encoding="utf-8") as fp:
                adxl = fp.read().splitlines()
            with open(os.path.join(tmp, "raw_imu.csv"), encoding="utf-8") as fp:
                imu = fp.read().splitlines()
        self.assertEqual(adxl[0], "t_s,x,y,z")
        self.assertEqual(len(adxl), 1 + 6)                    # 3 chunks of 2 frames
        self.assertEqual(len(imu), 1 + 4)
        self.assertAlmostEqual(float(adxl[2].split(",")[0]), 1 / 800.0, places=6)
        self.assertAlmostEqual(float(imu[1].split(",")[1]), 100 * 0.0002, places=6)
        self.assertIn("6 adxl samples", log)
        self.assertIn("1 gaps", log)                          # adxl 1 -> 3 only; imu 0 -> 1 is contiguous
        self.assertEqual(log.count("gaps"), 1)


# ------------------------------------------------------------ golden frames ---
# firmware/tests/comms_golden/frames/*.bin are wire bytes produced by the real firmware comms
# layer (firmware/tests/comms_golden); expected.json holds the values it was fed.
GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "firmware", "tests", "comms_golden", "frames")

# mmproto's dataclasses use snake_case; expected.json uses the protocol.md / JS names.
_CAMEL = {"captureId": "capture_id", "speedHz": "speed_hz", "totalBins": "total_bins", "startBin": "start_bin",
          "startIndex": "start_index", "totalCount": "total_count"}


def _as_dict(obj) -> dict:
    """Decoded frame as a dict with protocol.md field names (dataclasses -> camelCase keys)."""
    if isinstance(obj, dict):
        return obj
    d = dict(vars(obj))
    for camel, snake in _CAMEL.items():
        if snake in d:
            d[camel] = d.pop(snake)
    if "cdb" in d:
        d["cdb"] = list(d["cdb"])
    for k in ("samples", "data"):
        if k in d:
            d[k] = list(d[k])
    return d


def _decode(f: mp.Frame):
    if f.type == mp.FT_TEXT:
        return {"text": f.payload.decode("utf-8")}
    if f.type == mp.FT_LIVE:
        return mp.decode_live(f.payload)
    if f.type == mp.FT_SPECTRUM:
        return _as_dict(mp.decode_spectrum_chunk(f.payload))
    if f.type == mp.FT_WAVEFORM:
        return _as_dict(mp.decode_waveform_chunk(f.payload))
    if f.type == mp.FT_RAW:
        return _as_dict(mp.decode_raw(f.payload))
    if f.type == mp.FT_TREND:
        return mp.decode_trend(f.payload)
    return mp.decode_json(f.payload)


def _at(obj, path: str):
    for k in path.split("."):
        if obj is None:
            return None
        if isinstance(obj, (list, tuple)):
            i = int(k)
            obj = obj[i] if i < len(obj) else None
        elif isinstance(obj, dict):
            obj = obj.get(k)
        else:
            obj = getattr(obj, k, None)
    return obj


def _compare(actual, expected, tol=None) -> str:
    if expected is None:
        return "" if actual is None else f"expected null, got {actual!r}"
    if isinstance(expected, list):
        if not isinstance(actual, (list, tuple)):
            return f"expected a list, got {actual!r}"
        if len(actual) != len(expected):
            return f"length {len(actual)} != {len(expected)}"
        for i, (a, e) in enumerate(zip(actual, expected)):
            err = _compare(a, e, tol)
            if err:
                return f"[{i}] {err}"
        return ""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return f"expected an object, got {actual!r}"
        for k, e in expected.items():
            err = _compare(actual.get(k), e, tol)
            if err:
                return f"{k}: {err}"
        return ""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return "" if actual is expected else f"got {actual!r}, expected {expected!r}"
    if isinstance(expected, (int, float)) and tol is not None:
        return "" if isinstance(actual, (int, float)) and abs(actual - expected) <= tol else \
            f"got {actual!r}, expected {expected!r} +/- {tol}"
    return "" if actual == expected else f"got {actual!r}, expected {expected!r}"


def _golden_frames(name: str):
    with open(os.path.join(GOLDEN, name), "rb") as fp:
        data = fp.read()
    frames, text, _ = parse(data, sizes=(1, 7, 20, 244, 3, 182, 64))
    return data, frames, text


@unittest.skipUnless(os.path.exists(os.path.join(GOLDEN, "expected.json")), "golden frames not generated")
class TestGoldenFrames(unittest.TestCase):
    """Decode the firmware's golden frames and check them against expected.json."""

    @classmethod
    def setUpClass(cls):
        import json
        with open(os.path.join(GOLDEN, "expected.json"), encoding="utf-8") as fp:
            cls.exp = json.load(fp)

    def test_every_file_and_frame(self):
        self.assertEqual(self.exp["proto"], 1)
        for name, spec in self.exp["files"].items():
            with self.subTest(file=name):
                data, frames, text = _golden_frames(name)
                self.assertEqual(len(data), spec["bytes"])
                self.assertEqual([f.type for f in frames], [f["type"] for f in spec["frames"]])
                self.assertEqual(text, spec.get("passthrough", ""))
                for i, (f, fs) in enumerate(zip(frames, spec["frames"])):
                    obj = _decode(f)
                    errs = []
                    for c in fs["checks"]:
                        err = _compare(_at(obj, c[0]), c[1], c[2] if len(c) > 2 else None)
                        if err:
                            errs.append(f"frame {i} {c[0]}: {err}")
                    self.assertFalse(errs, "\n".join(errs[:8]))

    def test_spectra_reassemble(self):
        for name in ("spectrum_ble.bin", "spectrum_usb.bin", "spectrum_env_usb.bin"):
            want = self.exp["files"][name]["spectrum"]
            asm = mp.SpectrumAssembler()
            got = None
            for f in _golden_frames(name)[1]:
                if f.type == mp.FT_SPECTRUM:
                    got = asm.push(mp.decode_spectrum_chunk(f.payload)) or got
            self.assertIsNotNone(got, name)
            self.assertEqual(got.slot_name, want["slotName"])
            self.assertEqual(got.unit, want["unit"])
            self.assertEqual(len(got.values), want["totalBins"])
            self.assertEqual([mp.amp_to_cdb(v) if v > 0 else -32768 for v in got.values], want["cdb"])

    def test_waveforms_reassemble(self):
        for name in ("waveform_ble.bin", "waveform_usb.bin"):
            want = self.exp["files"][name]["waveform"]
            asm = mp.WaveformAssembler()
            got = None
            for f in _golden_frames(name)[1]:
                if f.type == mp.FT_WAVEFORM:
                    got = asm.push(mp.decode_waveform_chunk(f.payload)) or got
            self.assertIsNotNone(got, name)
            self.assertEqual(got.key, want["key"])
            self.assertAlmostEqual(got.fs, want["fs"], delta=want["fs"] * 1e-6)
            worst = max(abs(a - b) for a, b in zip(got.samples, want["values"]))
            self.assertLessEqual(worst, want["tolerance"], name)

    def test_trend_torn_slot(self):
        for name in ("trend_ble.bin", "trend_usb.bin"):
            want = self.exp["files"][name]["trend"]
            recs, frames = [], []
            for f in _golden_frames(name)[1]:
                if f.type == mp.FT_TREND:
                    t = mp.decode_trend(f.payload)
                    frames.append([t["start"], t["count"]])
                    recs.extend(t["records"])
            self.assertEqual(frames, want["frames"])
            self.assertEqual(len(recs), len(want["records"]))
            for r, w in zip(recs, want["records"]):
                self.assertEqual(_compare(r, w, 1e-9), "", f"record {w['index']}")

    def test_cli_log_download_skips_torn_slot(self):
        """mm_cli 'log' over the golden BLE bytes: slot 7 is torn, the download must not stall on it."""
        import asyncio
        import contextlib
        import io
        import tempfile
        import time
        import mm_cli

        def golden(name):
            with open(os.path.join(GOLDEN, name), "rb") as fp:
                return fp.read()

        class ReplayLink(FakeLink):
            async def write(self, data):
                self.written.append(data)
                for line in data.decode().splitlines():
                    rid, text = None, line.strip()
                    if text.startswith("#"):
                        head, text = text.split(" ", 1)
                        rid = int(head[1:])
                    if text in ("mode bin", "@bin"):
                        self.on_data(golden("hello_ble.bin"))
                    elif text == "log count":
                        self._send(mp.FT_JSON, mp.encode_json({"re": "log", "ok": True, "id": rid, "count": 40, "capacity": 1536}))
                    elif text == "log get 0 40" and rid == 5:       # the golden reply carries id 5
                        self.on_data(golden("trend_ble.bin"))

        async def run(path):
            s = mm_cli.Session(ReplayLink())
            await s.open(timeout=2)
            s._next_id = 4
            with contextlib.redirect_stderr(io.StringIO()):
                await mm_cli.cmd_log(s, type("A", (), {"output": path})())

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "trend.csv")
            t0 = time.monotonic()
            asyncio.run(run(path))
            self.assertLess(time.monotonic() - t0, 5.0)
            with open(path, encoding="utf-8") as fp:
                rows = fp.read().splitlines()
        self.assertEqual(rows[0].split(",")[0], "index")
        idx = [int(r.split(",")[0]) for r in rows[1:]]
        self.assertEqual(idx, [i for i in range(40) if i != 7])

    def test_cli_stream_two_sensors_from_golden(self):
        """mm_cli 'stream adxl imu' over the firmware's multi-sensor RAW frames: one CSV per sensor, no gaps."""
        import asyncio
        import contextlib
        import io
        import tempfile
        import mm_cli

        spec = self.exp["files"]["raw_multi_usb.bin"]
        frames = _golden_frames("raw_multi_usb.bin")[1]       # replies 220, 221, five RAW chunks, replies 222, 223

        class ReplayLink(FakeLink):
            async def write(self, data):
                self.written.append(data)
                for line in data.decode().splitlines():
                    rid, text = None, line.strip()
                    if text.startswith("#"):
                        head, text = text.split(" ", 1)
                        rid = int(head[1:])
                    if text in ("mode bin", "@bin"):
                        with open(os.path.join(GOLDEN, "hello_usb.bin"), "rb") as fp:
                            self.on_data(fp.read())
                    elif text == "stream adxl imu" and rid == 221:   # the golden reply carries id 221
                        for f in frames[1:7]:
                            self._send(f.type, f.payload)
                    elif text == "stream off":
                        self._send(mp.FT_JSON, mp.encode_json({"re": "stream", "ok": True, "id": rid, "on": False,
                                                               "sensors": []}))

        async def run(out):
            s = mm_cli.Session(ReplayLink())
            await s.open(timeout=2)
            s._next_id = 221
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                await mm_cli.cmd_stream(s, type("A", (), {"source": ["adxl,imu"], "seconds": 0.05, "output": out})())
            return err.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            log = asyncio.run(run(os.path.join(tmp, "raw.csv")))
            got = {}
            for name in ("adxl", "imu"):
                with open(os.path.join(tmp, f"raw_{name}.csv"), encoding="utf-8") as fp:
                    got[name] = [r.split(",") for r in fp.read().splitlines()[1:]]
        self.assertNotIn("gaps", log)
        want = {"adxl": [], "imu": []}                         # samples x scale, from expected.json
        for fs in spec["frames"]:
            c = dict((k[0], k[1]) for k in fs["checks"])
            if fs["type"] == mp.FT_RAW:
                key = mp.SENSORS[c["sensor"]]
                want[key] += [c["data"][i:i + 3] for i in range(0, len(c["data"]), 3)]
        for name, scale in (("adxl", 0.0039), ("imu", 0.000122)):
            self.assertEqual(len(got[name]), len(want[name]), name)
            for row, raw in zip(got[name], want[name]):
                for v, r in zip(row[1:], raw):
                    self.assertAlmostEqual(float(v), r * scale, delta=abs(r * scale) * 1e-5 + 1e-9)

    def test_collector_and_text_passthrough(self):
        c = mp.Collector()
        for name in ("hello_usb.bin", "live.bin", "spectrum_usb.bin", "results_usb.bin", "text_usb.bin"):
            with open(os.path.join(GOLDEN, name), "rb") as fp:
                c.push(fp.read())
        self.assertEqual(c.hello["link"], "usb")
        self.assertIn("xmic", c.spectra)
        self.assertEqual(c.diag["findings"][0]["f"], "unbalance")
        self.assertEqual(set(c.features), {"adxl", "xmic"})


if __name__ == "__main__":
    unittest.main(verbosity=1)
