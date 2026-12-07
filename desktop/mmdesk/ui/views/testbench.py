# SPDX-License-Identifier: MIT
"""Test Bench: compose exactly the plots and read-outs you need, live or from a timed measurement.

Each **card** shows one sensor (ADXL345 = external accelerometer, onboard IMU = internal accelerometer,
external mic, onboard PDM mic, or the device's own readings) as one view:

* **Time waveform**  - acceleration (g / m/s²), velocity (mm/s, band-limited integration) or sound pressure (Pa)
* **Spectrum (FFT)** - Welch-averaged RMS amplitude: acceleration, velocity, displacement; Pa or dB SPL
  (optionally A-weighted); peak labels; a measurement can be pinned as a grey **reference** trace
* **Spectrogram**    - STFT in dB (x = time, y = frequency)
* **Envelope**       - envelope spectrum of a band (bearing defects, impacts)
* **Statistics**     - RMS, peak, peak-to-peak, crest, kurtosis, DC, dominant frequency, velocity RMS / dB(A)
* **Device readings**- LIVE values (temperature, humidity, pressure, battery, tilt, last analysis)

**Live** streams every sensor used by a card (firmware 1.3.0 streams several at once; older firmware one at a
time, the page then follows the selected card).  **Measure** records N seconds of all those sensors and then
shows the whole record in every card (zoom, cursor, averaged spectra over the full record) until you go back
to live.  Measurements export to CSV, WAV (microphones), NumPy ``.npz`` and PNG.  The layout is saved.

The device pauses its own capture/analysis while it streams, so the stream stops when you leave this page.
"""
from __future__ import annotations

import asyncio
import copy
import math
import os
import time
import uuid

import numpy as np
import pyqtgraph as pg

from ... import bands as six
from ... import dsp
from ...proto import SENSOR_LABEL, STREAM_SENSORS
from ...qt import Qt, QtCore, QtGui, QtWidgets, Signal
from ...streams import Recording, StreamHub
from ...units import DASH, G, fmt_freq, fmt_sig, file_stamp, is_num
from .. import icons, theme
from ..base import View
from ..plots import BarPlot, SpectrumPlot, ThemedPlot, TimePlot
from ..theme import THEME, color
from ..widgets import Badge, Card, Chip, button, combo, label, set_combo, tool_button

# ----------------------------------------------------------------- catalog ---
SENSORS = [
    ("adxl", "ADXL345 (external accel.)"),
    ("imu", "Onboard IMU (internal accel.)"),
    ("xmic", "External mic"),
    ("pdm", "Onboard mic (PDM)"),
    ("device", "Device readings"),
]
SENSOR_NAMES = dict(SENSORS)
SENSOR_COLOR = {"adxl": 0, "imu": 2, "xmic": 1, "pdm": 4, "device": 6}
VIEWS = [
    ("time", "Time waveform"),
    ("spectrum", "Spectrum (FFT)"),
    ("spectrogram", "Spectrogram"),
    ("envelope", "Envelope spectrum"),
    ("stats", "Statistics"),
    ("bands", "Six bands"),
]
VIEW_NAMES = dict(VIEWS) | {"values": "Device readings"}
ACC_CHANNELS = [("z", "Z axis"), ("x", "X axis"), ("y", "Y axis"), ("xyz", "X, Y, Z"), ("mag", "|a| magnitude")]
MIC_CHANNELS = [("p", "Sound pressure")]
NFFTS = [256, 512, 1024, 2048, 4096, 8192, 16384, 32768, 65536]
MIN_INTERVAL = {"time": 0.05, "spectrum": 0.12, "envelope": 0.25, "spectrogram": 0.25, "stats": 0.33, "values": 0.5,
                "bands": 0.4}
AXIS_INDEX = {"x": 0, "y": 1, "z": 2}


def is_acc(sensor: str) -> bool:
    return sensor in ("adxl", "imu")


def default_config(sensor: str, view: str, channel: str | None = None) -> dict:
    acc = is_acc(sensor)
    if sensor == "device":
        view = "values"
    cfg = {
        "id": uuid.uuid4().hex[:8], "sensor": sensor, "view": view,
        "channel": channel or ("z" if acc else "p"),
        "window_s": 2.0 if acc else 0.25, "nfft": 2048 if acc else 8192, "win": "hann", "avg": 4, "avg_mode": "rms",
        "quantity": "acc" if acc else ("db" if view in ("spectrum", "spectrogram") else "pa"),
        "log_y": False, "fmax": 0.0, "a_weight": False, "remove_dc": True, "peaks": 3, "env_lo": 0.0, "env_hi": 0.0,
        "amp": "peak",          # spectrum line height: peak (= the waveform's amplitude), rms or p2p
        "show_dc": acc,         # spectrum 0 Hz line = the mean (gravity: 1 g on the vertical axis)
        "table": True,          # peak / cursor / band table under the plot
        "fmin": 0.0,            # spectrum: lowest frequency shown (Hz)
        "overlap": 50,          # Welch segment overlap, %
        "flo": 0.0, "fhi": 0.0, # time waveform band-pass (Hz, 0 = off)
        "ymax": 0.0,            # fixed Y scale (0 = automatic)
        "peak_db": 20.0,        # label lines down to this many dB below the largest
        "title": "",
    }
    if view == "spectrogram":
        cfg["window_s"] = 10.0
        cfg["nfft"] = 256 if acc else 1024
    elif view == "stats":
        cfg["window_s"] = 2.0 if acc else 1.0
    elif view == "envelope":
        cfg["log_y"] = False
    return cfg


# Spectrum amplitude conventions.  The analysis yields RMS per bin (the firmware's convention); a sine of peak A
# shows A/sqrt(2).  "peak" multiplies the lines by sqrt(2) so they read like the waveform; the 0 Hz (DC) line is
# the mean and has no such factor.
AMP_FACTOR = {"peak": math.sqrt(2.0), "rms": 1.0, "p2p": 2.0 * math.sqrt(2.0)}
AMP_SUFFIX = {"peak": "", "rms": " RMS", "p2p": " pk-pk"}
LAYOUT_VERSION = 2


PRESETS = [
    ("Accelerometers: time + spectrum (external and internal)", 2, [
        ("adxl", "time", "z"), ("adxl", "spectrum", "z"), ("imu", "time", "z"), ("imu", "spectrum", "z")]),
    ("Microphones: time + spectrum (external and onboard)", 2, [
        ("xmic", "time", "p"), ("xmic", "spectrum", "p"), ("pdm", "time", "p"), ("pdm", "spectrum", "p")]),
    ("ADXL345: three axes", 2, [
        ("adxl", "time", "xyz"), ("adxl", "spectrum", "xyz"), ("adxl", "spectrogram", "z"), ("adxl", "stats", "xyz")]),
    ("ADXL345 vs onboard IMU (Z): spectra and statistics", 2, [
        ("adxl", "spectrum", "z"), ("imu", "spectrum", "z"), ("adxl", "stats", "z"), ("imu", "stats", "z")]),
    ("Six-band method: ADXL345 and onboard IMU", 2, [
        ("adxl", "bands", "z"), ("imu", "bands", "z"), ("adxl", "spectrum", "z"), ("imu", "spectrum", "z")]),
    ("Bearing check: envelopes + spectrogram", 2, [
        ("adxl", "envelope", "z"), ("xmic", "envelope", "p"), ("adxl", "spectrum", "z"), ("xmic", "spectrogram", "p")]),
    ("Everything: all four sensors, time + spectrum", 2, [
        ("adxl", "time", "z"), ("adxl", "spectrum", "z"), ("imu", "time", "z"), ("imu", "spectrum", "z"),
        ("xmic", "time", "p"), ("xmic", "spectrum", "p"), ("pdm", "time", "p"), ("pdm", "spectrum", "p")]),
]


def preset_cards(i: int) -> tuple[int, list[dict]]:
    _name, cols, items = PRESETS[i]
    return cols, [default_config(s, v, c) for s, v, c in items]


# ============================================================ plot helpers ===
class _InfoLine(QtWidgets.QLabel):
    """The one-line summary under a card.  Its text changes with every live update ("peaks 48.8 Hz, 146.4 Hz"), so
    it must not size the card: it never wraps, takes no width of its own and elides what does not fit (the whole
    text is in the tooltip)."""

    def __init__(self) -> None:
        super().__init__("")
        theme.set_role(self, "small")
        self.setWordWrap(False)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._full = ""

    def setText(self, text: str) -> None:  # noqa: N802 - Qt naming
        text = text or ""
        if text == self._full:
            return
        self._full = text
        self._elide()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(20, self.width() - 4))
        QtWidgets.QLabel.setText(self, shown)
        self.setToolTip(self._full if shown != self._full else "")


class BenchSpectrumPlot(SpectrumPlot):
    """SpectrumPlot with several channels (x, y, z) and labelled peaks (frequency AND amplitude)."""

    cursorSet = Signal(object)            # Hz or None: the pinned cursor (click a line; double-click clears)

    def __init__(self, parent=None) -> None:
        super().__init__(parent, "", log_y=False, min_height=150, fill=True)
        self._extra: list[pg.PlotDataItem] = []
        self._peak_items: list[pg.GraphicsObject] = []
        self.plotItem.getViewBox().setDefaultPadding(0.14)     # room for the two-line peak labels
        self.plotItem.getViewBox().setLimits(xMin=0)           # ...but never below 0 Hz

    def set_cursor(self, f_hz, harmonics: int = 10) -> None:
        super().set_cursor(f_hz, harmonics)
        val = f_hz if f_hz and f_hz > 0 else None
        if val != self.__dict__.get("_mm_cursor_sent", "unset"):     # redraws re-place it: emit changes only
            self._mm_cursor_sent = val
            self.cursorSet.emit(val)

    def set_channels(self, freqs: np.ndarray, amps: list[np.ndarray], names: list[str], unit: str,
                     y_label: str, colors: list[int]) -> None:
        self.set_spectrum(freqs, amps[0] if amps else np.zeros(0), unit, y_label)
        if len(freqs):
            # the axis spans the data: no padding below 0 Hz or beyond the last line (Nyquist / max freq)
            self.plotItem.getViewBox().setLimits(xMin=0, xMax=float(freqs[-1]) * self._xk())
        if colors:
            self.curve._mm_series = colors[0]
            self.curve.setPen(pg.mkPen(theme.series(colors[0]), width=1.3))
            # a fill to 0 is meaningless on a log axis or for dB levels
            if len(amps) == 1 and not self.log_y() and not unit.startswith("dB"):
                fill = theme.series(colors[0])
                fill.setAlphaF(0.12)
                self.curve.setFillLevel(0)
                self.curve.setBrush(pg.mkBrush(fill))
            else:
                self.curve.setFillLevel(None)
                self.curve.setBrush(None)
        k = self._xk()
        while len(self._extra) < len(amps) - 1:
            c = self.add_curve("", 0, 1.2)
            self._extra.append(c)
        for i, c in enumerate(self._extra):
            if i + 1 < len(amps):
                c._mm_series = colors[i + 1] if i + 1 < len(colors) else i + 1
                c.setPen(pg.mkPen(theme.series(c._mm_series), width=1.2))
                c.setData(freqs * k, self._safe(amps[i + 1]))
                c.show()
            else:
                c.setData([], [])
                c.hide()

    def set_peaks(self, peaks: list[tuple[float, float]], unit: str) -> None:
        for it in self._peak_items:
            self.removeItem(it)
        self._peak_items = []
        if not peaks:
            return
        k = self._xk()
        logy = self.log_y()
        xs = [f * k for f, _ in peaks]
        ys = [math.log10(a) if logy and a > 0 else a for _, a in peaks]
        sc = pg.ScatterPlotItem(xs, ys, size=6, brush=pg.mkBrush(color("text")), pen=pg.mkPen(color("panel")))
        self.addItem(sc)
        self._peak_items.append(sc)
        vb = self.plotItem.getViewBox()
        placed: list[QtCore.QRectF] = []
        for (f, a), x, y in zip(peaks, xs, ys):
            amp = f"{fmt_sig(a, 3)} {unit}".rstrip()
            # every marked line gives its amplitude as a number, not only its position on the axis
            text = f"DC {amp}" if f == 0 else f"{fmt_freq(f, self.freq_mode, self.speed_hz)}\n{amp}"
            ax = 0.0 if f == 0 else 0.5
            t = pg.TextItem(text, anchor=(ax, 1.08), color=color("text2"))
            t.setFont(theme.font(7.5))
            # keep labels of neighbouring lines apart: lift a label above any it would cover
            try:
                p0 = vb.mapViewToScene(QtCore.QPointF(x, y))
                br = t.boundingRect()
                w, h = br.width() + 4, br.height()
                lift = 1.08
                for _ in range(4):
                    r = QtCore.QRectF(p0.x() - ax * w, p0.y() - lift * h, w, h)
                    if not any(r.intersects(o) for o in placed):
                        break
                    lift += 1.0
                placed.append(QtCore.QRectF(p0.x() - ax * w, p0.y() - lift * h, w, h))
                t.setAnchor((ax, lift))
            except Exception:       # mapping is not ready before the first layout: draw without lifting
                pass
            t.setPos(x, y)
            self.addItem(t)
            self._peak_items.append(t)


class SpectrogramPlot(ThemedPlot):
    """STFT image: x = time (s), y = frequency (Hz), colour = dB."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent, "Time (s)", "Frequency (Hz)", hover=False, min_height=150)
        self.img = pg.ImageItem(axisOrder="row-major")
        self.addItem(self.img)
        self._levels: tuple[float, float] | None = None
        self.unit_db = "dB"
        self.cbar_label = pg.TextItem("", anchor=(1, 0), color=color("muted"))
        self.cbar_label.setFont(theme.font(7.5))
        self.addItem(self.cbar_label, ignoreBounds=True)
        self.apply_theme()

    def apply_theme(self) -> None:
        super().apply_theme()
        if hasattr(self, "img"):
            self.img.setColorMap(theme.colormap("inferno"))

    def set_stft(self, times: np.ndarray, freqs: np.ndarray, db: np.ndarray, fmax: float | None, unit_db: str,
                 smooth: bool = True) -> None:
        if db.size == 0:
            self.img.clear()
            return
        if fmax:
            nb = max(2, int(np.searchsorted(freqs, fmax, side="right")))
            db, freqs = db[:, :nb], freqs[:nb]
        lo, hi = float(np.percentile(db, 5)), float(np.percentile(db, 99.7))
        if hi - lo < 6:
            hi = lo + 6
        if smooth and self._levels is not None:
            lo = 0.8 * self._levels[0] + 0.2 * lo
            hi = 0.8 * self._levels[1] + 0.2 * hi
        self._levels = (lo, hi)
        self.img.setImage(db.T, autoLevels=False, levels=(lo, hi))     # rows = frequency, cols = time
        dt = float(times[1] - times[0]) if len(times) > 1 else 1.0
        df = float(freqs[1] - freqs[0]) if len(freqs) > 1 else 1.0
        self.img.setRect(QtCore.QRectF(float(times[0]) - dt / 2, -df / 2, dt * len(times), df * len(freqs)))
        self.cbar_label.setText(f"{lo:.0f} .. {hi:.0f} {unit_db}")
        (x0, x1), (y0, y1) = self.plotItem.getViewBox().viewRange()
        self.cbar_label.setPos(x1, y1)

    def reset_levels(self) -> None:
        self._levels = None


# =================================================================== card ===
class PlotCard(QtWidgets.QFrame):
    """One tile of the bench.  ``config`` is a plain dict (persisted)."""

    changed = Signal(object)            # config edited (sensor/channel/view/params)
    removeRequested = Signal(object)
    moveRequested = Signal(object, int)
    duplicateRequested = Signal(object)
    focused = Signal(object)

    def __init__(self, bench: "TestBenchView", cfg: dict) -> None:
        super().__init__()
        self.setObjectName("card")
        self.bench = bench
        self.cfg = dict(cfg)
        self.plot: QtWidgets.QWidget | None = None
        self._last_update = 0.0
        self._last_total = -1
        self._last_info = ""
        self._data_cache: dict = {}
        self.setMinimumHeight(300)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        lay.setSpacing(6)
        # header
        hdr = QtWidgets.QHBoxLayout()
        hdr.setSpacing(4)
        self.dot = QtWidgets.QLabel()
        self.dot.setFixedSize(10, 10)
        self.title = label("", "h3")
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.state = Badge("", "muted")
        hdr.addWidget(self.dot)
        hdr.addWidget(self.title, 1)
        hdr.addWidget(self.state)
        self.btn_settings = tool_button("gear", "Plot settings", self._toggle_settings, checkable=True)
        self.btn_menu = tool_button("grid", "More: duplicate, move, export, reset zoom")
        self.btn_menu.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QtWidgets.QMenu(self)
        self.btn_menu.setMenu(self.menu)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.btn_close = tool_button("close", "Remove this card", lambda: self.removeRequested.emit(self))
        for b in (self.btn_settings, self.btn_menu, self.btn_close):
            hdr.addWidget(b)
        lay.addLayout(hdr)
        # quick bar
        quick = QtWidgets.QHBoxLayout()
        quick.setSpacing(6)
        self.cb_sensor = combo([(name, key) for key, name in SENSORS], self.cfg["sensor"], self._on_sensor)
        self.cb_channel = QtWidgets.QComboBox()
        self.cb_channel.currentIndexChanged.connect(self._on_channel)
        self.cb_view = QtWidgets.QComboBox()
        self.cb_view.currentIndexChanged.connect(self._on_view)
        for cb in (self.cb_sensor, self.cb_channel, self.cb_view):
            cb.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
            cb.setMinimumContentsLength(6)
            quick.addWidget(cb)
        quick.addStretch(1)
        lay.addLayout(quick)
        # settings panel
        self.settings_box = QtWidgets.QFrame()
        self.settings_box.setObjectName("cardSoft")
        self.settings_form = QtWidgets.QGridLayout(self.settings_box)
        self.settings_form.setContentsMargins(10, 8, 10, 8)
        self.settings_form.setHorizontalSpacing(10)
        self.settings_form.setVerticalSpacing(6)
        self.settings_box.hide()
        lay.addWidget(self.settings_box)
        # body
        self.body = QtWidgets.QStackedWidget()
        lay.addWidget(self.body, 1)
        # exact numbers of what the plot marks: peaks, the pinned cursor and its harmonics, or the six bands
        self.table = QtWidgets.QTableWidget(0, 0)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ContiguousSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(19)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet("QTableWidget { font-size: 8.5pt; } QHeaderView::section { padding: 2px 6px; }")
        self.table.setToolTip(
            "Spectrum lines: the amplitude is the plotted spectrum's value at the line (frequency interpolated "
            "between bins).\nWith the Hann window a line half-way between two bins reads up to 15 % low; the "
            "flat-top window (card settings) reads within 0.1 %.\nSix bands: the largest line is the line's RMS "
            "from the power of its bins, as the device computes it.")
        self.table.hide()
        lay.addWidget(self.table)
        self._cursor_hz: float | None = None
        self.info = _InfoLine()
        lay.addWidget(self.info)
        self._fill_quick()
        self._build_plot()
        self._build_settings()
        self._update_title()
        THEME.changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------- header ---
    def _on_theme_changed(self, *_args) -> None:     # bound method: dropped by Qt when the card is deleted
        self._update_title()

    def mousePressEvent(self, e) -> None:
        self.focused.emit(self)
        super().mousePressEvent(e)

    def _update_title(self) -> None:
        c = self.cfg
        dot = " · "
        if c["sensor"] == "device":
            t = "Device readings"
        else:
            short = {"adxl": "ADXL345", "imu": "Onboard IMU", "xmic": "External mic", "pdm": "Onboard mic"}[c["sensor"]]
            parts = [short]
            if is_acc(c["sensor"]):
                parts.append(dict(ACC_CHANNELS).get(c["channel"], c["channel"]))
            parts.append(VIEW_NAMES.get(c["view"], c["view"]))
            t = dot.join(parts)
        self.title.setText(c.get("title") or t)
        pm = QtGui.QPixmap(10, 10)
        pm.fill(Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.series(SENSOR_COLOR.get(c["sensor"], 6)))
        p.drawEllipse(1, 1, 8, 8)
        p.end()
        self.dot.setPixmap(pm)

    def set_state(self, text: str, variant: str = "muted") -> None:
        self.state.set(text, variant)

    def _fill_quick(self) -> None:
        c = self.cfg
        for cb in (self.cb_channel, self.cb_view):
            cb.blockSignals(True)
            cb.clear()
        if c["sensor"] == "device":
            self.cb_channel.addItem("LIVE values", "live")
            self.cb_view.addItem("Device readings", "values")
            self.cb_channel.setEnabled(False)
            self.cb_view.setEnabled(False)
        else:
            self.cb_channel.setEnabled(True)
            self.cb_view.setEnabled(True)
            chans = ACC_CHANNELS if is_acc(c["sensor"]) else MIC_CHANNELS
            if c["view"] in ("spectrogram", "envelope", "bands"):
                chans = [x for x in chans if x[0] != "xyz"]
                if c["channel"] == "xyz":
                    c["channel"] = "z"
            for k, v in chans:
                self.cb_channel.addItem(v, k)
            for k, v in VIEWS:
                if k == "bands" and not is_acc(c["sensor"]):
                    continue                  # six bands: velocity of an accelerometer
                self.cb_view.addItem(v, k)
            set_combo(self.cb_channel, c["channel"], block=False)
            set_combo(self.cb_view, c["view"], block=False)
        for cb in (self.cb_channel, self.cb_view):
            cb.blockSignals(False)
        set_combo(self.cb_sensor, c["sensor"])

    def _on_sensor(self, sensor) -> None:
        if sensor == self.cfg["sensor"]:
            return
        view = self.cfg["view"] if sensor != "device" else "values"
        if self.cfg["sensor"] == "device":
            view = "time"
        if view == "bands" and not is_acc(sensor):
            view = "spectrum"
        keep = {k: self.cfg[k] for k in ("id", "title")}
        self.cfg = default_config(sensor, view) | keep
        self._rebuild()

    def _on_channel(self, _i: int) -> None:
        ch = self.cb_channel.currentData()
        if ch and ch != self.cfg["channel"]:
            self.cfg["channel"] = ch
            self._rebuild(plot=False)

    def _on_view(self, _i: int) -> None:
        v = self.cb_view.currentData()
        if v and v != self.cfg["view"]:
            keep = {k: self.cfg[k] for k in ("id", "title", "channel")}
            self.cfg = default_config(self.cfg["sensor"], v, self.cfg["channel"]) | keep
            self._rebuild()

    def _rebuild(self, plot: bool = True) -> None:
        self._fill_quick()
        if plot:
            self._build_plot()
        self._build_settings()
        self._update_title()
        self._last_total = -1
        self.changed.emit(self)
        self.bench.card_rendered(self)

    def _toggle_settings(self) -> None:
        self.settings_box.setVisible(self.btn_settings.isChecked())
        self.refit()

    def refit(self) -> None:
        """Grow the card when its table or settings need room: an explicit minimum height would otherwise let
        the layout squeeze the plot and lay the info line over the table."""
        base = getattr(self, "base_min_h", 300)
        need = self.layout().minimumSize().height()
        if self.minimumHeight() != max(base, need):
            self.setMinimumHeight(max(base, need))

    def _fill_menu(self) -> None:
        m = self.menu
        m.clear()
        m.addAction("Duplicate", lambda: self.duplicateRequested.emit(self))
        m.addAction("Move left / up", lambda: self.moveRequested.emit(self, -1))
        m.addAction("Move right / down", lambda: self.moveRequested.emit(self, +1))
        m.addSeparator()
        m.addAction("Reset zoom", self._reset_zoom)
        m.addAction("Rename ...", self._rename)
        m.addSeparator()
        a = m.addAction("Save image (PNG) ...", self._save_png)
        a.setEnabled(self.plot is not None)
        a = m.addAction("Export shown data (CSV) ...", self._save_csv)
        a.setEnabled(bool(self._data_cache))
        m.addSeparator()
        m.addAction("Remove", lambda: self.removeRequested.emit(self))

    def _reset_zoom(self) -> None:
        if isinstance(self.plot, ThemedPlot):
            if isinstance(self.plot, SpectrumPlot):
                self.plot.set_cursor(None)
            self.plot.reset_view()

    def _rename(self) -> None:
        text, ok = QtWidgets.QInputDialog.getText(self, "Card title", "Title (empty = automatic):",
                                                  text=self.cfg.get("title", ""))
        if ok:
            self.cfg["title"] = text.strip()
            self._update_title()
            self.changed.emit(self)

    def _save_png(self) -> None:
        path = self.bench.ctx.save_path("Save card image", f"machinemedic-{self.cfg['sensor']}-{self.cfg['view']}-"
                                        f"{file_stamp()}.png", "PNG image (*.png)")
        if path:
            ok = self.grab().save(path)
            self.bench.ctx.toast(f"Saved {os.path.basename(path)}" if ok else "Could not save the image",
                                 "ok" if ok else "error")

    def _save_csv(self) -> None:
        d = self._data_cache
        if not d:
            return
        path = self.bench.ctx.save_path("Export shown data", f"machinemedic-{self.cfg['sensor']}-{self.cfg['view']}-"
                                        f"{file_stamp()}.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            cols = [np.asarray(d["x"], dtype=float)] + [np.asarray(y, dtype=float) for y in d["ys"]]
            n = min(len(c) for c in cols)
            arr = np.column_stack([c[:n] for c in cols])
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(f"# {self.title.text()}\n")
                fh.write(",".join([d["xname"]] + d["names"]) + "\n")
                np.savetxt(fh, arr, delimiter=",", fmt="%.7g")
            self.bench.ctx.toast(f"Saved {os.path.basename(path)}", "ok")
        except OSError as e:
            self.bench.ctx.toast(f"Export failed: {e}", "error")

    # ----------------------------------------------------------- settings ---
    def _build_settings(self) -> None:
        f = self.settings_form
        while f.count():
            it = f.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        c = self.cfg
        row = [0]

        def add(text: str, w: QtWidgets.QWidget, tip: str = "") -> None:
            lb = label(text, "small")
            if tip:
                lb.setToolTip(tip)
                w.setToolTip(tip)
            r, col = divmod(row[0], 2)
            f.addWidget(lb, r, col * 2)
            f.addWidget(w, r, col * 2 + 1)
            row[0] += 1

        def dspin(key, lo, hi, step, dec, suffix="", tip=""):
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setSingleStep(step)
            s.setDecimals(dec)
            s.setSuffix(suffix)
            s.setValue(float(c.get(key) or 0))
            s.setKeyboardTracking(False)
            s.valueChanged.connect(lambda v, k=key: self._set(k, float(v)))
            return s

        def chk(key, text):
            b = QtWidgets.QCheckBox(text)
            b.setChecked(bool(c.get(key)))
            b.toggled.connect(lambda v, k=key: self._set(k, bool(v)))
            return b

        def cmb(key, items):   # items: (value, label) pairs
            return combo([(lbl, val) for val, lbl in items], c.get(key), lambda v, k=key: self._set(k, v))

        v = c["view"]
        acc = is_acc(c["sensor"])
        if v == "values":
            f.addWidget(label("The device's own values. Its analysis pauses while it streams, so the last analysis "
                              "is shown until streaming stops.", "small", wrap=True), 0, 0, 1, 4)
            return
        if v in ("time", "stats", "spectrogram"):
            add("Window", dspin("window_s", 0.02, 30.0, 0.5 if v != "time" else 0.1, 2, " s",
                                "Seconds of signal shown (live) / analysed"))
        if v == "time":
            if acc:
                add("Quantity", cmb("quantity", [("acc", "Acceleration"), ("vel", "Velocity (integrated)")]),
                    "Velocity = band-limited integration (vib.lo .. vib.hi) of the window")
            add("Remove DC", chk("remove_dc", "subtract the mean (gravity / bias)"))
            add("Filter low", dspin("flo", 0, 20000, 1, 1, " Hz", "Band-pass the waveform: low edge (0 = off)"))
            add("Filter high", dspin("fhi", 0, 20000, 10, 0, " Hz", "Band-pass the waveform: high edge (0 = off)"))
        if v in ("spectrum", "envelope", "spectrogram", "bands"):
            add("FFT size", combo([(str(n), n) for n in NFFTS], int(c["nfft"]), lambda x: self._set("nfft", int(x))),
                "Points per FFT: resolution = fs / N")
            add("Window fn", cmb("win", [(k, dsp.WINDOW_LABELS[k]) for k in dsp.WINDOWS]),
                "Hann for general use, flat-top for accurate amplitudes")
        if v in ("spectrum", "envelope", "bands"):
            sp = QtWidgets.QSpinBox()
            sp.setRange(1, 64)
            sp.setValue(int(c["avg"]))
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(lambda x: self._set("avg", int(x)))
            add("Averages", sp, "Welch segments averaged (50 % overlap). Measure mode averages the whole record.")
            add("Average", cmb("avg_mode", [("rms", "RMS (power)"), ("peak", "Peak hold")]))
            add("Amplitude", cmb("amp", [("peak", "Peak (as the waveform)"), ("rms", "RMS"),
                                         ("p2p", "Peak-to-peak")]),
                "How tall a line is. Peak: a vibration that swings +-0.05 g reads 0.05 g. RMS: 0.035 g (the "
                "device's own spectra and the ISO zones use RMS). Peak-to-peak: 0.10 g. dB levels are always RMS.")
        if v == "spectrum":
            if acc:
                add("Quantity", cmb("quantity", [("acc", "Acceleration"), ("vel", "Velocity"), ("disp", "Displacement")]))
                add("DC (0 Hz)", chk("show_dc", "show the mean (gravity)"),
                    "The 0 Hz line is the average acceleration: about 1 g on the axis that points up when the device "
                    "rests. Acceleration only (velocity and displacement have no DC).")
            else:
                add("Quantity", cmb("quantity", [("db", "dB SPL"), ("pa", "Pa")]))
                add("A-weighting", chk("a_weight", "dB(A)"))
            add("Log scale", chk("log_y", "logarithmic amplitude"))
        if v == "envelope":
            add("Band low", dspin("env_lo", 0, 50000, 50, 0, " Hz", "0 = automatic"))
            add("Band high", dspin("env_hi", 0, 50000, 50, 0, " Hz", "0 = automatic"))
        if v in ("spectrum", "envelope", "spectrogram"):
            add("Max freq", dspin("fmax", 0, 50000, 50, 0, " Hz", "0 = Nyquist (half the sample rate)"))
            if v != "spectrogram":
                add("Min freq", dspin("fmin", 0, 50000, 1, 1, " Hz", "Hide lines below this frequency"))
                add("Overlap", combo([("0 %", 0), ("50 %", 50), ("75 %", 75)], int(c.get("overlap", 50)),
                                     lambda x: self._set("overlap", int(x))),
                    "Welch segment overlap: 50 % is the usual choice with a Hann window")
        if v in ("spectrum", "envelope", "bands"):
            add("Table", chk("table", "exact values under the plot"),
                "Peaks, the 0 Hz line, the pinned cursor (click a line) and its 2X / 3X, or the six bands, as numbers")
        if v in ("spectrum", "envelope"):
            sp = QtWidgets.QSpinBox()
            sp.setRange(0, 10)
            sp.setValue(int(c.get("peaks", 3)))
            sp.valueChanged.connect(lambda x: self._set("peaks", int(x)))
            add("Peak labels", sp)
            add("Peak range", dspin("peak_db", 3, 60, 1, 0, " dB", "Label lines down to this far below the "
                                                                  "largest one"))
        if v in ("time", "spectrum", "envelope"):
            add("Y max", dspin("ymax", 0, 1e6, 0.01, 4, "", "Fixed scale (0 = automatic). Time: +-Y max."))
        if v == "spectrogram" and not acc:
            add("Level", cmb("quantity", [("db", "dB SPL")]))

    def _set(self, key: str, value) -> None:
        if self.cfg.get(key) == value:
            return
        self.cfg[key] = value
        if key in ("log_y",) and isinstance(self.plot, SpectrumPlot):
            self.plot.set_log_y(bool(value))
        if isinstance(self.plot, SpectrogramPlot):
            self.plot.reset_levels()
        self._last_total = -1
        self.changed.emit(self)
        self.bench.card_rendered(self)

    # --------------------------------------------------------------- plot ---
    def _build_plot(self) -> None:
        if self.plot is not None:
            self.body.removeWidget(self.plot)
            self.plot.deleteLater()
            self.plot = None
        v = self.cfg["view"]
        self._cursor_hz = None
        if v == "time":
            p = TimePlot(min_height=150)
        elif v in ("spectrum", "envelope"):
            p = BenchSpectrumPlot()
            p.set_log_y(bool(self.cfg.get("log_y")))
            p.cursorSet.connect(self._on_cursor)
        elif v == "spectrogram":
            p = SpectrogramPlot()
        elif v == "stats":
            p = StatsPanel()
        elif v == "bands":
            p = BarPlot(y_label="Velocity (mm/s RMS)", min_height=150)
        else:
            p = ValuesPanel()
        pi = getattr(p, "plotItem", None)
        if pi is not None:
            # live data changes the tick labels all the time ("1.0" -> "0.0005"); an axis that shrinks back moves
            # the whole plot sideways on every redraw, so it may only grow
            pi.getAxis("left").setStyle(autoReduceTextSpace=False)
        self.plot = p
        self.body.addWidget(p)
        self.body.setCurrentWidget(p)
        self._data_cache = {}
        self._col_w = []
        self._set_table([], [])

    def _on_cursor(self, f_hz) -> None:
        self._cursor_hz = f_hz
        self.bench.card_rendered(self)            # redraw at once so the table gets the cursor rows

    # ------------------------------------------------------------- table ---
    TABLE_ROWS_VISIBLE = 8                # taller tables scroll

    def _set_table(self, headers: list[str], rows: list[list[str]]) -> None:
        """Fill the numbers table.  Its size depends only on the card settings, never on the data: the row set
        is fixed by the caller (missing values read "—"), the height follows the row count and the columns only
        grow, so live updates never move the plot or the cards below."""
        t = self.table
        show = bool(rows) and bool(self.cfg.get("table", True))
        if not show:
            if not t.isHidden():
                t.hide()
                self.refit()
            return
        if t.columnCount() != len(headers) or [t.horizontalHeaderItem(i).text() if t.horizontalHeaderItem(i) else ""
                                               for i in range(t.columnCount())] != headers:
            t.setColumnCount(len(headers))
            t.setHorizontalHeaderLabels(headers)
            self._col_w = [0] * len(headers)
        if t.rowCount() != len(rows):
            t.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, txt in enumerate(row):
                it = t.item(r, c)
                if it is None:
                    it = QtWidgets.QTableWidgetItem()
                    it.setTextAlignment((Qt.AlignmentFlag.AlignLeft if c == 0 else Qt.AlignmentFlag.AlignRight)
                                        | Qt.AlignmentFlag.AlignVCenter)
                    t.setItem(r, c, it)
                if it.text() != txt:
                    it.setText(txt)
        cw = getattr(self, "_col_w", None)
        if not cw or len(cw) != len(headers):
            cw = self._col_w = [0] * len(headers)
        t.resizeColumnsToContents()
        for i in range(len(headers) - 1):          # the last column stretches
            cw[i] = max(cw[i], t.columnWidth(i))
            if t.columnWidth(i) != cw[i]:
                t.setColumnWidth(i, cw[i])
        head = max(20, t.horizontalHeader().sizeHint().height())
        h = head + 19 * min(len(rows), self.TABLE_ROWS_VISIBLE) + 4
        if t.height() != h or t.minimumHeight() != h:
            t.setFixedHeight(h)
        if t.isHidden():
            t.show()
        self.refit()

    @staticmethod
    def _amp_at(freqs: np.ndarray, amp: np.ndarray, f: float) -> float | None:
        """The line's amplitude at f: the largest bin within +-1 bin (the window spreads a line over bins)."""
        if freqs.size < 2 or f is None or f < 0 or f > freqs[-1]:
            return None
        df = float(freqs[1] - freqs[0])
        k = int(round(f / df))
        lo, hi = max(0, k - 1), min(len(amp), k + 2)
        return float(np.max(amp[lo:hi])) if hi > lo else None

    def _spectrum_rows(self, freqs, amps, names, unit, peaks, mode, speed, n_peaks: int = 0,
                       dc: bool = False) -> tuple[list[str], list[list[str]]]:
        """Rows: the 0 Hz line (``dc``), Peak 1..``n_peaks`` and the cursor with its 2X / 3X, each with exact
        values.  The row set comes from the card settings, not from the data: a peak that is not found at the
        moment and a cursor that is not pinned read "—", so the table keeps its size while the data updates."""
        def amp_txt(v):
            return DASH if v is None else fmt_sig(v, 4)

        multi = len(amps) > 1
        headers = ["Line", "Frequency"] + (["Order"] if speed else []) + \
            ([f"{n.upper()} ({unit})" for n in names] if multi else [f"Amplitude ({unit})"])
        rows: list[list[str]] = []

        def row(name: str, f: float) -> list[str]:
            vals = [amp_txt(self._amp_at(freqs, a, f)) for a in amps]
            r = [name, "0 Hz (DC)" if f == 0 else fmt_freq(f, mode, speed if mode.lower().startswith("ord") else None, 2)]
            if speed:
                r.append(f"{f / speed:.2f}X")
            return r + vals

        def blank(name: str, ftxt: str = DASH) -> list[str]:
            return [name, ftxt] + ([DASH] if speed else []) + [DASH] * len(amps)

        if dc:
            rows.append(row("DC", 0.0))
        lines = [p for p in peaks if p[0] > 0]
        for i in range(max(int(n_peaks), 0)):
            rows.append(row(f"Peak {i + 1}", lines[i][0]) if i < len(lines) else blank(f"Peak {i + 1}"))
        fc = self._cursor_hz
        top = float(freqs[-1]) if len(freqs) else 0.0
        if fc and len(freqs):
            rows.append(row("Cursor", fc))
            for h in (2, 3):
                rows.append(row(f"Cursor {h}X", fc * h) if fc * h <= top else blank(f"Cursor {h}X", "above range"))
        else:
            rows.append(blank("Cursor", "click a line"))
            rows += [blank("Cursor 2X"), blank("Cursor 3X")]
        return headers, rows

    # ------------------------------------------------------------ data in ---
    def due(self, now: float) -> bool:
        return now - self._last_update >= MIN_INTERVAL.get(self.cfg["view"], 0.1)

    def frames_needed(self, fs: float) -> int:
        c = self.cfg
        v = c["view"]
        if v in ("spectrum", "envelope", "bands"):
            return int(c["nfft"] * (int(c["avg"]) + 1) / 2)
        return int(max(16, float(c["window_s"]) * fs))

    def refresh_live(self, hub: StreamHub, now: float, force: bool = False) -> None:
        c = self.cfg
        if c["view"] == "values":
            if force or self.due(now):
                self._last_update = now
                self.plot.set_live(self.bench.store.device.live if self.bench.store.device else None, self.bench.ctx)
            return
        b = hub.buffer(c["sensor"])
        if b is None or b.total == 0:
            return
        if not force and (b.total == self._last_total or not self.due(now)):
            return
        self._last_update = now
        self._last_total = b.total
        n = self.frames_needed(b.fs)
        t, data = b.latest(n)
        self.render(t, data, b.fs, live=True, gaps=b.gaps)

    def show_recording(self, rec: Recording | None) -> None:
        c = self.cfg
        if c["view"] == "values":
            self.plot.set_live(self.bench.store.device.live if self.bench.store.device else None, self.bench.ctx)
            return
        r = rec.sensors.get(c["sensor"]) if rec else None
        if r is None:
            self._clear(f"{SENSOR_NAMES.get(c['sensor'])} was not part of this measurement")
            return
        self.render(r.t, r.data, r.fs, live=False, gaps=r.gaps)

    def _clear(self, msg: str) -> None:
        p = self.plot
        if isinstance(p, BenchSpectrumPlot):
            p.set_channels(np.zeros(0), [np.zeros(0)], [""], "", "", [0])
            p.set_peaks([], "")
        elif isinstance(p, TimePlot):
            p.set_series(None, [])
        elif isinstance(p, SpectrogramPlot):
            p.img.clear()
        elif isinstance(p, StatsPanel):
            p.set_rows([], [])
        elif isinstance(p, BarPlot):
            p.set_bars(list(six.BAND_NAMES), [None] * 6)
        self._set_table([], [])
        self.info.setText(msg)
        self._data_cache = {}

    # -------------------------------------------------------------- render ---
    def _channels(self, data: np.ndarray, forbid_xyz: bool = False) -> tuple[list[np.ndarray], list[str], list[int]]:
        c = self.cfg
        if not is_acc(c["sensor"]):
            return [data[:, 0].astype(np.float64)], ["p"], [SENSOR_COLOR[c["sensor"]]]
        ch = c["channel"]
        if ch == "xyz" and forbid_xyz:
            ch = "z"
        if ch == "xyz":
            return [data[:, i].astype(np.float64) for i in range(3)], ["x", "y", "z"], [0, 1, 2]
        if ch == "mag":
            d = data.astype(np.float64)
            return [np.sqrt(np.sum(d * d, axis=1))], ["|a|"], [3]
        return [data[:, AXIS_INDEX.get(ch, 2)].astype(np.float64)], [ch], [SENSOR_COLOR[c["sensor"]]]

    def render(self, t: np.ndarray, data: np.ndarray, fs: float, live: bool, gaps: int = 0) -> None:
        v = self.cfg["view"]
        if len(data) < 4 or fs <= 0:
            return
        try:
            if v == "time":
                self._render_time(t, data, fs, live)
            elif v == "spectrum":
                self._render_spectrum(data, fs, live)
            elif v == "envelope":
                self._render_envelope(data, fs, live)
            elif v == "spectrogram":
                self._render_spectrogram(t, data, fs)
            elif v == "bands":
                self._render_bands(data, fs, live)
            elif v == "stats":
                self._render_stats(data, fs)
        except Exception as e:  # never let one card break the bench
            import traceback
            traceback.print_exc()
            self.info.setText(f"Could not draw: {e}")
            return
        if gaps:
            self.info.setText(self.info.text() + f"  ·  {gaps} dropped chunk(s)")

    def _units(self) -> dict:
        return self.bench.ctx.units()

    def _vib_band(self, fs: float) -> tuple[float, float]:
        dev = self.bench.store.device
        lo = dev.get_value("vib.lo") if dev else None
        hi = dev.get_value("vib.hi") if dev else None
        lo = float(lo) if is_num(lo) and lo > 0 else 10.0
        hi = float(hi) if is_num(hi) and hi > 0 else 1000.0
        return lo, min(hi, fs / 2)

    def _render_time(self, t, data, fs, live) -> None:
        c = self.cfg
        ys, names, cols = self._channels(data)
        acc = is_acc(c["sensor"])
        u = self._units()
        if acc and c.get("quantity") == "vel":
            lo, hi = self._vib_band(fs)
            k_vel = 1.0 / 25.4 if u["vel"] == "in/s" else 1.0
            ys = [dsp.integrate(y, fs, lo, hi, scale=9806.65 * k_vel) for y in ys]
            unit, ylab = u["vel"], f"Velocity ({u['vel']})"
        elif acc:
            k = G if u["acc"].startswith("m") else 1.0
            if c.get("remove_dc", True):
                ys = [y - y.mean() for y in ys]
            ys = [y * k for y in ys]
            unit, ylab = u["acc"], f"Acceleration ({u['acc']})"
        else:
            if c.get("remove_dc", True):
                ys = [y - y.mean() for y in ys]
            unit, ylab = "Pa", "Sound pressure (Pa)"
        flo, fhi = float(c.get("flo") or 0), float(c.get("fhi") or 0)
        if (flo > 0 or fhi > 0) and not (acc and c.get("quantity") == "vel"):
            hi_ = fhi if 0 < fhi < fs / 2 else fs / 2
            dc = [float(y.mean()) for y in ys] if not c.get("remove_dc", True) else [0.0] * len(ys)
            ys = [dsp.bandpass(y, fs, flo, hi_) + (d if flo <= 0 else 0.0) for y, d in zip(ys, dc)]
        p: TimePlot = self.plot
        p.set_labels("Time (s)", ylab)
        p.set_unit(unit)
        self._apply_ymax(p, symmetric=True)
        tt = np.asarray(t, dtype=float)
        if len(p.curves) != len(ys):
            p.clear_curves()
        p.set_series(tt, ys, names)
        for i, cur in enumerate(p.curves):
            cur._mm_series = cols[i] if i < len(cols) else i
            cur.setPen(pg.mkPen(theme.series(cur._mm_series), width=1.2))
        lg = p.plotItem.legend
        if len(ys) > 1:
            if lg is None:
                lg = p.add_legend()
            if getattr(lg, "_mm_names", None) != names:
                lg.clear()
                for cur, n in zip(p.curves, names):
                    lg.addItem(cur, n.upper())
                lg._mm_names = list(names)
            lg.show()
        elif lg is not None:
            lg.hide()
        st = [dsp.stats(y) for y in ys]
        parts = [f"{fs:,.0f} Hz", f"{len(tt) / fs:.2f} s"]
        if len(ys) == 1:
            s = st[0]
            parts += [f"RMS {fmt_sig(s.rms, 3)} {unit}", f"peak {fmt_sig(s.peak, 3)}", f"crest {fmt_sig(s.crest, 3)}"]
        else:
            parts.append("RMS " + "  ".join(f"{n} {fmt_sig(s.rms, 3)}" for n, s in zip(names, st)) + f" {unit}")
        self.info.setText("  ·  ".join(parts))
        self._data_cache = {"x": tt, "ys": ys, "names": [f"{n}_{unit}" for n in names], "xname": "t_s"}

    def _overlap(self) -> float:
        try:
            return max(0.0, min(0.9, float(self.cfg.get("overlap", 50)) / 100.0))
        except (TypeError, ValueError):
            return 0.5

    def _apply_ymax(self, p, symmetric: bool = False) -> None:
        """A fixed Y scale when the card has one, else automatic."""
        try:
            ymax = float(self.cfg.get("ymax") or 0)
        except (TypeError, ValueError):
            ymax = 0.0
        vb = p.plotItem.getViewBox()
        if ymax > 0 and not (isinstance(p, SpectrumPlot) and p.log_y()):
            vb.setYRange(-ymax if symmetric else 0.0, ymax, padding=0)
            self._ymax_on = True
        elif getattr(self, "_ymax_on", False):
            # back to automatic only when a fixed scale was just removed: a mouse zoom must stay as it is
            vb.enableAutoRange(axis=pg.ViewBox.YAxis)
            self._ymax_on = False

    def _keep_dc(self) -> bool:
        c = self.cfg
        return is_acc(c["sensor"]) and bool(c.get("show_dc", True)) and c.get("quantity", "acc") == "acc"

    def _spectrum_of(self, ys, fs, live, nfft, win, avg, mode):
        """Welch RMS amplitude per channel.  Each segment's mean is removed before the window (a windowed DC would
        leak into the next bins and look like a ~1 g line at a fraction of a hertz); bin 0 is then set to the
        mean of the analysed samples when the card shows DC, else 0."""
        out = []
        freqs = np.zeros(0)
        segs = 0
        keep_dc = self._keep_dc()
        for y in ys:
            if live:
                y = y[-int(nfft * (avg + 1) / 2):]
            freqs, a, segs = dsp.welch(y, fs, nfft=nfft, overlap=self._overlap(), win=win, mode=mode, detrend=True)
            if a.size:
                a = a.copy()
                a[0] = abs(float(np.mean(y))) if keep_dc and len(y) else 0.0
            out.append(a)
        return freqs, out, segs

    def _spectrum_quantity(self, freqs, amps, fs):
        """RMS amplitude spectra (g or Pa) -> the card's quantity, still RMS: (amps, unit, name, is_db)."""
        c = self.cfg
        u = self._units()
        q = c.get("quantity")
        if is_acc(c["sensor"]):
            lo, hi = self._vib_band(fs)
            if q == "vel":
                k = 1.0 / 25.4 if u["vel"] == "in/s" else 1.0
                return [dsp.acc_to_vel_spectrum(freqs, a, lo, hi) * k for a in amps], u["vel"], "Velocity", False
            if q == "disp":
                return [dsp.acc_to_disp_spectrum(freqs, a, lo, hi) for a in amps], "µm", "Displacement", False
            k = G if u["acc"].startswith("m") else 1.0
            return [a * k for a in amps], u["acc"], "Acceleration", False
        if c.get("a_weight"):
            w = dsp.a_weight_lin(freqs)
            amps = [a * w for a in amps]
        if q == "db":
            return [dsp.to_db(a, dsp.P_REF, floor_db=-20.0) for a in amps], \
                "dB" + ("(A)" if c.get("a_weight") else " SPL"), "Level", True
        return amps, "Pa", "Sound pressure", False

    def _amp_scaled(self, amps: list[np.ndarray]) -> list[np.ndarray]:
        """RMS lines -> the card's amplitude convention (bin 0, the DC mean, unchanged)."""
        f = AMP_FACTOR.get(self.cfg.get("amp", "peak"), 1.0)
        if f == 1.0:
            return amps
        out = []
        for a in amps:
            b = a.copy()
            b[1:] *= f
            out.append(b)
        return out

    def _amp_label(self, name: str, unit: str, is_db: bool) -> str:
        if is_db:
            return "Level (dB(A))" if unit == "dB(A)" else "Level (dB SPL)"
        return f"{name} ({unit}{AMP_SUFFIX.get(self.cfg.get('amp', 'peak'), '')})"

    def spectrum_pipeline(self, ys, fs, live):
        """-> (freqs, displayed amps, quantity amps RMS, raw RMS amps, unit, y label, segments)."""
        c = self.cfg
        nfft, win, avg = int(c["nfft"]), c["win"], int(c["avg"])
        freqs, raw, segs = self._spectrum_of(ys, fs, live, nfft, win, avg, c.get("avg_mode", "rms"))
        if freqs.size == 0:
            return freqs, [], [], [], "", "", 0
        q_rms, unit, name, is_db = self._spectrum_quantity(freqs, raw, fs)
        shown = q_rms if is_db else self._amp_scaled(q_rms)
        return freqs, shown, q_rms, raw, unit, self._amp_label(name, unit, is_db), segs

    def _render_spectrum(self, data, fs, live) -> None:
        c = self.cfg
        ys, names, cols = self._channels(data)
        nfft, win = int(c["nfft"]), c["win"]
        freqs, amps, amps_q, amps_raw, unit, ylab, segs = self.spectrum_pipeline(ys, fs, live)
        if freqs.size == 0:
            return
        p: BenchSpectrumPlot = self.plot
        u = self._units()
        speed = self.bench.speed_hz()
        mode = u["freq"] if (u["freq"] != "Orders" or speed) else "Hz"
        if p.freq_mode != mode or p.speed_hz != speed:
            p.set_freq_mode(mode, speed)
        fmax = float(c.get("fmax") or 0) or fs / 2
        m = (freqs <= fmax) & (freqs >= float(c.get("fmin") or 0))
        p.set_channels(freqs[m], [a[m] for a in amps], names, unit, ylab, cols)
        self._apply_ymax(p)
        # reference overlay (pinned measurement)
        ref = self.bench.reference_spectrum(self, fs)
        if ref is not None:
            rf, ra = ref
            mm = rf <= fmax
            p.set_reference(rf[mm], ra[mm])
        else:
            p.set_reference(None)
        npk = int(c.get("peaks", 3))
        pk = []
        if npk:
            db = unit.startswith("dB")
            # several axes: label the peaks of the upper envelope (the largest axis in each bin)
            shown = np.max(np.vstack([a[m] for a in amps]), axis=0) if len(amps) > 1 else amps[0][m]
            lin = np.power(10.0, shown / 20.0) if db else shown      # find peaks on the displayed shape
            pk = dsp.find_peaks(freqs[m], lin, npk, fmin=max(2 * (freqs[1] if len(freqs) > 1 else 0), 1.0),
                                within_db=float(c.get("peak_db") or 20.0))
            if db:
                pk = [(f, float(np.interp(f, freqs[m], shown))) for f, _ in pk]
        dcs = [float(a[0]) for a in amps] if self._keep_dc() else []
        dc_label = [(0.0, max(dcs))] if dcs and max(dcs) > 0 else []
        p.set_peaks(dc_label + pk, unit)
        hdr, rows = self._spectrum_rows(freqs[m], [a[m] for a in amps], names, unit, pk, mode,
                                        speed if speed and speed > 0 else None, n_peaks=npk, dc=self._keep_dc())
        self._set_table(hdr, rows)
        df = float(freqs[1] - freqs[0]) if len(freqs) > 1 else fs / nfft
        parts = [f"Δf {fmt_sig(df, 3)} Hz", f"{segs} avg" if not live or segs > 1 else "1 FFT"]
        if dcs:
            if len(dcs) == 1:
                parts.append(f"DC {fmt_sig(dcs[0], 3)} {unit}")
            else:
                parts.append("DC " + "  ".join(f"{n} {fmt_sig(v, 3)}" for n, v in zip(names, dcs)) + f" {unit}")
        if c.get("quantity") == "vel" and is_acc(c["sensor"]):
            lo, hi = self._vib_band(fs)
            vals = [dsp.band_rms(freqs, a, lo, hi, win) for a in amps_q]      # overall velocity is RMS (ISO)
            if len(vals) == 1:
                parts.append(f"overall {fmt_sig(vals[0], 3)} {unit} RMS ({lo:g}-{hi:g} Hz)")
            else:
                parts.append("overall " + "  ".join(f"{n} {fmt_sig(v, 3)}" for n, v in zip(names, vals)) +
                             f" {unit} RMS ({lo:g}-{hi:g} Hz)")
        elif not is_acc(c["sensor"]):
            parts.append(f"{dsp.dba_from_spectrum(freqs, amps_raw[0], win):.1f} dB(A)")
        if pk:
            parts.append("peaks " + ", ".join(fmt_freq(f, mode, speed) for f, _ in pk))
        self.info.setText("  ·  ".join(parts))
        conv = "" if unit.startswith("dB") else "_" + c.get("amp", "peak")      # e.g. z_g_peak, x_mm/s_rms
        self._data_cache = {"x": freqs[m], "ys": [a[m] for a in amps],
                            "names": [f"{n}_{unit}{conv}" for n in names], "xname": "freq_hz"}

    def _env_band(self, fs: float) -> tuple[float, float]:
        c = self.cfg
        lo, hi = float(c.get("env_lo") or 0), float(c.get("env_hi") or 0)
        nyq = fs / 2
        if not lo or lo >= nyq:
            lo = 0.25 * nyq if is_acc(c["sensor"]) else min(2000.0, 0.25 * nyq)
        if not hi or hi > nyq or hi <= lo:
            hi = 0.95 * nyq if is_acc(c["sensor"]) else min(10000.0, 0.95 * nyq)
        return lo, hi

    def _render_envelope(self, data, fs, live) -> None:
        c = self.cfg
        ys, names, cols = self._channels(data, forbid_xyz=True)
        lo, hi = self._env_band(fs)
        nfft, win, avg = int(c["nfft"]), c["win"], int(c["avg"])
        y = ys[0]
        if live:
            y = y[-int(nfft * (avg + 1) / 2):]
        env = dsp.envelope(y, fs, lo, hi)
        freqs, a, segs = dsp.welch(env, fs, nfft=nfft, overlap=self._overlap(), win=win, mode=c.get("avg_mode", "rms"))
        if freqs.size == 0:
            return
        k = G if (is_acc(c["sensor"]) and self._units()["acc"].startswith("m")) else 1.0
        unit = (self._units()["acc"] if is_acc(c["sensor"]) else "Pa")
        a = a * k
        a[0] = 0.0                                    # the envelope's mean is not a line
        a = self._amp_scaled([a])[0]
        fmax = float(c.get("fmax") or 0) or min(fs / 2, max(200.0, hi - lo))
        m = (freqs <= fmax) & (freqs >= float(c.get("fmin") or 0))
        p: BenchSpectrumPlot = self.plot
        u = self._units()
        speed = self.bench.speed_hz()
        mode = u["freq"] if (u["freq"] != "Orders" or speed) else "Hz"
        if p.freq_mode != mode or p.speed_hz != speed:
            p.set_freq_mode(mode, speed)
        p.set_channels(freqs[m], [a[m]], names, unit, self._amp_label("Envelope", unit, False), cols)
        self._apply_ymax(p)
        p.set_reference(None)
        pk = (dsp.find_peaks(freqs[m], a[m], int(c.get("peaks", 3)), fmin=max(2.0, 2 * float(freqs[1] if len(freqs) > 1 else 1.0)),
                                  within_db=float(c.get("peak_db") or 20.0))
              if c.get("peaks", 3) else [])
        p.set_peaks(pk, unit)
        hdr, rows = self._spectrum_rows(freqs[m], [a[m]], names, unit, pk, mode, speed if speed and speed > 0 else None,
                                        n_peaks=int(c.get("peaks", 3)))
        self._set_table(hdr, rows)
        parts = [f"band {lo:,.0f}-{hi:,.0f} Hz", f"Δf {fmt_sig(float(freqs[1] if len(freqs) > 1 else 0), 3)} Hz", f"{segs} avg"]
        if pk:
            parts.append("peaks " + ", ".join(fmt_freq(f, mode, speed) for f, _ in pk))
        self.info.setText("  ·  ".join(parts))
        self._data_cache = {"x": freqs[m], "ys": [a[m]], "names": [f"env_{unit}"], "xname": "freq_hz"}

    def _render_bands(self, data, fs, live) -> None:
        """Six-band method on the stream: velocity RMS in six bands of 1X (bands.py), bars + exact table."""
        c = self.cfg
        p: BarPlot = self.plot
        if not is_acc(c["sensor"]):
            self._clear("Six bands need an accelerometer (ADXL345 or onboard IMU).")
            return
        ys, names, cols = self._channels(data, forbid_xyz=True)
        nfft, win, avg = int(c["nfft"]), c["win"], int(c["avg"])
        y = ys[0]
        if live:
            y = y[-int(nfft * (avg + 1) / 2):]
        freqs, a, segs = dsp.welch(y, fs, nfft=nfft, overlap=self._overlap(), win=win, mode=c.get("avg_mode", "rms"))
        if freqs.size == 0:
            return
        dev = self.bench.store.device
        f1 = self.bench.speed_hz()
        u = self._units()
        kv = 1.0 / 25.4 if u["vel"] == "in/s" else 1.0
        vu = u["vel"]
        col = f"series{SENSOR_COLOR.get(c['sensor'], 0) + 1}"
        bl = six.from_acc_spectrum(freqs, a, f1, dev, win=win, fs=fs)     # band 6 to 0.45 fs, as the device
        p.set_labels("", f"Velocity ({vu} RMS)")
        if bl is None:
            p.set_bars(list(six.BAND_NAMES), [None] * 6, [col] * 6)
            self._set_table([], [])
            self.info.setText("No running speed: the six bands are multiples of 1X. Set the speed in Acquisition > "
                              "Running speed (Manual + RPM), or press Measure once so the device estimates it.")
            self._data_cache = {}
            return
        vals = [b.rms * kv if b.rms is not None else None for b in bl]
        p.set_bars(list(six.BAND_NAMES), vals, [col] * 6, value_fmt=lambda v: fmt_sig(v, 3))
        rows = []
        for b in bl:
            hz = (f"{b.lo_hz:,.1f}-{b.hi_hz:,.1f}" if b.lo_hz is not None and b.hi_hz is not None else DASH)
            rows.append([b.name, b.range_label, hz,
                         DASH if b.rms is None else fmt_sig(b.rms * kv, 4),
                         DASH if b.pct is None else f"{b.pct:.0f} %",
                         DASH if b.peak_hz is None else f"{b.peak_hz:,.2f} Hz ({b.peak_hz / f1:.2f}X)",
                         DASH if b.peak_amp is None else fmt_sig(b.peak_amp * kv, 4)])
        self._set_table(["Band", "Orders", "Hz", f"RMS ({vu})", "Share", "Largest line", f"Line ({vu})"], rows)
        total = six.total_rms(bl)
        self.info.setText("  ·  ".join([
            f"1X {fmt_freq(f1, 'Hz')} ({f1 * 60:,.0f} RPM)", f"total {fmt_sig((total or 0) * kv, 3)} {vu} RMS",
            f"Δf {fmt_sig(float(freqs[1] - freqs[0]), 3)} Hz", f"{segs} avg", f"axis {names[0].upper()}"]))
        self._data_cache = {"x": np.arange(1, 7), "ys": [np.array([np.nan if v is None else v for v in vals])],
                            "names": [f"band_rms_{vu}"], "xname": "band"}

    def _render_spectrogram(self, t, data, fs) -> None:
        c = self.cfg
        ys, names, _cols = self._channels(data, forbid_xyz=True)
        nfft = int(min(c["nfft"], max(16, len(ys[0]) // 2)))
        times, freqs, A = dsp.spectrogram(ys[0], fs, nfft=nfft, overlap=0.5, win=c["win"])
        if A.size == 0:
            return
        if is_acc(c["sensor"]):
            db = dsp.to_db(A, 1.0, floor_db=-160)
            unit = "dB re 1 g"
        else:
            db = dsp.to_db(A, dsp.P_REF, floor_db=-20)
            unit = "dB SPL"
        tt = np.asarray(t, dtype=float)
        times = times + (tt[0] if len(tt) else 0.0)
        p: SpectrogramPlot = self.plot
        fmax = float(c.get("fmax") or 0) or fs / 2
        p.set_stft(times, freqs, db, fmax, unit)
        self.info.setText(f"Δf {fmt_sig(fs / nfft, 3)} Hz  ·  Δt {fmt_sig(nfft / 2 / fs, 3)} s  ·  "
                          f"{len(tt) / fs:.1f} s shown")
        self._data_cache = {}

    def _render_stats(self, data, fs) -> None:
        c = self.cfg
        ys, names, _cols = self._channels(data)
        acc = is_acc(c["sensor"])
        u = self._units()
        rows: list[tuple[str, list[str]]] = []
        sts = [dsp.stats(y) for y in ys]
        k = G if (acc and u["acc"].startswith("m")) else 1.0
        unit = u["acc"] if acc else "Pa"
        rows.append((f"RMS ({unit})", [fmt_sig(s.rms * k, 3) for s in sts]))
        rows.append((f"Peak ({unit})", [fmt_sig(s.peak * k, 3) for s in sts]))
        rows.append((f"Peak-peak ({unit})", [fmt_sig(s.p2p * k, 3) for s in sts]))
        rows.append(("Crest factor", [fmt_sig(s.crest, 3) for s in sts]))
        rows.append(("Kurtosis", [fmt_sig(s.kurtosis, 3) for s in sts]))
        rows.append((f"Mean / DC ({unit})", [fmt_sig(s.mean * k, 4) for s in sts]))
        dom, vel, dba, spl = [], [], [], []
        for y in ys:
            nfft = int(min(dsp.next_pow2(len(y)) // 2 or 16, 32768))
            f, a, _ = dsp.welch(y - y.mean(), fs, nfft=max(16, nfft), win="hann")
            pk = dsp.find_peaks(f, a, 1, fmin=max(1.0, 2 * fs / max(16, nfft)), min_rel_db=0.0)
            dom.append(fmt_freq(pk[0][0], u["freq"] if u["freq"] != "Orders" else "Hz") if pk else DASH)
            if acc:
                lo, hi = self._vib_band(fs)
                kv = 1.0 / 25.4 if u["vel"] == "in/s" else 1.0
                vel.append(fmt_sig(dsp.band_rms(f, dsp.acc_to_vel_spectrum(f, a, lo, hi), lo, hi) * kv, 3))
            else:
                dba.append(f"{dsp.dba_from_spectrum(f, a):.1f}")
                spl.append(f"{dsp.db_spl(float(np.std(y))):.1f}")
        rows.append(("Dominant frequency", dom))
        if acc:
            lo, hi = self._vib_band(fs)
            rows.insert(0, (f"Velocity RMS {lo:g}-{hi:g} Hz ({u['vel']})", vel))
        else:
            rows.insert(0, ("Sound level (dB SPL)", spl))
            rows.insert(1, ("A-weighted (dB(A))", dba))
        self.plot.set_rows([n.upper() if n != "|a|" else n for n in names], rows)
        self.info.setText(f"{fs:,.0f} Hz  ·  {len(ys[0]) / fs:.2f} s analysed  ·  {len(ys[0]):,} samples")
        self._data_cache = {}


class StatsPanel(QtWidgets.QWidget):
    """Metric x channel table with a large first row."""

    def __init__(self) -> None:
        super().__init__()
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(4)
        self._cells: dict[tuple[int, int], QtWidgets.QLabel] = {}
        self._shape = (0, 0)

    def set_rows(self, columns: list[str], rows: list[tuple[str, list[str]]]) -> None:
        shape = (len(rows), len(columns))
        if shape != self._shape:
            while self.grid.count():
                it = self.grid.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            self._cells.clear()
            for j, cname in enumerate(columns):
                h = label(cname if len(columns) > 1 else "", "cardTitle")
                h.setAlignment(Qt.AlignmentFlag.AlignRight)
                self.grid.addWidget(h, 0, j + 1)
            for i, (name, _vals) in enumerate(rows):
                n = label(name, "muted")
                self.grid.addWidget(n, i + 1, 0)
                for j in range(len(columns)):
                    v = label(DASH, "kpiSmall" if i == 0 else "h3")
                    v.setAlignment(Qt.AlignmentFlag.AlignRight)
                    v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                    self.grid.addWidget(v, i + 1, j + 1)
                    self._cells[(i, j)] = v
            self.grid.setRowStretch(len(rows) + 1, 1)
            self.grid.setColumnStretch(0, 1)
            self._shape = shape
        for i, (_name, vals) in enumerate(rows):
            for j, val in enumerate(vals):
                cell = self._cells.get((i, j))
                if cell is not None and cell.text() != val:
                    cell.setText(val)


class ValuesPanel(QtWidgets.QWidget):
    """Device LIVE readings as a grid of label/value pairs."""

    FIELDS = [
        ("Temperature", lambda l, u: _fmt_temp(l.get("tempC"), u)),
        ("Humidity", lambda l, u: f"{l['humidity']:.0f} %RH" if is_num(l.get("humidity")) else DASH),
        ("Pressure", lambda l, u: f"{l['pressureHpa']:.1f} hPa" if is_num(l.get("pressureHpa")) else DASH),
        ("Battery", lambda l, u: (f"{l['battPct']} %  ({l['battV']:.2f} V)" if is_num(l.get("battV")) and l.get("battV")
                                  else DASH)),
        ("Tilt pitch / roll", lambda l, u: (f"{l['tiltPitch']:.1f}° / {l['tiltRoll']:.1f}°"
                                            if is_num(l.get("tiltPitch")) and is_num(l.get("tiltRoll")) else DASH)),
        ("Velocity (last analysis)", lambda l, u: _fmt_vel(l.get("velRms"), u) +
         (f"  zone {l['isoZoneName']}" if l.get("isoZoneName") else "")),
        ("Speed (last analysis)", lambda l, u: f"{l['rpm']:,.0f} RPM" if is_num(l.get("rpm")) else DASH),
        ("Ext mic dB(A)", lambda l, u: f"{l['xmicDbA']:.1f}" if is_num(l.get("xmicDbA")) else DASH),
        ("Onboard mic dB(A)", lambda l, u: f"{l['pdmDbA']:.1f}" if is_num(l.get("pdmDbA")) else DASH),
        ("Mode", lambda l, u: str(l.get("modeName") or DASH)),
    ]

    def __init__(self) -> None:
        super().__init__()
        g = QtWidgets.QGridLayout(self)
        g.setContentsMargins(4, 4, 4, 4)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(5)
        self.vals = []
        for i, (name, _fn) in enumerate(self.FIELDS):
            r, c = divmod(i, 2)
            g.addWidget(label(name, "small"), r * 2, c)
            v = label(DASH, "h3")
            g.addWidget(v, r * 2 + 1, c)
            self.vals.append(v)
        g.setRowStretch(len(self.FIELDS) + 2, 1)

    def set_live(self, live: dict | None, ctx) -> None:
        u = ctx.units()
        for (name, fn), v in zip(self.FIELDS, self.vals):
            try:
                v.setText(fn(live or {}, u) if live else DASH)
            except Exception:
                v.setText(DASH)


def _fmt_temp(c, u) -> str:
    from ...units import fmt_temp
    return fmt_temp(c, u.get("temp"))


def _fmt_vel(v, u) -> str:
    from ...units import fmt_vel
    return fmt_vel(v, u.get("vel"))


# =================================================================== view ===
class TestBenchView(View):
    view_id = "testbench"
    title = "Test Bench"
    subtitle = "Compose live and measured plots of any sensor"
    icon = "testbench"
    order = 45
    scrollable = False

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.hub = StreamHub(self.store)
        self.cards: list[PlotCard] = []
        self.columns = 2
        self.mode = "live"                 # live | measuring | measured
        self.live_on = True
        self.frozen = False
        self.recording: Recording | None = None
        self.reference: Recording | None = None
        self._ref_cache: dict = {}
        self.focus_sensor: str | None = None
        self._stream_task: asyncio.Future | None = None
        self._measure_task: asyncio.Future | None = None
        self._streaming_set: tuple = ()

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        outer.addLayout(self._build_header())
        outer.addWidget(self._build_toolbar())
        self.notice = label("", "small", wrap=True)
        self.notice.setTextFormat(Qt.TextFormat.RichText)
        self.notice.hide()
        outer.addWidget(self.notice)
        # card grid in its own scroll area
        self.grid_host = QtWidgets.QWidget()
        self.grid_host.setObjectName("viewPage")
        self.grid = QtWidgets.QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 4, 12)
        self.grid.setSpacing(12)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setObjectName("viewScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.grid_host)
        outer.addWidget(self.scroll, 1)
        self.empty = QtWidgets.QWidget()
        el = QtWidgets.QVBoxLayout(self.empty)
        el.addStretch(1)
        t = label("No plots yet. Add one with “+ Add plot” or start from a preset.", "muted")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(t)
        el.addStretch(1)

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_timer)
        self._sync_timer = QtCore.QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.setInterval(300)
        self._sync_timer.timeout.connect(self._sync_stream)
        self._save_timer = QtCore.QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self._save_layout)
        self._status_timer = QtCore.QTimer(self)
        self._status_timer.setInterval(1000)
        self._status_timer.timeout.connect(self._render_status)

        self.hub.recordingProgress.connect(self._on_rec_progress)
        self.hub.recordingDone.connect(self._on_rec_done)
        self.hub.recordingFailed.connect(self._on_rec_failed)
        self.store.stream.connect(lambda *_: self._render_status())
        self.store.connected.connect(lambda *_: self._on_connection())
        self.store.disconnected.connect(lambda *_: self._on_connection())
        self.store.deviceChanged.connect(lambda *_: self._on_connection())
        self.store.live.connect(self._on_live)
        self.store.settings.connect(self._on_dev_settings)
        self.ctx.prefs.changed.connect(self._on_pref)

        self._load_layout()
        self._render_status()

    # ------------------------------------------------------------- header ---
    def _build_header(self) -> QtWidgets.QLayout:
        h = QtWidgets.QHBoxLayout()
        h.setSpacing(10)
        h.addWidget(label(self.title, "viewTitle"), 0, Qt.AlignmentFlag.AlignBaseline)
        h.addWidget(label(self.subtitle, "viewSubtitle"), 0, Qt.AlignmentFlag.AlignBaseline)
        h.addStretch(1)
        self.chips = QtWidgets.QHBoxLayout()
        self.chips.setSpacing(6)
        h.addLayout(self.chips)
        return h

    def _build_toolbar(self) -> QtWidgets.QWidget:
        bar = Card(margins=10, spacing=6)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        # live / measure
        self.btn_live = button("Live", None, "play", "Stream every sensor used by a card and plot it continuously",
                               checkable=True, on_click=self._on_live_btn)
        self.btn_live.setChecked(True)
        self.btn_freeze = button("Freeze", "ghost", "pause", "Freeze the plots (the stream keeps running)",
                                 checkable=True, on_click=self._on_freeze)
        row.addWidget(self.btn_live)
        row.addWidget(self.btn_freeze)
        row.addSpacing(10)
        row.addWidget(label("Measure", "muted"))
        self.dur = QtWidgets.QDoubleSpinBox()
        self.dur.setRange(0.2, 300.0)
        self.dur.setDecimals(1)
        self.dur.setSingleStep(1.0)
        self.dur.setSuffix(" s")
        self.dur.setValue(float(self.ctx.prefs.get("testbench.duration", 5.0) or 5.0))
        self.dur.setToolTip("Seconds to record from every sensor used by a card")
        self.dur.valueChanged.connect(lambda v: self.ctx.prefs.set("testbench.duration", float(v)))
        row.addWidget(self.dur)
        self.btn_measure = button("Measure", "record", "record", "Record the chosen number of seconds, then plot the "
                                  "whole record in every card", on_click=self._on_measure)
        row.addWidget(self.btn_measure)
        self.btn_acq = button("Acquisition", None, "gear", "Sample rate, range and samples of each sensor, and the "
                              "running speed (1X) the orders and six bands use. The stream restarts with the new "
                              "values.", on_click=self._open_acquisition)
        row.addWidget(self.btn_acq)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setFixedWidth(140)
        self.progress.setTextVisible(False)
        self.progress.hide()
        row.addWidget(self.progress)
        self.btn_cancel = button("Cancel", "sm", on_click=self._cancel_measure)
        self.btn_cancel.hide()
        row.addWidget(self.btn_cancel)
        self.btn_back = button("Back to live", "primary", "play", on_click=self._back_to_live)
        self.btn_back.hide()
        row.addWidget(self.btn_back)
        self.rec_label = label("", "small")
        row.addWidget(self.rec_label)
        row.addStretch(1)
        # layout tools
        self.btn_add = QtWidgets.QToolButton()
        self.btn_add.setText("  Add plot")
        self.btn_add.setIcon(icons.icon("plus", theme.hex_color("accentInk"), 16))
        self.btn_add.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_add.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_add.setStyleSheet(f"QToolButton {{ background: {theme.hex_color('accent')}; color: "
                                   f"{theme.hex_color('accentInk')}; border: 1px solid {theme.hex_color('accent')}; "
                                   f"padding: 5px 12px; }}")
        self.add_menu = QtWidgets.QMenu(self)
        self._fill_add_menu()
        self.btn_add.setMenu(self.add_menu)
        row.addWidget(self.btn_add)
        self.btn_presets = QtWidgets.QToolButton()
        self.btn_presets.setText("Presets")
        self.btn_presets.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        pm = QtWidgets.QMenu(self)
        for i, (name, _c, _items) in enumerate(PRESETS):
            pm.addAction(name, lambda i=i: self._apply_preset(i))
        self.btn_presets.setMenu(pm)
        row.addWidget(self.btn_presets)
        row.addWidget(label("Columns", "small"))
        self.cb_cols = combo([("1", 1), ("2", 2), ("3", 3), ("4", 4)], self.columns, self._set_columns)
        row.addWidget(self.cb_cols)
        self.btn_export = QtWidgets.QToolButton()
        self.btn_export.setText("Export")
        self.btn_export.setIcon(icons.icon("download", theme.hex_color("text"), 16))
        self.btn_export.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_export.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.export_menu = QtWidgets.QMenu(self)
        self.export_menu.aboutToShow.connect(self._fill_export_menu)
        self.btn_export.setMenu(self.export_menu)
        row.addWidget(self.btn_export)
        bar.add(row)
        return bar

    def _fill_add_menu(self) -> None:
        m = self.add_menu
        m.clear()
        for s, sname in SENSORS:
            if s == "device":
                continue
            sub = m.addMenu(sname)
            for v, vname in VIEWS:
                if v == "bands" and not is_acc(s):
                    continue
                sub.addAction(vname, lambda s=s, v=v: self.add_card(default_config(s, v)))
        m.addSeparator()
        m.addAction("Device readings (temperature, battery, tilt ...)",
                    lambda: self.add_card(default_config("device", "values")))
        m.addSeparator()
        m.addAction("Remove all plots", self._clear_all)

    def on_theme(self) -> None:
        self.btn_add.setIcon(icons.icon("plus", theme.hex_color("accentInk"), 16))
        self.btn_add.setStyleSheet(f"QToolButton {{ background: {theme.hex_color('accent')}; color: "
                                   f"{theme.hex_color('accentInk')}; border: 1px solid {theme.hex_color('accent')}; "
                                   f"padding: 5px 12px; }}")
        self.btn_export.setIcon(icons.icon("download", theme.hex_color("text"), 16))
        self._rerender_all()

    # -------------------------------------------------------------- cards ---
    def add_card(self, cfg: dict, save: bool = True) -> PlotCard:
        card = PlotCard(self, cfg)
        card.changed.connect(self._on_card_changed)
        card.removeRequested.connect(self.remove_card)
        card.moveRequested.connect(self.move_card)
        card.duplicateRequested.connect(lambda c: self.add_card(dict(copy.deepcopy(c.cfg), id=uuid.uuid4().hex[:8])))
        card.focused.connect(self._on_card_focus)
        self.cards.append(card)
        self._reflow()
        if save:
            self._changed()
        self.card_rendered(card)
        return card

    def remove_card(self, card: PlotCard) -> None:
        if card in self.cards:
            self.cards.remove(card)
            self.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
            self._reflow()
            self._changed()

    def move_card(self, card: PlotCard, delta: int) -> None:
        i = self.cards.index(card)
        j = max(0, min(len(self.cards) - 1, i + delta))
        if i != j:
            self.cards[i], self.cards[j] = self.cards[j], self.cards[i]
            self._reflow()
            self._changed()

    def _clear_all(self) -> None:
        if self.cards and not self.ctx.confirm("Remove every plot from the Test Bench?", "Remove all", "Remove all",
                                               danger=True):
            return
        for c in list(self.cards):
            self.grid.removeWidget(c)
            c.hide()
            c.deleteLater()
        self.cards.clear()
        self._reflow()
        self._changed()

    def _apply_preset(self, i: int) -> None:
        if self.cards and not self.ctx.confirm(f"Replace the current plots with the preset “{PRESETS[i][0]}”?",
                                               "Apply preset", "Replace"):
            return
        cols, cfgs = preset_cards(i)
        for c in list(self.cards):
            self.grid.removeWidget(c)
            c.hide()
            c.deleteLater()
        self.cards.clear()
        self.columns = cols
        set_combo(self.cb_cols, cols)
        for cfg in cfgs:
            self.add_card(cfg, save=False)
        self._reflow()
        self._changed()

    def _set_columns(self, n) -> None:
        self.columns = int(n)
        self._reflow()
        self._changed()

    def _reflow(self) -> None:
        while self.grid.count():
            it = self.grid.takeAt(0)
            w = it.widget()
            if w is not None and w is not self.empty:
                w.setParent(self.grid_host)
        for r in range(self.grid.rowCount()):
            self.grid.setRowStretch(r, 0)
        cols = max(1, self.columns)
        if not self.cards:
            self.grid.addWidget(self.empty, 0, 0)
            self.empty.show()
            return
        self.empty.hide()
        for i, c in enumerate(self.cards):
            r, k = divmod(i, cols)
            self.grid.addWidget(c, r, k)
            c.show()
        for k in range(4):
            self.grid.setColumnStretch(k, 1 if k < cols else 0)
        rows = (len(self.cards) + cols - 1) // cols
        h = 420 if cols == 1 else 340 if rows <= 2 else 320
        for c in self.cards:
            c.base_min_h = h
            c.refit()

    def _on_card_changed(self, _card) -> None:
        self._changed()

    def _changed(self) -> None:
        self._save_timer.start()
        self._sync_timer.start()
        self._render_status()

    def _on_card_focus(self, card: PlotCard) -> None:
        if card.cfg["sensor"] in STREAM_SENSORS and self.focus_sensor != card.cfg["sensor"]:
            self.focus_sensor = card.cfg["sensor"]
            dev = self.connected_device
            if dev is not None and dev.stream_max < 2:
                self._sync_timer.start()

    def card_rendered(self, card: PlotCard) -> None:
        """Draw a card right away from what is there (after a config change)."""
        if self.mode == "measured" and self.recording is not None:
            card.show_recording(self.recording)
        else:
            card.refresh_live(self.hub, time.monotonic(), force=True)

    def _rerender_all(self) -> None:
        for c in self.cards:
            self.card_rendered(c)

    # ------------------------------------------------------------ layout ---
    def _load_layout(self) -> None:
        lay = self.ctx.prefs.get("testbench.layout")
        cfgs = []
        cols = 2
        if isinstance(lay, dict) and isinstance(lay.get("cards"), list):
            cols = int(lay.get("columns") or 2)
            old = int(lay.get("version") or 1) < LAYOUT_VERSION
            for c in lay["cards"]:
                if isinstance(c, dict) and c.get("sensor") in SENSOR_NAMES:
                    base = default_config(c["sensor"], c.get("view", "time"), c.get("channel"))
                    base.update({k: v for k, v in c.items() if k in base})
                    if old and base["view"] == "spectrum" and is_acc(base["sensor"]) and base["quantity"] == "vel":
                        base["quantity"] = "acc"     # layouts before v2: velocity was only the old default
                    cfgs.append(base)
        else:
            cols, cfgs = preset_cards(0)
        self.columns = max(1, min(4, cols))
        set_combo(self.cb_cols, self.columns)
        for cfg in cfgs:
            self.add_card(cfg, save=False)
        self._reflow()

    def _save_layout(self) -> None:
        self.ctx.prefs.set("testbench.layout", {"version": LAYOUT_VERSION, "columns": self.columns,
                                                "cards": [dict(c.cfg) for c in self.cards]})

    # ---------------------------------------------------------- streaming ---
    def needed_sensors(self) -> list[str]:
        want = {c.cfg["sensor"] for c in self.cards if c.cfg["sensor"] in STREAM_SENSORS}
        return [s for s in STREAM_SENSORS if s in want]

    def _present(self, dev) -> set[str]:
        sens = (dev.hello or {}).get("sensors") or {}
        out = set()
        for s in STREAM_SENSORS:
            info = sens.get(s)
            if info is None or info.get("present", True):
                out.add(s)
        return out

    def stream_target(self, dev) -> list[str]:
        want = [s for s in self.needed_sensors() if s in self._present(dev)]
        if dev.stream_max < 2 and len(want) > 1:
            pick = self.focus_sensor if self.focus_sensor in want else want[0]
            want = [pick]
        return want

    def _sync_stream(self) -> None:
        if self._stream_task is not None and not self._stream_task.done():
            self._sync_timer.start()
            return
        self._stream_task = self.run(self._sync_stream_async(), "Stream")

    async def _sync_stream_async(self) -> None:
        dev = self.connected_device
        if dev is None:
            self._render_status()
            return
        want_live = self.is_shown and self.live_on and self.mode == "live"
        if self.mode == "measuring":
            return
        target = self.stream_target(dev) if want_live else []
        cur = tuple(dev.streaming.names) if dev.streaming else ()
        restart, self._force_restart = getattr(self, "_force_restart", False), False
        if tuple(target) == cur and not (restart and cur):
            self._render_status()
            return
        if restart and cur and tuple(target) == cur:
            await dev.stop_stream()           # a rate / range changed: the stream takes settings when it starts
        if not target:
            if cur:
                await dev.stop_stream()
        else:
            info = await dev.start_stream(target)
            missing = [s for s in target if s not in info.sensors]
            if missing and info.multi:
                self.toast("Not streaming: " + ", ".join(SENSOR_LABEL.get(s, s) for s in missing), "warn")
        self._render_status()

    # settings that a running raw stream only picks up when it (re)starts
    STREAM_KEYS = frozenset({"adxl.en", "adxl.odr", "adxl.range", "imu.en", "imu.odr", "imu.range", "imu.gyro",
                             "imu.mag", "pdm.en", "pdm.rate", "pdm.gain", "xmic.en", "xmic.input", "xmic.rate",
                             "xmic.gain"})

    def _open_acquisition(self) -> None:
        from ..setup_panel import show_setup
        used = [s for s in ("adxl", "imu", "xmic", "pdm") if s in self.needed_sensors()] or ["adxl", "imu"]
        show_setup(self.ctx, self, tuple(used) + ("speed",), "Test Bench: acquisition")

    def _on_dev_settings(self, info: dict) -> None:
        dev = self.connected_device
        changed = set((info or {}).get("changed") or [])
        if dev is not None and dev.streaming is not None and changed & self.STREAM_KEYS:
            self._force_restart = True
            self._sync_timer.start()
            self.toast("Acquisition changed: the stream restarts with the new settings", "info")

    def _on_connection(self) -> None:
        self._render_status()
        dev = self.connected_device
        if dev is not None and self.is_shown:
            self._sync_timer.start()
        if dev is None and self.mode == "measuring":
            self.hub.cancel_recording()
            self._set_mode("live")

    # -------------------------------------------------------------- status ---
    def _chip(self, key: str, text: str, state: str, tip: str = "") -> None:
        ch = self._chips.get(key)
        if ch is None:
            ch = Chip(text, state, tip)
            self._chips[key] = ch
            self.chips.addWidget(ch)
        if ch.text() != text:
            ch.setText(text)
        if ch.property("variant") != state:
            ch.set_state(state)
        ch.setToolTip(tip)
        ch.show()
        self._chips_used.add(key)

    def _render_status(self) -> None:
        if not hasattr(self, "_chips"):
            self._chips: dict[str, Chip] = {}
        self._chips_used: set[str] = set()
        dev = self.store.device
        info = dev.streaming if dev is not None else None
        notice = ""
        if dev is None or not dev.is_connected:
            self._chip("_offline", "Not connected", "off")
            notice = ("Connect a MachineMedic (USB recommended for full-rate audio) or start the Demo. Every sensor "
                      "used by a card is streamed while this page is open.")
        else:
            needed = self.needed_sensors()
            present = self._present(dev)
            for s in needed:
                b = self.hub.buffer(s)
                ss = info.sensors.get(s) if info else None
                if s not in present:
                    self._chip(s, f"{_short(s)}: not fitted", "missing", f"{SENSOR_LABEL.get(s, s)} is not detected")
                elif ss is not None:
                    gaps = dev.stats.get("raw_gaps_by_sensor", {}).get(s, 0)
                    txt = f"{_short(s)} {ss.fs:,.0f} Hz" + (f" (1/{ss.decim})" if ss.decim > 1 else "")
                    if gaps:
                        txt += f" · {gaps} lost"
                    self._chip(s, txt, "on" if not gaps else "missing",
                               f"{SENSOR_LABEL.get(s, s)}: {ss.fs:.1f} Hz on this link (sensor {ss.fs_in:.1f} Hz), "
                               f"{ss.channels} channel(s); {b.seconds() if b else 0:.0f} s received; "
                               f"{gaps} chunk(s) lost")
                else:
                    self._chip(s, f"{_short(s)} idle", "off", f"{SENSOR_LABEL.get(s, s)} is not streaming")
            if dev.stream_max < 2 and len([s for s in needed if s in present]) > 1:
                cur = info.names[0] if info and info.names else (self.focus_sensor or needed[0])
                notice = (f"<b>Firmware {dev.firmware or '?'} streams one sensor at a time</b> (now: "
                          f"{SENSOR_LABEL.get(cur, cur)}). Click a card to stream its sensor, or flash firmware 1.3.0 "
                          f"to stream all of them together.")
            elif dev.kind == "ble" and info and any(x.decim > 1 for x in info.sensors.values()):
                notice = ("Bluetooth averages fast streams to fit its ~6 kB/s (see the rate on each chip). "
                          "Use USB for full-rate audio and accelerometer data.")
            elif not self.live_on and self.mode == "live":
                notice = "Live streaming is off. Press Live to stream, or Measure to record a few seconds."
        if notice:
            if self.notice.text() != notice:
                self.notice.setText(notice)
            self.notice.show()
        else:
            self.notice.hide()
        for key, ch in list(self._chips.items()):
            if key not in self._chips_used:
                self.chips.removeWidget(ch)
                ch.deleteLater()
                del self._chips[key]
        connected = dev is not None and dev.is_connected
        self.btn_measure.setEnabled(connected and self.mode != "measuring" and bool(self.needed_sensors()))
        for c in self.cards:
            s = c.cfg["sensor"]
            if s == "device":
                c.set_state("")
            elif self.mode == "measured":
                c.set_state("measured", "accent")
            elif not connected:
                c.set_state("")
            elif info and s in info.sensors:
                c.set_state("live" if not self.frozen else "frozen", "ok" if not self.frozen else "watch")
            elif dev is not None and s not in self._present(dev):
                c.set_state("not fitted", "alarm")
            else:
                c.set_state("not streaming", "muted")

    def _on_live(self, live: dict) -> None:
        if not self.is_shown:
            return
        for c in self.cards:
            if c.cfg["view"] == "values":
                c.refresh_live(self.hub, time.monotonic())

    def _on_pref(self, key: str, _v) -> None:
        if key.startswith("units."):
            self._rerender_all()

    def speed_hz(self) -> float | None:
        dev = self.store.device
        if dev is None:
            return None
        live = dev.live or {}
        if is_num(live.get("rpm")) and live["rpm"] > 0:
            return float(live["rpm"]) / 60.0
        rpm = dev.get_value("m.rpm")
        return float(rpm) / 60.0 if is_num(rpm) and rpm > 0 else None

    # -------------------------------------------------------------- timer ---
    def _on_timer(self) -> None:
        if self.mode != "live" or self.frozen or not self.is_shown:
            return
        now = time.monotonic()
        vis = self.scroll.viewport().rect()
        for c in self.cards:
            # skip cards scrolled out of view
            top_left = c.mapTo(self.scroll.viewport(), QtCore.QPoint(0, 0))
            r = QtCore.QRect(top_left, c.size())
            if not r.intersects(vis):
                continue
            c.refresh_live(self.hub, now)

    # --------------------------------------------------------- live / freeze ---
    def _on_live_btn(self) -> None:
        self.live_on = self.btn_live.isChecked()
        if self.mode == "measured" and self.live_on:
            self._back_to_live()
            return
        self._sync_timer.start()
        self._render_status()

    def _on_freeze(self) -> None:
        self.frozen = self.btn_freeze.isChecked()
        self._render_status()

    # ------------------------------------------------------------- measure ---
    def _on_measure(self) -> None:
        dev = self.connected_device
        if dev is None:
            self.toast("Connect a device first", "warn")
            return
        secs = float(self.dur.value())
        self._measure_task = self.run(self._measure(dev, secs), "Measurement failed")

    async def _measure(self, dev, secs: float) -> None:
        self._set_mode("measuring")
        try:
            target = self.stream_target(dev)
            if not target:
                raise ValueError("no sensor to record: add a card for a fitted sensor")
            cur = tuple(dev.streaming.names) if dev.streaming else ()
            if tuple(target) != cur:
                await dev.start_stream(target)
                await asyncio.sleep(0.5)            # skip the start-up transient of the sensors
            info = dev.streaming
            if info is None:
                raise ValueError("the device did not start streaming")
            fs = {s: v.fs for s, v in info.sensors.items()}
            self.hub.start_recording(secs, list(info.sensors), fs)
            deadline = time.monotonic() + secs * 1.5 + 6.0
            while self.hub.recording:
                await asyncio.sleep(0.1)
                if time.monotonic() > deadline:
                    self.hub.cancel_recording()
                    raise ValueError("no data arrived in time (is the link dropping chunks?)")
                if self.mode != "measuring":
                    return
        except Exception:
            if self.mode == "measuring":
                self._set_mode("live")
            raise

    def measure_shortcut(self) -> None:
        """Key M on this page: record N seconds (like the Measure button)."""
        if self.mode != "measuring" and self.btn_measure.isEnabled():
            self._on_measure()

    def _cancel_measure(self) -> None:
        self.hub.cancel_recording()
        if self._measure_task is not None and not self._measure_task.done():
            self._measure_task.cancel()
        self._set_mode("live")
        self._sync_timer.start()

    def _on_rec_progress(self, p: float) -> None:
        self.progress.setValue(int(p * 1000))

    def _on_rec_failed(self, msg: str) -> None:
        self.toast(msg, "error")
        self._set_mode("live")

    def _on_rec_done(self, rec: Recording) -> None:
        self.recording = rec
        self._set_mode("measured")
        for c in self.cards:
            c.show_recording(rec)
        parts = [f"{_short(s)} {r.duration:.2f} s @ {r.fs:,.0f} Hz" for s, r in rec.sensors.items()]
        gaps = rec.gaps
        self.rec_label.setText(f"Measurement {rec.label()}: " + ", ".join(parts) +
                               (f"  ·  {gaps} dropped chunk(s)" if gaps else ""))
        if gaps:
            self.toast(f"{gaps} chunk(s) were dropped by the link during the measurement. Use USB or fewer/slower "
                       f"sensors for a gapless record.", "warn")
        else:
            self.toast(f"Measured {rec.seconds:g} s from {len(rec.sensors)} sensor(s)", "ok")

    def _back_to_live(self) -> None:
        self.btn_live.setChecked(True)
        self.live_on = True
        self._set_mode("live")
        self._sync_timer.start()
        self._rerender_all()

    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        measuring = mode == "measuring"
        self.progress.setVisible(measuring)
        self.btn_cancel.setVisible(measuring)
        self.btn_back.setVisible(mode == "measured")
        self.rec_label.setVisible(mode == "measured")
        self.btn_measure.setEnabled(not measuring)
        self.btn_live.setEnabled(not measuring)
        if mode == "live":
            self.rec_label.setText("")
        self._render_status()
        if mode != "measuring":
            # live: (re)start the stream; measured: release it so the device resumes its own analysis
            self._sync_timer.start()

    # ----------------------------------------------------------- reference ---
    def reference_spectrum(self, card: PlotCard, fs: float):
        rec = self.reference
        if rec is None or card.cfg["view"] != "spectrum":
            return None
        r = rec.sensors.get(card.cfg["sensor"])
        if r is None or abs(r.fs - fs) > 1e-3 * fs:
            return None
        c = card.cfg
        key = (id(rec), c["sensor"], c["channel"], c["nfft"], c["win"], c.get("avg_mode"), c.get("quantity"),
               c.get("a_weight"), c.get("amp"), c.get("show_dc"), tuple(self.ctx.units().values()))
        hit = self._ref_cache.get(key)
        if hit is not None:
            return hit
        ys, _n, _c = card._channels(r.data)
        f, shown, *_rest = card.spectrum_pipeline(ys[:1], r.fs, live=False)
        if f.size == 0:
            return None
        out = (f, shown[0])
        self._ref_cache = {key: out}
        return out

    def _pin_reference(self) -> None:
        if self.recording is None:
            return
        self.reference = self.recording
        self._ref_cache = {}
        self.toast(f"Measurement {self.recording.label()} pinned as the reference (grey trace in spectra)", "ok")
        self._rerender_all()

    def _clear_reference(self) -> None:
        self.reference = None
        self._ref_cache = {}
        self._rerender_all()

    # -------------------------------------------------------------- export ---
    def _fill_export_menu(self) -> None:
        m = self.export_menu
        m.clear()
        has = self.recording is not None
        m.addAction("Save all plots as image (PNG) ...", self._export_png)
        m.addSeparator()
        for text, fn in (("Measurement as CSV (one file per sensor) ...", self._export_csv),
                         ("Microphones as WAV ...", self._export_wav),
                         ("Measurement as NumPy .npz ...", self._export_npz)):
            a = m.addAction(text, fn)
            a.setEnabled(has)
        m.addSeparator()
        a = m.addAction("Pin this measurement as reference", self._pin_reference)
        a.setEnabled(has)
        a = m.addAction("Clear the reference", self._clear_reference)
        a.setEnabled(self.reference is not None)
        if not has:
            m.addSeparator()
            hint = m.addAction("Measure first to export data")
            hint.setEnabled(False)

    def _export_png(self) -> None:
        path = self.ctx.save_path("Save Test Bench image", f"machinemedic-testbench-{file_stamp()}.png",
                                  "PNG image (*.png)")
        if path:
            ok = self.grid_host.grab().save(path)
            self.toast(f"Saved {os.path.basename(path)}" if ok else "Could not save the image", "ok" if ok else "error")

    def _export_csv(self) -> None:
        rec = self.recording
        if rec is None:
            return
        path = self.ctx.save_path("Export measurement (CSV)", f"machinemedic-{file_stamp(rec.started)}.csv", "CSV (*.csv)")
        if path:
            try:
                files = rec.save_csv(path)
                rec.save_meta(os.path.splitext(path)[0] + "_meta.json")
                self.toast(f"Saved {len(files)} CSV file(s) + metadata", "ok")
            except OSError as e:
                self.toast(f"Export failed: {e}", "error")

    def _export_wav(self) -> None:
        rec = self.recording
        if rec is None:
            return
        if not any(r.channels == 1 for r in rec.sensors.values()):
            self.toast("This measurement has no microphone data", "warn")
            return
        path = self.ctx.save_path("Export microphones (WAV)", f"machinemedic-{file_stamp(rec.started)}.wav",
                                  "WAV audio (*.wav)")
        if path:
            try:
                files = rec.save_wav(path)
                self.toast(f"Saved {len(files)} WAV file(s) (scale in the .json next to each)", "ok")
            except OSError as e:
                self.toast(f"Export failed: {e}", "error")

    def _export_npz(self) -> None:
        rec = self.recording
        if rec is None:
            return
        path = self.ctx.save_path("Export measurement (NumPy)", f"machinemedic-{file_stamp(rec.started)}.npz",
                                  "NumPy archive (*.npz)")
        if path:
            try:
                rec.save_npz(path)
                self.toast(f"Saved {os.path.basename(path)}", "ok")
            except OSError as e:
                self.toast(f"Export failed: {e}", "error")

    # ------------------------------------------------------------ lifecycle ---
    def on_show(self) -> None:
        self._timer.start()
        self._status_timer.start()
        self._sync_timer.start()
        self._render_status()
        if self.mode == "measured" and self.recording is not None:
            for c in self.cards:
                c.show_recording(self.recording)

    def on_hide(self) -> None:
        self._timer.stop()
        self._status_timer.stop()
        dev = self.connected_device
        if dev is not None and dev.streaming is not None and self.mode != "measuring":
            # the device pauses its own analysis while it streams: give it back
            self.run(dev.stop_stream())


def _short(s: str) -> str:
    return {"adxl": "ADXL", "imu": "IMU", "xmic": "Ext mic", "pdm": "PDM mic"}.get(s, s)


VIEW = TestBenchView
