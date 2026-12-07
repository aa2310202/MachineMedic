# SPDX-License-Identifier: MIT
"""Diagrams of Chapters 3 to 12: the signal chain, the firmware, the controls, the menus, the methods."""
from __future__ import annotations

import math

from figkit import (B1, B2, B3, BLUE, D, G1, G2, G3, INK, INK2, INK3, LW, LW_BOLD, LW_FINE, MONO, R1, R2, RUST,
                    S_ALARM, S_INFO, S_WARN, S_WATCH, WHITE, Z_A, Z_B, Z_C, Z_D, figure)


# --------------------------------------------------------------------------- Chapter 3
@figure("signal-chain")
def signal_chain() -> D:
    d = D(680, 334)
    d.part(0, 10, "a", "Vibration channel: once for each axis of an accelerometer; speed search and envelope on the main axis")
    yc = 78
    d.block(0, yc - 15, 78, 30, "Accelerometer", fill=G1, size=9.6)
    d.arrow([(78, yc), (110, yc)], label="*x*[*n*]", ldy=-5)
    d.text(94, yc + 11, "counts", size=7.6, anchor="middle", fill=INK2)
    d.block(110, yc - 15, 76, 30, "Calibration", "(*x* − *o*) · *k*")
    d.arrow([(186, yc), (237, yc)], label="*a*[*n*]", lpos=0.46, ldy=-5)
    d.text(224, yc + 11, "g", size=7.6, anchor="middle", fill=INK2)
    d.dot(208, yc)
    d.glyph(190, 42, 36, 18, "wave", color=BLUE)
    # window and multiplier
    d.mult(244, yc)
    d.glyph(230, 99, 28, 14, "window", color=BLUE)
    d.arrow([(244, 98), (244, yc + 7)])
    d.text(262, 110, "*w*[*n*], Hann", size=8.2, fill=INK2)
    d.arrow([(251, yc), (276, yc)])
    d.block(276, yc - 15, 54, 30, "FFT", "*N* = 2048")
    d.arrow([(330, yc), (388, yc)], label="*A*_{k}", lpos=0.42, ldy=-5)
    d.text(356, yc + 11, "g rms", size=7.6, anchor="middle", fill=INK2)
    d.glyph(334, 42, 42, 18, "spectrum", color=BLUE)
    d.dot(382, yc)
    d.block(388, yc - 15, 74, 30, "1 / (2π*f*_{k})", "integration")
    d.arrow([(462, yc), (514, yc)], label="*V*_{k}", lpos=0.42, ldy=-5)
    d.text(486, yc + 11, "mm/s rms", size=7.6, anchor="middle", fill=INK2)
    d.glyph(466, 42, 42, 18, "vspectrum", color=BLUE)
    # what is read from the two spectra
    d.arrow([(382, yc), (382, 32), (526, 32)])
    d.text(530, 35, "spectrum display, HF-band RMS", size=8.8)
    d.line(514, 54, 514, 102)
    for y, t in ((54, "overall velocity → ISO zone"), (70, "running speed 1X → orders"),
                 (86, "peak list: Hz, order, mm/s"), (102, "six bands")):
        d.arrow([(514, y), (526, y)])
        d.text(530, y + 3, t, size=8.8)
    # time statistics and envelope
    d.line(208, yc, 208, 180)
    d.arrow([(208, 132), (246, 132)])
    d.block(246, 118, 84, 28, "Statistics")
    d.arrow([(330, 132), (354, 132)])
    d.text(358, 135, "RMS, peak, crest factor, kurtosis", size=8.8)
    d.arrow([(208, 180), (246, 180)])
    d.block(246, 166, 84, 28, "Band-pass", "150 to 360 Hz")
    d.arrow([(330, 180), (352, 180)])
    d.block(352, 166, 84, 28, "Envelope", "analytic signal")
    d.arrow([(436, 180), (458, 180)])
    d.block(458, 166, 44, 28, "FFT")
    d.arrow([(502, 180), (526, 180)])
    d.text(530, 178, "bearing lines: BPFO, BPFI,\n2 × BSF, FTF", size=8.8, lh=1.25)
    d.glyph(254, 199, 68, 16, "bandpass", color=BLUE)
    d.glyph(360, 199, 68, 16, "envelope", color=BLUE)
    d.glyph(460, 199, 40, 16, "espectrum", color=BLUE)

    d.part(0, 244, "b", "Sound channel: once for each microphone")
    y2 = 290
    d.block(0, y2 - 15, 78, 30, "Microphone", fill=G1)
    d.arrow([(78, y2), (116, y2)], label="*p*[*n*]", ldy=-5)
    d.text(97, y2 + 11, "Pa", size=7.6, anchor="middle", fill=INK2)
    d.block(116, y2 - 20, 112, 40, "Averaged FFT", "4096-point segments,\n50 % overlap")
    d.arrow([(228, y2), (278, y2)], label="*P*_{k}", lpos=0.45, ldy=-5)
    d.text(252, y2 + 11, "Pa rms", size=7.6, anchor="middle", fill=INK2)
    d.glyph(232, y2 - 38, 40, 16, "sound", color=RUST)
    d.line(278, y2 - 30, 278, y2 + 30)
    rows = [("A-weighting", "sound level in dB(A), with dB SPL"), ("Octave filters", "nine band levels, 63 Hz to 16 kHz"),
            ("Envelope, 2 to 8 kHz", "bearing lines, as in (a)"), ("Spectral shape", "hum, tonality, squeal, cavitation index")]
    for i, (name, out) in enumerate(rows):
        y = y2 - 30 + i * 20
        d.arrow([(278, y), (294, y)])
        d.block(294, y - 8.5, 104, 17, name, size=8.8)
        d.arrow([(398, y), (414, y)])
        d.text(418, y + 3, out, size=8.8)
    return d


@figure("capture-cycle")
def capture_cycle() -> D:
    d = D(680, 236)
    x0, sc = 126, 158.0                          # t = 0 and units per second
    X = lambda t: x0 + t * sc                    # noqa: E731
    te = 2.56
    lanes = [("ADXL345", te, "*N* = 2048 at 800 Hz", 46), ("Onboard IMU", 1.28, "1024 at ≈ 800 Hz", 74),
             ("External microphone", 0.256, "8192 at 32 kHz: 0.26 s", 102),
             ("Onboard microphone", 0.256, "4096 at 16 kHz: 0.26 s", 130)]
    tn = te + 0.1 + 0.18                         # start of the next capture
    for name, dur, note, y in lanes:
        d.line(x0, y + 7, 664, y + 7, stroke=G3, sw=LW_FINE)
        d.text(x0 - 10, y + 3.4, name, size=9.2, anchor="end")
        d.rect(X(0), y - 7, dur * sc, 14, fill=B2)
        if dur > 1:
            d.text(X(dur / 2), y + 3.2, note, size=8.4, anchor="middle")
        else:
            d.text(X(dur) + 6, y + 3.2, note, size=8.4, fill=INK2)
        d.rect(X(tn), y - 7, min(dur * sc, 664 - X(tn)), 14, fill=B1, dash="3 2", sw=LW_FINE)
    d.dim(X(0), X(te), 24, "record time *N* / *f*_{s} = 2.56 s", ext=-12)
    d.line(X(0), 14, X(0), 196, dash="2 2.5", sw=LW_FINE)
    d.line(X(te), 14, X(te), 196, dash="2 2.5", sw=LW_FINE)
    d.text(X(0) + 4, 13, "all sensors start together", size=8, fill=INK2, italic=True)
    # analysis, results, gap
    ya = 160
    d.text(x0 - 10, ya + 3.4, "Analysis", size=9.2, anchor="end")
    d.line(x0, ya + 7, 664, ya + 7, stroke=G3, sw=LW_FINE)
    d.rect(X(te), ya - 7, 0.1 * sc, 14, fill=INK)
    d.arrow([(X(te + 0.1), ya), (X(te + 0.1) + 22, ya)])
    d.text(X(te + 0.1) + 26, ya + 3.2, "results", size=8.6, italic=True)
    d.text(X(te) - 5, ya + 3.2, "≈ 0.1 s", size=8.4, anchor="end", fill=INK2)
    d.line(X(te + 0.1), 24, X(tn), 24, sw=LW_FINE)
    d.line(X(te + 0.1), 20, X(te + 0.1), 28, sw=LW_FINE)
    d.line(X(tn), 20, X(tn), 28, sw=LW_FINE)
    d.text((X(te + 0.1) + X(tn)) / 2, 17, "gap", size=8.2, anchor="middle")
    # the display, redrawn row by row during the capture
    yd = 188
    d.text(x0 - 10, yd + 3.4, "Display", size=9.2, anchor="end")
    t = 0.0
    while t < te:
        d.line(X(t), yd - 5, X(t), yd + 5, sw=LW_FINE, stroke=INK2)
        t += 0.033
    d.text(X(1.28), yd + 17, "one strip of eight pixel rows per pass of the main loop", size=8, anchor="middle", fill=INK2,
           italic=True)
    d.axis(x0, 210, 668, ticks=[(X(s), str(s)) for s in range(4)], label="")
    d.text(672, 226, "*t*, s", size=8.6, anchor="end")
    d.text(X(tn) + 4, 36, "next capture", size=8, fill=INK2, italic=True)
    return d


@figure("firmware-layers")
def firmware_layers() -> D:
    d = D(680, 276)
    W = 548
    third = (W - 24) / 3
    for i, (t, s) in enumerate([("User interface", "screens, menus, editors, wizards"),
                                ("Communication", "protocol, USB and Bluetooth links"),
                                ("Storage", "settings, baselines, trend log")]):
        d.block(i * (third + 12), 0, third, 38, t, s, weight=700)
    d.block(0, 54, W, 38, "Application", "modes · analysis pipeline · alarms · logging · calibration · self-test · sleep",
            fill=B1, weight=700)
    half = (W - 12) / 2
    d.block(0, 108, half, 44, "Analysis", "features, running speed, ISO zones, bearings,\nsix bands, diagnosis, "
            "baseline, bump test", weight=700)
    d.block(half + 12, 108, half, 44, "Signal processing", "FFT, windows, statistics, filters,\nspectrum tools, "
            "envelope", weight=700)
    d.block(0, 168, W, 36, "Acquisition", "synchronised captures, triggered capture, raw streaming, capture buffers",
            weight=700)
    d.block(0, 220, W, 36, "Drivers", "ADXL345, onboard IMU, microphones, environment, encoder, display, LED, power",
            weight=700)
    d.rect(0, 262, W, 12, fill=d.hatch(45, 4), sw=LW)
    d.rect(W / 2 - 34, 263, 68, 10, fill=WHITE, stroke=None)
    d.text(W / 2, 271.5, "hardware", size=8.6, anchor="middle", italic=True)
    for x in (third / 2, third * 1.5 + 12, third * 2.5 + 24):
        d.arrow([(x, 54), (x, 38)], head="both")
    for x in (half / 2, half * 1.5 + 12):
        d.arrow([(x, 108), (x, 92)], head="both")
    d.arrow([(W / 2, 168), (W / 2, 152)], head="both")
    d.line(W / 2, 152, W / 2, 108, sw=LW)
    d.arrow([(W / 2, 108), (W / 2, 92)])
    d.arrow([(W / 2, 220), (W / 2, 204)], head="both")
    d.arrow([(W / 2, 262), (W / 2, 256)], head="both")
    # remarks
    d.brace(W + 8, 108, 152, left=False)
    d.text(W + 22, 124, "no hardware code:\ncompiled and tested\non a PC", size=8.4, fill=INK2, italic=True)
    d.brace(W + 8, 168, 256, left=False)
    d.text(W + 22, 204, "strict timing: visited\nevery few milliseconds\nduring a capture", size=8.4, fill=INK2,
           italic=True)
    d.brace(W + 8, 0, 92, left=False)
    d.text(W + 22, 40, "one loop,\nno threads of\nits own", size=8.4, fill=INK2, italic=True)
    return d


@figure("modes")
def modes() -> D:
    d = D(680, 292)
    # initial state and Idle
    d.dot(16, 62, 4)
    d.arrow([(20, 62), (56, 62)])
    d.text(38, 55, "power-up", size=7.8, anchor="middle", fill=INK2, italic=True)
    d.state(56, 40, 130, 44, "Idle", "results stay on screen", weight=700)
    # Recording, a composite state
    d.state(268, 10, 404, 124, sw=LW_BOLD)
    d.text(282, 27, "Recording", size=10.6, weight=700)
    d.line(268, 34, 672, 34)
    inner = [(284, "capture", WHITE, INK, None), (382, "analyse", WHITE, INK, None),
             (480, "diagnose", R1, RUST, "3 2"), (578, "publish", WHITE, INK, None)]
    for x, name, fill, col, dash in inner:
        d.state(x, 62, 78, 28, name, fill=fill, stroke=col, dash=dash, r=7, size=9.6)
    for x in (362, 460, 558):
        d.arrow([(x, 76), (x + 20, 76)])
    d.text(519, 54, "only with Automatic Diagnostic", size=7.6, anchor="middle", fill=RUST, italic=True)
    d.arrow([(617, 90), (617, 116), (323, 116), (323, 90)])
    d.text(470, 111, "next capture, after the capture gap", size=8, anchor="middle", fill=INK2, italic=True)
    d.arrow([(186, 52), (268, 52)], label="start recording", ldy=-5, litalic=True)
    d.arrow([(268, 72), (186, 72)], label="stop recording", ldy=12, litalic=True)
    # deep sleep
    d.state(40, 150, 100, 38, "Deep sleep", "processor stopped", weight=700)
    d.arrow([(70, 84), (70, 150)])
    d.text(64, 106, "auto sleep,\nSleep now,\nlow battery", size=7.8, anchor="end", fill=INK2, italic=True, lh=1.22)
    d.arrow([(120, 150), (120, 84)])
    d.text(125, 128, "knob press:\nrestart", size=7.8, fill=INK2, italic=True, lh=1.22)
    # tasks, a second composite state
    d.state(268, 172, 404, 110, sw=LW)
    d.text(282, 189, "Task", size=10.6, weight=700)
    d.text(312, 189, "runs once, then returns to the mode it was started from", size=8.2, fill=INK2, italic=True)
    d.line(268, 196, 672, 196)
    tasks = ["Measure once", "Raw stream", "Bump test", "Learn baseline", "Calibration", "Self-test"]
    for i, t in enumerate(tasks):
        d.state(282 + (i % 3) * 130, 208 + (i // 3) * 36, 116, 26, t, r=7, size=9.4)
    d.arrow([(440, 134), (440, 172)])
    d.text(434, 156, "start: recording pauses", size=7.8, anchor="end", fill=INK2, italic=True)
    d.arrow([(500, 172), (500, 134)])
    d.text(506, 156, "end: recording resumes", size=7.8, fill=INK2, italic=True)
    d.arrow([(176, 84), (176, 214), (268, 214)])
    d.text(222, 209, "start", size=7.8, anchor="middle", fill=INK2, italic=True)
    d.arrow([(268, 244), (160, 244), (160, 84)])
    d.text(214, 256, "done or cancelled", size=7.8, anchor="middle", fill=INK2, italic=True)
    return d


# --------------------------------------------------------------------------- Chapter 5
def _knob(d: D, cx: float, cy: float, r: float = 22) -> None:
    """The knob seen from above: knurled rim, cap and pointer."""
    d.circle(cx, cy, r + 5, fill=G1)
    for i in range(24):
        a = i * math.pi / 12
        d.line(cx + (r + 1.2) * math.cos(a), cy + (r + 1.2) * math.sin(a), cx + (r + 5) * math.cos(a),
               cy + (r + 5) * math.sin(a), sw=LW_FINE)
    d.circle(cx, cy, r)
    d.line(cx, cy - r + 3, cx, cy - r + 11, sw=1.8, cap="round")


def _trace(d: D, x: float, y: float, w: float, pulses: list[tuple[float, float]], h: float = 11, color=INK) -> None:
    """A logic trace: low, with a high level during each pulse (times as fractions of w)."""
    pts = [(x, y)]
    for a, b in pulses:
        pts += [(x + a * w, y), (x + a * w, y - h), (x + b * w, y - h), (x + b * w, y)]
    pts.append((x + w, y))
    d.poly(pts, stroke=color, sw=1.1)


@figure("gestures")
def gestures() -> D:
    d = D(680, 214)
    cells = [("Rotate", "one detent is one step", "next or previous screen;\nmove the selection; change a value"),
             ("Click", "press and release", "select, open, confirm; on a live\nscreen, the screen's own action"),
             ("Double-click", "two clicks within 0.3 s", "idle: measure once\nrecording: hold or release"),
             ("Long press", "hold for 0.6 s or longer", "live screen: open the main menu\nmenu: back · editor, wizard: cancel")]
    cw = 170
    for i, (name, how, what) in enumerate(cells):
        x = i * cw
        cx = x + cw / 2
        if i:
            d.line(x, 4, x, 208, stroke=G3, sw=LW_FINE)
        d.part(x + 8, 12, "abcd"[i])
        _knob(d, cx, 48)
        if i == 0:
            for s in (-1, 1):
                d.curve((cx + s * 34, 66), (cx + s * 46, 48), (cx + s * 42, 26), (cx + s * 28, 16), color=BLUE,
                        sw=1.2)
            # the two phases of the encoder over one detent
            for k, (lab, sh) in enumerate((("A", 0.0), ("B", 0.125))):
                yy = 104 + k * 16
                d.text(x + 26, yy - 2, lab, size=8, anchor="end", italic=True)
                _trace(d, x + 32, yy, 112, [(0.12 + sh, 0.37 + sh), (0.62 + sh, 0.87 + sh)], h=9)
            d.dim(x + 32 + 0.12 * 112, x + 32 + 0.62 * 112, 128, "one detent", above=False, size=7.8)
        else:
            d.arrow([(cx + 44, 20), (cx + 44, 46)], color=BLUE, sw=1.2)
            if i == 2:
                d.arrow([(cx + 54, 20), (cx + 54, 46)], color=BLUE, sw=1.2)
            d.text(cx + (49 if i == 2 else 44), 58, "press", size=7.8, anchor="middle", fill=BLUE, italic=True)
            tx, tw = x + 28, 114
            pulses = {1: [(0.1, 0.25)], 2: [(0.1, 0.22), (0.34, 0.46)], 3: [(0.1, 0.82)]}[i]
            d.text(tx - 4, 112, "button", size=7.6, anchor="end", fill=INK2, italic=True, rotate=None)
            _trace(d, tx, 116, tw, pulses, h=12)
            d.axis(tx, 122, tx + tw + 8, ticks=[(tx, "0"), (tx + tw, "1 s")], size=7.4, tick=2.5)
            if i == 2:
                d.dim(tx + 0.1 * tw, tx + 0.46 * tw, 98, "< 0.3 s", size=7.6)
            if i == 3:
                d.dim(tx + 0.1 * tw, tx + 0.82 * tw, 98, "≥ 0.6 s", size=7.6)
        d.text(cx, 158, name, size=11, weight=700, anchor="middle")
        d.text(cx, 171, how, size=8.4, fill=INK2, anchor="middle", italic=True)
        d.text(cx, 188, what, size=8.4, anchor="middle", lh=1.3)
    return d


LIVE_SCREENS = ["Dashboard", "Overview", "Waveform", "Spectrum", "Peaks", "Envelope", "Orders", "Bands", "Axes",
                "ISO 10816", "Diagnosis", "Acoustic", "Mic spectrum", "Waterfall", "Trend", "Environment", "Level",
                "System"]


@figure("navigation")
def navigation() -> D:
    d = D(680, 340)
    d.part(0, 10, "a", "The ring of live screens")
    cx, cy, R = 192, 176, 102
    d.circle(cx, cy, R, fill="none", sw=LW)
    for i, name in enumerate(LIVE_SCREENS):
        a = math.radians(-90 + i * 20)
        x, y = cx + R * math.cos(a), cy + R * math.sin(a)
        if i == 0:
            d.circle(x, y, 8.6, fill=BLUE, stroke=BLUE)
            d.ctext(x, y, "1", size=8.6, weight=700, fill=WHITE)
        else:
            diag = name == "Diagnosis"
            d.circle(x, y, 8.6, fill=R1 if diag else WHITE, stroke=RUST if diag else INK, dash="2.5 2" if diag else None)
            d.ctext(x, y, str(i + 1), size=8.6, fill=RUST if diag else INK)
        lx, ly = cx + (R + 14) * math.cos(a), cy + (R + 14) * math.sin(a)
        c = math.cos(a)
        anchor = "start" if c > 0.25 else ("end" if c < -0.25 else "middle")
        dy = 3.2 + (5 if math.sin(a) > 0.9 else (-3 if math.sin(a) < -0.9 else 0))
        d.text(lx, ly + dy, name + (" *" if name == "Diagnosis" else ""), size=9.2, anchor=anchor,
               weight=700 if i == 0 else 400, fill=RUST if name == "Diagnosis" else INK)
    _knob(d, cx, cy - 8, 20)
    for s in (-1, 1):
        d.curve((cx + s * 30, cy + 12), (cx + s * 44, cy - 6), (cx + s * 40, cy - 30), (cx + s * 24, cy - 40),
                color=BLUE, sw=1.2)
    d.text(cx, cy + 36, "one detent,\none screen", size=8.4, anchor="middle", fill=INK2, italic=True, lh=1.25)
    d.text(0, 318, "* in the ring only while Automatic Diagnostic runs", size=8, fill=RUST, italic=True)

    d.part(404, 10, "b", "Leaving the ring: the menus")
    bx, bw, bh = 452, 148, 36
    ys = [28, 104, 180, 256]
    boxes = [("Live screen", "any of the eighteen"), ("Main menu", "fifteen entries"),
             ("Submenu", "settings, actions, Advanced"), ("Editor, page or wizard", "number · option · text · task")]
    for (t, s), y in zip(boxes, ys):
        d.block(bx, y, bw, bh, t, s, weight=700, fill=G1 if y == ys[0] else WHITE)
    fwd = ["long press", "click", "click"]
    back = ["long press", "long press", "click or\nlong press"]
    for i in range(3):
        y1, y2 = ys[i] + bh, ys[i + 1]
        d.arrow([(bx + bw - 36, y1), (bx + bw - 36, y2)], color=BLUE, sw=1.2)
        d.text(bx + bw - 30, (y1 + y2) / 2 + 3, fwd[i], size=8.4, fill=BLUE, italic=True)
        d.arrow([(bx + 36, y2), (bx + 36, y1)])
        d.text(bx + 30, (y1 + y2) / 2 + (3 if "\n" not in back[i] else -2), back[i], size=8.4, fill=INK2,
               italic=True, anchor="end", lh=1.2)
    d.text(bx + bw + 8, ys[0] + 10, "click: the\nscreen's own\naction", size=8, fill=INK2, italic=True, lh=1.25)
    d.text(404, 318, "Click on the Dashboard opens the Record page.", size=8, fill=INK2, italic=True)
    d.text(404, 330, "Main menu ▸ Live views jumps to any screen.", size=8, fill=INK2, italic=True)
    return d


MENU = [("Record", "start and stop recording · the four sensors · measure once · capture gap · auto record"),
        ("Live views", "jump to any of the eighteen live screens"),
        ("Automatic Diagnostic", "status · setup · start and stop · results · baseline · alarms · start at boot"),
        ("Machine", "profile 1 to 4 · name · type · ISO class · speed · bearing · thresholds"),
        ("Sensors", "ADXL345 · onboard IMU · external microphone · onboard microphone · environment"),
        ("Analysis", "window · averages · velocity, HF and envelope bands · six bands"),
        ("Tools", "bump test · baseline · self-test · level · raw stream · hold"),
        ("Calibration", "accelerometer · IMU · microphones · battery · view and reset"),
        ("Data log", "trend log on or off · interval · log on alarm · view · clear"),
        ("Display", "driver · brightness · rotate · dim and off timers · home screen · live views"),
        ("Units", "velocity · acceleration · frequency · temperature"),
        ("Input", "reverse · steps per detent · acceleration · long-press time · encoder test"),
        ("Connectivity", "Bluetooth on or off · name · live rate · status"),
        ("Power", "auto sleep · LEDs · battery cut-off · charge pins · battery info · sleep now"),
        ("System", "about · storage · save now · defaults · factory reset · reboot · bootloader")]
MENU_GROUPS = [(0, 2, "what you do"), (3, 5, "what is measured"), (6, 8, "tools and records"), (9, 14, "the device itself")]


@figure("menu-tree")
def menu_tree() -> D:
    row, top = 18.6, 34
    d = D(680, top + len(MENU) * row + 2)
    d.block(0, 0, 92, 24, "Main menu", weight=700, fill=G1)
    d.text(98, 15, "opens with a long press on any live screen", size=8.4, fill=INK2, italic=True)
    d.line(16, 24, 16, top + (len(MENU) - 0.5) * row)
    for i, (name, what) in enumerate(MENU):
        y = top + (i + 0.5) * row
        d.line(16, y, 34, y)
        d.dot(34, y, 1.6)
        d.text(40, y + 3.2, name, size=9.6, weight=700)
        d.text(158, y + 3.2, what, size=8.6, fill=INK2)
    for a, b, label in MENU_GROUPS:
        y1, y2 = top + a * row + 3, top + (b + 1) * row - 3
        d.brace(586, y1, y2, left=False, w=5)
        d.text(598, (y1 + y2) / 2 + 3, label, size=8.6, italic=True)
    return d


# --------------------------------------------------------------------------- Chapter 9
@figure("analysis-flow")
def analysis_flow() -> D:
    d = D(680, 176)
    steps = [("How bad?", "overall velocity\nagainst the ISO zone", "Dashboard, Overview,\nISO 10816"),
             ("Where is the energy?", "six bands of the\nrunning speed", "Bands"),
             ("Which line?", "frequency, order and\namplitude of each peak", "Peaks, Spectrum cursor,\nAxes"),
             ("Impacts?", "crest factor, kurtosis,\nrepetition rate", "Dashboard, Envelope"),
             ("Is it changing?", "same point, same\nspeed, over time", "Trend, Data log,\nTrends page")]
    cw = 136
    for i, (q, look, where) in enumerate(steps):
        cx = cw / 2 + i * cw
        if i < 4:
            d.arrow([(cx + 11, 16), (cx + cw - 11, 16)], sw=LW)
        d.circle(cx, 16, 10, fill=BLUE, stroke=BLUE)
        d.ctext(cx, 16, str(i + 1), size=10.4, weight=700, fill=WHITE)
        d.text(cx, 46, q, size=10.6, weight=700, anchor="middle")
        d.line(cx - 54, 55, cx + 54, 55, sw=LW_FINE)
        d.text(cx, 70, "look at", size=7.8, anchor="middle", fill=INK2, italic=True)
        d.text(cx, 84, look, size=9, anchor="middle", lh=1.3)
        d.text(cx, 122, "on the screens", size=7.8, anchor="middle", fill=INK2, italic=True)
        d.text(cx, 136, where, size=9, anchor="middle", lh=1.3)
    return d


@figure("bearing-geometry")
def bearing_geometry() -> D:
    d = D(680, 262)
    cx, cy = 122, 124
    ro, rp, ri, rb = 104, 78, 52, 17.5
    d.circle(cx, cy, ro, fill=G2, sw=LW_BOLD)
    d.circle(cx, cy, rp + rb + 2.5, fill=WHITE)
    d.circle(cx, cy, rp - rb - 2.5, fill=G2)
    d.circle(cx, cy, ri - 12, fill=WHITE, sw=LW_BOLD)
    n = 9
    for i in range(n):
        a = -math.pi / 2 + i * 2 * math.pi / n
        d.circle(cx + rp * math.cos(a), cy + rp * math.sin(a), rb, fill=G1)
    d.circle(cx, cy, rp, fill="none", stroke=BLUE, sw=LW_FINE, dash="7 2 1.5 2")
    d.line(cx - ro - 8, cy, cx + ro + 8, cy, sw=LW_FINE, dash="9 2 1.5 2", stroke=INK2)
    d.line(cx, cy - ro - 8, cx, cy + ro + 8, sw=LW_FINE, dash="9 2 1.5 2", stroke=INK2)
    # dimensions
    d.arrow([(cx - rb, cy - rp), (cx + rb, cy - rp)], head="both", color=RUST, sw=LW)
    d.text(cx + rb + 5, cy - rp - 4, "*d*", size=11, fill=RUST)
    d.arrow([(cx - rp, cy + 22), (cx + rp, cy + 22)], head="both", color=BLUE, sw=LW)
    d.line(cx - rp, cy, cx - rp, cy + 26, sw=LW_FINE, stroke=BLUE)
    d.line(cx + rp, cy, cx + rp, cy + 26, sw=LW_FINE, stroke=BLUE)
    d.rect(cx - 9, cy + 15, 18, 13, fill=WHITE, stroke=None)
    d.text(cx, cy + 26, "*D*", size=11, fill=BLUE, anchor="middle")
    d.leader(cx - 80, cy - 62, cx - 104, cy - 112, "outer race", anchor="start", elbow=False)
    d.leader(cx - 38, cy + 38, cx - 108, cy + 116, "inner race", anchor="start", elbow=False)
    d.leader(cx + rp * math.cos(math.radians(-50)) + 10, cy + rp * math.sin(math.radians(-50)) - 12, cx + 82, cy - 112,
             "*n* = 9 balls", anchor="start", elbow=False)
    d.text(cx, cy - 6, "shaft", size=8.4, fill=INK2, anchor="middle", italic=True)
    # the four frequencies
    x0 = 268

    def frac(x, y, num, den, w=13.0):
        d.text(x + w / 2, y - 3.2, num, size=9.6, anchor="middle")
        d.line(x, y, x + w, y, sw=0.6)
        d.text(x + w / 2, y + 9.2, den, size=9.6, anchor="middle")

    d.text(x0 + 252, 26, "as an order", size=8, fill=INK2, italic=True, anchor="middle")
    d.text(x0 + 252, 36, "(6205)", size=8, fill=INK2, italic=True, anchor="middle")
    d.text(x0 + 342, 26, "at 1,482 RPM", size=8, fill=INK2, italic=True, anchor="middle")
    d.line(x0, 42, x0 + 412, 42, sw=1.1)
    rows = [("BPFO", "ball pass, outer race", "n", "2", "−", False, "3.585X", "88.5 Hz"),
            ("BPFI", "ball pass, inner race", "n", "2", "+", False, "5.415X", "134 Hz"),
            ("BSF", "ball spin", "D", "2d", "−", True, "2.357X", "58.2 Hz"),
            ("FTF", "cage (fundamental train)", "1", "2", "−", False, "0.398X", "9.8 Hz")]
    for i, (k, name, num, den, sign, sq, order, hz) in enumerate(rows):
        y = 68 + i * 44
        d.text(x0, y - 3, k, size=11, weight=700)
        d.text(x0, y + 10, name, size=8.2, fill=INK2, italic=True)
        fx = x0 + 104
        w1 = 17 if den == "2d" else 11
        frac(fx, y, f"*{num}*" if num != "1" else "1", "2*d*" if den == "2d" else "2", w1)
        x = fx + w1 + 4
        if sq:
            d.text(x, y + 3.4, "[1 − (", size=10)
            x += 30
        else:
            d.text(x, y + 3.4, f"(1 {sign}", size=10)
            x += 23
        frac(x, y, "*d*", "*D*", 11)
        d.text(x + 14, y + 3.4, "cos *φ*)" + ("^{2}]" if sq else ""), size=10)
        d.text(x0 + 252, y + 3.4, order, size=10.4, weight=700, anchor="middle")
        d.text(x0 + 342, y + 3.4, hz, size=10, anchor="middle")
        d.line(x0, y + 22, x0 + 412, y + 22, sw=LW_FINE, stroke=G3 if i < 3 else INK)
    d.text(x0, 236, "*n* rolling elements, ball diameter *d*, pitch diameter *D*, contact angle *φ*.\n"
           "6205 bearing: *n* = 9, *d* = 7.94 mm, *D* = 39.04 mm, *φ* = 0.\n"
           "A ball defect shows at 2 × BSF: 4.713X, 116 Hz.",
           size=8.2, fill=INK2, lh=1.3)
    return d


# --------------------------------------------------------------------------- Chapter 10
@figure("autodiag-control")
def autodiag_control() -> D:
    d = D(680, 236)
    d.state(0, 90, 124, 44, "Idle", "manual analysis", weight=700)
    d.state(262, 0, 164, 48, "Recording", "manual analysis: numbers only", weight=700)
    d.state(262, 174, 164, 56, "Recording with\nAutomatic Diagnostic", "findings, health, alarms", weight=700,
            fill=R1, stroke=RUST, sw=LW_BOLD)
    d.arrow([(60, 90), (60, 16), (262, 16)])
    d.text(160, 11, "start recording", size=8.4, anchor="middle", fill=INK2, italic=True)
    d.arrow([(262, 36), (86, 36), (86, 90)])
    d.text(174, 47, "stop recording", size=8.4, anchor="middle", fill=INK2, italic=True)
    d.arrow([(40, 134), (40, 216), (262, 216)], color=RUST)
    d.text(150, 227, "Start: begins a recording as well", size=8.4, anchor="middle", fill=RUST, italic=True)
    d.arrow([(262, 190), (86, 190), (86, 134)], color=RUST)
    d.text(174, 185, "Stop: ends the recording it began", size=8.4, anchor="middle", fill=RUST, italic=True)
    d.arrow([(316, 48), (316, 174)], color=RUST)
    d.text(310, 74, "Start: joins the\nrunning recording", size=8.4, anchor="end", fill=RUST, italic=True, lh=1.25)
    d.arrow([(372, 174), (372, 48)], color=RUST)
    d.text(378, 74, "Stop: the recording\ngoes on", size=8.4, fill=RUST, italic=True, lh=1.25)
    d.arrow([(426, 204), (462, 204), (462, 112), (124, 112)], dash="4 2.5")
    d.text(468, 150, "stop recording:\nends both", size=8.4, fill=INK2, italic=True, lh=1.25)
    # who offers Start and Stop
    d.line(506, 4, 506, 78, sw=LW_FINE)
    d.text(514, 14, "Start and Stop are offered by", size=8.6, weight=700)
    for i, t in enumerate(["the device: Automatic Diagnostic menu", "the desktop application",
                           "the console: *autodiag start*, *stop*", "power-up, with *Start at boot*"]):
        d.text(514, 30 + i * 13.5, t, size=8.2, fill=INK2)
    return d


def _led(d: D, x: float, y: float, kind: str, color: str) -> None:
    """The light pattern of the status LED as a small trace."""
    w, h = 44, 9
    d.line(x, y, x + w, y, stroke=G3, sw=LW_FINE)
    if kind == "pulse":
        pts = [(x + i * w / 40, y - h * (0.5 - 0.5 * math.cos(2 * math.pi * i / 20))) for i in range(41)]
        d.poly(pts, stroke=color, sw=1.3, join="round")
    else:
        n = 2 if kind == "slow" else 6
        pulses = [((k + 0.15) / n, (k + 0.65) / n) for k in range(n)]
        _trace(d, x, y, w, pulses, h=h, color=color)


@figure("severity-ladder")
def severity_ladder() -> D:
    d = D(680, 190)
    cols = [("INFO", S_INFO), ("WATCH", S_WATCH), ("WARNING", S_WARN), ("ALARM", S_ALARM)]
    x0, w = 132, 137
    d.line(0, 4, 680, 4, sw=1.2)
    for i, (name, col) in enumerate(cols):
        x = x0 + i * w
        d.rect(x + 8, 12, 11, 11, fill=col, stroke=INK, sw=LW_FINE)
        d.text(x + 25, 21.6, name, size=10, weight=700, ls="0.6")
    d.line(0, 32, 680, 32, sw=LW)
    rows = [("Severity of a finding", ["amplitude below A/B", "A/B to B/C", "B/C to C/D", "C/D and above"]),
            ("Zone of the overall velocity", ["zones A and B", "–", "zone C", "zone D"]),
            ("Status LED", ["green, slow pulse", "yellow, slow pulse", "yellow, slow blink", "red, fast blink"]),
            ("Screen", ["–", "–", "banner for 8 s", "banner for 60 s"]),
            ("Buzzer, if fitted", ["–", "–", "one beep", "three beeps"])]
    y = 32
    leds = [("pulse", Z_A), ("pulse", S_WATCH), ("slow", S_WATCH), ("fast", S_ALARM)]
    for r, (name, cells) in enumerate(rows):
        h = 40 if name == "Status LED" else 26
        d.text(0, y + (h / 2) + 3.2, name, size=9.2, italic=True)
        for i, c in enumerate(cells):
            cx = x0 + i * w + 8
            if name == "Status LED":
                _led(d, cx, y + 18, *leds[i])
                d.text(cx, y + 33, c, size=8.8)
            else:
                d.text(cx, y + h / 2 + 3.2, c, size=9, fill=INK if c != "–" else INK3)
        y += h
        d.line(0, y, 680, y, sw=LW_FINE if r < len(rows) - 1 else 1.2, stroke=G3 if r < len(rows) - 1 else INK)
    return d


# --------------------------------------------------------------------------- Chapters 11 and 12
def _pose(d: D, cx: float, cy: float, axes: dict[str, tuple[int, int, int]], up: str) -> None:
    """The case as a wire box with its three sensor axes, in isometric projection."""
    s = 20.0
    P = lambda v: (cx + (v[0] - v[1]) * 0.866 * s, cy + (v[0] + v[1]) * 0.5 * s - v[2] * s)     # noqa: E731
    c = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    hidden = [(0, 1), (0, 3), (0, 4)]
    for a, b in hidden:
        d.line(*P(c[a]), *P(c[b]), sw=LW_FINE, dash="2 2", stroke=INK3)
    for a, b in [(1, 2), (2, 3), (4, 5), (5, 6), (6, 7), (7, 4), (1, 5), (2, 6), (3, 7)]:
        d.line(*P(c[a]), *P(c[b]), sw=LW)
    # the table
    gx1, gy1 = P((1.5, 1.5, -1))
    d.line(cx - 46, gy1 + 3, cx + 46, gy1 + 3, sw=LW)
    for k in range(9):
        d.line(cx - 42 + k * 10.5, gy1 + 3, cx - 47 + k * 10.5, gy1 + 8, sw=LW_FINE)
    o = P((0, 0, 0))
    for name, v in axes.items():
        hot = name == up[-1].lower()
        tip = P((v[0] * 1.9, v[1] * 1.9, v[2] * 1.9))
        d.arrow([o, tip], color=BLUE if hot else INK, sw=1.5 if hot else LW)
        lx, ly = P((v[0] * 2.25, v[1] * 2.25, v[2] * 2.25))
        d.text(lx, ly + 3, f"*{name}*", size=10, anchor="middle", fill=BLUE if hot else INK,
               weight=700 if hot else 400)
    d.dot(*o, 1.6)


@figure("six-faces")
def six_faces() -> D:
    d = D(680, 168)
    poses = [("+Z", {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}, "lying flat"),
             ("−Z", {"x": (1, 0, 0), "y": (0, -1, 0), "z": (0, 0, -1)}, "upside down"),
             ("+X", {"x": (0, 0, 1), "y": (0, 1, 0), "z": (-1, 0, 0)}, "*x* pointing up"),
             ("−X", {"x": (0, 0, -1), "y": (0, 1, 0), "z": (1, 0, 0)}, "*x* pointing down"),
             ("+Y", {"x": (1, 0, 0), "y": (0, 0, 1), "z": (0, -1, 0)}, "*y* pointing up"),
             ("−Y", {"x": (1, 0, 0), "y": (0, 0, -1), "z": (0, 1, 0)}, "*y* pointing down")]
    cw = 113.3
    for i, (ax, axes, how) in enumerate(poses):
        x = i * cw
        if i:
            d.line(x, 6, x, 162, stroke=G3, sw=LW_FINE)
        d.part(x + 8, 14, "abcdef"[i])
        _pose(d, x + cw / 2, 74, axes, ax)
        d.text(x + cw / 2, 140, how, size=8.6, anchor="middle", fill=INK2, italic=True)
        d.text(x + cw / 2, 154, f"*{ax[1].lower()}* reads {ax[0]}1 g", size=9.2, anchor="middle")
    return d


@figure("battery-thresholds")
def battery_thresholds() -> D:
    d = D(680, 164)
    xa, xb = 40, 640
    va, vb = 4.3, 2.3                                          # the cell discharges from left to right
    X = lambda v: xa + (va - v) / (va - vb) * (xb - xa)        # noqa: E731
    y = 78
    spans = [(4.2, 3.65, Z_A, "3.3 V rail regulated"), (3.65, 3.4, Z_B, "rail follows the cell"),
             (3.4, 2.9, Z_C, "asleep"), (2.9, 2.4, Z_D, "regulator off")]
    for i, (a, b, col, lab) in enumerate(spans):
        d.rect(X(a), y - 7, X(b) - X(a), 14, fill=col, sw=LW)
        yd = y - 16 - (16 if i % 2 else 0)
        d.line(X(a), y - 7, X(a), yd - 3, sw=LW_FINE)
        d.line(X(b), y - 7, X(b), yd - 3, sw=LW_FINE)
        d.dim(X(a), X(b), yd, lab, size=8.4)
    d.axis(xa - 10, y + 7, xb + 22, ticks=[(X(v), f"{v:.1f}") for v in (4.2, 4.0, 3.8, 3.6, 3.4, 3.2, 3.0, 2.8, 2.6, 2.4)],
           size=8)
    d.text(xb + 34, y + 10, "V", size=8.6, italic=True)
    marks = [(4.2, "fully charged", 0), (3.5, "“Battery low” on the screen;\nthe gauge blinks", 0),
             (3.4, "cut-off: settings are saved;\ndeep sleep after 10 s", 1), (2.9, "the Nano's regulator\nstops", 0),
             (2.4, "the protection chip\ndisconnects the cell", 0)]
    for v, text, lvl in marks:
        x = X(v)
        yy = 116 + lvl * 26
        d.line(x, y + 22, x, yy - 9, sw=LW_FINE)
        d.dot(x, y + 7, 1.8)
        d.text(x, yy, text, size=8.2, anchor="middle" if v < 4.1 else "start", lh=1.22)
    d.arrow([(X(4.15), 14), (X(3.3), 14)], sw=LW_FINE, color=INK2)
    d.text(X(4.15), 9, "discharge", size=8.2, fill=INK2, italic=True)
    return d
