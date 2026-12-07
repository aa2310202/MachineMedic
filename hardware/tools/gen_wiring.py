# Generates hardware/wiring-diagram.svg (breadboard-style pictorial).
# Usage (from the repo root):
#   python hardware/tools/gen_wiring.py hardware/wiring-diagram.svg
#   cp hardware/wiring-diagram.svg desktop/assets/wiring-diagram.svg
# The two copies must stay byte-identical (the desktop app shows the second).
# Pins and values must match firmware/MachineMedic/src/config/BoardConfig.h.
# Coordinates are hand-placed; crossings between wires are detected and drawn
# as hops automatically, and reported so the layout can be checked.
#
# SPDX-License-Identifier: MIT
import sys
from xml.sax.saxutils import escape

OUT = sys.argv[1]
W, H = 1700, 1150

RED, BLK, ORG, SIE = '#d62728', '#222222', '#f08c00', '#8c4a1c'
SDA, SCL, YEL, PUR, OPT = '#13803a', '#79b829', '#e0b000', '#7b3fb5', '#8a8a8a'
TFTC = '#0a8fa3'                                   # TFT display SPI lines
FONT = "Segoe UI, Helvetica Neue, Arial, sans-serif"

out = []          # svg elements in z-order (background first)
top = []          # drawn after wires (labels, pins)
wires = []        # (points, color, width, dash, name)

def T(x, y, s, size=11, anchor='start', weight='normal', fill='#222', rot=None, layer=None, italic=False, family=None):
    tr = f' transform="rotate({rot} {x} {y})"' if rot is not None else ''
    st = ' font-style="italic"' if italic else ''
    fam = f' font-family="{family}"' if family else ''
    (layer if layer is not None else top).append(
        f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" font-weight="{weight}" fill="{fill}"{st}{fam}{tr}>{escape(s)}</text>')

def R(x, y, w, h, fill, stroke='none', sw=1, rx=0, layer=None, extra=''):
    (layer if layer is not None else out).append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{extra}/>')

def C(x, y, r, fill, stroke='none', sw=1, layer=None):
    (layer if layer is not None else top).append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

def L(x1, y1, x2, y2, col, sw=1, dash=None, layer=None):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    (layer if layer is not None else out).append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{col}" stroke-width="{sw}"{d}/>')

def wire(pts, col, w=3.4, dash=None, name=''):
    wires.append((pts, col, w, dash, name))

def dot(x, y, col):
    C(x, y, 4.2, col, '#ffffff', 1.2)

def tag(x, y, s, col, anchor='start', size=10):
    # small rounded label in the wire colour
    wch = 6.2 * len(s) * size / 10 + 8
    x0 = x if anchor == 'start' else (x - wch if anchor == 'end' else x - wch / 2)
    top.append(f'<rect x="{x0:.1f}" y="{y-9}" width="{wch:.1f}" height="14" rx="3" fill="#ffffff" stroke="{col}" stroke-width="1.3"/>')
    T(x0 + wch / 2, y + 2, s, size, 'middle', 'bold', col if col != YEL else '#8a6d00')

def vtag(x, yc, s, col, size=10):
    # tag rotated -90 deg, centred on a vertical wire at (x, yc)
    wch = 6.2 * len(s) * size / 10 + 8
    fc = col if col != YEL else '#8a6d00'
    top.append(f'<g transform="rotate(-90 {x} {yc})"><rect x="{x-wch/2:.1f}" y="{yc-7}" width="{wch:.1f}" height="14" rx="3" '
               f'fill="#ffffff" stroke="{col}" stroke-width="1.3"/>'
               f'<text x="{x}" y="{yc+4}" font-size="{size}" text-anchor="middle" font-weight="bold" '
               f'fill="{fc}">{escape(s)}</text></g>')

def panel(x, y, w, h, title, sub=None, fill='#ffffff', stroke='#b9b4a7'):
    R(x, y, w, h, fill, stroke, 1.2, 8)
    T(x + 10, y + 18, title, 13, 'start', 'bold', '#333', layer=out)
    if sub:
        T(x + 10, y + 33, sub, 10.5, 'start', 'normal', '#555', layer=out)

# ---------------------------------------------------------------- components
LEAD = '#9a9a9a'

def lead(x1, y1, x2, y2):
    # Component leads: drawn under the body so every part visibly touches the
    # wire ends at (x1,y1)/(x2,y2) - without them parts look unconnected.
    top.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{LEAD}" stroke-width="2" stroke-linecap="round"/>')

def resistor(x1, y1, x2, y2, label, val, lpos='r'):
    """axis-aligned resistor between (x1,y1) and (x2,y2); body centred."""
    vert = x1 == x2
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    lead(x1, y1, x2, y2)
    if vert:
        R(cx - 7, cy - 24, 14, 48, '#e9d4a7', '#8d7650', 1, 6, layer=top)
        for i, c in enumerate(['#8b5a2b', '#222', '#d62728']):
            R(cx - 7, cy - 16 + i * 8, 14, 3, c, layer=top)
        R(cx - 7, cy + 13, 14, 3, '#c9a227', layer=top)
        tx = cx + 12 if lpos == 'r' else cx - 12
        a = 'start' if lpos == 'r' else 'end'
        T(tx, cy - 2, label, 10.5, a, 'bold', '#333')
        T(tx, cy + 11, val, 10.5, a, 'normal', '#333')
    else:
        R(cx - 24, cy - 7, 48, 14, '#e9d4a7', '#8d7650', 1, 6, layer=top)
        for i, c in enumerate(['#8b5a2b', '#222', '#d62728']):
            R(cx - 16 + i * 8, cy - 7, 3, 14, c, layer=top)
        R(cx + 13, cy - 7, 3, 14, '#c9a227', layer=top)
        ty = cy - 12 if lpos == 'u' else cy + 22
        T(cx, ty, f'{label} {val}', 10.5, 'middle', 'bold', '#333')

def cap(x1, y1, x2, y2, label, val, kind, lpos='r'):
    """kind: film | c0g | cer | elec (elec: + at (x1,y1))."""
    vert = x1 == x2
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    lead(x1, y1, x2, y2)
    if kind == 'elec':
        if vert:
            R(cx - 11, cy - 20, 22, 40, '#2f5fa8', '#1d3c6e', 1, 5, layer=top)
            sy = cy + 10 if y2 > y1 else cy - 20        # minus stripe at the (x2,y2) end
            R(cx - 11, sy, 22, 10, '#c9d3e6', layer=top)
            T(cx, sy + 8, '−', 10, 'middle', 'bold', '#1d3c6e')
            T(cx, (cy - 8 if y2 > y1 else cy + 14), '+', 11, 'middle', 'bold', '#ffffff')
        else:
            R(cx - 20, cy - 11, 40, 22, '#2f5fa8', '#1d3c6e', 1, 5, layer=top)
    elif kind == 'film':
        if vert:
            R(cx - 9, cy - 18, 18, 36, '#e8c93a', '#9c8420', 1, 3, layer=top)
        else:
            R(cx - 18, cy - 10, 36, 20, '#e8c93a', '#9c8420', 1, 3, layer=top)
            T(cx, cy + 4, 'FILM', 8, 'middle', 'bold', '#6b5a10')
    elif kind == 'c0g':
        if vert:
            R(cx - 8, cy - 11, 16, 22, '#d9a35b', '#8f6328', 1, 7, layer=top)
        else:
            R(cx - 11, cy - 8, 22, 16, '#d9a35b', '#8f6328', 1, 7, layer=top)
    else:
        if vert:
            R(cx - 8, cy - 11, 16, 22, '#e3c060', '#9a7d22', 1, 7, layer=top)
        else:
            R(cx - 11, cy - 8, 22, 16, '#e3c060', '#9a7d22', 1, 7, layer=top)
    if vert:
        tx = cx + 15 if lpos == 'r' else cx - 15
        a = 'start' if lpos == 'r' else 'end'
        T(tx, cy - 2, label, 10.5, a, 'bold', '#333')
        T(tx, cy + 11, val, 10.5, a, 'normal', '#333')
    else:
        T(cx, cy + (24 if lpos != 'u' else -14), f'{label} {val}', 10.5, 'middle', 'bold', '#333')

def diode(x1, y, x2, label, sub):
    """horizontal Schottky, anode at x2 (right), cathode stripe at x1 (left)."""
    cx = (x1 + x2) / 2
    R(cx - 22, y - 8, 44, 16, '#2b2b2b', '#000', 1, 3, layer=top)
    R(cx - 18, y - 8, 6, 16, '#d8d8d8', layer=top)      # cathode stripe (left)
    T(cx, y - 13, label, 10.5, 'middle', 'bold', '#333')
    T(cx, y + 22, sub, 9.5, 'middle', 'normal', '#333')

def header_pin(x, y, label, lab_side, col='#c8a24a', size=10):
    C(x, y, 5, '#d8d8d8', '#666', 1)
    C(x, y, 2.2, '#444')
    if lab_side == 'u':
        T(x, y - 10, label, size, 'middle', 'bold', '#222')
    elif lab_side == 'd':
        T(x, y + 19, label, size, 'middle', 'bold', '#222')

# ================================================================ background
out.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="#fbfaf6"/>')
T(20, 34, 'MachineMedic — breadboard wiring', 24, 'start', 'bold', '#1d1d1d', layer=out)
T(452, 33, 'Nano 33 BLE Sense (Rev2) · top view, USB left · all logic is 3.3 V · '
   'pin map = firmware/MachineMedic/src/config/BoardConfig.h', 12.5, 'start', 'normal', '#444', layer=out)
T(20, 54, 'Wire every module by the labels PRINTED on its board (pin orders differ between vendors). '
   'Build and test step by step with docs/bring-up.md before you assemble the case.', 12, 'start', 'normal', '#7a2e00', layer=out)

# ---------------------------------------------------------------- rails
def rail_strip(x1, x2, y1, y2, lines):
    R(x1, y1, x2 - x1, y2 - y1, '#efece4', '#c9c3b4', 1, 4)
    for (y, col, name) in lines:
        L(x1 + 4, y, x2 - 4, y, col, 2.6)
        for xx in range(int(x1) + 14, int(x2) - 6, 16):
            out.append(f'<rect x="{xx-2}" y="{y-2}" width="4" height="4" fill="#9b9586" opacity="0.55"/>')
    return

# top rails (GND outer, 3V3 inner) and bottom rails (3V3 inner, GND outer)
rail_strip(120, 1040, 214, 258, [(226, BLK, 'GND'), (246, RED, '3V3')])
T(130, 212, 'top rails:  GND (black) · +3V3 (red)', 10, 'start', 'bold', '#555', layer=out)
rail_strip(30, 1345, 1078, 1122, [(1090, RED, '3V3'), (1110, BLK, 'GND')])
rail_strip(770, 1345, 1000, 1040, [(1010, SDA, 'SDA'), (1030, SCL, 'SCL')])
T(1340, 1137, 'bottom rails:  +3V3 (red) · GND (black)  — the top and bottom rails are joined on the left edge', 10, 'end', 'bold', '#555', layer=out)
T(1032, 1060, 'I²C rows: SDA ← A4 · SCL ← A5', 10, 'start', 'bold', '#555', layer=out)
for (x, y, s, c) in [(36, 1094, '+3V3', RED), (36, 1114, 'GND', BLK)]:
    pass

# ================================================================ Nano 33 BLE Sense
P0, PITCH, YT, YB = 560, 32, 300, 492
def px(i): return P0 + PITCH * i
TOP_PINS = ['D12', 'D11', 'D10', 'D9', 'D8', 'D7', 'D6', 'D5', 'D4', 'D3', 'D2', 'GND', 'RST', 'RX', 'TX']
BOT_PINS = ['D13', '3V3', 'AREF', 'A0', 'A1', 'A2', 'A3', 'A4', 'A5', 'A6', 'A7', '+5V', 'RST', 'GND', 'VIN']
NX = {('t', n): px(i) for i, n in enumerate(TOP_PINS)}
NX.update({('b', n): px(i) for i, n in enumerate(BOT_PINS)})

R(512, 284, 544, 224, '#0f7f8a', '#0a5a62', 2, 10)                     # PCB
R(490, 366, 50, 60, '#b8bcc0', '#6d7277', 1.5, 4)                       # micro-USB
T(519, 396, 'USB', 10, 'middle', 'bold', '#444', rot=-90, layer=out)
R(900, 330, 132, 132, '#c9ccd0', '#8e9399', 1.5, 3)                     # NINA-B306
T(966, 392, 'NINA-B306', 11, 'middle', 'bold', '#444', layer=out)
T(966, 407, '(nRF52840)', 10, 'middle', 'normal', '#444', layer=out)
R(1034, 330, 16, 132, '#6a8f3d', layer=out)                              # antenna area
T(1043, 396, 'antenna', 9, 'middle', 'normal', '#ffffff', rot=90, layer=out)
R(548, 350, 30, 20, '#f1f1f1', '#777', 1, 3)                             # RGB LED
T(563, 384, 'RGB', 8.5, 'middle', 'normal', '#e8f6f7', layer=out)
R(596, 352, 28, 28, '#2b2b2b', layer=out)
T(610, 394, 'IMU', 8.5, 'middle', 'normal', '#e8f6f7', layer=out)
R(640, 352, 24, 16, '#bfbfbf', '#666', 1, 2)
T(652, 382, 'PDM', 8.5, 'middle', 'normal', '#e8f6f7', layer=out)
T(652, 393, 'mic', 8.5, 'middle', 'normal', '#e8f6f7', layer=out)
T(782, 384, 'Arduino Nano 33 BLE Sense', 13, 'middle', 'bold', '#ffffff', layer=out)
T(782, 400, 'TOP VIEW · USB on the left', 10, 'middle', 'normal', '#d7f0f2', layer=out)
T(782, 414, 'Rev1 and Rev2: same pinout', 10, 'middle', 'normal', '#d7f0f2', layer=out)

USED = {('t', 'D4'): YEL, ('t', 'D3'): YEL, ('t', 'D2'): YEL, ('t', 'GND'): BLK,
        ('b', '3V3'): RED, ('b', 'A0'): PUR, ('b', 'A4'): SDA,
        ('b', 'A5'): SCL, ('b', 'A6'): SIE, ('b', 'GND'): BLK, ('b', 'VIN'): ORG,
        ('t', 'D8'): TFTC, ('t', 'D9'): TFTC, ('t', 'D10'): TFTC, ('t', 'D11'): TFTC,
        ('b', 'D13'): TFTC, ('b', 'A3'): TFTC}
OPTP = {('t', 'D5'), ('t', 'D6'), ('t', 'D7')}
for row, names, y in (('t', TOP_PINS, YT), ('b', BOT_PINS, YB)):
    for i, n in enumerate(names):
        x = px(i)
        col = USED.get((row, n))
        if col:
            C(x, y, 7.5, col, '#ffffff', 1.5)
        elif (row, n) in OPTP:
            C(x, y, 7, '#ffffff', OPT, 2)
        else:
            C(x, y, 6.5, '#d9c27a', '#7d6a2e', 1)
        C(x, y, 2.4, '#3a3a3a')
        ly = y + 22 if row == 't' else y - 14
        T(x, ly, n, 10, 'middle', 'bold', '#ffffff', layer=top)
# the TFT signal on each of its Nano pins (above the top row, below the bottom row)
for (row, n, sig) in (('t', 'D11', 'DIN'), ('t', 'D10', 'CE'), ('t', 'D9', 'DC'), ('t', 'D8', 'RST'),
                      ('b', 'D13', 'CLK'), ('b', 'A3', 'BL')):
    T(NX[row, n], 277 if row == 't' else 541, sig, 10, 'middle', 'bold', TFTC, layer=top)

# ================================================================ power rails feed
wire([(NX['b', '3V3'], YB), (NX['b', '3V3'], 520), (20, 520)], RED, name='3V3 pin')
wire([(120, 246), (20, 246), (20, 1090), (30, 1090)], RED, name='3V3 jumper')
wire([(120, 226), (10, 226), (10, 1110), (30, 1110)], BLK, name='GND jumper')
wire([(NX['t', 'GND'], YT), (NX['t', 'GND'], 226)], BLK, name='top GND')
dot(20, 520, RED); dot(120, 246, RED); dot(120, 226, BLK); dot(30, 1090, RED); dot(30, 1110, BLK)
dot(NX['t', 'GND'], 226, BLK)
tag(300, 520, '3V3 pin → rails', RED, 'middle')

# ================================================================ KY-040 encoder (top)
R(732, 72, 176, 124, '#1f5fa0', '#163f6a', 1.5, 6)
C(820, 122, 36, '#b4b7bb', '#666', 2, layer=out)
C(820, 122, 13, '#8a8e93', '#555', 1.5, layer=out)
R(816, 104, 8, 22, '#6e7277', layer=out)
T(744, 90, 'KY-040', 12, 'start', 'bold', '#ffffff', layer=out)
T(744, 104, 'rotary', 9.5, 'start', 'normal', '#d6e6f5', layer=out)
T(744, 116, 'encoder', 9.5, 'start', 'normal', '#d6e6f5', layer=out)
ENC = [('GND', 752, BLK, 226), ('+', 784, RED, 246), ('SW', 816, YEL, YT), ('DT', 848, YEL, YT), ('CLK', 880, YEL, YT)]
for (n, x, col, yend) in ENC:
    C(x, 190, 5, '#d8d8d8', '#666', 1)
    T(x, 182, n, 10, 'middle', 'bold', '#ffffff')
    wire([(x, 196), (x, yend)], col, name='enc ' + n)
    if yend in (226, 246):
        dot(x, yend, col)
for i, (s_, c_, w_) in enumerate((('+ → 3V3 (never 5 V)', RED, 'bold'), ('SW: internal pull-up', '#333', 'normal'),
        ('CLK→D2 DT→D3 SW→D4', '#333', 'normal'), ('wrong direction? →', '#333', 'normal'),
        ('Input > Reverse', '#333', 'normal'), ('pin order may differ:', '#7a2e00', 'normal'),
        ('use the printed labels', '#7a2e00', 'normal'))):
    T(916, 90 + i * 14, s_, 10, 'start', w_, c_, layer=out)
for (n, x) in (('CLK', 880), ('DT', 848), ('SW', 816)):
    T(x + 4, 276, n, 9, 'start', 'bold', '#8a6d00', rot=-90)

# ================================================================ Optional extras (top-left)
panel(20, 66, 690, 136, 'Optional extras (firmware ignores them until enabled)', None, '#ffffff')
# (a) buzzer on D5
T(32, 104, 'Buzzer (passive piezo)', 11, 'start', 'bold', '#333', layer=out)
tag(32, 128, 'D5', OPT)
L(56, 128, 96, 128, OPT, 3, '7 4')
R(96, 121, 34, 14, '#e9d4a7', '#8d7650', 1, 5, layer=out); T(113, 150, '330 Ω', 9.5, 'middle', 'normal', '#333', layer=out)
L(130, 128, 154, 128, OPT, 3, '7 4')
C(174, 128, 18, '#2b2b2b', '#000', 1, layer=out); T(174, 132, 'BZ', 9, 'middle', 'bold', '#fff', layer=out)
L(192, 128, 214, 128, BLK, 3, '7 4'); tag(216, 128, 'GND', BLK)
T(32, 176, 'Alarms > Buzzer = on', 10, 'start', 'normal', '#555', layer=out)
T(32, 190, 'PWM tone on D5 (P1.13)', 10, 'start', 'normal', '#555', layer=out)
# (b) charge status
T(270, 104, 'Charge status → display', 11, 'start', 'bold', '#333', layer=out)
for i, (pad, pin) in enumerate((('CHRG (IC pin 7)', 'D6'), ('STDBY (IC pin 6)', 'D7'))):
    y = 124 + i * 26
    T(270, y + 4, 'TP4056 ' + pad, 10, 'start', 'normal', '#333', layer=out)
    L(388, y, 470, y, OPT, 3, '7 4')
    # Schottky symbol: cathode bar at the TP4056 side (left), triangle pointing left
    out.append(f'<path d="M 418 {y-7} L 418 {y+7} M 420 {y} L 434 {y-7} L 434 {y+7} Z" stroke="#333" stroke-width="1.6" fill="#333"/>')
    tag(472, y, pin, OPT)
T(270, 176, 'Schottky (BAT54/1N5817), cathode at the TP4056', 10, 'start', 'normal', '#555', layer=out)
T(270, 190, 'INPUT_PULLUP, active LOW · Power > Charge pins = on', 10, 'start', 'normal', '#555', layer=out)
# (c) run from charger
T(530, 104, 'Run from the charger', 11, 'start', 'bold', '#333', layer=out)
T(530, 128, 'TP4056 IN+ (5 V)', 10, 'start', 'normal', '#333', layer=out)
L(530, 146, 640, 146, OPT, 3, '7 4')
out.append('<path d="M 594 139 L 594 153 M 592 146 L 578 139 L 578 153 Z" stroke="#333" stroke-width="1.6" fill="#333"/>')
tag(642, 146, 'VIN', OPT)
T(530, 176, '2nd SS14: cathode at VIN.', 10, 'start', 'normal', '#555', layer=out)
T(530, 190, 'Cell then charges unloaded.', 10, 'start', 'normal', '#555', layer=out)

# ================================================================ TFT display (left)
panel(30, 270, 450, 236, 'Display: 1.44" colour TFT 128×128 (ST7735S, SPI)',
      'the "Nokia 5110" footprint module · write-only: the picture is the test · VCC 3V3', '#ffffff')
R(48, 318, 96, 176, '#b3202a', '#7a141b', 1.5, 6, layer=out)              # red PCB
R(56, 334, 80, 80, '#101820', '#3a4654', 1, 2, layer=out)                  # glass
for i, c_ in enumerate(('#f0503c', '#5fd068', '#4f8cf0')):                 # colour bars
    R(64, 350 + i * 18, 64, 12, c_, layer=out)
T(96, 432, '1.44" TFT', 9.5, 'middle', 'bold', '#ffe6e6', layer=out)
T(96, 446, 'ST7735S', 9.5, 'middle', 'normal', '#ffe6e6', layer=out)
TFT = [('RST', '→ D8', TFTC), ('CE', '→ D10', TFTC), ('DC', '→ D9', TFTC), ('DIN', '→ D11 (COPI)', TFTC),
       ('CLK', '→ D13 (SCK)', TFTC), ('VCC', '→ 3V3', RED), ('BL', '→ R11 100 Ω → A3', TFTC), ('GND', '→ GND', BLK)]
for i, (pn, dst, col) in enumerate(TFT):
    y = 330 + i * 21
    C(144, y, 4.5, '#d8d8d8', '#666', 1, layer=out)
    T(138, y + 4, pn, 9.5, 'end', 'bold', '#ffffff', layer=out)
    L(150, y, 196, y, col, 3)
    T(202, y + 4, dst, 10.5, 'start', 'bold', col, layer=out)
for i, (s_, c_, w_) in enumerate((('Other labels on the board:', '#333', 'bold'),
        ('CS = CE · A0 / RS = DC', '#333', 'normal'), ('SDA = DIN · SCK = CLK', '#333', 'normal'),
        ('LED = BL', '#333', 'normal'), ('Wire by the PRINTED labels.', '#7a2e00', 'bold'),
        ('The ADXL345 must use I²C', '#7a2e00', 'normal'), ('(the KS0012 always does).', '#7a2e00', 'normal'),
        ('D13 = SCK also drives the', '#333', 'normal'), ('yellow LED: it flickers.', '#333', 'normal'),
        ('Wrong picture? Hold the knob', '#333', 'normal'), ('at power-on: next variant.', '#333', 'normal'),
        ('test: 02b_TFT_Test', '#333', 'normal'))):
    T(300, 336 + i * 14, s_, 10, 'start', w_, c_, layer=out)

# ================================================================ Mic module, direct (bottom-left)
panel(40, 560, 712, 510, 'External microphone: KY-037 module, straight to the Nano',
      'Sensors ▸ External mic ▸ Input = Direct (the default): A0 read single-ended, range set automatically', '#fffdf8')
xa0 = NX['b', 'A0']
MY = 680                                                          # the module's pin row
# module (red PCB), pins on its top edge: + DO AO G (wire by the printed labels)
R(560, MY, 170, 84, '#b3202a', '#7a141b', 1.5, 6)
C(700, MY + 50, 17, '#9aa0a6', '#555', 1.5, layer=top)            # electret capsule
C(700, MY + 50, 11, '#2b2b2b', layer=top)
R(580, MY + 36, 22, 22, '#1f5fa0', '#163f6a', 1, 2, layer=top)    # trimmer
T(640, MY + 52, 'KY-037', 11, 'middle', 'bold', '#ffffff')
T(640, MY + 66, 'mic module', 9, 'middle', 'normal', '#ffe6e6')
MP = [('+', 580), ('DO', 620), ('AO', xa0), ('G', 712)]
for (n, x) in MP:
    C(x, MY, 5, '#d8d8d8', '#666', 1)
    T(x, MY + 22, n, 10, 'middle', 'bold', '#ffffff')
# noise filter: 3V3 -> R1 -> module "+", C1 across "+"/G at the module;
#               AO -> R3 -> A0, C3 from A0 to GND at the Nano's pin
wire([(580, 520), (580, 572)], RED, name='3V3 to R1')
resistor(580, 572, 580, 628, 'R1', '100 Ω', lpos='l')
wire([(580, 628), (580, MY)], RED, name='module +')
wire([(580, 650), (540, 650), (540, 800), (620, 800)], RED, name='C1 +')
cap(620, 800, 620, 860, 'C1', '10 µF', 'elec', lpos='r')
wire([(620, 860), (742, 860)], BLK, name='C1 -')
dot(580, 520, RED); dot(580, 650, RED); dot(742, 860, BLK)
wire([(xa0, YB), (xa0, 584)], PUR, name='A0')
resistor(xa0, 584, xa0, 644, 'R3', '1 kΩ', lpos='l')
wire([(xa0, 644), (xa0, MY)], PUR, name='module AO')
wire([(xa0, 548), (712, 548)], PUR, name='C3 top')
cap(712, 548, 712, 610, 'C3', '1 nF', 'c0g', lpos='l')
wire([(712, 610), (712, 664)], BLK, name='C3 GND')
wire([(712, MY), (712, 664), (742, 664), (742, 1110)], BLK, name='module G')
dot(xa0, 548, PUR); dot(712, 664, BLK); dot(742, 1110, BLK)
L(620, MY - 4, 620, MY - 24, OPT, 2, '3 3', layer=top); T(626, MY - 20, 'NC', 10, 'start', 'bold', OPT)
vtag(xa0, 520, 'A0', PUR)
for i, (s_, c_, w_) in enumerate((
        ('Wiring (Input = Direct), by the labels printed on the module:', '#222', 'bold'),
        ('"+"  → R1 100 Ω → 3V3   (3.3 V, never 5 V: sold as a 5 V module)', RED, 'bold'),
        ('"G"  → GND', '#222', 'normal'),
        ('"AO" → R3 1 kΩ → A0', PUR, 'bold'),
        ('"DO" → nothing', '#222', 'normal'),
        ('C1 10 µF: + leg on "+", − leg on "G", soldered AT the module.', '#222', 'normal'),
        ('C3 1 nF ceramic: from A0 to GND, AT the A0 pin of the Nano.', '#222', 'normal'),
        ('', '#222', 'normal'),
        ('Why these 4 parts: AO has no filter. Fast noise on 3V3 and on AO', '#7a2e00', 'bold'),
        ('folds into the audio band when sampled and buries the sound in hiss.', '#7a2e00', 'normal'),
        ('R1 + C1 clean the supply of the module, R3 + C3 stop it before A0.', '#7a2e00', 'normal'),
        ('Four bare wires still work, but are far noisier.', '#7a2e00', 'normal'),
        ('', '#222', 'normal'),
        ('Trimmer: AO DC at about 1–1.5 V (a lower level gives a finer range).', '#222', 'bold'),
        ('The DO LED must stay fully OFF: a flickering comparator adds noise.', '#222', 'normal'),
        ('On short leads (≤ 20 cm, AO twisted with G), NOT on the case.', '#222', 'normal'),
        ('Detection: A0 with the SAADC pull-down: < 0.3 V = not connected.', '#222', 'normal'),
        ('test: 05_ExternalMic_Test (MIC_DIRECT 1): a few counts RMS when quiet', '#555', 'normal'),
        ('', '#222', 'normal'),
        ('Optional, about 10x finer: the full mic circuit on A0/A1/A2 (adds', '#555', 'bold'),
        ('C2 1 µF film, R4 100k, R5/R6 47k, C4 10 µF, R7 100k, C5 100 nF; C3 to MID),', '#555', 'normal'),
        ('Input = Circuit: see schematic.svg section 2 and hardware/README §5.2.', '#555', 'normal'))):
    T(60, 632 + i * 18, s_, 11, 'start', w_, c_)

# ================================================================ I2C modules (bottom-middle)
xa4, xa5, xa6 = NX['b', 'A4'], NX['b', 'A5'], NX['b', 'A6']
wire([(xa4, YB), (xa4, 1010)], SDA, name='A4 lane')
wire([(xa5, YB), (xa5, 1030)], SCL, name='A5 lane')
dot(xa4, 1010, SDA); dot(xa5, 1030, SCL)
vtag(xa4, 650, 'A4 = SDA', SDA); vtag(xa5, 720, 'A5 = SCL', SCL)
# KS0012
R(856, 790, 184, 140, '#1c4f9c', '#123468', 1.5, 6)
R(930, 820, 30, 30, '#1b1b1b', layer=out)
T(945, 866, 'ADXL345', 10, 'middle', 'bold', '#ffffff', layer=out)
T(868, 808, 'Keyestudio KS0012', 11, 'start', 'bold', '#ffffff', layer=out)
T(868, 886, 'I²C only · address 0x53', 9.5, 'start', 'normal', '#dbe6f7', layer=out)
T(868, 900, 'Z ⊥ board = through the nut', 9.5, 'start', 'normal', '#dbe6f7', layer=out)
C(1018, 836, 9, '#fbfaf6', '#9fb3d6', 1.5, layer=out)        # mounting hole
KS = [('3.3V', 880, RED, 1090), ('SDA', 912, SDA, 1010), ('SCL', 944, SCL, 1030), ('GND', 976, BLK, 1110), ('+5V', 1008, None, None)]
for (n, x, col, yend) in KS:
    C(x, 930, 5, '#d8d8d8', '#666', 1)
    T(x, 922, n, 9.5, 'middle', 'bold', '#ffffff')
    if col:
        wire([(x, 935), (x, yend)], col, name='KS ' + n)
        dot(x, yend, col)
L(1008, 935, 1008, 960, OPT, 2, '3 3', layer=top)
T(1008, 974, 'NC', 10, 'middle', 'bold', '#b00020')
T(856, 664, 'ADXL345 module (accelerometer)', 12, 'start', 'bold', '#222', layer=out)
T(856, 680, '"3.3V" → 3V3 rail · "+5V" stays EMPTY', 10.5, 'start', 'bold', RED, layer=out)
T(856, 695, 'Mount it rigidly on the measuring nut', 10.5, 'start', 'normal', '#333', layer=out)
T(856, 709, '(bolt + epoxy): Z = perpendicular to', 10.5, 'start', 'normal', '#333', layer=out)
T(856, 723, 'the nut face, X along the shaft -', 10.5, 'start', 'normal', '#333', layer=out)
T(856, 737, 'mark X on the case. Strain-relieve', 10.5, 'start', 'normal', '#333', layer=out)
T(856, 751, 'the 4-wire cable. test: 04_ADXL345', 10.5, 'start', 'normal', '#333', layer=out)
# OLED: the alternative display, wired INSTEAD of the TFT (drawn rotated 180°, header at the bottom)
R(1092, 772, 236, 168, '#1a1a1a', '#000', 1.5, 6)
R(1104, 782, 212, 100, '#0b1d33', '#2b3b52', 1, 2)
for i in range(5):
    R(1116, 796 + i * 16, 60 + (i * 37) % 120, 6, '#5fc4ff', layer=out)
T(1210, 900, 'alternative: 1.3" OLED 128×64 · 0x3C', 9, 'middle', 'normal', '#cccccc', layer=out)
OL = [('SDA', 1160, SDA, 1010), ('SCL', 1192, SCL, 1030), ('VCC', 1224, RED, 1090), ('GND', 1256, BLK, 1110)]
for (n, x, col, yend) in OL:
    C(x, 940, 5, '#d8d8d8', '#666', 1)
    T(x, 928, n, 9.5, 'middle', 'bold', '#ffffff')
    wire([(x, 945), (x, yend)], col, dash='7 4', name='OLED ' + n)
    dot(x, yend, col)
# OLED pin-order callout
R(1092, 646, 236, 118, '#fff4d6', '#e0a000', 2, 6)
T(1102, 664, 'Alternative: 1.3" OLED on I²C', 12, 'start', 'bold', '#8a4b00', layer=out)
T(1102, 681, 'INSTEAD of the TFT (dashed wires).', 10.5, 'start', 'bold', '#333', layer=out)
T(1102, 697, 'Pin order varies (GND VCC SCL SDA or', 10.5, 'start', 'normal', '#333', layer=out)
T(1102, 711, 'VCC GND ...): wire by the PRINTED labels,', 10.5, 'start', 'normal', '#333', layer=out)
T(1102, 725, 'VCC → 3V3. Found at boot = used.', 10.5, 'start', 'normal', '#333', layer=out)
T(1102, 741, '(drawn rotated 180°: header at the bottom)', 9.5, 'start', 'normal', '#666', layer=out)
T(1102, 755, 'test: 01_I2C_Scanner, 02_OLED_Test', 9.5, 'start', 'normal', '#666', layer=out)

# ================================================================ Power (right)
panel(1080, 66, 266, 560, 'Power (Rev2): Li-ion + TP4056', None, '#fffaf2')
xvin, xgnd = NX['b', 'VIN'], NX['b', 'GND']
YD = 165                                   # D1 / VBAT_SW row
XS = 1206                                  # VBAT_SW junction where the A6 sense wire taps off
wire([(xvin, YB), (xvin, 514), (1066, 514), (1066, YD), (1098, YD)], ORG, w=3.8, name='VIN')
wire([(xgnd, YB), (xgnd, 540), (1188, 540)], BLK, w=3.8, name='GND to OUT-')
wire([(xa6, YB), (xa6, 600), (1226, 600)], SIE, name='A6 sense')
tag(1016, 540, 'GND', BLK, 'middle'); tag(960, 600, 'A6 battery sense', SIE, 'middle')
diode(1098, YD, 1150, '', '')
T(1086, YD - 30, 'D1 Schottky', 10.5, 'start', 'bold', '#333')
T(1086, YD - 16, 'SS14 / 1N5817', 10, 'start', 'normal', '#333')
T(1086, YD + 23, 'stripe → VIN', 9.5, 'start', 'normal', '#333')
T(1086, YD + 36, 'MANDATORY', 10, 'start', 'bold', '#b00020')
# slide switch S1 (SPDT used as on/off: COM = middle pin, one outer throw)
R(1226, 112, 96, 40, '#3d3d3d', '#111', 1.5, 4)
R(1232, 118, 22, 13, '#e6e6e6', layer=top)                       # actuator
T(1290, 124, 'S1 power', 8.5, 'middle', 'bold', '#ffffff')
T(1290, 135, 'switch', 8.5, 'middle', 'normal', '#dddddd')
for (x, n) in ((1246, 'ON'), (1272, 'COM'), (1298, 'nc')):
    C(x, 156, 4.5, '#d8d8d8', '#666', 1)
    T(x, 148, n, 7.5, 'middle', 'bold', '#ffffff')
wire([(1150, YD), (1246, YD), (1246, 160)], ORG, w=3.8, name='VBAT_SW-S1')
dot(XS, YD, ORG)
T(XS + 6, YD + 18, 'VBAT_SW', 10, 'start', 'bold', ORG)
wire([(1272, 160), (1272, 215), (1168, 215), (1168, 262), (1182, 262)], ORG, w=3.8, name='S1-OUT+')
T(1180, 208, 'OUT+ (= B+)', 9.5, 'start', 'bold', ORG)
# TP4056 module (pads OUT+ B+ B- OUT- at the end opposite the USB-C socket)
R(1182, 246, 128, 98, '#1d3f8a', '#132b5e', 1.5, 5)
R(1296, 276, 22, 36, '#b8bcc0', '#6d7277', 1.5, 3)
T(1250, 290, 'TP4056', 11, 'middle', 'bold', '#ffffff', layer=out)
T(1250, 303, 'USB-C', 9, 'middle', 'normal', '#cfdaf2', layer=out)
T(1250, 315, 'charger +', 9, 'middle', 'normal', '#cfdaf2', layer=out)
T(1250, 327, 'DW01A', 9, 'middle', 'normal', '#cfdaf2', layer=out)
for (n, y) in (('OUT+', 262), ('B+', 284), ('B−', 306), ('OUT−', 328)):
    R(1182, y - 5, 14, 10, '#d9b54a', '#8a6d1a', 1, layer=top)
    T(1200, y + 4, n, 9, 'start', 'bold', '#ffffff')
for (n, y) in (('IN+', 258), ('IN−', 335)):                       # charger input pads (unused)
    R(1298, y - 5, 10, 10, '#d9b54a', '#8a6d1a', 1, layer=top)
    T(1294, y + 4, n, 8.5, 'end', 'bold', '#ffffff')
T(1308, 360, '5 V USB-C charger in', 9.5, 'end', 'normal', '#333', layer=out)
# cell
R(1100, 240, 52, 112, '#bfc6cc', '#7b848c', 1.5, 8)
R(1100, 240, 52, 18, '#e2e6e9', layer=out)
T(1126, 312, '1200 mAh', 9, 'middle', 'bold', '#333', rot=-90, layer=out)
T(1140, 312, 'Li-ion 1S', 9, 'middle', 'normal', '#333', rot=-90, layer=out)
wire([(1152, 284), (1182, 284)], RED, name='cell+')
wire([(1152, 306), (1182, 306)], BLK, name='cell-')
T(1124, 370, 'check JST', 9.5, 'middle', 'bold', '#b00020', layer=out)
T(1124, 383, 'polarity!', 9.5, 'middle', 'bold', '#b00020', layer=out)
# OUT- to system ground
wire([(1182, 328), (1170, 328), (1170, 540)], BLK, w=3.8, name='OUT-')
dot(1170, 540, BLK)
T(1176, 532, 'OUT− = system GND (never B−)', 9.5, 'start', 'bold', '#222')
# divider on A6
dot(1120, 600, SIE); dot(1160, 600, SIE)
wire([(1120, 540), (1120, 552)], BLK); wire([(1160, 540), (1160, 552)], BLK)
dot(1120, 540, BLK); dot(1160, 540, BLK)
resistor(1120, 552, 1120, 592, '', '', 'l')
cap(1160, 552, 1160, 592, '', '', 'cer', 'r')
T(1104, 566, '100k', 9.5, 'end', 'bold', '#333'); T(1104, 580, 'R9', 9.5, 'end', 'normal', '#333')
T(1174, 566, 'C6', 9.5, 'start', 'bold', '#333'); T(1174, 580, '100 nF', 9.5, 'start', 'normal', '#333')
wire([(1120, 592), (1120, 600)], SIE); wire([(1160, 592), (1160, 600)], SIE)
resistor(1226, 600, 1290, 600, 'R8', '100k', 'd')
# sense wire runs up the right edge and over S1 to the VBAT_SW junction (before D1)
wire([(1290, 600), (1334, 600), (1334, 100), (XS, 100), (XS, YD)], ORG, w=2.6, name='VBAT_SW sense')
vtag(1334, 200, 'VBAT_SW sense', ORG)

# Rev1 note
R(1196, 388, 132, 128, '#fdecec', '#d9534f', 1.5, 5)
T(1204, 404, 'Rev1 board? (LSM9DS1,', 9.5, 'start', 'bold', '#8b1a1a', layer=out)
T(1204, 417, 'MPM3610 regulator)', 9.5, 'start', 'bold', '#8b1a1a', layer=out)
T(1204, 432, 'It needs ≥ 4.5 V on VIN:', 9.5, 'start', 'normal', '#333', layer=out)
T(1204, 445, 'replace D1 by a 5 V', 9.5, 'start', 'normal', '#333', layer=out)
T(1204, 458, 'boost module:', 9.5, 'start', 'normal', '#333', layer=out)
T(1204, 471, 'VBAT_SW → IN+,', 9.5, 'start', 'normal', '#333', layer=out)
T(1204, 484, 'OUT+ → VIN, IN−/OUT−', 9.5, 'start', 'normal', '#333', layer=out)
T(1204, 497, '→ GND. Identify: test 01', 9.5, 'start', 'normal', '#333', layer=out)
T(1204, 510, '(0x68 Rev2 / 0x6B Rev1)', 9.5, 'start', 'normal', '#333', layer=out)
for i, s_ in enumerate(('switch the', '+ side only', '(OUT+)', '', 'Vbat = 2 ×', 'V(A6); use', '1 % resistors')):
    T(1088, 412 + i * 13, s_, 9.5, 'start', 'bold' if i < 3 else 'normal', '#333', layer=out)
T(1088, 618, 'test: 08_Battery_Test', 9.5, 'start', 'normal', '#555', layer=out)

# ================================================================ right column
X0 = 1362
panel(X0, 66, 326, 269, 'Legend', None, '#ffffff')
LEG = [(RED, '+3V3 (from the Nano 3V3 pin)', None), (BLK, 'GND', None), (ORG, 'battery path VBAT_SW / VIN', None),
       (SIE, 'battery sense A6 (Vbat / 2)', None), (SDA, 'I²C SDA (A4)', None), (SCL, 'I²C SCL (A5)', None),
       (YEL, 'encoder signals D2 D3 D4', None), (PUR, 'microphone AO → A0', None),
       (TFTC, 'TFT display (D8–D11, D13, A3)', None), (OPT, 'optional / alternative', '7 4')]
for i, (col, txt, dash) in enumerate(LEG):
    y = 98 + i * 19
    d = f' stroke-dasharray="{dash}"' if dash else ''
    out.append(f'<line x1="{X0+14}" y1="{y}" x2="{X0+52}" y2="{y}" stroke="#00000040" stroke-width="5.6"{d}/>')
    out.append(f'<line x1="{X0+14}" y1="{y}" x2="{X0+52}" y2="{y}" stroke="{col}" stroke-width="3.6"{d}/>')
    T(X0 + 62, y + 4, txt, 11, 'start', 'normal', '#222', layer=out)
y = 98 + len(LEG) * 19
C(X0 + 33, y, 4.2, '#555', '#fff', 1.2, layer=out); T(X0 + 62, y + 4, 'connection (junction / rail hole)', 11, 'start', 'normal', '#222', layer=out)
out.append(f'<path d="M {X0+14} {y+19} L {X0+27} {y+19} A 6 6 0 0 1 {X0+39} {y+19} L {X0+52} {y+19}" stroke="{PUR}" stroke-width="3" fill="none"/>')
L(X0 + 33, y + 9, X0 + 33, y + 29, PUR, 3)
T(X0 + 62, y + 23, 'hop = crossing, NOT connected', 11, 'start', 'normal', '#222', layer=out)

# pin map table
PM = [('Nano', 'nRF / SAADC', 'goes to', ''),
      ('3V3', 'out', 'rails: TFT, KS0012, KY-040, mic module', RED),
      ('GND', '', 'GND rails, TP4056 OUT−', BLK),
      ('VIN', '', 'D1 cathode (stripe) ← VBAT_SW', ORG),
      ('A0', 'P0.04 AIN2', 'KY-037 AO (direct input)', PUR),
      ('A3', 'P0.29', 'TFT BL via R11 100 Ω (PWM)', TFTC),
      ('A4', 'P0.31', 'SDA: KS0012 (+ OLED alt.)', SDA),
      ('A5', 'P0.02', 'SCL: KS0012 (+ OLED alt.)', SCL),
      ('A6', 'P0.28 AIN4', 'divider R8/R9 100k + C6', SIE),
      ('D2', 'P1.11', 'KY-040 CLK', YEL),
      ('D3', 'P1.12', 'KY-040 DT', YEL),
      ('D4', 'P1.15', 'KY-040 SW (int. pull-up)', YEL),
      ('D5', 'P1.13', 'buzzer (optional)', OPT),
      ('D6', 'P1.14', 'TP4056 CHRG via Schottky (opt.)', OPT),
      ('D7', 'P0.23', 'TP4056 STDBY via Schottky (opt.)', OPT),
      ('D8', 'P0.21', 'TFT RST', TFTC),
      ('D9', 'P0.27', 'TFT DC (data / command)', TFTC),
      ('D10', 'P1.02', 'TFT CE (chip select)', TFTC),
      ('D11', 'P1.01', 'TFT DIN (SPI COPI)', TFTC),
      ('D13', 'P0.13', 'TFT CLK (SPI SCK) + LED', TFTC),
      ('free', '', 'D0 D1 D12 A1 A2 A7 (A1/A2: mic circuit)', None)]
YP = 345
panel(X0, YP, 326, 26 + len(PM) * 19 + 6, 'Pin map (= BoardConfig.h)', None, '#ffffff')
for i, (a, b, c, col) in enumerate(PM):
    y = YP + 38 + i * 19
    hdr = i == 0
    if not hdr and i % 2 == 0:
        R(X0 + 4, y - 13, 318, 19, '#f4f2ec', layer=out)
    if col:
        R(X0 + 8, y - 8, 6, 12, col, layer=out)
    w8 = 'bold'
    T(X0 + 20, y + 2, a, 11, 'start', 'bold', '#111', layer=out)
    T(X0 + 52, y + 2, b, 10, 'start', 'bold' if hdr else 'normal', '#555', layer=out)
    T(X0 + 120, y + 2, c, 10.5 if not hdr else 11, 'start', 'bold' if hdr else 'normal', '#222', layer=out)

yW = YP + 26 + len(PM) * 19 + 16
panel(X0, yW, 326, H - yW - 12, '⚠ Before you power up', None, '#fff7f2', '#d9534f')
WARN = ['All I/O is 3.3 V and NOT 5 V tolerant: power every',
        'module from 3V3. KS0012 "+5V" and Nano "+5V" stay empty.',
        'Cell only on TP4056 B+/B−; load on OUT+/OUT−.',
        'D1 must be fitted (stripe → VIN) before USB meets battery.',
        'Rev1 Nano: 5 V boost instead of D1 (see the red box).',
        'Beep out the display, mic module and JST polarity.',
        'Power up WITHOUT the Nano first: meter on OUT−.']
for i, s in enumerate(WARN):
    T(X0 + 10, yW + 40 + i * 15, s, 10.5, 'start', 'bold' if i in (0, 3) else 'normal', '#5a1a00', layer=out)
yE = yW + 40 + len(WARN) * 15 + 14
T(X0 + 10, yE, 'Expected DC (meter to GND, switch ON, cell 3.7 V):', 10.5, 'start', 'bold', '#333', layer=out)
EXP = [('VBAT_SW (D1 anode)', '= cell, 3.0–4.2 V'), ('VIN (D1 cathode)', 'cell − 0.15…0.35 V'),
       ('A6', 'cell / 2 (1.5–2.1 V)'), ('3V3 rail (Rev2)', '3.2–3.3 V'),
       ('A0 = AO', '≈ 1–1.5 V (module trimmer)'), ('SDA, SCL, CLK, DT', '≈ 3.3 V idle'),
       ('with USB in the Nano:', 'VIN ≈ 4.6–4.8 V, cell unchanged')]
for i, (a, b) in enumerate(EXP):
    T(X0 + 14, yE + 17 + i * 15, a, 10.5, 'start', 'normal', '#333', layer=out)
    T(X0 + 152, yE + 17 + i * 15, b, 10.5, 'start', 'bold', '#333', layer=out)

T(40, 1142, 'MachineMedic hardware · MIT License · generated drawing: if a pin here ever disagrees with BoardConfig.h, BoardConfig.h wins', 9.5, 'start', 'normal', '#777', layer=out)
# ================================================================ wires + hops
def segs(pts):
    return [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]

crossings = []
H_SEGS = []
for wi, (pts, col, w, dash, name) in enumerate(wires):
    for (a, b) in segs(pts):
        if a[1] == b[1] and a[0] != b[0]:
            H_SEGS.append((wi, min(a[0], b[0]), max(a[0], b[0]), a[1]))
V_SEGS = []
for wi, (pts, col, w, dash, name) in enumerate(wires):
    for (a, b) in segs(pts):
        if a[0] == b[0] and a[1] != b[1]:
            V_SEGS.append((wi, a[0], min(a[1], b[1]), max(a[1], b[1])))
hops = {}
for (wh, x1, x2, y) in H_SEGS:
    for (wv, x, y1, y2) in V_SEGS:
        if wh == wv:
            continue
        if x1 < x < x2 and y1 < y < y2:
            hops.setdefault(wh, []).append((x, y))
            crossings.append((wires[wh][4], wires[wv][4], x, y))

def path_with_hops(pts, hl):
    d = f'M {pts[0][0]} {pts[0][1]}'
    for (a, b) in segs(pts):
        if a[1] == b[1] and hl:
            xs = sorted([h[0] for h in hl if h[1] == a[1] and min(a[0], b[0]) < h[0] < max(a[0], b[0])],
                        reverse=(b[0] < a[0]))
            for hx in xs:
                if b[0] > a[0]:
                    d += f' L {hx-7} {a[1]} A 7 7 0 0 1 {hx+7} {a[1]}'
                else:
                    d += f' L {hx+7} {a[1]} A 7 7 0 0 0 {hx-7} {a[1]}'
        d += f' L {b[0]} {b[1]}'
    return d

wire_svg = []
for wi, (pts, col, w, dash, name) in enumerate(wires):
    d = path_with_hops(pts, hops.get(wi, []))
    da = f' stroke-dasharray="{dash}"' if dash else ''
    wire_svg.append(f'<path d="{d}" fill="none" stroke="#ffffff" stroke-width="{w+3.2}" stroke-linejoin="round" stroke-linecap="round"/>')
    wire_svg.append(f'<path d="{d}" fill="none" stroke="#00000055" stroke-width="{w+1.4}" stroke-linejoin="round" stroke-linecap="round"/>')
    wire_svg.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{w}" stroke-linejoin="round" stroke-linecap="round"{da}/>')

svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="{FONT}">',
       '<title>MachineMedic breadboard wiring (Nano 33 BLE Sense)</title>',
       '<desc>Pictorial wiring for MachineMedic: Nano 33 BLE Sense, KS0012 ADXL345 (I2C), 1.44 inch ST7735S '
       'colour TFT on SPI (or the 1.3 inch I2C OLED as the alternative), KY-040, '
       'KY-037 mic module straight on A0, TP4056 + 1S Li-ion power path with Schottky, battery divider on A6. '
       'Pin map identical to firmware/MachineMedic/src/config/BoardConfig.h.</desc>',
       '<!-- SPDX-License-Identifier: MIT -->']
svg += out + wire_svg + top + ['</svg>']
with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
    f.write('\n'.join(svg) + '\n')
print('crossings (drawn as hops):')
for c in crossings:
    print('  ', c)
print('wires:', len(wires))
