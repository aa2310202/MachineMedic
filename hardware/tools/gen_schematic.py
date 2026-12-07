# Generates hardware/schematic.svg (standard symbols, net labels).
# Usage (from the repo root):
#   python hardware/tools/gen_schematic.py hardware/schematic.svg
# Pins and values must match firmware/MachineMedic/src/config/BoardConfig.h.
#
# SPDX-License-Identifier: MIT
import sys
from xml.sax.saxutils import escape

OUT = sys.argv[1]
W, H = 1600, 1000
FONT = "Segoe UI, Helvetica Neue, Arial, sans-serif"
INK, NET, OPTC, NOTE = '#1a1a1a', '#0b5394', '#8a8a8a', '#7a2e00'
el = []


def T(x, y, s, size=11, anchor='start', weight='normal', fill=INK, rot=None, italic=False):
    tr = f' transform="rotate({rot} {x} {y})"' if rot is not None else ''
    it = ' font-style="italic"' if italic else ''
    el.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" font-weight="{weight}" fill="{fill}"{it}{tr}>{escape(s)}</text>')


def L(pts, col=INK, w=1.6, dash=None):
    d = ' '.join(f'{x},{y}' for x, y in pts)
    da = f' stroke-dasharray="{dash}"' if dash else ''
    el.append(f'<polyline points="{d}" fill="none" stroke="{col}" stroke-width="{w}" stroke-linejoin="round"{da}/>')


def Rc(x, y, w, h, fill='none', stroke=INK, sw=1.6, rx=0, dash=None):
    da = f' stroke-dasharray="{dash}"' if dash else ''
    el.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{da}/>')


def dot(x, y, col=INK):
    el.append(f'<circle cx="{x}" cy="{y}" r="3.2" fill="{col}"/>')


def nc(x, y):
    L([(x - 5, y - 5), (x + 5, y + 5)], '#b00020', 1.6)
    L([(x - 5, y + 5), (x + 5, y - 5)], '#b00020', 1.6)


def gnd(x, y, col=INK):
    """ground symbol hanging below (x, y)."""
    L([(x, y), (x, y + 10)], col)
    L([(x - 10, y + 10), (x + 10, y + 10)], col, 1.8)
    L([(x - 6, y + 14), (x + 6, y + 14)], col, 1.8)
    L([(x - 2.5, y + 18), (x + 2.5, y + 18)], col, 1.8)


def netlabel(x, y, name, side='r', col=NET, opt=False):
    """flag label attached at (x, y); side r = flag extends to the right."""
    w = 6.8 * len(name) + 14     # ~6.8 px per bold capital at 10.5 px
    c = OPTC if opt else col
    if side == 'r':
        p = [(x, y), (x + 8, y - 8), (x + w, y - 8), (x + w, y + 8), (x + 8, y + 8)]
        tx = x + 8 + (w - 8) / 2
    else:
        p = [(x, y), (x - 8, y - 8), (x - w, y - 8), (x - w, y + 8), (x - 8, y + 8)]
        tx = x - 8 - (w - 8) / 2
    pts = ' '.join(f'{a},{b}' for a, b in p)
    el.append(f'<polygon points="{pts}" fill="#eef4fb" stroke="{c}" stroke-width="1.3"/>')
    T(tx, y + 4, name, 10.5, 'middle', 'bold', c)


def res(x1, y1, x2, y2, ref, val, side=None):
    """zigzag resistor between two points on one axis (60 px typical)."""
    vert = x1 == x2
    n = 6
    if vert:
        L([(x1, y1), (x1, y1 + 12)])
        L([(x1, y2 - 12), (x1, y2)])
        ys, ye = y1 + 12, y2 - 12
        pts = [(x1, ys)]
        for i in range(n):
            pts.append((x1 + (7 if i % 2 == 0 else -7), ys + (ye - ys) * (i + 0.5) / n))
        pts.append((x1, ye))
        L(pts)
        s = side or 'r'
        tx = x1 + 12 if s == 'r' else x1 - 12
        a = 'start' if s == 'r' else 'end'
        cy = (y1 + y2) / 2
        T(tx, cy - 2, ref, 11, a, 'bold')
        T(tx, cy + 11, val, 11, a)
    else:
        L([(x1, y1), (x1 + 12, y1)])
        L([(x2 - 12, y1), (x2, y1)])
        xs, xe = x1 + 12, x2 - 12
        pts = [(xs, y1)]
        for i in range(n):
            pts.append((xs + (xe - xs) * (i + 0.5) / n, y1 + (-7 if i % 2 == 0 else 7)))
        pts.append((xe, y1))
        L(pts)
        cx = (x1 + x2) / 2
        if (side or 'u') == 'u':
            T(cx, y1 - 13, f'{ref}  {val}', 11, 'middle', 'bold')
        else:
            T(cx, y1 + 22, f'{ref}  {val}', 11, 'middle', 'bold')


def cap(x1, y1, x2, y2, ref, val, pol=False, side=None, note=None):
    """capacitor; for pol=True the + plate is at (x1, y1)."""
    vert = x1 == x2
    if vert:
        cy = (y1 + y2) / 2
        L([(x1, y1), (x1, cy - 4)])
        L([(x1, cy + 4), (x1, y2)])
        L([(x1 - 13, cy - 4), (x1 + 13, cy - 4)], INK, 2.4)
        if pol:
            el.append(f'<path d="M {x1-13} {cy+8} Q {x1} {cy+1} {x1+13} {cy+8}" fill="none" stroke="{INK}" stroke-width="2.4"/>')
            T(x1 - 14, cy - 8, '+', 12, 'end', 'bold')
        else:
            L([(x1 - 13, cy + 4), (x1 + 13, cy + 4)], INK, 2.4)
        s = side or 'r'
        tx = x1 + 18 if s == 'r' else x1 - 18
        a = 'start' if s == 'r' else 'end'
        T(tx, cy - 6, ref, 11, a, 'bold')
        T(tx, cy + 7, val, 11, a)
        if note:
            T(tx, cy + 20, note, 10, a, 'bold', NOTE)
    else:
        cx = (x1 + x2) / 2
        L([(x1, y1), (cx - 4, y1)])
        L([(cx + 4, y1), (x2, y1)])
        L([(cx - 4, y1 - 13), (cx - 4, y1 + 13)], INK, 2.4)
        L([(cx + 4, y1 - 13), (cx + 4, y1 + 13)], INK, 2.4)
        T(cx, y1 - 20, f'{ref}  {val}', 11, 'middle', 'bold')
        if note:
            T(cx, y1 + 28, note, 10, 'middle', 'bold', NOTE)


def diode(x1, y, x2, ref, val, schottky=True, col=INK, dash=None, below=None):
    """horizontal diode, anode at x1, cathode at x2."""
    cx = (x1 + x2) / 2
    L([(x1, y), (cx - 9, y)], col, 1.6, dash)
    L([(cx + 9, y), (x2, y)], col, 1.6, dash)
    el.append(f'<path d="M {cx-9} {y-9} L {cx-9} {y+9} L {cx+9} {y} Z" fill="{col}" stroke="{col}" stroke-width="1"/>')
    L([(cx + 9, y - 9), (cx + 9, y + 9)], col, 2.2)
    if schottky:
        L([(cx + 9, y - 9), (cx + 13, y - 9), (cx + 13, y - 6)], col, 1.8)
        L([(cx + 9, y + 9), (cx + 5, y + 9), (cx + 5, y + 6)], col, 1.8)
    T(cx, y - 15, f'{ref}  {val}', 11, 'middle', 'bold', col)
    if below:
        T(cx, y + 24, below, 10, 'middle', 'normal', col)


def block(x, y, w, h, title, sub=None):
    Rc(x, y, w, h, '#fbfbf8', INK, 1.8, 4)
    T(x + w / 2, y - 8, title, 12, 'middle', 'bold')
    if sub:
        T(x + w / 2, y + h + 15, sub, 10, 'middle', 'normal', '#444')


def pin_l(x, y, name, length=26, inner=None):
    """pin on the left side of a block whose edge is at x."""
    L([(x - length, y), (x, y)])
    T(x + 6, y + 4, name, 10.5, 'start', 'bold')
    if inner:
        T(x + 6, y + 15, inner, 8.5, 'start', 'normal', '#666')
    return (x - length, y)


def pin_r(x, y, name, length=26, inner=None):
    L([(x, y), (x + length, y)])
    T(x - 6, y + 4, name, 10.5, 'end', 'bold')
    if inner:
        T(x - 6, y + 15, inner, 8.5, 'end', 'normal', '#666')
    return (x + length, y)


def frame(x, y, w, h, title):
    Rc(x, y, w, h, 'none', '#b8b2a3', 1.2, 6, '6 4')
    T(x + 10, y + 18, title, 13, 'start', 'bold', '#3a3a3a')


# ============================================================ sheet
el.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>')
T(20, 30, 'MachineMedic — schematic', 22, 'start', 'bold')
T(330, 30, 'Nano 33 BLE Sense (Rev2) · values and pins = firmware/MachineMedic/src/config/BoardConfig.h · '
  'all logic 3.3 V · ⏚ = system GND (TP4056 OUT−)', 12, 'start', 'normal', '#444')

# ============================================================ power path
frame(20, 46, 830, 360, '1 · Power path (Rev2: MP2322 regulator runs from 1S Li-ion on VIN)')
block(120, 110, 170, 190, 'U5  TP4056 USB-C module', None)
T(205, 205, 'TP4056 + DW01A', 10, 'middle', 'normal', '#444')
T(205, 219, '+ FS8205A', 10, 'middle', 'normal', '#444')
T(205, 233, '(OUT+ = B+)', 10, 'middle', 'bold', '#444')
inp = pin_l(120, 140, 'IN+ (5 V)')
inn = pin_l(120, 270, 'IN−')
op = pin_r(290, 140, 'OUT+')
bp = pin_r(290, 185, 'B+')
bn = pin_r(290, 225, 'B−')
on = pin_r(290, 270, 'OUT−')
L([(180, 300), (180, 326)]); T(186, 296, 'CHRG', 9.5, 'start', 'bold'); T(176, 322, 'pin 7', 8.5, 'end', 'normal', '#666')
L([(250, 300), (250, 326)]); T(256, 296, 'STDBY', 9.5, 'start', 'bold'); T(246, 322, 'pin 6', 8.5, 'end', 'normal', '#666')
netlabel(180, 334, 'CHG_STAT', 'r', opt=True) if False else None
T(180, 346, 'CHRG → D3*', 9.5, 'middle', 'bold', OPTC)
T(250, 362, 'STDBY → D4*', 9.5, 'middle', 'bold', OPTC)
L([(250, 326), (250, 348)], OPTC, 1.4, '4 3')
L([(180, 326), (180, 334)], OPTC, 1.4, '4 3')
# USB-C input
T(30, 166, 'USB-C 5 V in', 10, 'start', 'normal', '#444')
L([(inp[0], 140), (60, 140)]) if False else None
gnd(inn[0], 270)
dot(inp[0], 140)
netlabel(inp[0], 140, '+5V_CHG', 'l', opt=True)
# cell
bx = 360
L([bp, (bx, 185), (bx, 194)])
L([bn, (bx, 225), (bx, 216)])
L([(bx - 16, 194), (bx + 16, 194)], INK, 2.6)          # long plate (+)
L([(bx - 9, 200), (bx + 9, 200)], INK, 4)               # short plate
L([(bx - 16, 210), (bx + 16, 210)], INK, 2.6)
L([(bx - 9, 216), (bx + 9, 216)], INK, 4)
T(bx - 20, 196, '+', 13, 'end', 'bold')
T(bx + 22, 200, 'BT1', 11, 'start', 'bold'); T(bx + 22, 213, '1200 mAh 1S Li-ion', 10, 'start')
T(bx + 22, 226, '(JST: check polarity)', 9.5, 'start', 'normal', NOTE)
# OUT- -> system ground
L([on, (400, 270), (400, 300)])
gnd(400, 300)
T(306, 340, 'system GND = OUT−', 10, 'start', 'bold')
T(306, 353, '(never B−: that bypasses', 9.5, 'start', 'normal', '#444')
T(306, 365, ' the protection FETs)', 9.5, 'start', 'normal', '#444')
# switch S1 on OUT+
L([op, (470, 140)])
dot(470, 140)
L([(470, 140), (510, 124)], INK, 2)                      # lever
dot(516, 140)
T(493, 110, 'S1  power switch', 11, 'middle', 'bold')
T(493, 160, '(high side)', 10, 'middle', 'normal', '#444')
L([(516, 140), (580, 140)])
dot(580, 140)
T(574, 132, 'VBAT_SW', 11, 'end', 'bold', NET)
diode(580, 140, 700, 'D1', 'SS14 / 1N5817')
T(596, 166, 'MANDATORY: blocks USB → cell', 10, 'start', 'normal')
netlabel(700, 140, 'VIN', 'r')
# battery divider
L([(580, 140), (580, 176)])
res(580, 176, 580, 236, 'R8', '100k 1 %', 'l')
L([(580, 236), (580, 252)])
dot(580, 252)
L([(580, 252), (640, 252)])
dot(640, 252)
netlabel(700, 252, 'BATT_SENSE (A6)', 'r')
L([(640, 252), (700, 252)])
res(580, 252, 580, 318, 'R9', '100k 1 %', 'l')
gnd(580, 318)
cap(640, 252, 640, 318, 'C6', '100 nF')
gnd(640, 318)
T(600, 372, 'A6 = Vbat / 2 · sense BEFORE D1 · read against the internal 0.6 V reference (not 3V3)', 10, 'middle', 'normal', '#444')
T(600, 386, 'Rev1 board (MPM3610, needs ≥ 4.5 V): replace D1 by a 5 V boost module VBAT_SW → VIN', 10, 'middle', 'bold', NOTE)

# ============================================================ mic front-end
frame(20, 416, 830, 408, '2 · External microphone (KY-037): Direct by default, this circuit optional')
Y1 = 490
T(32, 448, 'Default, Input = Direct: MK1 "+" → R1 → 3V3 (C1 at MK1), "G" → GND, "AO" → R3 → A0 (MIC_SIG), C3 A0 → GND, "DO" NC;', 10, 'start', 'bold', NET)
T(32, 461, 'R1 C1 R3 C3 = noise filter (C3 → GND); others not fitted.', 10, 'start', 'normal', '#444')
netlabel(70, Y1, '3V3', 'l')
res(70, Y1, 150, Y1, 'R1', '100 Ω')
dot(170, Y1)
L([(150, Y1), (230, Y1)])
T(176, Y1 - 8, 'MICVCC', 10.5, 'start', 'bold', NET)
cap(170, Y1, 170, Y1 + 80, 'C1', '10 µF', True, 'r', 'elec./tant.')
gnd(170, Y1 + 80)
T(338, Y1 + 42, 'TIP = AO', 10.5, 'start', 'bold', NET)
cap(330, Y1, 410, Y1, 'C2', '1 µF', note='FILM')
T(420, Y1 - 5, 'X', 10, 'start', 'bold', NET)
res(410, Y1, 490, Y1, 'R3', '1k')
L([(490, Y1), (580, Y1)])
dot(580, Y1)
L([(580, Y1), (650, Y1)])
dot(650, Y1)
L([(650, Y1), (720, Y1)])
netlabel(720, Y1, 'MIC_SIG → A0', 'r')
res(580, Y1, 580, Y1 + 110, 'R4', '100k', 'r')
cap(650, Y1, 650, Y1 + 110, 'C3', '1 nF', side='r', note='C0G/NP0')
Y2 = Y1 + 150
L([(580, Y1 + 110), (580, Y2), (800, Y2)])
L([(650, Y1 + 110), (650, Y2)])
dot(650, Y2)
dot(720, Y2)
netlabel(780, Y2, 'MIC_REF → A1', 'r') if False else None
T(588, Y2 - 6, 'MID', 10.5, 'start', 'bold', NET)
netlabel(690, Y2 - 70, '3V3', 'l') if False else None
# MID divider R5/R6 + C4 (at x=690/750)
L([(720, Y2 - 64), (720, Y2 - 58)])
T(732, Y2 - 60, '3V3', 10.5, 'start', 'bold', NET)
L([(712, Y2 - 64), (728, Y2 - 64)], NET, 2)
res(720, Y2 - 58, 720, Y2, 'R5', '47k', 'l')
res(720, Y2, 720, Y2 + 66, 'R6', '47k', 'l')
gnd(720, Y2 + 66)
L([(770, Y2), (770, Y2 + 6)])
dot(770, Y2)
cap(770, Y2 + 6, 770, Y2 + 66, 'C4', '10 µF', True, 'r', 'elec./tant.')
gnd(770, Y2 + 66)
T(794, Y2 - 8, 'MIC_REF → A1', 10.5, 'middle', 'bold', NET)
# R7 / C5 bias sense
L([(330, Y1), (330, Y1 + 60)])
dot(330, Y1 + 60)
res(330, Y1 + 60, 420, Y1 + 60, 'R7', '100k', 'd')
dot(440, Y1 + 60)
L([(420, Y1 + 60), (470, Y1 + 60)])
netlabel(470, Y1 + 60, 'MIC_SENSE → A2', 'r')
cap(440, Y1 + 60, 440, Y1 + 130, 'C5', '100 nF', side='r')
gnd(440, Y1 + 130)
# MK1 KY-037-type mic module (capsule biased on the module, LM393 drives DO)
JX, JY = 250, Y1 + 150
Rc(JX - 70, JY - 12, 60, 112, '#f3f3ef', INK, 1.6, 3)
T(JX - 40, JY - 18, 'MK1  KY-037 module', 11, 'middle', 'bold')
for i, n in enumerate(('+', 'AO', 'G', 'DO')):
    y = JY + 6 + i * 26
    L([(JX - 10, y), (JX + 20, y)])
    T(JX - 14, y + 4, n, 9.5, 'end', 'bold')
# "+" up to MICVCC (the end of the R1 / C1 node)
L([(JX + 20, JY + 6), (JX + 40, JY + 6), (JX + 40, Y1 + 30), (230, Y1 + 30), (230, Y1)])
# AO = TIP node (C2, R7)
L([(JX + 20, JY + 32), (330, JY + 32), (330, Y1)])
dot(330, Y1 + 60)
# G to ground, DO not connected
L([(JX + 20, JY + 58), (JX + 64, JY + 58), (JX + 64, JY + 66)])
gnd(JX + 64, JY + 66)
nc(JX + 20, JY + 84)
T(JX + 30, JY + 88, 'NC', 9.5, 'start', 'bold', '#b00020')
T(32, JY - 30, 'electret capsule', 10, 'start', 'bold')
T(32, JY - 17, 'biased on the module;', 10, 'start')
T(32, JY - 4, 'LM393 only drives DO', 10, 'start')
T(32, JY + 9, '"+" = 3.3 V, never 5 V', 10, 'start', 'bold', NOTE)
for i, (s_, w_, c_) in enumerate((
        ('No X5R/X7R in the audio path (C1–C4): piezoelectric on a vibrating machine.', 'bold', NOTE),
        ('Circuit only (Input = Circuit): ~10x finer range than Direct. C5/C6 are DC-only (any ceramic).', 'normal', NOTE),
        ('R1 is 100 Ω: the module draws a few mA. R3 protects A0 from connect steps.', 'normal', '#444'),
        ('(module bias R + R3)·C3: anti-alias pole ≈ 14 kHz with a 10k bias resistor.', 'normal', '#444'),
        ('Sense A2: < 0.3 V not connected · 0.3–3.25 V module (best 1–3 V: trimmer).', 'normal', '#444'),
        ('Gain x4/x2/x1 = ±150/300/600 mV ≈ 118/124/130 dB SPL clip (−44 dBV/Pa).', 'normal', '#444'))):
    T(320, Y1 + 254 + i * 13, s_, 10, 'start', w_, c_)

# ============================================================ Nano U1
frame(862, 46, 316, 778, '3 · U1  Arduino Nano 33 BLE Sense')
BX, BY, BW = 965, 92, 120
LEFT = [('VIN', '', 'VIN'), ('+5V', 'VUSB jumper, NC', None), ('+3V3', 'output', '3V3'), ('GND', '', 'GND'),
        ('GND', '', 'GND'), ('AREF', '', None), ('A0', 'P0.04 AIN2', 'MIC_SIG'), ('A1', 'P0.05 AIN3', 'MIC_REF*'),
        ('A2', 'P0.30 AIN6', 'MIC_SENSE*'), ('A3', 'P0.29 PWM', 'TFT_BL'), ('A4', 'P0.31 SDA', 'SDA'),
        ('A5', 'P0.02 SCL', 'SCL'), ('A6', 'P0.28 AIN4', 'BATT_SENSE'), ('A7', 'P0.03 free', None), ('RESET', '', None)]
RIGHT = [('D0/TX', 'P1.03 free', None), ('D1/RX', 'P1.10 free', None), ('D2', 'P1.11', 'ENC_A'), ('D3', 'P1.12', 'ENC_B'),
         ('D4', 'P1.15', 'ENC_SW'), ('D5', 'P1.13', 'BUZZER*'), ('D6', 'P1.14', 'CHG_STAT*'), ('D7', 'P0.23', 'CHG_DONE*'),
         ('D8', 'P0.21', 'TFT_RST'), ('D9', 'P0.27', 'TFT_DC'), ('D10', 'P1.02', 'TFT_CS'), ('D11', 'P1.01 COPI', 'TFT_DIN'),
         ('D12', 'P1.08 CIPO free', None), ('D13', 'P0.13 SCK', 'TFT_CLK'), ('RESET', '', None)]
step = 44
Rc(BX, BY, BW, step * 15 + 6, '#fbfbf8', INK, 1.8, 4)
for i, (n, sub, net) in enumerate(LEFT):
    y = BY + 26 + i * step
    end = pin_l(BX, y, n, 16, sub if sub else None)
    if net == 'GND':
        L([end, (end[0] - 10, y), (end[0] - 10, y + 2)])
        gnd(end[0] - 10, y + 2)
    elif net:
        netlabel(end[0], y, net.rstrip('*'), 'l', opt=net.endswith('*'))
    else:
        nc(end[0], y)
for i, (n, sub, net) in enumerate(RIGHT):
    y = BY + 26 + i * step
    end = pin_r(BX + BW, y, n, 16, sub if sub else None)
    if net:
        o = net.endswith('*')
        netlabel(end[0], y, net.rstrip('*'), 'r', opt=o)
    else:
        nc(end[0], y)
T(BX + BW / 2, BY + step * 15 + 26, '* optional (A1/A2: mic circuit only)', 9.5, 'middle', 'normal', OPTC)
T(BX + BW / 2, BY + step * 15 + 40, 'D13 = SCK also drives the yellow LED', 9.5, 'middle', 'normal', OPTC)
T(BX + BW / 2, BY + step * 15 + 54, 'onboard: IMU, env. sensors, PDM mic', 9.5, 'middle', 'normal', '#444')

# ============================================================ I2C modules + encoder
frame(1188, 46, 404, 520, '4 · Modules (3.3 V only)')
# U2 KS0012
block(1330, 84, 130, 108, 'U2  Keyestudio KS0012 (ADXL345)', 'I²C only · SDO = GND → 0x53')
for i, (n, net) in enumerate((('3.3V', '3V3'), ('SDA', 'SDA'), ('SCL', 'SCL'), ('GND', 'GND'), ('+5V', None))):
    y = 102 + i * 20
    end = pin_l(1330, y, n, 22)
    if net == 'GND':
        L([end, (end[0] - 8, y), (end[0] - 8, y + 2)]); gnd(end[0] - 8, y + 2)
    elif net:
        netlabel(end[0], y, net, 'l')
    else:
        nc(end[0], y); T(end[0] - 10, y + 4, 'NC', 9.5, 'end', 'bold', '#b00020')
# U3 TFT (the "Nokia 5110" footprint module)
block(1330, 236, 130, 166, 'U3  1.44" TFT 128×128 (ST7735S)', 'SPI · labels may read CS / A0 / SDA / SCK / LED')
for i, (n, net) in enumerate((('RST', 'TFT_RST'), ('CE', 'TFT_CS'), ('DC', 'TFT_DC'), ('DIN', 'TFT_DIN'),
                              ('CLK', 'TFT_CLK'), ('VCC', '3V3'), ('BL', 'TFT_BL'), ('GND', 'GND'))):
    y = 252 + i * 20
    end = pin_l(1330, y, n, 22)
    if net == 'GND':
        L([end, (end[0] - 8, y), (end[0] - 8, y + 2)]); gnd(end[0] - 8, y + 2)
    else:
        netlabel(end[0], y, net, 'l')
T(1400, 312, 'BL = backlight,', 9.5, 'middle', 'normal', '#666')
T(1400, 324, 'fed via R11 100 Ω', 9.5, 'middle', 'bold', '#666')
T(1400, 336, '(PWM brightness)', 9.5, 'middle', 'normal', '#666')
# U4 KY-040
block(1330, 444, 200, 104, 'U4  KY-040 rotary encoder', None)
for i, (n, net) in enumerate((('CLK', 'ENC_A'), ('DT', 'ENC_B'), ('SW', 'ENC_SW'), ('+', '3V3'), ('GND', 'GND'))):
    y = 460 + i * 20
    end = pin_l(1330, y, n, 22)
    if net == 'GND':
        L([end, (end[0] - 8, y), (end[0] - 8, y + 2)]); gnd(end[0] - 8, y + 2)
    else:
        netlabel(end[0], y, net, 'l')
# internal pull-ups (dashed) inside U4
for (y, lab) in ((460, 'A'), (480, 'B')):
    L([(1372, y), (1420, y)], '#666', 1.1, '3 2')
T(1424, 464, '10k pull-ups to "+"', 9.5, 'start', 'normal', '#666')
T(1424, 476, 'on CLK and DT', 9.5, 'start', 'normal', '#666')
T(1424, 504, 'SW → GND, no pull-up:', 9.5, 'start', 'normal', '#666')
T(1424, 516, 'MCU INPUT_PULLUP', 9.5, 'start', 'normal', '#666')
T(1430, 560, '"+" to 3V3 only (never 5 V)', 10, 'middle', 'bold', NOTE)


# ============================================================ optional + SPI alternative
frame(1188, 574, 404, 412, '5 · Optional extras and the OLED alternative')
# buzzer
netlabel(1270, 616, 'BUZZER', 'l', opt=True)
res(1270, 616, 1340, 616, 'R10', '330 Ω', 'u')
L([(1340, 616), (1370, 616)])
Rc(1370, 604, 24, 24, 'none', INK, 1.6, 12)
T(1382, 620, 'BZ', 8.5, 'middle', 'bold')
T(1366, 606, '+', 11, 'end', 'bold')
L([(1394, 616), (1410, 616), (1410, 620)]); gnd(1410, 620)
T(1420, 612, 'BZ1 passive piezo', 10, 'start', 'bold'); T(1420, 625, '(optional)', 10, 'start', 'normal', '#444')
# charge status
T(1200, 668, 'Charge status (optional, enable Power > Charge pins):', 10.5, 'start', 'bold')
for i, (src, dst, ref) in enumerate((('CHRG (U5 pin 7)', 'CHG_STAT (D6)', 'D3'), ('STDBY (U5 pin 6)', 'CHG_DONE (D7)', 'D4'))):
    y = 698 + i * 40
    T(1200, y + 4, src, 10, 'start', 'bold')
    diode(1400, y, 1300, '', '', True, INK) if False else None
    # Schottky with cathode at the TP4056 pin (left), anode at the GPIO (right)
    cx = 1350
    L([(1300, y), (cx - 9, y)]); L([(cx + 9, y), (1400, y)])
    el.append(f'<path d="M {cx+9} {y-9} L {cx+9} {y+9} L {cx-9} {y} Z" fill="{INK}"/>')
    L([(cx - 9, y - 9), (cx - 9, y + 9)], INK, 2.2)
    L([(cx - 9, y - 9), (cx - 13, y - 9), (cx - 13, y - 6)], INK, 1.8)
    L([(cx - 9, y + 9), (cx - 5, y + 9), (cx - 5, y + 6)], INK, 1.8)
    T(cx, y - 13, f'{ref} BAT54 / 1N5817', 9.5, 'middle', 'bold')
    netlabel(1400, y, dst, 'r', opt=True)
T(1200, 770, 'GPIO with INPUT_PULLUP, active LOW. Never connect the 5 V LED pads directly.', 9.5, 'start', 'normal', '#444')
# charger diode
T(1200, 800, 'Run from the charger (optional):', 10.5, 'start', 'bold')
netlabel(1290, 836, '+5V_CHG', 'l', opt=True)
diode(1290, 836, 1400, 'D2', 'SS14 / 1N5817')
netlabel(1400, 836, 'VIN', 'r', opt=True)
T(1200, 866, 'With the charger plugged in the cell charges unloaded (clean C/10 end).', 9.5, 'start', 'normal', '#444')
T(1200, 879, 'But then S1 cannot switch the device off while the charger is in.', 9.5, 'start', 'normal', NOTE)
# OLED alternative
T(1200, 898, 'Display alternative: 1.3" OLED (SH1106 / SSD1306) instead of U3:', 10.5, 'start', 'bold')
T(1200, 913, 'VCC→3V3 · GND · SCL→SCL (A5) · SDA→SDA (A4), I²C 0x3C.', 10, 'start', 'normal')
T(1200, 927, 'An OLED that answers at boot is used; none = the TFT.', 10, 'start', 'normal')
T(1200, 941, 'Only with the OLED can an 8-pin GY-291 ADXL345 use SPI', 10, 'start', 'normal')
T(1200, 955, '(D10 CS, D11 COPI, D12 CIPO, D13 SCK, adxl.bus = SPI).', 10, 'start', 'normal')
T(1200, 972, 'The KS0012 only breaks out I²C.', 10, 'start', 'bold', NOTE)

# ============================================================ notes / title block
frame(20, 832, 1158, 154, '6 · Notes')
NOTES = ['3V3 is an OUTPUT of the Nano (MP2322 on Rev2) and powers every module; all I/O is 3.3 V and not 5 V tolerant.',
         'D1 is mandatory: the Nano feeds its own USB VBUS to VIN through an onboard Schottky (~4.7 V); without D1 that would charge the cell uncontrolled.',
         'TP4056 OUT+ is the same node as B+; the protection FETs are on the low side, so system GND must be OUT−. Switch S1 sits in the + line (OUT+).',
         'Rev1 boards (LSM9DS1, MPM3610 starts at ~3.9 V, spec 4.5 V min): use a 5 V boost module VBAT_SW → VIN instead of D1. Run 01_I2C_Scanner to identify.',
         'Leave the +5V (VUSB) solder jumpers SJ1/SJ5 open and do not cut the 3.3V pads. Battery firmware cut-off 3.40 V (DW01A trips at 2.4 V).',
         'I²C (A4/A5, 400 kHz) carries U2 (and the OLED alternative); the modules carry 4.7k pull-ups, add none. U3 is on SPI (8 MHz). Wire1 (onboard sensors) is separate.',
         'Designators match hardware/BOM.csv and hardware/wiring-diagram.svg. Net names in blue; ⏚ = system ground.']
for i, s in enumerate(NOTES):
    T(32, 868 + i * 16, f'{i+1}. {s}', 10.5, 'start', 'normal', '#222')

svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="{FONT}">',
       '<title>MachineMedic schematic</title>',
       '<desc>Power path (TP4056, switch, Schottky to VIN, battery divider on A6), KY-037 mic module front-end for the '
       'SAADC (A0/A1/A2), Nano 33 BLE Sense pin usage, KS0012 on I2C, 1.44 inch ST7735S TFT on SPI, KY-040, '
       'optional extras and the OLED alternative.</desc>',
       '<!-- SPDX-License-Identifier: MIT -->']
svg += el + ['</svg>']
with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write('\n'.join(svg) + '\n')
print('ok', len(el))
