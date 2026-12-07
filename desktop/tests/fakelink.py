# SPDX-License-Identifier: MIT
"""A small scripted MachineMedic for unit tests: answers the handshake and ``stream`` with real frames.

Unlike the full simulator (``mmdesk.sim``) it is deterministic and lets a test choose the firmware's stream
behaviour: ``multi=True`` (firmware 1.3.0: several sensors, reply with ``sensors``) or ``multi=False``
(firmware 1.2: only the first sensor streams, no ``sensors`` key), and drop chunks on purpose.
"""
from __future__ import annotations

import asyncio
import json
import math

import numpy as np

from mmdesk.links import Link
from mmdesk.proto import mp

RATES = {"adxl": 800.0, "imu": 833.0, "pdm": 16000.0, "xmic": 32000.0}
SCALES = {"adxl": 0.0039, "imu": 0.000122, "pdm": 0.0005, "xmic": 0.0005}
TONES = {"adxl": 24.6, "imu": 24.6, "pdm": 1000.0, "xmic": 440.0}


class FakeLink(Link):
    kind = "sim"

    def __init__(self, multi: bool = True, drop_every: int = 0, tick: float = 0.02) -> None:
        super().__init__()
        self.name = "fake"
        self.multi = multi
        self.drop_every = drop_every
        self.tick = tick
        self._open = False
        self._buf = b""
        self._seq = 0
        self.streams: dict[str, dict] = {}
        self._task: asyncio.Task | None = None
        self.lines: list[str] = []

    @property
    def is_open(self) -> bool:
        return self._open

    async def open(self) -> None:
        self._open = True
        # A self-rescheduling callback, not a task: tests build widgets between run() calls, and Qt may then
        # deliver the loop's timer events while asyncio considers the loop stopped - a task step would die
        # there ("no running event loop"), a plain callback does not care.
        self._loop = asyncio.get_running_loop()
        self._last = self._loop.time()
        self._handle_t = self._loop.call_later(self.tick, self._pump)

    async def close(self) -> None:
        self._open = False
        h = getattr(self, "_handle_t", None)
        if h is not None:
            h.cancel()

    async def write(self, data: bytes) -> None:
        self._buf += data
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            text = line.decode().strip()
            if text:
                self.lines.append(text)
                asyncio.get_running_loop().call_soon(self._handle, text)

    # ----------------------------------------------------------------------
    def _send(self, ftype: int, payload: bytes) -> None:
        if not self._open:
            return
        frame = mp.build_frame(ftype, self._seq, payload)
        self._seq = (self._seq + 1) & 0xFF
        self.on_data(frame)

    def _reply(self, rid, re_, **kw) -> None:
        obj = {"re": re_, "ok": kw.pop("ok", True)}
        if rid is not None:
            obj["id"] = rid
        obj.update(kw)
        self._send(mp.FT_JSON, json.dumps(obj).encode())

    def _handle(self, text: str) -> None:
        rid = None
        if text.startswith("#"):
            head, _, text = text.partition(" ")
            rid = int(head[1:])
        words = text.split()
        cmd = words[0].lower() if words else ""
        args = words[1:]
        if cmd in ("mode", "@bin", "bin"):
            if cmd == "mode" and args and args[0] == "text":
                return
            hello = {"t": "hello", "proto": 1, "fw": "1.3.0" if self.multi else "1.2.0", "name": "MachineMedic-TEST",
                     "board": "Nano 33 BLE Sense", "rev": 2, "link": "sim", "sensors": {
                         s: {"present": True, "enabled": True} for s in ("adxl", "imu", "pdm", "xmic", "env", "batt")}}
            if self.multi:
                hello["streamMax"] = 4
            self._send(mp.FT_HELLO, json.dumps(hello).encode())
        elif cmd == "time":
            self._reply(rid, "time", time=int(args[0]) if args else 0, synced=True)
        elif cmd == "schema":
            self._reply(rid, "schema", count=0, **{"from": 0}, settings=[], next=None)
        elif cmd == "get":
            self._reply(rid, "get", count=2, **{"from": 0}, values={"vib.lo": "10", "vib.hi": "1000"}, next=None)
        elif cmd in ("sub", "unsub"):
            self._reply(rid, cmd, subs=["live", "diag", "events"])
        elif cmd == "stream":
            self._cmd_stream(rid, args)
        else:
            self._reply(rid, cmd)

    def _cmd_stream(self, rid, args) -> None:
        if not args or args[0] in ("off", "stop"):
            if args:
                self.streams.clear()
            self._reply(rid, "stream", on=bool(self.streams), sensors=list(self.streams))
            return
        toks = [t for a in args for t in a.split(",") if t]
        names = [s for s in ("adxl", "imu", "pdm", "xmic") if s in toks or "all" in toks]
        if not self.multi:
            names = [s for s in ("adxl", "imu", "pdm", "xmic") if s == toks[0]][:1]
        self.streams = {s: {"seq": 0, "phase": 0.0, "acc": 0.0} for s in names}
        ents = [{"sensor": s, "fs": RATES[s], "fsIn": RATES[s], "decim": 1, "channels": 3 if s in ("adxl", "imu") else 1}
                for s in names]
        first = ents[0]
        extra = {"sensors": ents} if self.multi else {}
        self._reply(rid, "stream", sensor=first["sensor"], fs=first["fs"], fsIn=first["fsIn"], decim=1,
                    channels=first["channels"], csv=False, **extra)

    def _pump(self) -> None:
        if not self._open:
            return
        loop = self._loop
        now = loop.time()
        dt, self._last = now - self._last, now
        try:
            self._generate(dt)
        finally:
            if self._open:
                self._handle_t = loop.call_later(self.tick, self._pump)

    def _generate(self, dt: float) -> None:
        if True:
            for s, st in list(self.streams.items()):
                fs = RATES[s]
                st["acc"] += fs * dt
                n = int(st["acc"])
                st["acc"] -= n
                if n <= 0:
                    continue
                t = (st["phase"] + np.arange(n)) / fs
                st["phase"] += n
                ch = 3 if s in ("adxl", "imu") else 1
                cap = 384 // max(1, len(self.streams)) // ch
                if s in ("adxl", "imu"):
                    a = 0.05 * np.sin(2 * math.pi * TONES[s] * t)
                    sig = np.column_stack([0.3 * a, 0.5 * a, 1.0 + a])
                else:
                    sig = (0.2 * np.sin(2 * math.pi * TONES[s] * t))[:, None]
                counts = np.clip(np.round(sig / SCALES[s]), -32768, 32767).astype(np.int16)
                for i in range(0, n, cap):
                    part = counts[i:i + cap]
                    seq = st["seq"]
                    st["seq"] += 1
                    if self.drop_every and seq % self.drop_every == self.drop_every - 1:
                        continue
                    sid = mp.SENSORS.index(s)
                    self._send(mp.FT_RAW, mp.encode_raw(sid, ch, seq, fs, SCALES[s], part.reshape(-1).tolist()))
