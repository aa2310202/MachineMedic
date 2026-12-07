# SPDX-License-Identifier: MIT
"""The circuit diagram of Appendix F, drawn from firmware/MachineMedic/src/config/BoardConfig.h and hardware/README.md."""
from __future__ import annotations

from figkit import B1, BLUE, D, G1, INK, INK2, LW, LW_BOLD, LW_FINE, MONO, figure


def _gnd(d: D, x: float, y: float) -> None:
    d.line(x - 7, y, x + 7, y, sw=1.2)
    d.line(x - 4.5, y + 3.2, x + 4.5, y + 3.2, sw=1.0)
    d.line(x - 2, y + 6.4, x + 2, y + 6.4, sw=0.9)


def _rail(d: D, x: float, y: float, name: str = "3V3") -> None:
    """A supply symbol: a bar on a short stem, the stem ending at (x, y)."""
    d.line(x, y, x, y - 9)
    d.line(x - 6, y - 9, x + 6, y - 9, sw=1.3)
    d.text(x, y - 12.5, name, size=7.6, anchor="middle", family=MONO)


def _res_h(d: D, x1: float, x2: float, y: float, name: str, value: str, below: bool = False) -> None:
    """A horizontal resistor between x1 and x2."""
    xa, xb = x1 + 5, x2 - 5
    n, a = 6, 4.2
    pts = [(x1, y), (xa, y)]
    for i in range(n):
        pts.append((xa + (i + 0.5) * (xb - xa) / n, y + (a if i % 2 else -a)))
    pts += [(xb, y), (x2, y)]
    d.poly(pts, join="round")
    yy = y + 14 if below else y - 8
    d.text((x1 + x2) / 2, yy, f"*{name}*  {value}", size=7.8, anchor="middle")


def _res_v(d: D, x: float, y1: float, y2: float, name: str, value: str, left: bool = True) -> None:
    ya, yb = y1 + 5, y2 - 5
    n, a = 6, 4.2
    pts = [(x, y1), (x, ya)]
    for i in range(n):
        pts.append((x + (a if i % 2 else -a), ya + (i + 0.5) * (yb - ya) / n))
    pts += [(x, yb), (x, y2)]
    d.poly(pts, join="round")
    tx, anc = (x - 8, "end") if left else (x + 8, "start")
    d.text(tx, (y1 + y2) / 2 - 1, f"*{name}*", size=7.8, anchor=anc)
    d.text(tx, (y1 + y2) / 2 + 8.5, value, size=7.4, anchor=anc, fill=INK2)


def _cap_v(d: D, x: float, y1: float, y2: float, name: str, value: str, left: bool = False) -> None:
    """A capacitor in a vertical wire from y1 to y2."""
    ym = (y1 + y2) / 2
    d.line(x, y1, x, ym - 2.5)
    d.line(x - 7, ym - 2.5, x + 7, ym - 2.5, sw=1.3)
    d.line(x - 7, ym + 2.5, x + 7, ym + 2.5, sw=1.3)
    d.line(x, ym + 2.5, x, y2)
    tx, anc = (x - 10, "end") if left else (x + 10, "start")
    d.text(tx, ym - 1, f"*{name}*", size=7.8, anchor=anc)
    d.text(tx, ym + 8.5, value, size=7.4, anchor=anc, fill=INK2)


def _module(d: D, x: float, y: float, w: float, h: float, ref: str, name: str, pins: list[tuple[str, float]],
            side: str = "r") -> None:
    """A module as a block with its designator, its name and its pins on one edge (name, y)."""
    d.rect(x, y, w, h, fill=G1)
    cx = x + (w / 2 - 12 if side == "r" else w / 2 + 12)
    d.text(cx, y + h / 2 - 3, ref, size=9.6, weight=700, anchor="middle")
    d.text(cx, y + h / 2 + 9, name, size=7.6, anchor="middle", fill=INK2, italic=True, lh=1.2)
    for pin, py in pins:
        if side == "r":
            d.text(x + w - 4, py + 2.6, pin, size=7, anchor="end", family=MONO)
        else:
            d.text(x + 4, py + 2.6, pin, size=7, family=MONO)


@figure("schematic")
def schematic() -> D:
    d = D(680, 470)
    # ---- U1, the processor board
    nx, nw, ny, nh = 276, 128, 46, 330
    d.rect(nx, ny, nw, nh, fill=B1, sw=LW_BOLD)
    d.text(nx + nw / 2, ny + 150, "U1", size=11, weight=700, anchor="middle")
    d.text(nx + nw / 2, ny + 164, "Arduino Nano\n33 BLE Sense", size=8.4, anchor="middle", italic=True, lh=1.25)
    left = {"VIN": 76, "A6": 166, "A0": 252, "A4": 318, "A5": 336, "3V3": 204, "GND": 222}
    right = {"D8": 76, "D9": 96, "D10": 116, "D11": 136, "D13": 156, "A3": 176, "D2": 252, "D3": 272, "D4": 292}
    for name, y in left.items():
        d.text(nx + 4, y + 2.6, name, size=7.2, family=MONO)
    for name, y in right.items():
        d.text(nx + nw - 4, y + 2.6, name, size=7.2, anchor="end", family=MONO)
    R = nx + nw
    # the supply and ground of U1
    d.line(nx, left["3V3"], nx - 22, left["3V3"])
    _rail(d, nx - 22, left["3V3"])
    d.line(nx, left["GND"], nx - 10, left["GND"])
    d.line(nx - 10, left["GND"], nx - 10, left["GND"] + 8)
    _gnd(d, nx - 10, left["GND"] + 8)

    # ---- the power path
    d.rect(18, 52, 78, 60, fill=G1)
    d.text(57, 78, "U5", size=9.6, weight=700, anchor="middle")
    d.text(57, 90, "TP4056", size=7.6, anchor="middle", fill=INK2, italic=True)
    for t, x, y, anc in (("OUT+", 92, 78.6, "end"), ("OUT−", 92, 96.5, "end"), ("B+", 34, 108, "middle"),
                         ("B−", 76, 108, "middle")):
        d.text(x, y, t, size=6.6, anchor=anc, family=MONO)
    d.text(6, 46, "USB-C, 5 V", size=7.6, fill=INK2, italic=True)
    d.arrow([(6, 66), (18, 66)], sw=LW)
    d.line(34, 112, 34, 136)                                  # the cell
    d.line(80, 112, 80, 136)
    d.line(34, 136, 50, 136)
    d.line(64, 136, 80, 136)
    d.line(50, 127, 50, 145)
    d.line(55, 131.5, 55, 140.5, sw=2.2)
    d.line(59, 127, 59, 145)
    d.line(64, 131.5, 64, 140.5, sw=2.2)
    d.text(45, 130, "+", size=8, anchor="end")
    d.text(57, 158, "*BT1*  3.7 V, 1,200 mAh", size=7.8, anchor="middle")
    d.line(96, 100, 108, 100)                                 # OUT- is the ground of the system
    d.line(108, 100, 108, 110)
    _gnd(d, 108, 110)
    y = 76
    d.line(96, y, 118, y)                                     # S1
    d.circle(120.5, y, 2.5)
    d.line(122.5, y - 1.5, 144, y - 12)
    d.circle(147.5, y, 2.5)
    d.text(134, y - 17, "*S1*", size=7.8, anchor="middle")
    d.line(150, y, 196, y)
    d.dot(172, y, 2)
    d.text(172, y - 7, "*V*_{BAT}", size=8, anchor="middle")
    d.poly([(196, y - 7), (196, y + 7), (209, y)], close=True)   # D1
    d.poly([(206, y - 10), (209, y - 10), (209, y + 10), (212, y + 10)])
    d.text(203, y - 15, "*D1*  1N5817", size=7.8, anchor="middle")
    d.line(209, y, nx, y)
    _res_v(d, 172, y, 136, "R8", "100 kΩ")
    d.line(172, 136, 172, 166)
    d.dot(172, 166, 2)
    d.line(172, 166, nx, 166)
    _res_v(d, 172, 166, 222, "R9", "100 kΩ")
    _gnd(d, 172, 222)
    d.dot(208, 166, 2)
    _cap_v(d, 208, 166, 222, "C6", "100 nF")
    _gnd(d, 208, 222)

    # ---- MK1, the microphone module
    _module(d, 18, 262, 74, 74, "MK1", "KY-037", [("+", 276), ("G", 298), ("AO", 320)])
    d.text(22, 332, "DO: n.c.", size=6.6, family=MONO, fill=INK2)
    d.line(92, 276, 130, 276)
    d.dot(112, 276, 2)
    _res_h(d, 130, 172, 276, "R1", "100 Ω")
    d.line(172, 276, 190, 276)
    _rail(d, 190, 276)
    d.line(92, 298, 150, 298)
    d.dot(112, 298, 2)
    _cap_v(d, 112, 276, 298, "C1", "10 µF", left=False)
    d.line(150, 298, 150, 304)
    _gnd(d, 150, 304)
    d.line(92, 320, 140, 320)
    _res_h(d, 140, 190, 320, "R3", "1 kΩ", below=True)
    d.line(190, 320, 236, 320)
    d.dot(214, 320, 2)
    _cap_v(d, 214, 320, 352, "C3", "1 nF", left=False)
    _gnd(d, 214, 352)
    d.poly([(236, 320), (236, left["A0"]), (nx, left["A0"])])

    # ---- U2, the accelerometer module
    _module(d, 18, 384, 84, 74, "U2", "ADXL345\n(KS0012)", [("3.3V", 396), ("SDA", 414), ("SCL", 432), ("GND", 450)])
    d.line(102, 396, 124, 396)
    _rail(d, 124, 396)
    d.poly([(102, 414), (252, 414), (252, left["A4"]), (nx, left["A4"])])
    d.poly([(102, 432), (262, 432), (262, left["A5"]), (nx, left["A5"])])
    d.text(180, 409, "I²C", size=7.8, anchor="middle", fill=INK2, italic=True)
    d.line(102, 450, 124, 450)
    d.line(124, 450, 124, 456)
    _gnd(d, 124, 456)

    # ---- U3, the display
    _module(d, 566, 60, 96, 170, "U3", "1.44-inch TFT\nST7735S", [("RST", 76), ("DC", 96), ("CE", 116), ("DIN", 136),
                                                               ("CLK", 156), ("BL", 176), ("VCC", 200), ("GND", 218)],
            side="l")
    for name in ("D8", "D9", "D10", "D11", "D13"):
        d.line(R, right[name], 566, right[name])
    d.text(486, 71, "SPI and control", size=7.8, anchor="middle", fill=INK2, italic=True)
    d.line(R, right["A3"], 458, right["A3"])
    _res_h(d, 458, 504, right["A3"], "R11", "100 Ω", below=True)
    d.line(504, right["A3"], 566, right["A3"])
    d.line(566, 200, 540, 200)
    _rail(d, 540, 200)
    d.line(566, 218, 548, 218)
    d.line(548, 218, 548, 226)
    _gnd(d, 548, 226)

    # ---- U4, the knob
    _module(d, 566, 240, 96, 100, "U4", "KY-040\nencoder", [("CLK", 252), ("DT", 272), ("SW", 292), ("+", 312),
                                                             ("GND", 330)], side="l")
    for name in ("D2", "D3", "D4"):
        d.line(R, right[name], 566, right[name])
    d.line(566, 312, 540, 312)
    _rail(d, 540, 312)
    d.line(566, 330, 548, 330)
    d.line(548, 330, 548, 338)
    _gnd(d, 548, 338)

    # ---- notes
    d.text(430, 392, "All points marked 3V3 are joined to the 3V3 pin of U1,\nand all ground symbols to its GND pin "
           "and to OUT− of U5.", size=8, fill=INK2, italic=True, lh=1.3)
    d.text(430, 424, "Not drawn: the optional buzzer (D5), the charge-status\nlines (D6, D7) and the optional "
           "microphone circuit (A1, A2).", size=8, fill=INK2, italic=True, lh=1.3)
    d.text(430, 456, "A Rev1 board has a 5 V boost converter in place of *D1*.", size=8, fill=INK2, italic=True)
    return d
