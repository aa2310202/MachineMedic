# SPDX-License-Identifier: MIT
"""Helpers shared by the analysis views (Overview, Vibration, Six Bands, Acoustic, the diagnosis page): a port of
maths and the Qt pieces those views have in common.

Maths (same rules as the firmware):

* :func:`convert_spectrum` - a linear-g spectrum (RMS per bin) to acceleration / velocity / displacement;
  bins below ``vib.lo`` (and above ``vib.hi``) are zeroed, because a/(2 pi f) amplifies the low-frequency noise
  floor into huge fake peaks;
* :func:`order_lines` - marker list 1X..10X, bearing BPFO / BPFI / BSF / 2xBSF / FTF (from the profile's bearing,
  :mod:`mmdesk.kb`), 2 x line frequency, gear mesh and blade pass;
* :func:`speed_hz` - running speed from the newest data (spectrum, features, LIVE, the ``m.rpm`` setting);
* :func:`sev_level`, :func:`display_factor`, :func:`fmt_freq_pref`, setting accessors (``setting_num`` ...).

Qt pieces: :class:`SpecPlot` (the shared :class:`~mmdesk.ui.plots.SpectrumPlot` with these extras:
peak labels with frequency AND amplitude, log frequency axis, dB values with a dynamic range, home range / max Hz,
marker labels that do not overlap, a six-band overlay, cursor modes single / harmonic / sideband / delta, hover
and pin read-outs as signals, an empty-state text), :class:`WavePlot`, :class:`BarChart`, :class:`GroupedBars` +
:class:`LegendRow`, :class:`Waterfall`, :class:`ReadoutTable`, :class:`SettingField` (one device setting as an
editor, for settings the Measurement setup panel does not list), :class:`Coalescer` (coalesced redraws that pause
while a view is hidden), :class:`FlowLayout`, :class:`DotChip`, :class:`SevStrip`, :class:`FindingMini`,
:class:`HealthyBanner`, :class:`KvGrid` and :func:`device_action` (run a device coroutine from a slot with the
usual toasts).

Manual-analysis maths: :func:`cursor_row`, :func:`harmonic_table`, :func:`sideband_table`, :func:`delta_table`
(exact cursor read-outs from the plotted spectrum), :func:`speed_info` (the 1X and where it comes from),
:func:`band_overlay` / :func:`bands_f1` (six bands, :mod:`mmdesk.bands`).
"""
from __future__ import annotations

import html
import math
import traceback
import wave
from typing import Any, Callable, Iterable, Sequence

import numpy as np
import pyqtgraph as pg

from ... import dsp, kb, units
from ...qt import Qt, QtCore, QtGui, QtWidgets, Signal
from ...units import DASH, is_num
from .. import theme
from ..plots import BarPlot, SpectrumPlot, ThemedPlot, TimePlot, WaterfallPlot
from ..theme import THEME, color
from ..widgets import Badge, ConfidenceBar, Sparkline, label

G_MMS2 = 9806.65                 # 1 g in mm/s^2
G_UMS2 = 9.80665e6               # 1 g in um/s^2
P_REF = 20e-6                    # Pa, 0 dB SPL
SEV = ["info", "watch", "warning", "alarm"]
SEV_CSS = ["ok", "watch", "warn", "alarm"]          # theme tokens and badge variants
SENSOR_NAMES = {"adxl": "ADXL345", "imu": "IMU", "xmic": "Ext mic", "pdm": "PDM mic", "env": "Env", "batt": "Battery"}
NOT_CONNECTED = "Connect a device or start the demo."
CONNECT_FIRST = "Connect a device (or start the demo) first."


# =============================================================== device/settings ===
def device(ctx) -> Any:
    """The current Device (may be None or not connected)."""
    return getattr(ctx, "device", None)


def is_connected(ctx) -> bool:
    d = device(ctx)
    return d is not None and bool(getattr(d, "is_connected", False))


def setting_raw(ctx, key: str) -> str | None:
    """Raw protocol text of a device setting (None when unknown / no device)."""
    d = device(ctx)
    s = getattr(d, "settings", None) if d is not None else None
    if not s:
        return None
    v = s.get(key)
    return None if v is None else str(v)


def setting_desc(ctx, key: str) -> dict | None:
    d = device(ctx)
    m = getattr(d, "schema_by_key", None) if d is not None else None
    return (m or {}).get(key)


def setting_options(ctx, key: str) -> list | None:
    o = (setting_desc(ctx, key) or {}).get("options")
    return o if isinstance(o, list) else None


def setting_num(ctx, key: str, default: float | None = None) -> float | None:
    """Numeric setting (enum16 values, numbers, bools); the schema default as fallback."""
    raw = setting_raw(ctx, key)
    try:
        v = float(raw) if raw is not None else math.nan
        if math.isfinite(v):
            return v
    except (TypeError, ValueError):
        pass
    try:
        v = float((setting_desc(ctx, key) or {}).get("def"))
        if math.isfinite(v):
            return v
    except (TypeError, ValueError):
        pass
    return default


def setting_index(ctx, key: str, default: int = 0) -> int:
    """Enum option index (ENUM: raw index, ENUM16: index of the value)."""
    raw = setting_raw(ctx, key)
    if raw is None or raw == "":
        return default
    d = setting_desc(ctx, key) or {}
    if d.get("type") == "enum16" and isinstance(d.get("values"), list):
        try:
            v = float(raw)
            vals = [float(x) for x in d["values"]]
            return vals.index(v) if v in vals else default
        except (TypeError, ValueError):
            return default
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        opts = d.get("options") or []
        return opts.index(raw) if raw in opts else default


def vel_low(ctx) -> float:
    """Lower edge of the velocity / displacement band (device setting ``vib.lo``, default 10 Hz)."""
    v = setting_num(ctx, "vib.lo", 10.0)
    return v if v and v > 0 else 10.0


def vel_high(ctx) -> float:
    """Upper edge of the velocity / displacement band (device setting ``vib.hi``, default 1000 Hz)."""
    v = setting_num(ctx, "vib.hi", 1000.0)
    return v if v and v > 0 else 1000.0


def bearing(ctx) -> dict | None:
    """The profile's bearing (kb.resolve_bearing with this device's settings and schema)."""
    return kb.resolve_bearing(lambda k: setting_raw(ctx, k), lambda k: setting_options(ctx, k))


# ===================================================================== units ===
def freq_mode(ctx) -> str:
    """The frequency unit preference: ``Hz`` | ``CPM`` | ``Orders``."""
    try:
        u = str((ctx.units() or {}).get("freq") or "Hz")
    except Exception:
        u = "Hz"
    s = u.lower()
    return "CPM" if s.startswith("cpm") else "Orders" if s.startswith("ord") else "Hz"


def is_orders(mode: str | None) -> bool:
    return str(mode or "").lower().startswith("ord")


def _units(ctx) -> dict:
    try:
        return ctx.units() or {}
    except Exception:
        return {}


def imperial(ctx) -> bool:
    return units.unit_index("vel", _units(ctx).get("vel")) == 1


def display_factor(ctx, kind: str) -> tuple[float, str]:
    """(multiplier, unit) from the firmware unit of a quantity (``acc`` g, ``vel`` mm/s, ``disp`` um) to the
    display preference; displacement follows the velocity system (um or mil)."""
    if kind == "vel":
        return (1 / 25.4, "in/s") if imperial(ctx) else (1.0, "mm/s")
    if kind == "disp":
        return (1 / 25.4, "mil") if imperial(ctx) else (1.0, "µm")
    return (units.G, "m/s²") if units.unit_index("acc", _units(ctx).get("acc")) == 1 else (1.0, "g")


def vel_decimals(ctx) -> int:
    return 3 if imperial(ctx) else 2


def acc_decimals(ctx) -> int:
    return 2 if units.unit_index("acc", _units(ctx).get("acc")) == 1 else 3


def fmt_freq_pref(ctx, hz: Any, speed: float | None = None) -> str:
    """Frequency in the preferred unit: ``24.6 Hz``, ``1,478 CPM``, ``1.00X``."""
    if not is_num(hz):
        return DASH
    hz = float(hz)
    mode = freq_mode(ctx)
    if mode == "CPM":
        return f"{round(hz * 60):,} CPM"
    if mode == "Orders" and is_num(speed) and speed > 0:
        return f"{hz / speed:.2f}X"
    return f"{hz:.0f} Hz" if hz >= 1000 else f"{hz:.1f} Hz" if hz >= 100 else f"{hz:.2f} Hz"


def fmt_fixed(v: Any, dec: int = 2) -> str:
    """Fixed decimals without thousands separators (``toFixed``); em dash for missing values."""
    return f"{float(v):.{dec}f}" if is_num(v) else DASH


def esc(s: Any) -> str:
    return html.escape("" if s is None else str(s))


# ============================================================ spectrum maths ===
def convert_spectrum(values, df: float, kind: str, f_min: float | None = None, f_max: float | None = None
                     ) -> np.ndarray:
    """A linear-g spectrum (RMS per bin) -> ``acc`` (g) | ``vel`` (mm/s) | ``disp`` (um), firmware units.

    Bins below ``f_min`` (default 10 Hz) and above ``f_max`` are zeroed (the firmware's vib.lo / vib.hi rule)."""
    v = np.asarray(values, dtype=float)
    if kind == "acc" or v.size == 0:
        return v
    n = v.size
    f = np.arange(n) * float(df)
    lo = 10.0 if f_min is None else float(f_min)
    m = (np.arange(n) >= 1) & (f >= lo)
    if f_max:
        m &= f <= float(f_max)
    out = np.zeros(n)
    w = 2.0 * np.pi * f[m]
    out[m] = v[m] * G_MMS2 / w if kind == "vel" else v[m] * G_UMS2 / (w * w)
    return out


def scaled(values, k: float) -> np.ndarray:
    v = np.asarray(values, dtype=float)
    return v if k == 1 else v * k


def speed_hz(ctx, spec: Any = None) -> float | None:
    """Running speed (Hz) from the newest data: spectrum, ADXL features, LIVE, the m.rpm setting."""
    s = getattr(spec, "speed_hz", None) if spec is not None else None
    if is_num(s) and s > 0:
        return float(s)
    d = device(ctx)
    if d is not None:
        f = (getattr(d, "features", None) or {}).get("adxl") or {}
        sp = f.get("speed") if isinstance(f, dict) else None
        if isinstance(sp, dict) and is_num(sp.get("hz")) and sp["hz"] > 0:
            return float(sp["hz"])
        lv = getattr(d, "live", None) or {}
        if is_num(lv.get("rpm")) and lv["rpm"] > 0:
            return float(lv["rpm"]) / 60.0
    rpm = setting_num(ctx, "m.rpm", 0.0) if d is not None else 0.0
    return rpm / 60.0 if rpm and rpm > 0 else None


def order_lines(ctx, speed: float | None) -> list[dict]:
    """Fault-frequency markers for the vibration spectrum (Hz): ``{f, label, color, dash, group}``.

    groups: ``harm`` (1X..10X), ``brg`` (BPFO, BPFI, BSF, FTF, 2xBSF), ``line`` (2xLF), ``mesh`` (GMF, BPF)."""
    out: list[dict] = []
    if not (is_num(speed) and speed > 0):
        return out
    sp = float(speed)
    for n in range(1, 11):
        out.append({"f": n * sp, "label": f"{n}X", "color": "series1", "dash": None if n == 1 else [4, 4],
                    "group": "harm", "n": n})
    brg = bearing(ctx)
    if brg and brg.get("orders"):
        o = brg["orders"]
        for name, ordv, c in (("BPFO", o["bpfo"], "series2"), ("BPFI", o["bpfi"], "series5"),
                              ("BSF", o["bsf"], "series3"), ("FTF", o["ftf"], "series4")):
            out.append({"f": ordv * sp, "label": name, "color": c, "dash": [2, 3], "group": "brg", "order": ordv})
        out.append({"f": 2 * o["bsf"] * sp, "label": "2×BSF", "color": "series3", "dash": [2, 5], "group": "brg",
                    "order": 2 * o["bsf"]})
    line = setting_num(ctx, "m.line", 50.0) or 0.0
    if line > 0:
        out.append({"f": 2 * line, "label": "2×LF", "color": "series7", "dash": [6, 3], "group": "line"})
    teeth = setting_num(ctx, "m.teeth", 0.0) or 0.0
    if teeth > 0:
        out.append({"f": teeth * sp, "label": "GMF", "color": "series6", "dash": [6, 3], "group": "mesh"})
    blades = setting_num(ctx, "m.blades", 0.0) or 0.0
    if blades > 0:
        out.append({"f": blades * sp, "label": "BPF", "color": "series8", "dash": [6, 3], "group": "mesh"})
    return out


def sev_level(f: Any) -> int:
    """Severity level 0..3 of a finding: numeric ``s`` or its name ``sev``."""
    if isinstance(f, dict):
        s = f.get("s")
        if is_num(s):
            return max(0, min(3, int(s)))
        try:
            return SEV.index(str(f.get("sev")))
        except ValueError:
            return 0
    return 0


def spectrum_to_db(values, ref: float, floor: float = -200.0) -> np.ndarray:
    v = np.asarray(values, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        d = 20.0 * np.log10(np.where(v > 0, v, np.nan) / ref)
    return np.where(np.isfinite(d), d, floor)


# =================================================================== actions ===
async def quietly(coro) -> Any:
    """Await ``coro`` and swallow its error (background data requests)."""
    try:
        return await coro
    except Exception:
        return None


def refresh_spectra(view, slots: Iterable[str], cid: Any = None, missing: bool = True) -> None:
    """Keep a page's spectra current: ask for each of ``slots`` this link is not sent by itself (over Bluetooth the
    device pushes only ``adxl_z``, ``adxl_env`` and ``xmic`` after an analysis) when the one held is older than
    capture ``cid`` (or missing, unless ``missing`` is False: a page's own ``ensure`` asks for those).  Call it on a
    new FEATURES of the page's sensor and when the page is shown."""
    d = getattr(view.ctx, "connected_device", None)
    if d is None or not getattr(getattr(d, "link", None), "is_open", False):
        return
    from ...proto import mp
    subs = set(getattr(d, "subs", None) or ())
    for slot in dict.fromkeys(slots):
        if slot not in mp.SLOTS or "spec:" + slot in subs or "spec:all" in subs:
            continue
        have = (getattr(d, "spectra", None) or {}).get(slot)
        if have is None and not missing:
            continue
        if have is not None and (cid is None or getattr(have, "capture_id", None) == cid):
            continue
        view.run(quietly(d.request_spectrum(slot)))


def device_action(view, make_coro: Callable[[Any], Any], ok_text: str | Callable[[Any], str] | None = None,
                  err_prefix: str = "Command failed", on_ok: Callable[[Any], None] | None = None):
    """Run ``make_coro(device)`` from a plain slot; toast ``ok_text`` on success, the device's ``err`` when the
    reply says ``ok: false`` and ask for a connection first when there is none."""
    d = view.ctx.connected_device
    if d is None:
        view.toast(CONNECT_FIRST, "info")
        return None

    def done(r: Any) -> None:
        if isinstance(r, dict) and r.get("ok") is False:
            view.toast(f"{err_prefix}: {r.get('err') or 'rejected by the device'}", "error")
            return
        if ok_text:
            view.toast(ok_text(r) if callable(ok_text) else ok_text, "info")
        if on_ok is not None:
            on_ok(r)

    return view.run(make_coro(d), err_prefix, done)


class Coalescer(QtCore.QObject):
    """Coalesced redraws: ``mark('live')`` collects dirty parts; they render at most every ``interval`` ms and
    only while the view is shown (``view.is_shown``); hidden views keep the parts dirty for ``on_show``."""

    def __init__(self, view: QtWidgets.QWidget, renderers: Sequence[tuple[str, Callable[[], None]]],
                 interval: int = 40) -> None:
        super().__init__(view)
        self.view = view
        self.renderers = list(renderers)
        self.names = [n for n, _ in self.renderers]
        self.dirty: set[str] = set()
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(interval)
        self.timer.timeout.connect(self.flush)

    def mark(self, *parts: str) -> None:
        self.dirty.update(parts or self.names)
        if getattr(self.view, "is_shown", False) and not self.timer.isActive():
            self.timer.start()

    def mark_all(self) -> None:
        self.mark(*self.names)

    def flush(self) -> None:
        if not getattr(self.view, "is_shown", False) or not self.dirty:
            return
        parts, self.dirty = self.dirty, set()
        for name, fn in self.renderers:
            if name in parts:
                try:
                    fn()
                except Exception:          # a renderer must never take the view down
                    traceback.print_exc()

    def now(self, *parts: str) -> None:
        """Mark and render immediately (if shown)."""
        self.dirty.update(parts or self.names)
        self.timer.stop()
        self.flush()

    def stop(self) -> None:
        self.timer.stop()


# =================================================================== layouts ===
class FlowLayout(QtWidgets.QLayout):
    """Items left to right, wrapping to the next line (like CSS ``flex-wrap``); items of a line share its
    bottom edge, so labelled fields and buttons line up."""

    def __init__(self, parent: QtWidgets.QWidget | None = None, spacing: int = 8, v_spacing: int | None = None) -> None:
        super().__init__(parent)
        self._items: list[QtWidgets.QLayoutItem] = []
        self._h = spacing
        self._v = spacing if v_spacing is None else v_spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QtWidgets.QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return self._do_layout(QtCore.QRect(0, 0, w, 0), True)

    def setGeometry(self, rect: QtCore.QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QtCore.QSize:
        return self.minimumSize()

    def minimumSize(self) -> QtCore.QSize:
        size = QtCore.QSize()
        for it in self._items:
            if not it.isEmpty():
                size = size.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return size + QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect: QtCore.QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        lines: list[list[tuple[QtWidgets.QLayoutItem, QtCore.QSize]]] = [[]]
        x = eff.x()
        for it in self._items:
            if it.isEmpty():
                continue
            hint = it.sizeHint()
            if lines[-1] and x + hint.width() > eff.right() + 1:
                lines.append([])
                x = eff.x()
            lines[-1].append((it, hint))
            x += hint.width() + self._h
        y = eff.y()
        for line in lines:
            if not line:
                continue
            lh = max(h.height() for _, h in line)
            if not test_only:
                x = eff.x()
                for it, hint in line:
                    it.setGeometry(QtCore.QRect(QtCore.QPoint(x, y + lh - hint.height()), hint))
                    x += hint.width() + self._h
            y += lh + self._v
        return max(0, y - self._v - rect.y() + m.bottom())


def flow(*widgets: QtWidgets.QWidget, spacing: int = 8) -> QtWidgets.QWidget:
    w = QtWidgets.QWidget()
    lay = FlowLayout(w, spacing)
    for x in widgets:
        if x is not None:
            lay.addWidget(x)
    sp = w.sizePolicy()
    sp.setHeightForWidth(True)
    w.setSizePolicy(sp)
    return w


def field(text: str, control: QtWidgets.QWidget) -> QtWidgets.QWidget:
    """A control with a small muted label above it."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(3)
    lb = label(text, "small")
    lb.setBuddy(control)
    lay.addWidget(lb)
    lay.addWidget(control)
    return w


def choices(pairs: Iterable[tuple]) -> list[tuple]:
    """``[(value, label)]`` option tables -> ``[(label, value)]`` for
    :func:`mmdesk.ui.widgets.combo`."""
    return [(lbl, val) for val, lbl in pairs]


def plot_size_hint(w: QtWidgets.QWidget) -> QtCore.QSize:
    """A modest size hint for pyqtgraph widgets: QGraphicsView derives its hint from the scene rectangle, which
    makes height-for-width layouts (any page with a FlowLayout) give every plot far more height than its
    minimum."""
    return QtCore.QSize(420, max(120, w.minimumHeight()))


def clear_layout(lay: QtWidgets.QLayout) -> None:
    """Remove and delete every item of a layout (nested layouts too)."""
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())


def note(text: str = "") -> QtWidgets.QLabel:
    """Muted small note under a chart."""
    return label(text, "small", wrap=True)


# =================================================================== widgets ===
class DotChip(QtWidgets.QLabel):
    """Sensor / status chip: coloured dot + text + muted note.

    ``state``: ``ok`` (green dot), ``rec`` (red record dot), ``warn`` (amber), ``missing`` (red), ``off`` (grey),
    ``info`` (accent), ``plain`` (no dot).  The state is also named in the note, never by colour alone."""

    STATES = {"ok": ("on", "ok"), "rec": ("on", "alarm"), "warn": ("off", "watch"), "missing": ("missing", "alarm"),
              "off": ("off", "muted"), "info": ("off", "accent"), "plain": ("off", None),
              "primary": ("off", "ok"), "supporting": ("off", "accent")}

    def __init__(self, text: str = "", state: str = "off", note_text: str = "", tip: str = "") -> None:
        super().__init__()
        theme.set_role(self, "chip")
        self.setTextFormat(Qt.TextFormat.RichText)
        self._text, self._state, self._note = text, state, note_text
        self._variant = None
        if tip:
            self.setToolTip(tip)
        THEME.changed.connect(self._on_theme)
        self._render()

    def set(self, text: str | None = None, state: str | None = None, note_text: str | None = None,
            tip: str | None = None) -> None:
        changed = False
        for attr, v in (("_text", text), ("_state", state), ("_note", note_text)):
            if v is not None and getattr(self, attr) != v:
                setattr(self, attr, v)
                changed = True
        if tip is not None and tip != self.toolTip():
            self.setToolTip(tip)
        if changed:
            self._render()

    def _on_theme(self, *_a) -> None:
        try:
            self._render()
        except RuntimeError:       # the C++ object is gone
            pass

    def _render(self) -> None:
        variant, dot = self.STATES.get(self._state, ("off", "muted"))
        if variant != self._variant:
            self._variant = variant
            theme.set_variant(self, variant)
        parts = []
        if dot:
            parts.append(f'<span style="color:{theme.hex_color(dot)}">●</span>')
        parts.append(esc(self._text))
        if self._note:
            parts.append(f'<span style="color:{theme.hex_color("muted")}">{esc(self._note)}</span>')
        self.setText("&nbsp;".join(parts))


class SevStrip(QtWidgets.QWidget):
    """Thin rounded bar in a severity colour."""

    def __init__(self, level: int = 0, width: int = 4, parent=None) -> None:
        super().__init__(parent)
        self.level = level
        self.setFixedWidth(width)
        self.setMinimumHeight(16)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        try:
            self.update()
        except RuntimeError:
            pass

    def set_level(self, level: int) -> None:
        if level != self.level:
            self.level = level
            self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.severity_color(self.level))
        r = QtCore.QRectF(self.rect())
        p.drawRoundedRect(r, r.width() / 2, r.width() / 2)
        p.end()


class CheckMark(QtWidgets.QWidget):
    """Circle with a check mark in the ``okInk`` colour (healthy banners)."""

    def __init__(self, size: int = 34, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        try:
            self.update()
        except RuntimeError:
            pass

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        s = min(self.width(), self.height())
        k = s / 24.0
        pen = QtGui.QPen(color("okInk"), max(1.6, 2.0 * k), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                         Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawEllipse(QtCore.QPointF(12 * k, 12 * k), 9.5 * k, 9.5 * k)
        path = QtGui.QPainterPath(QtCore.QPointF(7.5 * k, 12.5 * k))
        path.lineTo(10.5 * k, 15.5 * k)
        path.lineTo(16.5 * k, 9.0 * k)
        p.drawPath(path)
        p.end()


class HealthyBanner(QtWidgets.QFrame):
    """'No faults found' panel with a check mark."""

    def __init__(self, title: str, text: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("cardSoft")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(14)
        lay.addWidget(CheckMark(34), 0, Qt.AlignmentFlag.AlignVCenter)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(2)
        self.title = label(title, "h3")
        self.text = label(text, "muted", wrap=True)
        col.addWidget(self.title)
        col.addWidget(self.text)
        lay.addLayout(col, 1)


class SafeConfidenceBar(ConfidenceBar):
    """:class:`~mmdesk.ui.widgets.ConfidenceBar` that tolerates a theme change after its deletion.

    The shared widget connects ``THEME.changed`` to a lambda that calls ``self.update()``; once the C++ object is
    gone that raises "Internal C++ object already deleted" on every theme switch.  The views also reuse their
    finding rows instead of deleting them, so no wrapper is kept alive by the lambda."""

    def update(self, *a) -> None:
        try:
            super().update(*a)
        except RuntimeError:
            pass


class FindingMini(QtWidgets.QWidget):
    """One row of the Overview's top findings: severity bar, name, severity badge, confidence bar and %.
    Reusable: ``set(name, level, conf)`` updates it in place."""

    def __init__(self, name: str = "", level: int = 0, conf: Any = None, parent=None) -> None:
        super().__init__(parent)
        g = QtWidgets.QGridLayout(self)
        g.setContentsMargins(0, 7, 0, 7)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(5)
        self.strip = SevStrip(0, 4)
        g.addWidget(self.strip, 0, 0, 2, 1)
        self.name = label("", "h3")
        self.name.setWordWrap(True)
        g.addWidget(self.name, 0, 1)
        self.badge = Badge("", "muted")
        g.addWidget(self.badge, 0, 2, Qt.AlignmentFlag.AlignRight)
        self.bar = SafeConfidenceBar(0.0, 0)
        self.bar.setToolTip("Confidence")
        g.addWidget(self.bar, 1, 1)
        self.pct = label("", "small")
        self.pct.setMinimumWidth(34)
        self.pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        g.addWidget(self.pct, 1, 2)
        g.setColumnStretch(1, 1)
        self.set(name, level, conf)

    def set(self, name: str, level: int, conf: Any) -> None:
        lv = max(0, min(3, int(level or 0)))
        c = max(0.0, min(100.0, float(conf))) if is_num(conf) else 0.0
        sv = kb.sev(lv)
        self.strip.set_level(lv)
        self.name.setText(name)
        self.badge.set(sv["label"], SEV_CSS[lv])
        self.bar.set(c, lv)
        self.pct.setText(f"{int(c)}%")
        self.setAccessibleName(f"{name}, {sv['label']}, {int(c)} percent confidence")


class RangeSparkline(Sparkline):
    """:class:`~mmdesk.ui.widgets.Sparkline` with an optional fixed value range (the health sparkline is
    drawn on 0..100, so a dip from 42 to 38 does not look like a crash)."""

    def __init__(self, parent=None, color_name: str = "accent", vmin: float | None = None,
                 vmax: float | None = None) -> None:
        super().__init__(parent, color_name)
        self.vmin, self.vmax = vmin, vmax

    def paintEvent(self, e) -> None:
        if self.vmin is None and self.vmax is None:
            super().paintEvent(e)
            return
        v = self.values
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if len(v) < 2:
            p.setPen(color("muted"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "waiting for data")
            p.end()
            return
        lo = self.vmin if self.vmin is not None else min(v)
        hi = self.vmax if self.vmax is not None else max(v)
        if hi - lo < 1e-12:
            hi = lo + 1.0
        pad = 4
        pts = [QtCore.QPointF(pad + (w - 2 * pad) * i / (len(v) - 1),
                              h - pad - (h - 2 * pad) * (min(max(x, lo), hi) - lo) / (hi - lo))
               for i, x in enumerate(v)]
        path = QtGui.QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        fill = QtGui.QPainterPath(path)
        fill.lineTo(pts[-1].x(), h - pad)
        fill.lineTo(pts[0].x(), h - pad)
        fill.closeSubpath()
        c = color(self.color_name)
        fc = QtGui.QColor(c)
        fc.setAlphaF(0.15)
        p.fillPath(fill, fc)
        p.setPen(QtGui.QPen(c, 1.6))
        p.drawPath(path)
        p.setBrush(c)
        p.drawEllipse(pts[-1], 2.5, 2.5)
        p.end()


class LinkToggle(QtWidgets.QLabel):
    """A disclosure link (``▸ text`` / ``▾ text``) in the accent colour."""

    toggled = Signal(bool)

    def __init__(self, text: str, expanded: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._text = text
        self.expanded = bool(expanded)
        theme.set_role(self, "link")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                     | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.linkActivated.connect(lambda _href: self.set_expanded(not self.expanded, True))
        THEME.changed.connect(self._render)
        self._render()

    def set_expanded(self, on: bool, emit: bool = False) -> None:
        self.expanded = bool(on)
        self._render()
        if emit:
            self.toggled.emit(self.expanded)

    def _render(self, *_a) -> None:
        try:
            arrow = "▾" if self.expanded else "▸"
            self.setText(f'<a href="toggle" style="color:{theme.hex_color("accent")}; text-decoration:none; '
                         f'font-weight:600">{arrow}&nbsp;{esc(self._text)}</a>')
        except RuntimeError:
            pass


class KvGrid(QtWidgets.QWidget):
    """Two-column key / value list; ``set_rows([(key, value, tip), ...])``."""

    def __init__(self, key_role: str = "muted", value_role: str = "h3", parent=None) -> None:
        super().__init__(parent)
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        self.key_role, self.value_role = key_role, value_role
        self._rows: list[tuple[QtWidgets.QLabel, QtWidgets.QLabel]] = []

    def set_rows(self, rows: Sequence[tuple]) -> None:
        while len(self._rows) < len(rows):
            i = len(self._rows)
            k = label("", self.key_role)
            v = label("", self.value_role, wrap=True)
            v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.grid.addWidget(k, i, 0, Qt.AlignmentFlag.AlignTop)
            self.grid.addWidget(v, i, 1, Qt.AlignmentFlag.AlignTop)
            self._rows.append((k, v))
        for i, (k, v) in enumerate(self._rows):
            if i < len(rows):
                row = rows[i]
                k.setText(str(row[0]))
                v.setText(str(row[1]))
                tip = row[2] if len(row) > 2 else ""
                k.setToolTip(tip)
                v.setToolTip(tip)
                k.show()
                v.show()
            else:
                k.hide()
                v.hide()


def swatch_icon(token: str, size: int = 10) -> QtGui.QIcon:
    """A small rounded square in a theme colour (``seriesN`` tokens are 1-based like the CSS)."""
    pm = QtGui.QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(token_color(token))
    p.drawRoundedRect(QtCore.QRectF(2, 2, size * 2 - 4, size * 2 - 4), 4, 4)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QtGui.QIcon(pm)


def token_color(token: Any, alpha: float | None = None) -> QtGui.QColor:
    """QColor of a theme token; ``series1``..``series8`` are the 1-based series colours."""
    if isinstance(token, QtGui.QColor):
        c = QtGui.QColor(token)
    else:
        t = str(token or "accent")
        if t.startswith("series") and t[6:].isdigit():
            c = theme.series(int(t[6:]) - 1)
        else:
            c = color(t)
    if alpha is not None:
        c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def make_pen(token: Any, width: float = 1.0, dash: Any = None, alpha: float | None = None) -> QtGui.QPen:
    """Cosmetic pen; ``dash`` is None (solid), True (dashed) or a dash array like ``[4, 4]``."""
    pen = pg.mkPen(token_color(token, alpha), width=width)
    if dash is True:
        pen.setStyle(Qt.PenStyle.DashLine)
    elif isinstance(dash, (list, tuple)) and len(dash) >= 2:
        pen.setDashPattern([max(0.5, float(x) / max(width, 0.5)) for x in dash])
    pen.setCosmetic(True)
    return pen


def _text_px(item: pg.TextItem) -> tuple[float, float]:
    """Pixel size of a pyqtgraph TextItem.  ``item.boundingRect()`` is in view units (the item undoes the view
    scaling); the inner QGraphicsTextItem's rectangle is in pixels."""
    try:
        r = item.textItem.boundingRect()
        return max(1.0, r.width()), max(1.0, r.height())
    except (AttributeError, RuntimeError):
        return 40.0, 18.0


def _overlap(a: tuple, b: tuple, pad: float = 2.0) -> bool:
    """Do two (left, top, right, bottom) pixel boxes overlap (with a small gap)?"""
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def _overlay_label(parent: QtWidgets.QWidget, text: str) -> QtWidgets.QLabel:
    lb = label(text, "muted", wrap=True)
    lb.setParent(parent)
    lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    lb.hide()
    return lb


# ================================================================= spectrum ===
CURSOR_MODES = ("single", "harmonic", "sideband", "delta")


class SpecPlot(SpectrumPlot):
    """:class:`~mmdesk.ui.plots.SpectrumPlot` with extras and the manual-analysis tools.

    * ``log_x`` (audio), ``db`` (values already in dB: the y range is the peak + 6 dB down to
      ``dynamic_range_db``), log y with the same dynamic range, ``min_hz`` / ``max_hz`` home range;
    * the y range always follows the visible frequency range (wheel / drag zoom only the frequency axis);
    * ``peak_labels`` = label the N strongest peaks in view with their frequency AND amplitude (``peak_amp``);
      :meth:`set_peak_list` labels given peaks (a view's peak table) instead of finding them; marker labels are
      placed in up to three rows so they never overlap (labels that do not fit are hidden, the line stays);
    * :meth:`set_band_overlay` shades frequency bands (the six bands) with their labels in a row above the
      marker rows;
    * hover snaps to the local maximum; a click places cursors by :attr:`cursor_mode`: ``single`` (one cursor),
      ``harmonic`` (cursor + x2..x10 ticks, the default), ``sideband`` (carrier; while no spacing is set the next
      click sets it, Shift+click picks it again; +-1..+-5 lines, :meth:`set_spacing`) and ``delta`` (cursor A, then
      B; Shift+click moves A).  A click on a cursor removes it; double click = remove all + home range.
      :attr:`cursorInfo` emits ``{f, bin, value, unit, cpm, order, marker, pinned}`` (hover, or cursor A) or None;
      :attr:`cursorsChanged` fires when a cursor, the spacing or the mode changes (read-out tables:
      :func:`cursor_row`, :func:`harmonic_table`, :func:`sideband_table`, :func:`delta_table`);
    * an empty-state text while there is no data."""

    cursorInfo = Signal(object)
    cursorsChanged = Signal()
    spacingPicked = Signal(float)

    # class defaults: the base constructor calls overridden methods before __init__ finishes
    _ready = False
    _log_x = False
    _series = 0
    _fill_on = True
    _empty = None
    _peak_list = None
    cursor_mode = "harmonic"
    cursor_b_hz = None
    sb_spacing = None
    _cursor_items: Sequence = ()
    _overlay_defs: Sequence = ()
    _overlay_items: Sequence = ()
    _overlay_labels: Sequence = ()

    def __init__(self, parent=None, y_label: str = "", log_y: bool = False, min_height: int = 220, fill: bool = True,
                 series: int = 0, peak_labels: int = 0, empty_text: str = "Waiting for a spectrum…",
                 db: bool = False, dynamic_range_db: float = 80.0, log_x: bool = False,
                 min_hz: float | None = None, max_hz: float | None = None, peak_amp: bool = True,
                 cursor_mode: str = "harmonic") -> None:
        super().__init__(parent, y_label, log_y, min_height, fill)
        self._series = int(series)
        self._fill_on = bool(fill)
        self._log_x = bool(log_x)
        self.db = bool(db)
        self.dynamic_range_db = float(dynamic_range_db)
        self.min_hz = min_hz
        self.max_hz = max_hz
        self.peak_labels = int(peak_labels)
        self.peak_amp = bool(peak_amp)
        self._peak_list: list[tuple[float, float]] | None = None
        self.cursor_mode = cursor_mode if cursor_mode in CURSOR_MODES else "harmonic"
        self.cursor_b_hz: float | None = None
        self.sb_spacing: float | None = None
        self.sb_count = 5
        self.harm_count = 10
        self._cursor_items: list = []
        self._overlay_defs: list[dict] = []
        self._overlay_items: list = []
        self._overlay_labels: list = []
        self._marker_defs: list[dict] = []
        self._band_defs: list[tuple[float, float]] = []
        self._peak_items: list[pg.TextItem] = []
        self._label_rects: list[tuple[float, float, float, float]] = []   # marker / band labels, px (l, t, r, b)
        self._label_band = 0.0                                              # px at the top used by them
        self._user_zoomed = False
        self._hovering = False
        vb = self.plotItem.getViewBox()
        vb.setMouseEnabled(x=True, y=False)
        vb.disableAutoRange()
        self._relayout_timer = QtCore.QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(30)
        self._relayout_timer.timeout.connect(self._relayout)
        vb.sigRangeChangedManually.connect(self._on_manual_range)
        vb.sigXRangeChanged.connect(self._on_x_range)
        self._hover_line = pg.InfiniteLine(angle=90, movable=False, pen=make_pen("text", 1.0, alpha=0.35))
        self._hover_line.setZValue(50)
        self._hover_line.hide()
        self.addItem(self._hover_line, ignoreBounds=True)
        self._empty = _overlay_label(self, empty_text)
        self.plotItem.setLogMode(x=self._log_x, y=bool(log_y))
        self._ready = True
        self._apply_series()
        self._apply_log_ticks()
        self._update_empty()

    # -- configuration -------------------------------------------------------
    def set_series(self, i: int) -> None:
        self._series = int(i)
        self._apply_series()

    def _apply_series(self) -> None:
        c = theme.series(self._series)
        self.curve._mm_series = self._series
        self.curve.setPen(make_pen(c, 1.3))
        if self._fill_on:
            fc = QtGui.QColor(c)
            fc.setAlphaF(0.12)
            self.curve.setBrush(pg.mkBrush(fc))
            self.curve.setFillLevel(-30.0 if self.log_y() else (-1e6 if self.db else 0.0))

    def set_empty_text(self, text: str) -> None:
        self._empty.setText(text)

    def set_log_y(self, on: bool) -> None:
        self.plotItem.setLogMode(x=self._log_x, y=bool(on))
        if self._ready:
            self._apply_series()
            self._redraw()

    def set_log_x(self, on: bool) -> None:
        if bool(on) == self._log_x:
            return
        self._log_x = bool(on)
        self._user_zoomed = False
        self.plotItem.setLogMode(x=self._log_x, y=self.log_y())
        self._apply_log_ticks()
        self._redraw()

    def set_db(self, on: bool, dynamic_range_db: float | None = None) -> None:
        self.db = bool(on)
        if dynamic_range_db is not None:
            self.dynamic_range_db = float(dynamic_range_db)
        self._apply_series()

    def set_range(self, min_hz: float | None = None, max_hz: float | None = None) -> None:
        """Home frequency range (Hz); the current zoom is reset."""
        self.min_hz, self.max_hz = min_hz, max_hz
        self._user_zoomed = False
        self._home()
        self._relayout_timer.start()

    def set_peak_labels(self, count: int) -> None:
        """How many peaks to label (0 = none)."""
        self.peak_labels = max(0, int(count))
        if self._ready:
            self._relayout_timer.start()

    def set_peak_list(self, peaks: Iterable | None) -> None:
        """Label these peaks ``[(f_hz, amplitude), ...]`` (amplitude in the plotted units, e.g. the view's peak
        table) instead of finding them in the curve; None = find them."""
        if peaks is None:
            self._peak_list = None
        else:
            out = []
            for p in peaks:
                try:
                    f, a = float(p[0]), float(p[1])
                except (TypeError, ValueError, IndexError):
                    continue
                if math.isfinite(f) and f > 0 and math.isfinite(a):
                    out.append((f, a))
            self._peak_list = out
        if self._ready:
            self._relayout_timer.start()

    def set_freq_mode(self, mode: str, speed_hz: float | None = None) -> None:
        vb = self.plotItem.getViewBox()
        keep = None
        if self._user_zoomed and self._freqs.size:
            (x0, x1), _ = vb.viewRange()
            keep = (self._hz_at(x0), self._hz_at(x1))
        self.freq_mode = mode or "Hz"
        self.speed_hz = speed_hz if is_num(speed_hz) and speed_hz > 0 else None
        lbl = {"Hz": "Frequency (Hz)", "CPM": "Frequency (CPM)"}.get(self.freq_mode, "Order (× running speed)")
        if is_orders(self.freq_mode) and not self.speed_hz:
            lbl = "Frequency (Hz) - orders need a speed"
        self.set_labels(lbl, None)
        self._apply_log_ticks()
        self._redraw()
        if keep is not None:
            vb.setXRange(self._xv(keep[0]), self._xv(keep[1]), padding=0)
            self._auto_y()

    def clear_data(self) -> None:
        """Remove the spectrum, markers, bands, band overlay and cursors (show the empty-state text).

        Not called ``clear``: pyqtgraph's PlotWidget installs ``clear``, ``addItem``, ``setXRange`` ... as instance
        attributes bound to its PlotItem, which shadow subclass methods (``clear`` would remove every item)."""
        self.cursor_b_hz = None
        self.set_cursor(None)
        self.set_markers([])
        self.set_bands([])
        self.set_band_overlay([])
        self.set_spectrum(1.0, np.zeros(0))

    def _apply_log_ticks(self) -> None:
        """1-2-5 ticks per decade on a log frequency axis (``20 50 100 200 500 1k 2k``);
        pyqtgraph's own log ticks print ``3·10¹`` labels that overlap."""
        ax = self.plotItem.getAxis("bottom")
        if not self._log_x:
            ax.setTicks(None)
            return
        major, minor = [], []
        for e in range(-2, 7):
            for m in range(1, 10):
                v = m * 10.0 ** e
                if m in (1, 2, 5):
                    txt = f"{v / 1000:g}k" if v >= 1000 else f"{v:g}"
                    major.append((math.log10(v), txt))
                else:
                    minor.append((math.log10(v), ""))
        ax.setTicks([major, minor])

    # -- coordinates -----------------------------------------------------------
    def _xv(self, f_hz: float) -> float:
        v = float(f_hz) * self._xk()
        return math.log10(max(v, 1e-9)) if self._log_x else v

    def _hz_at(self, x_view: float) -> float:
        v = 10.0 ** x_view if self._log_x else x_view
        return v / self._xk()

    def _yv(self, y: float) -> float:
        if self.log_y():
            return math.log10(y) if y > 0 else -math.inf
        return y

    def _df(self) -> float:
        f = self._freqs
        return float(f[1] - f[0]) if f.size > 1 else 1.0

    def _bin_at(self, hz: float) -> int:
        n = self._freqs.size
        if not n:
            return -1
        return int(np.clip(round(hz / self._df()), 0, n - 1))

    def _px_per_view(self) -> float:
        vb = self.plotItem.getViewBox()
        (x0, x1), _ = vb.viewRange()
        return max(1.0, vb.width()) / ((x1 - x0) or 1.0)

    def _snap(self, k: int) -> int:
        """Search +-4 px worth of bins for the local maximum."""
        n = self._freqs.size
        if k < 0 or n < 3:
            return k
        k1 = min(k + 1, n - 1)
        ppb = abs(self._xv(self._freqs[k1]) - self._xv(self._freqs[max(k1 - 1, 0)])) * self._px_per_view() or 1.0
        span = max(1, min(200, int(round(4.0 / ppb))))
        lo, hi = max(1, k - span), min(n, k + span + 1)
        if hi <= lo:
            return k
        seg = self._vals[lo:hi]
        if not np.isfinite(seg).any():
            return k
        return lo + int(np.nanargmax(seg))

    # -- drawing ---------------------------------------------------------------
    def _redraw(self) -> None:
        if not self._ready:
            return super()._redraw()
        k = self._xk()
        f, v = self._freqs, self._vals
        if self._log_x and f.size:
            lo = max(float(self.min_hz or 0.0), float(f[1]) if f.size > 1 else 0.0, 1e-6)
            m = f >= lo
            f, v = f[m], v[m]
        self.curve.setData(f * k, self._safe(v) if v.size else v)
        self._place_markers()
        self._place_bands()
        self._place_overlay_bands()
        self._draw_cursors()
        self._update_empty()
        self._set_limits()
        if not self._user_zoomed:
            self._home()
        else:
            self._auto_y()
        self._relayout_timer.start()

    def _update_empty(self) -> None:
        empty = not self._freqs.size
        self._empty.setVisible(empty)
        if empty:
            self._place_overlay()
            self._readout.setText("")

    def _place_overlay(self) -> None:
        r = self.rect().adjusted(40, 10, -10, -30)
        self._empty.setGeometry(r)
        self._empty.raise_()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self._ready:
            self._place_overlay()
            self._relayout_timer.start()

    def sizeHint(self) -> QtCore.QSize:
        return plot_size_hint(self)

    def _domain(self) -> tuple[float, float] | None:
        f = self._freqs
        if not f.size:
            return None
        lo = 0.0
        if self._log_x:
            lo = max(float(self.min_hz or 0.0), float(f[1]) if f.size > 1 else 1.0, 1e-3)
        return lo, float(f[-1])

    def _set_limits(self) -> None:
        vb = self.plotItem.getViewBox()
        d = self._domain()
        if d is None or not d[1] > d[0]:
            vb.setLimits(xMin=-1e307, xMax=1e307)       # None breaks pyqtgraph's log-mode limit code
            return
        vb.setLimits(xMin=self._xv(d[0]), xMax=self._xv(d[1]))

    def _home(self) -> None:
        d = self._domain()
        if d is None:
            return
        lo, last = d
        if self.min_hz and self.min_hz > lo:
            lo = float(self.min_hz)
        hi = min(float(self.max_hz), last) if self.max_hz and self.max_hz > 0 else last
        if not hi > lo:
            hi = lo + 1.0
        self.plotItem.getViewBox().setXRange(self._xv(lo), self._xv(hi), padding=0)
        self._auto_y()

    def _visible(self) -> np.ndarray:
        f, v = self._freqs, self._vals
        if not f.size:
            return np.zeros(0)
        (x0, x1), _ = self.plotItem.getViewBox().viewRange()
        f0, f1 = self._hz_at(x0), self._hz_at(x1)
        m = (f >= f0) & (f <= f1) & np.isfinite(v)
        if self._log_x:
            m &= f > 0
        vis = v[m]
        if not vis.size:
            vis = v[np.isfinite(v)]
        return vis

    def _auto_y(self) -> None:
        vis = self._visible()
        if not vis.size:
            return
        vb = self.plotItem.getViewBox()
        dyn = self.dynamic_range_db
        if self.db:
            mx, mn = float(vis.max()), float(vis.min())
            hi = math.ceil((mx + 6.0) / 10.0) * 10.0
            lo = max(math.floor(mn / 10.0) * 10.0, hi - dyn)
            if hi <= lo:
                hi = lo + 10.0
            y0, y1, ym = lo, hi, mx
        elif self.log_y():
            pos = vis[vis > 0]
            mx = float(pos.max()) if pos.size else 1.0
            hi = 10.0 ** (math.ceil(math.log10(mx * 1.6) * 2.0) / 2.0)
            lo = hi / 10.0 ** (dyn / 20.0)
            mn = float(pos.min()) if pos.size else lo
            if mn > lo:
                lo = 10.0 ** math.floor(math.log10(mn))
            if hi <= lo:
                hi = lo * 10.0
            y0, y1, ym = math.log10(lo), math.log10(hi), math.log10(mx)
        else:
            mx = float(vis.max())
            if not mx > 0:
                mx = 1.0
            y0, y1, ym = 0.0, mx * 1.12, mx
        vb.setYRange(y0, self._headroom(y0, y1, ym), padding=0)

    def _headroom(self, y0: float, y1: float, ymax: float) -> float:
        """Raise the top of the y range so the highest peak (and its label) stays below the marker / band label
        rows (they sit inside the plot area)."""
        band = self._label_band
        if band <= 0 or not (y1 > y0):
            return y1
        h = max(60.0, self.plotItem.getViewBox().height())
        peak_label = (36.0 if self.peak_amp else 22.0) if self.peak_labels > 0 else 22.0
        frac = min(0.45, (band + peak_label + 6.0) / h)       # + one peak label and a gap
        if (y1 - ymax) / (y1 - y0) >= frac:
            return y1
        return (ymax - frac * y0) / (1.0 - frac)

    def _on_manual_range(self, *_a) -> None:
        self._user_zoomed = True

    def _on_x_range(self, *_a) -> None:
        if self._ready:
            self._relayout_timer.start()

    def _relayout(self) -> None:
        if not self._ready or self.plotItem is None:
            return
        try:
            self._layout_marker_labels()
            self._auto_y()
            self._update_peak_labels()
            if self.cursor_mode == "sideband" and self.cursor_hz is not None and self.sb_spacing:
                self._draw_cursors()                  # sideband labels depend on the zoom
        except RuntimeError:      # the widget is being destroyed
            pass

    def close(self) -> bool:
        """pyqtgraph's PlotWidget.close() drops the PlotItem: stop the timers first so nothing touches it."""
        self._ready = False
        try:
            self._relayout_timer.stop()
        except (AttributeError, RuntimeError):
            pass
        return super().close()

    def reset_view(self) -> None:
        self._user_zoomed = False
        self._home()
        self._relayout_timer.start()

    def apply_theme(self) -> None:
        if self.plotItem is None:          # closed; the shared ThemedPlot keeps a THEME.changed lambda
            return
        super().apply_theme()
        if not self._ready:
            return
        self._apply_series()
        self._hover_line.setPen(make_pen("text", 1.0, alpha=0.35))
        self._place_markers()
        self._place_bands()
        self._place_overlay_bands()
        self._draw_cursors()
        self._update_peak_labels()

    # -- markers / bands / band overlay ------------------------------------------
    def set_markers(self, markers: Iterable[dict]) -> None:
        """markers: ``[{"f": Hz, "label": str, "color": token, "dash": None | True | [a, b]}]``"""
        self._marker_defs = sorted((dict(m) for m in (markers or []) if m and is_num(m.get("f")) and m["f"] > 0),
                                   key=lambda m: m["f"])
        self._place_markers()

    def _place_markers(self) -> None:
        for ln in self._markers:
            self.removeItem(ln)
        self._markers = []
        if not self._ready:
            return
        for m in self._marker_defs:
            tok = m.get("color") or "series2"
            pen = make_pen(tok, float(m.get("width") or 1.0), m.get("dash"), alpha=0.9)
            text = str(m.get("label") or "")
            kw = {}
            if text:
                kw = {"label": text.replace("{", "(").replace("}", ")"),
                      "labelOpts": {"position": 0.98, "anchors": [(0.5, 0.0), (0.5, 0.0)], "color": color("text2"),
                                    "fill": pg.mkBrush(color("panel", 0.92)), "border": make_pen(tok, 1.0),
                                    "movable": False}}
            ln = pg.InfiniteLine(pos=self._xv(m["f"]), angle=90, movable=False, pen=pen, **kw)
            if text:
                ln.label.setFont(theme.font(7.5))
            ln._mm_f = m["f"]
            ln._mm_def = m
            ln.setZValue(5)
            self.addItem(ln, ignoreBounds=True)
            self._markers.append(ln)
        self._layout_marker_labels()

    def _layout_marker_labels(self) -> None:
        self._label_rects = []
        self._label_band = 0.0
        if not self._markers and not self._overlay_labels:
            return
        vb = self.plotItem.getViewBox()
        (x0, x1), _ = vb.viewRange()
        w, h = max(1.0, vb.width()), max(40.0, vb.height())
        span = (x1 - x0) or 1.0
        row_off = 0.0
        if self._overlay_labels:
            # row 0: the band labels, centred on the visible part of their band; the largest value first, the full
            # text or else the short one where it does not collide with a placed label
            boxes: list[tuple[float, float]] = []
            tallest = 0.0
            for ln in sorted(self._overlay_labels, key=lambda x: -x._mm_prio):
                lab = ln.label
                a, b = max(x0, ln._mm_x0), min(x1, ln._mm_x1)
                if b <= a:
                    lab.setVisible(False)
                    continue
                ln.setValue((a + b) / 2.0)
                px = ((a + b) / 2.0 - x0) / span * w
                placed = False
                for txt in (ln._mm_text, ln._mm_short):
                    if not txt:
                        continue
                    lab.format = txt
                    lab.setText(txt)
                    tw, th = _text_px(lab)
                    left = px - tw / 2
                    if left >= -2 and left + tw <= w + 2 and not any(left < r + 3 and l < left + tw + 3
                                                                     for l, r in boxes):
                        top = 2.0
                        lab.setPosition(max(0.0, 1.0 - top / h))
                        lab.setVisible(True)
                        boxes.append((left, left + tw))
                        self._label_rects.append((left, top, left + tw, top + th))
                        self._label_band = max(self._label_band, top + th)
                        tallest = max(tallest, th)
                        placed = True
                        break
                if not placed:
                    lab.setVisible(False)
            row_off = tallest + 2.0 if tallest else 0.0
        rows = [-math.inf] * 3
        for ln in self._markers:
            lab = getattr(ln, "label", None)
            if lab is None:
                continue
            x = ln.value()
            if not (x0 <= x <= x1):
                lab.setVisible(False)
                continue
            px = (x - x0) / span * w
            tw, th = _text_px(lab)
            left = px - tw / 2
            placed = False
            for r in range(3):
                if left > rows[r] + 3 and left >= -2 and left + tw <= w + 2:
                    top = 2.0 + row_off + r * (th + 1.0)
                    lab.setPosition(max(0.0, 1.0 - top / h))
                    lab.setVisible(True)
                    rows[r] = left + tw
                    self._label_rects.append((left, top, left + tw, top + th))
                    self._label_band = max(self._label_band, top + th)
                    placed = True
                    break
            if not placed:
                lab.setVisible(False)

    def set_bands(self, bands: Iterable) -> None:
        """Grey out frequency ranges: ``[(f0, f1)]`` or ``[{"from": f0, "to": f1}]`` (Hz)."""
        out = []
        for b in bands or []:
            if isinstance(b, dict):
                b = (b.get("from"), b.get("to"))
            try:
                f0, f1 = float(b[0]), float(b[1])
            except (TypeError, ValueError, IndexError):
                continue
            if math.isfinite(f0) and math.isfinite(f1) and f1 > f0:
                out.append((f0, f1))
        self._band_defs = out
        self._place_bands()

    def _place_bands(self) -> None:
        for b in self._bands:
            self.removeItem(b)
        self._bands = []
        if not self._ready:
            return
        for f0, f1 in self._band_defs:
            if self._log_x:
                f0 = max(f0, 1e-3)
                if f1 <= f0:
                    continue
            r = pg.LinearRegionItem(values=(self._xv(f0), self._xv(f1)), movable=False,
                                    brush=pg.mkBrush(color("muted", 0.12)), pen=pg.mkPen(None))
            r._mm_f0, r._mm_f1 = f0, f1
            r.setZValue(-10)
            self.addItem(r, ignoreBounds=True)
            self._bands.append(r)

    def set_band_overlay(self, bands: Iterable | None) -> None:
        """Shade frequency bands with alternating tints and label them in a row at the top:
        ``[{"f0": Hz, "f1": Hz, "label": "1X 0.45 mm/s", "short": "0.45", "prio": 0.45}]`` (``short`` is used when
        the label does not fit; labels with a higher ``prio`` are placed first).  None or [] removes them."""
        out = []
        for b in bands or []:
            if not isinstance(b, dict):
                continue
            try:
                f0, f1 = float(b.get("f0")), float(b.get("f1"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(f0) and math.isfinite(f1) and f1 > f0 and f1 > 0:
                prio = b.get("prio")
                out.append({"f0": max(0.0, f0), "f1": f1, "label": str(b.get("label") or ""),
                            "short": str(b.get("short") or ""), "prio": float(prio) if is_num(prio) else 0.0})
        self._overlay_defs = out
        self._place_overlay_bands()

    def _place_overlay_bands(self) -> None:
        for it in list(self._overlay_items) + list(self._overlay_labels):
            self.removeItem(it)
        self._overlay_items, self._overlay_labels = [], []
        if not self._ready:
            return
        for i, b in enumerate(self._overlay_defs):
            f0, f1 = b["f0"], b["f1"]
            if self._log_x:
                f0 = max(f0, 1e-3)
                if f1 <= f0:
                    continue
            x0, x1 = self._xv(f0), self._xv(f1)
            r = pg.LinearRegionItem(values=(x0, x1), movable=False,
                                    brush=pg.mkBrush(color("accent", 0.11 if i % 2 == 0 else 0.04)),
                                    pen=make_pen("muted", 1.0, alpha=0.45))
            r.setZValue(-9)
            self.addItem(r, ignoreBounds=True)
            self._overlay_items.append(r)
            text = (b["label"] or b["short"]).replace("{", "(").replace("}", ")")
            if not text:
                continue
            ln = pg.InfiniteLine(pos=(x0 + x1) / 2.0, angle=90, movable=False, pen=pg.mkPen(None), label=text,
                                 labelOpts={"position": 0.98, "anchors": [(0.5, 0.0), (0.5, 0.0)],
                                            "color": color("text"), "fill": pg.mkBrush(color("panel", 0.9)),
                                            "border": make_pen("muted", 1.0, alpha=0.6), "movable": False})
            ln.label.setFont(theme.font(7.5))
            ln.setZValue(6)
            ln._mm_x0, ln._mm_x1 = x0, x1
            ln._mm_prio = b["prio"]
            ln._mm_text = text
            ln._mm_short = b["short"].replace("{", "(").replace("}", ")") if b["short"] else ""
            self.addItem(ln, ignoreBounds=True)
            self._overlay_labels.append(ln)
        self._layout_marker_labels()

    # -- cursors --------------------------------------------------------------------
    def set_cursor_mode(self, mode: str) -> None:
        """``single`` | ``harmonic`` | ``sideband`` | ``delta``; cursor A stays, B only belongs to delta."""
        mode = mode if mode in CURSOR_MODES else "harmonic"
        if mode == self.cursor_mode:
            return
        self.cursor_mode = mode
        if mode != "delta":
            self.cursor_b_hz = None
        self._draw_cursors()
        self.cursorsChanged.emit()

    def set_spacing(self, hz: float | None) -> None:
        """Sideband spacing (Hz); None or <= 0 clears it (the next click after the carrier picks it)."""
        s = float(hz) if is_num(hz) and float(hz) > 0 else None
        if s == self.sb_spacing:
            return
        self.sb_spacing = s
        self._draw_cursors()
        self.cursorsChanged.emit()

    def set_cursor(self, f_hz: float | None, harmonics: int | None = None) -> None:
        """Place cursor A (the single cursor, the harmonic fundamental, the sideband carrier) without signals."""
        self.cursor_hz = float(f_hz) if is_num(f_hz) and float(f_hz) > 0 else None
        if harmonics is not None:
            self.harm_count = max(1, int(harmonics))
        self._draw_cursors()

    def _on_bin(self, f_hz: Any) -> float | None:
        """A frequency moved onto the nearest bin centre (a cursor reads one bin: its frequency is that bin's)."""
        if not is_num(f_hz) or float(f_hz) <= 0:
            return None
        if self._freqs.size:
            return float(self._freqs[self._bin_at(float(f_hz))]) or None
        return float(f_hz)

    def set_cursor_b(self, f_hz: float | None) -> None:
        """Place cursor B (delta mode, on the nearest bin) and notify."""
        self.cursor_b_hz = self._on_bin(f_hz)
        self._draw_cursors()
        self.cursorsChanged.emit()

    def clear_cursors(self) -> None:
        """Remove cursors A and B (the sideband spacing is kept)."""
        had = self.cursor_hz is not None or self.cursor_b_hz is not None
        self.cursor_b_hz = None
        self.set_cursor(None)
        if had:
            self.cursorInfo.emit(None)
            self.cursorsChanged.emit()

    def _cursor_line(self, f: float, tok: str, width: float, text: str, fill: str | None, ink: str, z: float,
                     dash: Any = None, alpha: float | None = None, border: str | None = None) -> pg.InfiniteLine:
        opts = {"position": 0.03, "anchors": [(0.5, 1.0), (0.5, 1.0)], "color": token_color(ink), "movable": False}
        if fill:
            opts["fill"] = pg.mkBrush(token_color(fill, 0.92 if fill == "panel" else None))
        if border:
            opts["border"] = make_pen(border, 1.0)
        kw = {"label": text.replace("{", "(").replace("}", ")"), "labelOpts": opts} if text else {}
        ln = pg.InfiniteLine(pos=self._xv(f), angle=90, movable=False, pen=make_pen(tok, width, dash, alpha), **kw)
        if text:
            ln.label.setFont(theme.font(7.5))
        ln.setZValue(z)
        ln._mm_f = f
        self.addItem(ln, ignoreBounds=True)
        self._cursor_items.append(ln)
        return ln

    def _draw_cursors(self) -> None:
        for it in list(self._cursor_items):
            self.removeItem(it)
        self._cursor_items = []
        self._cursor, self._cursor_harm = None, []
        if not self._ready or self.cursor_hz is None:
            return
        a = float(self.cursor_hz)
        mode = self.cursor_mode
        fmax = float(self._freqs[-1]) if self._freqs.size else a * max(self.harm_count, 2)
        pre = "A " if mode == "delta" else ""
        self._cursor = self._cursor_line(a, "accent", 1.5, pre + fmt_freq_short(a) + " Hz", "accent", "accentInk", 20)
        if mode == "harmonic":
            for hk in range(2, self.harm_count + 1):
                if a * hk > fmax:
                    break
                self._cursor_harm.append(self._cursor_line(a * hk, "accent", 1.0, f"×{hk}", None, "muted", 19,
                                                           [2, 3], 0.55))
        elif mode == "sideband" and is_num(self.sb_spacing) and self.sb_spacing > 0:
            s = float(self.sb_spacing)
            gap_px = abs(self._xv(a + s) - self._xv(a)) * self._px_per_view() if not self._log_x else 99.0
            for k in range(1, self.sb_count + 1):
                for sgn in (-1, 1):
                    f = a + sgn * k * s
                    if f <= 0 or f > fmax:
                        continue
                    txt = (f"+{k}" if sgn > 0 else f"−{k}") if gap_px >= 20 else ""
                    self._cursor_harm.append(self._cursor_line(f, "accent", 1.0, txt, None, "muted", 19, [5, 3],
                                                               0.65))
        elif mode == "delta" and self.cursor_b_hz is not None:
            b = float(self.cursor_b_hz)
            lo, hi = sorted((a, b))
            if self._log_x:
                lo = max(lo, 1e-3)
            if hi > lo:
                reg = pg.LinearRegionItem(values=(self._xv(lo), self._xv(hi)), movable=False,
                                          brush=pg.mkBrush(color("accent", 0.07)), pen=pg.mkPen(None))
                reg.setZValue(-5)
                self.addItem(reg, ignoreBounds=True)
                self._cursor_items.append(reg)
            self._cursor_line(b, "series4", 1.5, "B " + fmt_freq_short(b) + " Hz", "panel", "text", 20,
                              border="series4")

    def _set_a(self, f: float | None) -> None:
        self.set_cursor(self._on_bin(f))
        self.cursorInfo.emit(self._info_at(self._bin_at(self.cursor_hz), True)
                             if self.cursor_hz is not None and self._freqs.size else None)
        self.cursorsChanged.emit()

    def click_at(self, f_hz: float, shift: bool = False, near_a: bool = False, near_b: bool = False) -> None:
        """A click at ``f_hz`` (already snapped) by the cursor mode's rules (see the class doc)."""
        if not is_num(f_hz) or not self._freqs.size:
            return
        f = float(f_hz)
        mode = self.cursor_mode
        if near_a:                                    # a click on cursor A removes the cursors
            self.cursor_b_hz = None
            self._set_a(None)
            return
        if near_b and mode == "delta":
            self.set_cursor_b(None)
            return
        if mode == "delta":
            if self.cursor_hz is None or shift:
                self._set_a(f)
            else:
                self.set_cursor_b(f)
            return
        if mode == "sideband" and self.cursor_hz is not None and (shift or not self.sb_spacing):
            s = abs(f - float(self.cursor_hz))
            if s > 0:
                self.sb_spacing = s
                self._draw_cursors()
                self.spacingPicked.emit(s)
                self.cursorsChanged.emit()
                return
        self._set_a(f)

    def pin(self, f_hz: float | None) -> None:
        """Pin cursor A at a frequency (Hz; on the nearest bin) and emit its read-out (None removes the cursors)."""
        if not is_num(f_hz) or not self._freqs.size:
            self.cursor_b_hz = None
            self.set_cursor(None)
            self.cursorInfo.emit(None)
            self.cursorsChanged.emit()
            return
        self._set_a(float(f_hz))

    def unpin(self) -> None:
        self.pin(None)

    def refresh_pinned(self) -> None:
        """Re-emit the pinned read-out (after the data or the units changed)."""
        if self.cursor_hz is not None and self._freqs.size:
            self.cursorInfo.emit(self._info_at(self._bin_at(self.cursor_hz), True))
        self.cursorsChanged.emit()

    def cursor_state(self) -> dict:
        """``{mode, a, b, spacing}`` (Hz or None)."""
        return {"mode": self.cursor_mode, "a": self.cursor_hz, "b": self.cursor_b_hz, "spacing": self.sb_spacing}

    # -- peak labels ------------------------------------------------------------
    def peak_freq_text(self, f: float) -> str:
        """Frequency of a peak label in the axis unit: ``88.4 Hz``, ``5,304 CPM``, ``3.58X``."""
        if is_orders(self.freq_mode) and self.speed_hz:
            return f"{f / self.speed_hz:.2f}X"
        if self.freq_mode == "CPM":
            return f"{round(f * 60):,} CPM"
        return f"{f:.1f} Hz" if f < 1000 else f"{f:,.0f} Hz"

    def _peak_text(self, f: float) -> str:          # the frequency alone (kept for callers of the old API)
        return self.peak_freq_text(f)

    def _peak_item(self, text: str) -> pg.TextItem:
        """Two-line centred label: frequency, then the amplitude in bold."""
        t = pg.TextItem(anchor=(0.5, 1.0), color=color("text2"))
        t.setFont(theme.font(7.5))
        first, _, second = text.partition("\n")
        if second:
            t.setHtml(f'<div align="center">{esc(first)}<br/><b>{esc(second)}</b></div>')
        else:
            t.setText(first)
        ti = t.textItem
        ti.setTextWidth(-1)
        ti.setTextWidth(ti.boundingRect().width())
        opt = ti.document().defaultTextOption()
        opt.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        ti.document().setDefaultTextOption(opt)
        t.updateTextPos()
        return t

    def peak_label_texts(self) -> list[str]:
        """Plain texts of the peak labels shown now (tests, accessibility)."""
        out = []
        for t in self._peak_items:
            try:
                out.append(t.textItem.toPlainText())
            except RuntimeError:
                pass
        return out

    def _update_peak_labels(self) -> None:
        for t in self._peak_items:
            self.removeItem(t)
        self._peak_items = []
        n = self._freqs.size
        if self.peak_labels <= 0 or n < 8 or not self._ready:
            return
        vb = self.plotItem.getViewBox()
        (x0, x1), (y0, y1) = vb.viewRange()
        w, h = max(1.0, vb.width()), max(1.0, vb.height())
        df = self._df()
        f0, f1 = max(0.0, self._hz_at(x0)), self._hz_at(x1)
        if self._peak_list is not None:
            cands = sorted(((f, a) for f, a in self._peak_list if f0 <= f <= f1), key=lambda p: -p[1])
        else:
            vals = np.nan_to_num(self._vals, nan=0.0, posinf=0.0, neginf=0.0)
            amp = np.power(10.0, vals / 20.0) if self.db else np.maximum(vals, 0.0)
            try:
                found = dsp.find_peaks(self._freqs, amp, count=self.peak_labels * 3, fmin=max(f0, 2 * df), fmax=f1,
                                       min_rel_db=8.0)
            except Exception:
                found = []
            cands = [(f, None) for f, _a in found]
        placed: list[tuple[float, float, float, float]] = []      # (left, top, right, bottom) px
        for f, given in cands:
            if len(self._peak_items) >= self.peak_labels:
                break
            k = int(np.clip(round(f / df), 0, n - 1))
            lo, hi = max(0, k - 1), min(n, k + 2)
            seg = self._vals[lo:hi]
            if not np.isfinite(seg).any():
                continue
            v = float(np.nanmax(seg))
            yv = v if self.db else self._yv(v)
            if not math.isfinite(yv):
                continue
            text = self.peak_freq_text(f)
            if self.peak_amp:
                text += "\n" + self.value_text(given if given is not None else v)
            xv = self._xv(f)
            px = (xv - x0) / ((x1 - x0) or 1.0) * w
            py = (y1 - yv) / ((y1 - y0) or 1.0) * h
            t = self._peak_item(text)
            tw, th = _text_px(t)
            box = (px - tw / 2, py - th, px + tw / 2, py)
            if box[1] < 0 or box[0] < -2 or box[2] > w + 2 or any(_overlap(box, r) for r in placed)                     or any(_overlap(box, r) for r in self._label_rects):
                continue           # outside the plot, on another peak label or on a marker / band label
            t.setPos(xv, yv)
            t.setZValue(30)
            self.addItem(t, ignoreBounds=True)
            self._peak_items.append(t)
            placed.append(box)

    # -- read-outs ----------------------------------------------------------------
    def _nearest_marker(self, f: float) -> dict | None:
        best, bd = None, math.inf
        tol = max(f * 0.02, self._df() * 2)
        for m in self._marker_defs:
            d = abs(m["f"] - f)
            if d < bd and d <= tol:
                bd, best = d, m
        return {"label": best.get("label"), "f": best["f"]} if best else None

    def nearest_marker(self, f: float) -> dict | None:
        """The marker within 2 % (or 2 bins) of ``f``: ``{label, f}`` or None."""
        return self._nearest_marker(float(f)) if is_num(f) else None

    def _info_at(self, k: int, pinned: bool) -> dict | None:
        if k < 0 or not self._freqs.size:
            return None
        f = float(self.cursor_hz) if pinned and self.cursor_hz is not None else float(self._freqs[k])
        v = float(self._vals[k])
        sp = self.speed_hz if is_num(self.speed_hz) and self.speed_hz > 0 else None
        return {"f": f, "bin": k, "value": v if math.isfinite(v) else None, "unit": self._unit, "cpm": f * 60.0,
                "order": f / sp if sp else None, "marker": self._nearest_marker(f), "pinned": bool(pinned),
                "db": self.db}

    def value_text(self, v: Any) -> str:
        if not is_num(v):
            return DASH
        if self.db:
            return f"{float(v):.1f} {self._unit}".strip()
        return f"{units.fmt_sig(v, 3)} {self._unit}".strip()

    def freq_text(self, f: float) -> str:
        """``123.4 Hz · 7,404 CPM · 4.99X``."""
        parts = [f"{f:.{2 if f < 10 else 1 if f < 1000 else 0}f} Hz", f"{round(f * 60):,} CPM"]
        if is_num(self.speed_hz) and self.speed_hz > 0:
            parts.append(f"{f / self.speed_hz:.2f}X")
        return " · ".join(parts)

    def _hover_text(self, info: dict) -> str:
        s = f"{self.freq_text(info['f'])}   {self.value_text(info['value'])}"
        if info.get("marker"):
            s += f"   ≈ {info['marker']['label']}"
        if self.cursor_hz and abs(info["f"] - self.cursor_hz) > 1e-9:
            if self.cursor_mode == "delta":
                s += f"   Δ {info['f'] - self.cursor_hz:+.2f} Hz from A"
            else:
                s += f"   {info['f'] / self.cursor_hz:.2f}× pinned"
        return s

    def _clear_hover(self) -> None:
        self._hover_line.hide()
        self._readout.setText("")
        if self._hovering:
            self._hovering = False
            self.cursorInfo.emit(self._info_at(self._bin_at(self.cursor_hz), True)
                                 if self.cursor_hz is not None and self._freqs.size else None)

    def _on_mouse_moved(self, pos) -> None:
        if not self._ready:
            return
        vb = self.plotItem.getViewBox()
        if not self._freqs.size or not vb.sceneBoundingRect().contains(pos):
            self._clear_hover()
            return
        x = vb.mapSceneToView(pos).x()
        k = self._snap(self._bin_at(self._hz_at(x)))
        info = self._info_at(k, False)
        if info is None:
            self._clear_hover()
            return
        self._hovering = True
        self._hover_line.setValue(self._xv(info["f"]))
        self._hover_line.show()
        self._readout.setText(self._hover_text(info))
        self._place_readout()
        self.cursorMoved.emit(info["f"] * self._xk(), info["value"] if info["value"] is not None else math.nan)
        self.cursorInfo.emit(info)

    def leaveEvent(self, ev) -> None:
        super().leaveEvent(ev)
        if self._ready:
            self._clear_hover()

    def _on_mouse_clicked(self, ev) -> None:
        if not self._ready:
            return
        if ev.double():
            self.clear_cursors()
            self.reset_view()
            return
        if ev.button() != Qt.MouseButton.LeftButton or not self._freqs.size:
            return
        vb = self.plotItem.getViewBox()
        pos = ev.scenePos()
        if not vb.sceneBoundingRect().contains(pos):
            return
        x = vb.mapSceneToView(pos).x()

        def near(f: float | None) -> bool:
            return f is not None and abs((x - self._xv(f)) * self._px_per_view()) < 7

        try:
            shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        except (AttributeError, TypeError):
            shift = False
        k = self._snap(self._bin_at(self._hz_at(x)))
        if k < 0:
            return
        self.click_at(float(self._freqs[k]), shift=shift, near_a=near(self.cursor_hz) and not shift,
                      near_b=near(self.cursor_b_hz) and not shift)


def fmt_freq_short(f: float) -> str:
    return f"{f:.2f}" if f < 100 else f"{f:.1f}"


def fmt_hz_exact(f: Any) -> str:
    """Read-out frequency: ``24.61 Hz``, ``1,234.5 Hz`` (bin centres; the resolution is shown next to tables)."""
    if not is_num(f):
        return DASH
    f = float(f)
    return f"{f:.2f} Hz" if abs(f) < 1000 else f"{f:,.1f} Hz"


def fmt_amp(v: Any, digits: int = 4) -> str:
    """Read-out amplitude with ``digits`` significant digits (spectra are quantised to 0.01 dB = 0.1 %)."""
    return units.fmt_sig(v, digits) if is_num(v) else DASH


def fmt_order(f: Any, speed: Any, dec: int = 3) -> str:
    return f"{float(f) / float(speed):.{dec}f}X" if is_num(f) and is_num(speed) and float(speed) > 0 else DASH


# ============================================================ cursor read-outs ===
def _grid(freqs) -> tuple[np.ndarray, float]:
    f = np.asarray(freqs, dtype=float)
    return f, (float(f[1] - f[0]) if f.size > 1 else 1.0)


def peak_in_window(freqs, vals, f_hz: float, tol_bins: int = 0) -> tuple[float, float, int] | None:
    """Largest finite value within +-``tol_bins`` bins of ``f_hz`` -> ``(bin frequency, value, bin)``; None if
    ``f_hz`` is outside the spectrum or every value there is missing."""
    f, df = _grid(freqs)
    v = np.asarray(vals, dtype=float)
    n = min(f.size, v.size)
    if n < 1 or not is_num(f_hz) or f_hz < -0.5 * df or f_hz > float(f[n - 1]) + 0.5 * df:
        return None
    k = int(np.clip(round(float(f_hz) / df), 0, n - 1))
    lo, hi = max(0, k - max(0, int(tol_bins))), min(n, k + max(0, int(tol_bins)) + 1)
    seg = v[lo:hi]
    fin = np.isfinite(seg)
    if not fin.any():
        return None
    j = lo + int(np.argmax(np.where(fin, seg, -np.inf)))
    return float(f[j]), float(v[j]), j


def cursor_row(freqs, vals, f_hz: float, speed: float | None = None) -> dict | None:
    """Single cursor: ``{f, amp, bin, cpm, order}`` at the cursor's bin."""
    p = peak_in_window(freqs, vals, f_hz, 0)
    if p is None:
        return None
    f, a, k = p
    sp = float(speed) if is_num(speed) and float(speed) > 0 else None
    return {"f": f, "amp": a, "bin": k, "cpm": f * 60.0, "order": f / sp if sp else None}


def _db(a: Any, ref: Any) -> float | None:
    return 20.0 * math.log10(float(a) / float(ref)) if is_num(a) and is_num(ref) and a > 0 and ref > 0 else None


def harmonic_table(freqs, vals, f0: float, count: int = 10, speed: float | None = None) -> list[dict]:
    """1x..``count``x of the cursor frequency ``f0``: ``{n, target, f, amp, pct, db, order}``.

    1x is the value at the cursor's bin; the n-th harmonic is the largest bin within +-(1 + ceil(n/2)) bins of
    n x f0 (a bin-centred cursor is up to half a bin off, so the n-th harmonic up to n/2 bins), never wider than
    40 % of f0.  ``pct`` and ``db`` are relative to 1x."""
    f, df = _grid(freqs)
    if not is_num(f0) or f0 <= 0 or f.size < 2:
        return []
    fmax = float(f[-1])
    rows: list[dict] = []
    base = None
    cap = max(1, int(math.floor(0.4 * float(f0) / df)))
    sp = float(speed) if is_num(speed) and float(speed) > 0 else None
    for n in range(1, max(1, int(count)) + 1):
        target = n * float(f0)
        if target > fmax + 0.5 * df:
            break
        tol = 0 if n == 1 else min(1 + int(math.ceil(n / 2.0)), cap)
        p = peak_in_window(f, vals, target, tol)
        if p is None:
            continue
        fr, a, _k = p
        if n == 1:
            base = a
        rows.append({"n": n, "target": target, "f": fr, "amp": a,
                     "pct": 100.0 * a / base if is_num(base) and base > 0 else None, "db": _db(a, base),
                     "order": fr / sp if sp else None})
    return rows


def sideband_table(freqs, vals, fc: float, spacing: float | None, count: int = 5, speed: float | None = None
                   ) -> list[dict]:
    """Carrier ``fc`` and its sidebands ``fc +- k x spacing`` (k = 1..count): ``{k, target, f, amp, db, pct,
    order}`` ordered -count..+count (k = 0 is the carrier).  A sideband is the largest bin within +-(1 + |k|) bins
    (a clicked spacing is up to one bin off), never wider than 40 % of the spacing; ``db`` / ``pct`` re carrier."""
    f, df = _grid(freqs)
    if not is_num(fc) or fc <= 0 or f.size < 2:
        return []
    fmax = float(f[-1])
    sp = float(speed) if is_num(speed) and float(speed) > 0 else None
    car = peak_in_window(f, vals, fc, 0)
    base = car[1] if car else None
    s = float(spacing) if is_num(spacing) and float(spacing) > 0 else None
    ks = range(-count, count + 1) if s else range(0, 1)
    cap = max(1, int(math.floor(0.4 * s / df))) if s else 1
    rows: list[dict] = []
    for k in ks:
        target = float(fc) + (k * s if s else 0.0)
        if target <= 0 or target > fmax + 0.5 * df:
            continue
        p = car if k == 0 else peak_in_window(f, vals, target, min(1 + abs(k), cap))
        if p is None:
            continue
        fr, a, _j = p
        rows.append({"k": k, "target": target, "f": fr, "amp": a, "db": None if k == 0 else _db(a, base),
                     "pct": 100.0 * a / base if is_num(base) and base > 0 else None,
                     "order": fr / sp if sp else None})
    return rows


def delta_table(freqs, vals, fa: float | None, fb: float | None, speed: float | None = None) -> dict | None:
    """Cursors A and B: ``{a: row, b: row, df, dcpm, dorders, ratio, db}`` (B - A; ratio = amp B / amp A)."""
    a = cursor_row(freqs, vals, fa, speed) if is_num(fa) else None
    b = cursor_row(freqs, vals, fb, speed) if is_num(fb) else None
    if a is None:
        return None
    out = {"a": a, "b": b, "df": None, "dcpm": None, "dorders": None, "ratio": None, "db": None}
    if b is not None:
        d = b["f"] - a["f"]
        sp = float(speed) if is_num(speed) and float(speed) > 0 else None
        out.update(df=d, dcpm=d * 60.0, dorders=d / sp if sp else None,
                   ratio=b["amp"] / a["amp"] if is_num(a["amp"]) and a["amp"] > 0 else None,
                   db=_db(b["amp"], a["amp"]))
    return out


# ================================================================ read-out table ===
class ReadoutTable(QtWidgets.QTableWidget):
    """Compact read-only table sized to its rows (cursor read-outs, peak and band tables): ``set_table(headers,
    rows)``; numbers right-aligned; :meth:`tsv` for the clipboard."""

    rowClicked = Signal(int)

    def __init__(self, parent=None, max_visible_rows: int = 12, tip: str = "", stretch_last: bool = True) -> None:
        super().__init__(0, 0, parent)
        self.max_visible_rows = max_visible_rows
        self._last_key: Any = None
        self.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.verticalHeader().hide()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.horizontalHeader().setStretchLastSection(stretch_last)
        self.horizontalHeader().setMinimumSectionSize(28)
        if tip:
            self.setToolTip(tip)
        self.cellClicked.connect(self._on_cell_clicked)

    def _on_cell_clicked(self, row: int, _col: int) -> None:
        self.rowClicked.emit(row)

    def set_table(self, headers: Sequence[str], rows: Sequence[Sequence[Any]], left_cols: Iterable[int] = (0,),
                  bold_rows: Iterable[int] = (), tips: Sequence[str] | None = None,
                  stretch: Sequence[int] | None = None, wrap_cols: Iterable[int] = ()) -> None:
        headers = list(headers)
        key = (tuple(headers), tuple(tuple(str(x) for x in r) for r in rows), tuple(left_cols), tuple(bold_rows),
               tuple(tips or ()), tuple(stretch) if stretch is not None else None, tuple(wrap_cols))
        if key == self._last_key and self.rowCount() == len(rows):
            return                                   # unchanged (LIVE-rate redraws): keep the items
        self._last_key = key
        left = set(left_cols)
        bold = set(bold_rows)
        wrap = set(wrap_cols)
        self.setColumnCount(len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.setRowCount(len(rows))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        leftv = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for r, row in enumerate(rows):
            for c in range(len(headers)):
                v = row[c] if c < len(row) else ""
                it = QtWidgets.QTableWidgetItem(DASH if v is None else str(v))
                it.setTextAlignment(leftv if c in left else right)
                if r in bold:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                if tips and r < len(tips) and tips[r]:
                    it.setToolTip(tips[r])
                elif c in wrap:
                    it.setToolTip(str(v))
                self.setItem(r, c, it)
        hh = self.horizontalHeader()
        for c in range(len(headers)):
            mode = (QtWidgets.QHeaderView.ResizeMode.Stretch if (stretch is None or c in stretch)
                    else QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(c, mode)
        self.setWordWrap(bool(wrap))
        self.resizeRowsToContents()
        self._fit()

    def _fit(self) -> None:
        n = min(self.rowCount(), self.max_visible_rows)
        h = self.horizontalHeader().height() + sum(self.rowHeight(i) for i in range(n)) + 4
        self.setFixedHeight(max(h, self.horizontalHeader().height() + 6))

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self.wordWrap() and self.rowCount() and ev.size().width() != ev.oldSize().width():
            self.resizeRowsToContents()             # wrapped cells: the row heights follow the column widths
            self._fit()

    def clear_table(self) -> None:
        self._last_key = None
        self.setRowCount(0)
        self._fit()

    def tsv(self) -> str:
        """The table as tab-separated text (header line first)."""
        cols = self.columnCount()
        lines = ["\t".join(self.horizontalHeaderItem(c).text() if self.horizontalHeaderItem(c) else ""
                           for c in range(cols))]
        for r in range(self.rowCount()):
            lines.append("\t".join(self.item(r, c).text() if self.item(r, c) else "" for c in range(cols)))
        return "\n".join(lines)

    def cell_text(self, row: int, col: int) -> str:
        it = self.item(row, col)
        return it.text() if it is not None else ""


# ===================================================================== legends ===
def swatch_pixmap(token: str, size: int = 12) -> QtGui.QPixmap:
    """A small rounded square in a theme colour (legend keys)."""
    pm = QtGui.QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(token_color(token))
    p.drawRoundedRect(QtCore.QRectF(2, 2, size * 2 - 4, size * 2 - 4), 4, 4)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm


class LegendRow(QtWidgets.QWidget):
    """A legend outside the chart (it never covers data): colour key + name per series, in text colours."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._lay = FlowLayout(self, 14)
        self._items: list[tuple[str, str]] = []
        sp = self.sizePolicy()
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)
        THEME.changed.connect(self._on_theme)

    def set_items(self, items: Sequence[tuple[str, str]]) -> None:
        items = [(str(t), str(x)) for t, x in items]
        if items and items == self._items:
            return
        self._items = items
        self._render()

    def _on_theme(self, *_a) -> None:
        try:
            self._render()
        except RuntimeError:
            pass

    def _render(self) -> None:
        clear_layout(self._lay)
        for tok, text in self._items:
            w = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(5)
            key = QtWidgets.QLabel()
            key.setPixmap(swatch_pixmap(tok, 11))
            h.addWidget(key)
            h.addWidget(label(text, "small"))
            self._lay.addWidget(w)
        if not self._items:
            self.hide()
        elif self.parent() is not None:        # never show() a parentless widget (it would open as a window)
            self.show()
        self.updateGeometry()


# ================================================================ grouped bars ===
class GroupedBars(ThemedPlot):
    """Bars per category and series (``set_groups(categories, [(name, token, values)], fmt)``) with the value of
    every bar on its cap; labels that would collide alternate between two heights.  Pair it with a
    :class:`LegendRow` when there are two or more series."""

    _empty = None          # see WavePlot: resizeEvent runs inside the base constructor
    _last = None

    def apply_theme(self) -> None:
        if getattr(self, "plotItem", None) is None:     # closed: PlotWidget.close() drops the PlotItem
            return
        super().apply_theme()
        if self._last is not None:
            self._draw()

    def __init__(self, parent=None, y_label: str = "", min_height: int = 220, empty_text: str = "No data yet") -> None:
        super().__init__(parent, "", y_label, hover=False, min_height=min_height)
        self.plotItem.getViewBox().setMouseEnabled(x=False, y=False)
        self._items: list = []
        self._texts: list[pg.TextItem] = []
        self._last = None
        self._empty = _overlay_label(self, empty_text)
        self._empty.show()
        self._redraw_timer = QtCore.QTimer(self)
        self._redraw_timer.setSingleShot(True)
        self._redraw_timer.setInterval(60)
        self._redraw_timer.timeout.connect(self._on_resized)

    def set_empty_text(self, text: str) -> None:
        self._empty.setText(text)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self._empty is not None:
            self._empty.setGeometry(self.rect().adjusted(30, 10, -10, -30))
            if self._last is not None:
                self._redraw_timer.start()

    def _on_resized(self) -> None:
        try:
            if self._last is not None and self.plotItem is not None:
                self._draw()
        except RuntimeError:
            pass

    def sizeHint(self) -> QtCore.QSize:
        return plot_size_hint(self)

    def set_groups(self, categories: Sequence[str], series: Sequence[tuple[str, str, Sequence[Any]]],
                   value_fmt: Callable[[float], str] | None = None) -> None:
        self._last = (list(categories), [(str(n), str(t), list(v)) for n, t, v in series], value_fmt)
        self._draw()

    def values(self) -> list[list[float | None]]:
        """The plotted values per series (tests)."""
        return [[float(x) if is_num(x) else None for x in vals] for _n, _t, vals in (self._last or ([], [], None))[1]]

    def label_texts(self) -> list[str]:
        out = []
        for t in self._texts:
            try:
                out.append(t.textItem.toPlainText())
            except RuntimeError:
                pass
        return out

    def _draw(self) -> None:
        for it in self._items + self._texts:
            self.removeItem(it)
        self._items, self._texts = [], []
        cats, series, fmt = self._last
        m = max(1, len(series))
        slot = 0.8 / m
        fin = [float(v) for _n, _t, vals in series for v in vals if is_num(v)]
        top = max(fin) if fin else 1.0
        if not top > 0:
            top = 1.0
        vb = self.plotItem.getViewBox()
        known = vb.width() > 50                       # laid out: bar widths in pixels
        px_per_unit = max(1.0, vb.width()) / (len(cats) + 0.2) if cats else 1.0
        gap = 2.0 / px_per_unit if known else slot * 0.14            # 2 px between the bars of a group
        width = min(slot - gap, (46.0 if m == 1 else 30.0) / px_per_unit) if known else slot - gap
        font = theme.font(7.5 if m == 1 else 7.0)
        stagger = False
        if fmt is not None and m > 1:
            longest = max((len(fmt(v)) for v in fin), default=0)
            stagger = longest * 5.6 + 4 > (width + gap) * px_per_unit
        for si, (name, tok, vals) in enumerate(series):
            xs = np.arange(len(cats)) + (si - (m - 1) / 2.0) * (width + gap)
            hs = [float(v) if is_num(v) else 0.0 for v in vals] + [0.0] * (len(cats) - len(vals))
            item = pg.BarGraphItem(x=xs, height=np.asarray(hs[:len(cats)]), width=width,
                                   brush=pg.mkBrush(token_color(tok)), pen=pg.mkPen(None))
            item._mm_series_name = name
            self.addItem(item)
            self._items.append(item)
            if fmt is None:
                continue
            for x, v in zip(xs, vals):
                if not is_num(v):
                    continue
                lift = 1.0 + (1.15 if stagger and si % 2 == 1 else 0.0)
                t = pg.TextItem(fmt(float(v)), anchor=(0.5, lift), color=color("text2"))
                t.setFont(font)
                t.setPos(float(x), float(v))
                self.addItem(t)
                self._texts.append(t)
        self.plotItem.getAxis("bottom").setTicks([[(i, str(c)) for i, c in enumerate(cats)]])
        self.plotItem.setXRange(-0.6, max(0, len(cats) - 1) + 0.6, padding=0)
        self.plotItem.setYRange(0, top * (1.34 if stagger else 1.2), padding=0)
        self._empty.setVisible(not fin)
        if not fin:
            self._empty.setGeometry(self.rect().adjusted(30, 10, -10, -30))
            self._empty.raise_()


# =============================================================== setting field ===
class _NoWheelCombo(QtWidgets.QComboBox):
    """Ignores the mouse wheel unless focused: scrolling the page must not change a device setting."""

    def wheelEvent(self, e) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class _NoWheelSpin(QtWidgets.QSpinBox):
    def wheelEvent(self, e) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class _NoWheelDSpin(QtWidgets.QDoubleSpinBox):
    def wheelEvent(self, e) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class SettingField(QtWidgets.QWidget):
    """One device setting as a small labelled editor, generated from the device's schema like the Measurement
    setup panel, for settings that panel does not list (``m.iso``, ``m.axial``, ``mon.gap``, ``m.brg`` ...).

    A change is sent at once (``set key value``); a refused value toasts the device's error and the editor returns
    to the device's value.  Without a device (or when the firmware lacks the key) the editor is disabled."""

    applied = Signal(str)

    def __init__(self, ctx, key: str, text: str | None = None, vertical: bool = True, min_width: int = 0,
                 max_width: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.ctx, self.key, self._text, self._min_width, self._max_width = ctx, key, text, min_width, max_width
        self._sig: Any = object()
        self.editor: QtWidgets.QWidget | None = None
        self._pending = False
        lay = QtWidgets.QVBoxLayout(self) if vertical else QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3 if vertical else 6)
        self.label = label(text or key, "small")
        lay.addWidget(self.label)
        self._host = QtWidgets.QHBoxLayout()
        self._host.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self._host)
        st = ctx.store
        for sig in (st.deviceChanged, st.schema, st.connected, st.disconnected, st.stateChanged):
            sig.connect(self._rebuild)
        st.settings.connect(self._on_settings)
        self._rebuild()

    def _dev(self):
        d = self.ctx.device
        return d if d is not None and getattr(d, "is_connected", False) else None

    def descriptor(self) -> dict | None:
        d = self._dev()
        return d.descriptor(self.key) if d is not None else None

    def _rebuild(self, *_a) -> None:
        try:
            d = self.descriptor()
        except RuntimeError:
            return
        sig = None if d is None else (id(self._dev()), d.get("type"), tuple(d.get("options") or ()),
                                      tuple(d.get("values") or ()), d.get("min"), d.get("max"), d.get("unit"))
        if sig != self._sig:
            self._sig = sig
            if self.editor is not None:
                self.editor.hide()
                self.editor.setParent(None)
                self.editor.deleteLater()
            self.editor = self._make(d)
            if self._min_width:
                self.editor.setMinimumWidth(self._min_width)
            if self._max_width:
                self.editor.setMaximumWidth(self._max_width)
            self._host.addWidget(self.editor)
            tip = ((d.get("help") or "") + f"\n[{self.key}]").strip() if d else \
                f"Not available (no device, or this firmware has no {self.key})"
            self.setToolTip(tip)
            self.editor.setToolTip(tip)
            if d is not None and not self._text:
                self.label.setText(d.get("label") or self.key)
        self._refresh()

    def _make(self, d: dict | None) -> QtWidgets.QWidget:
        if d is None:
            w = _NoWheelCombo()
            w.addItem(DASH)
            w.setEnabled(False)
            return w
        t = d.get("type")
        if t == "bool":
            w = QtWidgets.QCheckBox()
            w.toggled.connect(lambda v: self._send(bool(v)))
        elif t in ("enum", "enum16"):
            w = _NoWheelCombo()
            opts = d.get("options") or []
            vals = d.get("values") if t == "enum16" else list(range(len(opts)))
            unit = (" " + d["unit"]) if d.get("unit") and t == "enum16" else ""
            for o, v in zip(opts, vals or []):
                w.addItem(f"{o}{unit}", v)
            w.activated.connect(lambda _i, cb=w: self._send(cb.currentData()))
        elif t == "float":
            w = _NoWheelDSpin()
            dec = int(d.get("dec", 2))
            w.setDecimals(dec)
            w.setRange(float(d.get("min", 0)), float(d.get("max", 1e9)))
            step = float(d.get("step") or 0)
            w.setSingleStep(step if step > 0 else 10 ** -dec)
            if d.get("unit"):
                w.setSuffix(" " + d["unit"])
            w.setKeyboardTracking(False)
            w.editingFinished.connect(lambda sp=w, n=dec: self._send(round(sp.value(), n)))
        elif t in ("u8", "u16"):
            w = _NoWheelSpin()
            w.setRange(int(d.get("min", 0)), int(d.get("max", 65535)))
            w.setSingleStep(max(1, int(d.get("step") or 1)))
            if d.get("unit"):
                w.setSuffix(" " + d["unit"])
            w.setKeyboardTracking(False)
            w.editingFinished.connect(lambda sp=w: self._send(int(sp.value())))
        else:
            w = QtWidgets.QLineEdit()
            w.setMaxLength(int(d.get("max", 15)) or 15)
            w.editingFinished.connect(lambda le=w: self._send(le.text()))
        w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        w.setEnabled(not d.get("readonly"))
        return w

    def _refresh(self) -> None:
        dev = self._dev()
        w = self.editor
        if w is None or dev is None or self._pending:
            return
        raw = dev.get_value(self.key)
        if raw is None:
            return
        w.blockSignals(True)
        try:
            if isinstance(w, QtWidgets.QCheckBox):
                w.setChecked(bool(raw))
            elif isinstance(w, QtWidgets.QComboBox):
                i = w.findData(raw)
                if i < 0:
                    try:
                        i = w.findData(int(float(raw)))
                    except (TypeError, ValueError):
                        i = -1
                if i >= 0:
                    w.setCurrentIndex(i)
            elif isinstance(w, QtWidgets.QDoubleSpinBox):
                w.setValue(float(raw))
            elif isinstance(w, QtWidgets.QSpinBox):
                w.setValue(int(float(raw)))
            elif isinstance(w, QtWidgets.QLineEdit):
                w.setText(str(raw))
        except (TypeError, ValueError):
            pass
        finally:
            w.blockSignals(False)

    def _on_settings(self, info: dict) -> None:
        ch = (info or {}).get("changed")
        if not ch or self.key in ch:
            self._refresh()

    def value(self) -> Any:
        d = self._dev()
        return d.get_value(self.key) if d is not None else None

    def _send(self, value: Any) -> None:
        dev = self._dev()
        if dev is None or dev.get_value(self.key) == value:
            return
        self._pending = True

        async def go():
            try:
                r = await dev.set(self.key, value)
            finally:
                self._pending = False
            if isinstance(r, dict) and r.get("ok") is False:
                self.ctx.toast(f"{self.key}: {r.get('err') or 'refused'}", "error")
                self._refresh()
                return
            self._refresh()
            self.applied.emit(self.key)
            if isinstance(r, dict) and r.get("reboot"):
                self.ctx.toast(f"{self.key} takes effect after a restart of the device", "warn")

        fut = self.ctx.run(go(), f"Could not set {self.key}")

        def _done(_f) -> None:            # a failed command (exception) must not leave the editor stuck
            self._pending = False
            try:
                self._refresh()
            except RuntimeError:
                pass
        fut.add_done_callback(_done)


# ===================================================================== speed ===
def speed_info(ctx, sensor: str = "adxl") -> dict:
    """The running speed the manual analysis uses, and where it comes from: ``{hz, rpm, src, conf, text}``.

    ``src``: ``bands`` (the device's six-band 1X), ``auto`` / ``manual`` (the speed of the last capture),
    ``live`` (LIVE rpm), ``setting`` (manual RPM setting) or ``""`` (no speed)."""
    d = device(ctx)
    out = {"hz": None, "rpm": None, "src": "", "conf": None, "text": "no running speed"}
    if d is None:
        return out
    feat = (getattr(d, "features", None) or {}).get(sensor)
    feat = feat if isinstance(feat, dict) else {}
    sp = feat.get("speed") if isinstance(feat.get("speed"), dict) else {}
    meta = feat.get("bands") if isinstance(feat.get("bands"), dict) else {}
    conf = sp.get("conf") if is_num(sp.get("conf")) else None
    lv = getattr(d, "live", None) or {}
    hz, src = None, ""
    if is_num(meta.get("f1")) and meta["f1"] > 0:
        hz, src = float(meta["f1"]), str(sp.get("src") or "bands")
    elif is_num(sp.get("hz")) and sp["hz"] > 0:
        hz, src = float(sp["hz"]), str(sp.get("src") or "auto")
    elif is_num(lv.get("rpm")) and lv["rpm"] > 0:
        hz, src = float(lv["rpm"]) / 60.0, "live"
        if conf is None and is_num(lv.get("speedConf")):
            conf = float(lv["speedConf"])
    else:
        manual = setting_index(ctx, "m.speed", 0) == 1
        rpm = setting_num(ctx, "m.rpm", None)
        if manual and is_num(rpm) and rpm > 0:
            hz, src = float(rpm) / 60.0, "setting"
    if conf is not None and conf > 1:
        conf = conf / 100.0
    out.update(hz=hz, rpm=hz * 60.0 if hz else None, src=src, conf=conf)
    if hz:
        how = {"auto": "auto estimate", "manual": "manual RPM (Speed mode: Manual)", "live": "live speed",
               "setting": "manual RPM setting", "bands": "device"}.get(src, src or "device")
        if src in ("auto", "live") and conf is not None:
            how += f", {round(conf * 100)} % confidence"
        out["text"] = f"1X = {hz:.2f} Hz ({round(hz * 60):,} RPM) · {how}"
    return out


# ===================================================================== bands ===
def bands_f1(bands: Sequence | None) -> float | None:
    """The 1X (Hz) a six-band set was computed with (from its edges in orders and Hz)."""
    for b in bands or []:
        lo_o, lo_hz = getattr(b, "lo_order", None), getattr(b, "lo_hz", None)
        if is_num(lo_o) and lo_o > 0 and is_num(lo_hz) and lo_hz > 0:
            return float(lo_hz) / float(lo_o)
    return None


def band_overlay(bands: Sequence | None, k: float = 1.0, unit: str = "mm/s") -> list[dict]:
    """:meth:`SpecPlot.set_band_overlay` items for six-band objects (values x ``k`` in ``unit``)."""
    out = []
    for b in bands or []:
        lo, hi = getattr(b, "lo_hz", None), getattr(b, "hi_hz", None)
        if not (is_num(lo) and is_num(hi) and hi > lo):
            continue
        v = getattr(b, "rms", None)
        val = units.fmt_sig(v * k, 3) if is_num(v) else DASH
        out.append({"f0": float(lo), "f1": float(hi), "label": f"{b.name} {val} {unit}", "short": f"{b.name} {val}",
                    "prio": float(v) if is_num(v) else -1.0})
    return out


# =================================================================== waveform ===
class WavePlot(TimePlot):
    """Time waveform with a symmetric amplitude axis, a series colour and an empty-state text."""

    # class defaults: pyqtgraph's GraphicsView constructor calls resizeEvent before __init__ finishes, and
    # PlotWidget.__getattr__ raises for instance attributes that do not exist yet
    _empty = None
    _ylim = 1.0
    _t = (0.0, 1.0)
    _has = False

    def apply_theme(self) -> None:
        if getattr(self, "plotItem", None) is None:     # closed: PlotWidget.close() drops the PlotItem
            return
        super().apply_theme()

    def __init__(self, parent=None, y_label: str = "", min_height: int = 180, series: int = 0,
                 empty_text: str = "No waveform yet") -> None:
        super().__init__(parent, y_label, min_height)
        self._series = series
        self._empty = _overlay_label(self, empty_text)
        self._ylim = 1.0
        self._t = (0.0, 1.0)
        self._has = False
        self._empty.show()

    def set_empty_text(self, text: str) -> None:
        self._empty.setText(text)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self._empty is not None:
            self._empty.setGeometry(self.rect().adjusted(40, 10, -10, -30))

    def sizeHint(self) -> QtCore.QSize:
        return plot_size_hint(self)

    def set_wave(self, samples, fs: float, unit: str = "", y_label: str | None = None, name: str = "") -> None:
        y = np.asarray(samples if samples is not None else [], dtype=float)
        if y.size == 0 or not is_num(fs) or fs <= 0:
            self.clear_wave()
            return
        t = np.arange(y.size) / float(fs)
        self.set_series(t, [y], [name])
        for c in self.curves:
            c._mm_series = self._series
            c.setPen(make_pen(theme.series(self._series), 1.2))
        self.set_unit(unit)
        if y_label is not None:
            self.set_labels(None, y_label)
        fin = y[np.isfinite(y)]
        m = float(np.max(np.abs(fin))) if fin.size else 0.0
        self._ylim = m * 1.1 if m > 0 else 1.0
        self._t = (float(t[0]), float(t[-1]) if t.size > 1 else float(t[0]) + 1.0)
        self._has = True
        self._empty.hide()
        self.reset_view()

    def clear_wave(self) -> None:
        self.set_series(None, [])
        self._has = False
        self._empty.setGeometry(self.rect().adjusted(40, 10, -10, -30))
        self._empty.show()
        self._readout.setText("")

    def reset_view(self) -> None:
        vb = self.plotItem.getViewBox()
        vb.disableAutoRange()
        vb.setYRange(-self._ylim, self._ylim, padding=0.02)
        vb.setXRange(self._t[0], self._t[1], padding=0)


# ======================================================================= bars ===
class BarChart(BarPlot):
    """:class:`~mmdesk.ui.plots.BarPlot` with an empty-state text and an optional fixed bottom (dB bars)."""

    _empty = None          # see WavePlot: resizeEvent runs inside the base constructor
    y_min = None

    def apply_theme(self) -> None:
        if getattr(self, "plotItem", None) is None:     # closed: PlotWidget.close() drops the PlotItem
            return
        super().apply_theme()

    def __init__(self, parent=None, y_label: str = "", min_height: int = 180, empty_text: str = "No data yet",
                 y_min: float | None = None) -> None:
        super().__init__(parent, y_label, min_height)
        self.y_min = y_min
        self._empty = _overlay_label(self, empty_text)
        self._empty.show()

    def set_empty_text(self, text: str) -> None:
        self._empty.setText(text)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self._empty is not None:
            self._empty.setGeometry(self.rect().adjusted(30, 10, -10, -30))

    def sizeHint(self) -> QtCore.QSize:
        return plot_size_hint(self)

    def show_bars(self, labels: Sequence[str], values: Sequence[Any], colors: Sequence | None = None,
                  value_fmt: Callable[[float], str] | None = None) -> None:
        vals = [float(v) if is_num(v) else None for v in values]
        if len(vals) < len(labels):
            vals += [None] * (len(labels) - len(vals))
        self.set_bars(list(labels), vals, colors, value_fmt)
        fin = [v for v in vals if v is not None]
        if self.y_min is not None:
            top = max(fin) if fin else self.y_min + 10
            self.plotItem.setYRange(self.y_min, max(top * 1.08, self.y_min + 10), padding=0)
        self._empty.setVisible(not fin)
        if not fin:
            self._empty.setGeometry(self.rect().adjusted(30, 10, -10, -30))
            self._empty.raise_()


# ================================================================== waterfall ===
class Waterfall(WaterfallPlot):
    """:class:`~mmdesk.ui.plots.WaterfallPlot` fed with :class:`~mmdesk.device.Spectrum` objects: dB re ``ref``,
    colour range = peak down to ``range_db`` (60 dB by default), Hz / CPM / orders axis, empty-state text."""

    _empty = None          # see WavePlot: resizeEvent runs inside the base constructor
    count = 0

    def apply_theme(self) -> None:
        if getattr(self, "plotItem", None) is None:     # closed: PlotWidget.close() drops the PlotItem
            return
        super().apply_theme()

    def __init__(self, parent=None, min_height: int = 220, empty_text: str = "History builds up with every capture"
                 ) -> None:
        super().__init__(parent, rows=120, min_height=min_height, cmap="heat")
        self._empty = _overlay_label(self, empty_text)
        self._empty.show()
        self.count = 0
        self.plotItem.setRange(xRange=(0, 1000), yRange=(0, 1), padding=0)   # not pyqtgraph's -0.5..0.5

    def set_empty_text(self, text: str) -> None:
        self._empty.setText(text)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self._empty is not None:
            self._empty.setGeometry(self.rect().adjusted(40, 10, -10, -30))

    def sizeHint(self) -> QtCore.QSize:
        return plot_size_hint(self)

    def show_spectra(self, specs: Sequence[Any], ref: float, fmax: float | None = None, fmin: float | None = None,
                     mode: str = "Hz", speed: float | None = None, range_db: float = 60.0) -> int:
        """Draw spectra (oldest first) that share the newest one's resolution; returns the number of rows."""
        specs = [s for s in (specs or []) if s is not None and getattr(s, "values", None) is not None
                 and len(s.values) >= 2 and is_num(getattr(s, "df", None)) and s.df > 0]
        if not specs:
            self.img.clear()
            self.count = 0
            self.plotItem.setRange(xRange=(fmin or 0, fmax or 1000), yRange=(0, 1), padding=0)
            self._empty.setGeometry(self.rect().adjusted(40, 10, -10, -30))
            self._empty.show()
            return 0
        df = float(specs[-1].df)
        rows = [s for s in specs if abs(float(s.df) - df) <= 1e-6 * df][-self.rows:]
        n = min(len(s.values) for s in rows)
        if fmax and fmax > 0:
            n = max(2, min(n, int(fmax / df) + 1))
        data = np.vstack([spectrum_to_db(np.asarray(s.values[:n], dtype=float), ref) for s in rows])
        body = data[:, 1:] if data.shape[1] > 1 else data
        mx = float(np.max(body)) if body.size else 0.0
        hi = math.ceil(mx / 5.0) * 5.0
        lo = hi - range_db
        times = [float(getattr(s, "received_at", 0.0) or 0.0) for s in rows]
        tax = None
        if len(rows) > 1 and all(b > a for a, b in zip(times, times[1:])):
            tax = [t - times[0] for t in times]
        self.set_rows(list(data), df, None, (lo, hi if hi > lo else lo + 10.0), tax)
        self.plotItem.setLabel("left", "Time (s)" if tax is not None else "Spectrum # (newest on top)",
                               **{"color": theme.hex_color("muted"), "font-size": "8pt"})
        k = 60.0 if mode == "CPM" else (1.0 / speed if is_orders(mode) and is_num(speed) and speed > 0 else 1.0)
        if k != 1.0:
            nrows = data.shape[0]
            if tax is not None:
                y0, hgt = tax[0], (tax[-1] - tax[0]) * nrows / (nrows - 1)
            else:
                y0, hgt = 0.0, float(nrows)
            self.img.setRect(QtCore.QRectF(0, y0, data.shape[1] * df * k, hgt))
            style = {"color": theme.hex_color("muted"), "font-size": "8pt"}
            self.plotItem.setLabel("bottom", "Frequency (CPM)" if mode == "CPM" else "Order (× running speed)",
                                   **style)
        else:
            style = {"color": theme.hex_color("muted"), "font-size": "8pt"}
            self.plotItem.setLabel("bottom", "Frequency (Hz)", **style)
        self.plotItem.autoRange()
        if fmin and fmin > 0:
            self.plotItem.setXRange(fmin * k, data.shape[1] * df * k, padding=0)
        self._empty.hide()
        self.count = len(rows)
        return self.count


# ======================================================================= audio ===
def write_wav(path: str, samples, fs: float, peak: float = 0.98, fade_s: float = 0.0, gain: float = 1.0,
              remove_dc: bool = False) -> None:
    """Mono 16-bit PCM WAV, normalised so the largest sample reaches ``peak`` x ``gain`` of full scale;
    optional DC removal and linear fade-in/out against clicks (playback)."""
    x = np.asarray(samples, dtype=float)
    x = np.where(np.isfinite(x), x, 0.0)
    if remove_dc and x.size:
        x = x - float(np.mean(x))
    m = float(np.max(np.abs(x))) if x.size else 0.0
    y = x * ((peak / m) if m > 0 else 1.0) * gain
    if fade_s > 0 and y.size > 4:
        nf = int(min(round(fs * fade_s), y.size // 2))
        if nf > 0:
            ramp = np.linspace(0.0, 1.0, nf, endpoint=False)
            y[:nf] *= ramp
            y[-nf:] *= ramp[::-1]
    pcm = np.clip(np.round(y * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(round(fs)))
        w.writeframes(pcm.tobytes())


def upsample_for_playback(samples, fs: float, min_fs: float = 8000.0) -> tuple[np.ndarray, float]:
    """Linear-interpolation upsampling by an integer factor for clips below ``min_fs`` (sound cards
    want at least 8 kHz)."""
    x = np.asarray(samples, dtype=float)
    if fs >= min_fs or x.size < 2:
        return x, fs
    r = int(math.ceil(min_fs / fs))
    t = np.arange(x.size * r) / r
    return np.interp(t, np.arange(x.size), x), fs * r


__all__ = [
    "G_MMS2", "G_UMS2", "P_REF", "SEV", "SEV_CSS", "SENSOR_NAMES", "NOT_CONNECTED", "CONNECT_FIRST", "device",
    "is_connected", "setting_raw", "setting_desc", "setting_options", "setting_num", "setting_index", "vel_low",
    "vel_high", "bearing", "freq_mode", "is_orders", "imperial", "display_factor", "vel_decimals", "acc_decimals",
    "fmt_freq_pref", "fmt_fixed", "esc", "convert_spectrum", "scaled", "speed_hz", "order_lines", "sev_level",
    "spectrum_to_db", "quietly", "device_action", "Coalescer", "FlowLayout", "flow", "field", "choices",
    "plot_size_hint", "clear_layout", "note", "DotChip", "SevStrip", "CheckMark", "HealthyBanner", "SafeConfidenceBar",
    "FindingMini", "RangeSparkline", "LinkToggle", "KvGrid", "swatch_icon", "token_color", "make_pen", "SpecPlot",
    "WavePlot", "BarChart", "Waterfall", "write_wav", "upsample_for_playback", "CURSOR_MODES", "fmt_freq_short",
    "fmt_hz_exact", "fmt_amp", "fmt_order", "peak_in_window", "cursor_row", "harmonic_table", "sideband_table",
    "delta_table", "ReadoutTable", "swatch_pixmap", "LegendRow", "GroupedBars", "SettingField", "speed_info",
    "bands_f1", "band_overlay",
]
