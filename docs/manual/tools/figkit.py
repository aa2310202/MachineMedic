# SPDX-License-Identifier: MIT
"""Drawing kit for the manual's figures, in the manner of an engineering textbook.

The house style: fine black line work on white, square-cornered blocks, one spot colour (blue) with its tints and
one warm colour for whatever is optional or under discussion, serif lettering with variables in italics, signals
named on their arrows, numbered balloons with leader lines, hatching for cut material, dimension lines with
arrowheads.  No shadows, no rounded cards, no decoration.

Every figure is a function decorated with ``@figure("name")`` that returns a :class:`D` (a drawing) or a matplotlib
``Figure``; ``make_figures.py`` writes them to ``docs/manual/fig/<name>.svg``.  Lettering stays text in the SVG, so
it prints as type.
"""
from __future__ import annotations

import html
import math
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
MANUAL = os.path.dirname(HERE)
FIG_DIR = os.path.join(MANUAL, "fig")

# ink, greys, the spot colour and the warm colour
INK, INK2, INK3 = "#14181d", "#454b54", "#7b828c"
G1, G2, G3 = "#f2f3f5", "#e2e5e9", "#c5cad1"
WHITE = "#ffffff"
BLUE, B1, B2, B3 = "#1f5fa8", "#eaf1f9", "#cfdff0", "#9dbde0"
RUST, R1, R2 = "#c2501f", "#fbeee7", "#f2d3c4"
# status colours (ISO zones, severities), muted for print
Z_A, Z_B, Z_C, Z_D = "#3f8f4f", "#8aa53a", "#d07a26", "#b93a32"
S_INFO, S_WATCH, S_WARN, S_ALARM = "#7b828c", "#c9a227", "#d07a26", "#b93a32"

SERIF = "'Sitka Small', 'Sitka Text', Sitka, Georgia, serif"
MONO = "'Cascadia Mono', Consolas, monospace"

# names the plot module uses
ACCENT, ORANGE, RED, NAVY, RULE, TINT = BLUE, RUST, Z_D, INK, G3, G1
AQUA, VIOLET, GREEN, YELLOW, MAGENTA = INK2, INK, Z_A, S_WATCH, INK3
T_BLUE, T_ORANGE, T_AQUA, T_YELLOW, T_VIOLET = B1, R1, G1, G1, G1
DIN = SANS = SERIF

LW = 0.9                      # the standard line: 0.9 units = 0.6 pt at full width (680 units = 162 mm)
LW_FINE = 0.55                # leaders, hatching, centre lines
LW_BOLD = 1.5                 # outlines of the subject

_REGISTRY: list[tuple[str, object]] = []


def figure(name: str):
    def deco(fn):
        _REGISTRY.append((name, fn))
        return fn
    return deco


def registry():
    return list(_REGISTRY)


def esc(s) -> str:
    return html.escape(str(s), quote=True)


_MARK = re.compile(r"(\*[^*]+\*|_\{[^}]*\}|\^\{[^}]*\})")


class D:
    """An SVG drawing in user units; the page scales it to the text width (680 units = full width)."""

    def __init__(self, w: float = 680, h: float = 300) -> None:
        self.w, self.h = w, h
        self.items: list[str] = []
        self.defs: dict[str, str] = {}

    # ---------------------------------------------------------------- primitives
    @staticmethod
    def _attrs(fill, stroke, sw, dash=None, opacity=None, cap=None, join=None) -> str:
        a = f'fill="{fill}"'
        a += f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
        a += f' stroke-dasharray="{dash}"' if dash else ""
        a += f' opacity="{opacity}"' if opacity is not None else ""
        a += f' stroke-linecap="{cap}"' if cap else ""
        a += f' stroke-linejoin="{join}"' if join else ""
        return a

    def rect(self, x, y, w, h, fill=WHITE, stroke=INK, sw=LW, r=0, dash=None, opacity=None) -> None:
        self.items.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" '
                          f'{self._attrs(fill, stroke, sw, dash, opacity)}/>')

    def circle(self, cx, cy, r, fill=WHITE, stroke=INK, sw=LW, dash=None, opacity=None) -> None:
        self.items.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
                          f'{self._attrs(fill, stroke, sw, dash, opacity)}/>')

    def line(self, x1, y1, x2, y2, stroke=INK, sw=LW, dash=None, cap="butt", opacity=None) -> None:
        self.items.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                          f'{self._attrs("none", stroke, sw, dash, opacity, cap)}/>')

    def poly(self, pts, fill="none", stroke=INK, sw=LW, close=False, dash=None, join="miter", opacity=None) -> None:
        tag = "polygon" if close else "polyline"
        p = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        self.items.append(f'<{tag} points="{p}" {self._attrs(fill, stroke, sw, dash, opacity, None, join)}/>')

    def path(self, d, fill="none", stroke=INK, sw=LW, dash=None, opacity=None, cap="butt", marker=None) -> None:
        m = f' marker-end="url(#{self._marker(stroke)})"' if marker else ""
        self.items.append(f'<path d="{d}" {self._attrs(fill, stroke, sw, dash, opacity, cap, "round")}{m}/>')

    # ---------------------------------------------------------------- lettering
    @staticmethod
    def _spans(s: str, size: float) -> str:
        """Inline marks: *x* italic, _{k} subscript, ^{2} superscript."""
        out, back = [], 0.0                      # back: the shift of the last sub- or superscript, to undo
        for part in _MARK.split(s):
            if not part:
                continue
            undo = -back
            back = 0.0
            if part.startswith("_{") or part.startswith("^{"):
                back = (0.26 if part[0] == "_" else -0.36) * size
                out.append(f'<tspan font-size="{0.72 * size:.2f}" dy="{undo + back:.2f}">{esc(part[2:-1])}</tspan>')
                continue
            dy = f' dy="{undo:.2f}"' if undo else ""
            if part.startswith("*") and part.endswith("*") and len(part) > 2:
                out.append(f'<tspan font-style="italic"{dy}>{esc(part[1:-1])}</tspan>')
            else:
                out.append(f'<tspan{dy}>{esc(part)}</tspan>' if dy else esc(part))
        return "".join(out)

    def text(self, x, y, s, size=10.2, weight=400, fill=INK, anchor="start", italic=False, family=SERIF, lh=1.28,
             rotate=None, ls=None) -> None:
        """Text with ``\\n`` line breaks and inline marks; ``y`` is the baseline of the first line."""
        lines = str(s).split("\n")
        a = f'font-family="{family}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"'
        a += f' font-weight="{weight}"' if weight != 400 else ""
        a += ' font-style="italic"' if italic else ""
        a += f' letter-spacing="{ls}"' if ls else ""
        a += f' transform="rotate({rotate} {x:.1f} {y:.1f})"' if rotate is not None else ""
        if len(lines) == 1:
            self.items.append(f'<text x="{x:.1f}" y="{y:.1f}" {a}>{self._spans(lines[0], size)}</text>')
            return
        spans = "".join(f'<tspan x="{x:.1f}" y="{y + i * size * lh:.1f}">{self._spans(ln, size)}</tspan>'
                        for i, ln in enumerate(lines))
        self.items.append(f'<text {a}>{spans}</text>')

    def ctext(self, cx, cy, s, size=10.2, lh=1.28, **kw) -> None:
        """Text centred on (cx, cy), horizontally and vertically."""
        n = len(str(s).split("\n"))
        y = cy - (n - 1) * size * lh / 2 + size * 0.34
        self.text(cx, y, s, size=size, anchor="middle", lh=lh, **kw)

    def part(self, x, y, letter: str, title: str = "", size=10.4) -> None:
        """The label of a part of a figure: (a) Title."""
        self.text(x, y, f"({letter})", size=size, weight=700)
        if title:
            self.text(x + size * 1.9, y, title, size=size, italic=True)

    # ---------------------------------------------------------------- arrows
    def _marker(self, color: str) -> str:
        key = "a" + color.strip("#")
        if key not in self.defs:
            self.defs[key] = (f'<marker id="{key}" markerUnits="userSpaceOnUse" markerWidth="8.4" markerHeight="6.4" '
                              f'refX="7.9" refY="3.2" orient="auto-start-reverse">'
                              f'<path d="M0,0 L8.4,3.2 L0,6.4 L2,3.2 z" fill="{color}"/></marker>')
        return key

    def arrow(self, pts, color=INK, sw=LW, dash=None, head="end", label=None, lpos=0.5, ldx=0.0, ldy=-4.0,
              lsize=8.8, lfill=INK2, lanchor="middle", litalic=False, radius=0.0, lfamily=SERIF, lweight=400) -> None:
        """A polyline arrow through ``pts`` with an optional label at ``lpos`` of its length."""
        pts = [(float(x), float(y)) for x, y in pts]
        d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
        for i in range(1, len(pts) - 1):
            (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[i + 1]
            l1, l2 = math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x1, y2 - y1)
            r = min(radius, l1 / 2, l2 / 2)
            if r <= 0:
                d += f" L{x1:.1f},{y1:.1f}"
                continue
            ax, ay = x1 - (x1 - x0) / l1 * r, y1 - (y1 - y0) / l1 * r
            bx, by = x1 + (x2 - x1) / l2 * r, y1 + (y2 - y1) / l2 * r
            d += f" L{ax:.1f},{ay:.1f} Q{x1:.1f},{y1:.1f} {bx:.1f},{by:.1f}"
        d += f" L{pts[-1][0]:.1f},{pts[-1][1]:.1f}"
        m = self._marker(color)
        a = f' marker-end="url(#{m})"' if head in ("end", "both") else ""
        a += f' marker-start="url(#{m})"' if head in ("start", "both") else ""
        a += f' stroke-dasharray="{dash}"' if dash else ""
        self.items.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" '
                          f'stroke-linejoin="miter"{a}/>')
        if label:
            segs = [math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)]
            t, acc, x, y = lpos * sum(segs), 0.0, pts[0][0], pts[0][1]
            for i, s in enumerate(segs):
                if acc + s >= t or i == len(segs) - 1:
                    f = (t - acc) / s if s else 0
                    x = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * f
                    y = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * f
                    break
                acc += s
            self.text(x + ldx, y + ldy, label, size=lsize, fill=lfill, anchor=lanchor, italic=litalic,
                      family=lfamily, weight=lweight)

    def curve(self, p0, c1, c2, p1, color=INK, sw=LW, dash=None, head="end") -> None:
        """A cubic Bezier arrow from p0 to p1 with the control points c1 and c2."""
        m = self._marker(color)
        a = f' marker-end="url(#{m})"' if head in ("end", "both") else ""
        a += f' marker-start="url(#{m})"' if head in ("start", "both") else ""
        a += f' stroke-dasharray="{dash}"' if dash else ""
        self.items.append(f'<path d="M{p0[0]:.1f},{p0[1]:.1f} C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} '
                          f'{p1[0]:.1f},{p1[1]:.1f}" fill="none" stroke="{color}" stroke-width="{sw}"{a}/>')

    # ---------------------------------------------------------------- blocks and symbols
    def block(self, x, y, w, h, label="", sub=None, fill=WHITE, stroke=INK, sw=LW, dash=None, size=10.2,
              sub_size=8.4, r=0.0, weight=400, sub_italic=False, fg=INK, sub_fg=INK2, family=SERIF) -> None:
        """A rectangular block with a centred label and an optional second line in smaller type."""
        self.rect(x, y, w, h, fill=fill, stroke=stroke, sw=sw, r=r, dash=dash)
        tl = len(str(label).split("\n")) if label else 0
        sl = len(str(sub).split("\n")) if sub else 0
        th = tl * size * 1.2 + (sl * sub_size * 1.25 + 2.2 if sub else 0)
        ty = y + (h - th) / 2 + size * 0.86
        if label:
            self.text(x + w / 2, ty, label, size=size, weight=weight, fill=fg, anchor="middle", lh=1.2,
                      family=family)
        if sub:
            sy = ty + (tl - 1) * size * 1.2 + sub_size * 1.25 + 2.2 if label else y + (h - sl * sub_size * 1.25) / 2 + sub_size
            self.text(x + w / 2, sy, sub, size=sub_size, fill=sub_fg, anchor="middle", lh=1.25,
                      italic=sub_italic)

    def state(self, x, y, w, h, label="", sub=None, **kw) -> None:
        """A state of a state diagram: a block with rounded corners."""
        kw.setdefault("r", 9)
        self.block(x, y, w, h, label, sub, **kw)

    def dot(self, x, y, r=1.9, color=INK) -> None:
        self.circle(x, y, r, fill=color, stroke=None)

    def mult(self, x, y, r=7.0, sym="x") -> None:
        """A multiplier (x) or adder (+) of a signal-flow diagram."""
        self.circle(x, y, r)
        k = r * (0.5 if sym == "x" else 0.62)
        if sym == "x":
            self.line(x - k, y - k, x + k, y + k)
            self.line(x - k, y + k, x + k, y - k)
        else:
            self.line(x - k, y, x + k, y)
            self.line(x, y - k, x, y + k)

    def balloon(self, cx, cy, n, r=7.2, fill=WHITE, color=INK) -> None:
        """A numbered call-out balloon."""
        self.circle(cx, cy, r, fill=fill, stroke=color, sw=LW)
        self.ctext(cx, cy, str(n), size=r * 1.2, weight=700, fill=color)

    def leader(self, x1, y1, x2, y2, label=None, n=None, anchor="start", size=9.2, sub=None, elbow=True) -> None:
        """A leader from the point (x1, y1) on an object to a label or balloon at (x2, y2)."""
        self.dot(x1, y1, 1.5)
        if elbow and abs(y2 - y1) > 0.5 and abs(x2 - x1) > 14:
            xe = x2 - (10 if x2 > x1 else -10)
            self.poly([(x1, y1), (xe, y2), (x2, y2)], sw=LW_FINE)
        else:
            self.line(x1, y1, x2, y2, sw=LW_FINE)
        tx = x2 + (4 if anchor == "start" else -4)
        if n is not None:
            self.balloon(x2 + (7.2 if anchor == "start" else -7.2), y2, n)
            tx = x2 + (19 if anchor == "start" else -19)
        if label:
            self.text(tx, y2 + size * 0.34 - (size * 0.62 if sub else 0), label, size=size, anchor=anchor)
        if sub:
            self.text(tx, y2 + size * 0.34 + size * 0.62, sub, size=size * 0.9, fill=INK2, anchor=anchor,
                      italic=True, lh=1.22)

    def dim(self, x1, x2, y, label, above=True, size=8.8, ext=0.0, color=INK) -> None:
        """A horizontal dimension line with arrowheads, optional extension lines of length ``ext`` and a label."""
        if ext:
            for x in (x1, x2):
                self.line(x, y - ext if ext > 0 else y, x, y if ext > 0 else y - ext, sw=LW_FINE, stroke=color)
        self.arrow([(x1, y), (x2, y)], head="both", sw=LW_FINE, color=color)
        self.text((x1 + x2) / 2, y - 3.5 if above else y + size + 1.5, label, size=size, anchor="middle",
                  fill=color)

    def vdim(self, x, y1, y2, label, right=True, size=8.8, color=INK) -> None:
        self.arrow([(x, y1), (x, y2)], head="both", sw=LW_FINE, color=color)
        self.text(x + (5 if right else -5), (y1 + y2) / 2 + size * 0.34, label, size=size,
                  anchor="start" if right else "end", fill=color)

    def hatch(self, angle: float = 45, gap: float = 4.5, color: str = INK2, sw: float = 0.5, bg: str = WHITE) -> str:
        """A hatching for cut material; returns the fill to use."""
        key = f"h{int(angle)}_{int(gap * 10)}_{color.strip('#')}_{bg.strip('#')}"
        if key not in self.defs:
            self.defs[key] = (f'<pattern id="{key}" patternUnits="userSpaceOnUse" width="{gap}" height="{gap}" '
                              f'patternTransform="rotate({angle})"><rect width="{gap}" height="{gap}" fill="{bg}"/>'
                              f'<line x1="0" y1="0" x2="0" y2="{gap}" stroke="{color}" stroke-width="{sw}"/></pattern>')
        return f"url(#{key})"

    def axis(self, x0, y, x1, ticks=(), label=None, size=8.6, tick=3.5) -> None:
        """A horizontal axis with an arrowhead, ticks [(x, text)] and a label at its end."""
        self.arrow([(x0, y), (x1, y)], sw=LW)
        for x, t in ticks:
            self.line(x, y, x, y + tick)
            if t != "":
                self.text(x, y + tick + size + 0.5, t, size=size, anchor="middle")
        if label:
            self.text(x1 + 4, y + size * 0.34, label, size=size, italic=True)

    def brace(self, x, y1, y2, left=True, w=7.0) -> None:
        """A curly brace spanning y1..y2 at x, opening to the right (left=True) or to the left."""
        s = 1 if left else -1
        ym = (y1 + y2) / 2
        d = (f"M{x + s * w:.1f},{y1:.1f} Q{x:.1f},{y1:.1f} {x:.1f},{y1 + w:.1f} L{x:.1f},{ym - w:.1f} "
             f"Q{x:.1f},{ym:.1f} {x - s * w:.1f},{ym:.1f} Q{x:.1f},{ym:.1f} {x:.1f},{ym + w:.1f} "
             f"L{x:.1f},{y2 - w:.1f} Q{x:.1f},{y2:.1f} {x + s * w:.1f},{y2:.1f}")
        self.path(d, sw=LW)

    def glyph(self, x, y, w, h, kind: str, color=INK, sw=0.8, frame=False) -> None:
        """A thumbnail of what a signal looks like: a small sketch on a base line, in a w x h cell at (x, y)."""
        if frame:
            self.rect(x, y, w, h, stroke=INK3, sw=LW_FINE)
        n = 90
        mid, base = y + h / 2, y + h - 1.5
        pts: list[tuple[float, float]] = []
        if kind in ("wave", "impacts", "bandpass", "noise", "envelope", "window"):
            self.line(x, mid if kind != "envelope" and kind != "window" else base, x + w,
                      mid if kind != "envelope" and kind != "window" else base, stroke=INK3, sw=LW_FINE)
            for i in range(n + 1):
                t = i / n
                if kind == "wave":
                    v = 0.62 * math.sin(2 * math.pi * 3 * t) + 0.2 * math.sin(2 * math.pi * 6 * t + 1) \
                        + 0.14 * math.sin(2 * math.pi * 21 * t)
                    pts.append((x + t * w, mid - v * h * 0.48))
                elif kind == "noise":
                    v = 0.45 * math.sin(2 * math.pi * 17 * t) * math.sin(2 * math.pi * 5.3 * t + 0.7) \
                        + 0.3 * math.sin(2 * math.pi * 31 * t + 2)
                    pts.append((x + t * w, mid - v * h * 0.5))
                elif kind in ("impacts", "bandpass"):
                    ph = (t * 4.0) % 1.0
                    v = math.exp(-ph * 7) * math.sin(2 * math.pi * 6.5 * ph)
                    if kind == "impacts":
                        v = 0.55 * v + 0.42 * math.sin(2 * math.pi * 1.5 * t)
                    pts.append((x + t * w, mid - v * h * 0.5))
                elif kind == "envelope":
                    ph = (t * 4.0) % 1.0
                    pts.append((x + t * w, base - (0.12 + 0.88 * math.exp(-ph * 5)) * (h - 3)))
                else:                                        # window
                    pts.append((x + t * w, base - (0.5 - 0.5 * math.cos(2 * math.pi * t)) * (h - 3)))
            self.poly(pts, stroke=color, sw=sw, join="round")
            return
        self.line(x, base, x + w, base, stroke=INK3, sw=LW_FINE)
        stems = {"spectrum": [(0.14, 0.62), (0.28, 0.5), (0.42, 0.3), (0.5, 0.22), (0.56, 0.36), (0.84, 0.2)],
                 "vspectrum": [(0.14, 1.0), (0.28, 0.3), (0.42, 0.13), (0.5, 0.07), (0.56, 0.09), (0.84, 0.03)],
                 "espectrum": [(0.25, 1.0), (0.5, 0.5), (0.75, 0.26)],
                 "sound": [(0.06, 0.5), (0.13, 0.9), (0.2, 0.42), (0.3, 0.6), (0.4, 0.36), (0.52, 0.5), (0.63, 0.3),
                           (0.74, 0.4), (0.85, 0.22), (0.94, 0.15)]}[kind]
        for fx, a in stems:
            self.line(x + fx * w, base, x + fx * w, base - a * (h - 3), stroke=color, sw=sw * 1.25)

    # ---------------------------------------------------------------- output
    def svg(self) -> str:
        defs = f"<defs>{''.join(self.defs.values())}</defs>" if self.defs else ""
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w:g} {self.h:g}" '
                f'width="{self.w:g}" height="{self.h:g}" font-family="{SERIF}">{defs}{"".join(self.items)}</svg>')


# --------------------------------------------------------------------------- matplotlib style
def mpl():
    import logging
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)   # "Sitka Small" is for the browser
    plt.rcParams.update({
        "svg.fonttype": "none",
        "font.family": ["Sitka Small", "Sitka", "Georgia", "DejaVu Serif"],
        "font.size": 8,
        "axes.titlesize": 8.4, "axes.titleweight": "normal", "axes.titlelocation": "left", "axes.titlepad": 5,
        "axes.labelsize": 8, "axes.labelcolor": INK, "axes.edgecolor": INK, "axes.linewidth": 0.6,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": False, "grid.color": G2, "grid.linewidth": 0.4,
        "axes.axisbelow": True,
        "xtick.color": INK, "ytick.color": INK, "xtick.labelsize": 7.4, "ytick.labelsize": 7.4,
        "xtick.direction": "in", "ytick.direction": "in",
        "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.major.size": 3, "ytick.major.size": 3,
        "lines.linewidth": 0.9, "lines.solid_capstyle": "butt",
        "legend.frameon": False, "legend.fontsize": 7.4,
        "text.color": INK, "hatch.linewidth": 0.5,
        "figure.dpi": 100, "savefig.transparent": True,
        "axes.prop_cycle": matplotlib.cycler(color=[BLUE, RUST, INK2, INK]),
    })
    return plt


FULL_W = 6.38          # inches: the text width of the manual (162 mm)


def panel(ax, letter: str, title: str = "") -> None:
    """The title of a panel of a plot: (a) in bold, the title in italics."""
    ax.set_title(f"({letter})  {title}" if title else f"({letter})", loc="left", fontsize=8.4, style="italic")


def save(name: str, obj) -> str:
    os.makedirs(FIG_DIR, exist_ok=True)
    path = os.path.join(FIG_DIR, name + ".svg")
    if isinstance(obj, D):
        with open(path, "w", encoding="utf-8") as f:
            f.write(obj.svg())
    else:                                   # a matplotlib figure
        import matplotlib.pyplot as plt
        obj.savefig(path, format="svg", bbox_inches="tight", pad_inches=0.09)   # room: the page's serif is wider
        plt.close(obj)
    return path
