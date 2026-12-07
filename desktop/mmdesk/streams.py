# SPDX-License-Identifier: MIT
"""Raw-stream buffers and timed recordings for the Test Bench.

:class:`StreamHub` listens to the store's ``raw`` signal (RAW frames decoded to :class:`~mmdesk.proto.RawBlock`)
and keeps, per sensor, a ring buffer of the last :data:`BUFFER_SECONDS` seconds in physical units (g for the
accelerometers, Pa for the microphones).  ``start_recording(seconds)`` collects the next N seconds of every
streamed sensor into a :class:`Recording` (gapless unless the link dropped chunks; the drops are counted).

Sample timing: the device stamps no times, so a sensor's time axis is ``index / fs``.  Chunks the link
dropped (``seq`` gaps) are not padded; :attr:`SensorBuffer.gaps` and :attr:`Recording.gaps` report them.
"""
from __future__ import annotations

import json
import os
import time
import wave
from dataclasses import dataclass, field

import numpy as np

from .proto import SENSOR_LABEL, STREAM_SENSORS, RawBlock
from .qt import QtCore, Signal

BUFFER_SECONDS = 40.0
CHANNEL_NAMES = {3: ["x", "y", "z"], 1: ["p"]}


class SensorBuffer:
    """Ring buffer of one sensor: ``capacity`` frames x ``channels`` (float32)."""

    def __init__(self, name: str, fs: float, channels: int, scale: float, seconds: float = BUFFER_SECONDS) -> None:
        self.name = name
        self.fs = float(fs)
        self.channels = int(channels)
        self.scale = float(scale)
        self.capacity = max(1024, int(self.fs * seconds))
        self.data = np.zeros((self.capacity, self.channels), dtype=np.float32)
        self.total = 0                 # frames received since the buffer was created
        self.chunks = 0
        self.gaps = 0
        self.last_seq: int | None = None
        self.last_at = 0.0
        self.started_at = time.time()

    @property
    def unit(self) -> str:
        return "g" if self.channels == 3 else "Pa"

    @property
    def filled(self) -> int:
        return min(self.total, self.capacity)

    def push(self, blk: RawBlock, data: np.ndarray | None = None) -> None:
        """Append a chunk; ``data`` overrides ``blk.data`` (e.g. calibrated values)."""
        if self.last_seq is not None and blk.seq > self.last_seq + 1:
            self.gaps += blk.seq - self.last_seq - 1
        self.last_seq = blk.seq
        self.chunks += 1
        self.last_at = time.time()
        d = (blk.data if data is None else data).astype(np.float32, copy=False)
        n = len(d)
        if n >= self.capacity:
            self.data[:] = d[-self.capacity:]
            self.total += n
            return
        i = self.total % self.capacity
        j = i + n
        if j <= self.capacity:
            self.data[i:j] = d
        else:
            k = self.capacity - i
            self.data[i:] = d[:k]
            self.data[:n - k] = d[k:]
        self.total += n

    def latest(self, frames: int) -> tuple[np.ndarray, np.ndarray]:
        """The last ``frames`` frames (fewer if not received yet) -> (t seconds since stream start, data)."""
        n = int(max(0, min(frames, self.filled)))
        if n == 0:
            return np.zeros(0), np.zeros((0, self.channels), dtype=np.float32)
        end = self.total % self.capacity
        start = end - n
        if start >= 0:
            d = self.data[start:end]
        else:
            d = np.concatenate([self.data[start:], self.data[:end]])
        t = (np.arange(self.total - n, self.total)) / self.fs
        return t, d

    def seconds(self) -> float:
        return self.total / self.fs if self.fs > 0 else 0.0


@dataclass
class SensorRecord:
    name: str
    fs: float
    channels: int
    unit: str
    data: np.ndarray               # frames x channels, float32, physical units
    gaps: int = 0
    t0: float = 0.0                # stream time (s) of the first frame

    @property
    def duration(self) -> float:
        return len(self.data) / self.fs if self.fs > 0 else 0.0

    @property
    def t(self) -> np.ndarray:
        return np.arange(len(self.data)) / self.fs


@dataclass
class Recording:
    """A finished measurement: per-sensor records plus context for the export."""

    seconds: float
    started: float                  # time.time() of the start
    sensors: dict = field(default_factory=dict)       # name -> SensorRecord
    device: dict = field(default_factory=dict)        # hello subset
    settings: dict = field(default_factory=dict)      # device settings (raw text)
    link: str = ""
    note: str = ""

    @property
    def gaps(self) -> int:
        return sum(r.gaps for r in self.sensors.values())

    def label(self) -> str:
        return time.strftime("%H:%M:%S", time.localtime(self.started))

    def meta(self) -> dict:
        return {
            "app": "MachineMedic Desktop", "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.started)),
            "seconds": self.seconds, "link": self.link, "device": self.device, "note": self.note,
            "sensors": {k: {"fs": r.fs, "channels": r.channels, "unit": r.unit, "frames": int(len(r.data)),
                            "droppedChunks": r.gaps, "label": SENSOR_LABEL.get(k, k)} for k, r in self.sensors.items()},
            "settings": self.settings,
        }

    # --------------------------------------------------------------- export ---
    def save_csv(self, path_base: str) -> list[str]:
        """One CSV per sensor: ``<base>_<sensor>.csv`` with ``# key: value`` header lines."""
        out = []
        root, ext = os.path.splitext(path_base)
        for name, r in self.sensors.items():
            p = f"{root}_{name}.csv" if len(self.sensors) > 1 or not ext else path_base
            cols = ["x", "y", "z"] if r.channels == 3 else ["p"][: r.channels]
            unit = r.unit
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write(f"# MachineMedic {SENSOR_LABEL.get(name, name)} raw stream\n")
                fh.write(f"# started: {self.meta()['started']}\n# fs_hz: {r.fs:.4f}\n# unit: {unit}\n")
                fh.write(f"# dropped_chunks: {r.gaps}\n")
                fh.write("t_s," + ",".join(f"{c}_{unit}" for c in cols) + "\n")
                t = r.t
                arr = np.column_stack([t, r.data.astype(np.float64)])
                np.savetxt(fh, arr, delimiter=",", fmt=["%.6f"] + ["%.6g"] * r.channels)
            out.append(p)
        return out

    def save_npz(self, path: str) -> str:
        arrays = {f"{k}": r.data for k, r in self.sensors.items()}
        np.savez_compressed(path, meta=json.dumps(self.meta()), **arrays)
        return path

    def save_wav(self, path_base: str) -> list[str]:
        """Microphone records as 16-bit WAV (normalised to -1 dBFS; the Pa scale goes into the JSON sidecar)."""
        out = []
        root, _ext = os.path.splitext(path_base)
        for name, r in self.sensors.items():
            if r.channels != 1:
                continue
            x = r.data[:, 0].astype(np.float64)
            x = x - x.mean()
            peak = float(np.max(np.abs(x))) or 1.0
            k = 0.89 * 32767.0 / peak
            pcm = np.clip(np.round(x * k), -32768, 32767).astype("<i2")
            p = f"{root}_{name}.wav"
            with wave.open(p, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(int(round(r.fs)))
                w.writeframes(pcm.tobytes())
            with open(p + ".json", "w", encoding="utf-8") as fh:
                json.dump({"pa_per_count": 1.0 / k, "fs_hz": r.fs, "note": "multiply samples by pa_per_count for Pa"},
                          fh, indent=2)
            out.append(p)
        return out

    def save_meta(self, path: str) -> str:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.meta(), fh, indent=2)
        return path


class StreamHub(QtCore.QObject):
    """Buffers of every streamed sensor + recordings.  Lives as long as the app; follows the current device."""

    buffersReset = Signal()
    recordingProgress = Signal(float)          # 0..1
    recordingDone = Signal(object)             # Recording
    recordingFailed = Signal(str)

    def __init__(self, store) -> None:
        super().__init__()
        self.store = store
        self.buffers: dict[str, SensorBuffer] = {}
        self._rec: dict | None = None
        self._rec_target: dict[str, int] = {}
        store.raw.connect(self._on_raw)
        store.deviceChanged.connect(lambda *_: self.reset())
        store.stream.connect(self._on_stream)

    def reset(self) -> None:
        self.buffers.clear()
        self.buffersReset.emit()

    def _on_stream(self, info) -> None:
        if info is None and self._rec is not None:
            self._finish_recording(partial=True)

    def buffer(self, sensor: str) -> SensorBuffer | None:
        return self.buffers.get(sensor)

    def calibration(self, sensor: str) -> tuple[np.ndarray, np.ndarray] | None:
        """(offset g, gain) per axis the firmware applies to its own captures: ADXL ``(raw - cal.ax.o*) * cal.ax.g*``,
        IMU ``raw - cal.imu.o*``.  Raw streams carry only the LSB scale, so the hub applies these.  None = identity.
        (Microphone streams already include the dB calibration in their scale.)"""
        dev = self.store.device
        if dev is None or sensor not in ("adxl", "imu"):
            return None
        pre = "cal.ax." if sensor == "adxl" else "cal.imu."

        def val(key: str, default: float) -> float:
            v = dev.get_value(key)
            try:
                v = float(v)
            except (TypeError, ValueError):
                return default
            return v if np.isfinite(v) else default

        off = np.array([val(pre + "o" + a, 0.0) for a in "xyz"])
        gain = np.array([val(pre + "g" + a, 1.0) for a in "xyz"]) if sensor == "adxl" else np.ones(3)
        if not off.any() and np.all(gain == 1.0):
            return None
        return off, gain

    def _on_raw(self, blk: RawBlock) -> None:
        name = blk.sensor_name
        if name not in STREAM_SENSORS:
            return
        data = blk.data                    # never modify the shared RawBlock: other listeners see it too
        if blk.channels == 3:
            cal = self.calibration(name)
            if cal is not None:
                data = (data - cal[0]) * cal[1]
        b = self.buffers.get(name)
        if b is None or abs(b.fs - blk.fs) > 1e-3 * max(1.0, b.fs) or b.channels != blk.channels:
            b = SensorBuffer(name, blk.fs, blk.channels, blk.scale)
            self.buffers[name] = b
            self.buffersReset.emit()
        b.push(blk, data)
        r = self._rec
        if r is not None and name in r["chunks"]:
            got = r["frames"][name]
            want = self._rec_target[name]
            if got < want:
                take = data[: want - got].astype(np.float32, copy=False)
                if r["t0"].get(name) is None:
                    r["t0"][name] = (b.total - len(data)) / b.fs
                    r["seq0"][name] = blk.seq
                    r["fs"][name] = blk.fs
                    r["ch"][name] = blk.channels
                r["chunks"][name].append(take)
                r["frames"][name] = got + len(take)
                r["last_seq"][name] = blk.seq
                self._progress()

    # ------------------------------------------------------------ recording ---
    @property
    def recording(self) -> bool:
        return self._rec is not None

    def start_recording(self, seconds: float, sensors: list[str], fs: dict[str, float]) -> None:
        """Record ``seconds`` of each sensor (``fs`` = expected rate per sensor, from the stream reply)."""
        sensors = [s for s in sensors if s in STREAM_SENSORS and fs.get(s, 0) > 0]
        if not sensors:
            raise ValueError("no streamed sensor to record")
        self._rec = {"seconds": float(seconds), "started": time.time(), "chunks": {s: [] for s in sensors},
                     "frames": {s: 0 for s in sensors}, "t0": {}, "seq0": {}, "last_seq": {}, "fs": {}, "ch": {}}
        self._rec_target = {s: max(1, int(round(seconds * fs[s]))) for s in sensors}
        self.recordingProgress.emit(0.0)

    def cancel_recording(self) -> None:
        self._rec = None
        self.recordingProgress.emit(0.0)

    def _progress(self) -> None:
        r = self._rec
        if r is None:
            return
        fr = [min(1.0, r["frames"][s] / self._rec_target[s]) for s in r["chunks"]]
        p = min(fr) if fr else 1.0
        self.recordingProgress.emit(p)
        if p >= 1.0:
            self._finish_recording()

    def _finish_recording(self, partial: bool = False) -> None:
        r, self._rec = self._rec, None
        if r is None:
            return
        dev = self.store.device
        rec = Recording(seconds=r["seconds"], started=r["started"])
        for s, chunks in r["chunks"].items():
            if not chunks:
                continue
            data = np.concatenate(chunks)
            ch = r["ch"].get(s, data.shape[1] if data.ndim == 2 else 1)
            gaps = max(0, (r["last_seq"].get(s, 0) - r["seq0"].get(s, 0) + 1) - len(chunks))
            rec.sensors[s] = SensorRecord(s, r["fs"][s], ch, "g" if ch == 3 else "Pa", data, gaps, r["t0"].get(s, 0.0))
        if dev is not None:
            h = dev.hello or {}
            rec.device = {k: h.get(k) for k in ("name", "fw", "board", "rev", "id", "link")}
            rec.settings = dict(dev.settings)
            rec.link = dev.kind
            cal = {}
            for s in rec.sensors:
                c = self.calibration(s)
                if c is not None:
                    cal[s] = {"offset_g": [float(x) for x in c[0]], "gain": [float(x) for x in c[1]]}
            if cal:
                rec.device["calibrationApplied"] = cal
        if partial:
            rec.note = "stopped early: the stream ended"
        if not rec.sensors:
            self.recordingFailed.emit("No samples arrived during the measurement.")
            return
        if partial:
            rec.seconds = max(sr.duration for sr in rec.sensors.values())
        self.recordingProgress.emit(1.0)
        self.recordingDone.emit(rec)
