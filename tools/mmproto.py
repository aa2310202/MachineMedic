# SPDX-License-Identifier: MIT
"""MachineMedic wire protocol (v1): frame parser, payload decoders and test encoders.

Pure Python 3.10+ standard library; follows
``docs/protocol.md`` byte for byte.  Frame layout (all numbers little-endian)::

    A5 5A | type | seq | len(2) | payload(len) | crc16(2)     CRC-16/CCITT-FALSE over type..payload

Bytes that are not part of a valid frame are handed to ``on_text`` (text-mode output).
"""
from __future__ import annotations

import binascii
import json
import math
import re
import struct
from dataclasses import dataclass, field
from typing import Callable, Iterable

SOF1, SOF2 = 0xA5, 0x5A
MAX_PAYLOAD = 4096
HEADER_LEN, TRAILER_LEN = 6, 2

FT_HELLO, FT_TEXT, FT_JSON = 0x01, 0x02, 0x03
FT_LIVE, FT_SPECTRUM, FT_WAVEFORM, FT_DIAG, FT_FEATURES, FT_TREND, FT_RAW, FT_EVENT = (
    0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17)
FRAME_NAMES = {
    FT_HELLO: "hello", FT_TEXT: "text", FT_JSON: "json", FT_LIVE: "live", FT_SPECTRUM: "spectrum",
    FT_WAVEFORM: "waveform", FT_DIAG: "diag", FT_FEATURES: "features", FT_TREND: "trend", FT_RAW: "raw",
    FT_EVENT: "event",
}

SENSORS = ["adxl", "imu", "pdm", "xmic", "env", "batt"]
AXES = ["x", "y", "z"]
SLOTS = ["adxl_x", "adxl_y", "adxl_z", "adxl_env", "imu_x", "imu_y", "imu_z", "pdm", "pdm_env", "xmic", "xmic_env"]
KINDS = {0: "acc", 1: "vel", 2: "env", 3: "audio", 4: "disp"}
MODES = ["idle", "monitor", "single", "stream", "bump", "baseline", "calibrate", "selftest"]
FAULTS = ["none", "unbalance", "misalignment", "bent_shaft", "looseness", "bearing_outer", "bearing_inner",
          "bearing_ball", "bearing_cage", "bearing_wear", "gear_mesh", "blade_pass", "electrical", "rotor_bar",
          "cavitation", "rub", "subsync", "resonance", "anomaly", "sensor"]
SEVERITIES = ["info", "watch", "warning", "alarm"]
ZONES = ["A", "B", "C", "D"]
LIVE_FLAGS = {"capturing": 0x01, "hold": 0x02, "alarmLatched": 0x04, "baseline": 0x08, "usbPower": 0x10,
              "xmicPlugged": 0x20, "timeSynced": 0x40, "streaming": 0x80}

NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"   # host -> device (write)
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"   # device -> host (notify)
USB_VID = 0x2341
MAX_COMMAND_LEN = 190


class ProtocolError(ValueError):
    """A payload is shorter than its header promises."""


# ------------------------------------------------------------------- CRC ---
def _make_table() -> list[int]:
    table = []
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
        table.append(crc)
    return table


_CRC_TABLE = _make_table()


def crc16_py(data: bytes | bytearray | memoryview, crc: int = 0xFFFF) -> int:
    """Table-driven reference implementation of :func:`crc16` (kept for the tests)."""
    for b in data:
        crc = ((crc << 8) & 0xFFFF) ^ _CRC_TABLE[((crc >> 8) ^ b) & 0xFF]
    return crc


def crc16(data: bytes | bytearray | memoryview, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection, no final XOR); check("123456789") = 0x29B1.

    ``binascii.crc_hqx`` computes exactly this CRC in C (it takes the initial value as its second argument),
    which keeps the parser fast enough for raw audio streams (~100 kB/s)."""
    return binascii.crc_hqx(data, crc)


def build_frame(ftype: int, seq: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload too large: {len(payload)}")
    body = bytes([ftype & 0xFF, seq & 0xFF]) + struct.pack("<H", len(payload)) + payload
    return bytes([SOF1, SOF2]) + body + struct.pack("<H", crc16(body))


def format_command(text: str, req_id: int | None = None) -> bytes:
    """``#<id> <text>\\n`` with control characters stripped and the firmware's 190-character limit enforced."""
    clean = re.sub(r"[\x00-\x1f\x7f]+", " ", text).strip()
    line = (f"#{req_id} " if req_id is not None else "") + clean
    if len(line) > MAX_COMMAND_LEN:
        raise ValueError(f"command longer than {MAX_COMMAND_LEN} characters")
    return (line + "\n").encode("utf-8")


# ---------------------------------------------------------------- parser ---
@dataclass
class Frame:
    type: int
    seq: int
    payload: bytes

    @property
    def name(self) -> str:
        return FRAME_NAMES.get(self.type, f"0x{self.type:02x}")


class FrameParser:
    """Incremental parser: ``push()`` accepts arbitrary chunks (BLE notifications, serial reads).

    Resynchronises by scanning for ``A5 5A`` and validating length + CRC; on failure it skips one byte.
    A candidate frame that is still incomplete is only waited for if no complete valid frame starts inside it.
    """

    def __init__(self, on_frame: Callable[[Frame], None], on_text: Callable[[str], None] | None = None):
        self.on_frame = on_frame
        self.on_text = on_text
        self.buf = bytearray()
        self.crc_errors = 0
        self.frames = 0

    def reset(self) -> None:
        self.buf.clear()

    def push(self, chunk: bytes) -> None:
        self.buf += chunk
        b = self.buf
        i = 0
        text_start = 0
        while i < len(b):
            if b[i] != SOF1:
                i += 1
                continue
            if i + 1 >= len(b):
                break
            if b[i + 1] != SOF2:
                i += 1
                continue
            if i + HEADER_LEN > len(b):
                break
            length = b[i + 4] | (b[i + 5] << 8)
            if length > MAX_PAYLOAD:
                i += 1
                continue
            total = HEADER_LEN + length + TRAILER_LEN
            if i + total > len(b):
                j = self._lookahead(i + 2)
                if j > 0:
                    i = j
                    continue
                break
            end = i + HEADER_LEN + length
            if crc16(memoryview(b)[i + 2:end]) != (b[end] | (b[end + 1] << 8)):
                self.crc_errors += 1
                i += 1
                continue
            if i > text_start:
                self._text(bytes(b[text_start:i]))
            frame = Frame(b[i + 2], b[i + 3], bytes(b[i + HEADER_LEN:end]))
            i += total
            text_start = i
            self.frames += 1
            self.on_frame(frame)
        if i > text_start:
            self._text(bytes(b[text_start:i]))
        del b[:i]

    def _lookahead(self, start: int) -> int:
        b = self.buf
        for j in range(start, len(b) - HEADER_LEN - TRAILER_LEN + 1):
            if b[j] != SOF1 or b[j + 1] != SOF2:
                continue
            length = b[j + 4] | (b[j + 5] << 8)
            end = j + HEADER_LEN + length
            if length > MAX_PAYLOAD or end + TRAILER_LEN > len(b):
                continue
            if crc16(memoryview(b)[j + 2:end]) == (b[end] | (b[end + 1] << 8)):
                return j
        return -1

    def _text(self, raw: bytes) -> None:
        if self.on_text and raw:
            self.on_text(raw.decode("utf-8", errors="replace"))


# -------------------------------------------------------------- decoders ---
def _nn(v: float) -> float | None:
    return None if math.isnan(v) or math.isinf(v) else v


def decode_json(payload: bytes) -> dict:
    """JSON payload; tolerates the ``nan`` / ``inf`` tokens a printf-based encoder may emit."""
    text = payload.decode("utf-8", errors="replace").rstrip("\x00")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        fixed = re.sub(r"(?<![\w\"])-?(nan|inf)(?![\w\"])", "null", text, flags=re.IGNORECASE)
        return json.loads(fixed)


_LIVE_FLOATS = ["velRms", "accRms", "accPeak", "crest", "kurtosis", "rpm", "speedConf", "amp1x", "amp2x", "hfRms",
                "xmicDbA", "pdmDbA", "tempC", "humidity", "pressureHpa", "battV"]


def decode_live(payload: bytes) -> dict:
    """LivePacket (type 0x10, 100 bytes). NaN fields become None."""
    if len(payload) < 100:
        raise ProtocolError(f"LIVE payload too short ({len(payload)} B)")
    version, mode, flags, alarm, uptime, captures = struct.unpack_from("<BBBBII", payload, 0)
    floats = struct.unpack_from("<16f", payload, 12)
    batt_pct, zone, top_fault, top_conf, health, present, enabled, profile = struct.unpack_from("<8B", payload, 76)
    anomaly, progress, pitch, roll = struct.unpack_from("<4f", payload, 84)
    out = {
        "version": version, "mode": mode, "modeName": MODES[mode] if mode < len(MODES) else "unknown",
        "flagsRaw": flags, "flags": {k: bool(flags & m) for k, m in LIVE_FLAGS.items()},
        "alarmLevel": alarm, "alarmLevelName": SEVERITIES[alarm] if alarm < 4 else None,
        "uptimeS": uptime, "captureCount": captures,
    }
    out.update({k: _nn(v) for k, v in zip(_LIVE_FLOATS, floats)})
    out.update({
        "battPct": batt_pct, "isoZone": None if zone == 255 else zone, "isoZoneName": ZONES[zone] if zone < 4 else None,
        "topFault": top_fault, "topFaultKey": FAULTS[top_fault] if top_fault < len(FAULTS) else "unknown",
        "topConf": top_conf, "health": health, "sensorsPresent": present, "sensorsEnabled": enabled,
        "sensors": {s: {"present": bool(present & (1 << i)), "enabled": bool(enabled & (1 << i))} for i, s in enumerate(SENSORS)},
        "activeProfile": profile, "anomaly": _nn(anomaly), "progress": _nn(progress),
        "tiltPitch": _nn(pitch), "tiltRoll": _nn(roll),
    })
    return out


def cdb_to_amp(cdb: int) -> float:
    """Centi-dB (``-32768`` = no data) to linear amplitude: ``10 ** (cdb / 2000)``."""
    return 0.0 if cdb == -32768 else 10.0 ** (cdb / 2000.0)


def amp_to_cdb(amp: float) -> int:
    if not amp > 0 or math.isinf(amp):
        return -32768
    return max(-32767, min(32767, round(2000 * math.log10(amp))))


@dataclass
class SpectrumChunk:
    slot: int
    source: int
    axis: int | None
    kind: int
    capture_id: int
    df: float
    speed_hz: float | None
    total_bins: int
    start_bin: int
    count: int
    averages: int
    cdb: tuple[int, ...]

    @property
    def slot_name(self) -> str:
        return SLOTS[self.slot] if self.slot < len(SLOTS) else f"slot{self.slot}"


def decode_spectrum_chunk(payload: bytes) -> SpectrumChunk:
    if len(payload) < 24:
        raise ProtocolError("SPECTRUM header too short")
    slot, source, axis, kind, cid, df, speed, total, start, count, averages, _ = struct.unpack_from("<BBBBIffHHHBB", payload, 0)
    if len(payload) < 24 + 2 * count:
        raise ProtocolError("SPECTRUM payload shorter than its count")
    cdb = struct.unpack_from(f"<{count}h", payload, 24)
    return SpectrumChunk(slot, source, None if axis == 255 else axis, kind, cid, df, _nn(speed), total, start, count, averages, cdb)


@dataclass
class Spectrum:
    slot_name: str
    source: int
    axis: int | None
    kind: int
    capture_id: int
    df: float
    speed_hz: float | None
    averages: int
    values: list[float]          # linear: g RMS per bin (vibration) or Pa RMS per bin (audio)

    @property
    def unit(self) -> str:
        return "Pa" if self.source in (2, 3) and self.kind in (2, 3) else "g"

    def freqs(self) -> list[float]:
        return [k * self.df for k in range(len(self.values))]


class SpectrumAssembler:
    """Collects SPECTRUM chunks per slot; returns a :class:`Spectrum` when every bin of a capture has arrived."""

    def __init__(self) -> None:
        self._slots: dict[int, dict] = {}

    def push(self, c: SpectrumChunk) -> Spectrum | None:
        if not c.total_bins:
            return None
        a = self._slots.get(c.slot)
        if (a is None or a["cid"] != c.capture_id or a["total"] != c.total_bins or a["df"] != c.df
                or (c.start_bin == 0 and a["got"][0])):
            a = {"cid": c.capture_id, "total": c.total_bins, "df": c.df, "cdb": [-32768] * c.total_bins,
                 "got": bytearray(c.total_bins), "n": 0, "head": c}
            self._slots[c.slot] = a
        for j, v in enumerate(c.cdb):
            k = c.start_bin + j
            if k >= c.total_bins:
                break
            a["cdb"][k] = v
            if not a["got"][k]:
                a["got"][k] = 1
                a["n"] += 1
        if a["n"] < a["total"]:
            return None
        del self._slots[c.slot]
        h = a["head"]
        return Spectrum(h.slot_name, h.source, h.axis, h.kind, h.capture_id, h.df, h.speed_hz, h.averages,
                        [cdb_to_amp(v) for v in a["cdb"]])


@dataclass
class WaveformChunk:
    source: int
    axis: int | None
    decimation: int
    capture_id: int
    fs: float
    scale: float
    start_index: int
    count: int
    total_count: int
    samples: tuple[int, ...]


def decode_waveform_chunk(payload: bytes) -> WaveformChunk:
    if len(payload) < 24:
        raise ProtocolError("WAVEFORM header too short")
    source, axis, dec, _r, cid, fs, scale, start, count, total = struct.unpack_from("<BBBBIffIHH", payload, 0)
    if len(payload) < 24 + 2 * count:
        raise ProtocolError("WAVEFORM payload shorter than its count")
    return WaveformChunk(source, None if axis == 255 else axis, dec or 1, cid, fs, scale, start, count, total,
                         struct.unpack_from(f"<{count}h", payload, 24))


@dataclass
class Waveform:
    source: int
    axis: int | None
    capture_id: int
    fs: float
    scale: float
    samples: list[float]         # physical units (g or Pa)

    @property
    def key(self) -> str:
        name = SENSORS[self.source]
        return name if self.axis is None else f"{name}:{AXES[self.axis]}"


class WaveformAssembler:
    def __init__(self) -> None:
        self._items: dict[tuple, dict] = {}

    def push(self, c: WaveformChunk) -> Waveform | None:
        if not c.total_count:
            return None
        key = (c.source, c.axis)
        a = self._items.get(key)
        if a is None or a["cid"] != c.capture_id or a["total"] != c.total_count or (c.start_index == 0 and a["got"][0]):
            a = {"cid": c.capture_id, "total": c.total_count, "raw": [0] * c.total_count, "got": bytearray(c.total_count), "n": 0, "head": c}
            self._items[key] = a
        for j, v in enumerate(c.samples):
            k = c.start_index + j
            if k >= c.total_count:
                break
            a["raw"][k] = v
            if not a["got"][k]:
                a["got"][k] = 1
                a["n"] += 1
        if a["n"] < a["total"]:
            return None
        del self._items[key]
        h = a["head"]
        return Waveform(h.source, h.axis, h.capture_id, h.fs, h.scale, [v * h.scale for v in a["raw"]])


@dataclass
class RawChunk:
    sensor: int
    channels: int
    frames: int
    seq: int
    fs: float
    scale: float
    data: tuple[int, ...]        # interleaved int16

    def rows(self) -> Iterable[tuple[float, ...]]:
        ch = self.channels
        for i in range(self.frames):
            yield tuple(self.data[i * ch + c] * self.scale for c in range(ch))


def decode_raw(payload: bytes) -> RawChunk:
    if len(payload) < 16:
        raise ProtocolError("RAW header too short")
    sensor, ch, frames, seq, fs, scale = struct.unpack_from("<BBHIff", payload, 0)
    ch = ch or 1
    if len(payload) < 16 + 2 * frames * ch:
        raise ProtocolError("RAW payload shorter than frames*channels")
    return RawChunk(sensor, ch, frames, seq, fs, scale, struct.unpack_from(f"<{frames * ch}h", payload, 16))


def decode_trend(payload: bytes) -> dict:
    """TREND frame -> ``{total, start, count, recordSize, records: [dict, ...]}`` in physical units (n/a -> None).

    ``start`` is the index of the first record; a slot torn by a power loss is skipped by the
    firmware, so the next frame's ``start`` jumps over it (records are not always contiguous)."""
    if len(payload) < 8:
        raise ProtocolError("TREND header too short")
    total, start, count, rec_size = struct.unpack_from("<HHHH", payload, 0)
    rec_size = rec_size or 32
    if rec_size < 32 or len(payload) < 8 + rec_size * count:
        raise ProtocolError("TREND payload shorter than its records")
    records = []
    for k in range(count):
        o = 8 + k * rec_size
        (t, profile, point, flags, level, vel, acc, pk, kurt, crest, rpm, a1, a2, top, conf, mic, temp, health, anom) = \
            struct.unpack_from("<IBBBBHHHHHHHHBBHhBB", payload, o)
        records.append({
            "index": start + k, "time": t, "timeValid": bool(flags & 1), "profile": profile, "point": point, "flags": flags,
            "alarm": bool(flags & 2), "manual": bool(flags & 4), "baseline": bool(flags & 8), "micExternal": bool(flags & 16),
            "level": level, "levelName": SEVERITIES[level] if level < 4 else None,
            "velRms": None if vel == 0xFFFF else vel / 100, "accRms": None if acc == 0xFFFF else acc / 1000,
            "accPeak": None if pk == 0xFFFF else pk / 1000, "kurtosis": None if kurt == 0xFFFF else kurt / 100,
            "crest": None if crest == 0xFFFF else crest / 100, "rpm": None if rpm in (0, 0xFFFF) else rpm,
            "amp1x": None if a1 == 0xFFFF else a1 / 100, "amp2x": None if a2 == 0xFFFF else a2 / 100,
            "topFault": top, "topFaultKey": FAULTS[top] if top < len(FAULTS) else "unknown", "topConf": conf,
            "micDbA": None if mic == 0xFFFF else mic / 10, "tempC": None if temp == -32768 else temp / 100,
            "health": None if health == 0xFF else health, "anomaly": None if anom == 0xFF else anom / 10,
        })
    return {"total": total, "start": start, "count": count, "recordSize": rec_size, "records": records}


TREND_COLUMNS = ["index", "time", "timeValid", "profile", "point", "level", "alarm", "velRms", "accRms", "accPeak", "kurtosis",
                 "crest", "rpm", "amp1x", "amp2x", "topFaultKey", "topConf", "micDbA", "tempC", "health", "anomaly"]


# -------------------------------------------------------------- encoders ---
# Used by the tests and for replaying captures; they follow docs/protocol.md independently of the decoders.
def encode_json(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode("utf-8")


def encode_live(o: dict) -> bytes:
    flags = o.get("flags", 0)
    if isinstance(flags, dict):
        flags = sum(m for k, m in LIVE_FLAGS.items() if flags.get(k))
    nan = float("nan")
    b = struct.pack("<BBBBII", o.get("version", 1), o.get("mode", 0), flags, o.get("alarmLevel", 0),
                    o.get("uptimeS", 0), o.get("captureCount", 0))
    b += struct.pack("<16f", *[(nan if o.get(k) is None else o[k]) for k in _LIVE_FLOATS])
    b += struct.pack("<8B", o.get("battPct", 0), 255 if o.get("isoZone") is None else o["isoZone"], o.get("topFault", 0),
                     o.get("topConf", 0), o.get("health", 0), o.get("sensorsPresent", 0), o.get("sensorsEnabled", 0),
                     o.get("activeProfile", 0))
    b += struct.pack("<4f", *[(nan if o.get(k) is None else o[k]) for k in ("anomaly", "progress", "tiltPitch", "tiltRoll")])
    assert len(b) == 100
    return b


def encode_spectrum_chunks(slot: int, source: int, axis: int | None, kind: int, capture_id: int, df: float,
                           speed_hz: float | None, averages: int, cdb: list[int], max_bins: int = 2000) -> list[bytes]:
    out = []
    total = len(cdb)
    for start in range(0, max(total, 1), max_bins):
        part = cdb[start:start + max_bins]
        out.append(struct.pack("<BBBBIffHHHBB", slot, source, 255 if axis is None else axis, kind, capture_id, df,
                               float("nan") if speed_hz is None else speed_hz, total, start, len(part), averages, 0)
                   + struct.pack(f"<{len(part)}h", *part))
    return out


def encode_waveform_chunks(source: int, axis: int | None, decimation: int, capture_id: int, fs: float, scale: float,
                           samples: list[int], max_count: int = 1000) -> list[bytes]:
    out = []
    for start in range(0, len(samples), max_count):
        part = samples[start:start + max_count]
        out.append(struct.pack("<BBBBIffIHH", source, 255 if axis is None else axis, decimation, 0, capture_id, fs, scale,
                               start, len(part), len(samples)) + struct.pack(f"<{len(part)}h", *part))
    return out


def encode_raw(sensor: int, channels: int, seq: int, fs: float, scale: float, data: list[int]) -> bytes:
    return struct.pack("<BBHIff", sensor, channels, len(data) // channels, seq, fs, scale) + struct.pack(f"<{len(data)}h", *data)


def encode_trend(total: int, start: int, records: list[dict]) -> bytes:
    out = struct.pack("<HHHH", total, start, len(records), 32)

    def u16(v, mul):
        return 0xFFFF if v is None else max(0, min(0xFFFE, round(v * mul)))

    for r in records:
        flags = r.get("flags", 0) | (1 if r.get("timeValid") else 0) | (2 if r.get("alarm") else 0) \
            | (4 if r.get("manual") else 0) | (8 if r.get("baseline") else 0) | (16 if r.get("micExternal") else 0)
        out += struct.pack(
            "<IBBBBHHHHHHHHBBHhBB", r["time"], r.get("profile", 0), r.get("point", 0), flags, r.get("level", 0),
            u16(r.get("velRms"), 100), u16(r.get("accRms"), 1000), u16(r.get("accPeak"), 1000), u16(r.get("kurtosis"), 100),
            u16(r.get("crest"), 100), r.get("rpm") or 0, u16(r.get("amp1x"), 100), u16(r.get("amp2x"), 100),
            r.get("topFault", 0), r.get("topConf", 0), u16(r.get("micDbA"), 10),
            -32768 if r.get("tempC") is None else round(r["tempC"] * 100),
            0xFF if r.get("health") is None else r["health"], 0xFF if r.get("anomaly") is None else round(r["anomaly"] * 10))
    return out


@dataclass
class Collector:
    """Convenience: feeds a FrameParser and keeps the decoded results (used by the CLI and the tests)."""

    live: dict | None = None
    hello: dict | None = None
    diag: dict | None = None
    features: dict = field(default_factory=dict)
    spectra: dict = field(default_factory=dict)
    waveforms: dict = field(default_factory=dict)
    events: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    responses: list = field(default_factory=list)
    trend: list = field(default_factory=list)
    raw: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self._spec = SpectrumAssembler()
        self._wave = WaveformAssembler()
        self.parser = FrameParser(self.handle, self.texts.append)

    def push(self, chunk: bytes) -> None:
        self.parser.push(chunk)

    def handle(self, f: Frame) -> None:
        if f.type == FT_HELLO:
            self.hello = decode_json(f.payload)
        elif f.type == FT_LIVE:
            self.live = decode_live(f.payload)
        elif f.type == FT_DIAG:
            self.diag = decode_json(f.payload)
        elif f.type == FT_FEATURES:
            d = decode_json(f.payload)
            self.features[d.get("src")] = d
        elif f.type == FT_JSON:
            self.responses.append(decode_json(f.payload))
        elif f.type == FT_EVENT:
            self.events.append(decode_json(f.payload))
        elif f.type == FT_TEXT:
            self.texts.append(f.payload.decode("utf-8", errors="replace"))
        elif f.type == FT_SPECTRUM:
            s = self._spec.push(decode_spectrum_chunk(f.payload))
            if s:
                self.spectra[s.slot_name] = s
        elif f.type == FT_WAVEFORM:
            w = self._wave.push(decode_waveform_chunk(f.payload))
            if w:
                self.waveforms[w.key] = w
        elif f.type == FT_TREND:
            self.trend.extend(decode_trend(f.payload)["records"])
        elif f.type == FT_RAW:
            self.raw.append(decode_raw(f.payload))
