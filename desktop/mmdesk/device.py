# SPDX-License-Identifier: MIT
"""One connected MachineMedic (USB, Bluetooth or the simulator) as a Qt object.

What it does:

* bytes from the :class:`~mmdesk.links.Link` go through ``mmproto.FrameParser``; frames become state
  (``hello``, ``live``, ``diag``, ``features``, ``spectra``, ``waveforms``) and Qt signals;
* a command queue keeps one command in flight (``#<id> text``); the JSON reply is matched by ``id`` (or by
  ``re`` for firmware without ids); commands answered by a data frame pass an ``expect`` predicate;
* the connect sequence: ``mode bin`` -> HELLO -> ``time <now>`` -> schema pages -> ``get all`` pages ->
  subscriptions (BLE: a lean set; USB and simulator: every spectrum slot and waveform);
* when the link drops unexpectedly the device reconnects by itself (USB re-enumeration after a reboot,
  Bluetooth out of range) and restores the previous subscriptions;
* raw streaming of several sensors at once (firmware 1.3.0 ``stream adxl imu ...``), with a graceful fallback
  to one sensor on older firmware.

Everything here runs on the GUI thread's asyncio loop (qasync); methods documented as ``async`` must be awaited
(or wrapped with ``asyncio.ensure_future`` from a Qt slot).
"""
from __future__ import annotations

import asyncio
import json
import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from .links import Link, LinkError
from .proto import STREAM_SENSORS, RawBlock, decode_raw_np, mp
from .qt import QtCore, Signal

DEFAULT_TIMEOUT = 5.0
LOG_PAGE = 120
BLE_SUBS = ["live", "diag", "features", "events", "spec:adxl_z", "spec:adxl_env", "spec:xmic", "wave:adxl:z"]
FULL_SUBS = (["live", "diag", "features", "events"] + ["spec:" + s for s in mp.SLOTS]
             + ["wave:adxl:x", "wave:adxl:y", "wave:adxl:z", "wave:imu:z", "wave:xmic", "wave:pdm"])
RECONNECT_DELAYS = [1, 1, 2, 2, 3, 3, 5, 5, 5, 8, 8, 10, 10, 15, 15, 20, 20, 30]


class DeviceError(Exception):
    """A command failed or timed out; ``str(e)`` is fit for the UI."""


class CommandTimeout(DeviceError):
    pass


# ================================================================ objects ===
@dataclass
class Spectrum:
    slot: int
    slot_name: str
    source: int
    source_name: str
    axis: int | None
    axis_name: str | None
    kind: int
    kind_name: str
    capture_id: int
    df: float
    speed_hz: float | None
    averages: int
    values: np.ndarray            # linear: g RMS per bin (vibration, envelope of accel) or Pa RMS per bin (mics)
    unit: str                     # 'g' | 'Pa'
    received_at: float = field(default_factory=time.time)

    @property
    def freqs(self) -> np.ndarray:
        return np.arange(len(self.values)) * self.df


@dataclass
class Waveform:
    source: int
    source_name: str
    axis: int | None
    axis_name: str | None
    capture_id: int
    fs: float
    scale: float
    decimation: int
    samples: np.ndarray           # physical units (g or Pa)
    unit: str
    received_at: float = field(default_factory=time.time)

    @property
    def key(self) -> str:
        return self.source_name if self.axis_name is None else f"{self.source_name}:{self.axis_name}"


@dataclass
class StreamSensor:
    name: str
    fs: float                     # rate on this link (after averaging)
    fs_in: float                  # sensor rate
    decim: int
    channels: int


@dataclass
class StreamInfo:
    sensors: dict                 # name -> StreamSensor, canonical order
    requested: list
    multi: bool                   # the firmware understood several sensors (reply carried "sensors")

    @property
    def names(self) -> list[str]:
        return list(self.sensors.keys())


class _SpectrumAssembler:
    def __init__(self) -> None:
        self._slots: dict[int, dict] = {}

    def reset(self) -> None:
        self._slots.clear()

    def push(self, c: "mp.SpectrumChunk") -> Spectrum | None:
        if not c.total_bins:
            return None
        a = self._slots.get(c.slot)
        if (a is None or a["cid"] != c.capture_id or a["total"] != c.total_bins or a["df"] != c.df
                or (c.start_bin == 0 and a["got"][0])):
            a = {"cid": c.capture_id, "total": c.total_bins, "df": c.df,
                 "cdb": np.full(c.total_bins, -32768, dtype=np.int32),
                 "got": np.zeros(c.total_bins, dtype=bool), "head": c}
            self._slots[c.slot] = a
        n = max(0, min(len(c.cdb), c.total_bins - c.start_bin))
        if n:
            a["cdb"][c.start_bin:c.start_bin + n] = c.cdb[:n]
            a["got"][c.start_bin:c.start_bin + n] = True
        if not a["got"].all():
            return None
        del self._slots[c.slot]
        h = a["head"]
        cdb = a["cdb"]
        vals = np.where(cdb == -32768, 0.0, np.power(10.0, cdb / 2000.0))
        src = h.source
        return Spectrum(
            slot=h.slot, slot_name=h.slot_name, source=src,
            source_name=mp.SENSORS[src] if src < len(mp.SENSORS) else str(src),
            axis=h.axis, axis_name=None if h.axis is None else mp.AXES[h.axis] if h.axis < 3 else str(h.axis),
            kind=h.kind, kind_name=mp.KINDS.get(h.kind, str(h.kind)), capture_id=h.capture_id, df=h.df,
            speed_hz=h.speed_hz, averages=h.averages, values=vals, unit="Pa" if src in (2, 3) else "g")


class _WaveformAssembler:
    def __init__(self) -> None:
        self._items: dict[tuple, dict] = {}

    def reset(self) -> None:
        self._items.clear()

    def push(self, c: "mp.WaveformChunk") -> Waveform | None:
        if not c.total_count:
            return None
        key = (c.source, c.axis)
        a = self._items.get(key)
        if a is None or a["cid"] != c.capture_id or a["total"] != c.total_count or (c.start_index == 0 and a["got"][0]):
            a = {"cid": c.capture_id, "total": c.total_count, "raw": np.zeros(c.total_count, dtype=np.int32),
                 "got": np.zeros(c.total_count, dtype=bool), "head": c}
            self._items[key] = a
        n = max(0, min(len(c.samples), c.total_count - c.start_index))
        if n:
            a["raw"][c.start_index:c.start_index + n] = c.samples[:n]
            a["got"][c.start_index:c.start_index + n] = True
        if not a["got"].all():
            return None
        del self._items[key]
        h = a["head"]
        src = h.source
        return Waveform(
            source=src, source_name=mp.SENSORS[src] if src < len(mp.SENSORS) else str(src), axis=h.axis,
            axis_name=None if h.axis is None else mp.AXES[h.axis] if h.axis < 3 else str(h.axis),
            capture_id=h.capture_id, fs=h.fs, scale=h.scale, decimation=h.decimation,
            samples=a["raw"].astype(np.float64) * h.scale, unit="Pa" if src in (2, 3) else "g")


# ========================================================== schema helpers ===
def normalize_descriptor(d: dict) -> dict:
    flags = d.get("flags") or []
    if isinstance(flags, str):
        flags = [f for f in flags.replace(",", " ").split() if f]
    out = dict(d)
    out["flags"] = list(flags)
    out["options"] = d.get("options") if isinstance(d.get("options"), list) else None
    out["values"] = d.get("values") if isinstance(d.get("values"), list) else None
    out["group"] = d.get("group") or "Other"
    out["groupPath"] = out["group"].split("/")
    out["dec"] = (2 if d.get("type") == "float" else 0) if d.get("dec") is None else d.get("dec")
    out["unit"] = d.get("unit") or ""
    out["profile"] = "profile" in flags
    out["reboot"] = "reboot" in flags
    out["advanced"] = "advanced" in flags
    out["readonly"] = "readonly" in flags
    out["isCal"] = "cal" in flags
    return out


def _truthy(raw: str) -> bool:
    return raw == "1" or raw.lower() in ("true", "on")


def setting_text(d: dict, raw: str) -> str:
    """Display text of a raw protocol value (``800 Hz``, ``On``, ``Hann``, ``1480 RPM``)."""
    unit = (" " + d["unit"]) if d.get("unit") else ""
    t = d.get("type")
    try:
        if t == "bool":
            return "On" if _truthy(raw) else "Off"
        if t == "enum":
            i = int(float(raw))
            opts = d.get("options") or []
            return opts[i] if 0 <= i < len(opts) else raw
        if t == "enum16":
            v = int(float(raw))
            vals = d.get("values") or []
            opts = d.get("options") or []
            return (opts[vals.index(v)] if v in vals and opts else raw) + unit
        if t == "float":
            v = float(raw)
            return f"{v:.{int(d.get('dec', 2))}f}{unit}" if math.isfinite(v) else raw
        if t == "string":
            return raw
    except (ValueError, TypeError):
        return raw
    return raw + unit


def normalize_cal_reply(r: Any) -> Any:
    """``accepted`` = command status, ``passed`` = wizard outcome; ``ok`` is False (``err`` = result) also for a
    wizard that finished without success."""
    if not isinstance(r, dict) or r.get("re") != "cal":
        return r
    out = dict(r)
    out["accepted"] = r.get("ok") is not False
    if r.get("done") is not None:
        out["passed"] = bool(r["passed"]) if r.get("passed") is not None else bool(r.get("ok"))
        if out["accepted"] and r.get("done") and not out["passed"]:
            out["ok"] = False
            out.setdefault("err", r.get("result") or "calibration failed")
    return out


# ================================================================ command ===
class _Cmd:
    __slots__ = ("id", "text", "line", "word", "future", "timeout", "expect", "timer", "sent_at")

    def __init__(self, cid, text, line, word, future, timeout, expect) -> None:
        self.id, self.text, self.line, self.word = cid, text, line, word
        self.future, self.timeout, self.expect = future, timeout, expect
        self.timer = None
        self.sent_at = 0.0


class _Waiter:
    __slots__ = ("name", "pred", "future", "timer")

    def __init__(self, name, pred, future) -> None:
        self.name, self.pred, self.future = name, pred, future
        self.timer = None


# ================================================================= Device ===
class Device(QtCore.QObject):
    """See the module docstring.  Create with a link, then ``await dev.open()``."""

    stateChanged = Signal(str)            # idle | connecting | connected | reconnecting | disconnected
    connected = Signal(dict)              # {"hello": ..., "reconnected": bool}
    disconnected = Signal(str)            # reason
    reconnecting = Signal(dict)           # {"attempt", "delay", "reason"}
    helloReceived = Signal(dict)
    liveReceived = Signal(dict)
    diagReceived = Signal(dict)
    featuresReceived = Signal(dict)
    spectrumReceived = Signal(object)     # Spectrum
    waveformReceived = Signal(object)     # Waveform
    rawReceived = Signal(object)          # RawBlock
    trendReceived = Signal(dict)          # {"total", "start", "records"}
    eventReceived = Signal(dict)
    jsonReceived = Signal(dict)
    textReceived = Signal(str)            # console text, one line per signal
    settingsChanged = Signal(dict)        # {"changed": [...], ...}
    schemaChanged = Signal(list)
    streamChanged = Signal(object)        # StreamInfo | None
    autodiagChanged = Signal(dict)        # {"supported", "on", "setup"}
    errorOccurred = Signal(str)

    def __init__(self, link: Link, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.link = link
        self.kind = link.kind
        self.state = "idle"
        self.is_connected = False
        self.hello: dict | None = None
        self.schema: list[dict] = []
        self.schema_by_key: dict[str, dict] = {}
        self.settings: dict[str, str] = {}
        self.live: dict | None = None
        self.diag: dict | None = None
        self.features: dict[str, dict | None] = {"adxl": None, "imu": None, "xmic": None, "pdm": None}
        self.spectra: dict[str, Spectrum] = {}
        self.waveforms: dict[str, Waveform] = {}
        self.last_event: dict | None = None
        self.cal_event: dict | None = None
        self.selftest_event: dict | None = None
        self.subs: set[str] = set()
        self.streaming: StreamInfo | None = None
        # Automatic Diagnostic (firmware 1.4.0): manual analysis unless it runs.  Older firmware always diagnoses
        # and cannot switch it off: supported False, on True.
        self.autodiag: dict = {"supported": False, "on": False, "setup": "auto"}
        self.last_diag: dict | None = None    # the last DIAG, kept after Automatic Diagnostic stops
        self.stats = {
            "rx_bytes": 0, "tx_bytes": 0, "frames": 0, "crc_errors": 0, "seq_gaps": 0, "text_bytes": 0,
            "commands": 0, "timeouts": 0, "connected_at": None, "last_frame_at": None, "raw_chunks": 0,
            "raw_gaps": 0, "raw_gaps_by_sensor": {},
        }
        self.last_error: str | None = None
        self.disconnect_reason: str | None = None

        self._parser = mp.FrameParser(self._on_frame, self._on_passthrough_text)
        self._spec_asm = _SpectrumAssembler()
        self._wave_asm = _WaveformAssembler()
        self._queue: list[_Cmd] = []
        self._inflight: _Cmd | None = None
        self._next_id = 1
        self._waiters: list[_Waiter] = []
        self._last_seq: int | None = None
        self._raw_seq: dict[int, int] = {}
        self._text_line = ""
        self._text_timer: asyncio.TimerHandle | None = None
        self._user_closing = False
        self._expect_gone: str | None = None
        self._hello_count = 0
        self._refresh_keys: set[str] = set()
        self._refresh_task: asyncio.Task | None = None
        self._reconnect_task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._lp: asyncio.AbstractEventLoop | None = None

    # ------------------------------------------------------------- basics ---
    @property
    def name(self) -> str:
        return (self.hello or {}).get("name") or self.link.name or "MachineMedic"

    @property
    def firmware(self) -> str | None:
        return (self.hello or {}).get("fw")

    @property
    def is_sim(self) -> bool:
        return self.kind == "sim"

    @property
    def stream_max(self) -> int:
        """How many sensors the firmware can stream at once (HELLO ``streamMax``; older firmware: 1)."""
        try:
            return max(1, int((self.hello or {}).get("streamMax") or 1))
        except (TypeError, ValueError):
            return 1

    def _loop(self) -> asyncio.AbstractEventLoop:
        if self._lp is None:
            self._lp = asyncio.get_event_loop()
        return self._lp

    def _spawn(self, coro) -> asyncio.Task:
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        t.add_done_callback(_log_task_error)
        return t

    def _set_state(self, s: str) -> None:
        if self.state != s:
            self.state = s
            self.stateChanged.emit(s)

    def _error(self, message: str) -> None:
        self.last_error = message
        self.errorOccurred.emit(message)

    # -------------------------------------------------------------- emits ---
    _SIGNALS = {
        "hello": "helloReceived", "live": "liveReceived", "diag": "diagReceived", "features": "featuresReceived",
        "spectrum": "spectrumReceived", "waveform": "waveformReceived", "raw": "rawReceived",
        "trend": "trendReceived", "event": "eventReceived", "json": "jsonReceived", "text": "textReceived",
    }

    def _emit(self, name: str, detail: Any) -> None:
        sig = self._SIGNALS.get(name)
        if sig:
            try:
                getattr(self, sig).emit(detail)
            except Exception as e:  # a slot raised: never break the receive path
                _report(e)
        c = self._inflight
        if c is not None and c.expect is not None:
            try:
                hit = bool(c.expect(name, detail))
            except Exception:
                hit = False
            if hit:
                self._complete(c, detail)
        if self._waiters:
            for w in list(self._waiters):
                if w.name != name or w.future.done():
                    continue
                try:
                    ok = w.pred is None or bool(w.pred(detail))
                except Exception:
                    ok = False
                if ok:
                    self._waiters.remove(w)
                    if w.timer:
                        w.timer.cancel()
                    w.future.set_result(detail)

    def wait_for(self, name: str, timeout: float = DEFAULT_TIMEOUT, pred: Callable[[Any], bool] | None = None):
        """Future resolved with the detail of the next ``name`` event matching ``pred``."""
        loop = self._loop()
        fut = loop.create_future()
        w = _Waiter(name, pred, fut)

        def _timeout():
            if w in self._waiters:
                self._waiters.remove(w)
            if not fut.done():
                fut.set_exception(CommandTimeout(f"Timed out waiting for {name}"))

        w.timer = loop.call_later(timeout, _timeout)
        self._waiters.append(w)
        fut.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
        return fut

    # ------------------------------------------------------------ connect ---
    async def open(self) -> "Device":
        """Open the link and run the connect sequence. Raises :class:`DeviceError` / :class:`LinkError`."""
        if self.is_connected:
            return self
        self._lp = asyncio.get_running_loop()
        self._user_closing = False
        self._set_state("connecting")
        self.link.on_data = self._on_data
        self.link.on_close = self._on_link_closed
        try:
            await self.link.open()
        except Exception:
            self._set_state("disconnected")
            raise
        try:
            await self._handshake(False)
        except Exception as e:
            try:
                await self.link.close()
            except Exception:
                pass
            self._fail_all(DeviceError(str(e)))
            self._set_state("disconnected")
            raise DeviceError(str(e)) from e
        return self

    async def _handshake(self, is_reconnect: bool) -> None:
        self._parser.reset()
        self._spec_asm.reset()
        self._wave_asm.reset()
        self._last_seq = None
        prev_hello = self.hello
        try:
            await self._write(b"\n")       # flush any half line in the firmware's assembler
        except Exception:
            pass
        hello = await self._request_hello()
        try:
            await self.set_time()
        except Exception as e:
            self._error(f"time sync failed: {e}")
        fw_changed = (not prev_hello or prev_hello.get("fw") != hello.get("fw")
                      or prev_hello.get("build") != hello.get("build"))
        if not is_reconnect or fw_changed or not self.schema:
            try:
                await self.refresh_schema()
            except Exception as e:
                self._error(f"schema: {e}")
        try:
            await self.refresh_settings()
        except Exception as e:
            self._error(f"settings: {e}")
        subs = sorted(self.subs) if (is_reconnect and self.subs) else self.default_subscriptions()
        try:
            await self.subscribe(subs)
        except Exception as e:
            self._error(f"subscribe: {e}")
        self.is_connected = True
        self.stats["connected_at"] = time.time()
        self.disconnect_reason = None
        self._set_state("connected")
        self.connected.emit({"hello": self.hello, "reconnected": bool(is_reconnect)})

    async def _request_hello(self) -> dict:
        last = None
        for cmd in ("mode bin", "@bin"):
            try:
                before = self._hello_count
                r = await self.command(cmd, timeout=3.0, expect=lambda n, d: n == "hello")
                if self._hello_count > before and self.hello:
                    return self.hello
                if isinstance(r, dict) and r.get("ok") is False:
                    raise DeviceError(r.get("err") or f"{cmd} rejected")
                return await self.wait_for("hello", 1.5)
            except Exception as e:
                last = e
        raise DeviceError("No reply from the MachineMedic firmware (no HELLO frame). Check that the board runs the "
                          "MachineMedic firmware" + (f" ({last})" if last else "") + ".")

    def default_subscriptions(self) -> list[str]:
        return list(BLE_SUBS if self.kind == "ble" else FULL_SUBS)

    async def close(self, reason: str = "user") -> None:
        """Close the link (user action). Switches the device back to text mode first."""
        self._user_closing = True
        if self._reconnect_task and not self._reconnect_task.done():
            self._reconnect_task.cancel()
        was_connected = self.is_connected
        if was_connected and self.link.is_open:
            try:
                if self.streaming:
                    await self._write(mp.format_command("stream off"))
                await self._write(mp.format_command("mode text"))
                await asyncio.sleep(0.05)
            except Exception:
                pass
        self.is_connected = False
        self._fail_all(DeviceError("Disconnected"))
        self._flush_text()
        try:
            await self.link.close()
        except Exception:
            pass
        self._set_streaming(None)
        self.disconnect_reason = reason
        was = self.state
        self._set_state("disconnected")
        if was != "disconnected":
            self.disconnected.emit(reason)

    def _on_link_closed(self, reason: str) -> None:
        if self._user_closing:
            return
        why = self._expect_gone or reason or "link closed"
        self.is_connected = False
        self._set_streaming(None)
        self._fail_all(DeviceError(f"Connection lost: {why}"))
        self._flush_text()
        # DFU and sleep do not come back; the simulator only comes back after a (simulated) reboot
        if self._expect_gone in ("dfu", "sleep") or (self.kind == "sim" and self._expect_gone != "reboot"):
            self.disconnect_reason = why
            was = self.state
            self._set_state("disconnected")
            if was != "disconnected":
                self.disconnected.emit(why)
            return
        if self._reconnect_task is None or self._reconnect_task.done():
            self._reconnect_task = self._spawn(self._reconnect_loop(why))

    async def _reconnect_loop(self, why: str) -> None:
        self._set_state("reconnecting")
        try:
            await self.link.close()
        except Exception:
            pass
        for attempt, delay in enumerate(RECONNECT_DELAYS, start=1):
            self.reconnecting.emit({"attempt": attempt, "delay": delay, "reason": why})
            await asyncio.sleep(delay)
            if self._user_closing:
                return
            try:
                await self.link.open()
            except Exception:
                continue
            try:
                self._expect_gone = None
                await self._handshake(True)
                return
            except Exception as e:
                self._error(f"Reconnect failed: {e}")
                try:
                    await self.link.close()
                except Exception:
                    pass
        self.disconnect_reason = why
        self._set_state("disconnected")
        self.disconnected.emit(why)

    async def cancel_reconnect(self) -> None:
        await self.close("user")

    # ------------------------------------------------------------ receive ---
    def _on_data(self, data: bytes) -> None:
        self.stats["rx_bytes"] += len(data)
        try:
            self._parser.push(data)
        except Exception as e:  # never let a bad chunk kill the link
            _report(e)
            self._parser.reset()
        self.stats["crc_errors"] = self._parser.crc_errors

    def _on_frame(self, f: "mp.Frame") -> None:
        now = time.time()
        st = self.stats
        st["frames"] += 1
        st["last_frame_at"] = now
        if self._last_seq is not None:
            gap = (f.seq - self._last_seq - 1) & 0xFF
            if gap:
                st["seq_gaps"] += gap
        self._last_seq = f.seq
        try:
            t = f.type
            if t == mp.FT_RAW:
                blk = decode_raw_np(f.payload)
                st["raw_chunks"] += 1
                last = self._raw_seq.get(blk.sensor)
                if last is not None and blk.seq > last + 1:      # seq <= last: the stream restarted
                    lost = blk.seq - last - 1
                    st["raw_gaps"] += lost
                    g = st["raw_gaps_by_sensor"]
                    g[blk.sensor_name] = g.get(blk.sensor_name, 0) + lost
                self._raw_seq[blk.sensor] = blk.seq
                self._emit("raw", blk)
            elif t == mp.FT_LIVE:
                obj = mp.decode_live(f.payload)
                obj["receivedAt"] = now
                self.live = obj
                self._emit("live", obj)
            elif t == mp.FT_JSON:
                self._on_json(mp.decode_json(f.payload))
            elif t == mp.FT_HELLO:
                obj = mp.decode_json(f.payload)
                self.hello = obj
                self._hello_count += 1
                ad = obj.get("autodiag")
                if isinstance(ad, dict):
                    self._set_autodiag(True, bool(ad.get("on")), str(ad.get("setup") or "auto"))
                else:
                    self._set_autodiag(False, True, "profile")
                self._emit("hello", obj)
            elif t == mp.FT_TEXT:
                self._append_text(f.payload.decode("utf-8", errors="replace"))
            elif t == mp.FT_SPECTRUM:
                spec = self._spec_asm.push(mp.decode_spectrum_chunk(f.payload))
                if spec is not None:
                    self.spectra[spec.slot_name] = spec
                    self._emit("spectrum", spec)
            elif t == mp.FT_WAVEFORM:
                wave = self._wave_asm.push(mp.decode_waveform_chunk(f.payload))
                if wave is not None:
                    self.waveforms[wave.key] = wave
                    self._emit("waveform", wave)
            elif t == mp.FT_DIAG:
                obj = mp.decode_json(f.payload)
                obj["receivedAt"] = now
                self.diag = obj
                self.last_diag = obj
                self._emit("diag", obj)
            elif t == mp.FT_FEATURES:
                obj = mp.decode_json(f.payload)
                obj["receivedAt"] = now
                if obj.get("src"):
                    self.features[obj["src"]] = obj
                self._emit("features", obj)
            elif t == mp.FT_TREND:
                obj = mp.decode_trend(f.payload)
                self._emit("trend", {"total": obj["total"], "start": obj["start"], "records": obj["records"]})
            elif t == mp.FT_EVENT:
                self._on_event(mp.decode_json(f.payload))
            # unknown frame types are ignored on purpose (forward compatibility)
        except Exception as e:
            self._error(f"Bad {mp.FRAME_NAMES.get(f.type, hex(f.type))} frame: {e}")

    def _on_json(self, obj: dict) -> None:
        self._emit("json", obj)
        c = self._inflight
        if c is None:
            return
        if obj.get("id") is not None:
            try:
                if int(obj["id"]) == c.id:
                    self._complete(c, obj)
            except (TypeError, ValueError):
                pass
            return
        if obj.get("re") and str(obj["re"]).lower() == c.word:
            self._complete(c, obj)

    def _on_event(self, ev: dict) -> None:
        self.last_event = ev
        kind = ev.get("ev")
        if kind == "settings":
            keys = ev.get("keys")
            self._schedule_settings_refresh(keys if isinstance(keys, list) else None)
        elif kind == "profile":
            if self.hello is not None and isinstance(ev.get("active"), int):
                self.hello["active"] = ev["active"]
                profs = self.hello.get("profiles")
                if isinstance(profs, list) and ev.get("name") is not None and 0 <= ev["active"] < len(profs):
                    profs[ev["active"]] = ev["name"]
            self._schedule_settings_refresh(None)
        elif kind == "cal":
            if ev.get("passed") is None:
                ev["passed"] = bool(ev.get("ok"))
            self.cal_event = ev
        elif kind == "selftest":
            self.selftest_event = ev
        elif kind == "autodiag":
            self._set_autodiag(True, bool(ev.get("on")), str(ev.get("setup") or self.autodiag.get("setup") or "auto"))
        elif kind == "mode" and ev.get("mode") != "stream" and self.streaming is not None:
            # the stream ended on the device (knob, cancel, another task)
            self._set_streaming(None)
        self._emit("event", ev)

    def _on_passthrough_text(self, s: str) -> None:
        self.stats["text_bytes"] += len(s)
        self._append_text(s)

    def _append_text(self, s: str) -> None:
        self._text_line += s
        while True:
            nl = self._text_line.find("\n")
            if nl < 0:
                break
            line = self._text_line[:nl + 1].replace("\r\n", "\n")
            self._text_line = self._text_line[nl + 1:]
            self._emit("text", line)
        if self._text_timer is not None:
            self._text_timer.cancel()
            self._text_timer = None
        if self._text_line:
            self._text_timer = self._loop().call_later(0.15, self._flush_text)

    def _flush_text(self) -> None:
        if self._text_timer is not None:
            self._text_timer.cancel()
            self._text_timer = None
        if self._text_line:
            s, self._text_line = self._text_line, ""
            self._emit("text", s)

    # ----------------------------------------------------------- commands ---
    async def _write(self, data: bytes | str) -> None:
        if isinstance(data, str):
            data = data.encode("utf-8")
        if not self.link.is_open:
            raise DeviceError("Not connected")
        await self.link.write(data)
        self.stats["tx_bytes"] += len(data)

    async def command(self, text: str, timeout: float = DEFAULT_TIMEOUT,
                      expect: Callable[[str, Any], bool] | None = None) -> Any:
        """Send ``#<id> text`` and return the JSON reply (also when ``ok`` is false: check ``r.get('ok')``),
        or the detail of the event ``expect`` accepted.  Raises :class:`CommandTimeout` / :class:`DeviceError`."""
        loop = self._loop()
        cid = self._next_id
        self._next_id = 1 if self._next_id >= 99999 else self._next_id + 1
        line = mp.format_command(text, cid)
        word = (text.strip().split() or [""])[0].lower().lstrip("@")
        fut = loop.create_future()
        self._queue.append(_Cmd(cid, text, line, word, fut, timeout, expect))
        self._pump()
        return await fut

    async def ok(self, text: str, timeout: float = DEFAULT_TIMEOUT) -> dict:
        """Like :meth:`command` but raises :class:`DeviceError` when the reply has ``ok: false``."""
        r = await self.command(text, timeout)
        if isinstance(r, dict) and r.get("ok") is False:
            raise DeviceError(r.get("err") or f'"{text}" failed')
        return r

    def _pump(self) -> None:
        if self._inflight is not None or not self._queue:
            return
        c = self._queue.pop(0)
        if c.future.done():
            self._loop().call_soon(self._pump)
            return
        if not self.link.is_open:
            c.future.set_exception(DeviceError("Not connected"))
            self._loop().call_soon(self._pump)
            return
        self._inflight = c
        c.sent_at = time.time()
        self.stats["commands"] += 1
        loop = self._loop()

        def _timeout():
            if self._inflight is not c:
                return
            self.stats["timeouts"] += 1
            self._inflight = None
            if not c.future.done():
                c.future.set_exception(CommandTimeout(f'No response to "{c.text}" within {c.timeout:g} s'))
            self._pump()

        c.timer = loop.call_later(c.timeout, _timeout)

        async def _send():
            try:
                await self._write(c.line)
            except Exception as e:
                if self._inflight is c:
                    if c.timer:
                        c.timer.cancel()
                    self._inflight = None
                    if not c.future.done():
                        c.future.set_exception(DeviceError(str(e)))
                    self._pump()

        self._spawn(_send())

    def _complete(self, c: _Cmd, value: Any) -> None:
        if self._inflight is not c:
            return
        if c.timer:
            c.timer.cancel()
        self._inflight = None
        if not c.future.done():
            c.future.set_result(value)
        self._loop().call_soon(self._pump)   # let the caller run before the next line goes out

    def _fail_all(self, err: Exception) -> None:
        c, self._inflight = self._inflight, None
        if c is not None:
            if c.timer:
                c.timer.cancel()
            if not c.future.done():
                c.future.set_exception(err)
        q, self._queue = self._queue, []
        for x in q:
            if not x.future.done():
                x.future.set_exception(err)
        for w in self._waiters:
            if w.timer:
                w.timer.cancel()
            if not w.future.done():
                w.future.set_exception(err)
        self._waiters.clear()

    async def send_raw(self, text: str) -> None:
        """Console: send a plain line (no id); replies arrive as text/json signals."""
        await self._write(text.replace("\r", " ").replace("\n", " ") + "\n")

    # ----------------------------------------------------------- settings ---
    async def refresh_schema(self) -> list[dict]:
        by_id: dict[int, dict] = {}
        start = 0
        for _ in range(200):
            r = await self.command(f"schema {start}", timeout=8.0)
            if not isinstance(r, dict) or r.get("ok") is False:
                raise DeviceError((r or {}).get("err") or "schema failed")
            for d in r.get("settings") or []:
                by_id[d.get("id", len(by_id))] = normalize_descriptor(d)
            nxt = r.get("next")
            if nxt is None or not int(nxt) > start:
                break
            start = int(nxt)
        self.schema = [by_id[k] for k in sorted(by_id)]
        self.schema_by_key = {d["key"]: d for d in self.schema}
        self.schemaChanged.emit(self.schema)
        return self.schema

    async def refresh_settings(self) -> dict[str, str]:
        changed = []
        start = 0
        for _ in range(200):
            r = await self.command(f"get all {start}", timeout=8.0)
            if not isinstance(r, dict) or r.get("ok") is False:
                raise DeviceError((r or {}).get("err") or "get all failed")
            for k, v in (r.get("values") or {}).items():
                v = "" if v is None else str(v)
                if self.settings.get(k) != v:
                    changed.append(k)
                self.settings[k] = v
            nxt = r.get("next")
            if nxt is None or not int(nxt) > start:
                break
            start = int(nxt)
        self.settingsChanged.emit({"changed": changed})
        return self.settings

    def _schedule_settings_refresh(self, keys: list[str] | None) -> None:
        if not self.is_connected:
            return
        if keys:
            self._refresh_keys.update(keys)
        else:
            self._refresh_keys.add("*")
        if self._refresh_task is not None and not self._refresh_task.done():
            return

        async def _run():
            await asyncio.sleep(0.25)
            keys_now = list(self._refresh_keys)
            self._refresh_keys.clear()
            try:
                if "*" in keys_now or len(keys_now) > 8:
                    await self.refresh_settings()
                else:
                    changed = []
                    for k in keys_now:
                        r = await self.command(f"get {k}")
                        if isinstance(r, dict) and r.get("ok") is not False and r.get("value") is not None:
                            v = str(r["value"])
                            if self.settings.get(k) != v:
                                changed.append(k)
                            self.settings[k] = v
                    self.settingsChanged.emit({"changed": changed})
            except Exception as e:
                self._error(f"settings refresh: {e}")

        self._refresh_task = self._spawn(_run())

    @staticmethod
    def value_to_text(value: Any) -> str:
        """Protocol text for a value: booleans -> 1/0, numbers without a trailing .0, labels pass through."""
        if value is True:
            return "1"
        if value is False:
            return "0"
        if value is None:
            return ""
        if isinstance(value, (float, np.floating)):
            value = float(value)
            if not math.isfinite(value):
                return "0"
            return str(int(value)) if value.is_integer() else repr(value)
        if isinstance(value, (int, np.integer)):
            return str(int(value))
        return str(value).replace("\r", " ").replace("\n", " ")

    async def set(self, key: str, value: Any) -> dict:
        """``set key value`` -> reply (check ``ok``); updates :attr:`settings` and emits settingsChanged."""
        text = self.value_to_text(value)
        r = await self.command(f"set {key} {text}")
        if isinstance(r, dict) and r.get("ok") is not False:
            k = r.get("key") or key
            v = str(r["value"]) if r.get("value") is not None else text
            changed = [k] if self.settings.get(k) != v else []
            self.settings[k] = v
            self.settingsChanged.emit({"changed": changed, "reboot": bool(r.get("reboot")), "key": k})
            if k == "profile":
                self._schedule_settings_refresh(None)
        return r

    async def get(self, key: str) -> dict:
        r = await self.command(f"get {key}")
        if isinstance(r, dict) and r.get("ok") is not False and r.get("value") is not None:
            self.settings[r.get("key") or key] = str(r["value"])
        return r

    def descriptor(self, key: str) -> dict | None:
        return self.schema_by_key.get(key)

    def get_value(self, key: str) -> Any:
        """Typed value of a setting (bool, number or str); None when unknown."""
        raw = self.settings.get(key)
        if raw is None:
            return None
        d = self.schema_by_key.get(key)
        if d is None:
            return raw
        if d.get("type") == "bool":
            return _truthy(raw)
        if d.get("type") == "string":
            return raw
        try:
            v = float(raw)
            return int(v) if v.is_integer() and d.get("type") != "float" else v
        except ValueError:
            return raw

    def get_text(self, key: str) -> str:
        raw = self.settings.get(key)
        if raw is None:
            return ""
        d = self.schema_by_key.get(key)
        return setting_text(d, raw) if d else raw

    # ------------------------------------------------------------ actions ---
    async def subscribe(self, items) -> dict | None:
        return await self._sub_command("sub", _as_list(items))

    async def unsubscribe(self, items) -> dict | None:
        return await self._sub_command("unsub", _as_list(items))

    async def _sub_command(self, word: str, items: list[str]) -> dict | None:
        lines: list[list[str]] = []
        cur: list[str] = []
        for it in items:
            if cur and len(word + " " + " ".join(cur + [it])) > 120:
                lines.append(cur)
                cur = []
            cur.append(it)
        if cur:
            lines.append(cur)
        last = None
        for part in lines:
            last = await self.command(word + " " + " ".join(part))
            if isinstance(last, dict) and last.get("ok") is False:
                raise DeviceError(last.get("err") or f"{word} failed")
            if isinstance(last, dict) and isinstance(last.get("subs"), list):
                self.subs = set(last["subs"])
            else:
                for it in part:
                    if word == "sub":
                        if it == "none":
                            self.subs.clear()
                        else:
                            self.subs.add(it)
                    elif it == "all":
                        self.subs.clear()
                    else:
                        self.subs.discard(it)
        return last

    async def measure(self) -> dict:
        return await self.command("measure", timeout=10.0)

    async def monitor(self, on: bool) -> dict:
        return await self.command("monitor " + ("on" if on else "off"))

    async def hold(self, on: bool | None = None) -> dict:
        return await self.command("hold" if on is None else "hold " + ("on" if on else "off"))

    async def ack(self) -> dict:
        return await self.command("ack")

    async def cancel(self) -> dict:
        return await self.command("cancel")

    async def request_spectrum(self, slot: str | int) -> Spectrum:
        name = mp.SLOTS[slot] if isinstance(slot, int) else str(slot)
        wait = self.wait_for("spectrum", 10.0, lambda s: s.slot_name == name)
        try:
            r = await self.command(f"spec {name}", timeout=10.0,
                                   expect=lambda n, d: n == "spectrum" and d.slot_name == name)
        except Exception:
            wait.cancel()
            raise
        if isinstance(r, Spectrum):
            wait.cancel()
            return r
        if isinstance(r, dict) and r.get("ok") is False:
            wait.cancel()
            raise DeviceError(r.get("err") or f"no spectrum for {name}")
        return await wait

    async def request_waveform(self, src: str, axis: str | None = "z", points: int = 1024) -> Waveform:
        s = str(src).lower()
        mono = s in ("xmic", "pdm")
        a = None if mono else (axis or "z")
        key = s if mono else f"{s}:{a}"
        cmd = f"wave {s} {points}" if mono else f"wave {s} {a} {points}"

        def fits(w) -> bool:
            return w.key == key and (not points > 0 or len(w.samples) <= points)

        wait = self.wait_for("waveform", 10.0, fits)
        try:
            r = await self.command(cmd, timeout=10.0, expect=lambda n, d: n == "waveform" and fits(d))
        except Exception:
            wait.cancel()
            raise
        if isinstance(r, Waveform):
            wait.cancel()
            return r
        if isinstance(r, dict) and r.get("ok") is False:
            wait.cancel()
            raise DeviceError(r.get("err") or f"no waveform for {key}")
        return await wait

    # ---------------------------------------------------------- streaming ---
    def _set_streaming(self, info: StreamInfo | None) -> None:
        if info is None and self.streaming is None:
            return
        self.streaming = info
        self.streamChanged.emit(info)

    async def start_stream(self, sensors) -> StreamInfo:
        """Raw-stream one or several of ``adxl imu pdm xmic`` -> RAW frames (``rawReceived``).

        Firmware 1.3.0 streams several sensors at once (reply ``sensors``).  Older firmware streams only the
        first one; the returned :class:`StreamInfo` then lists just that sensor and ``multi`` is False."""
        req = [s for s in STREAM_SENSORS if s in {str(x).lower() for x in _as_list(sensors)}]
        if not req:
            raise DeviceError("nothing to stream")
        if len(req) > 1 and self.stream_max < 2:
            req = req[:1]
        self._raw_seq.clear()
        r = await self.command("stream " + " ".join(req), timeout=6.0)
        if not isinstance(r, dict) or r.get("ok") is False:
            raise DeviceError((r or {}).get("err") or "stream failed")
        info = parse_stream_reply(r, req)
        self._set_streaming(info)
        return info

    async def stop_stream(self) -> dict | None:
        try:
            r = await self.command("stream off")
        finally:
            self._set_streaming(None)
        return r

    # ------------------------------------------------- Automatic Diagnostic ---
    def _set_autodiag(self, supported: bool, on: bool, setup: str) -> None:
        new = {"supported": bool(supported), "on": bool(on), "setup": "profile" if setup == "profile" else "auto"}
        if new == self.autodiag:
            return
        was_on = self.autodiag.get("on")
        self.autodiag = new
        if was_on and not new["on"]:
            self.diag = None              # findings belong to the run; last_diag keeps them for the record
        self.autodiagChanged.emit(dict(new))

    def _autodiag_reply(self, r: Any) -> dict:
        if not isinstance(r, dict) or r.get("ok") is False:
            raise DeviceError((r or {}).get("err") or "autodiag failed")
        self._set_autodiag(True, bool(r.get("on")), str(r.get("setup") or self.autodiag.get("setup") or "auto"))
        return r

    async def autodiag_start(self, setup: str | None = None) -> dict:
        """Start Automatic Diagnostic (firmware 1.4.0+).  setup: 'auto' (no machine details needed) or
        'profile' (the active machine profile); None keeps the device's diag.setup."""
        if not self.autodiag.get("supported"):
            raise DeviceError("this firmware always diagnoses; update it to 1.4.0 to switch Automatic Diagnostic")
        tail = f" {setup}" if setup in ("auto", "profile") else ""
        return self._autodiag_reply(await self.command("autodiag start" + tail, timeout=6.0))

    async def autodiag_stop(self) -> dict:
        if not self.autodiag.get("supported"):
            raise DeviceError("this firmware always diagnoses; update it to 1.4.0 to switch Automatic Diagnostic")
        return self._autodiag_reply(await self.command("autodiag stop", timeout=6.0))

    async def autodiag_status(self) -> dict:
        if not self.autodiag.get("supported"):
            return dict(self.autodiag)
        return self._autodiag_reply(await self.command("autodiag status"))

    @property
    def diagnosing(self) -> bool:
        """True while findings / health / alarms are meaningful (Automatic Diagnostic runs, or old firmware)."""
        return bool(self.autodiag.get("on"))

    # ---------------------------------------------------------------- log ---
    async def log_count(self) -> dict:
        return await self.command("log count")

    async def log_clear(self) -> dict:
        return await self.command("log clear")

    async def log_now(self) -> dict:
        return await self.command("log now")

    async def log_get(self, start: int, n: int | None = None,
                      progress: Callable[[int, int], None] | None = None) -> list[dict]:
        """Trend records with index in ``[start, start+n)`` (physical units). A slot torn by a power loss is
        skipped by the firmware, so fewer records can come back; never duplicates."""
        start = max(0, int(start))
        end = math.inf if n is None else start + max(0, int(n))
        out: list[dict] = []
        pos = start
        total = None
        while pos < end:
            count = int(min(LOG_PAGE, end - pos))
            page = await self._log_page(pos, count)
            if page["total"] is not None:
                total = page["total"]
            out.extend(page["records"])
            nxt = max(pos + len(page["records"]), page["end"] or 0)
            if nxt <= pos:
                break
            pos = nxt
            if progress:
                want = (min(total, end) if total is not None else end) - start
                try:
                    progress(len(out), int(want) if math.isfinite(want) else len(out))
                except Exception:
                    pass
            if total is not None and pos >= total:
                break
        return out

    async def log_get_all(self, progress: Callable[[int, int], None] | None = None) -> list[dict]:
        r = await self.log_count()
        count = int((r or {}).get("count") or 0)
        if not count:
            return []
        return await self.log_get(0, count, progress)

    async def _log_page(self, start: int, n: int) -> dict:
        loop = self._loop()
        got: dict[int, dict] = {}
        state = {"total": None, "reach": start, "want": None}
        done = loop.create_future()
        quiet: list[asyncio.TimerHandle | None] = [None]

        def expected() -> int:
            t = state["total"]
            return n if t is None else max(0, min(n, t - start))

        def complete() -> bool:
            return len(got) >= expected() or (state["want"] is not None and state["reach"] >= start + state["want"])

        def finish() -> None:
            if not done.done():
                done.set_result(None)

        def arm_quiet(sec: float) -> None:
            if quiet[0]:
                quiet[0].cancel()
            quiet[0] = loop.call_later(sec, finish)

        def on_trend(t: dict) -> None:
            state["total"] = t["total"]
            for rec in t["records"]:
                if start <= rec["index"] < start + n:
                    got[rec["index"]] = rec
            state["reach"] = max(state["reach"], t["start"] + len(t["records"]))
            if complete():
                finish()
            else:
                arm_quiet(2.5)

        self.trendReceived.connect(on_trend)
        overall = loop.call_later(20.0, finish)
        try:
            r = await self.command(
                f"log get {start} {n}", timeout=15.0,
                expect=lambda name, d: name == "trend" and d["start"] + len(d["records"]) >= min(start + n, d["total"]))
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "log get failed")
            if isinstance(r, dict) and r.get("re") and r.get("count") is not None:
                state["want"] = int(r["count"])
                if r.get("total") is not None and state["total"] is None:
                    state["total"] = int(r["total"])
                if state["want"] == 0:
                    if state["total"] is None:
                        state["total"] = start
                    finish()
            if complete():
                finish()
            elif not done.done():
                arm_quiet(2.5)
            await done
        finally:
            overall.cancel()
            if quiet[0]:
                quiet[0].cancel()
            try:
                self.trendReceived.disconnect(on_trend)
            except (RuntimeError, TypeError):
                pass
        if not got and state["want"] not in (None, 0) and state["reach"] <= start:
            raise DeviceError("Timed out reading the trend log")
        records = [got[k] for k in sorted(got)]
        want = state["want"]
        end = start + want if want is not None else max(state["reach"], start + len(records))
        return {"total": state["total"], "records": records, "end": end}

    # ----------------------------------------------------- tasks & wizards ---
    async def baseline(self, action: str = "status", n: int | None = None) -> dict:
        return await self.command(f"baseline {action}" + (f" {n}" if n is not None else ""))

    async def bump(self, hits: int | None = None) -> dict:
        return await self.command("bump" + (f" {hits}" if hits is not None else ""))

    async def selftest(self) -> dict:
        return await self.command("selftest", timeout=8.0)

    async def cal(self, action: str = "status", arg: Any = None) -> dict:
        tail = f" {arg}" if arg not in (None, "") else ""
        return normalize_cal_reply(await self.command(f"cal {action}{tail}", timeout=8.0))

    async def set_profile(self, n: int) -> dict:
        if not 1 <= int(n) <= 4:
            raise ValueError("profile number must be 1..4")
        r = await self.command(f"profile {int(n)}")
        if isinstance(r, dict) and r.get("ok") is not False:
            try:
                await self.refresh_settings()
            except Exception as e:
                self._error(f"settings: {e}")
        return r

    async def get_profile(self) -> dict:
        return await self.command("profile")

    async def set_time(self, unix: float | None = None) -> dict:
        return await self.command(f"time {int(time.time() if unix is None else unix)}")

    async def save(self) -> dict:
        return await self.command("save")

    async def defaults(self, keep_cal: bool) -> dict:
        r = await self.command("defaults keepcal" if keep_cal else "defaults")
        try:
            await self.refresh_settings()
        except Exception as e:
            self._error(f"settings: {e}")
        return r

    async def set_name(self, name: str) -> dict:
        """Bluetooth name (takes effect after a reboot); keeps ``settings['ble.name']`` in step."""
        r = await self.command(f"name {name}")
        if isinstance(r, dict) and r.get("ok") is not False:
            v = str(r.get("name") if r.get("name") is not None else name)
            changed = ["ble.name"] if self.settings.get("ble.name") != v else []
            self.settings["ble.name"] = v
            self.settingsChanged.emit({"changed": changed, "reboot": bool(r.get("reboot", True)), "key": "ble.name"})
        return r

    async def version(self) -> dict:
        return await self.command("version")

    async def help(self) -> dict:
        return await self.command("help")

    async def info(self) -> Any:
        return await self.command("info", expect=lambda n, d: n == "hello")

    async def status(self) -> Any:
        return await self.command("status", expect=lambda n, d: n == "live")

    async def stats_cmd(self) -> dict:
        return await self.command("stats")

    async def reboot(self) -> dict:
        return await self._gone_command("reboot")

    async def dfu(self) -> dict:
        return await self._gone_command("dfu")

    async def sleep_device(self) -> dict:
        return await self._gone_command("sleep")

    async def _gone_command(self, word: str) -> dict:
        """The device may vanish before it answers: a missing reply is not an error here."""
        self._expect_gone = word

        def _clear():
            if self._expect_gone == word:
                self._expect_gone = None

        self._loop().call_later(15.0, _clear)
        try:
            return await self.command(word, timeout=2.5)
        except Exception:
            return {"re": word, "ok": True, "note": "no reply (device restarting)"}

    # ------------------------------------------------------------- export ---
    def snapshot(self) -> dict:
        """Everything known, JSON-serialisable (for bug reports and exports)."""
        def spec(s: Spectrum) -> dict:
            return {"slot": s.slot_name, "source": s.source_name, "axis": s.axis_name, "kind": s.kind_name,
                    "captureId": s.capture_id, "df": s.df, "speedHz": s.speed_hz, "averages": s.averages,
                    "unit": s.unit, "values": [float(v) for v in s.values]}

        def wave(w: Waveform) -> dict:
            return {"source": w.source_name, "axis": w.axis_name, "captureId": w.capture_id, "fs": w.fs,
                    "decimation": w.decimation, "unit": w.unit, "samples": [float(v) for v in w.samples]}

        return {
            "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": self.kind, "hello": self.hello,
            "settings": dict(self.settings), "live": self.live, "diag": self.diag, "features": self.features,
            "spectra": {k: spec(v) for k, v in self.spectra.items()},
            "waveforms": {k: wave(v) for k, v in self.waveforms.items()},
            "stats": {k: v for k, v in self.stats.items()},
        }


# ================================================================ helpers ===
def parse_stream_reply(r: dict, requested: list[str]) -> StreamInfo:
    """The ``stream`` reply -> :class:`StreamInfo`.  Firmware 1.3.0 lists every sensor in ``sensors``; older
    firmware describes only the (single) streamed sensor in the top-level fields."""
    out: dict[str, StreamSensor] = {}

    def ent(n: str, e: dict) -> StreamSensor:
        return StreamSensor(n, _f(e.get("fs")), _f(e.get("fsIn"), e.get("fs")), int(e.get("decim") or 1),
                            int(e.get("channels") or (3 if n in ("adxl", "imu") else 1)))

    sens = r.get("sensors")
    if isinstance(sens, list) and sens and isinstance(sens[0], dict):
        for e in sens:
            n = str(e.get("sensor"))
            out[n] = ent(n, e)
        multi = True
    else:
        n = str(r.get("sensor") or (requested[0] if requested else ""))
        out[n] = ent(n, r)
        multi = False
    ordered = {k: out[k] for k in STREAM_SENSORS if k in out}
    ordered.update({k: v for k, v in out.items() if k not in ordered})
    return StreamInfo(ordered, list(requested), multi)


def _as_list(items) -> list[str]:
    if isinstance(items, str):
        return [x for x in items.replace(",", " ").split() if x]
    return [str(x) for x in items if str(x)]


def _f(*vals) -> float:
    for v in vals:
        try:
            if v is not None:
                return float(v)
        except (TypeError, ValueError):
            continue
    return 0.0


def _report(e: BaseException) -> None:
    import sys
    import traceback
    traceback.print_exception(type(e), e, e.__traceback__, file=sys.stderr)


def _log_task_error(t: asyncio.Task) -> None:
    if t.cancelled():
        return
    e = t.exception()
    if e is not None and not isinstance(e, (DeviceError, LinkError, asyncio.CancelledError)):
        _report(e)


def to_json(obj: Any) -> str:
    return json.dumps(obj, indent=2, default=lambda o: o.tolist() if isinstance(o, np.ndarray) else str(o))


__all__ = ["Device", "DeviceError", "CommandTimeout", "Spectrum", "Waveform", "StreamInfo", "StreamSensor", "RawBlock",
           "normalize_descriptor", "setting_text", "normalize_cal_reply", "parse_stream_reply", "BLE_SUBS", "FULL_SUBS",
           "to_json"]
