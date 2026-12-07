# SPDX-License-Identifier: MIT
"""Private building blocks of the Trends, Machine and Calibration pages (``trends.py``, ``machine.py``,
``calibration.py``); not part of the shared UI kit.

* Schema helpers, :class:`SettingField` and :class:`SettingsForm`: the staged settings
  editor.  Edits are staged, *Apply* writes the
  changed keys one ``set`` at a time in schema order (the device validates each and the failing key shows
  its error), *Revert* drops them.  Raw values follow the protocol: bool ``0``/``1``, enum = option index,
  enum16 = the value itself, numbers as decimal text, strings verbatim.
* :class:`GridTable` / :class:`KvList`: light tables of labels and badges that size to their content (no
  nested scroll bars inside a scrolling page).
* :class:`TrendChart`: a themed pyqtgraph line chart over time (date axis) or over the record number, with
  dashed limit lines, severity markers, an empty-state text and a y range that follows the visible window.
* Small painted widgets (:class:`Marker`, :class:`Spinner`), :class:`ResponsiveGrid`, :class:`Throttle`,
  combo / spin boxes that ignore the mouse wheel unless focused, CSV writing and frequency formatting.
"""
from __future__ import annotations

import csv
import html
import math
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

import numpy as np
import pyqtgraph as pg

from ...device import DeviceError
from ...qt import Qt, QtCore, QtGui, QtWidgets, Signal
from ...units import DASH, SEVERITY_LABEL, is_num
from .. import icons, theme
from ..plots import ThemedPlot
from ..theme import THEME, color
from ..widgets import Badge, divider, label, tool_button

ALIGN_L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
ALIGN_R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
ALIGN_C = Qt.AlignmentFlag.AlignCenter


# =============================================================== numbers ===
def to_float(v: Any) -> float | None:
    """A finite number from a protocol value (``'1480'``, ``'7.94'``, 3); None otherwise."""
    if v is None:
        return None
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    try:
        x = float(v.strip()) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def num_text(v: Any) -> str:
    """Like JavaScript ``String(number)``: ``1480.0`` -> ``'1480'``, ``2.8`` -> ``'2.8'``."""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)):
        f = float(v)
        if not math.isfinite(f):
            return str(f)
        if f.is_integer():
            return str(int(f))
        return repr(f)
    return str(v)


def trim_zeros(s: str) -> str:
    """``'2.80'`` -> ``'2.8'``, ``'1480.0'`` -> ``'1480'``, ``'-0.00'`` -> ``'0'``."""
    if "." in s and "e" not in s.lower():
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def fmt_hz_short(f: Any) -> str:
    """Hz with 2 / 1 / 0 decimals below 10 / 100 / above."""
    if not is_num(f):
        return DASH
    f = float(f)
    return f"{f:.2f}" if f < 10 else f"{f:.1f}" if f < 100 else f"{f:.0f}"


def fmt_order(o: Any) -> str:
    if not is_num(o):
        return DASH
    o = float(o)
    return f"{o:.3f}" if o < 10 else f"{o:.2f}"


def fmt_cpm(f: Any) -> str:
    return f"{round(float(f) * 60):,}" if is_num(f) else DASH


def fmt_fixed(v: Any, dec: int, unit: str = "") -> str:
    """Fixed decimals without thousands separators (tables and charts); em dash when missing."""
    if not is_num(v):
        return DASH
    s = f"{float(v):.{max(0, int(dec))}f}"
    return f"{s} {unit}" if unit else s


def esc(s: Any) -> str:
    return html.escape(str(s), quote=False)


# ======================================================== schema helpers ===
NUMERIC_TYPES = ("u8", "u16", "float")


def flags(d: dict | None) -> list[str]:
    return list((d or {}).get("flags") or [])


def has(d: dict | None, f: str) -> bool:
    return f in flags(d)


def is_numeric(d: dict | None) -> bool:
    return bool(d) and d.get("type") in NUMERIC_TYPES


def is_enum(d: dict | None) -> bool:
    return bool(d) and d.get("type") in ("enum", "enum16")


def decimals(d: dict) -> int:
    if d.get("type") != "float":
        return 0
    dec = d.get("dec")
    if is_num(dec):
        return int(dec)
    step = to_float(d.get("step"))
    if step and 0 < step < 1:
        return min(6, math.ceil(-math.log10(step) - 1e-9))
    return 2


def options(d: dict | None) -> list:
    return list((d or {}).get("options") or [])


def device_raw(dev, key: str) -> str | None:
    """Raw protocol text of a setting as the device reported it (None when unknown / no device)."""
    if dev is None:
        return None
    v = (getattr(dev, "settings", None) or {}).get(key)
    return None if v is None else str(v)


def settings_count(dev) -> int:
    return len(getattr(dev, "settings", None) or {}) if dev is not None else 0


def default_raw(d: dict) -> str | None:
    if d.get("type") == "string":
        v = d.get("def") if d.get("def") is not None else d.get("defS")
        return "" if v is None else str(v)
    v = d.get("def")
    if v is None or v == "":
        return None
    return num_text(v)


def max_len(d: dict) -> int:
    for k, adj in (("size", -1), ("maxLen", 0), ("max", 0)):
        v = to_float(d.get(k))
        if v is not None and v > 0:
            return int(v) + adj
    return 15


def same_raw(d: dict | None, a: Any, b: Any) -> bool:
    """Equality on the protocol level (numbers compared at display precision)."""
    if a is None or b is None:
        return a is None and b is None
    if not d or d.get("type") == "string":
        return str(a) == str(b)
    sa, sb = str(a).strip(), str(b).strip()
    if sa == "" or sb == "":
        return sa == sb          # an empty number box is an incomplete edit, never equal to a value
    x, y = to_float(sa), to_float(sb)
    if x is None or y is None:
        return str(a) == str(b)
    tol = 0.5 * 10 ** (-decimals(d)) + 1e-9 if d.get("type") == "float" else 1e-9
    return abs(x - y) <= tol


def enum16_index(d: dict, raw: Any) -> int:
    vals = d.get("values") or [to_float(o) for o in options(d)]
    r = to_float(raw)
    if r is None:
        return -1
    for i, v in enumerate(vals):
        if to_float(v) == r:
            return i
    return -1


def format_raw(d: dict, raw: Any) -> str:
    """Human readable text of a raw value: ``3200 Hz``, ``On``, ``Hann``."""
    if raw is None:
        return DASH
    raw = str(raw)
    unit = " " + d["unit"] if d.get("unit") else ""
    t = d.get("type")
    if t == "bool":
        return "On" if raw in ("1", "true") else "Off"
    if t == "enum":
        f = to_float(raw)
        opts = options(d)
        if f is not None and f.is_integer() and 0 <= int(f) < len(opts):
            return str(opts[int(f)])
        return raw
    if t == "enum16":
        i = enum16_index(d, raw)
        return (str(options(d)[i]) if 0 <= i < len(options(d)) else raw) + unit
    if t == "float":
        f = to_float(raw)
        return f"{f:.{decimals(d)}f}{unit}" if f is not None else raw
    if t in ("u8", "u16"):
        return raw + unit
    return "(empty)" if raw == "" else raw


def validate(d: dict, raw: Any) -> str | None:
    """Error text for a value that must not be sent, or None."""
    if is_numeric(d):
        if raw is None or str(raw).strip() == "":
            return "enter a number"
        n = to_float(raw)
        if n is None:
            return "not a number"
        if d.get("type") != "float" and not float(n).is_integer():
            return "whole numbers only"
        lo, hi = to_float(d.get("min")), to_float(d.get("max"))
        if lo is not None and n < lo - 1e-9:
            return f"minimum {num_text(lo)}"
        if hi is not None and n > hi + 1e-9:
            return f"maximum {num_text(hi)}"
    if d.get("type") == "string":
        s = "" if raw is None else str(raw)
        mx = max_len(d)
        if len(s) > mx:
            return f"at most {mx} characters"
        if "\r" in s or "\n" in s:
            return "single line only"
    return None


def range_text(d: dict) -> str:
    lo, hi = to_float(d.get("min")), to_float(d.get("max"))
    if is_numeric(d) and lo is not None and hi is not None:
        return f"{num_text(lo)}…{num_text(hi)}" + (f" {d['unit']}" if d.get("unit") else "")
    return ""


# ================================================================ inputs ===
class NoWheelCombo(QtWidgets.QComboBox):
    """Combo box that ignores the mouse wheel unless focused: scrolling the page must never edit a value."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, e: QtGui.QWheelEvent) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class NoWheelSpin(QtWidgets.QSpinBox):
    """Spin box that ignores the mouse wheel unless focused."""

    def __init__(self, lo: int, hi: int, value: int, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setRange(lo, hi)
        self.setValue(value)
        self.setMinimumWidth(70)

    def wheelEvent(self, e: QtGui.QWheelEvent) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


# ======================================================== painted bits ===
class Marker(QtWidgets.QWidget):
    """3 px bar left of a settings row: ``watch`` = edited, not applied; ``alarm`` = rejected / invalid."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(3)
        self.level: str | None = None
        THEME.changed.connect(self._on_theme)      # bound method: dropped automatically when the row is deleted

    def _on_theme(self, *_a) -> None:
        self.update()

    def set_level(self, level: str | None) -> None:
        if level != self.level:
            self.level = level
            self.setVisible(bool(level))
            self.update()

    def paintEvent(self, _e) -> None:
        if not self.level:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color(self.level))
        p.drawRoundedRect(QtCore.QRectF(0, 0, self.width(), self.height()), 1.5, 1.5)
        p.end()


class Spinner(QtWidgets.QWidget):
    """Small rotating arc (busy indicator); animates only while visible."""

    def __init__(self, size: int = 16, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._step)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    def _step(self) -> None:
        self._angle = (self._angle - 30) % 360
        self.update()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._timer.start()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self._timer.stop()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtGui.QPen(color("accent"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        r = QtCore.QRectF(2, 2, self.width() - 4, self.height() - 4)
        p.drawArc(r, int(self._angle * 16), int(270 * 16))
        p.end()


# ===================================================== settings editor ===
_BADGES = [
    ("edited", "edited", "watch", "Changed here, not applied to the device yet"),
    ("modified", "modified", "ok", "Differs from the default"),
    ("profile", "profile", "muted", "Stored in the active machine profile"),
    ("reboot", "reboot", "warn", "Takes effect after a restart"),
    ("advanced", "advanced", "muted", "Advanced setting"),
    ("readonly", "read-only", "muted", "Reported by the device"),
    ("novalue", "no value", "alarm", "The device did not report this setting"),
]


class SettingField(QtWidgets.QWidget):
    """One settings row: label, badges, help, key / default / range, the input, unit, reset, error."""

    def __init__(self, form: "SettingsForm", d: dict) -> None:
        super().__init__()
        self.form = form
        self.d = d
        self.key = d["key"]
        self.error: str | None = None
        self._dim: QtWidgets.QGraphicsOpacityEffect | None = None
        self._def = default_raw(d)
        self._ro = has(d, "readonly")

        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 9, 0, 9)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        self.marker = Marker()
        self.marker.hide()
        grid.addWidget(self.marker, 0, 0, 2, 1)

        meta = QtWidgets.QVBoxLayout()
        meta.setSpacing(2)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        self.title = label(d.get("label") or self.key, "h3")
        top.addWidget(self.title)
        self.badges: dict[str, Badge] = {}
        for name, text, variant, tip in _BADGES:
            b = Badge(text, variant)
            b.setToolTip(tip)
            b.hide()
            top.addWidget(b)
            self.badges[name] = b
        top.addStretch(1)
        meta.addLayout(top)
        if d.get("help"):
            meta.addWidget(label(str(d["help"]), "muted", wrap=True))
        parts = [self.key]
        if self._def is not None and d.get("type") != "string":
            parts.append("default " + format_raw(d, self._def))
        rt = range_text(d)
        if rt:
            parts.append(rt)
        meta.addWidget(label("  ·  ".join(parts), "small", wrap=True))
        grid.addLayout(meta, 0, 1)

        self.ctl = QtWidgets.QWidget()
        cl = QtWidgets.QHBoxLayout(self.ctl)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(6)
        self.input = self._make_input()
        if isinstance(self.input, QtWidgets.QCheckBox):
            cl.addStretch(1)
            cl.addWidget(self.input)
        else:
            cl.addWidget(self.input, 1)
        unit = d.get("unit")
        if unit and d.get("type") not in ("enum16", "bool"):
            cl.addWidget(label(str(unit), "muted"))
        self.reset = tool_button("refresh", "Stage the default value", self._on_reset, size=14)
        sp = self.reset.sizePolicy()
        sp.setRetainSizeWhenHidden(True)
        self.reset.setSizePolicy(sp)
        self.reset.hide()
        cl.addWidget(self.reset)
        THEME.changed.connect(self._on_theme)
        self.ctl.setFixedWidth(240)
        grid.addWidget(self.ctl, 0, 2, Qt.AlignmentFlag.AlignVCenter)
        self.err = Badge("", "alarm")
        self.err.hide()
        grid.addWidget(self.err, 1, 1, 1, 2, Qt.AlignmentFlag.AlignLeft)
        grid.setColumnStretch(1, 1)

    def _on_theme(self, *_a) -> None:
        self.reset.setIcon(icons.icon("refresh", theme.hex_color("text2"), 14))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        w = int(max(180, min(300, self.width() * 0.42)))       # same in every row of a card: inputs line up
        if self.ctl.width() != w:
            self.ctl.setFixedWidth(w)

    # -- input ------------------------------------------------------------
    def _make_input(self) -> QtWidgets.QWidget:
        d = self.d
        t = d.get("type")
        if t == "bool":
            w: QtWidgets.QWidget = QtWidgets.QCheckBox()
            w.clicked.connect(lambda *_: self._user_input())
        elif is_enum(d):
            w = NoWheelCombo()
            opts = options(d)
            vals = d.get("values") if t == "enum16" else None
            if t == "enum16" and not vals:
                vals = [to_float(o) for o in opts]
            for i, lab in enumerate(opts):
                if t == "enum16":
                    v = vals[i] if vals and i < len(vals) else None
                    data = num_text(to_float(v)) if to_float(v) is not None else str(v)
                    text = f"{lab} {d['unit']}" if d.get("unit") else str(lab)
                else:
                    data, text = str(i), str(lab)
                w.addItem(text, data)
            w.setMinimumWidth(150)
            w.activated.connect(lambda *_: self._user_input())
        else:
            w = QtWidgets.QLineEdit()
            if t == "string":
                w.setMaxLength(max_len(d))
            w.setMinimumWidth(110)
            w.textEdited.connect(lambda *_: self._user_input())
            w.installEventFilter(self)
        w.setEnabled(not self._ro)
        w.setAccessibleName(d.get("label") or self.key)
        return w

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.input and ev.type() == QtCore.QEvent.Type.FocusOut:
            QtCore.QTimer.singleShot(0, self.render)       # show the canonical value once editing ends
        return False

    def get_raw(self) -> str | None:
        w = self.input
        if isinstance(w, QtWidgets.QCheckBox):
            return "1" if w.isChecked() else "0"
        if isinstance(w, QtWidgets.QComboBox):
            data = w.currentData()
            return None if data is None else str(data)
        return w.text().strip() if is_numeric(self.d) else w.text()

    def set_raw(self, raw: str | None) -> None:
        w = self.input
        d = self.d
        if isinstance(w, QtWidgets.QCheckBox):
            w.setChecked(raw in ("1", "true"))
        elif isinstance(w, QtWidgets.QComboBox):
            if raw is None:
                w.setCurrentIndex(-1)
                return
            f = to_float(raw)
            want = num_text(f) if f is not None else str(raw)
            w.setCurrentIndex(w.findData(want))
        else:
            if raw is None:
                s = ""
            elif d.get("type") == "float" and to_float(raw) is not None:
                s = trim_zeros(f"{to_float(raw):.{decimals(d)}f}")
            else:
                s = str(raw)
            if w.text() != s:
                w.setText(s)

    def _user_input(self) -> None:
        self.form.stage(self.key, self.get_raw(), from_input=True)

    def _on_reset(self) -> None:
        if self._def is not None:
            self.form.stage(self.key, self._def)

    # -- state ------------------------------------------------------------
    def set_error(self, msg: str | None) -> None:
        self.error = msg or None
        try:
            self.err.setText(("⚠ " + msg) if msg else "")
            self.err.setVisible(bool(msg))
        except RuntimeError:
            pass

    def set_dim(self, on: bool) -> None:
        """Dim the control of a setting that the current mode ignores (the firmware keeps the value)."""
        try:
            if on and self._dim is None:
                self._dim = QtWidgets.QGraphicsOpacityEffect(self.ctl)
                self._dim.setOpacity(0.55)
                self.ctl.setGraphicsEffect(self._dim)
            elif not on and self._dim is not None:
                self.ctl.setGraphicsEffect(None)
                self._dim = None
        except RuntimeError:
            pass

    def render(self, force: bool = False) -> None:
        try:
            self._render(force)
        except RuntimeError:           # the row was deleted (form rebuilt) while a callback was queued
            pass

    def _render(self, force: bool) -> None:
        d = self.d
        dev = self.form.device()
        dev_raw = device_raw(dev, self.key)
        pending = self.key in self.form.pending
        cur = self.form.pending[self.key] if pending else dev_raw
        typing = isinstance(self.input, QtWidgets.QLineEdit) and self.input.hasFocus() and not force
        if not typing:                 # never overwrite what the user is typing
            self.set_raw(cur)
        non_default = self._def is not None and dev_raw is not None and not same_raw(d, dev_raw, self._def)
        self.reset.setVisible(not self._ro and self._def is not None and cur is not None
                              and not same_raw(d, cur, self._def))
        b = self.badges
        b["edited"].setVisible(pending)
        b["modified"].setVisible(non_default)
        if non_default:
            b["modified"].setToolTip(f"Differs from the default ({format_raw(d, self._def)})")
        b["profile"].setVisible(has(d, "profile"))
        b["reboot"].setVisible(has(d, "reboot"))
        b["advanced"].setVisible(has(d, "advanced"))
        b["readonly"].setVisible(self._ro)
        # (only once values arrived - right after connecting the map is still empty)
        b["novalue"].setVisible(dev_raw is None and settings_count(dev) > 0)
        self.marker.set_level("alarm" if self.error else "watch" if pending else None)


class SettingsForm(QtCore.QObject):
    """Staged edits for a set of descriptors; ``changed(key | None)`` after every change of the staging."""

    changed = Signal(object)

    def __init__(self, get_device: Callable[[], Any], parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.get_device = get_device
        self.pending: dict[str, str] = {}
        self.fields: dict[str, SettingField] = {}
        self.busy = False

    def device(self):
        return self.get_device()

    def field(self, d: dict) -> SettingField:
        f = self.fields.get(d["key"])
        if f is None:
            f = SettingField(self, d)
            self.fields[d["key"]] = f
        f.d = d
        return f

    def descriptor(self, key: str) -> dict | None:
        f = self.fields.get(key)
        return f.d if f is not None else None

    def current(self, key: str) -> str | None:
        """The value as the user sees it: a staged edit wins over the device."""
        if key in self.pending:
            return self.pending[key]
        return device_raw(self.device(), key)

    def current_num(self, key: str) -> float | None:
        return to_float(self.current(key))

    def stage(self, key: str, raw: Any, from_input: bool = False) -> None:
        raw = "" if raw is None else str(raw)
        f = self.fields.get(key)
        d = f.d if f is not None else None
        dev_raw = device_raw(self.device(), key)
        # staging the device's own value is the same as "no edit"
        if d is not None and dev_raw is not None and same_raw(d, raw, dev_raw):
            self.pending.pop(key, None)
        else:
            self.pending[key] = raw
        if f is not None:
            f.set_error(validate(d, raw) if d else None)
            f.render(force=not from_input)
        self.changed.emit(key)

    def unstage(self, key: str) -> None:
        self.pending.pop(key, None)
        f = self.fields.get(key)
        if f is not None:
            f.set_error(None)
            f.render(force=True)
        self.changed.emit(key)

    def revert(self) -> None:
        keys = list(self.pending)
        self.pending.clear()
        for k in keys:
            f = self.fields.get(k)
            if f is not None:
                f.set_error(None)
                f.render(force=True)
        self.changed.emit(None)

    def render_all(self) -> None:
        for f in list(self.fields.values()):
            f.render()

    def device_changed(self, keys: Iterable[str] | None = None) -> None:
        """The device reported new values: drop staged edits that now match, re-render."""
        keys = [k for k in (keys or []) if k]
        dev = self.device()
        for k in (keys or list(self.fields)):
            f = self.fields.get(k)
            if f is None:
                continue
            if k in self.pending and same_raw(f.d, self.pending[k], device_raw(dev, k)):
                del self.pending[k]
            f.render()
        self.changed.emit(None)

    def pending_keys(self) -> list[str]:
        """Apply order = schema order (stable, and the firmware's table order)."""
        order = {k: i for i, k in enumerate(self.fields)}
        return sorted(self.pending, key=lambda k: order.get(k, len(order)))

    def invalid_keys(self) -> list[str]:
        out = []
        for k in self.pending_keys():
            d = self.descriptor(k)
            if d is not None and validate(d, self.pending[k]):
                out.append(k)
        return out

    async def apply(self, on_progress: Callable[[int, int, str | None], None] | None = None) -> dict:
        """Write the staged values one ``set`` at a time -> ``{ok: [keys], failed: [{key, err}], reboot: [keys]}``."""
        dev = self.device()
        out: dict[str, list] = {"ok": [], "failed": [], "reboot": []}
        if dev is None or self.busy:
            return out
        keys = self.pending_keys()
        self.busy = True
        self.changed.emit(None)
        try:
            for i, key in enumerate(keys):
                raw = self.pending.get(key)
                if raw is None:            # the device reported this value meanwhile
                    continue
                f = self.fields.get(key)
                d = f.d if f is not None else None
                if on_progress:
                    on_progress(i, len(keys), key)
                bad = validate(d, raw) if d else None
                if bad:
                    out["failed"].append({"key": key, "err": bad})
                    continue
                try:
                    res = await dev.set(key, raw)
                    if isinstance(res, dict) and res.get("ok") is False:
                        raise DeviceError(res.get("err") or "rejected by the device")
                    self.pending.pop(key, None)
                    if f is not None:
                        f.set_error(None)
                    if (isinstance(res, dict) and res.get("reboot")) or has(d, "reboot"):
                        out["reboot"].append(key)
                    out["ok"].append(key)
                except Exception as e:  # noqa: BLE001 - every failure is reported per key
                    msg = str(e) or e.__class__.__name__
                    out["failed"].append({"key": key, "err": msg})
                    if f is not None:
                        f.set_error(msg)
                if f is not None:
                    f.render()
        finally:
            self.busy = False
            if on_progress:
                on_progress(len(keys), len(keys), None)
            self.changed.emit(None)
        return out


# ================================================================ tables ===
def two_line(main: str, sub: str = "", bold: bool = True, inline: bool = False) -> QtWidgets.QWidget:
    """A table cell with a (bold) main text and a muted second part (beside it or below)."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(w) if inline else QtWidgets.QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(5 if inline else 1)
    a = QtWidgets.QLabel(f"<b>{esc(main)}</b>" if bold else esc(main))
    a.setTextFormat(Qt.TextFormat.RichText)
    lay.addWidget(a)
    if sub:
        lay.addWidget(label(sub, "muted" if inline else "small", wrap=not inline))
    if inline:
        lay.addStretch(1)
    return w


class GridTable(QtWidgets.QWidget):
    """Header + rows of labels / widgets in a grid that sizes to its content.

    ``columns``: ``[(title, 'l'|'r', tooltip), ...]``; cells: ``str`` | ``None`` (em dash) |
    ``(text, role)`` | ``QWidget``.  ``set_rows`` rebuilds the body (tables here have a few dozen rows)."""

    def __init__(self, columns: list[tuple], stretch: int = 0, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.columns = [(c[0], c[1] if len(c) > 1 else "l", c[2] if len(c) > 2 else "") for c in columns]
        self.stretch = stretch
        self.row_count = 0
        self._lay = QtWidgets.QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._body: QtWidgets.QWidget | None = None
        self.set_rows([])

    def set_rows(self, rows: list[list]) -> None:
        body = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(body)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(5)
        n = len(self.columns)
        for c, (title, align, tip) in enumerate(self.columns):
            lb = label(title.upper(), "cardTitle")
            if tip:
                lb.setToolTip(tip)
            g.addWidget(lb, 0, c, ALIGN_R if align == "r" else ALIGN_L)
        g.addWidget(divider(), 1, 0, 1, n)
        r = 2
        for i, row in enumerate(rows):
            for c in range(n):
                cell = row[c] if c < len(row) else ""
                align = self.columns[c][1]
                w = self._cell(cell, align, c == self.stretch)
                if w is None:
                    continue
                if c == self.stretch and isinstance(w, QtWidgets.QLabel):
                    g.addWidget(w, r, c)
                else:
                    g.addWidget(w, r, c, ALIGN_R if align == "r" else ALIGN_L)
            r += 1
            if i < len(rows) - 1:
                g.addWidget(divider(), r, 0, 1, n)
                r += 1
        g.setColumnStretch(self.stretch, 1)
        old, self._body = self._body, body
        if old is not None:
            self._lay.removeWidget(old)
            old.hide()
            old.deleteLater()
        self._lay.addWidget(body)
        self.row_count = len(rows)

    @staticmethod
    def _cell(cell, align: str, wrap: bool) -> QtWidgets.QWidget | None:
        if isinstance(cell, QtWidgets.QWidget):
            return cell
        if cell is None:
            lb = label(DASH, "muted")
        elif isinstance(cell, tuple):
            lb = label(str(cell[0]), cell[1] if len(cell) > 1 else None)
        else:
            text = str(cell)
            if text == "":
                return None
            lb = label(text, "muted" if text == DASH else None)
        lb.setWordWrap(wrap)
        lb.setAlignment(ALIGN_R if align == "r" else ALIGN_L)
        return lb


class KvList(QtWidgets.QWidget):
    """Two-column key / value list (``set_items([(key, str | QWidget), ...])``)."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._lay = QtWidgets.QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._body: QtWidgets.QWidget | None = None
        self.items: list[tuple[str, Any]] = []

    def set_items(self, items: list[tuple[str, Any]]) -> None:
        self.items = list(items)
        body = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(body)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(5)
        for r, (k, v) in enumerate(items):
            g.addWidget(label(k, "muted"), r, 0, ALIGN_L)
            w = v if isinstance(v, QtWidgets.QWidget) else label(str(v))
            g.addWidget(w, r, 1, ALIGN_L)
        g.setColumnStretch(1, 1)
        old, self._body = self._body, body
        if old is not None:
            self._lay.removeWidget(old)
            old.hide()
            old.deleteLater()
        self._lay.addWidget(body)


class ResponsiveGrid(QtWidgets.QWidget):
    """Tiles in as many equal columns as fit (``min_width`` each, at most ``max_cols``)."""

    def __init__(self, min_width: int = 250, max_cols: int = 4, spacing: int = 12,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.min_width, self.max_cols = min_width, max_cols
        self._grid = QtWidgets.QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(spacing)
        self._widgets: list[QtWidgets.QWidget] = []
        self._cols = 0

    def set_widgets(self, widgets: list[QtWidgets.QWidget]) -> None:
        keep = set(map(id, widgets))
        for w in self._widgets:
            self._grid.removeWidget(w)
            if id(w) not in keep:
                w.hide()
                w.deleteLater()
        self._widgets = list(widgets)
        self._relayout(True)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._relayout()

    def _relayout(self, force: bool = False) -> None:
        sp = self._grid.horizontalSpacing()
        w = max(self.width(), 1)
        cols = max(1, min(self.max_cols, (w + sp) // (self.min_width + sp)))
        if cols == self._cols and not force:
            return
        self._cols = cols
        for wd in self._widgets:
            self._grid.removeWidget(wd)
        for i, wd in enumerate(self._widgets):
            self._grid.addWidget(wd, i // cols, i % cols)
            wd.show()
        for c in range(self.max_cols):
            self._grid.setColumnStretch(c, 1 if c < cols else 0)


# ================================================================== misc ===
class Throttle(QtCore.QObject):
    """Leading + trailing throttle: ``fn`` runs at most once per ``ms``; the last call always lands."""

    def __init__(self, ms: int, fn: Callable[[], None], parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.ms = ms
        self.fn = fn
        self._last = 0.0
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fire)

    def __call__(self, *_args) -> None:
        if self._timer.isActive():
            return
        wait = self.ms / 1000.0 - (time.monotonic() - self._last)
        if wait <= 0:
            self._fire()
        else:
            self._timer.start(int(wait * 1000) + 1)

    def _fire(self) -> None:
        self._last = time.monotonic()
        self.fn()


class ModeTracker:
    """The device's current mode from the newest of the ``mode`` event and the LIVE ``modeName``.

    A task that ends sends ``mode`` at once while LIVE only follows about a second later; trusting the last LIVE
    alone would keep a finished bump test / baseline "running" until then."""

    def __init__(self) -> None:
        self._ev: tuple[str, float] | None = None

    def reset(self) -> None:
        self._ev = None

    def on_event(self, e: dict) -> None:
        if isinstance(e, dict) and e.get("ev") == "mode" and e.get("mode"):
            self._ev = (str(e["mode"]), time.time())

    def mode(self, live: dict | None) -> str | None:
        lv = live or {}
        t_live = lv.get("receivedAt") if is_num(lv.get("receivedAt")) else 0.0
        if self._ev is not None and self._ev[1] >= t_live:
            return self._ev[0]
        return lv.get("modeName")


def set_enabled(btn: QtWidgets.QAbstractButton, on: bool) -> None:
    """Enable / disable a button.  A disabled *danger* button drops its colour: the shared style sheet has no
    ``:disabled`` rule for that variant, so it would still look active."""
    v = btn.property("mmVariant")
    if v is None:
        v = btn.property("variant") or ""
        btn.setProperty("mmVariant", v)
    btn.setEnabled(bool(on))
    want = v if on or v != "danger" else ""
    if (btn.property("variant") or "") != want:
        theme.set_variant(btn, want)


def progress_bar() -> QtWidgets.QProgressBar:
    pb = QtWidgets.QProgressBar()
    pb.setRange(0, 100)
    pb.setTextVisible(False)
    pb.setFixedHeight(8)
    return pb


def section_title(text: str) -> QtWidgets.QLabel:
    """Upper-case sub-heading inside a card."""
    return label(text.upper(), "cardTitle")


def scroll_into_view(w: QtWidgets.QWidget) -> None:
    """Scroll the nearest enclosing scroll area so that ``w`` is visible."""
    p = w.parentWidget()
    while p is not None and not isinstance(p, QtWidgets.QScrollArea):
        p = p.parentWidget()
    if p is not None:
        p.ensureWidgetVisible(w, 20, 20)


def segmented(items: list[tuple[str, str]], current: str, on_change: Callable[[str], None]
              ) -> tuple[QtWidgets.QWidget, dict[str, QtWidgets.QPushButton]]:
    """Two or more exclusive checkable buttons (a segmented control)."""
    box = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    group = QtWidgets.QButtonGroup(box)
    group.setExclusive(True)
    buttons: dict[str, QtWidgets.QPushButton] = {}
    for key, text in items:
        b = QtWidgets.QPushButton(text)
        b.setCheckable(True)
        b.setChecked(key == current)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _c=False, k=key: on_change(k))
        group.addButton(b)
        lay.addWidget(b)
        buttons[key] = b
    return box, buttons


def csv_cell(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, (bool, np.bool_)):
        return 1 if v else 0
    if isinstance(v, (float, np.floating)):
        return num_text(float(v)) if math.isfinite(float(v)) else ""
    if isinstance(v, (int, np.integer)):
        return int(v)
    return str(v)


def write_csv(path: str, rows: list[dict], cols: list[str]) -> None:
    """CSV with CRLF line ends (Excel friendly), empty cells for missing values, booleans as 1 / 0."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\r\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([csv_cell(r.get(c)) for c in cols])


def iso_utc(t: Any) -> str:
    """Unix seconds -> ``2026-12-02T09:15:00.000Z`` (JavaScript ``toISOString``)."""
    if not is_num(t):
        return ""
    try:
        return datetime.fromtimestamp(float(t), timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return ""


def nice_ticks(lo: float, hi: float, count: int) -> tuple[list[float], int]:
    """Round tick values (1 / 2 / 5 x 10^n) covering ``lo..hi`` and the decimals they need."""
    span = hi - lo
    if not (span > 0) or count < 1:
        return [lo], 0
    raw = span / count
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    start = math.ceil(lo / step) * step
    ticks = []
    v = start
    while v <= hi + step * 1e-9 and len(ticks) < 200:
        ticks.append(round(v, 10))
        v += step
    dec = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return ticks, dec


# =========================================================== trend chart ===
class TrendAxis(pg.DateAxisItem):
    """Bottom axis that shows local date / time ticks, or plain record numbers when ``time_mode`` is off."""

    def __init__(self) -> None:
        super().__init__(orientation="bottom")
        self.time_mode = True
        # whole seconds at most: trend records are seconds apart ("08.500" millisecond ticks read badly)
        self.zoomLevels = type(self.zoomLevels)((k, v) for k, v in self.zoomLevels.items() if k >= 30)

    def tickValues(self, minVal, maxVal, size):
        if self.time_mode:
            return super().tickValues(minVal, maxVal, size)
        levels = pg.AxisItem.tickValues(self, minVal, maxVal, size)
        return [(sp, [v for v in vals if abs(v - round(v)) < 1e-6]) for sp, vals in levels]

    def tickStrings(self, values, scale, spacing):
        if self.time_mode:
            return super().tickStrings(values, scale, spacing)
        return [f"{int(round(v))}" for v in values]


class TrendChart(ThemedPlot):
    """Line chart of one metric over time (``time_mode``) or over the record number.

    * NaN breaks the line; isolated points are drawn as dots so sparse data stays visible.
    * ``limits``: ``[{y, label, color}]`` dashed horizontal lines (pulled into view when reasonably close).
    * ``marks``: indices of points to mark with a dot in their severity colour (``levels``: 2 warn, 3 alarm).
    * Wheel / drag zoom and pan the time axis; the y range follows the visible window; a double click resets.
    """

    def __init__(self, series: int = 0, dec: int = 2, unit: str = "", zero: bool = False,
                 ymin: float | None = None, ymax: float | None = None, empty_text: str = "No data",
                 min_height: int = 170, parent: QtWidgets.QWidget | None = None) -> None:
        self._series, self._dec, self._unit = series, dec, unit
        self._zero, self._ymin, self._ymax = zero, ymin, ymax
        self._x = np.zeros(0)
        self._y = np.zeros(0)
        self._lv = np.zeros(0, dtype=int)
        self._marks: list[int] = []
        self._limits: list[dict] = []
        self._limit_items: list[pg.InfiniteLine] = []
        self._time_mode = True
        self._user_range = False
        self._dots: pg.ScatterPlotItem | None = None
        self._mark_item: pg.ScatterPlotItem | None = None
        self._empty: QtWidgets.QLabel | None = None
        super().__init__(parent, "", "", hover=True, min_height=min_height)
        # a QGraphicsView asks for ~480 px; trend charts are a fixed strip
        self.setFixedHeight(min_height)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self._axis = TrendAxis()
        self.plotItem.setAxisItems({"bottom": self._axis})
        vb = self.plotItem.getViewBox()
        vb.setMouseEnabled(x=True, y=False)
        vb.sigRangeChangedManually.connect(self._on_manual_range)
        vb.sigXRangeChanged.connect(lambda *_: self._fit_y())
        self.curve = self.add_curve("", series, 1.6)
        self._dots = pg.ScatterPlotItem(size=5, pen=None)
        self._dots.setZValue(4)
        self._mark_item = pg.ScatterPlotItem(size=9)
        self._mark_item.setZValue(6)
        self.addItem(self._dots)
        self.addItem(self._mark_item)
        self._empty = label(empty_text, "muted", wrap=True)
        self._empty.setParent(self)
        self._empty.setAlignment(ALIGN_C)
        self._empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._empty.raise_()
        self.set_hover_format(self._hover_text)
        self.apply_theme()
        self._apply_range()

    # -- styling ---------------------------------------------------------------
    def apply_theme(self) -> None:
        super().apply_theme()
        if self._mark_item is not None:
            self._draw_items()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._empty is not None:
            self._empty.setGeometry(10, 0, max(10, self.width() - 20), self.height())

    # -- data ------------------------------------------------------------------
    def set_data(self, x, y, levels=None, marks: list[int] | None = None, limits: list[dict] | None = None,
                 time_mode: bool = True, unit: str | None = None, dec: int | None = None) -> None:
        self._x = np.asarray(x, dtype=float)
        self._y = np.asarray(y, dtype=float)
        self._lv = np.asarray(levels if levels is not None else np.zeros(len(self._x)), dtype=int)
        self._marks = list(marks or [])
        self._limits = [m for m in (limits or []) if is_num(m.get("y"))]
        if unit is not None:
            self._unit = unit
        if dec is not None:
            self._dec = dec
        if bool(time_mode) != self._time_mode:
            self._time_mode = bool(time_mode)
            self._axis.time_mode = self._time_mode
            self._axis.picture = None
            self._user_range = False
            self.set_labels("" if self._time_mode else "record #", None)
            self._axis.update()
        n = min(len(self._x), len(self._y))
        self._x, self._y = self._x[:n], self._y[:n]
        if n:
            self.curve.setData(self._x, self._y, connect="finite")
        else:
            self.curve.setData([], [])
        self._draw_items()
        if self._empty is not None:
            self._empty.setVisible(not bool(np.isfinite(self._y).any()))
        if self._user_range:
            self._fit_y()
        else:
            self._apply_range()

    def has_data(self) -> bool:
        return bool(np.isfinite(self._y).any())

    def _draw_items(self) -> None:
        y, x = self._y, self._x
        if y.size:
            fin = np.isfinite(y)
            prev = np.r_[False, fin[:-1]]
            nxt = np.r_[fin[1:], False]
            lone = fin & ~prev & ~nxt
            self._dots.setData(x[lone], y[lone], pen=None, brush=pg.mkBrush(theme.series(self._series)), size=5)
        else:
            self._dots.setData([], [])
        idx = [i for i in self._marks if 0 <= i < y.size and math.isfinite(y[i])]
        if idx:
            lv = self._lv
            brushes = [pg.mkBrush(color("alarm" if (i < lv.size and lv[i] >= 3) else "warn")) for i in idx]
            # a ring in the text colour keeps the dot visible on a line of a similar colour
            self._mark_item.setData(x=x[idx], y=y[idx], brush=brushes, pen=pg.mkPen(color("text"), width=1.3),
                                    size=10)
        else:
            self._mark_item.setData([], [])
        for it in self._limit_items:
            self.removeItem(it)
        self._limit_items = []
        for lim in self._limits:
            c = color(lim.get("color", "watch"))
            pen = pg.mkPen(c, width=1)
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            ln = pg.InfiniteLine(pos=float(lim["y"]), angle=0, movable=False, pen=pen, label=lim.get("label", ""),
                                 labelOpts={"position": 0.985, "color": color("text2"), "anchors": [(1, 0), (1, 1)],
                                            "fill": pg.mkBrush(color("panel", 0.8)), "movable": False})
            ln.setZValue(3)
            self.addItem(ln, ignoreBounds=True)
            self._limit_items.append(ln)

    # -- range -------------------------------------------------------------------
    def _on_manual_range(self, *_a) -> None:
        self._user_range = True

    def reset_view(self) -> None:          # double click
        self._user_range = False
        self._apply_range()

    def _apply_range(self) -> None:
        x = self._x[np.isfinite(self._x)] if self._x.size else self._x
        vb = self.plotItem.getViewBox()
        if x.size == 0:
            now = time.time()
            x0, x1 = (now - 3600.0, now) if self._time_mode else (0.0, 1.0)
        else:
            x0, x1 = float(x.min()), float(x.max())
            if x1 <= x0:
                d = 60.0 if self._time_mode else 1.0
                x0, x1 = x0 - d, x1 + d
            else:
                pad = (x1 - x0) * 0.02
                x0, x1 = x0 - pad, x1 + pad
        vb.setXRange(x0, x1, padding=0)
        self._fit_y()

    def _fit_y(self) -> None:
        vb = self.plotItem.getViewBox()
        if self._ymin is not None and self._ymax is not None:
            vb.setYRange(self._ymin, self._ymax, padding=0)
            return
        (x0, x1), _ = vb.viewRange()
        y, x = self._y, self._x
        lo, hi = math.inf, -math.inf
        if y.size and y.size == x.size:
            m = np.isfinite(y) & (x >= x0) & (x <= x1)
            if not m.any():
                m = np.isfinite(y)
            if m.any():
                lo, hi = float(y[m].min()), float(y[m].max())
        if math.isfinite(lo):
            # only pull a limit line into view when it is reasonably close
            span = max(hi - lo, abs(hi) * 0.2, 1e-9)
            for t in self._limits:
                ty = float(t["y"])
                if lo - span * 1.5 <= ty <= hi + span * 1.5:
                    lo, hi = min(lo, ty), max(hi, ty)
        else:
            lo, hi = 0.0, 1.0
        if self._zero:
            lo, hi = min(0.0, lo), max(0.0, hi)
        if hi == lo:
            d = abs(hi) * 0.1 or 1.0
            lo, hi = lo - d, hi + d
        pad = (hi - lo) * 0.08
        if self._ymin is None and not (self._zero and lo == 0):
            lo -= pad
        if self._ymax is None:
            hi += pad
        if self._ymin is not None:
            lo = self._ymin
        if self._ymax is not None:
            hi = self._ymax
        vb.setYRange(lo, hi, padding=0)

    # -- hover -------------------------------------------------------------------
    def _hover_text(self, x: float, y: float) -> str:
        if self._time_mode:
            try:
                when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(x))
            except (OverflowError, OSError, ValueError):
                when = DASH
        else:
            when = f"record {int(round(x))}"
        val = fmt_fixed(y, self._dec, self._unit) if is_num(y) else DASH
        sev = ""
        if self._x.size and self._lv.size == self._x.size:
            i = int(np.clip(np.searchsorted(self._x, x), 0, self._x.size - 1))
            if i > 0 and abs(self._x[i - 1] - x) < abs(self._x[i] - x):
                i -= 1
            lv = int(self._lv[i])
            if lv >= 1:
                sev = f"   {SEVERITY_LABEL[min(3, lv)].upper()}"
        return f"{when}   {val}{sev}"


__all__ = [
    "ALIGN_C", "ALIGN_L", "ALIGN_R", "GridTable", "KvList", "Marker", "ModeTracker", "NoWheelCombo", "NoWheelSpin",
    "ResponsiveGrid",
    "SettingField", "SettingsForm", "Spinner", "Throttle", "TrendAxis", "TrendChart", "csv_cell", "decimals",
    "default_raw", "device_raw", "enum16_index", "esc", "fmt_cpm", "fmt_fixed", "fmt_hz_short", "fmt_order",
    "format_raw", "has", "is_enum", "is_numeric", "iso_utc", "max_len", "nice_ticks", "num_text", "options",
    "progress_bar", "range_text", "same_raw", "scroll_into_view", "section_title", "segmented", "set_enabled",
    "settings_count",
    "to_float", "trim_zeros", "two_line", "validate", "write_csv",
]
