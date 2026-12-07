# SPDX-License-Identifier: MIT
"""Machine page (order 60): everything the diagnosis needs to know about the machine being measured, per
machine profile (1..4):

* profile switcher (``profile <n>``) and an editor for every profile-scoped setting (flag ``profile`` in the
  schema), grouped into identity, speed, drive train and thresholds (other profile keys under "More").  Edits
  are staged; one *Apply* writes them (``set key value`` per key, the device validates each).  The apply bar
  stays on top while the page scrolls.  Settings the current mode ignores are dimmed.
* Bearing calculator: the library entries of the ``m.brg`` options (CWRU / SKF exact for 6205 and 6203, NSK ball
  count x diameter with pitch = (bore + OD) / 2 otherwise) or a custom geometry; BPFO / BPFI / BSF / 2xBSF / FTF
  orders and Hz at the current speed (measured, profile RPM or typed) and the envelope SNR the device measured.
* Forcing-frequency table (1X, 2X, 3X, 2x line, blade pass, gear mesh, pole pass, bearing tones) with the
  sensor that can see each frequency and the resonance check against the bump test.
* ISO 10816 class helper: zone limits, the class definitions, the latest velocity and rigid / flexible support
  from the bump test.
* Bump (impact) test (``bump n``, ``bump`` events, a tap counter, natural frequencies, resonance map); the bump
  result is kept per device and profile in the preferences.

The healthy baseline (learn / clear / status) belongs to the diagnosis: it is on the Automatic Diagnostic page.

Bearing formulas (Bearings.h, B&K BO0210):  r = d/D * cos(a);  BPFO = n/2 (1 - r);  BPFI = n/2 (1 + r);
FTF = (1 - r)/2;  BSF = D/(2d) (1 - r^2) - a ball defect repeats at 2 x BSF.
"""
from __future__ import annotations

import math
import re
import time
from functools import partial

from ...device import DeviceError
from ...qt import Qt, QtCore, QtGui, QtWidgets
from ...units import DASH, ISO_CLASSES, convert, fmt_acc, is_num, unit_index, unit_label
from .. import theme
from ..base import View
from ..theme import THEME, color
from ..widgets import Badge, Card, ViewHeader, button, divider, label
from . import _kit_b as kit

# Profile settings and where they are shown (unknown profile keys -> "More").
SECTIONS = [
    ("identity", "Identity", ["m.name", "m.type", "m.point"]),
    ("speed", "Speed", ["m.speed", "m.rpm", "m.rpmtol"]),
    ("drive", "Drive train", ["m.line", "m.poles", "m.teeth", "m.blades", "m.axial"]),
    ("thresholds", "Thresholds", ["m.iso", "m.alarm", "m.velw", "m.vela", "m.accw", "m.acca", "m.kurtw", "m.crestw",
                                  "m.dbw", "m.tempw", "m.anomw"]),
]
BEARING_KEYS = ["m.brg", "m.brg.n", "m.brg.d", "m.brg.pd", "m.brg.ang"]
GEOMETRY_KEYS = BEARING_KEYS[1:]

# ISO 10816-1 legacy classes (ISO 2372 table 2) and ISO 10816-3 groups in the firmware's IsoClass order; the
# zone limits come from units.ISO_CLASSES (one table in the app).
ISO_INFO = [
    {"name": "Class I", "std": "10816-1", "desc": "Small machines, e.g. production motors up to 15 kW"},
    {"name": "Class II", "std": "10816-1", "desc": "Medium machines 15-75 kW, or up to 300 kW on special foundations"},
    {"name": "Class III", "std": "10816-1", "desc": "Large machines on rigid, heavy foundations"},
    {"name": "Class IV", "std": "10816-1", "desc": "Large machines on soft foundations (e.g. turbo sets)"},
    {"name": "Group 2 rigid", "std": "10816-3", "desc": "15-300 kW (shaft height 160-315 mm), rigid support"},
    {"name": "Group 2 flexible", "std": "10816-3", "desc": "15-300 kW, flexible support"},
    {"name": "Group 1 rigid", "std": "10816-3", "desc": "300 kW-50 MW (shaft height > 315 mm), rigid support"},
    {"name": "Group 1 flexible", "std": "10816-3", "desc": "300 kW-50 MW, flexible support"},
]
ZONE_TEXT = {"A": "new machine", "B": "long-term operation OK", "C": "limited operation - plan repair",
             "D": "damage may occur"}

# Reference geometries (docs/diagnostics.md): CWRU / SKF exact for 6205 and 6203, NSK ball count x diameter
# with pitch = (bore + OD) / 2 otherwise.  The firmware has its own table; these only feed the calculator.
BRG_REF = {
    "6205cwru": {"n": 9, "d": 7.94, "D": 39.04, "src": "CWRU / SKF 6205-2RS"},
    "6203cwru": {"n": 8, "d": 6.746, "D": 28.50, "src": "CWRU / SKF 6203-2RS"},
    "6000": {"n": 7, "d": 4.762, "D": 18.0}, "6001": {"n": 8, "d": 4.762, "D": 20.0},
    "6002": {"n": 9, "d": 4.762, "D": 23.5}, "6200": {"n": 8, "d": 4.762, "D": 20.0},
    "6201": {"n": 7, "d": 5.953, "D": 22.0}, "6202": {"n": 8, "d": 5.953, "D": 25.0},
    "6203": {"n": 8, "d": 6.747, "D": 28.5}, "6204": {"n": 8, "d": 7.938, "D": 33.5},
    "6205": {"n": 9, "d": 7.938, "D": 38.5}, "6206": {"n": 9, "d": 9.525, "D": 46.0},
    "6207": {"n": 9, "d": 11.112, "D": 53.5}, "6208": {"n": 9, "d": 11.906, "D": 60.0},
    "6300": {"n": 6, "d": 7.144, "D": 22.5}, "6302": {"n": 7, "d": 7.938, "D": 28.5},
    "6303": {"n": 7, "d": 8.731, "D": 32.0}, "6304": {"n": 7, "d": 9.525, "D": 36.0},
    "6305": {"n": 8, "d": 10.319, "D": 43.5}, "6306": {"n": 8, "d": 11.906, "D": 51.0},
}

TOL_WARN, TOL_WATCH = 0.15, 0.25          # natural frequency within +-15 % (resonance risk) / +-25 % (close)


def ref_geometry(lab) -> dict | None:
    """Geometry of a library label such as ``6205-2RS SKF`` or ``6304 NSK``."""
    s = str(lab or "")
    m = re.search(r"\b(6[0-3]\d\d)\b", s)
    if not m:
        return None
    code = m.group(1)
    exact = BRG_REF.get(code + "cwru") if re.search(r"cwru|skf", s, re.I) and code in ("6205", "6203") else None
    g = exact or BRG_REF.get(code)
    if not g:
        return None
    return {"n": g["n"], "d": g["d"], "D": g["D"], "ang": 0,
            "src": g.get("src") or f"NSK {code} (pitch ≈ (bore + OD) / 2)"}


def bearing_orders(n, d, D, ang) -> dict | None:
    """Defect frequencies in orders of the shaft speed, or None for an impossible geometry."""
    if not (is_num(n) and n >= 3 and is_num(d) and d > 0 and is_num(D) and D > d):
        return None
    r = d / D * math.cos(math.radians(float(ang) if is_num(ang) else 0.0))
    return {"bpfo": n / 2 * (1 - r), "bpfi": n / 2 * (1 + r), "bsf": D / (2 * d) * (1 - r * r), "ftf": 0.5 * (1 - r)}


def parse_bump(e: dict) -> dict:
    """A ``bump`` event (or a cached result) -> ``{freqs: [{f, amp, damp}], hits, time}``."""
    src = e.get("freqs") if isinstance(e.get("freqs"), list) else e.get("naturals") if isinstance(e.get("naturals"), list) else []
    amps = e.get("amps") or e.get("ampG") or e.get("amp") or []
    damp = e.get("damping") or e.get("dampingPct") or e.get("damp") or []
    amps = amps if isinstance(amps, list) else []
    damp = damp if isinstance(damp, list) else []
    out = []
    for i, x in enumerate(src):
        if isinstance(x, (list, tuple)):
            f = kit.to_float(x[0] if x else None)
            a = kit.to_float(x[1]) if len(x) > 1 else None
            dp = kit.to_float(x[2]) if len(x) > 2 else None
        elif isinstance(x, dict):
            f = kit.to_float(x.get("f") if x.get("f") is not None else x.get("freq") if x.get("freq") is not None
                             else x.get("hz"))
            a = kit.to_float(x.get("amp") if x.get("amp") is not None else x.get("ampG"))
            dp = kit.to_float(x.get("damping") if x.get("damping") is not None else x.get("dampingPct")
                              if x.get("dampingPct") is not None else x.get("damp"))
        else:
            f = kit.to_float(x)
            a = kit.to_float(amps[i]) if i < len(amps) else None
            dp = kit.to_float(damp[i]) if i < len(damp) else None
        if f is not None and f > 0:
            out.append({"f": f, "amp": a, "damp": dp})
    out.sort(key=lambda z: z["f"])
    hits = e.get("hits")
    return {"freqs": out, "hits": int(hits) if is_num(hits) else None, "time": time.time()}


def _clear_layout(lay: QtWidgets.QLayout) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif it.layout() is not None:
            _clear_layout(it.layout())


# ============================================================ small widgets ===
class ProfileButton(QtWidgets.QPushButton):
    """Two-line profile button (``1 · Pump 1`` / ``Motor · Motor NDE``); primary when active."""

    def __init__(self, index: int, on_click) -> None:
        super().__init__()
        self.index = index
        self.active = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 6, 14, 6)
        lay.setSpacing(1)
        self.t1 = QtWidgets.QLabel()
        self.t2 = QtWidgets.QLabel()
        for lb in (self.t1, self.t2):
            lb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(lb)
        self.setMinimumWidth(170)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda *_: on_click(index))
        THEME.changed.connect(self._restyle)
        self._restyle()

    def sizeHint(self) -> QtCore.QSize:
        h = self.layout().sizeHint()
        return QtCore.QSize(max(170, h.width()), h.height())

    def minimumSizeHint(self) -> QtCore.QSize:
        return self.layout().minimumSize()

    def set_state(self, title: str, sub: str, active: bool, enabled: bool) -> None:
        self.t1.setText(title)
        self.t2.setText(sub)
        if active != self.active:
            self.active = active
            theme.set_variant(self, "primary" if active else "")
        self.setEnabled(enabled)
        self.setAccessibleName(f"{title}, {sub}" + (", active" if active else ""))
        self.setToolTip("Active profile" if active else f"Switch to profile {self.index + 1}")
        self._restyle()

    def _restyle(self, *_a) -> None:
        ink = "accentInk" if self.active else ("text" if self.isEnabled() else "muted")
        sub = "accentInk" if self.active else "muted"
        self.t1.setStyleSheet(f"color: {theme.hex_color(ink)}; font-weight: 600; background: transparent;")
        self.t2.setStyleSheet(f"color: {theme.hex_color(sub)}; font-size: 8.5pt; background: transparent;")


class IsoBar(QtWidgets.QWidget):
    """Zones A-D of one ISO class (0 .. 1.5 x C/D) with a marker at the latest velocity (mm/s)."""

    def __init__(self, ab: float, bc: float, cd: float, value: float | None, tip: str = "") -> None:
        super().__init__()
        self.ab, self.bc, self.cd = ab, bc, cd
        self.value = float(value) if is_num(value) else None
        self.setMinimumWidth(150)
        self.setFixedHeight(22)
        if tip:
            self.setToolTip(tip)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    def set_value(self, value: float | None, tip: str = "") -> None:
        v = float(value) if is_num(value) else None
        if v != self.value:
            self.value = v
            self.update()
        if tip and tip != self.toolTip():
            self.setToolTip(tip)

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        top, bh = 4.0, h - 8.0
        mx = self.cd * 1.5
        xs = [0.0, self.ab / mx * w, self.bc / mx * w, self.cd / mx * w, w]
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(QtCore.QRectF(0, top, w, bh), 4, 4)
        p.save()
        p.setClipPath(clip)
        p.setPen(Qt.PenStyle.NoPen)
        for i, tok in enumerate(("zoneA", "zoneB", "zoneC", "zoneD")):
            p.setBrush(color(tok))
            p.drawRect(QtCore.QRectF(xs[i], top, xs[i + 1] - xs[i] + 0.5, bh))
        p.restore()
        if self.value is not None:
            x = min(1.0, max(0.0, self.value / mx)) * w
            x = min(max(x, 2.0), w - 2.0)
            p.setPen(QtGui.QPen(color("panel"), 1))
            p.setBrush(color("text"))
            p.drawRoundedRect(QtCore.QRectF(x - 1.5, 0, 3, h), 1.5, 1.5)
        p.end()


class TapDots(QtWidgets.QWidget):
    """One dot per tap: done = ok colour, still to come = grey."""

    def __init__(self) -> None:
        super().__init__()
        self.n, self.hits = 5, 0
        self.setFixedHeight(24)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    def set(self, n: int, hits: int) -> None:
        self.n, self.hits = max(1, int(n)), max(0, int(hits))
        self.setFixedWidth(self.n * 24)
        self.setToolTip(f"{min(self.hits, self.n)} of {self.n} taps")
        self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self.n):
            p.setBrush(color("ok") if i < self.hits else color("borderStrong"))
            p.drawEllipse(QtCore.QPointF(12 + 24 * i, self.height() / 2), 8, 8)
        p.end()


class ResonanceMap(QtWidgets.QWidget):
    """Natural frequencies (bars, +-tolerance bands) against the forcing frequencies (dashed lines, labelled;
    red when inside a band).  Hover names the nearest line."""

    def __init__(self) -> None:
        super().__init__()
        self.nat: list[dict] = []
        self.forc: list[dict] = []
        self.tol = TOL_WARN
        self._xmap = None
        self.setMinimumHeight(170)
        self.setMouseTracking(True)
        self.setAccessibleName("Resonance map: natural frequencies against forcing frequencies")
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    def set_data(self, nat: list[dict], forcing: list[dict], tol: float) -> None:
        self.nat, self.forc, self.tol = list(nat or []), list(forcing or []), tol or TOL_WARN
        self.update()

    @staticmethod
    def _short(name: str) -> str:
        s = re.sub(r" running speed|\s*\(.*\)", "", name.replace(" line frequency", "LF"))   # 2× line -> 2×LF
        return s.replace("Blade pass", "BPF").replace("Gear mesh", "GMF")

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color("panel2"))
        p.drawRoundedRect(QtCore.QRectF(0, 0, w, h), 8, 8)
        if not self.nat:
            self._xmap = None
            p.setPen(color("muted"))
            p.setFont(theme.font(9))
            p.drawText(QtCore.QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter,
                       "Run a bump test to map the natural frequencies")
            p.end()
            return
        allf = [x["f"] * (1 + self.tol) for x in self.nat] + [x["f"] for x in self.forc]
        xmax = max(allf) * 1.08
        qx, qy, qw, qh = 12.0, 42.0, w - 24.0, h - 42.0 - 26.0

        def X(f: float) -> float:
            return qx + f / xmax * qw

        self._xmap = X
        # axis + ticks
        p.setFont(theme.font(8))
        ticks, dec = kit.nice_ticks(0.0, xmax, max(3, int(qw // 90)))
        p.setPen(QtGui.QPen(color("axis"), 1))
        p.drawLine(QtCore.QPointF(qx, qy + qh), QtCore.QPointF(qx + qw, qy + qh))
        for t in ticks:
            x = X(t)
            p.setPen(QtGui.QPen(color("grid"), 1))
            p.drawLine(QtCore.QPointF(x, qy), QtCore.QPointF(x, qy + qh))
            p.setPen(color("muted"))
            p.drawText(QtCore.QRectF(x - 30, qy + qh + 3, 60, 16), Qt.AlignmentFlag.AlignHCenter, f"{t:.{dec}f}")
        p.drawText(QtCore.QRectF(qx + qw - 60, qy + qh + 3, 60, 16), Qt.AlignmentFlag.AlignRight, "Hz")
        # natural frequencies with their tolerance bands
        amp_max = max([x["amp"] for x in self.nat if is_num(x.get("amp"))] or [0.0])
        s1 = theme.series(0)
        band = QtGui.QColor(s1)
        band.setAlphaF(0.14)
        for x in self.nat:
            x0, x1 = X(x["f"] * (1 - self.tol)), X(x["f"] * (1 + self.tol))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(band)
            p.drawRect(QtCore.QRectF(x0, qy, x1 - x0, qh))
            frac = 0.35 + 0.65 * (x["amp"] / amp_max) if amp_max > 0 and is_num(x.get("amp")) else 1.0
            p.setBrush(s1)
            p.drawRect(QtCore.QRectF(round(X(x["f"])) - 1.5, qy + qh * (1 - frac), 3, qh * frac))
        # forcing frequencies: dashed lines, labels in up to two rows of pills
        fm = QtGui.QFontMetricsF(theme.font(8))
        row_right = [-math.inf, -math.inf]
        for fo in sorted(self.forc, key=lambda z: z["f"]):
            in_band = any(abs(fo["f"] - x["f"]) / x["f"] <= self.tol for x in self.nat)
            c = color("alarm") if in_band else color("text2")
            px = round(X(fo["f"])) + 0.5
            pen = QtGui.QPen(c, 1.5 if in_band else 1.0)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QtCore.QPointF(px, qy), QtCore.QPointF(px, qy + qh))
            text = self._short(fo["name"])
            tw = fm.horizontalAdvance(text) + 10
            r = next((i for i, right in enumerate(row_right) if px - tw / 2 > right + 3), -1)
            if r < 0:
                continue                         # no room: the hover still names it
            left = min(max(0.0, px - tw / 2), w - tw)
            rect = QtCore.QRectF(left, 3 + r * 18, tw, 16)
            p.setPen(QtGui.QPen(color("alarm") if in_band else color("border"), 1))
            p.setBrush(color("panel"))
            p.drawRoundedRect(rect, 8, 8)
            p.setPen(c)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
            row_right[r] = left + tw
        p.end()

    def mouseMoveEvent(self, e: QtGui.QMouseEvent) -> None:
        if self._xmap is None or not self.nat:
            QtWidgets.QToolTip.hideText()
            return
        x = e.position().x()
        items = [(n["f"], "natural frequency", n.get("amp")) for n in self.nat] + \
                [(fo["f"], fo["name"], None) for fo in self.forc]
        best = min(items, key=lambda it: abs(self._xmap(it[0]) - x))
        if abs(self._xmap(best[0]) - x) > 24:
            QtWidgets.QToolTip.hideText()
            return
        amp = f"  ({best[2]:.3f} g)" if is_num(best[2]) else ""
        QtWidgets.QToolTip.showText(e.globalPosition().toPoint(),
                                    f"{kit.fmt_hz_short(best[0])} Hz  ·  {kit.fmt_cpm(best[0])} CPM\n{best[1]}{amp}", self)

    def leaveEvent(self, _e) -> None:
        QtWidgets.QToolTip.hideText()


# ===================================================================== view ===
class MachineView(View):
    view_id, title, subtitle, icon, order = (
        "machine", "Machine", "Profiles, bearings, forcing frequencies and bump test", "machine", 60)
    scrollable = False            # own scroll area: the apply bar stays visible while the page scrolls

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.form = kit.SettingsForm(self._dev)
        self.form.changed.connect(self._on_form_change)
        self.rpm_mode = "auto"     # 'auto' (measured, else profile RPM) | 'manual'
        self.bump = {"running": False, "hits": 0, "target": 0, "result": None}
        self.names = ["", "", "", ""]
        self.modes = kit.ModeTracker()       # bump test running: newest of the mode event and LIVE
        self.thr_note: QtWidgets.QLabel | None = None
        self.speed_note: QtWidgets.QLabel | None = None
        self._live_at = 0.0
        self._iso_sig: tuple | None = None
        self._iso_bars: list[IsoBar] = []
        self._build()
        st = self.store
        st.deviceChanged.connect(self._on_device)
        st.connected.connect(self._on_connected)
        st.disconnected.connect(self._on_disconnected)
        st.reconnecting.connect(lambda *_: self._render_all())     # the link is gone for now: disable actions
        st.schema.connect(self._on_schema)
        st.settings.connect(self._on_settings)
        st.hello.connect(lambda *_: self._render_profiles())
        st.deviceEvent.connect(self._on_event)
        st.live.connect(self._on_live)
        st.features.connect(lambda *_: self._render_bearing() if self.is_shown else None)
        ctx.prefs.changed.connect(self._on_pref)
        self._rebuild_form()
        if self._online():
            self.bump["result"] = self._load_bump_cache()
        self._render_all()

    # -------------------------------------------------------------- helpers --
    def _dev(self):
        return self.store.device

    def _online(self) -> bool:
        return self.ctx.connected_device is not None

    def _desc(self, key: str) -> dict | None:
        d = self._dev()
        return d.schema_by_key.get(key) if d is not None else None

    def _cur(self, key: str) -> str | None:
        """The value as the user currently sees it (a staged edit wins)."""
        return self.form.current(key) if self.form is not None else kit.device_raw(self._dev(), key)

    def _cur_num(self, key: str) -> float | None:
        return kit.to_float(self._cur(key))

    def _live(self) -> dict | None:
        d = self._dev()
        return d.live if d is not None else None

    def _active_profile(self) -> int:
        d = self._dev()
        raw = kit.to_float(kit.device_raw(d, "profile"))
        if raw is not None:
            return int(max(1, min(4, raw))) - 1
        lv = self._live() or {}
        if is_num(lv.get("activeProfile")):
            return int(lv["activeProfile"])
        h = (d.hello if d is not None else None) or {}
        if is_num(h.get("active")):
            return int(h["active"])
        return 0

    # ---------------------------------------------------------------- build --
    def _build(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        # apply bar: stays on top while the page scrolls
        self.apply_bar = QtWidgets.QFrame()
        self.apply_bar.setObjectName("banner")
        theme.set_variant(self.apply_bar, "watch")
        al = QtWidgets.QHBoxLayout(self.apply_bar)
        al.setContentsMargins(14, 8, 10, 8)
        al.setSpacing(10)
        self.ab_badge = Badge("", "watch")
        self.ab_text = label("", "muted")
        self.btn_apply = button("Apply", "primary", tip="Write the edited settings to the device", on_click=self._apply)
        self.btn_revert = button("Revert", None, tip="Drop the edits", on_click=lambda: self.form.revert())
        for w in (self.ab_badge, self.ab_text):
            al.addWidget(w)
        al.addStretch(1)
        al.addWidget(self.btn_apply)
        al.addWidget(self.btn_revert)
        self.apply_bar.hide()
        outer.addWidget(self.apply_bar)

        self.page_scroll = QtWidgets.QScrollArea()
        self.page_scroll.setObjectName("viewScroll")
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 4, 16)
        lay.setSpacing(12)
        self.page_scroll.setWidget(content)
        outer.addWidget(self.page_scroll, 1)

        lay.addWidget(ViewHeader(self.title, self.subtitle))
        lay.addWidget(self._build_profiles())
        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(12)
        row1.addWidget(self._build_editor(), 1)
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(12)
        right.addWidget(self._build_bearing())
        right.addWidget(self._build_forcing())
        right.addStretch(1)
        row1.addLayout(right, 1)
        lay.addLayout(row1)
        lay.addWidget(self._build_iso())
        lay.addWidget(self._build_bump())
        lay.addStretch(1)

    def _build_profiles(self) -> QtWidgets.QWidget:
        card = Card("Machine profile")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self.profile_buttons = [ProfileButton(i, self._switch_profile) for i in range(4)]
        for b in self.profile_buttons:
            row.addWidget(b)
        row.addStretch(1)
        card.add(row)
        self.profile_hint = label("", "muted", wrap=True)
        card.add(self.profile_hint)
        return card

    def _build_editor(self) -> QtWidgets.QWidget:
        card = Card("Profile settings")
        self.editor_empty = QtWidgets.QWidget()
        el = QtWidgets.QVBoxLayout(self.editor_empty)
        el.setContentsMargins(0, 18, 0, 18)
        self.ee_title = label("", "h3")
        self.ee_text = label("", "muted", wrap=True)
        for lb in (self.ee_title, self.ee_text):     # no layout alignment: a wrapping label must get the width
            lb.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            el.addWidget(lb)
        self.editor_box = QtWidgets.QWidget()
        self.editor_lay = QtWidgets.QVBoxLayout(self.editor_box)
        self.editor_lay.setContentsMargins(0, 0, 0, 0)
        self.editor_lay.setSpacing(16)
        card.add(self.editor_empty)
        card.add(self.editor_box)
        card.body.addStretch(1)
        return card

    def _build_bearing(self) -> QtWidgets.QWidget:
        card = Card("Bearing & defect frequencies")
        self.brg_box = QtWidgets.QWidget()
        self.brg_lay = QtWidgets.QVBoxLayout(self.brg_box)
        self.brg_lay.setContentsMargins(0, 0, 0, 0)
        card.add(self.brg_box)
        self.brg_ref = Card("", soft=True, margins=12, spacing=4)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        self.brg_ref_name = QtWidgets.QLabel()
        self.brg_ref_name.setTextFormat(Qt.TextFormat.RichText)
        self.brg_ref_geo = label("", "muted", wrap=True)
        top.addWidget(self.brg_ref_name)
        top.addWidget(self.brg_ref_geo, 1)
        self.brg_ref.add(top)
        self.brg_ref_src = label("", "small", wrap=True)
        self.brg_ref.add(self.brg_ref_src)
        self.btn_copy = button("Copy to custom geometry", "ghost", tip="Stage this geometry as a custom bearing",
                               on_click=self._copy_geo)
        brow = QtWidgets.QHBoxLayout()
        brow.addWidget(self.btn_copy)
        brow.addStretch(1)
        self.brg_ref.add(brow)
        self.brg_ref.hide()
        card.add(self.brg_ref)
        self.geo_box = QtWidgets.QWidget()
        gl = QtWidgets.QVBoxLayout(self.geo_box)
        gl.setContentsMargins(0, 4, 0, 0)
        gl.setSpacing(0)
        gl.addWidget(kit.section_title("Custom geometry"))
        self.geo_fields = QtWidgets.QWidget()
        self.geo_lay = QtWidgets.QVBoxLayout(self.geo_fields)
        self.geo_lay.setContentsMargins(0, 0, 0, 0)
        self.geo_lay.setSpacing(0)
        gl.addWidget(self.geo_fields)
        self.geo_box.hide()
        card.add(self.geo_box)
        srow = QtWidgets.QHBoxLayout()
        srow.setSpacing(8)
        srow.addWidget(label("Speed", "h3"))
        self.rpm_input = QtWidgets.QLineEdit()
        self.rpm_input.setFixedWidth(96)
        self.rpm_input.setValidator(QtGui.QDoubleValidator(0.0, 100000.0, 2, self.rpm_input))
        self.rpm_input.setAccessibleName("Speed for the calculation (RPM)")
        self.rpm_input.setToolTip("Speed for the calculation (RPM); type to override the measured / profile speed")
        self.rpm_input.textEdited.connect(self._on_rpm_typed)
        srow.addWidget(self.rpm_input)
        srow.addWidget(label("RPM", "muted"))
        self.rpm_src = label("", "muted", wrap=True)
        srow.addWidget(self.rpm_src, 1)
        self.btn_rpm_auto = button("Use measured / profile", "ghost", on_click=self._rpm_auto)
        self.btn_rpm_auto.hide()
        srow.addWidget(self.btn_rpm_auto)
        card.add(srow)
        self.brg_table = kit.GridTable([
            ("Defect", "l"), ("× 1X", "r"), ("Hz", "r"), ("CPM", "r"),
            ("Accel env", "r", "Envelope SNR measured by the accelerometer [dB] (harmonics)"),
            ("Mic env", "r", "Envelope SNR measured by the external microphone [dB] (harmonics)")])
        card.add(self.brg_table)
        self.brg_note = label("", "muted", wrap=True)
        card.add(self.brg_note)
        return card

    def _build_forcing(self) -> QtWidgets.QWidget:
        card = Card("Forcing frequencies")
        card.add(label("What this machine can excite at the speed above, and which sensor can see it.", "muted",
                       wrap=True))
        self.forc_table = kit.GridTable([("Source", "l"), ("Hz", "r"), ("CPM", "r"), ("Order", "r"), ("Seen by", "l"),
                                         ("Resonance", "l")])
        card.add(self.forc_table)
        self.forc_note = label("", "muted", wrap=True)
        card.add(self.forc_note)
        return card

    def _build_iso(self) -> QtWidgets.QWidget:
        card = Card("ISO severity helper")
        self.iso_intro = label("", "muted", wrap=True)
        card.add(self.iso_intro)
        self.iso_table = kit.GridTable([("Class", "l"), ("A/B", "r"), ("B/C", "r"), ("C/D", "r"), ("Zones", "l"),
                                        ("", "l")])
        card.add(self.iso_table)
        self.iso_now = label("", None, wrap=True)
        self.iso_rigid = label("", "muted", wrap=True)
        self.iso_legacy = label("Legacy classes I-IV come from ISO 10816-1 Annex B / ISO 2372; ISO 20816 supersedes "
                                "both. Severity is the highest reading over all positions and directions.", "muted",
                                wrap=True)
        for w in (self.iso_now, self.iso_rigid, self.iso_legacy):
            w.setTextFormat(Qt.TextFormat.RichText)
            card.add(w)
        card.body.addStretch(1)
        return card

    def _build_bump(self) -> QtWidgets.QWidget:
        card = Card("Bump test (natural frequencies)")
        card.add(label("With the machine switched OFF and secured, tap the structure next to the sensor with a soft "
                       "mallet (rubber or plastic), once per prompt, and let it ring out (~2 s) before the next tap. "
                       "The device averages the taps and finds the structure's natural frequencies. A running speed, "
                       "2X, blade pass or gear mesh within ±15 % of one of them is amplified by resonance.", "muted",
                       wrap=True))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(label("Taps", "muted"))
        n = self.ctx.prefs.get("machine.bumpHits", 5)
        self.b_hits = kit.NoWheelSpin(1, 10, int(n) if is_num(n) else 5)
        self.b_hits.setAccessibleName("Number of taps")
        row.addWidget(self.b_hits)
        self.b_start = button("Start bump test", "primary", on_click=self._start_bump)
        self.b_cancel = button("Cancel", None, on_click=self._cancel_task)
        self.b_cancel.hide()
        row.addWidget(self.b_start)
        row.addWidget(self.b_cancel)
        row.addStretch(1)
        card.add(row)
        self.b_state = QtWidgets.QWidget()
        sl = QtWidgets.QHBoxLayout(self.b_state)
        sl.setContentsMargins(0, 4, 0, 4)
        sl.setSpacing(12)
        self.b_dots = TapDots()
        self.b_step = QtWidgets.QLabel()
        self.b_step.setTextFormat(Qt.TextFormat.RichText)
        self.b_wait = label("", "muted")
        sl.addWidget(self.b_dots)
        sl.addWidget(self.b_step)
        sl.addWidget(self.b_wait)
        sl.addStretch(1)
        self.b_state.hide()
        card.add(self.b_state)
        self.b_table = kit.GridTable([("#", "l"), ("Natural frequency", "r"), ("CPM", "r"), ("Amplitude", "r"),
                                      ("Damping", "r"), ("Nearest excitation", "l"), ("Risk", "l")], stretch=5)
        self.b_table.hide()
        card.add(self.b_table)
        self.reso = ResonanceMap()
        card.add(self.reso)
        self.b_meta = label("", "muted", wrap=True)
        card.add(self.b_meta)
        return card

    # ------------------------------------------------------------ lifecycle --
    def on_show(self) -> None:
        if not self.form.fields and self._online():
            self._rebuild_form()
        self._render_all()

    def on_theme(self) -> None:
        if self.is_shown:
            self._render_all()

    def _on_device(self, _dev) -> None:
        self.names = ["", "", "", ""]
        self.modes.reset()
        self.bump = {"running": False, "hits": 0, "target": 0, "result": None}
        self._rebuild_form()
        self._render_all()

    def _on_connected(self, _info) -> None:
        self._rebuild_form()
        self.bump["result"] = self._load_bump_cache()
        self._render_all()

    def _on_disconnected(self, _reason) -> None:
        self.bump["running"] = False
        self._rebuild_form()
        self._render_all()

    def _on_schema(self, _schema) -> None:
        self._rebuild_form()
        self._render_all()

    def _on_settings(self, det) -> None:
        changed = det.get("changed") if isinstance(det, dict) else None
        self.form.device_changed(changed if isinstance(changed, list) else None)
        self._render_profiles()

    def _on_pref(self, key: str, _v) -> None:
        if key.startswith("units.") and self.is_shown:
            self._render_iso()
            self._render_bump_table()

    def _on_live(self, _obj) -> None:
        if not self.is_shown:
            return
        now = time.monotonic()
        if now - self._live_at < 1.0:          # speed / velocity refresh: 1 Hz is plenty
            return
        self._live_at = now
        self._render_speed_source()
        if self.rpm_mode == "auto":
            self._render_bearing()
            self._render_forcing()
            self._render_bump_table()
        self._render_iso()
        self._render_bump()

    def _on_event(self, e) -> None:
        if not isinstance(e, dict):
            return
        self.modes.on_event(e)
        ev = e.get("ev")
        if ev == "bump":
            self._on_bump_event(e)
        elif ev == "profile":
            # profile switched on the device itself: the values of the new profile are needed
            self.form.revert()
            dev = self._dev()
            if dev is not None and dev.is_connected:
                self.run(self._after_profile_event(dev))
        elif ev == "mode":
            if e.get("mode") != "bump":
                self.bump["running"] = False
            self._render_bump()

    async def _after_profile_event(self, dev) -> None:
        try:
            await dev.refresh_settings()
        except Exception:  # noqa: BLE001 - the settings event re-renders anyway
            pass
        self.bump["result"] = self._load_bump_cache()
        self._render_all()

    def _render_all(self) -> None:
        self._render_profiles()
        self._render_apply_bar()
        self._render_dependent()
        self._render_bearing()
        self._render_forcing()
        self._render_iso()
        self._render_bump()

    # ============================================================= profiles ===
    def _render_profiles(self) -> None:
        dev = self._dev()
        hello = (dev.hello if dev is not None else None) or {}
        profs = hello.get("profiles")
        if isinstance(profs, list):
            for i, n in enumerate(profs[:4]):
                if n and not self.names[i]:
                    self.names[i] = str(n)
        act = self._active_profile()
        nm = kit.device_raw(dev, "m.name")
        if nm:
            self.names[act] = nm
        on = self._online()
        type_d, point_d = self._desc("m.type"), self._desc("m.point")
        for i, b in enumerate(self.profile_buttons):
            is_act = on and i == act
            sub = f"Profile {i + 1}"
            if is_act:
                t = kit.format_raw(type_d, kit.device_raw(dev, "m.type")) if type_d else ""
                p = kit.format_raw(point_d, kit.device_raw(dev, "m.point")) if point_d else ""
                sub = " · ".join(x for x in (t, p) if x and x != DASH) or sub
            b.set_state(f"{i + 1} · {self.names[i] or f'Machine {i + 1}'}", sub, is_act, on)
        self.profile_hint.setText(
            f"Everything below belongs to profile {act + 1}. The device measures and diagnoses against the active "
            "profile, and the trend log records it." if on else "Connect a device to edit its machine profiles.")

    def _switch_profile(self, i: int) -> None:
        dev = self.ctx.connected_device
        if dev is None or i == self._active_profile():
            return
        n = len(self.form.pending)
        if n and not self.ctx.confirm(f"Discard {n} unapplied change(s) and switch to profile {i + 1}?",
                                      "Switch profile", "Discard and switch", danger=True):
            return
        self.form.revert()
        self.run(self._switch_profile_async(dev, i))

    async def _switch_profile_async(self, dev, i: int) -> None:
        try:
            r = await dev.set_profile(i + 1)          # "profile n", then the settings are read again
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
            self.bump["result"] = self._load_bump_cache()
            self.toast(f"Profile {i + 1} active", "ok")
        except Exception as e:  # noqa: BLE001
            self.toast("Profile switch failed: " + (str(e) or e.__class__.__name__), "error")
        self._render_all()

    # =============================================================== editor ===
    def _rebuild_form(self) -> None:
        """(Re)create the fields from the schema.  The bearing fields live in the bearing card but belong to the
        same form, so one Apply writes everything.  Staged edits survive the rebuild."""
        keep = dict(self.form.pending) if self.form is not None else {}
        for lay in (self.editor_lay, self.brg_lay, self.geo_lay):
            _clear_layout(lay)
        self.thr_note = self.speed_note = None
        old = self.form
        self.form = kit.SettingsForm(self._dev)
        self.form.changed.connect(self._on_form_change)
        if old is not None:
            try:
                old.changed.disconnect(self._on_form_change)
            except (RuntimeError, TypeError):
                pass
            old.fields.clear()
        dev = self._dev()
        schema = (dev.schema if dev is not None else None) or []
        if not self._online():
            self._show_editor_empty("Not connected", "Connect a device (or start the demo) to edit the machine profile.")
            self._on_form_change()
            return
        if not schema:
            self._show_editor_empty("Loading…", "Waiting for the settings registry from the device.")
            self._on_form_change()
            return
        self.editor_empty.hide()
        self.editor_box.show()
        by_key = {d.get("key"): d for d in schema if d.get("key")}
        profile_keys = [d for d in schema if d.get("key") and d["key"] != "profile"
                        and (kit.has(d, "profile") or str(d["key"]).startswith("m."))]
        used = set(BEARING_KEYS)
        for sid, title, keys in SECTIONS:
            box, v = self._section(title)
            n = 0
            for key in keys:
                dd = by_key.get(key)
                if not dd:
                    continue
                used.add(key)
                if n:
                    v.addWidget(divider())
                v.addWidget(self.form.field(dd))
                n += 1
            note = label("", "muted", wrap=True) if sid in ("speed", "thresholds") else None
            if note is not None:
                v.addWidget(note)
            if n:
                self.editor_lay.addWidget(box)
                if sid == "speed":
                    self.speed_note = note
                elif sid == "thresholds":
                    self.thr_note = note
            else:
                box.deleteLater()
        rest = [d for d in profile_keys if d["key"] not in used]
        if rest:
            box, v = self._section("More")
            for i, dd in enumerate(rest):
                if i:
                    v.addWidget(divider())
                v.addWidget(self.form.field(dd))
            self.editor_lay.addWidget(box)
        bd = by_key.get("m.brg")
        if bd:
            self.brg_lay.addWidget(self.form.field(bd))
        n = 0
        for key in GEOMETRY_KEYS:
            dd = by_key.get(key)
            if dd:
                if n:
                    self.geo_lay.addWidget(divider())
                self.geo_lay.addWidget(self.form.field(dd))
                n += 1
        for k, v in keep.items():
            f = self.form.fields.get(k)
            if f is not None:
                self.form.pending[k] = v
                f.set_error(kit.validate(f.d, v))
        self.form.render_all()
        self._on_form_change()

    @staticmethod
    def _section(title: str) -> tuple[QtWidgets.QWidget, QtWidgets.QVBoxLayout]:
        box = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(kit.section_title(title))
        return box, v

    def _show_editor_empty(self, title: str, text: str) -> None:
        self.ee_title.setText(title)
        self.ee_text.setText(text)
        self.editor_empty.show()
        self.editor_box.hide()

    def _on_form_change(self, *_a) -> None:
        self._render_apply_bar()
        self._render_dependent()
        self._render_bearing()
        self._render_forcing()
        self._render_iso()
        self._render_bump_table()

    def _render_apply_bar(self) -> None:
        n = len(self.form.pending)
        busy = self.form.busy
        self.apply_bar.setVisible(bool(n) or busy)
        if not (n or busy):
            return
        bad = len(self.form.invalid_keys())
        self.ab_badge.set(f"{n} unapplied change{'' if n == 1 else 's'}", "watch")
        self.ab_text.setText(f"{bad} invalid value(s) - fix before applying" if bad
                             else f"Profile {self._active_profile() + 1}")
        self.btn_apply.setText("Applying…" if busy else "Apply")
        self.btn_apply.setEnabled(not bad and not busy and self._online())
        self.btn_revert.setEnabled(not busy)

    def _apply(self) -> None:
        if self.form.pending and not self.form.busy:
            self.run(self._apply_async())

    async def _apply_async(self) -> None:
        res = await self.form.apply()
        if res["failed"]:
            self.toast(f"{len(res['failed'])} rejected: " +
                       ", ".join(f"{x['key']} ({x['err']})" for x in res["failed"]), "error")
        elif res["ok"]:
            self.toast(f"Profile {self._active_profile() + 1}: {len(res['ok'])} setting(s) applied", "ok")
        self._render_profiles()
        self._on_form_change()

    def _render_dependent(self) -> None:
        """Dim the settings that the current mode ignores (the firmware keeps them)."""
        def dim(key: str, on: bool) -> None:
            f = self.form.fields.get(key)
            if f is not None:
                f.set_dim(on)

        manual = self._cur("m.speed") == "1"
        dim("m.rpmtol", manual)
        if self.speed_note is not None:
            self.speed_note.setText("Manual: the RPM above is used as the exact running speed (no search)." if manual
                                    else "Auto: the running speed is searched in the spectrum within ± tolerance around "
                                         "the RPM above.")
        iso_mode = self._cur("m.alarm") != "1"
        for k in ("m.velw", "m.vela"):
            dim(k, iso_mode)
        if self.thr_note is not None:
            self.thr_note.setText(
                "ISO zones: the velocity limits come from the zone boundaries of the selected class (see the ISO "
                "helper); the custom velocity limits are ignored." if iso_mode else
                "Custom: warning and alarm use the velocity limits above. Use the ISO helper as a guide.")

    # ============================================================== bearing ===
    def _calc_rpm(self) -> float | None:
        """Speed for the calculators: typed (manual), else the live estimate, else the profile RPM."""
        if self.rpm_mode == "manual":
            v = kit.to_float(self.rpm_input.text())
            return v if v is not None and v > 0 else None
        lv = self._live() or {}
        if is_num(lv.get("rpm")) and lv["rpm"] > 0 and (not is_num(lv.get("speedConf")) or lv["speedConf"] >= 0.3):
            return float(lv["rpm"])
        p = self._cur_num("m.rpm")
        return p if p is not None and p > 0 else None

    def _render_speed_source(self) -> None:
        lv = self._live() or {}
        rpm = self._calc_rpm()
        if self.rpm_mode != "manual" and not self.rpm_input.hasFocus():
            self.rpm_input.setText(str(round(rpm)) if rpm else "")
        src = "enter a speed"
        if self.rpm_mode == "manual":
            src = "manual entry"
        elif is_num(lv.get("rpm")) and lv["rpm"] > 0 and (not is_num(lv.get("speedConf")) or lv["speedConf"] >= 0.3):
            src = "measured" + (f" ({round(lv['speedConf'] * 100)} % confidence)" if is_num(lv.get("speedConf")) else "")
        elif rpm:
            src = "profile RPM"
        self.rpm_src.setText(src + (f" · 1X = {kit.fmt_hz_short(rpm / 60)} Hz" if rpm else ""))
        self.btn_rpm_auto.setVisible(self.rpm_mode == "manual")

    def _on_rpm_typed(self, _text: str) -> None:
        self.rpm_mode = "manual"
        self._render_speed_source()
        self._render_bearing()
        self._render_forcing()
        self._render_bump_table()

    def _rpm_auto(self) -> None:
        self.rpm_mode = "auto"
        self.rpm_input.clearFocus()
        self._render_speed_source()
        self._render_bearing()
        self._render_forcing()
        self._render_bump_table()

    def _current_bearing(self) -> dict | None:
        bd = self._desc("m.brg")
        if bd is None:
            return None
        sel = kit.to_float(self._cur("m.brg"))
        if sel is None or sel <= 0:
            return {"none": True}
        if int(sel) == 1:
            o = bearing_orders(self._cur_num("m.brg.n"), self._cur_num("m.brg.d"), self._cur_num("m.brg.pd"),
                               self._cur_num("m.brg.ang"))
            return {"custom": True, "orders": o, "label": "Custom geometry"}
        opts = kit.options(bd)
        idx = int(sel)
        lab = str(opts[idx]) if 0 <= idx < len(opts) else str(idx)
        g = ref_geometry(lab)
        return {"library": True, "label": lab, "geo": g,
                "orders": bearing_orders(g["n"], g["d"], g["D"], g["ang"]) if g else None}

    @staticmethod
    def _snr(env: dict | None, k: str) -> QtWidgets.QWidget:
        v = (env or {}).get(k) if isinstance(env, dict) else None
        if not isinstance(v, list) or not v or not is_num(v[0]):
            return label(DASH, "muted")
        text = f"{float(v[0]):.1f} dB" + (f" ({v[1]}×)" if len(v) > 1 and v[1] else "")
        if v[0] >= 10:
            return Badge(text, "warn")
        if v[0] >= 6:
            return Badge(text, "watch")
        return label(text)

    def _render_bearing(self) -> None:
        b = self._current_bearing()
        self.brg_ref.hide()
        self.geo_box.setVisible(bool(b and b.get("custom")))
        self._render_speed_source()

        def empty(note: str) -> None:
            self.brg_table.set_rows([])
            self.brg_table.hide()
            self.brg_note.setText(note)

        if b is None:
            empty("The device does not report bearing settings." if self._online() else "")
            return
        if b.get("none"):
            empty("No bearing selected: the bearing rules use only generic indicators (HF energy, kurtosis, "
                  "non-synchronous lines).")
            return
        if b.get("library"):
            self.brg_ref.show()
            g = b.get("geo")
            self.brg_ref_name.setText(f"<b>{kit.esc(b['label'])}</b>")
            if g:
                self.brg_ref_geo.setText(f"·  {g['n']} balls · ø {kit.num_text(g['d'])} mm · pitch ø "
                                         f"{kit.num_text(g['D'])} mm · {g['ang']}°")
                self.brg_ref_src.setText(f"Geometry: {g['src']}. The device uses its own library entry; values may "
                                         "differ slightly.")
                self.btn_copy.show()
                self.btn_copy.setEnabled(self._desc("m.brg.n") is not None and self._online())
            else:
                self.brg_ref_geo.setText("")
                self.brg_ref_src.setText("The geometry of this library entry is stored in the firmware; the device "
                                         "computes its defect frequencies.")
                self.btn_copy.hide()
        o = b.get("orders")
        if not o:
            empty("Enter a valid geometry: at least 3 rolling elements and a pitch diameter larger than the ball "
                  "diameter." if b.get("custom") else "")
            return
        rpm = self._calc_rpm()
        f1 = rpm / 60 if rpm else None
        dev = self._dev()
        feats = (dev.features if dev is not None else None) or {}
        env_a = ((feats.get("adxl") or {}).get("env") or {}).get("defects")
        env_m = ((feats.get("xmic") or {}).get("env") or {}).get("defects")
        rows = []
        for name, what, order, k in (("BPFO", "outer race", o["bpfo"], "bpfo"), ("BPFI", "inner race", o["bpfi"], "bpfi"),
                                     ("BSF", "ball spin", o["bsf"], None), ("2×BSF", "ball defect", 2 * o["bsf"], "bsf"),
                                     ("FTF", "cage", o["ftf"], "ftf")):
            f = order * f1 if f1 else None
            rows.append([kit.two_line(name, what, inline=True), kit.fmt_order(order), kit.fmt_hz_short(f),
                         kit.fmt_cpm(f), self._snr(env_a, k) if k else "", self._snr(env_m, k) if k else ""])
        self.brg_table.set_rows(rows)
        self.brg_table.show()
        self.brg_note.setText("Defect lines appear in the envelope spectrum (Vibration view). Real bearings slip "
                              "slightly: expect the lines within ±2-3 % of these values. A ball defect repeats at 2×BSF, "
                              "often with ±FTF sidebands; inner-race lines carry ±1X sidebands.")

    def _copy_geo(self) -> None:
        b = self._current_bearing()
        g = (b or {}).get("geo")
        if not g:
            return
        self.form.stage("m.brg", "1")
        self.form.stage("m.brg.n", str(g["n"]))
        self.form.stage("m.brg.d", kit.num_text(g["d"]))
        self.form.stage("m.brg.pd", kit.num_text(g["D"]))
        self.form.stage("m.brg.ang", kit.num_text(g.get("ang") or 0))
        self.toast("Geometry copied - adjust it and press Apply", "info")

    # ============================================================= forcing ===
    def _bandwidths(self) -> dict:
        """Usable bandwidths (sample rate / 2.56): the last capture, else the settings."""
        dev = self._dev()
        feats = (dev.features if dev is not None else None) or {}

        def raw(k: str) -> float | None:
            return kit.to_float(kit.device_raw(dev, k))

        adxl_on = kit.device_raw(dev, "adxl.en") != "0"
        xmic_on = kit.device_raw(dev, "xmic.en") != "0"
        pdm_on = kit.device_raw(dev, "pdm.en") != "0"
        # I2C boards clamp the ODR to 1600 Hz (BoardConfig.h), SPI boards reach 3200 Hz
        hello = (dev.hello if dev is not None else None) or {}
        bus = str((((hello.get("sensors") or {}).get("adxl")) or {}).get("bus") or "")
        odr_max = 3200.0 if "spi" in bus.lower() else 1600.0
        fa = feats.get("adxl") or {}
        if is_num(fa.get("fmax")):
            accel = float(fa["fmax"])
        else:
            odr = raw("adxl.odr")
            accel = min(odr, odr_max) / 2.56 if odr and odr > 0 else 312.0
        mic_fs = max((raw("xmic.rate") or 32000.0) if xmic_on else 0.0, (raw("pdm.rate") or 16000.0) if pdm_on else 0.0)
        return {"accel": accel if adxl_on else 0.0, "mic": mic_fs / 2.56, "mic_on": xmic_on or pdm_on}

    def _forcing_list(self) -> list[dict]:
        rpm = self._calc_rpm()
        if not rpm:
            return []
        f1 = rpm / 60
        out = [{"name": "1X running speed", "f": f1, "why": "unbalance, bent shaft"},
               {"name": "2X", "f": 2 * f1, "why": "misalignment, looseness"},
               {"name": "3X", "f": 3 * f1, "why": "misalignment, looseness"}]
        line = self._cur_num("m.line")
        if line and line > 0:
            out.append({"name": "2× line frequency", "f": 2 * line, "why": "electrical / magnetic"})
        blades = self._cur_num("m.blades")
        if blades and blades > 0:
            out.append({"name": f"Blade pass ({kit.num_text(blades)})", "f": blades * f1, "why": "flow, blade rub"})
        teeth = self._cur_num("m.teeth")
        if teeth and teeth > 0:
            out.append({"name": f"Gear mesh ({kit.num_text(teeth)} teeth)", "f": teeth * f1, "why": "gear wear"})
        poles = self._cur_num("m.poles")
        if poles and poles > 0 and line and line > 0:
            ns = 120 * line / poles
            slip = (ns - rpm) / ns
            if 0 < slip < 0.15:
                out.append({"name": "Pole pass", "f": poles * (ns - rpm) / 60,
                            "why": f"rotor bars (sidebands at 1X ± Fp), slip {slip * 100:.1f} %"})
        b = self._current_bearing()
        if b and b.get("orders"):
            o = b["orders"]
            out += [{"name": "BPFO", "f": o["bpfo"] * f1, "why": "outer race"},
                    {"name": "BPFI", "f": o["bpfi"] * f1, "why": "inner race"},
                    {"name": "2×BSF", "f": 2 * o["bsf"] * f1, "why": "rolling element"},
                    {"name": "FTF", "f": o["ftf"] * f1, "why": "cage"}]
        for x in out:
            x["order"] = x["f"] / f1
        return out

    def _nearest_natural(self, f: float) -> dict | None:
        r = self.bump["result"]
        if not r or not r.get("freqs") or not is_num(f):
            return None
        best = None
        for fn in r["freqs"]:
            sep = (f - fn["f"]) / fn["f"]
            if best is None or abs(sep) < abs(best["sep"]):
                best = {"fn": fn["f"], "sep": sep}
        return best

    def _render_forcing(self) -> None:
        lst = self._forcing_list()
        bw = self._bandwidths()
        if not lst:
            self.forc_table.set_rows([])
            self.forc_table.hide()
            self.forc_note.setText("Enter a speed (or measure) to compute the forcing frequencies.")
            return
        rows = []
        for x in lst:
            f = x["f"]
            if f <= bw["accel"]:
                seen: object = "accel + mic" if bw["mic_on"] and f <= bw["mic"] else "accelerometer"
            elif bw["mic_on"] and f <= bw["mic"]:
                seen = Badge("mic only", "watch")
            else:
                seen = Badge("out of range", "warn")
            nn = self._nearest_natural(f)
            res: object = label("clear" if self.bump["result"] else DASH, "muted")
            if nn and abs(nn["sep"]) <= TOL_WATCH:
                pct = f"{'+' if nn['sep'] >= 0 else ''}{nn['sep'] * 100:.0f} %"
                res = Badge(f"{kit.fmt_hz_short(nn['fn'])} Hz ({pct})", "alarm" if abs(nn["sep"]) <= TOL_WARN else "watch")
                res.setToolTip(f"Natural frequency {kit.fmt_hz_short(nn['fn'])} Hz")
            o = x["order"]
            rows.append([kit.two_line(x["name"], x["why"]), kit.fmt_hz_short(f), kit.fmt_cpm(f),
                         f"{o:.2f}X" if o < 10 else f"{o:.1f}X", seen, res])
        self.forc_table.set_rows(rows)
        self.forc_table.show()
        self.forc_note.setText(
            f"Usable bandwidth: accelerometer {kit.fmt_hz_short(bw['accel']) + ' Hz' if bw['accel'] else 'off'}, "
            f"microphones {kit.fmt_hz_short(bw['mic']) + ' Hz' if bw['mic_on'] else 'off'} (sample rate / 2.56). "
            "Frequencies above the accelerometer band can only be judged acoustically - raise adxl.odr on SPI boards "
            "or rely on the microphone.")

    # ================================================================== ISO ===
    def _render_iso(self) -> None:
        iso_d = self._desc("m.iso")
        sel = kit.to_float(self._cur("m.iso"))
        lv = self._live() or {}
        vel = float(lv["velRms"]) if is_num(lv.get("velRms")) else None
        u = self.ctx.units().get("vel")
        ulab = unit_label("vel", u)
        inch = unit_index("vel", u) == 1

        def v(x: float, dec: int) -> str:
            c = convert("vel", x, u)
            return f"{c:.{3 if inch else dec}f}" if c is not None else DASH

        self.iso_intro.setText(f"Velocity RMS 10-1000 Hz, {ulab}. Pick the class that matches the machine; the bar "
                               "shows zones A-D and the latest measurement.")
        opts = kit.options(iso_d)
        can_use = iso_d is not None and self._online()

        def tip(c: dict) -> str:
            return (f"A < {v(c['ab'], 2)}  B < {v(c['bc'], 1)}  C < {v(c['cd'], 1)}  D  ({ulab})" +
                    (f"\nnow {v(vel, 2)} {ulab}" if vel is not None else ""))

        # rebuild only when the table itself changes; a new velocity just moves the markers (a "Use" button must
        # not be replaced under the mouse by the 1 Hz live refresh)
        sig = (int(sel) if sel is not None else None, tuple(map(str, opts)), u, can_use, id(self.form))
        if sig != self._iso_sig or len(self._iso_bars) != len(ISO_CLASSES):
            self._iso_sig = sig
            rows, self._iso_bars = [], []
            for i, c in enumerate(ISO_CLASSES):
                info = ISO_INFO[i] if i < len(ISO_INFO) else {"std": "", "desc": ""}
                name = str(opts[i]) if i < len(opts) and opts[i] else c["label"]
                if sel is not None and int(sel) == i:
                    last: QtWidgets.QWidget = Badge("selected", "ok")
                else:
                    last = button("Use", "ghost", tip=f"Stage ISO class {name} (m.iso)",
                                  on_click=partial(self.form.stage, "m.iso", str(i)))
                    last.setEnabled(can_use)
                bar = IsoBar(c["ab"], c["bc"], c["cd"], vel, tip(c))
                self._iso_bars.append(bar)
                rows.append([kit.two_line(name, f"ISO {info['std']} · {info['desc']}"), v(c["ab"], 2),
                             v(c["bc"], 1), v(c["cd"], 1), bar, last])
            self.iso_table.set_rows(rows)
        else:
            for bar, c in zip(self._iso_bars, ISO_CLASSES):
                bar.set_value(vel, tip(c))
        c = ISO_CLASSES[int(sel) if sel is not None and 0 <= int(sel) < len(ISO_CLASSES) else 0]
        if vel is not None:
            z = "A" if vel < c["ab"] else "B" if vel < c["bc"] else "C" if vel < c["cd"] else "D"
            self.iso_now.setText(f"Latest overall velocity <b>{kit.esc(v(vel, 2))} {kit.esc(ulab)}</b> → zone {z} "
                                 f"({ZONE_TEXT[z]}) for {kit.esc(c['label'])}.")
            self.iso_now.show()
        else:
            self.iso_now.hide()
        rpm = self._calc_rpm()
        r = self.bump["result"]
        if r and r.get("freqs") and rpm:
            fn = min(x["f"] for x in r["freqs"])
            f1 = rpm / 60
            rigid = fn >= 1.25 * f1
            self.iso_rigid.setText(f"Bump test: lowest natural frequency <b>{kit.fmt_hz_short(fn)} Hz</b> " +
                                   (f"≥ 1.25 × 1X ({kit.fmt_hz_short(f1)} Hz) → the support counts as rigid." if rigid
                                    else f"&lt; 1.25 × 1X ({kit.fmt_hz_short(f1)} Hz) → treat the support as flexible."))
        else:
            self.iso_rigid.setText("Rigid or flexible? ISO 10816-3 calls a support rigid when its lowest natural "
                                   "frequency is at least 1.25 × the running speed - the bump test below measures it.")

    # ============================================================ bump test ===
    def _cancel_task(self) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            return
        self.run(self._cancel_async(dev))

    async def _cancel_async(self, dev) -> None:
        try:
            await dev.cancel()
        except Exception:  # noqa: BLE001 - the mode event tells
            pass
        self.bump["running"] = False
        self._render_bump()

    def _bump_cache_key(self) -> str:
        dev = self._dev()
        h = (dev.hello if dev is not None else None) or {}
        dev_id = h.get("id") or h.get("name") or "device"
        return f"machine.bump.{dev_id}.{self._active_profile()}"

    def _load_bump_cache(self) -> dict | None:
        c = self.ctx.prefs.get(self._bump_cache_key(), None)
        if isinstance(c, dict) and isinstance(c.get("freqs"), list):
            freqs = [x for x in c["freqs"] if isinstance(x, dict) and is_num(x.get("f"))]
            return {"freqs": freqs, "hits": c.get("hits"), "time": c.get("time")}
        return None

    def _start_bump(self) -> None:
        dev = self.ctx.connected_device
        n = max(1, min(10, int(self.b_hits.value() or 5)))
        self.b_hits.setValue(n)
        self.ctx.prefs.set("machine.bumpHits", n)
        if dev is None:
            return
        if not self.ctx.confirm("Is the machine switched off and secured against restart? Tapping a running machine "
                                "is dangerous and gives wrong results.", "Bump test", "Machine is off - start"):
            return
        self.bump.update({"running": True, "hits": 0, "target": n})
        self._render_bump()
        self.run(self._bump_async(dev, n))

    async def _bump_async(self, dev, n: int) -> None:
        try:
            r = await dev.bump(n)
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
        except Exception as e:  # noqa: BLE001
            self.bump["running"] = False
            self._render_bump()
            self.toast("Bump test could not start: " + (str(e) or e.__class__.__name__), "error")

    def _on_bump_event(self, e: dict) -> None:
        bp = self.bump
        if is_num(e.get("hits")):
            bp["hits"] = int(e["hits"])
        if is_num(e.get("target")):
            bp["target"] = int(e["target"])
        if e.get("cancelled"):
            bp["running"] = False
            self._render_bump()
            return
        parsed = parse_bump(e)
        finished = e.get("done") is True or (bool(parsed["freqs"]) and bp["target"] and bp["hits"] >= bp["target"])
        if finished:
            bp["running"] = False
            bp["result"] = parsed
            self.ctx.prefs.set(self._bump_cache_key(), parsed)
            k = len(parsed["freqs"])
            self.toast(f"Bump test: {k} natural frequenc{'y' if k == 1 else 'ies'} found" if k
                       else "Bump test finished - no clear natural frequency", "ok" if k else "warn")
        else:
            bp["running"] = True
        self._render_bump()
        self._render_forcing()
        self._render_iso()

    def _render_bump(self) -> None:
        on = self._online()
        lv = self._live() or {}
        bp = self.bump
        running = bool(bp["running"]) or self.modes.mode(lv) == "bump"
        self.b_start.setEnabled(on and not running)
        self.b_hits.setEnabled(on and not running)
        self.b_cancel.setVisible(running)
        self.b_state.setVisible(running)
        if running:
            t = bp["target"] or self.b_hits.value() or 5
            self.b_dots.set(t, bp["hits"])
            if bp["hits"] >= t:
                self.b_step.setText("<b>Analysing…</b>")
                self.b_wait.setText("")
            else:
                self.b_step.setText(f"<b>Tap {bp['hits'] + 1} of {t}</b>")
                self.b_wait.setText("- waiting for the impact")
        self._render_bump_table()

    def _render_bump_table(self) -> None:
        r = self.bump["result"]
        freqs = (r or {}).get("freqs") or []
        u = self.ctx.units()
        forcing_all = self._forcing_list()
        forcing = [x for x in forcing_all if re.match(r"^(1X|2X|3X|2× line|Blade|Gear)", x["name"])]
        rows = []
        for i, x in enumerate(freqs):
            near = None
            for fo in forcing:
                sep = (fo["f"] - x["f"]) / x["f"]
                if near is None or abs(sep) < abs(near["sep"]):
                    near = {"name": fo["name"], "f": fo["f"], "sep": sep}
            if near is None:
                risk: QtWidgets.QWidget = label("enter a speed", "muted")
            elif abs(near["sep"]) <= TOL_WARN:
                risk = Badge("resonance risk", "alarm")
            elif abs(near["sep"]) <= TOL_WATCH:
                risk = Badge("close", "watch")
            else:
                risk = Badge("clear", "ok")
            near_txt = (f"{near['name']} {kit.fmt_hz_short(near['f'])} Hz "
                        f"({'+' if near['sep'] >= 0 else ''}{near['sep'] * 100:.0f} %)") if near else DASH
            hz = QtWidgets.QLabel(f"<b>{kit.fmt_hz_short(x['f'])} Hz</b>")
            rows.append([str(i + 1), hz, kit.fmt_cpm(x["f"]),
                         fmt_acc(x.get("amp"), u.get("acc")) if is_num(x.get("amp")) else DASH,
                         f"{x['damp']:.1f} %" if is_num(x.get("damp")) else DASH, near_txt, risk])
        self.b_table.set_rows(rows)
        self.b_table.setVisible(bool(rows))
        if r:
            if freqs:
                t = r.get("time")
                when = time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if is_num(t) else DASH
                hits = r.get("hits")
                self.b_meta.setText(f"Result from {when}" + (f", {hits} taps averaged" if hits else "") +
                                    " (kept on this computer for this device and profile).")
            else:
                self.b_meta.setText("The last bump test found no clear natural frequency - tap harder or closer to "
                                    "the sensor.")
        else:
            self.b_meta.setText("No bump test result for this profile yet.")
        self.reso.set_data(freqs, forcing_all, TOL_WARN)


VIEW = MachineView
