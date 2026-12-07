#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""MachineMedic command line tool: talk to the device over USB serial or Bluetooth LE.

    python tools/mm_cli.py scan
    python tools/mm_cli.py info                       # auto: USB board if plugged in, else first BLE device
    python tools/mm_cli.py --serial COM5 live -n 10
    python tools/mm_cli.py --ble MachineMedic-1A2B measure
    python tools/mm_cli.py get all | get m.rpm | set m.rpm 2950 | schema
    python tools/mm_cli.py stream adxl --seconds 10 -o raw.csv
    python tools/mm_cli.py stream adxl imu -s 10 -o raw.csv  # one CSV per sensor: raw_adxl.csv, raw_imu.csv
    python tools/mm_cli.py log -o trend.csv
    python tools/mm_cli.py spectrum adxl_z -o spectrum.csv

Only needs ``pyserial`` (USB) and/or ``bleak`` (Bluetooth); both are imported lazily.
The serial port is never opened at 1200 baud: that is the Arduino "touch" which reboots the board
into its bootloader.  Python 3.10+.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
import threading
import time
from typing import Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # also works under `python -I`
import mmproto as mp  # noqa: E402

DEFAULT_BAUD = 115200
FORBIDDEN_BAUD = 1200


class CliError(Exception):
    """A problem to show to the user without a traceback."""


# ----------------------------------------------------------------- links ---
class Link:
    """A byte pipe to the device. ``on_data`` is called on the asyncio loop with every received chunk."""

    name = "link"

    def __init__(self) -> None:
        self.on_data: Callable[[bytes], None] = lambda b: None
        self.on_close: Callable[[str], None] = lambda reason: None

    async def open(self) -> None: ...
    async def close(self) -> None: ...
    async def write(self, data: bytes) -> None: ...


def find_serial_port() -> str | None:
    try:
        from serial.tools import list_ports
    except ImportError:
        return None
    for p in list_ports.comports():
        if p.vid == mp.USB_VID:
            return p.device
    return None


class SerialLink(Link):
    def __init__(self, port: str, baud: int = DEFAULT_BAUD) -> None:
        super().__init__()
        if int(baud) == FORBIDDEN_BAUD:
            raise CliError("refusing to open the port at 1200 baud: that reboots the Nano 33 BLE into its bootloader")
        self.port, self.baud = port, int(baud)
        self.name = f"USB {port}"
        self._ser = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    async def open(self) -> None:
        try:
            import serial
        except ImportError as e:
            raise CliError("pyserial is required for USB: pip install pyserial") from e
        loop = asyncio.get_running_loop()
        try:
            self._ser = serial.Serial(self.port, self.baud, timeout=0.05, write_timeout=2)
        except serial.SerialException as e:
            raise CliError(f"cannot open {self.port}: {e} (close the Arduino Serial Monitor or any other program using it)") from e
        self._ser.dtr = True      # the board only sends data while DTR is asserted

        def reader() -> None:
            while not self._stop.is_set():
                try:
                    data = self._ser.read(self._ser.in_waiting or 1)
                except Exception as e:       # port unplugged
                    loop.call_soon_threadsafe(self.on_close, str(e))
                    return
                if data:
                    loop.call_soon_threadsafe(self.on_data, data)

        self._thread = threading.Thread(target=reader, daemon=True)
        self._thread.start()

    async def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        if self._ser:
            try:
                self._ser.close()
            except Exception:
                pass

    async def write(self, data: bytes) -> None:
        await asyncio.get_running_loop().run_in_executor(None, self._ser.write, data)


async def ble_scan(timeout: float = 5.0) -> list[tuple[str, str, int | None]]:
    """(name, address, rssi) of MachineMedic devices (name prefix or NUS service in the advertisement)."""
    try:
        from bleak import BleakScanner
    except ImportError as e:
        raise CliError("bleak is required for Bluetooth: pip install bleak") from e
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    out = []
    for dev, adv in found.values():
        name = adv.local_name or dev.name or ""
        if name.startswith("MachineMedic") or mp.NUS_SERVICE in [u.lower() for u in (adv.service_uuids or [])]:
            out.append((name, dev.address, adv.rssi))
    return sorted(out, key=lambda t: -(t[2] or -999))


class BleLink(Link):
    """Nordic UART Service. Writes are kept <= the negotiated MTU - 3 (20 bytes when the stack cannot tell)."""

    def __init__(self, target: str | None = None, scan_s: float = 5.0) -> None:
        super().__init__()
        self.target, self.scan_s = target, scan_s
        self.name = "BLE"
        self._client = None
        self._chunk = 20

    async def open(self) -> None:
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError as e:
            raise CliError("bleak is required for Bluetooth: pip install bleak") from e
        found = await ble_scan(self.scan_s)
        t = (self.target or "").lower()
        match = [f for f in found if not t or t in (f[0].lower(), f[1].lower())]
        if not match:
            raise CliError("no MachineMedic found over Bluetooth" + (f" matching '{self.target}'" if self.target else "")
                           + " (is it switched on, in range and not connected to another app?)")
        name, address, _ = match[0]
        self.name = f"BLE {name or address}"
        dev = await BleakScanner.find_device_by_address(address, timeout=self.scan_s)
        if dev is None:
            raise CliError(f"{address} disappeared while connecting")
        closed = lambda _c: self.on_close("disconnected")  # noqa: E731
        try:   # Windows: do not trust the GATT cache (it breaks after a firmware change of the service layout)
            self._client = BleakClient(dev, disconnected_callback=closed, winrt={"use_cached_services": False})
        except TypeError:
            self._client = BleakClient(dev, disconnected_callback=closed)
        await self._client.connect()
        svc = self._client.services.get_service(mp.NUS_SERVICE)
        if svc is None:
            raise CliError("the device has no Nordic UART service (wrong firmware?)")
        self._rx = svc.get_characteristic(mp.NUS_RX)
        size = getattr(self._rx, "max_write_without_response_size", 0) or 0
        self._chunk = max(20, min(int(size), 244)) if size else max(20, min(int(getattr(self._client, "mtu_size", 23)) - 3, 244))
        self._no_resp = "write-without-response" in self._rx.properties
        await self._client.start_notify(mp.NUS_TX, lambda _s, data: self.on_data(bytes(data)))

    async def close(self) -> None:
        if self._client and self._client.is_connected:
            try:
                await self._client.disconnect()
            except Exception:
                pass

    async def write(self, data: bytes) -> None:
        # One GATT operation at a time: the awaits below serialise the chunks of a line.
        for i in range(0, len(data), self._chunk):
            await self._client.write_gatt_char(self._rx, data[i:i + self._chunk], response=not self._no_resp)


# --------------------------------------------------------------- session ---
class Session:
    """Binary-mode conversation: send ``#id command``, match the JSON reply, collect everything else."""

    def __init__(self, link: Link) -> None:
        self.link = link
        self.data = mp.Collector()
        self.data.parser.on_text = lambda t: self.on_text(t)
        self.on_text: Callable[[str], None] = lambda t: None
        self.on_frame: Callable[[mp.Frame], None] = lambda f: None
        self._next_id = 1
        self._pending: dict[int, asyncio.Future] = {}
        self._hello: asyncio.Future | None = None
        link.on_data = self._rx
        link.on_close = self._closed
        self.data.parser.on_frame = self._frame

    def _closed(self, reason: str) -> None:
        for f in self._pending.values():
            if not f.done():
                f.set_exception(CliError(f"connection lost ({reason})"))

    def _rx(self, chunk: bytes) -> None:
        self.data.push(chunk)

    def _frame(self, f: mp.Frame) -> None:
        before = len(self.data.responses)
        self.data.handle(f)
        if f.type == mp.FT_HELLO and self._hello and not self._hello.done():
            self._hello.set_result(self.data.hello)
        if f.type == mp.FT_JSON and len(self.data.responses) > before:
            r = self.data.responses[-1]
            fut = self._pending.pop(r.get("id"), None)
            if fut and not fut.done():
                fut.set_result(r)
        self.on_frame(f)

    async def open(self, timeout: float = 8.0) -> dict:
        await self.link.open()
        self._hello = asyncio.get_running_loop().create_future()
        await self.link.write(b"\n")                       # flush any half-typed line in the firmware
        for attempt in ("mode bin", "@bin"):
            await self.link.write(mp.format_command(attempt))
            try:
                return await asyncio.wait_for(asyncio.shield(self._hello), timeout / 2)
            except asyncio.TimeoutError:
                continue
        raise CliError("no HELLO frame: is the MachineMedic firmware running on this port?")

    async def command(self, text: str, timeout: float = 5.0) -> dict:
        rid = self._next_id
        self._next_id = self._next_id % 99999 + 1
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        await self.link.write(mp.format_command(text, rid))
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            self._pending.pop(rid, None)
            raise CliError(f'no response to "{text}" within {timeout:g} s') from None

    async def ok(self, text: str, timeout: float = 5.0) -> dict:
        r = await self.command(text, timeout)
        if not r.get("ok", True):
            raise CliError(f'"{text}" failed: {r.get("err", "error")}')
        return r

    async def wait_for(self, pred: Callable[[], bool], timeout: float, what: str) -> None:
        end = time.monotonic() + timeout
        while not pred():
            if time.monotonic() > end:
                raise CliError(f"timed out waiting for {what}")
            await asyncio.sleep(0.02)

    async def close(self) -> None:
        try:
            await self.link.write(mp.format_command("stream off"))
            await self.link.write(mp.format_command("mode text"))
            await asyncio.sleep(0.05)
        except Exception:
            pass
        await self.link.close()


async def connect(args: argparse.Namespace) -> Session:
    if args.serial:
        link: Link = SerialLink(args.serial, args.baud)
    elif args.ble is not None:
        link = BleLink(args.ble or None, args.scan_time)
    else:
        port = find_serial_port()
        link = SerialLink(port, args.baud) if port else BleLink(None, args.scan_time)
    s = Session(link)
    hello = await s.open()
    print(f"# connected via {link.name}: {hello.get('name')} fw {hello.get('fw')} ({hello.get('board', '?')})", file=sys.stderr)
    return s


# ----------------------------------------------------------- subcommands ---
def fmt(v, d=2) -> str:
    return "-" if v is None else (f"{v:.{d}f}" if isinstance(v, float) else str(v))


def live_line(d: dict) -> str:
    return (f"{d['modeName']:<9} vel {fmt(d['velRms'])} mm/s [{d['isoZoneName'] or '-'}]  acc {fmt(d['accRms'], 3)} g  "
            f"rpm {fmt(d['rpm'], 0)}  mic {fmt(d['xmicDbA'], 1)} dBA  temp {fmt(d['tempC'], 1)} C  "
            f"health {d['health']}  top {d['topFaultKey']} {d['topConf']}%  batt {fmt(d['battV'])} V")


def print_diag(d: dict) -> None:
    iso = d.get("iso", {})
    print(f"health {d.get('health')}  level {d.get('levelName')}  ISO zone {iso.get('zone')} ({fmt(iso.get('vel'))} mm/s, {iso.get('class')})  "
          f"speed {fmt(d.get('speed', {}).get('rpm'), 0)} rpm")
    for f in d.get("findings", []):
        print(f"  {f['name']:<24} {f['c']:>3}%  {f['sev'].upper():<8} {f.get('ev', '')}")
        if f.get("advice"):
            print(f"      -> {f['advice']}")
    if not d.get("findings"):
        print("  no findings")
    if d.get("na"):
        print("  not assessable: " + ", ".join(d["na"]))


async def cmd_scan(args) -> None:
    print("USB ports:")
    try:
        from serial.tools import list_ports
        ports = list(list_ports.comports())
        for p in ports:
            mark = "  <- Arduino" if p.vid == mp.USB_VID else ""
            print(f"  {p.device:<10} {p.description}{mark}")
        if not ports:
            print("  (none)")
    except ImportError:
        print("  pyserial not installed (pip install pyserial)")
    print("Bluetooth LE:")
    try:
        devs = await ble_scan(args.scan_time)
        for name, addr, rssi in devs:
            print(f"  {name or '(no name)':<20} {addr}  rssi {rssi}")
        if not devs:
            print("  (no MachineMedic found)")
    except CliError as e:
        print(f"  {e}")


async def cmd_info(s: Session, args) -> None:
    h = s.data.hello
    print(json.dumps(h, indent=2))


async def cmd_live(s: Session, args) -> None:
    n = 0
    seen = None
    while args.count <= 0 or n < args.count:
        await s.wait_for(lambda: s.data.live is not None and s.data.live is not seen, 10, "a LIVE packet")
        seen = s.data.live
        print(json.dumps(seen) if args.json else live_line(seen))
        n += 1


def print_measurement(f: dict) -> None:
    """Manual analysis (Automatic Diagnostic off): the FEATURES of the vibration sensor."""
    speed = f.get("speed") or {}
    print(f"overall {fmt(f.get('overall'))} mm/s  ISO zone {f.get('zone') or '-'}  speed {fmt(speed.get('rpm'), 0)} rpm "
          f"({speed.get('src', '-')})")
    bands = f.get("bands") or {}
    edges = bands.get("edges") or []
    prim = (f.get("axes") or {}).get(f.get("primary") or "z") or {}
    if prim.get("bands"):
        cells = [("-" if b[0] is None else f"{b[0]:.2f}") for b in prim["bands"]]
        print("  six bands mm/s (from " + " ".join(f"{e:g}" for e in edges) + " X): " + "  ".join(cells))
    for p in (prim.get("peaks") or [])[:6]:
        print(f"  peak {fmt(p[0])} Hz  {fmt(p[1], 3)} mm/s")


async def cmd_measure(s: Session, args) -> None:
    # Firmware 1.4.0 diagnoses only while Automatic Diagnostic runs (HELLO "autodiag",
    # absent on older firmware, which always diagnoses); otherwise a measurement's
    # result is its FEATURES (manual analysis).
    ad = (s.data.hello or {}).get("autodiag")
    diagnosing = not isinstance(ad, dict) or bool(ad.get("on"))
    s.data.diag = None
    s.data.features.clear()
    await s.ok("sub diag features events")
    await s.ok("measure", 10)
    if diagnosing:
        await s.wait_for(lambda: s.data.diag is not None, args.timeout, "the diagnosis")
        if args.json:
            print(json.dumps(s.data.diag, indent=2))
        else:
            print_diag(s.data.diag)
        return
    await s.wait_for(lambda: bool(s.data.features), args.timeout, "the measurement")
    await asyncio.sleep(0.3)                               # the other sensors' FEATURES follow at once
    if args.json:
        print(json.dumps(s.data.features, indent=2))
        return
    vib = s.data.features.get("adxl") or s.data.features.get("imu")
    if vib:
        print_measurement(vib)
    for src in ("xmic", "pdm"):
        a = s.data.features.get(src)
        if a:
            print(f"{src}: {fmt(a.get('dba'), 1)} dB(A)  {fmt(a.get('dbspl'), 1)} dB SPL")
    print("  (Automatic Diagnostic is off: no findings - 'autodiag start' on the device link to diagnose)")


async def cmd_get(s: Session, args) -> None:
    if args.key.lower() == "all":
        start, rows = 0, {}
        while start is not None:
            r = await s.ok(f"get all {start}")
            rows.update(r.get("values", {}))
            start = r.get("next")
        for k, v in rows.items():
            print(f"{k} = {v}")
    else:
        r = await s.ok(f"get {args.key}")
        print(f"{r.get('key', args.key)} = {r.get('value')}" + (f"   ({r['text']})" if r.get("text") else ""))


async def cmd_set(s: Session, args) -> None:
    r = await s.ok(f"set {args.key} {' '.join(args.value)}")
    print(f"{r.get('key')} = {r.get('value')}" + ("   (takes effect after reboot)" if r.get("reboot") else ""))
    if args.save:
        await s.ok("save")
        print("saved")


async def cmd_schema(s: Session, args) -> None:
    start, items = 0, []
    while start is not None:
        r = await s.ok(f"schema {start}")
        items += r.get("settings", [])
        start = r.get("next")
    if args.json:
        print(json.dumps(items, indent=2))
        return
    group = None
    for d in items:
        if d.get("group") != group:
            group = d.get("group")
            print(f"\n[{group}]")
        rng = f"{d['min']}..{d['max']}" if d["type"] in ("u8", "u16", "float") else (",".join(d.get("options", [])) if d.get("options") else "")
        print(f"  {d['key']:<14} {d['type']:<7} def {str(d.get('def')):<8} {rng} {d.get('unit', '')}  {d.get('help', '')}")


STREAM_SOURCES = ("adxl", "imu", "pdm", "xmic")      # the raw-streamable sensors, protocol order


def stream_sources(items: list[str]) -> list[str]:
    """``stream`` arguments (spaces or commas, ``all``) -> distinct sources in the order given."""
    out: list[str] = []
    for item in items:
        for name in (x.strip().lower() for x in item.split(",")):
            if not name:
                continue
            if name not in STREAM_SOURCES + ("all",):
                raise CliError(f"unknown stream source '{name}' (adxl, imu, pdm, xmic or all)")
            if name not in out:
                out.append(name)
    if not out:
        raise CliError("nothing to stream")
    return out


def per_sensor_path(path: str, sensor: str) -> str:
    """raw.csv -> raw_adxl.csv (one file per sensor when several stream)."""
    root, ext = os.path.splitext(path)
    return f"{root}_{sensor}{ext}"


async def cmd_stream(s: Session, args) -> None:
    srcs = stream_sources(args.source)
    rows: dict[int, list[tuple]] = {}       # per sensor id: the samples
    info: dict[int, dict] = {}
    gaps: dict[int, int] = {}
    last_seq: dict[int, int] = {}

    def on_frame(f: mp.Frame) -> None:
        if f.type != mp.FT_RAW:
            return
        c = mp.decode_raw(f.payload)
        # firmware 1.3.0 streams several sensors at once: each one numbers its own chunks
        last = last_seq.get(c.sensor)
        if last is not None and c.seq != last + 1:
            gaps[c.sensor] = gaps.get(c.sensor, 0) + 1
        last_seq[c.sensor] = c.seq
        info[c.sensor] = dict(fs=c.fs, channels=c.channels, scale=c.scale)
        rows.setdefault(c.sensor, []).extend(c.rows())

    s.on_frame = on_frame
    r = await s.ok("stream " + " ".join(srcs))
    # reply: the first sensor at the top level, every sensor in "sensors" (firmware >= 1.3.0)
    entries = [e for e in r.get("sensors") or [] if isinstance(e, dict)] or [r]
    streamed = [str(e.get("sensor") or srcs[0]) for e in entries]
    desc = ", ".join(f"{e.get('sensor') or srcs[0]} {e.get('fs')} Hz ({e.get('channels')} ch)" for e in entries)
    print(f"# streaming {desc} for {args.seconds:g} s", file=sys.stderr)
    if len(srcs) > 1 and "sensors" not in r:
        print("# this firmware streams one sensor at a time (update to 1.3.0 for several)", file=sys.stderr)
    await asyncio.sleep(args.seconds)
    await s.command("stream off")
    s.on_frame = lambda f: None
    for name in streamed:
        sid = mp.SENSORS.index(name) if name in mp.SENSORS else -1
        path = per_sensor_path(args.output, name) if len(streamed) > 1 else args.output
        data = rows.get(sid, [])
        cols = ["x", "y", "z"] if info.get(sid, {}).get("channels", 1) == 3 else ["value"]
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["t_s"] + cols)
            fs = info.get(sid, {}).get("fs") or 1
            for i, row in enumerate(data):
                w.writerow([f"{i / fs:.6f}"] + [f"{v:.6g}" for v in row])
        g = gaps.get(sid, 0)
        print(f"# wrote {len(data)} {name} samples to {path}"
              + (f"  ({g} gaps: dropped chunks, the link is too slow for this rate; use USB or fewer sensors)" if g else ""),
              file=sys.stderr)


async def wait_trend(s: Session, start: int, end: int, timeout: float, quiet: float = 1.5) -> None:
    """Wait until TREND records reach index end-1, or (torn last slot) no frame came for `quiet` s."""
    deadline = time.monotonic() + timeout
    seen, quiet_until = -1, time.monotonic() + quiet
    while end > start:
        have = [r["index"] for r in s.data.trend if start <= r["index"] < end]
        if have and max(have) + 1 >= end:
            return
        if len(s.data.trend) != seen:
            seen, quiet_until = len(s.data.trend), time.monotonic() + quiet
        elif have and time.monotonic() > quiet_until:
            return
        if time.monotonic() > deadline:
            raise CliError("timed out waiting for log records")
        await asyncio.sleep(0.02)


async def cmd_log(s: Session, args) -> None:
    r = await s.ok("log count")
    total = int(r.get("count", 0))
    print(f"# {total} records on the device", file=sys.stderr)
    s.data.trend.clear()
    pos = 0
    while pos < total:
        n = min(100, total - pos)
        rep = await s.ok(f"log get {pos} {n}", 15)
        # reply {from, count, total}: TREND frames follow for [pos, pos+count).  A slot torn by a
        # power loss is skipped by the firmware, so wait for the range to be covered (or, when its
        # last slot is the torn one, for the frames to stop) instead of counting records.
        end = pos + int(rep.get("count", n))
        await wait_trend(s, pos, end, 15)
        pos = max(end, pos + 1)
    recs = sorted({r["index"]: r for r in s.data.trend}.values(), key=lambda r: r["index"])
    with open(args.output, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(mp.TREND_COLUMNS)
        for rec in recs:
            w.writerow(["" if rec.get(c) is None else rec.get(c) for c in mp.TREND_COLUMNS])
    print(f"# wrote {len(recs)} records to {args.output}", file=sys.stderr)


async def cmd_spectrum(s: Session, args) -> None:
    s.data.spectra.pop(args.slot, None)
    await s.ok(f"spec {args.slot}", 10)
    await s.wait_for(lambda: args.slot in s.data.spectra, 10, "the spectrum")
    sp = s.data.spectra[args.slot]
    with open(args.output, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["freq_hz", f"amplitude_{sp.unit}_rms", "level_db"])
        for k, a in enumerate(sp.values):
            w.writerow([f"{k * sp.df:.4f}", f"{a:.6g}", "" if a <= 0 else f"{20 * __import__('math').log10(a):.2f}"])
    print(f"# wrote {len(sp.values)} bins ({sp.df:.4f} Hz/bin, capture {sp.capture_id}) to {args.output}", file=sys.stderr)


# ------------------------------------------------------------------ main ---
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mm_cli", description="MachineMedic command line tool (USB serial or Bluetooth LE)")
    g = p.add_argument_group("connection (default: the USB board if plugged in, else the first MachineMedic over Bluetooth)")
    g.add_argument("--serial", metavar="PORT", help="serial port, e.g. COM5 or /dev/ttyACM0")
    g.add_argument("--ble", nargs="?", const="", metavar="NAME_OR_ADDRESS", help="use Bluetooth LE (optionally pick a device)")
    g.add_argument("--baud", type=int, default=DEFAULT_BAUD, help="serial baud rate (ignored by USB CDC; 1200 is refused)")
    g.add_argument("--scan-time", type=float, default=5.0, help="seconds to scan for Bluetooth devices")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", help="list serial ports and MachineMedic devices in Bluetooth range")
    sub.add_parser("info", help="print the HELLO (device info) as JSON")
    a = sub.add_parser("live", help="print live values")
    a.add_argument("-n", "--count", type=int, default=10, help="number of lines (0 = until Ctrl+C)")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("measure", help="run one measurement and print it (the diagnosis while Automatic Diagnostic runs)")
    a.add_argument("--timeout", type=float, default=15)
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("get", help="read a setting (or 'all')")
    a.add_argument("key")
    a = sub.add_parser("set", help="write a setting")
    a.add_argument("key")
    a.add_argument("value", nargs="+")
    a.add_argument("--save", action="store_true", help="also write settings to flash now")
    a = sub.add_parser("schema", help="list every setting with type, range and default")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("stream", help="record raw samples to CSV (several sensors: one CSV each)")
    a.add_argument("source", nargs="+", metavar="SOURCE",
                   help="adxl, imu, pdm, xmic or all; several stream at once (firmware 1.3.0) into "
                        "OUTPUT_<sensor>.csv each")
    a.add_argument("-s", "--seconds", type=float, default=10)
    a.add_argument("-o", "--output", default="stream.csv")
    a = sub.add_parser("log", help="download the on-device trend log to CSV")
    a.add_argument("-o", "--output", default="trend.csv")
    a = sub.add_parser("spectrum", help="download one spectrum to CSV")
    a.add_argument("slot", choices=mp.SLOTS)
    a.add_argument("-o", "--output", default="spectrum.csv")
    return p


COMMANDS = {"info": cmd_info, "live": cmd_live, "measure": cmd_measure, "get": cmd_get, "set": cmd_set, "schema": cmd_schema,
            "stream": cmd_stream, "log": cmd_log, "spectrum": cmd_spectrum}


async def amain(args: argparse.Namespace) -> int:
    if args.cmd == "scan":
        await cmd_scan(args)
        return 0
    s = await connect(args)
    try:
        await COMMANDS[args.cmd](s, args)
    finally:
        await s.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(amain(args))
    except CliError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
