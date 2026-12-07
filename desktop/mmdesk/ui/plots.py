# SPDX-License-Identifier: MIT
"""pyqtgraph components in the app's theme.

* :class:`ThemedPlot`  - base: themed axes/grid, wheel zoom, drag pan, double-click = auto range,
  a hover read-out of the nearest point and PNG export.
* :class:`SpectrumPlot` - spectra with harmonic / defect markers, greyed bands, Hz / CPM / orders axis,
  click to pin a cursor (its harmonics are ticked), log or linear amplitude.
* :class:`TimePlot`     - one or more waveforms (fast, peak-preserving downsampling).
* :class:`WaterfallPlot`- spectrogram / waterfall image (dB colour map).
* :class:`BarPlot`      - labelled bars (octave bands, orders, axes).
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np
import pyqtgraph as pg

from ..qt import Qt, QtCore, QtGui, QtWidgets, Signal
from ..units import fmt_freq, fmt_sig
from . import theme
from .theme import THEME, color

# Antialiased curves cost ~10x more to paint (software raster): live plots with several streams saturate a core.
# Plot lines are drawn without it; the QPainter widgets (gauges, rings) set their own render hints.
pg.setConfigOptions(antialias=False, useNumba=False)


def qcolor(cname: str | QtGui.QColor) -> QtGui.QColor:
    """A theme token (``accent``, ``muted`` ...), ``seriesN`` (1-based, like the CSS ``--series-N``) or a QColor."""
    if isinstance(cname, QtGui.QColor):
        return QtGui.QColor(cname)
    s = str(cname)
    if s.startswith("series") and s[6:].isdigit():
        return theme.series(int(s[6:]) - 1)
    return color(s)


def _pen(cname: str | QtGui.QColor, width: float = 1.4, dash: bool = False, alpha: float | None = None) -> QtGui.QPen:
    c = qcolor(cname)
    if alpha is not None:
        c.setAlphaF(alpha)
    p = pg.mkPen(c, width=width)
    if dash:
        p.setStyle(Qt.PenStyle.DashLine)
    p.setCosmetic(True)
    return p


class ThemedPlot(pg.PlotWidget):
    """Base plot.  ``hover=True`` shows the nearest data point of the first curve in a corner label."""

    cursorMoved = Signal(float, float)

    def __init__(self, parent: QtWidgets.QWidget | None = None, x_label: str = "", y_label: str = "",
                 hover: bool = True, min_height: int = 180) -> None:
        super().__init__(parent)
        self.setMinimumHeight(min_height)
        self._x_label, self._y_label = x_label, y_label
        self._x_unit, self._y_unit = "", ""
        self.plotItem.setMenuEnabled(False)
        self.plotItem.hideButtons()
        self.plotItem.getViewBox().setMouseMode(pg.ViewBox.PanMode)
        self._readout = pg.TextItem("", anchor=(1, 0))
        self._readout.setZValue(100)
        self.plotItem.addItem(self._readout, ignoreBounds=True)
        self._hover = hover
        self._hover_fmt = None
        self.curves: list[pg.PlotDataItem] = []
        self.scene().sigMouseMoved.connect(self._on_mouse_moved)
        self.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        self.plotItem.getViewBox().sigRangeChanged.connect(lambda *_: self._place_readout())
        self.apply_theme()
        THEME.changed.connect(self._on_theme_changed)

    # -- styling -----------------------------------------------------------
    def _on_theme_changed(self, *_args) -> None:     # bound method: dropped by Qt when the plot is deleted
        if self.__dict__.get("plotItem") is None:      # closed: pyqtgraph dropped its PlotItem
            return
        try:
            self.apply_theme()
        except RuntimeError:                          # C++ side already gone
            pass

    def apply_theme(self) -> None:
        self.setBackground(color("panel"))
        axis_pen = _pen("axis", 1)
        text_pen = pg.mkPen(color("muted"))
        f = theme.font(8)
        for name in ("left", "bottom", "right", "top"):
            ax = self.plotItem.getAxis(name)
            ax.setPen(axis_pen)
            ax.setTextPen(text_pen)
            ax.setTickFont(f)
            ax.enableAutoSIPrefix(False)        # no "(x0.001)" rescaling: values in the labelled unit
        self.plotItem.showGrid(x=True, y=True, alpha=0.18)
        self._readout.setColor(color("text2"))
        self._readout.setFont(theme.font(8.5))
        self.set_labels(self._x_label, self._y_label)
        for i, c in enumerate(self.curves):
            idx = getattr(c, "_mm_series", i)
            if idx is not None and idx >= 0:
                c.setPen(_pen(theme.series(idx), getattr(c, "_mm_width", 1.4)))
                if getattr(c, "_mm_fill", False) and c.opts.get("fillLevel") is not None:
                    col = theme.series(idx)
                    col.setAlphaF(0.12)
                    c.setBrush(pg.mkBrush(col))

    def log_x(self) -> bool:
        return bool(self.plotItem.getAxis("bottom").logMode)

    def log_y(self) -> bool:
        return bool(self.plotItem.getAxis("left").logMode)

    def set_labels(self, x: str | None = None, y: str | None = None) -> None:
        if x is not None:
            self._x_label = x
        if y is not None:
            self._y_label = y
        style = {"color": theme.hex_color("muted"), "font-size": "8pt"}
        self.plotItem.setLabel("bottom", self._x_label, **style)
        self.plotItem.setLabel("left", self._y_label, **style)

    # -- curves ------------------------------------------------------------
    def add_curve(self, name: str = "", series: int = 0, width: float = 1.4, fill: bool = False,
                  step: bool = False) -> pg.PlotDataItem:
        c = pg.PlotDataItem(name=name, pen=_pen(theme.series(series), width), stepMode="center" if step else None)
        c._mm_series = series
        c._mm_width = width
        c._mm_fill = bool(fill)
        c.setClipToView(True)
        c.setDownsampling(auto=True, method="peak")
        if fill:
            col = theme.series(series)
            col.setAlphaF(0.12)
            c.setFillLevel(0)
            c.setBrush(pg.mkBrush(col))
        self.addItem(c)
        self.curves.append(c)
        return c

    def clear_curves(self) -> None:
        for c in self.curves:
            self.removeItem(c)
        self.curves.clear()

    def add_legend(self) -> pg.LegendItem:
        lg = self.plotItem.addLegend(offset=(8, 4), labelTextColor=color("text2"), labelTextSize="8pt")
        lg.setBrush(pg.mkBrush(color("panel", 0.75)))
        return lg

    def reset_view(self) -> None:
        self.plotItem.enableAutoRange()
        self.plotItem.autoRange()

    def export_png(self, path: str) -> bool:
        return self.grab().save(path)

    # -- hover read-out ------------------------------------------------------
    def set_hover_format(self, fn) -> None:
        """fn(x, y) -> text for the hover read-out."""
        self._hover_fmt = fn

    def _place_readout(self) -> None:
        (_x0, x1), (_y0, y1) = self.plotItem.getViewBox().viewRange()
        self._readout.setPos(x1, y1)       # view coordinates (log10 values on a log axis)

    def _nearest(self, x: float) -> tuple[float, float] | None:
        for c in self.curves:
            if not c.isVisible():
                continue
            xd, yd = c.getData()
            if xd is None or len(xd) == 0:
                continue
            i = int(np.clip(np.searchsorted(xd, x), 0, len(xd) - 1))
            if i > 0 and abs(xd[i - 1] - x) < abs(xd[i] - x):
                i -= 1
            return float(xd[i]), float(yd[i])
        return None

    def _on_mouse_moved(self, pos) -> None:
        if not self._hover:
            return
        vb = self.plotItem.getViewBox()
        if not self.plotItem.sceneBoundingRect().contains(pos):
            self._readout.setText("")
            return
        pt = vb.mapSceneToView(pos)
        near = self._nearest(pt.x())
        if near is None:
            self._readout.setText("")
            return
        nx, ny = near            # getData() returns the DISPLAYED values: log10 on a log axis
        if self.log_x():
            nx = 10.0 ** nx
        if self.log_y():
            ny = 10.0 ** ny
        self.cursorMoved.emit(nx, ny)
        txt = self._hover_fmt(nx, ny) if self._hover_fmt else f"x {fmt_sig(nx, 4)}   y {fmt_sig(ny, 4)}"
        self._readout.setText(txt)
        self._place_readout()

    def _on_mouse_clicked(self, ev) -> None:
        if ev.double():
            self.reset_view()


class SpectrumPlot(ThemedPlot):
    """Amplitude spectrum with markers.  Data in Hz; the axis can show Hz, CPM or orders of ``speed_hz``."""

    def __init__(self, parent=None, y_label: str = "", log_y: bool = False, min_height: int = 220,
                 fill: bool = True) -> None:
        super().__init__(parent, "Frequency (Hz)", y_label, hover=True, min_height=min_height)
        self.freq_mode = "Hz"
        self.speed_hz: float | None = None
        self._unit = ""
        self._freqs = np.zeros(0)
        self._vals = np.zeros(0)
        self.curve = self.add_curve("spectrum", 0, 1.3, fill=fill)
        self.ref_curve = pg.PlotDataItem(pen=_pen("muted", 1.0, alpha=0.8))
        self.ref_curve._mm_series = -1
        self.addItem(self.ref_curve)
        self._markers: list[pg.InfiniteLine] = []
        self._bands: list[pg.LinearRegionItem] = []
        self._cursor: pg.InfiniteLine | None = None
        self._cursor_harm: list[pg.InfiniteLine] = []
        self.cursor_hz: float | None = None
        self.set_log_y(log_y)
        self.set_hover_format(self._fmt_hover)

    def set_log_y(self, on: bool) -> None:
        self.plotItem.setLogMode(x=self.log_x(), y=bool(on))        # keep a log frequency axis as it is
        # a fill "to 0" is y = 1 on a log axis: drop it there, restore it on a linear axis
        c = self.curve
        if on or not getattr(c, "_mm_fill", False):
            c.setFillLevel(None)
            c.setBrush(None)
        else:
            col = theme.series(getattr(c, "_mm_series", 0))
            col.setAlphaF(0.12)
            c.setFillLevel(0)
            c.setBrush(pg.mkBrush(col))

    def set_freq_mode(self, mode: str, speed_hz: float | None = None) -> None:
        self.freq_mode = mode or "Hz"
        self.speed_hz = speed_hz
        lbl = {"Hz": "Frequency (Hz)", "CPM": "Frequency (CPM)"}.get(self.freq_mode, "Order (× running speed)")
        if self.freq_mode.lower().startswith("ord") and not (speed_hz and speed_hz > 0):
            lbl = "Frequency (Hz) - orders need a speed"
        self.set_labels(lbl, None)
        self._redraw()

    def _xk(self) -> float:
        m = self.freq_mode.lower()
        if m == "cpm":
            return 60.0
        if m.startswith("ord") and self.speed_hz and self.speed_hz > 0:
            return 1.0 / self.speed_hz
        return 1.0

    def set_spectrum(self, freqs, values, unit: str = "", y_label: str | None = None) -> None:
        f = np.asarray(freqs, dtype=float)
        v = np.asarray(values, dtype=float)
        if f.ndim == 0:  # df given
            f = np.arange(len(v)) * float(f)
        self._freqs, self._vals, self._unit = f, v, unit
        if y_label is not None:
            self.set_labels(None, y_label)
        self._redraw()

    def set_reference(self, freqs=None, values=None) -> None:
        if freqs is None:
            self.ref_curve.setData([], [])
        else:
            k = self._xk()
            v = np.asarray(values, dtype=float)
            self.ref_curve.setData(np.asarray(freqs, dtype=float) * k, self._safe(v))

    def _safe(self, v: np.ndarray) -> np.ndarray:
        if self.log_y():
            pos = v[v > 0]
            floor = float(pos.min()) if pos.size else 1e-9
            return np.maximum(v, floor)
        return v

    def _redraw(self) -> None:
        k = self._xk()
        self.curve.setData(self._freqs * k, self._safe(self._vals))
        for ln in self._markers:
            ln.setValue(ln._mm_f * k)
        for b in self._bands:
            b.setRegion((b._mm_f0 * k, b._mm_f1 * k))
        if self.cursor_hz is not None:
            self.set_cursor(self.cursor_hz)

    def set_markers(self, markers: Iterable[dict]) -> None:
        """markers: [{"f": Hz, "label": str, "color": token, "dash": bool}]"""
        for ln in self._markers:
            self.removeItem(ln)
        self._markers = []
        k = self._xk()
        for m in markers:
            f = m.get("f")
            if not f or not math.isfinite(f):
                continue
            ln = pg.InfiniteLine(pos=f * k, angle=90, movable=False,
                                 pen=_pen(m.get("color", "series2"), 1.0, dash=m.get("dash", True), alpha=0.85),
                                 label=m.get("label", ""),
                                 labelOpts={"position": 0.96, "color": qcolor(m.get("color", "series2")),
                                            "fill": pg.mkBrush(color("panel", 0.7)), "movable": False})
            ln._mm_f = f
            self.addItem(ln, ignoreBounds=True)
            self._markers.append(ln)

    def set_bands(self, bands: Iterable[tuple[float, float]]) -> None:
        """Grey out frequency ranges (e.g. below vib.lo where integration is meaningless)."""
        for b in self._bands:
            self.removeItem(b)
        self._bands = []
        k = self._xk()
        for f0, f1 in bands:
            if f1 <= f0:
                continue
            r = pg.LinearRegionItem(values=(f0 * k, f1 * k), movable=False, brush=pg.mkBrush(color("muted", 0.10)),
                                    pen=pg.mkPen(None))
            r._mm_f0, r._mm_f1 = f0, f1
            r.setZValue(-10)
            self.addItem(r, ignoreBounds=True)
            self._bands.append(r)

    def set_cursor(self, f_hz: float | None, harmonics: int = 10) -> None:
        for ln in [self._cursor] + self._cursor_harm:
            if ln is not None:
                self.removeItem(ln)
        self._cursor, self._cursor_harm = None, []
        self.cursor_hz = f_hz
        if f_hz is None or not f_hz > 0:
            return
        k = self._xk()
        self._cursor = pg.InfiniteLine(pos=f_hz * k, angle=90, movable=False, pen=_pen("accent", 1.4))
        self.addItem(self._cursor, ignoreBounds=True)
        fmax = float(self._freqs[-1]) if self._freqs.size else f_hz * harmonics
        for h in range(2, harmonics + 1):
            if f_hz * h > fmax:
                break
            ln = pg.InfiniteLine(pos=f_hz * h * k, angle=90, movable=False, pen=_pen("accent", 1.0, dash=True, alpha=0.45))
            self.addItem(ln, ignoreBounds=True)
            self._cursor_harm.append(ln)

    def _on_mouse_clicked(self, ev) -> None:
        if ev.double():
            self.set_cursor(None)
            self.reset_view()
            return
        if ev.button() != Qt.MouseButton.LeftButton or not self._freqs.size:
            return
        pos = ev.scenePos()
        if not self.plotItem.sceneBoundingRect().contains(pos):
            return
        x = self.plotItem.getViewBox().mapSceneToView(pos).x() / self._xk()
        # snap to the highest bin within +-3 bins
        df = float(self._freqs[1] - self._freqs[0]) if self._freqs.size > 1 else 1.0
        i = int(np.clip(round(x / df), 0, len(self._freqs) - 1))
        lo, hi = max(0, i - 3), min(len(self._vals), i + 4)
        j = lo + int(np.argmax(self._vals[lo:hi])) if hi > lo else i
        self.set_cursor(float(self._freqs[j]))

    def _fmt_hover(self, x: float, y: float) -> str:
        hz = x / self._xk()
        f = fmt_freq(hz, self.freq_mode, self.speed_hz)
        extra = ""
        if self.cursor_hz:
            extra = f"   cursor {fmt_freq(self.cursor_hz, self.freq_mode, self.speed_hz)}"
        return f"{f}   {fmt_sig(y, 3)} {self._unit}{extra}"


class TimePlot(ThemedPlot):
    """Waveform(s) against time (s)."""

    def __init__(self, parent=None, y_label: str = "", min_height: int = 180) -> None:
        super().__init__(parent, "Time (s)", y_label, hover=True, min_height=min_height)
        self._unit = ""
        self.set_hover_format(lambda x, y: f"t {x:.4f} s   {fmt_sig(y, 4)} {self._unit}")

    def set_unit(self, unit: str) -> None:
        self._unit = unit

    def set_series(self, t: np.ndarray | None, ys: Sequence[np.ndarray], names: Sequence[str] = ()) -> None:
        while len(self.curves) < len(ys):
            i = len(self.curves)
            self.add_curve(names[i] if i < len(names) else "", i, 1.2)
        while len(self.curves) > len(ys):
            self.removeItem(self.curves.pop())
        for i, y in enumerate(ys):
            y = np.asarray(y, dtype=float)
            x = np.arange(len(y)) if t is None else np.asarray(t, dtype=float)[:len(y)]
            self.curves[i].setData(x, y)


class WaterfallPlot(pg.PlotWidget):
    """Rows of spectra as an image: x = frequency, y = row (newest at the top), colour = dB."""

    def __init__(self, parent=None, rows: int = 120, min_height: int = 200, cmap: str = "heat") -> None:
        super().__init__(parent)
        self.setMinimumHeight(min_height)
        self.rows = rows
        self.cmap_name = cmap
        self.img = pg.ImageItem(axisOrder="row-major")
        self.addItem(self.img)
        self.plotItem.setMenuEnabled(False)
        self.plotItem.hideButtons()
        self.db_range: tuple[float, float] | None = None
        self._data: np.ndarray | None = None
        self._df = 1.0
        self.apply_theme()
        THEME.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, *_args) -> None:
        self.apply_theme()

    def apply_theme(self) -> None:
        self.setBackground(color("panel"))
        for name in ("left", "bottom"):
            ax = self.plotItem.getAxis(name)
            ax.setPen(_pen("axis", 1))
            ax.setTextPen(pg.mkPen(color("muted")))
            ax.setTickFont(theme.font(8))
        style = {"color": theme.hex_color("muted"), "font-size": "8pt"}
        self.plotItem.setLabel("bottom", "Frequency (Hz)", **style)
        self.plotItem.setLabel("left", "Spectrum # (newest on top)", **style)
        self.img.setColorMap(theme.colormap(self.cmap_name))

    def set_rows(self, spectra_db: Sequence[np.ndarray], df: float, fmax: float | None = None,
                 db_range: tuple[float, float] | None = None, time_axis: Sequence[float] | None = None) -> None:
        """spectra_db oldest first, equal length; db_range=(lo, hi) or auto (robust percentiles)."""
        if not spectra_db:
            self.img.clear()
            return
        n = min(len(s) for s in spectra_db)
        data = np.vstack([np.asarray(s[:n], dtype=float) for s in spectra_db])
        if fmax:
            n2 = max(2, min(n, int(fmax / df) + 1))
            data = data[:, :n2]
        lo, hi = db_range or self.db_range or (float(np.percentile(data, 5)), float(np.percentile(data, 99.5)))
        if hi - lo < 1:
            hi = lo + 1
        self.img.setImage(data, autoLevels=False, levels=(lo, hi))
        rows = data.shape[0]
        if time_axis is not None and len(time_axis) == rows and rows > 1:
            t0, t1 = float(time_axis[0]), float(time_axis[-1])
            self.img.setRect(QtCore.QRectF(0, t0, data.shape[1] * df, (t1 - t0) * rows / (rows - 1)))
            self.plotItem.setLabel("left", "Time (s)", color=theme.hex_color("muted"), **{"font-size": "8pt"})
        else:
            self.img.setRect(QtCore.QRectF(0, 0, data.shape[1] * df, rows))
        self._data, self._df = data, df
        self.plotItem.autoRange()

    def export_png(self, path: str) -> bool:
        return self.grab().save(path)


class BarPlot(ThemedPlot):
    """Categorical bars with tick labels; ``set_bars(labels, values, colors)`` (colors: theme tokens or QColor)."""

    def __init__(self, parent=None, y_label: str = "", min_height: int = 180) -> None:
        super().__init__(parent, "", y_label, hover=False, min_height=min_height)
        self.bars: pg.BarGraphItem | None = None
        self.plotItem.getViewBox().setMouseEnabled(x=False, y=False)
        self._texts: list[pg.TextItem] = []

    def set_bars(self, labels: Sequence[str], values: Sequence[float | None], colors: Sequence | None = None,
                 value_fmt=None) -> None:
        if self.bars is not None:
            self.removeItem(self.bars)
        for t in self._texts:
            self.removeItem(t)
        self._texts = []
        x = np.arange(len(labels))
        v = np.array([0.0 if (y is None or not math.isfinite(y)) else float(y) for y in values])
        brushes = []
        for i in range(len(labels)):
            c = colors[i] if colors is not None and i < len(colors) else "series1"
            q = c if isinstance(c, QtGui.QColor) else (theme.series(int(c[6:]) - 1) if str(c).startswith("series")
                                                        else color(c))
            brushes.append(pg.mkBrush(q))
        self.bars = pg.BarGraphItem(x=x, height=v, width=0.7, brushes=brushes, pen=pg.mkPen(None))
        self.addItem(self.bars)
        self.plotItem.getAxis("bottom").setTicks([[(i, str(lb)) for i, lb in enumerate(labels)]])
        if value_fmt is not None:
            for i, y in enumerate(values):
                if y is None or not math.isfinite(y):
                    continue
                t = pg.TextItem(value_fmt(y), anchor=(0.5, 1.0), color=color("text2"))
                t.setFont(theme.font(7.5))
                t.setPos(i, float(y))
                self.addItem(t)
                self._texts.append(t)
        top = float(v.max()) if v.size and v.max() > 0 else 1.0
        self.plotItem.setXRange(-0.6, len(labels) - 0.4, padding=0)
        self.plotItem.setYRange(0, top * 1.18, padding=0)
