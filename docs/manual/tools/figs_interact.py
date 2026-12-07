# SPDX-License-Identifier: MIT
"""Diagrams of Parts III and IV: the desktop application and the protocol between device and dashboard."""
from __future__ import annotations

import math

from figkit import (B1, B2, B3, BLUE, D, G1, G2, G3, INK, INK2, INK3, LW, LW_BOLD, LW_FINE, MONO, R1, R2, RUST, WHITE,
                    figure)


@figure("app-architecture")
def app_architecture() -> D:
    d = D(680, 268)
    d.block(0, 64, 96, 84, "MachineMedic\ndevice", "firmware 1.4.0", fill=G1, weight=700)
    d.rect(132, 0, 548, 226, sw=LW_BOLD)
    d.text(144, 16, "MachineMedic Desktop", size=10.4, weight=700)
    d.text(296, 16, "one window, one event loop", size=8.4, fill=INK2, italic=True)
    d.block(146, 30, 116, 40, "Serial link", "USB; a reader thread", sub_size=7.8)
    d.block(146, 82, 116, 40, "Bluetooth link", "a thread of its own", sub_size=7.8)
    d.block(146, 134, 116, 40, "Simulated link", "the Demo: same frames", dash="3 2.5", sub_size=7.8)
    d.arrow([(96, 92), (120, 92), (120, 50), (146, 50)], head="both", color=BLUE)
    d.arrow([(96, 120), (120, 120), (120, 102), (146, 102)], head="both", color=BLUE)
    d.text(104, 86, "bytes", size=7.6, fill=BLUE, italic=True, anchor="middle")
    d.block(292, 44, 116, 116, "Device object", "opening handshake\ncommand queue\nstate of the device\nframes → signals",
            fill=B1, weight=700, sub_size=8)
    d.line(262, 50, 276, 50)
    d.line(262, 154, 276, 154)
    d.line(276, 50, 276, 154)
    d.arrow([(262, 102), (292, 102)], head="both")
    d.text(277, 96, "frames", size=7.6, fill=INK2, italic=True, anchor="middle")
    d.block(438, 44, 104, 50, "Store", "history of the session,\npreferences", sub_size=7.8)
    d.block(438, 110, 104, 50, "Stream hub", "ring buffers,\ntimed recordings", sub_size=7.8)
    d.arrow([(408, 69), (438, 69)], head="both")
    d.arrow([(408, 135), (438, 135)])
    d.text(423, 129, "raw", size=7.6, fill=INK2, italic=True, anchor="middle")
    d.block(570, 30, 98, 76, "Analysis pages", "Overview, Vibration,\nSix Bands, Acoustic,\nTrends, Machine …",
            sub_size=7.8)
    d.block(570, 116, 98, 44, "Test Bench", "cards you compose", sub_size=7.8)
    d.arrow([(542, 69), (570, 69)], head="both")
    d.arrow([(542, 135), (570, 135)])
    d.rect(146, 186, 522, 30, fill=G1)
    d.text(156, 199, "mmproto.py", size=8.8, family=MONO, weight=700)
    d.text(156, 210.5, "framing, checksum and decoders; shared with the command line tool and tested against the "
           "firmware's own frames", size=7.8, fill=INK2, italic=True)
    d.arrow([(350, 186), (350, 160)], head="both", sw=LW_FINE)
    d.text(0, 246, "Commands to the device are coroutines; the links deliver bytes onto the window's event loop. A "
           "dropped link reconnects by itself.", size=8.4, fill=INK2, italic=True)
    d.text(0, 259, "The Settings page is built from the registry the device sends, so the application need not "
           "know a setting in advance.", size=8.4, fill=INK2, italic=True)
    return d


@figure("protocol-stack")
def protocol_stack() -> D:
    d = D(680, 248)
    lw, h, gap = 208, 34, 12
    left = [("Application", "modes, results, settings registry"), ("Command processor", "one command at a time; publishers"),
            ("Protocol, version 1", "lines in; text or frames out"), ("USB serial  |  Bluetooth LE", "two links, served independently")]
    right = [("Pages and plots", "what you see"), ("Device object", "requests with an id; state"),
             ("Protocol module", "frames to numbers, arrays, documents"), ("Serial port  |  Bluetooth adapter", "of the computer")]
    peers = ["measurements, settings, alarms", "commands, replies, events", "text lines; framed messages", ""]
    d.text(lw / 2, 10, "Device", size=10.4, weight=700, anchor="middle")
    d.text(680 - lw / 2, 10, "Dashboard", size=10.4, weight=700, anchor="middle")
    for i in range(4):
        y = 20 + i * (h + gap)
        d.block(0, y, lw, h, left[i][0], left[i][1], fill=B1 if i == 2 else WHITE, weight=700 if i == 2 else 400,
                sub_size=7.8)
        d.block(680 - lw, y, lw, h, right[i][0], right[i][1], fill=B1 if i == 2 else WHITE,
                weight=700 if i == 2 else 400, sub_size=7.8)
        if i < 3:
            d.arrow([(lw / 2, y + h), (lw / 2, y + h + gap)], head="both")
            d.arrow([(680 - lw / 2, y + h), (680 - lw / 2, y + h + gap)], head="both")
            d.line(lw + 6, y + h / 2, 680 - lw - 6, y + h / 2, dash="4 3", sw=LW_FINE, stroke=INK2)
            d.rect(340 - 82, y + h / 2 - 7, 164, 14, fill=WHITE, stroke=None)
            d.text(340, y + h / 2 + 3, peers[i], size=8.4, anchor="middle", fill=INK2, italic=True)
    yb = 20 + 3 * (h + gap) + h
    d.poly([(lw / 2, yb), (lw / 2, yb + 22), (680 - lw / 2, yb + 22), (680 - lw / 2, yb)], sw=LW_BOLD, stroke=BLUE)
    d.rect(340 - 96, yb + 14, 192, 16, fill=WHITE, stroke=None)
    d.text(340, yb + 26, "the cable, or the 2.4 GHz radio", size=8.6, anchor="middle", fill=BLUE)
    d.text(340, 244, "The dashed lines join layers that understand each other; only the bottom path carries bytes.",
           size=8, anchor="middle", fill=INK2, italic=True)
    return d


@figure("frame-format")
def frame_format() -> D:
    d = D(680, 184)
    cells = [("A5", "start 1", 1, 56, G2), ("5A", "start 2", 1, 56, G2), ("type", "kind of frame", 1, 70, WHITE),
             ("seq", "counter", 1, 62, WHITE), ("len", "payload length", 2, 96, WHITE),
             ("payload", "0 to 4,096 bytes", None, 236, B1), ("crc", "CRC-16", 2, 96, R1)]
    offs = ["0", "1", "2", "3", "4", "6", "6 + *len*"]
    x, xs = 4.0, []
    for (name, sub, size, w, fill), off in zip(cells, offs):
        d.block(x, 30, w, 40, name, sub, fill=fill, size=10.4, sub_size=7.6, family=MONO if name in ("A5", "5A") else
                "'Sitka Small', 'Sitka Text', Sitka, Georgia, serif", weight=700 if size is None else 400)
        d.line(x, 22, x, 30, sw=LW_FINE)
        d.text(x + 2, 20, off, size=7.8, fill=INK2)
        if size:
            d.text(x + w / 2, 82, f"{size} byte" + ("s" if size > 1 else ""), size=7.8, fill=INK2, anchor="middle",
                   italic=True)
        xs.append((x, w))
        x += w
    d.text(4, 9, "offset in bytes", size=7.8, fill=INK2, italic=True)
    # a break in the payload cell: it is longer than drawn
    px = xs[5][0] + xs[5][1] - 26
    d.rect(px, 27, 10, 46, fill=WHITE, stroke=None)
    d.path(f"M{px},27 l5,11 l-5,12 l5,11 l-5,12", sw=LW_FINE)
    d.path(f"M{px + 10},27 l5,11 l-5,12 l5,11 l-5,12", sw=LW_FINE)
    xa, xb = xs[2][0], xs[5][0] + xs[5][1]
    d.poly([(xa, 90), (xa, 97), (xb, 97), (xb, 90)], stroke=RUST)
    d.arrow([((xa + xb) / 2, 97), ((xa + xb) / 2, 110), (xs[6][0] + xs[6][1] / 2, 110), (xs[6][0] + xs[6][1] / 2, 90)],
            color=RUST)
    d.text((xa + xb) / 2 - 6, 108, "covered by the checksum: CRC-16/CCITT-FALSE, polynomial 0x1021, start value "
           "0xFFFF", size=7.8, fill=RUST, anchor="end", italic=True)
    # an example
    d.text(4, 136, "Example: an event frame", size=8.8, weight=700)
    ex = [("A5 5A", "start"), ("17", "EVENT"), ("2C", "frame 44"), ("20 00", "32 bytes"),
          ("7B 22 74 22 3A 22 65 76 65 6E 74 22 … 7D", "{\"t\":\"event\",\"ev\":\"alarm_clear\"}"), ("xx xx", "checksum")]
    x = 4.0
    for hexs, what in ex:
        w = max(len(hexs) * 5.3, len(what) * (5.0 if what.startswith('{') else 4.3)) + 12
        d.text(x + w / 2, 154, hexs, size=8.6, family=MONO, anchor="middle")
        d.line(x + 3, 159, x + w - 3, 159, sw=LW_FINE)
        d.text(x + w / 2, 171, what, size=7.8, anchor="middle", fill=INK2, italic=not what.startswith("{"),
               family=MONO if what.startswith("{") else "'Sitka Small', Sitka, Georgia, serif")
        x += w + 4
    return d


def _lifelines(d: D, names: list[tuple[float, str]], y1: float) -> None:
    for x, name in names:
        d.block(x - 52, 0, 104, 24, name, weight=700, fill=G1)
        d.line(x, 24, x, y1, sw=LW_FINE, dash="5 3", stroke=INK2)


def _msg(d: D, x1: float, x2: float, y: float, label: str, note: str = "", reply: bool = False, mono: bool = False,
         color: str = INK) -> None:
    """A message of a sequence diagram: requests solid, replies dashed; the label above, a remark below."""
    d.arrow([(x1, y), (x2, y)], color=color, dash="5 3" if reply else None)
    left = min(x1, x2)
    d.text(left + 10, y - 4.5, label, size=8.6, family=MONO if mono else "'Sitka Small', Sitka, Georgia, serif")
    if note:
        d.text(left + 10, y + 10.5, note, size=7.8, fill=INK2, italic=True)


@figure("handshake")
def handshake() -> D:
    d = D(680, 426)
    a, b = 110, 470
    _lifelines(d, [(a, "Dashboard"), (b, "Device")], 420)
    rows = [(a, b, "mode bin", "switch this link to binary frames", True),
            (b, a, "HELLO", "firmware, board, sensors, profiles, state of Automatic Diagnostic", False),
            (a, b, "time 1796636880", "set the clock: trend records now carry real dates", True),
            (b, a, "JSON  {\"re\":\"time\",\"ok\":true}", "", True),
            (a, b, "schema", "ask for the settings registry, page by page", True),
            (b, a, "JSON, several pages", "134 settings: key, label, type, range, options, help text", False),
            (a, b, "get all", "ask for the present values", True),
            (b, a, "JSON, several pages", "one value for each key", False),
            (a, b, "sub features spec:adxl_z wave:adxl:z", "subscribe: a lean set on Bluetooth, everything on USB", True),
            (b, a, "JSON  {\"re\":\"sub\",\"subs\":[…]}", "", True)]
    y = 46.0
    for i, (x1, x2, lab, note, mono) in enumerate(rows):
        reply = x1 == b
        if not reply:
            d.rect(b - 4, y - 3, 8, (34 if note else 24) + (34 if rows[i + 1][3] else 24) - 14, fill=B2, sw=LW_FINE)
        _msg(d, x1 if not reply else b - 4, x2 if reply else b - 4, y, lab, note, reply=reply, mono=mono)
        y += 34 if note else 24
    y += 6
    d.rect(a - 10, y - 10, b - a + 20, 46, fill="none", sw=LW_FINE)
    d.poly([(a - 10, y - 10), (a + 26, y - 10), (a + 26, y - 2), (a + 20, y + 3), (a - 10, y + 3)], fill=G1, sw=LW_FINE,
           close=True)
    d.text(a - 6, y - 0.5, "loop", size=7.8, weight=700)
    d.arrow([(b, y + 14), (a, y + 14)], dash="5 3")
    d.text(a + 34, y + 9.5, "LIVE: every second, and after every analysis", size=8.6)
    d.arrow([(b, y + 30), (a, y + 30)], dash="5 3")
    d.text(a + 34, y + 25.5, "EVENT: when a mode, an alarm, a profile or a setting changes", size=8.6)
    d.brace(b + 66, 40, 100, left=False, w=5)
    d.text(b + 78, 62, "A new connection always\nstarts in text mode, so a\nplain terminal works.", size=8, fill=INK2,
           italic=True, lh=1.28)
    d.brace(b + 66, 114, 304, left=False, w=5)
    d.text(b + 78, 200, "Each reply carries the id\nof its command, if the\ncommand had one.", size=8, fill=INK2,
           italic=True, lh=1.28)
    return d


@figure("measure-sequence")
def measure_sequence() -> D:
    d = D(680, 462)
    u, a, b, s = 56, 222, 448, 620
    _lifelines(d, [(u, "You"), (a, "Dashboard"), (b, "Device"), (s, "Sensors")], 456)
    y = 48.0
    _msg(d, u, a, y, "Measure once", "the button, or the key M")
    y += 30
    _msg(d, a, b - 4, y, "#12 measure", mono=True)
    d.rect(b - 4, y - 3, 8, 336, fill=B2, sw=LW_FINE)
    y += 21
    _msg(d, b - 4, a, y, "EVENT  mode: single", reply=True)
    y += 21
    _msg(d, b - 4, a, y, "JSON  {\"re\":\"measure\",\"ok\":true,\"id\":12}", reply=True, mono=True)
    y += 22
    _msg(d, b - 4, a, y, "EVENT  capture_start", reply=True)
    _msg(d, b + 4, s - 4, y, "start together")
    # the capture
    d.rect(s - 4, y - 3, 8, 64, fill=B2, sw=LW_FINE)
    for k in (18, 34, 50):
        d.arrow([(s - 4, y + k), (b + 4, y + k)], dash="5 3", sw=LW_FINE)
    d.text((b + s) / 2 + 2, y + 13.5, "samples", size=7.8, anchor="middle", fill=INK2, italic=True)
    d.vdim(b - 16, y + 2, y + 58, "capture, 2.56 s", right=False, size=8)
    d.text(b - 21, y + 46, "screen redrawn strip by strip", size=7.6, anchor="end", fill=INK2, italic=True)
    d.vdim(b - 16, y + 62, y + 78, "analysis, ≈ 0.1 s", right=False, size=8)
    y += 96
    _msg(d, b - 4, a, y, "LIVE", "the 100-byte summary: velocity, zone, speed, levels", reply=True)
    y += 40
    # optional fragment
    d.rect(a - 12, y - 18, b - a + 24, 38, fill="none", stroke=RUST, sw=LW_FINE)
    d.poly([(a - 12, y - 18), (a + 18, y - 18), (a + 18, y - 11), (a + 13, y - 6), (a - 12, y - 6)], fill=R1,
           stroke=RUST, sw=LW_FINE, close=True)
    d.text(a - 8, y - 9, "opt", size=7.8, weight=700, fill=RUST)
    d.text(a + 24, y - 9, "[Automatic Diagnostic is running]", size=7.8, fill=RUST, italic=True)
    d.arrow([(b - 4, y + 10), (a, y + 10)], dash="5 3", color=RUST)
    d.text(a + 10, y + 6, "DIAG: findings, health, anomaly", size=8.6, fill=RUST)
    y += 42
    _msg(d, b - 4, a, y, "WAVEFORM", "the subscribed signals, in chunks", reply=True)
    y += 31
    _msg(d, b - 4, a, y, "FEATURES, one for each sensor", "every number: axes, peaks, orders, bands, envelope",
         reply=True)
    y += 31
    _msg(d, b - 4, a, y, "SPECTRUM", "the subscribed spectra, in chunks", reply=True)
    y += 31
    _msg(d, b - 4, a, y, "EVENT  capture_done", reply=True)
    y += 30
    _msg(d, a, u, y, "pages redraw", "gauge, bands, peak table, plots", reply=True)
    d.text(b + 14, y - 2, "The device's own screen shows the same\nresults at the same moment.", size=8, fill=INK2,
           italic=True, lh=1.28)
    return d


@figure("settings-sync")
def settings_sync() -> D:
    d = D(680, 232)
    d.block(232, 78, 216, 70, "Settings registry", "in the firmware: one row for each setting\nkey · label · type · range · "
            "default · help", fill=B1, weight=700, size=11, sub_size=8.2, sw=LW_BOLD)
    d.block(0, 0, 176, 46, "Device menus", "labels, limits and options\ncome from the registry", sub_size=7.8)
    d.block(504, 0, 176, 46, "Dashboard", "Settings page and Measurement\nsetup, built from *schema*", sub_size=7.8)
    d.block(504, 180, 176, 46, "Console, command line", "*get adxl.odr*,  *set m.rpm 2950*", sub_size=7.8)
    d.block(0, 180, 176, 46, "Flash memory", "written 3 s after the last change,\nnever during a capture", fill=G1,
            sub_size=7.8)
    d.arrow([(176, 23), (290, 23), (290, 78)], head="both")
    d.text(233, 18, "the knob", size=8.2, anchor="middle", fill=INK2, italic=True)
    d.arrow([(504, 23), (390, 23), (390, 78)], head="both")
    d.text(447, 18, "*set*, *get*, *schema*", size=8.2, anchor="middle", fill=INK2)
    d.arrow([(504, 203), (390, 203), (390, 148)], head="both")
    d.text(447, 215, "*set*, *get*", size=8.2, anchor="middle", fill=INK2)
    d.arrow([(290, 148), (290, 203), (176, 203)])
    d.text(233, 215, "save", size=8.2, anchor="middle", fill=INK2, italic=True)
    d.arrow([(448, 113), (592, 113), (592, 46)], color=RUST, dash="4 2.5")
    d.text(598, 100, "EVENT *settings*", size=8.6, fill=RUST, weight=700)
    d.text(598, 112, "tells the other link\nwhich keys changed", size=7.8, fill=RUST, italic=True, lh=1.25)
    d.text(340, 162, "every change is checked here", size=8,
           anchor="middle", fill=INK2, italic=True)
    d.text(0, 98, "A change takes effect at the next\ncapture. A few settings need a\nrestart, and say so.", size=8,
           fill=INK2, italic=True, lh=1.28)
    return d


@figure("stream-budget")
def stream_budget() -> D:
    d = D(680, 214)
    x0, x1 = 138, 470
    lo, hi = 1.0, 100.0
    X = lambda v: x0 + (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo)) * (x1 - x0)   # noqa: E731
    rows = [("ADXL345", "800 Hz, three axes", 4.8, "800 Hz", "800 Hz"),
            ("Onboard IMU", "about 800 Hz, three axes", 4.8, "800 Hz", "800 Hz"),
            ("Onboard microphone", "16 kHz", 32.0, "16 kHz", "2,667 Hz  (1/6)"),
            ("External microphone", "32 kHz", 64.0, "32 kHz", "2,909 Hz  (1/11)")]
    usb_only = d.hatch(45, 4, BLUE, 0.6)
    d.text(x1 + 22, 12, "arrives on USB at", size=8.2, fill=INK2, italic=True)
    d.text(x1 + 118, 12, "on Bluetooth at", size=8.2, fill=INK2, italic=True)
    d.line(x1 + 16, 17, 680, 17, sw=LW_FINE)
    for i, (name, sub, rate, usb, ble) in enumerate(rows):
        y = 30 + i * 34
        d.text(x0 - 10, y + 8, name, size=9.2, anchor="end")
        d.text(x0 - 10, y + 19, sub, size=7.8, fill=INK2, anchor="end", italic=True)
        d.rect(x0, y, X(rate) - x0, 18, fill=usb_only, sw=LW)
        d.rect(x0, y, X(min(rate, 6.0)) - x0, 18, fill=B3, sw=LW)
        d.text(x1 + 22, y + 12.5, usb, size=9)
        d.text(x1 + 118, y + 12.5, ble, size=9)
    ya = 30 + 4 * 34 + 2
    d.line(x0, 24, x0, ya, sw=LW)
    d.axis(x0, ya, x1 + 10, ticks=[(X(v), str(v)) for v in (1, 2, 5, 10, 20, 50, 100)], size=8)
    d.text((x0 + x1) / 2, ya + 26, "raw data rate, kB/s (logarithmic)", size=8.4, anchor="middle", italic=True)
    xb = X(6.0)
    d.line(xb, 20, xb, ya, stroke=RUST, sw=1.2, dash="5 2.5")
    d.text(xb + 4, 26, "Bluetooth: about 6 kB/s", size=8.2, fill=RUST, italic=True)
    # key
    d.rect(0, 196, 14, 10, fill=B3, sw=LW)
    d.text(19, 204.5, "carried by Bluetooth", size=8.2)
    d.rect(130, 196, 14, 10, fill=usb_only, sw=LW)
    d.text(149, 204.5, "carried by USB only", size=8.2)
    d.text(680, 204.5, "Sensors that stream together share the 6 kB/s.", size=8.2, anchor="end", fill=INK2,
           italic=True)
    return d
