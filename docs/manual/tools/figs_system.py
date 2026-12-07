# SPDX-License-Identifier: MIT
"""Figures of Part I: the system, the hardware, the power path, the mounting."""
from __future__ import annotations

import math

from figkit import (B1, B2, B3, BLUE, D, G1, G2, G3, INK, INK2, INK3, LW, LW_BOLD, LW_FINE, MONO, R1, R2, RUST, WHITE,
                    figure)


def _machine(d: D, x: float, y: float, s: float = 1.0) -> None:
    """A motor and pump set in side view; (x, y) is the left end of the shaft centre line."""
    d.rect(x, y - 22 * s, 58 * s, 44 * s, fill=G1, r=3)                       # motor frame with cooling fins
    for i in range(1, 6):
        d.line(x + i * 9.6 * s, y - 22 * s, x + i * 9.6 * s, y + 22 * s, sw=LW_FINE, stroke=INK3)
    d.rect(x + 8 * s, y + 22 * s, 42 * s, 5 * s, fill=G3)
    d.rect(x + 58 * s, y - 2.5 * s, 20 * s, 5 * s, fill=G3)                   # shaft and coupling
    d.rect(x + 64 * s, y - 8 * s, 8 * s, 16 * s, fill=WHITE)
    d.circle(x + 96 * s, y, 20 * s, fill=G1)                                  # pump casing
    d.circle(x + 96 * s, y, 5 * s, fill=WHITE)
    d.rect(x + 88 * s, y - 34 * s, 16 * s, 15 * s, fill=G1)
    d.rect(x + 82 * s, y + 19.5 * s, 28 * s, 7.5 * s, fill=G3)
    d.line(x - 6 * s, y + 27 * s, x + 122 * s, y + 27 * s, sw=LW)             # the floor
    for k in range(13):
        d.line(x - 2 * s + k * 10 * s, y + 27 * s, x - 7 * s + k * 10 * s, y + 32 * s, sw=LW_FINE)


def _laptop(d: D, x: float, y: float) -> None:
    d.rect(x + 3, y, 24, 16, r=1.2)
    d.rect(x + 5.5, y + 2.5, 19, 11, fill=B2, sw=LW_FINE)
    d.poly([(x, y + 19), (x + 30, y + 19), (x + 27, y + 16), (x + 3, y + 16)], fill=G1, close=True)


def _terminal(d: D, x: float, y: float) -> None:
    d.rect(x + 2, y, 26, 19, r=1.2)
    d.line(x + 2, y + 4.5, x + 28, y + 4.5, sw=LW_FINE)
    d.text(x + 5, y + 14.5, ">_", size=8, family=MONO)


@figure("system-overview")
def system_overview() -> D:
    d = D(680, 300)
    # the machine with the device on it
    _machine(d, 10, 162)
    d.rect(34, 126, 15, 14, fill=B2, sw=LW)                                   # the device on the bearing housing
    d.line(41.5, 140, 41.5, 143, sw=1.6)
    d.leader(41, 126, 26, 96, "device", anchor="start", elbow=False, size=8.6)
    d.circle(132, 142, 3.2, fill=R2, stroke=RUST)                             # the microphone
    d.path("M132,142 q10,-16 0,-32", stroke=RUST, sw=LW_FINE)
    d.text(126, 104, "microphone", size=8.6, anchor="middle")
    d.text(68, 206, "rotating machine", size=9, anchor="middle", italic=True)
    d.path("M49,133 h14 q3,-8 6,0 t6,0 t6,0 t6,0 h10 V59 H172", stroke=BLUE, sw=LW, marker=True)
    d.text(110, 53, "vibration", size=8.6, anchor="middle", fill=BLUE, italic=True)
    for r in (6, 10, 14):
        d.path(f"M{136 + r * 0.5:.1f},{142 - r:.1f} a{r},{r} 0 0 1 0,{2 * r}", stroke=RUST, sw=LW_FINE)
    d.arrow([(152, 142), (172, 142)], color=RUST)
    d.text(156, 170, "sound", size=8.6, anchor="middle", fill=RUST, italic=True)
    # the device
    d.rect(172, 22, 274, 268, sw=LW_BOLD)
    d.text(182, 38, "MachineMedic device", size=10.4, weight=700)
    sens = [("ADXL345 accelerometer", "on the mounting nut", 48), ("Onboard accelerometer", "on the processor board", 88),
            ("External microphone", "module on its lead", 128), ("Onboard microphone", "on the processor board", 168),
            ("Environment sensors", "temp., humidity, pressure", 208)]
    for t, s, y in sens:
        d.block(182, y, 122, 32, t, s, fill=G1, size=9, sub_size=7.6)
        d.line(304, y + 16, 314, y + 16)
        d.dot(314, y + 16, 1.7)
    d.line(314, 64, 314, 224)
    d.arrow([(314, 104), (326, 104)])
    d.block(326, 48, 108, 100, "Capture and\nanalysis", "nRF52840 processor:\nFFT, bands, envelope,\nISO zone, speed",
            fill=B1, weight=700)
    d.block(326, 166, 108, 32, "Display and knob", "18 live screens, menus", size=9.2, sub_size=7.6)
    d.block(326, 214, 108, 32, "Flash memory", "settings, trend log", size=9.2, sub_size=7.6)
    d.arrow([(352, 148), (352, 166)])
    d.arrow([(408, 148), (408, 157), (440, 157), (440, 230), (434, 230)])
    d.text(309, 270, "works on its own: no computer is needed to measure", size=7.8, anchor="middle",
           fill=INK2, italic=True)
    # the links
    d.arrow([(434, 76), (524, 76)], head="both", color=BLUE, sw=1.2)
    d.text(485, 70, "Bluetooth LE", size=8.6, anchor="middle", fill=BLUE)
    d.arrow([(434, 104), (524, 104)], head="both", color=BLUE, sw=1.2)
    d.text(485, 116, "USB", size=8.6, anchor="middle", fill=BLUE)
    d.arrow([(516, 170), (454, 170)], sw=LW_FINE)
    d.text(485, 184, "commands,\nsettings", size=8, anchor="middle", fill=INK2, italic=True, lh=1.2)
    d.arrow([(454, 222), (516, 222)], sw=LW_FINE)
    d.text(485, 236, "results, spectra,\nraw samples", size=8, anchor="middle", fill=INK2, italic=True, lh=1.2)
    # the dashboard
    d.rect(524, 22, 156, 268, sw=LW)
    d.text(534, 38, "Dashboard", size=10.4, weight=700)
    items = [(_laptop, "MachineMedic\nDesktop", "Windows application", 66),
             (_terminal, "Console,\ncommand line", "any terminal, scripts", 146)]
    for icon, t, s, y in items:
        icon(d, 534, y)
        lines = t.count("\n")
        d.text(572, y + 6, t, size=9.2, weight=700, lh=1.2)
        d.text(572, y + 18 + lines * 11, s, size=7.6, fill=INK2, italic=True)
    d.rect(534, 236, 136, 40, dash="3 2.5", sw=LW_FINE)
    d.text(602, 252, "Simulator", size=9.2, weight=700, anchor="middle")
    d.text(602, 266, "the Demo: no device needed", size=7.6, anchor="middle", fill=INK2, italic=True)
    return d


@figure("manual-vs-auto")
def manual_vs_auto() -> D:
    d = D(680, 246)
    d.text(0, 10, "for every analysed capture", size=8.6, italic=True, fill=INK2)
    d.block(0, 44, 84, 36, "Capture", "one record\nper sensor", fill=G1, sub_size=7.8)
    d.arrow([(84, 62), (110, 62)])
    d.block(110, 44, 96, 36, "Analysis", "spectra, envelope,\nspeed, features", sub_size=7.8)
    d.arrow([(206, 62), (232, 62)])
    # the measurements
    d.rect(232, 22, 140, 216, fill=B1, sw=LW_BOLD)
    d.text(302, 38, "Measurements", size=10.4, weight=700, anchor="middle")
    d.line(232, 46, 372, 46)
    rows = ["overall velocity", "ISO zone", "acceleration: RMS, peak", "crest factor, kurtosis", "running speed",
            "peaks with their orders", "six bands", "envelope, bearing lines", "sound level, octave bands"]
    for i, r in enumerate(rows):
        d.text(244, 64 + i * 19.6, r, size=9)
    d.arrow([(232, 150), (212, 150)], sw=LW_FINE)
    d.text(206, 138, "shown on the device,\nsent to the dashboard,\nwritten to the trend log", size=8.4, anchor="end",
           fill=INK2, italic=True, lh=1.28)
    # the optional diagnosis
    d.rect(398, 22, 282, 216, fill=WHITE, stroke=RUST, dash="5 3", sw=LW)
    d.rect(410, 15, 190, 14, fill=WHITE, stroke=None)
    d.text(414, 25.5, "only while Automatic Diagnostic runs", size=8.6, italic=True, fill=RUST)
    d.arrow([(372, 92), (414, 92)], color=RUST)
    d.block(414, 62, 104, 60, "Diagnoser", "16 fault rules,\nfusion of the sensors", weight=700, sub_size=7.8)
    d.text(414, 142, "also uses", size=7.8, fill=INK2, italic=True)
    for i, t in enumerate(["the learned baseline", "the bump-test result", "the profile's thresholds", "the machine details,\nor the setup *Auto*"]):
        d.dot(418, 154.5 + i * 15, 1.3, color=INK2)
        d.text(424, 157.5 + i * 15, t, size=8.2, fill=INK2, lh=1.2)
    d.arrow([(518, 92), (544, 92)], color=RUST)
    d.rect(544, 40, 126, 170, fill=R1, stroke=RUST, sw=LW_BOLD)
    d.text(607, 56, "Verdict", size=10.4, weight=700, anchor="middle")
    d.line(544, 64, 670, 64, stroke=RUST)
    for i, t in enumerate(["findings with their\nconfidence", "severity of each finding", "health score, 0 to 100",
                           "anomaly score", "alarms: LED, banner,\nbuzzer, log record"]):
        d.text(554, 82 + [0, 28, 46, 64, 82][i], t, size=8.8, lh=1.22)
    return d


def _bus(d: D, x1: float, x2: float, y: float, n: int | None, above: str, below: str = "", head: str = "both",
         color: str = INK, dash: str | None = None) -> None:
    """A connection between two blocks; a stroke with a number marks a bundle of n wires."""
    d.arrow([(x1, y), (x2, y)], head=head, color=color, sw=LW, dash=dash)
    xm = (x1 + x2) / 2
    if n:
        d.line(xm - 3, y + 4.5, xm + 3, y - 4.5, sw=LW)
        d.text(xm + 5, y - 5, str(n), size=7.4)
    d.text(xm - (4 if n else 0), y - 6 if not n else y - 13, above, size=8.2, anchor="middle")
    if below:
        d.text(xm, y + 11.5, below, size=7.6, anchor="middle", fill=INK2, italic=True)


@figure("hardware-blocks")
def hardware_blocks() -> D:
    d = D(680, 352)
    # the processor board
    d.rect(238, 34, 204, 280, sw=LW_BOLD)
    d.text(340, 50, "Arduino Nano 33 BLE Sense", size=10.4, weight=700, anchor="middle")
    d.block(252, 62, 84, 32, "Accelerometer", "BMI270 or LSM9DS1", fill=G1, size=8.8, sub_size=7.2)
    d.block(344, 62, 84, 32, "Microphone", "PDM, MP34DT05/06", fill=G1, size=8.8, sub_size=7.2)
    d.block(252, 104, 84, 32, "Environment", "HS3003/HTS221, LPS22HB", fill=G1, size=8.8, sub_size=6.6)
    d.block(344, 104, 84, 32, "RGB LED", "status, alarms", fill=G1, size=8.8, sub_size=7.2)
    d.block(252, 162, 176, 50, "nRF52840", "64 MHz · 1 MB flash · 256 KB RAM\nADC · I²C · SPI · PDM · radio · USB",
            fill=B1, weight=700, size=11, sub_size=7.6)
    for x in (294, 386):
        d.arrow([(x, 136), (x, 162)], head="both")
    d.line(294, 94, 294, 104)
    d.line(386, 94, 386, 104)
    d.text(340, 152, "internal buses", size=7.6, anchor="middle", fill=INK2, italic=True)
    d.block(252, 246, 84, 36, "3.3 V regulator", "MP2322 (Rev2)\nMPM3610 (Rev1)", size=8.8, sub_size=7.2)
    d.block(344, 246, 84, 36, "Internal flash", "settings, baselines,\ntrend log", size=8.8, sub_size=7.2)
    d.arrow([(294, 246), (294, 212)])
    d.text(300, 232, "3.3 V", size=7.6, fill=INK2, italic=True)
    d.arrow([(386, 212), (386, 246)], head="both")
    # on the left: sensors and the knob
    d.block(0, 54, 150, 40, "ADXL345 accelerometer", "KS0012 module on the nut", fill=G1, sub_size=7.8)
    _bus(d, 150, 238, 74, 2, "I²C", "A4, A5 · 400 kHz")
    d.block(0, 118, 150, 40, "KY-037 microphone", "electret capsule on its lead", fill=G1, sub_size=7.8)
    _bus(d, 150, 238, 138, None, "analogue", "A0 · 12-bit converter", head="end")
    d.block(0, 182, 150, 40, "KY-040 encoder", "the knob", fill=G1, sub_size=7.8)
    _bus(d, 150, 238, 202, 3, "A, B, button", "D2, D3, D4", head="end")
    d.block(0, 246, 150, 40, "Options", "buzzer D5 · charge status D6, D7", dash="3 2.5", sub_size=7.8)
    _bus(d, 150, 238, 266, None, "", "", dash="3 2.5")
    # on the right: display, links, power
    d.block(530, 54, 150, 40, "1.44-inch colour display", "ST7735S, 128 × 128", fill=G1, sub_size=7.8)
    _bus(d, 442, 530, 68, 5, "SPI", "", head="end")
    d.arrow([(442, 86), (530, 86)], sw=LW_FINE)
    d.text(486, 97, "backlight, A3", size=7.6, anchor="middle", fill=INK2, italic=True)
    d.block(530, 118, 150, 40, "Bluetooth LE", "Nordic UART Service", sub_size=7.8)
    d.path("M442,138 h30 l5,-7 l8,14 l8,-14 l5,7 h22", stroke=BLUE, sw=LW, marker=True)
    d.block(530, 182, 150, 40, "USB", "serial port, firmware upload", sub_size=7.8)
    _bus(d, 442, 530, 202, None, "", "", color=BLUE)
    d.block(530, 246, 150, 40, "Li-ion cell and charger", "1,200 mAh · TP4056 · USB-C", fill=G1, sub_size=7.8)
    d.arrow([(530, 258), (486, 258), (486, 332), (294, 332), (294, 282)])
    d.text(390, 327, "supply through switch S1 and diode D1", size=7.6, anchor="middle", fill=INK2, italic=True)
    d.arrow([(530, 276), (500, 276), (500, 344), (262, 344), (262, 282)], sw=LW_FINE, dash="3 2.5")
    d.text(390, 351, "battery sense: half the cell voltage, to A6", size=7.6, anchor="middle", fill=INK2, italic=True)
    d.text(340, 20, "Everything outside the processor board runs from its 3.3 V output: nothing may receive 5 V.",
           size=8.6, anchor="middle", italic=True)
    return d


def _ground(d: D, x: float, y: float) -> None:
    d.line(x - 8, y, x + 8, y, sw=1.2)
    d.line(x - 5, y + 3.5, x + 5, y + 3.5, sw=1.0)
    d.line(x - 2, y + 7, x + 2, y + 7, sw=0.9)


def _resistor(d: D, x: float, y1: float, y2: float, label: str, value: str) -> None:
    """A vertical resistor in the zigzag form, between y1 and y2."""
    ya, yb = y1 + 6, y2 - 6
    n, w = 6, 4.5
    pts = [(x, y1), (x, ya)]
    for i in range(n):
        yy = ya + (i + 0.5) * (yb - ya) / n
        pts.append((x + (w if i % 2 == 0 else -w), yy))
    pts += [(x, yb), (x, y2)]
    d.poly(pts, sw=LW, join="round")
    d.text(x - 9, (y1 + y2) / 2 - 1, label, size=8.6, anchor="end", italic=True)
    d.text(x - 9, (y1 + y2) / 2 + 9, value, size=7.6, anchor="end", fill=INK2)


@figure("power-path")
def power_path() -> D:
    d = D(680, 214)
    y = 62
    # charger input
    d.circle(14, y, 3, fill=WHITE)
    d.text(14, y - 10, "USB-C", size=8.6, anchor="middle")
    d.text(14, y + 17, "5 V", size=7.8, anchor="middle", fill=INK2, italic=True)
    d.line(17, y, 70, y)
    d.block(70, 36, 104, 96, "", "")
    d.text(122, 78, "TP4056", size=10.4, weight=700, anchor="middle")
    d.text(122, 91, "charger with\nprotection", size=7.8, anchor="middle", fill=INK2, italic=True, lh=1.22)
    for px, py, t, anc in ((74, y + 3, "IN+", "start"), (170, y + 3, "OUT+", "end"), (170, 120, "OUT−", "end"),
                           (96, 127, "B+", "middle"), (146, 127, "B−", "middle")):
        d.text(px, py, t, size=7, anchor=anc, family=MONO)
    # the cell
    d.line(96, 132, 96, 158)
    d.line(146, 132, 146, 158)
    d.line(96, 158, 113, 158)
    d.line(129, 158, 146, 158)
    d.line(113, 148, 113, 168, sw=LW)                       # the positive plate (long)
    d.line(118, 153, 118, 163, sw=2.2)
    d.line(124, 148, 124, 168, sw=LW)
    d.line(129, 153, 129, 163, sw=2.2)
    d.text(107, 150, "+", size=8.6, anchor="end")
    d.text(121, 184, "*BT1*  Li-ion cell", size=8.6, anchor="middle")
    d.text(121, 195, "3.0 to 4.2 V, 1,200 mAh", size=7.6, anchor="middle", fill=INK2)
    # ground of the system
    d.line(174, 117, 200, 117)
    d.line(200, 117, 200, 138)
    _ground(d, 200, 138)
    # OUT+ -> S1 -> VBAT_SW -> D1 -> VIN
    d.line(174, y, 232, y)
    d.circle(235, y, 2.6, fill=WHITE)
    d.line(237, y - 1.5, 262, y - 13, sw=LW)
    d.circle(266, y, 2.6, fill=WHITE)
    d.text(250, y - 20, "*S1*", size=9.2, anchor="middle")
    d.line(268.6, y, 352, y)
    d.dot(310, y, 2.1)
    d.text(310, y - 8, "*V*_{BAT}", size=9, anchor="middle")
    d.poly([(352, y - 8), (352, y + 8), (366, y)], fill=WHITE, close=True)      # Schottky diode
    d.poly([(363, y - 11), (366, y - 11), (366, y + 11), (369, y + 11)], sw=LW)
    d.text(359, y - 17, "*D1*", size=9.2, anchor="middle")
    d.text(359, y + 23, "Schottky", size=7.6, anchor="middle", fill=INK2, italic=True)
    d.line(366, y, 446, y)
    d.text(416, y - 7, "VIN", size=7.6, anchor="middle", family=MONO)
    d.block(446, 36, 104, 52, "Regulator", "on the processor\nboard", weight=700, sub_size=7.8)
    d.arrow([(550, y), (612, y)])
    d.text(581, y - 7, "3.3 V", size=9, anchor="middle")
    d.text(618, y - 1, "to every", size=8.4, italic=True, fill=INK2)
    d.text(618, y + 10, "module", size=8.4, italic=True, fill=INK2)
    # the sense divider
    _resistor(d, 310, y, 112, "R8", "100 kΩ")
    d.dot(310, 112, 2.1)
    _resistor(d, 310, 112, 162, "R9", "100 kΩ")
    _ground(d, 310, 162)
    d.line(310, 112, 342, 112)
    d.line(342, 112, 342, 132)
    d.line(334, 132, 350, 132, sw=1.3)                       # C6
    d.line(334, 137, 350, 137, sw=1.3)
    d.line(342, 137, 342, 162)
    _ground(d, 342, 162)
    d.text(355, 138, "*C6*", size=8.6)
    d.text(355, 148, "100 nF", size=7.6, fill=INK2)
    d.arrow([(342, 112), (446, 112), (498, 112), (498, 88)], color=BLUE)
    d.text(420, 106, "A6:  *V*_{BAT} / 2", size=8.8, anchor="middle", fill=BLUE)
    # remarks
    d.text(206, 10, "S1 switches the positive line: the cell charges in either position.", size=8, fill=INK2,
           italic=True)
    d.text(404, 152, "D1 keeps the USB supply of the processor\nboard from charging the cell through VIN.", size=8,
           fill=INK2, italic=True, lh=1.25)
    return d


@figure("vibration-path")
def vibration_path() -> D:
    d = D(680, 300)
    plastic = d.hatch(45, 5.5, INK2, 0.45)
    steel = d.hatch(-45, 2.6, INK, 0.5)
    iron = d.hatch(45, 3.4, INK, 0.5, G2)
    # the machine, cut
    d.rect(30, 236, 380, 58, fill=iron, stroke=None)
    d.line(30, 236, 410, 236, sw=LW_BOLD)
    d.poly([(30, 294), (60, 286), (110, 296), (170, 288), (240, 297), (300, 288), (360, 296), (410, 289), (410, 300),
            (30, 300)], fill=WHITE, stroke=None, close=True)
    d.path("M30,294 L60,286 L110,296 L170,288 L240,297 L300,288 L360,296 L410,289", sw=LW_FINE)
    # the case: floor, walls, boss, cover (all cut)
    d.rect(86, 208, 268, 28, fill=plastic, sw=LW)
    d.rect(86, 62, 16, 146, fill=plastic, sw=LW)
    d.rect(338, 62, 16, 146, fill=plastic, sw=LW)
    d.rect(198, 168, 44, 40, fill=plastic, sw=LW)
    d.rect(86, 48, 100, 14, fill=plastic, sw=LW)
    d.rect(254, 48, 100, 14, fill=plastic, sw=LW)
    # the stud and the nut
    d.poly([(196, 210), (244, 210), (244, 236), (196, 236)], fill=WHITE, sw=LW, close=True)
    d.rect(196, 210, 11, 26, fill=d.hatch(45, 2.6, INK, 0.5), sw=LW)
    d.rect(233, 210, 11, 26, fill=d.hatch(45, 2.6, INK, 0.5), sw=LW)
    d.rect(207, 212, 26, 50, fill=steel, sw=LW)
    # the accelerometer board and chip
    d.rect(172, 158, 96, 10, fill=B2, sw=LW)
    d.rect(210, 150, 20, 8, fill=INK, stroke=None)
    # what else is in the case, in outline
    d.rect(114, 80, 122, 34, dash="3 2.5", sw=LW_FINE, stroke=INK3)
    d.text(175, 100, "processor board, knob", size=7.8, fill=INK3, anchor="middle", italic=True)
    d.rect(256, 92, 66, 50, dash="3 2.5", sw=LW_FINE, stroke=INK3)
    d.text(289, 120, "cell", size=7.8, fill=INK3, anchor="middle", italic=True)
    d.rect(186, 51, 68, 8, dash="3 2.5", sw=LW_FINE, stroke=INK3)
    d.text(220, 44, "display", size=7.8, fill=INK3, anchor="middle", italic=True)
    # centre line, the path, the axes
    d.line(220, 22, 220, 286, sw=LW_FINE, dash="10 2.5 1.5 2.5", stroke=INK2)
    d.arrow([(220, 274), (220, 162)], color=BLUE, sw=2.4)
    d.arrow([(220, 148), (220, 70)], color=RUST, sw=1.3)
    d.text(227, 78, "*z*", size=12, fill=RUST, weight=700)
    d.arrow([(232, 154), (300, 154)], color=RUST, sw=1.3)
    d.text(304, 158, "*x*", size=12, fill=RUST, weight=700)
    # the parts
    parts = [(1, 392, 270, "Machine", "the bearing housing"), (2, 232, 250, "Stud", "in a threaded hole of the machine"),
             (3, 243, 224, "Captive nut", "M5, bonded into a hexagonal pocket"),
             (4, 240, 190, "Floor and boss", "printed in one piece with the case"),
             (5, 266, 163, "Accelerometer board", "bolted and bonded flat on the boss"),
             (6, 228, 153, "ADXL345", "on the axis of the nut")]
    ys = [270, 236, 202, 168, 134, 100]
    for (n, px, py, name, what), ly in zip(parts, ys):
        d.dot(px, py, 1.5)
        d.poly([(px, py), (410, ly), (424, ly)], sw=LW_FINE)
        d.balloon(431.2, ly, n)
        d.text(444, ly - 1, name, size=9.6, weight=700)
        d.text(444, ly + 10, what, size=8.2, fill=INK2, italic=True)
    d.text(424, 30, "The measuring path", size=10.4, weight=700, fill=BLUE)
    d.text(424, 44, "1 → 2 → 3 → 4 → 5 → 6: short and stiff, so that the\nchip moves with the machine.", size=8.4,
           fill=INK2, lh=1.28)
    d.text(424, 74, "*z* points through the nut; turn the case\nso that *x* lies along the shaft.", size=8.4, fill=RUST,
           lh=1.28, italic=False)
    return d


@figure("mounting-points")
def mounting_points() -> D:
    d = D(680, 246)
    bx, cy = 66, 122
    d.rect(bx, cy - 46, 150, 92, fill=G1, r=6, sw=LW)                       # motor
    for i in range(1, 12):
        d.line(bx + i * 12.5, cy - 46, bx + i * 12.5, cy + 46, sw=LW_FINE, stroke=INK3)
    d.rect(bx - 16, cy - 30, 16, 60, fill=G1, r=2)                           # fan cowl
    d.rect(bx + 150, cy - 26, 20, 52, fill=WHITE)                            # bearing housing, drive end
    d.rect(bx + 170, cy - 4, 64, 8, fill=G3)                                 # shaft
    d.rect(bx + 190, cy - 16, 22, 32, fill=WHITE, r=2)                       # coupling
    d.rect(bx + 234, cy - 26, 20, 52, fill=WHITE)                            # bearing housing of the pump
    d.circle(bx + 300, cy, 46, fill=G1)
    d.circle(bx + 300, cy, 10, fill=WHITE)
    d.rect(bx + 282, cy - 72, 36, 28, fill=G1)
    d.rect(bx + 10, cy + 46, 130, 11, fill=G3)
    d.rect(bx + 262, cy + 44, 76, 13, fill=G3)
    d.line(20, cy + 57, 430, cy + 57, sw=LW_BOLD)
    for k in range(41):
        d.line(26 + k * 10, cy + 57, 20 + k * 10, cy + 64, sw=LW_FINE)
    d.line(bx - 26, cy, bx + 360, cy, sw=LW_FINE, dash="10 2.5 1.5 2.5", stroke=INK2)
    d.text(bx + 75, cy + 18, "motor", size=10, anchor="middle", italic=True)
    d.text(bx + 300, cy + 30, "pump", size=10, anchor="middle", italic=True)
    pts = [(bx - 8, cy - 30, 1), (bx + 160, cy - 26, 2), (bx + 244, cy - 26, 3), (bx + 336, cy - 32, 4)]
    for x, y, n in pts:
        d.rect(x - 8, y - 14, 16, 14, fill=B2, sw=LW)
        d.line(x, y - 14, x, y - 22, sw=LW_FINE)
        d.balloon(x, y - 29, n)
    # directions, drawn at point 2
    ox, oy = bx + 196, cy - 76
    d.arrow([(ox, oy), (ox, oy - 28)], color=RUST, sw=1.3)
    d.text(ox + 5, oy - 22, "V", size=9.6, fill=RUST, weight=700)
    d.arrow([(ox, oy), (ox + 34, oy)], color=RUST, sw=1.3)
    d.text(ox + 38, oy + 3.5, "A", size=9.6, fill=RUST, weight=700)
    d.circle(ox, oy, 4.2, fill=WHITE, stroke=RUST, sw=1.3)
    d.dot(ox, oy, 1.3, color=RUST)
    d.text(ox - 8, oy + 3.5, "H", size=9.6, fill=RUST, weight=700, anchor="end")
    d.text(20, 240, "Side view. H points out of the page.", size=8, fill=INK2, italic=True)
    # the keys
    x0 = 458
    d.text(x0, 24, "Measuring points", size=10.2, weight=700)
    for i, (name, what) in enumerate([("Motor NDE", "non-drive end"), ("Motor DE", "drive end"),
                                      ("Driven DE", "driven machine, drive end"), ("Driven NDE", "far end")]):
        d.balloon(x0 + 8, 43 + i * 20, i + 1, r=6.6)
        d.text(x0 + 22, 46.2 + i * 20, name, size=9.2)
        d.text(x0 + 84, 46.2 + i * 20, what, size=8.2, fill=INK2, italic=True)
    d.line(x0, 124, 680, 124, sw=LW_FINE, stroke=G3)
    d.text(x0, 144, "Directions", size=10.2, weight=700)
    for i, (k, what) in enumerate([("V", "vertical: radial, through the nut (*z*)"), ("H", "horizontal: the second radial direction"),
                                   ("A", "axial: along the shaft (the *x* arrow)")]):
        d.text(x0 + 4, 162 + i * 16, k, size=9.6, fill=RUST, weight=700)
        d.text(x0 + 22, 162 + i * 16, what, size=8.6, fill=INK2)
    d.text(x0, 222, "Mount on the bearing housing, on bare metal,\nand at the same spot every time.", size=8.4,
           italic=True, lh=1.28)
    return d
