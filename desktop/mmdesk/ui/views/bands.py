# SPDX-License-Identifier: MIT
"""Six Bands (order 25): the six-band method, a manual vibration analysis.

The velocity spectrum of an accelerometer axis is split into six bands relative to the running speed 1X (edges in
orders of 1X, settings ``band.e0`` .. ``band.e5``; band 6 runs up to ``vib.hi`` or 0.45 x the sample rate); which
band holds the energy points the analyst to a family of causes.  For the ADXL345, the onboard IMU or **both
accelerometers**, one axis or all three, the page has:

* the measurement on the page: **Measure** for a chosen **measurement time** (``fft.avg`` captures of n / rate
  seconds; the device averages their spectra), **Record** with its **interval** (``mon.gap``, the pause between two
  captures) and the progress of the running measurement;
* the **running speed (1X)** on the page: Auto (the device searches near the nominal RPM) or Manual (exactly that
  RPM). When a measurement has no 1X the page says where the device looked and offers the strongest line of the
  spectrum, or the pinned cursor, as 1X in one click (Speed mode Manual + that RPM); the bands of the measurement
  on screen follow at once;
* **both graphs side by side**: the band RMS bars (value on every bar) and the velocity spectrum with the bands
  shaded and each band's largest line labelled with its frequency AND amplitude (one spectrum per sensor with both
  accelerometers);
* the band table (range in orders and Hz, RMS, share, largest line, typical content as a reference), CSV export;
* the session history of each band's RMS over the captures;
* **every measurement setting** inline at the bottom (sensors, analysis, band edges, running speed, record interval:
  :class:`~mmdesk.ui.setup_panel.SetupPanel`).

Where the values come from: firmware 1.4.0 sends the bands of the last capture in FEATURES (``bands`` +
``axes.<a>.bands``).  A measurement of several captures (``fft.avg`` > 1) is evaluated here from the averaged
spectrum, and so is a capture the device found no 1X for once the speed is known, with the firmware's maths
(:mod:`mmdesk.bands`).  Over Bluetooth the device pushes only the ADXL345 Z spectrum after a capture: the page asks
for every other spectrum it shows after each analysis, and again when a pushed one did not arrive (lost frames).
Values arrive in mm/s and follow the ``units.vel`` preference.  Selections persist as ``bands.sensor``,
``bands.axis`` and ``bands.logx``.
"""
from __future__ import annotations

import csv
import os
import time
import traceback
from collections import OrderedDict

import numpy as np

from ... import bands as six
from ... import dsp
from ...proto import mp
from ...qt import Qt, QtCore, QtWidgets
from ...units import DASH, file_stamp, fmt_sig, is_num
from .. import theme
from ..base import View
from ..plots import ThemedPlot
from ..setup_panel import SetupPanel, rate_hz
from ..widgets import Banner, Card, ViewHeader, button, combo, label, set_combo
from . import _shared as S

SENSORS = [("adxl", "ADXL345 (mounted)"), ("imu", "Onboard IMU"), ("both", "Both accelerometers")]
SENSOR_SHORT = {"adxl": "ADXL345", "imu": "IMU"}
SENSOR_LONG = {"adxl": "ADXL345", "imu": "Onboard IMU"}
SENSOR_TOKENS = {"adxl": "series1", "imu": "series3"}          # the Test Bench's colours of the two sensors
AXES = [("z", "Z"), ("y", "Y"), ("x", "X"), ("all", "All axes")]
XSCALE = [("log", "Log frequency"), ("lin", "Linear frequency")]
VEL_UNITS = [("mm/s", "mm/s"), ("in/s", "in/s")]
AXIS_TOKENS = {"x": "series1", "y": "series2", "z": "series3"}      # colour follows the axis everywhere
HISTORY_MAX = 720
MAX_AVG = 16                  # fft.avg maximum (firmware): the longest Measure is 16 captures
RECHECK_S = 4.0               # a pushed spectrum missing this long after its FEATURES is asked for again
HINT_NOTE = ("Typical content is a reference for the analyst (where a cause usually puts its energy), not a "
             "diagnosis.")
SOURCE_TEXT = {
    "device": ("ok", "from the device (firmware band analysis)", "FEATURES carry the six bands (firmware 1.4.0)"),
    "averaged": ("ok", "from the averaged spectrum of the measurement",
                 "Measure of several captures: the bands of the spectrum the device averaged over the measurement "
                 "time, computed here with the firmware's maths"),
    "computed": ("info", "computed here from the spectrum",
                 "The device sent no bands for this capture (no 1X then, or firmware before 1.4.0): computed from "
                 "its acceleration spectrum with the same maths"),
}


class _NoWheelDSpin(QtWidgets.QDoubleSpinBox):
    """Ignores the mouse wheel unless focused: scrolling the page must not change the measurement time."""

    def wheelEvent(self, e) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class BandHistory(ThemedPlot):
    """Each band's RMS over the captures of this session: x = capture number, one line per band; the hover
    read-out lists all six values of the capture under the mouse."""

    _rows: list = []
    _empty = None

    def __init__(self, parent=None) -> None:
        super().__init__(parent, "Capture # (this session)", "mm/s RMS", hover=True, min_height=230)
        self._rows = []
        self._unit = "mm/s"
        self.plotItem.getViewBox().setMouseEnabled(x=True, y=False)
        for i, name in enumerate(six.BAND_NAMES):
            c = self.add_curve(name, i, 1.6)
            c.setSymbol("o")
            c.setSymbolSize(6)
        self._style_symbols()
        self.set_hover_format(self._hover)
        self._empty = label("The band values of every capture collect here.", "muted", wrap=True)
        self._empty.setParent(self)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._empty.show()

    def _style_symbols(self) -> None:
        for i, c in enumerate(self.curves):
            col = theme.series(i)
            c.setSymbolBrush(col)
            c.setSymbolPen(S.make_pen("panel", 1.5))

    def apply_theme(self) -> None:
        if getattr(self, "plotItem", None) is None:
            return
        super().apply_theme()
        if getattr(self, "curves", None):
            self._style_symbols()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if self._empty is not None:
            self._empty.setGeometry(self.rect().adjusted(40, 10, -10, -30))

    def sizeHint(self) -> QtCore.QSize:
        return S.plot_size_hint(self)

    def set_rows(self, rows: list[tuple[float, int, list]], unit: str) -> None:
        """rows: ``[(time, capture id, [six values in display units or None])]`` oldest first."""
        self._rows = list(rows)
        self._unit = unit
        self.set_labels(None, f"{unit} RMS")
        x = np.arange(1, len(rows) + 1, dtype=float)
        for i, c in enumerate(self.curves):
            y = np.array([r[2][i] if i < len(r[2]) and is_num(r[2][i]) else np.nan for r in rows], dtype=float)
            if y.size and np.isfinite(y).any():
                c.setData(x, y, connect="finite")
            else:
                c.setData([], [])
        has = bool(rows) and any(any(is_num(v) for v in r[2]) for r in rows)
        self._empty.setVisible(not has)
        ax = self.plotItem.getAxis("bottom")
        if len(rows) <= 24:
            ax.setTickSpacing(1, 1)                  # whole capture numbers
        else:
            ax.setTickSpacing()
        if has:
            fin = [v for r in rows for v in r[2] if is_num(v)]
            top = max(fin) if fin else 1.0
            vb = self.plotItem.getViewBox()
            vb.setXRange(0.5, max(1.5, len(rows) + 0.5), padding=0)
            vb.setYRange(0.0, (top if top > 0 else 1.0) * 1.15, padding=0)

    def _hover(self, x: float, _y: float) -> str:
        i = int(round(x)) - 1
        if not (0 <= i < len(self._rows)):
            return ""
        t, cid, vals = self._rows[i]
        parts = [f"{n} {fmt_sig(v, 3) if is_num(v) else DASH}" for n, v in zip(six.BAND_NAMES, vals)]
        when = time.strftime("%H:%M:%S", time.localtime(t)) if is_num(t) else ""
        return f"Capture {i + 1} (#{cid}) {when}\n" + " · ".join(parts) + f" {self._unit}"


class BandsView(View):
    view_id, title, subtitle, icon, order = "bands", "Six Bands", "Vibration in six bands of the running speed", \
        "bands", 25
    scrollable = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        p = ctx.prefs
        self.sensor = p.get("bands.sensor", "adxl")
        self.axis = p.get("bands.axis", "z")
        self.logx = bool(p.get("bands.logx", True))
        if self.sensor not in dict(SENSORS):
            self.sensor = "adxl"
        if self.axis not in dict(AXES):
            self.axis = "z"
        if self.sensor == "both" and self.axis == "all":
            self.axis = "z"
        self.requested: set[str] = set()
        self.hist: dict[str, OrderedDict] = {"adxl": OrderedDict(), "imu": OrderedDict()}
        self.model: dict = {}                 # the last rendered state (tests, CSV): see render_bands
        self._checks: dict[str, tuple] = {}   # slot -> (capture id, due): pushed spectra still to arrive
        self._strongest: tuple[float, float] | None = None    # (Hz, mm/s) when a measurement has no 1X

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 16)
        root.setSpacing(12)

        # ---- header --------------------------------------------------------------------
        self.header = ViewHeader("Six Bands", "Velocity in six bands relative to the running speed (1X)")
        self.btn_measure = button("Measure", "primary", on_click=self._on_measure,
                                  tip="Measure for the measurement time set below, then show the bands")
        self.btn_record = button("Record", None, checkable=True, on_click=self._on_record,
                                 tip="Measure again and again (with the record interval between captures); every "
                                     "capture adds a point to the session history")
        self.btn_csv = button("Export CSV", None, on_click=self._on_csv, tip="Save the band table as CSV")
        self.btn_settings = button("All settings ↓", None, on_click=self._goto_settings,
                                   tip="Every measurement setting of this page (bottom): sample rates, samples, "
                                       "ranges, window, averages, bands, running speed, record interval")
        for b in (self.btn_measure, self.btn_record, self.btn_csv, self.btn_settings):
            self.header.add(b)
        root.addWidget(self.header)

        # ---- controls: what, how long, 1X ---------------------------------------------------
        self.cb_sensor = combo(S.choices(SENSORS), self.sensor, self._on_sensor)
        self.cb_axis = combo(S.choices(AXES), self.axis, self._on_axis)
        self.cb_unit = combo(S.choices(VEL_UNITS), self._vel_pref(), self._on_unit)
        self.cb_x = combo(S.choices(XSCALE), "log" if self.logx else "lin", self._on_xscale)
        self.src_chip = S.DotChip(DASH, "off")
        panel = QtWidgets.QFrame()
        panel.setObjectName("card")
        pl = QtWidgets.QVBoxLayout(panel)
        pl.setContentsMargins(14, 10, 14, 12)
        pl.setSpacing(10)
        pl.addWidget(S.flow(S.field("Sensor", self.cb_sensor), S.field("Axis", self.cb_axis),
                            S.field("Velocity unit", self.cb_unit), S.field("Spectrum axis", self.cb_x),
                            self.src_chip))
        # measurement time (fft.avg captures) | record interval (mon.gap) | progress
        self.sp_time = _NoWheelDSpin()
        self.sp_time.setDecimals(2)
        self.sp_time.setRange(0.1, 3600.0)
        self.sp_time.setSuffix(" s")
        self.sp_time.setKeyboardTracking(False)
        self.sp_time.setMinimumWidth(110)
        self.sp_time.setToolTip("How long one Measure lasts. The device takes this many captures back to back and "
                                "averages their spectra (setting Averages, fft.avg, 1-16); one capture lasts "
                                "samples / sample rate.")
        self.sp_time.editingFinished.connect(self._on_time)
        self.time_note = label("", "small")
        self.f_gap = S.SettingField(ctx, "mon.gap", "Record interval (pause between captures)", min_width=120)
        # fixed sizes: the status changes with every LIVE frame and must not move the page (no wrapping, the
        # progress bar keeps its space while hidden)
        self.status = label("", "small")
        self.status.setWordWrap(False)
        self.status.setFixedWidth(400)
        self.prog = QtWidgets.QProgressBar()
        self.prog.setRange(0, 100)
        self.prog.setTextVisible(False)
        self.prog.setFixedHeight(6)
        self.prog.setFixedWidth(160)
        pol = self.prog.sizePolicy()
        pol.setRetainSizeWhenHidden(True)
        self.prog.setSizePolicy(pol)
        self.prog.hide()
        stat = QtWidgets.QWidget()
        sl = QtWidgets.QVBoxLayout(stat)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(3)
        sl.addWidget(label("Measurement", "small"))
        sl.addWidget(self.status)
        sl.addWidget(self.prog)
        time_box = QtWidgets.QWidget()
        tl = QtWidgets.QVBoxLayout(time_box)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(3)
        tl.addWidget(label("Measurement time", "small"))
        trow = QtWidgets.QHBoxLayout()
        trow.setSpacing(8)
        trow.addWidget(self.sp_time)
        trow.addWidget(self.time_note)
        tl.addLayout(trow)
        pl.addWidget(S.flow(time_box, self.f_gap, stat, spacing=24))
        # running speed (1X)
        self.f_speed = S.SettingField(ctx, "m.speed", "Running speed (1X)", min_width=110)
        self.f_rpm = S.SettingField(ctx, "m.rpm", "Shaft speed", min_width=130)
        self.f_tol = S.SettingField(ctx, "m.rpmtol", "Auto: search ±", min_width=90)
        self.rpm_hz = label("", "small")
        self.btn_use_line = button("Use the strongest line as 1X", None, on_click=self._use_strongest,
                                   tip="Speed mode Manual with the frequency of the strongest velocity line of this "
                                       "measurement as the shaft speed")
        self.btn_use_cursor = button("Use the cursor as 1X", None, on_click=self._use_cursor,
                                     tip="Click the 1X line in the spectrum first; Speed mode Manual with the "
                                         "cursor's frequency as the shaft speed")
        pl.addWidget(S.flow(self.f_speed, self.f_rpm, self.f_tol, self.rpm_hz, self.btn_use_line,
                            self.btn_use_cursor, spacing=12))
        self.speed_line = label("", "h3", wrap=True)
        self.speed_line.setTextFormat(Qt.TextFormat.PlainText)
        pl.addWidget(self.speed_line)
        self.speed_sub = label("", "small", wrap=True)
        pl.addWidget(self.speed_sub)
        root.addWidget(panel)
        self.warn = Banner(closable=False)
        root.addWidget(self.warn)

        # ---- the two graphs side by side ----------------------------------------------------------------
        self.card_chart = Card("Band RMS")
        self.summary = label("", "small", wrap=True)
        self.summary.setMinimumHeight(2 * self.summary.fontMetrics().lineSpacing() + 2)    # 1 or 2 lines: no jump
        self.card_chart.add(self.summary)
        self.legend = S.LegendRow()
        self.card_chart.add(self.legend)
        self.chart = S.GroupedBars(y_label="mm/s RMS", min_height=300, empty_text="Waiting for a measurement…")
        self.card_chart.add(self.chart, 1)
        self.card_spec = Card("Velocity spectrum with the six bands")
        self.spec_cap = label("", "small")
        self.card_spec.add(self.spec_cap)
        self.spec = S.SpecPlot(y_label="Velocity (mm/s RMS)", min_height=300, peak_labels=6, log_x=self.logx,
                               cursor_mode="single", empty_text="Waiting for a spectrum…")
        self.card_spec.add(self.spec, 1)
        self.spec2_cap = label("", "small")
        self.card_spec.add(self.spec2_cap)
        self.spec2 = S.SpecPlot(y_label="Velocity (mm/s RMS)", min_height=220, peak_labels=6, log_x=self.logx,
                                cursor_mode="single", empty_text="Waiting for a spectrum…")
        self.card_spec.add(self.spec2, 1)
        self.spec_note = S.note("Shaded: the six bands with their RMS; labelled: each band's largest line "
                                "(frequency and amplitude). Click a line to pin a cursor (then: Use the cursor as "
                                "1X), scroll to zoom, double-click to reset.")
        self.card_spec.add(self.spec_note)
        graphs = QtWidgets.QHBoxLayout()
        graphs.setSpacing(12)
        graphs.addWidget(self.card_chart, 1)
        graphs.addWidget(self.card_spec, 1)
        root.addLayout(graphs)

        # ---- band table -----------------------------------------------------------------------
        self.card_table = Card("Band table")
        self.table = S.ReadoutTable(max_visible_rows=24)
        self.table.setToolTip("Exact values per band; the largest line is the band's strongest line (its RMS from "
                              "the power of its bins, as the device computes it)")
        self.card_table.add(self.table)
        self.table_note = S.note(HINT_NOTE)
        self.card_table.add(self.table_note)
        root.addWidget(self.card_table)

        # ---- history ------------------------------------------------------------------------------
        self.card_hist = Card("Session history")
        self.hist_legend = S.LegendRow()
        self.hist_legend.set_items([(f"series{i + 1}", n) for i, n in enumerate(six.BAND_NAMES)])
        self.card_hist.add(self.hist_legend)
        self.history = BandHistory()
        self.card_hist.add(self.history, 1)
        self.hist_note = S.note("")
        self.card_hist.add(self.hist_note)
        root.addWidget(self.card_hist)

        # ---- every measurement setting ---------------------------------------------------------------
        self.card_setup = Card("All measurement settings")
        self.setup = SetupPanel(ctx, ("adxl", "imu", "analysis", "bands", "speed", "record"), columns=3)
        self.card_setup.add(self.setup)
        root.addWidget(self.card_setup)
        root.addStretch(1)

        # ---- wiring ------------------------------------------------------------------------------------
        self.redraw = S.Coalescer(self, [("bands", self.render_bands), ("history", self.render_history),
                                         ("status", self.render_status)])
        self._check_timer = QtCore.QTimer(self)
        self._check_timer.setInterval(1000)
        self._check_timer.timeout.connect(self._check_spectra)
        st = self.store
        st.features.connect(self._on_features)
        st.spectrum.connect(self._on_spectrum)
        st.live.connect(self._on_live)
        st.settings.connect(self._on_settings)
        st.schema.connect(self._on_settings)
        st.deviceChanged.connect(self._on_device_changed)
        for sig in (st.connected, st.disconnected, st.stateChanged):
            sig.connect(self._on_device)
        ctx.prefs.changed.connect(self._on_pref)
        self.setup.applied.connect(self._on_setup_applied)
        for f in (self.f_speed, self.f_rpm, self.f_tol, self.f_gap):
            f.applied.connect(self._on_setup_applied)
        for sp in (self.spec, self.spec2):
            sp.cursorsChanged.connect(self._on_cursor)
        self._sync_axis_choices()
        self.redraw.mark_all()

    # ------------------------------------------------------------------- lifecycle ---
    def on_show(self) -> None:
        set_combo(self.cb_unit, self._vel_pref())
        self.ensure()
        self.redraw.mark_all()
        self.redraw.now()

    def on_hide(self) -> None:
        self.redraw.stop()

    def on_theme(self) -> None:
        self.redraw.mark_all()

    # ------------------------------------------------------------------------ what ---
    def _vel_pref(self) -> str:
        return "in/s" if S.imperial(self.ctx) else "mm/s"

    def _sensors(self) -> list[str]:
        return ["adxl", "imu"] if self.sensor == "both" else [self.sensor]

    def _axes(self) -> list[str]:
        return ["x", "y", "z"] if self.axis == "all" else [self.axis]

    def _primary(self, sensor: str) -> str:
        d = self.ctx.device
        f = (getattr(d, "features", None) or {}).get(sensor) if d is not None else None
        a = (f or {}).get("primary") if isinstance(f, dict) else None
        return a if a in ("x", "y", "z") else "z"

    def _spec_axis(self, sensor: str | None = None) -> str:
        return self._primary(sensor or self._sensors()[0]) if self.axis == "all" else self.axis

    def _series(self) -> list[tuple[str, str]]:
        """(sensor, axis) of every bar series / table column group."""
        if self.sensor == "both":
            return [(s, self.axis if self.axis != "all" else "z") for s in ("adxl", "imu")]
        return [(self.sensor, a) for a in self._axes()]

    def _key(self, s: str, a: str) -> str:
        """model["bands"] key: the axis with one sensor (as before), sensor_axis with both."""
        return f"{s}_{a}" if self.sensor == "both" else a

    def _short(self, s: str, a: str) -> str:
        return f"{SENSOR_SHORT[s]} {a.upper()}" if self.sensor == "both" else a.upper()

    def _token(self, s: str, a: str) -> str:
        return SENSOR_TOKENS[s] if self.sensor == "both" else AXIS_TOKENS[a]

    def _slots(self, sensor: str | None = None) -> list[str]:
        """The spectra the page shows or computes from (every series, the plotted axis of every sensor)."""
        out = [f"{s}_{a}" for s, a in self._series()] + [f"{s}_{self._spec_axis(s)}" for s in self._sensors()]
        return [x for x in dict.fromkeys(out) if x in mp.SLOTS and (sensor is None or x.startswith(sensor + "_"))]

    # ------------------------------------------------------------------------ data ---
    def _bands_for(self, sensor: str, axis: str) -> tuple[list | None, str]:
        """The bands of one sensor axis and their source: 'device' (FEATURES), 'averaged' (a Measure of several
        captures: from the averaged spectrum) or 'computed' (from the spectrum: no bands in FEATURES)."""
        d = self.ctx.device
        if d is None:
            return None, ""
        try:
            spec = (getattr(d, "spectra", None) or {}).get(f"{sensor}_{axis}")
            if (spec is not None and getattr(spec, "kind_name", "acc") == "acc"
                    and int(getattr(spec, "averages", 1) or 1) > 1):
                feat = (getattr(d, "features", None) or {}).get(sensor)
                f1 = six.speed_hz(d, sensor) or (spec.speed_hz if is_num(spec.speed_hz) and spec.speed_hz > 0
                                                 else None)
                fs = feat.get("fs") if isinstance(feat, dict) and is_num(feat.get("fs")) else None
                return six.from_acc_spectrum(spec.freqs, spec.values, f1, d, fs=fs), "averaged"
            return six.for_axis(d, sensor, axis)
        except Exception:                 # a malformed frame must not take the page down
            traceback.print_exc()
            return None, ""

    def _link_open(self, d) -> bool:
        return bool(getattr(getattr(d, "link", None), "is_open", True))

    def ensure(self, force: bool = False) -> None:
        """Request the spectra the page needs that are missing or older than the sensor's last analysis."""
        d = self.ctx.connected_device
        if d is None or not self._link_open(d):
            return
        for slot in self._slots():
            sensor = slot.split("_")[0]
            have = (d.spectra or {}).get(slot)
            feat = (d.features or {}).get(sensor)
            cid = feat.get("cid") if isinstance(feat, dict) else None
            stale = have is None or (cid is not None and getattr(have, "capture_id", None) != cid)
            if not force and (not stale or slot in self.requested):
                continue
            self.requested.add(slot)
            self.run(S.quietly(d.request_spectrum(slot)))

    def _after_analysis(self, sensor: str, cid) -> None:
        """A new analysis of ``sensor``: fetch the spectra the page shows that this link is not sent by itself, and
        check later that the pushed ones arrived (Bluetooth can lose frames)."""
        d = self.ctx.connected_device
        if d is None or not self._link_open(d):
            return
        subs = set(getattr(d, "subs", None) or ())
        for slot in self._slots(sensor):
            self.requested.discard(slot)
            if "spec:" + slot in subs or "spec:all" in subs:
                self._checks[slot] = (cid, time.monotonic() + RECHECK_S)
            else:
                self.requested.add(slot)
                self.run(S.quietly(d.request_spectrum(slot)))
        if self._checks and not self._check_timer.isActive():
            self._check_timer.start()

    def _check_spectra(self) -> None:
        d = self.ctx.connected_device
        now = time.monotonic()
        for slot, (cid, due) in list(self._checks.items()):
            if now < due:
                continue
            del self._checks[slot]
            have = (d.spectra or {}).get(slot) if d is not None else None
            if d is not None and self._link_open(d) and (have is None or (cid is not None and
                                                                          getattr(have, "capture_id", None) != cid)):
                self.run(S.quietly(d.request_spectrum(slot)))
        if not self._checks:
            self._check_timer.stop()

    # --------------------------------------------------------------------- history ---
    def _hist_entry(self, sensor: str, cid, t: float) -> dict:
        h = self.hist.setdefault(sensor, OrderedDict())
        key = cid if cid is not None else f"t{t:.3f}"
        e = h.get(key)
        if e is None:
            e = {"t": t, "cid": cid, "axes": {}, "f1": None, "src": ""}
            h[key] = e
            while len(h) > HISTORY_MAX:
                h.popitem(last=False)
        return e

    def _on_features(self, obj: dict) -> None:
        src = (obj or {}).get("src")
        if src in ("adxl", "imu") and isinstance(obj.get("bands"), dict):
            e = self._hist_entry(src, obj.get("cid"), float(obj.get("receivedAt") or time.time()))
            if e["src"] != "averaged":
                e["src"] = "device"
                e["f1"] = obj["bands"].get("f1")
                for a in ("x", "y", "z"):
                    b = six.from_features(obj, a)
                    if b is not None:
                        e["axes"][a] = [x.rms for x in b]
            self.redraw.mark("history")
        if src in self._sensors():
            self._after_analysis(src, obj.get("cid"))
            self.redraw.mark("bands")

    def _on_spectrum(self, spec) -> None:
        name = getattr(spec, "slot_name", None) or ""
        sensor, _, axis = name.partition("_")
        if sensor not in ("adxl", "imu") or axis not in ("x", "y", "z") or getattr(spec, "kind_name", "acc") != "acc":
            return
        chk = self._checks.get(name)
        if chk is not None and (chk[0] is None or chk[0] == getattr(spec, "capture_id", None)):
            del self._checks[name]
        d = self.ctx.device
        feat = (getattr(d, "features", None) or {}).get(sensor) if d is not None else None
        averaged = int(getattr(spec, "averages", 1) or 1) > 1
        if averaged or not (isinstance(feat, dict) and isinstance(feat.get("bands"), dict)):
            try:                          # older firmware, or a Measure of several captures: computed here
                f1 = six.speed_hz(d, sensor) or (spec.speed_hz if is_num(spec.speed_hz) and spec.speed_hz > 0 else None)
                fs = feat.get("fs") if isinstance(feat, dict) and is_num(feat.get("fs")) else None
                b = six.from_acc_spectrum(spec.freqs, spec.values, f1, d, fs=fs)
            except Exception:
                traceback.print_exc()
                b = None
            if b is not None:
                e = self._hist_entry(sensor, getattr(spec, "capture_id", None),
                                     float(getattr(spec, "received_at", 0.0) or time.time()))
                e["src"] = "averaged" if averaged else (e["src"] or "computed")
                e["f1"] = f1
                e["axes"][axis] = [x.rms for x in b]
                self.redraw.mark("history")
        if sensor in self._sensors() and name in self._slots():
            self.redraw.mark("bands")

    def _on_live(self, _live: dict) -> None:
        self.redraw.mark("status")
        d = self.ctx.device
        feat = (getattr(d, "features", None) or {}).get(self._sensors()[0]) if d is not None else None
        if not isinstance(feat, dict) or not isinstance(feat.get("speed"), dict):
            self.redraw.mark("bands")         # the speed may come from LIVE: bands and the speed line follow

    def _on_settings(self, *_a) -> None:
        self.redraw.mark("bands", "status")

    def _on_setup_applied(self, _key: str) -> None:
        self.redraw.mark("bands", "status")

    def _on_device_changed(self, *_a) -> None:
        for h in self.hist.values():
            h.clear()
        self._checks.clear()
        self._on_device()

    def _on_device(self, *_a) -> None:
        self.requested.clear()
        self.redraw.mark_all()
        if self.is_shown:
            self.ensure()

    def _on_pref(self, key: str, _v) -> None:
        if str(key).startswith("units."):
            set_combo(self.cb_unit, self._vel_pref())
            self.redraw.mark_all()

    def _on_cursor(self) -> None:
        self._update_use_buttons()

    # -------------------------------------------------------------------- controls ---
    def _sync_axis_choices(self) -> None:
        """'All axes' is for one sensor; with both accelerometers the axis applies to each of them."""
        i = self.cb_axis.findData("all")
        if i >= 0:
            item = self.cb_axis.model().item(i)
            if item is not None:
                item.setEnabled(self.sensor != "both")

    def _on_sensor(self, v) -> None:
        self.sensor = v
        self.ctx.prefs.set("bands.sensor", v)
        if v == "both" and self.axis == "all":
            self.axis = "z"
            set_combo(self.cb_axis, "z")
            self.ctx.prefs.set("bands.axis", "z")
        self._sync_axis_choices()
        for sp in (self.spec, self.spec2):
            sp.clear_cursors()
            sp.reset_view()
        self.ensure()
        self.redraw.mark_all()

    def _on_axis(self, v) -> None:
        if self.sensor == "both" and v == "all":
            set_combo(self.cb_axis, self.axis)
            return
        self.axis = v
        self.ctx.prefs.set("bands.axis", v)
        self.ensure()
        self.redraw.mark_all()

    def _on_unit(self, v) -> None:
        self.ctx.prefs.set("units.vel", v)          # global preference: every view follows

    def _on_xscale(self, v) -> None:
        self.logx = v == "log"
        self.ctx.prefs.set("bands.logx", self.logx)
        for sp in (self.spec, self.spec2):
            sp.set_log_x(self.logx)
        self.redraw.mark("bands")

    def _live(self) -> dict:
        d = self.ctx.device
        return (getattr(d, "live", None) or {}) if d is not None else {}

    def _on_measure(self) -> None:
        n = int(S.setting_num(self.ctx, "fft.avg", 1) or 1)
        t_cap = self._capture_s()
        txt = (f"Measuring {n} × {t_cap:.2f} s = {n * t_cap:.1f} s" if t_cap and n > 1 else "Measurement started")
        S.device_action(self, lambda d: d.measure(), txt, "Measure failed", lambda _r: self.redraw.mark("status"))

    def _on_record(self) -> None:
        on = self._live().get("modeName") != "monitor"
        self.btn_record.setChecked(not on)          # the LIVE state decides, not the click
        S.device_action(self, lambda d: d.monitor(on), "Recording started" if on else "Recording stopped",
                        "Record failed", lambda _r: self.redraw.mark("status"))

    def _goto_settings(self) -> None:
        w = self.parentWidget()
        while w is not None and not isinstance(w, QtWidgets.QScrollArea):
            w = w.parentWidget()
        if isinstance(w, QtWidgets.QScrollArea):
            w.ensureWidgetVisible(self.card_setup, 0, 40)
            sb = w.verticalScrollBar()
            sb.setValue(min(sb.maximum(), self.card_setup.mapTo(w.widget(), QtCore.QPoint(0, 0)).y()))

    # ---------------------------------------------------------- measurement time ---
    def _capture_s(self) -> float | None:
        """Length of one capture: samples / sample rate (the longer of the two sensors with both)."""
        d = self.ctx.connected_device
        if d is None:
            return None
        out = []
        for s in self._sensors():
            fs = rate_hz(d, f"{s}.odr")
            try:
                n = float(d.get_value(f"{s}.n"))
            except (TypeError, ValueError):
                n = None
            if fs and n:
                out.append(n / fs)
        return max(out) if out else None

    def _on_time(self) -> None:
        d = self.ctx.connected_device
        t_cap = self._capture_s()
        if d is None or not t_cap:
            self.render_status()
            return
        want = float(self.sp_time.value())
        n = max(1, min(MAX_AVG, int(round(want / t_cap))))
        if want > MAX_AVG * t_cap * 1.02:
            self.toast(f"The longest Measure with these settings is {MAX_AVG} captures × {t_cap:.2f} s = "
                       f"{MAX_AVG * t_cap:.0f} s. Longer: more samples or a lower sample rate (All settings), or "
                       "Record.", "warn")
        if int(S.setting_num(self.ctx, "fft.avg", 1) or 1) != n:
            S.device_action(self, lambda dev: dev.set("fft.avg", n), None, "Could not set the measurement time",
                            lambda _r: self.redraw.mark("status", "bands"))
        else:
            self.render_status()

    # ------------------------------------------------------------------- running speed ---
    def _set_speed(self, f_hz: float, how: str) -> None:
        rpm = int(round(f_hz * 60.0))
        if rpm < 30:
            self.toast(f"{f_hz:.2f} Hz is below the slowest shaft speed (30 RPM).", "warn")
            return

        async def go(d):
            r = await d.set("m.rpm", rpm)
            if isinstance(r, dict) and r.get("ok") is False:
                return r
            return await d.set("m.speed", 1)

        S.device_action(self, go, f"1X = {f_hz:.2f} Hz ({rpm:,} RPM) from {how}: Speed mode Manual",
                        "Could not set the running speed", lambda _r: self.redraw.mark_all())

    def _use_strongest(self) -> None:
        if self._strongest is not None:
            self._set_speed(self._strongest[0], "the strongest line")

    def _cursor_hz(self) -> float | None:
        for sp in (self.spec, self.spec2):
            a = sp.cursor_state().get("a") if sp.isVisible() or sp is self.spec else None
            if is_num(a) and a > 0:
                return float(a)
        return None

    def _use_cursor(self) -> None:
        f = self._cursor_hz()
        if f:
            self._set_speed(f, "the cursor")
        else:
            self.toast("Click the 1X line in the spectrum first: the cursor marks it.", "info")

    def _update_use_buttons(self) -> None:
        connected = S.is_connected(self.ctx)
        s = self._strongest
        self.btn_use_line.setEnabled(connected and s is not None)
        self.btn_use_line.setText(f"Use the strongest line ({s[0]:.2f} Hz) as 1X" if s else
                                  "Use the strongest line as 1X")
        f = self._cursor_hz()
        self.btn_use_cursor.setEnabled(connected and f is not None)
        self.btn_use_cursor.setText(f"Use the cursor ({f:.2f} Hz) as 1X" if f else "Use the cursor as 1X")

    # -------------------------------------------------------------------- rendering ---
    def render_status(self) -> None:
        connected = S.is_connected(self.ctx)
        lv = self._live()
        mode = lv.get("modeName") if connected else None
        rec = mode == "monitor"
        self.btn_record.blockSignals(True)
        self.btn_record.setChecked(rec)
        self.btn_record.blockSignals(False)
        self.btn_record.setText("Stop recording" if rec else "Record")
        for b in (self.btn_measure, self.btn_record):
            b.setEnabled(connected)
        self.sp_time.setEnabled(connected)
        # measurement time = fft.avg captures of samples / rate
        t_cap = self._capture_s()
        n = int(S.setting_num(self.ctx, "fft.avg", 1) or 1)
        if t_cap:
            if not self.sp_time.hasFocus():
                self.sp_time.blockSignals(True)
                self.sp_time.setSingleStep(round(t_cap, 2))
                self.sp_time.setValue(n * t_cap)
                self.sp_time.blockSignals(False)
            self.time_note.setText(f"= {n} capture{'s' if n != 1 else ''} × {t_cap:.2f} s"
                                   + (", spectra averaged" if n > 1 else "") + f" (up to {MAX_AVG * t_cap:.0f} s)")
        else:
            self.time_note.setText("" if connected else S.NOT_CONNECTED)
        prog = lv.get("progress")
        pct = None
        if is_num(prog):
            pct = prog * 100.0 if prog <= 1.0 else float(prog)
            pct = max(0.0, min(100.0, pct))
        gap = S.setting_num(self.ctx, "mon.gap", 0) or 0
        if not connected:
            text = S.NOT_CONNECTED
        elif mode == "single":
            text = "Measuring" + (f"… {pct:.0f} %" if pct is not None else "…")
        elif rec:
            text = ("Recording: captures back to back" if gap <= 0 else
                    f"Recording: a capture, then {gap:g} s pause") + (f" · {pct:.0f} %" if pct is not None else "")
        elif mode == "stream":
            text = "The device is streaming (Test Bench): its own measurements are paused"
        elif mode in (None, "", "idle"):
            text = "Idle: press Measure (or Record)"
        else:
            text = f"Busy: {mode}"
        self.status.setText(text)
        self.status.setToolTip(text)
        busy = connected and mode in ("single", "monitor") and pct is not None
        self.prog.setVisible(bool(busy))
        if busy:
            self.prog.setValue(int(round(pct)))
        rpm = S.setting_num(self.ctx, "m.rpm", None)
        self.rpm_hz.setText(f"= {rpm / 60.0:.2f} Hz" if connected and is_num(rpm) and rpm > 0 else "")
        self.f_tol.setVisible(S.setting_index(self.ctx, "m.speed", 0) == 0)
        self._update_use_buttons()

    def _render_speed(self) -> dict:
        info = S.speed_info(self.ctx, self._sensors()[0])
        f1 = self.model.get("f1")
        if not info.get("hz") and is_num(f1):
            info = dict(info, hz=f1, rpm=f1 * 60.0, src="spectrum",
                        text=f"1X = {f1:.2f} Hz ({round(f1 * 60):,} RPM) · speed in the spectrum header")
        elif is_num(f1) and info.get("hz") and abs(info["hz"] - f1) > 0.02:
            info = dict(info, text=f"1X = {f1:.2f} Hz ({round(f1 * 60):,} RPM) · used for these bands; "
                                   f"latest speed {info['hz']:.2f} Hz")
        d = self.ctx.device
        if d is None or not S.is_connected(self.ctx):
            self.speed_line.setText("1X: " + DASH)
            self.speed_sub.setText(S.NOT_CONNECTED)
        else:
            self.speed_line.setText(info["text"] if info.get("hz") else "1X: no running speed")
            edges = six.edges_from(d)
            lo, hi = six.vel_band(d)
            top = None                    # where band 6 really ends: vib.hi, or 0.45 x the sample rate if lower
            for bl in (self.model.get("bands") or {}).values():
                if bl and len(bl) == 6 and is_num(bl[5].hi_hz):
                    top = float(bl[5].hi_hz)
                    break
            top_txt = (f"{top:,.0f} Hz (vib.hi {hi:,.0f} Hz, limited to 0.45 × the sample rate)"
                       if top is not None and top < hi - 0.5 else f"{hi:,.0f} Hz (vib.hi)")
            self.speed_sub.setText("Band edges " + " / ".join(six._ord(e) for e in edges) + "X of 1X · band 6 to "
                                   f"{top_txt} · velocity from {lo:g} Hz (vib.lo) · all of them under All settings")
        return info

    def _speed_why(self) -> str:
        """Why the device has no 1X: where Auto looked."""
        auto = S.setting_index(self.ctx, "m.speed", 0) == 0
        rpm = S.setting_num(self.ctx, "m.rpm", None)
        tol = S.setting_num(self.ctx, "m.rpmtol", 20.0) or 20.0
        if auto and is_num(rpm) and rpm > 0:
            lo, hi = rpm * (1 - tol / 100.0), rpm * (1 + tol / 100.0)
            return (f"In Speed mode Auto the device looks for 1X between {lo:,.0f} and {hi:,.0f} RPM "
                    f"({lo / 60:.1f}-{hi / 60:.1f} Hz: {rpm:,.0f} RPM ± {tol:g} %) and found no clear line there.")
        return "The device has no running speed for this measurement."

    def _find_strongest(self) -> None:
        """The strongest velocity line of the plotted spectrum (a 1X candidate when the device found none)."""
        self._strongest = None
        d = self.ctx.device
        if d is None:
            return
        s = self._sensors()[0]
        spec = (getattr(d, "spectra", None) or {}).get(f"{s}_{self._spec_axis(s)}")
        if spec is None or getattr(spec, "kind_name", "acc") != "acc" or len(spec.values) < 8:
            return
        lo, hi = S.vel_low(self.ctx), S.vel_high(self.ctx)
        feat = (getattr(d, "features", None) or {}).get(s)
        fs = feat.get("fs") if isinstance(feat, dict) and is_num(feat.get("fs")) else None
        if fs:
            hi = min(hi, six.TOP_FRAC * float(fs))
        vel = np.asarray(S.convert_spectrum(spec.values, spec.df, "vel", lo, hi), dtype=float)
        freqs = np.arange(len(vel)) * float(spec.df)
        try:
            pk = dsp.find_peaks(freqs, vel, 1, fmin=lo, fmax=hi, min_rel_db=0.0)
        except Exception:
            pk = []
        if pk and pk[0][0] > 0 and pk[0][1] > 0:
            self._strongest = (float(pk[0][0]), float(pk[0][1]))

    def render_bands(self) -> None:
        ctx = self.ctx
        d = ctx.device
        k, unit = S.display_factor(ctx, "vel")
        series = self._series()
        per: dict[tuple[str, str], tuple[list | None, str]] = {sa: self._bands_for(*sa) for sa in series}
        sources = {src for _b, src in per.values() if src}
        have = {sa: b for sa, (b, _s) in per.items() if b is not None and any(x.rms is not None for x in b)}
        f1 = None
        for sa in series:
            f1 = S.bands_f1(per[sa][0])
            if f1:
                break
        src = next((x for x in ("averaged", "device", "computed") if x in sources), "")
        self.model = {"sensor": self.sensor, "sensors": self._sensors(), "axes": self._axes(), "series": series,
                      "bands": {self._key(s, a): per[(s, a)][0] for s, a in series}, "source": src, "f1": f1,
                      "unit": unit, "k": k}
        info = self._render_speed()
        connected = d is not None and S.is_connected(ctx)
        feats = {s: (getattr(d, "features", None) or {}).get(s) if d is not None else None for s in self._sensors()}
        spectra = (getattr(d, "spectra", None) or {}) if d is not None else {}
        measured = any(isinstance(feats[s], dict) or any(f"{s}_{a}" in spectra for a in "xyz")
                       for s in self._sensors())
        no_speed = connected and measured and not have and not info.get("hz") and not f1
        self.model["no_speed"] = no_speed
        if no_speed:
            self._find_strongest()
        else:
            self._strongest = None
        self.model["strongest"] = self._strongest
        # warning without a speed: where the device looked, the strongest line, one-click fixes
        if no_speed:
            s = self._strongest
            msg = ("No running speed (1X), so no bands: they are defined in orders of 1X. " + self._speed_why()
                   + (f" The strongest line of this measurement is {s[0]:.2f} Hz ({s[0] * 60:,.0f} RPM)." if s else "")
                   + " Set the Running speed above (Manual + the shaft speed), use the strongest line, or click the "
                     "1X line in the spectrum and use the cursor.")
            acts = ([(f"Use {s[0]:.2f} Hz as 1X", self._use_strongest)] if s else [])
            if self._cursor_hz():
                acts.append(("Use the cursor as 1X", self._use_cursor))
            self.warn.show_message(S.esc(msg), "warn", "No speed", acts)
        else:
            self.warn.hide()
        # source chip
        if not connected:
            self.src_chip.set("Bands", "off", "no device")
        elif src in SOURCE_TEXT:
            state, txt, tip = SOURCE_TEXT[src]
            if src == "averaged":
                n = max((int(getattr(spectra.get(f"{s}_{a}"), "averages", 1) or 1) for s, a in series), default=1)
                txt = f"from the spectrum averaged over {n} captures"
            self.src_chip.set("Bands", state, txt, tip)
        else:
            self.src_chip.set("Bands", "off", "waiting for a measurement")
        # off sensors
        off = [SENSOR_LONG[s] for s in self._sensors() if connected and S.setting_raw(ctx, f"{s}.en") in ("0", "false")]
        self.model["off"] = off
        what = (" and ".join(SENSOR_SHORT[s] for s in self._sensors()) if self.sensor == "both"
                else dict(SENSORS)[self.sensor].split(" (")[0])
        ax_txt = "all axes" if self.axis == "all" else f"axis {self._series()[0][1].upper()}"
        self.card_chart.set_title(f"Band RMS · {what} · {ax_txt} ({unit} RMS)")
        self._render_chart(series, per, k, unit, connected, no_speed, off)
        self._render_table(series, per, k, unit, f1)
        self._render_spectra(k, unit, connected)
        self._update_use_buttons()

    def _render_chart(self, series, per, k, unit, connected, no_speed, off) -> None:
        names = list(six.BAND_NAMES)
        rows = []
        for s, a in series:
            b = per[(s, a)][0]
            vals = [(x.rms * k if is_num(x.rms) else None) for x in b] if b else [None] * 6
            lbl = f"{SENSOR_LONG[s]} {a.upper()}" if self.sensor == "both" else f"Axis {a.upper()}"
            rows.append((lbl, self._token(s, a), vals))
        self.chart.set_labels(None, f"{unit} RMS")
        if not connected:
            self.chart.set_empty_text(S.NOT_CONNECTED)
        elif no_speed:
            self.chart.set_empty_text("No running speed: the bands need 1X (see above)")
        else:
            self.chart.set_empty_text("Waiting for a measurement… press Measure")
        self.chart.set_groups(names, rows, lambda v: fmt_sig(v, 3))
        self.legend.set_items([(tok, name) for name, tok, _v in rows] if len(rows) > 1 else [])
        parts = []
        for s, a in series:
            b = per[(s, a)][0]
            if not b:
                continue
            tot = six.total_rms(b)
            dom = max((x for x in b if is_num(x.rms)), key=lambda x: x.rms, default=None)
            if tot is None:
                continue
            p = f"{self._short(s, a)}: total {fmt_sig(tot * k, 3)} {unit}"
            if dom is not None and is_num(dom.pct):
                p += f", largest {dom.name} ({dom.pct:.0f} %)"
            parts.append(p)
        d = self.ctx.device
        for s in self._sensors():
            feat = (getattr(d, "features", None) or {}).get(s) if d is not None else None
            if isinstance(feat, dict) and is_num(feat.get("overall")):
                parts.append(f"overall velocity{' ' + SENSOR_SHORT[s] if self.sensor == 'both' else ''} "
                             f"{fmt_sig(feat['overall'] * k, 3)} {unit}"
                             + (f" (ISO zone {feat['zone']})" if feat.get("zone") else ""))
        if off:
            parts.append(" and ".join(off) + (" is" if len(off) == 1 else " are") + " switched off: All settings ▸ "
                         "Enabled")
        self.summary.setText(" · ".join(parts) if parts else "The RMS of each band appears after a measurement.")

    def _freq_cell(self, hz) -> str:
        if not is_num(hz):
            return DASH
        if S.freq_mode(self.ctx) == "CPM":
            return f"{round(hz * 60):,}"
        return f"{hz:.1f}" if hz < 1000 else f"{hz:,.0f}"

    def _range_hz(self, b) -> str:
        if not (is_num(b.lo_hz) and is_num(b.hi_hz)):
            return DASH
        return f"{self._freq_cell(b.lo_hz)}–{self._freq_cell(b.hi_hz)}"

    def _render_table(self, series, per, k, unit, f1) -> None:
        fu = "CPM" if S.freq_mode(self.ctx) == "CPM" else "Hz"
        edges = list(six.edges_from(self.ctx.device)) if self.ctx.device is not None else list(six.DEFAULT_EDGES)
        ref = next((per[sa][0] for sa in series if per[sa][0]), None)
        geo = []                          # band geometry even without data (orders always; Hz with a speed)
        for i in range(6):
            if ref:
                b = ref[i]
                geo.append((b.range_label, self._range_hz(b)))
            else:
                lo = edges[i]
                hi = edges[i + 1] if i < 5 else None
                lbl = f"{six._ord(lo)}-{six._ord(hi)}X" if hi is not None else f">{six._ord(lo)}X"
                geo.append((lbl, DASH))
        rows, tips = [], []
        if len(series) == 1:
            b = per[series[0]][0]
            headers = ["Band", "Orders", f"Range ({fu})", f"RMS ({unit})", "% of total (energy)", f"Largest line ({fu})",
                       "Order", f"Amplitude ({unit})", "Typical content (reference)"]
            for i in range(6):
                x = b[i] if b else None
                rows.append([f"{i + 1} · {six.BAND_NAMES[i]}", geo[i][0], geo[i][1],
                             fmt_sig(x.rms * k, 3) if x is not None and is_num(x.rms) else DASH,
                             f"{x.pct:.1f} %" if x is not None and is_num(x.pct) else DASH,
                             self._freq_cell(x.peak_hz) if x is not None else DASH,
                             f"{x.peak_order(f1):.2f}X" if x is not None and x.peak_order(f1) is not None else DASH,
                             fmt_sig(x.peak_amp * k, 3) if x is not None and is_num(x.peak_amp) else DASH,
                             six.BAND_HINTS[i]])
                tips.append(six.BAND_HINTS[i])
            tot = six.total_rms(b) if b else None
            best = max((x for x in b or [] if is_num(x.peak_amp)), key=lambda x: x.peak_amp, default=None)
            rows.append(["Six-band total", f"{six._ord(edges[0])}X–vib.hi",
                         f"{self._freq_cell(b[0].lo_hz)}–{self._freq_cell(b[5].hi_hz)}" if b and is_num(b[0].lo_hz)
                         and is_num(b[5].hi_hz) else DASH,
                         fmt_sig(tot * k, 3) if is_num(tot) else DASH, "100 %" if is_num(tot) and tot > 0 else DASH,
                         self._freq_cell(best.peak_hz) if best else DASH,
                         f"{best.peak_order(f1):.2f}X" if best and best.peak_order(f1) is not None else DASH,
                         fmt_sig(best.peak_amp * k, 3) if best else DASH, "sqrt of the sum of the six band powers"])
            tips.append("Root-sum-square of the six bands: compare with the overall velocity")
            self.table.set_table(headers, rows, left_cols=(0, 1, 8), bold_rows=(6,), tips=tips,
                                 stretch=(8,), wrap_cols=(8,))
        else:
            headers = ["Band", "Orders", f"Range ({fu})"]
            for s, a in series:
                headers += [f"{self._short(s, a)} RMS ({unit})", f"{self._short(s, a)} %"]
            headers += [f"Largest line ({fu} · order · {unit})", "Typical content (reference)"]
            for i in range(6):
                row = [f"{i + 1} · {six.BAND_NAMES[i]}", geo[i][0], geo[i][1]]
                best, best_s = None, ""
                for s, a in series:
                    b = per[(s, a)][0]
                    x = b[i] if b else None
                    row += [fmt_sig(x.rms * k, 3) if x is not None and is_num(x.rms) else DASH,
                            f"{x.pct:.1f} %" if x is not None and is_num(x.pct) else DASH]
                    if x is not None and is_num(x.peak_amp) and (best is None or x.peak_amp > best.peak_amp):
                        best, best_s = x, self._short(s, a)
                if best is not None:
                    o = best.peak_order(f1)
                    row.append(f"{self._freq_cell(best.peak_hz)} · {f'{o:.2f}X' if o is not None else DASH} · "
                               f"{fmt_sig(best.peak_amp * k, 3)} ({best_s})")
                else:
                    row.append(DASH)
                row.append(six.BAND_HINTS[i])
                rows.append(row)
                tips.append(six.BAND_HINTS[i])
            tot_row = ["Six-band total", "", ""]
            for s, a in series:
                b = per[(s, a)][0]
                tot = six.total_rms(b) if b else None
                tot_row += [fmt_sig(tot * k, 3) if is_num(tot) else DASH, "100 %" if is_num(tot) and tot > 0 else DASH]
            tot_row += ["", "sqrt of the sum of the six band powers"]
            rows.append(tot_row)
            tips.append("Root-sum-square of the six bands per series")
            n = len(headers)
            self.table.set_table(headers, rows, left_cols=(0, 1, n - 1), bold_rows=(6,), tips=tips,
                                 stretch=(n - 1,), wrap_cols=(n - 1,))
        self.model["table"] = {"headers": [self.table.horizontalHeaderItem(c).text()
                                           for c in range(self.table.columnCount())],
                               "rows": rows}

    def _render_spectra(self, k: float, unit: str, connected: bool) -> None:
        sensors = self._sensors()
        both = len(sensors) > 1
        a0 = self._spec_axis(sensors[0])
        self.card_spec.set_title(("Velocity spectra with the six bands · " if both else
                                  "Velocity spectrum with the six bands · ")
                                 + (f"{SENSOR_LONG[sensors[0]]} · " if not both else "")
                                 + f"axis {a0.upper()}" + (" (primary)" if self.axis == "all" else ""))
        self.spec_cap.setVisible(both)
        self.spec2_cap.setVisible(both)
        self.spec2.setVisible(both)
        self.spec_cap.setText(SENSOR_LONG["adxl"] if both else "")
        self.spec2_cap.setText(SENSOR_LONG["imu"] if both else "")
        self.model["spectrum"] = self._render_spec_plot(self.spec, sensors[0], a0, k, unit, connected)
        if both:
            self.model["spectrum2"] = self._render_spec_plot(self.spec2, sensors[1], self._spec_axis(sensors[1]), k,
                                                             unit, connected)
        else:
            self.model["spectrum2"] = None

    def _render_spec_plot(self, plot, sensor: str, axis: str, k: float, unit: str, connected: bool) -> dict | None:
        ctx = self.ctx
        d = ctx.device
        slot = f"{sensor}_{axis}"
        s = (getattr(d, "spectra", None) or {}).get(slot) if d is not None else None
        if s is None or not len(getattr(s, "values", [])) or getattr(s, "kind_name", "acc") != "acc":
            plot.set_empty_text(f"No {SENSOR_LONG[sensor]} {axis.upper()} spectrum yet. Press Measure."
                                if connected else S.NOT_CONNECTED)
            plot.clear_data()
            return None
        lo, hi = S.vel_low(ctx), S.vel_high(ctx)
        vals = S.scaled(S.convert_spectrum(s.values, s.df, "vel", lo, hi), k)
        bands = (self.model.get("bands") or {}).get(self._key(sensor, axis))
        if bands is None:
            bands, _src = self._bands_for(sensor, axis)
        f1 = S.bands_f1(bands) or self.model.get("f1")
        if plot.log_x() != self.logx:
            plot.set_log_x(self.logx)
        nyq = float(s.df) * len(vals)
        lo_home = max(float(s.df), 0.7 * six.edges_from(d)[0] * f1) if f1 else max(float(s.df), 0.7 * lo)
        hi_home = min(nyq, bands[5].hi_hz) if bands and is_num(bands[5].hi_hz) else nyq
        plot.min_hz, plot.max_hz = (lo_home if self.logx else None), hi_home
        plot.set_freq_mode(S.freq_mode(ctx), f1 or S.speed_hz(ctx, s))
        plot.set_spectrum(s.df, vals, unit, y_label=f"Velocity ({unit} RMS)")
        plot.set_bands([(0.0, lo), (hi, nyq)])
        plot.set_band_overlay(S.band_overlay(bands, k, unit))
        if bands:
            plot.set_peak_list([(b.peak_hz, b.peak_amp * k) for b in bands
                                if is_num(b.peak_hz) and is_num(b.peak_amp)])
        else:
            plot.set_peak_list(None)              # no bands (no 1X yet): label the strongest lines to pick 1X from
        plot.set_markers([{"f": f1, "label": "1X", "color": "series1", "dash": None}] if f1 else [])
        plot.refresh_pinned()
        return {"slot": slot, "df": float(s.df), "vals": vals, "averages": int(getattr(s, "averages", 1) or 1),
                "cid": getattr(s, "capture_id", None)}

    def render_history(self) -> None:
        k, unit = S.display_factor(self.ctx, "vel")
        sensor = self._sensors()[0]
        a = self._spec_axis(sensor)
        h = self.hist.get(sensor) or {}
        rows = []
        for e in h.values():
            v = e["axes"].get(a)
            if v is None:
                continue
            rows.append((e["t"], e["cid"], [x * k if is_num(x) else None for x in v]))
        self.history.set_rows(rows, unit)
        self.card_hist.set_title(f"Session history · {SENSOR_LONG[sensor]} · axis {a.upper()}"
                                 + (" (primary)" if self.axis == "all" else "") + f" ({unit} RMS)")
        self.hist_note.setText(f"{len(rows)} capture{'s' if len(rows) != 1 else ''} this session; hover for all six "
                               "values of a capture. Kept while the page is hidden, cleared on a new connection."
                               if rows else "Each capture adds a point per band (Measure, or Record for a series "
                                            "with the record interval between captures).")

    # ------------------------------------------------------------------------- CSV ---
    def csv_rows(self) -> list[list]:
        """The band table of the shown series, one row per sensor axis and band (CSV)."""
        m = self.model or {}
        k, unit = m.get("k", 1.0), m.get("unit", "mm/s")
        f1 = m.get("f1")
        out = [["sensor", "axis", "band", "name", "lo_order", "hi_order", "lo_hz", "hi_hz", f"rms_{unit}",
                "pct_of_total", "peak_hz", "peak_order", f"peak_{unit}", "f1_hz", "source", "typical_content"]]

        def num(v, dec=6):
            return f"{float(v):.{dec}g}" if is_num(v) else ""

        for s, a in m.get("series") or []:
            b = (m.get("bands") or {}).get(f"{s}_{a}" if m.get("sensor") == "both" else a)
            for i in range(6):
                x = b[i] if b else None
                out.append([s, a, i + 1, six.BAND_NAMES[i],
                            num(x.lo_order) if x else "", num(x.hi_order) if x else "",
                            num(x.lo_hz) if x else "", num(x.hi_hz) if x else "",
                            num(x.rms * k if x and is_num(x.rms) else None), num(x.pct if x else None, 4),
                            num(x.peak_hz if x else None), num(x.peak_order(f1) if x else None, 4),
                            num(x.peak_amp * k if x and is_num(x.peak_amp) else None), num(f1),
                            m.get("source", ""), six.BAND_HINTS[i]])
        return out

    def _on_csv(self) -> None:
        rows = self.csv_rows()
        if len(rows) <= 1:
            self.toast("No band values to export yet.", "info")
            return
        name = f"machinemedic-bands-{self.sensor}-{self.axis}-{file_stamp()}.csv"
        path = self.ctx.save_path("Export the band table as CSV", name, "CSV files (*.csv);;All files (*.*)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh, lineterminator="\r\n")
                for r in rows:
                    w.writerow(r)
        except OSError as e:
            self.toast(f"Could not save the CSV: {e}", "error")
            return
        self.toast(f"Saved {os.path.basename(path)}", "ok")


VIEW = BandsView
