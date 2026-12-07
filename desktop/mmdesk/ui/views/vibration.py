# SPDX-License-Identifier: MIT
"""Vibration (order 20): the analyst's page (built for manual
analysis in 1.4.0).

* main spectrum of the ADXL345 / onboard IMU, one axis, as acceleration | velocity | displacement with RMS, peak
  or peak-to-peak detection (sine convention: peak = RMS x sqrt 2), linear or log amplitude, Hz | CPM | orders
  (the global ``units.freq`` preference), range limit, marker families: 1X..10X, bearing BPFO / BPFI / BSF /
  2xBSF / FTF (from the profile's bearing with the Bearings.h formulas), 2 x line frequency, gear mesh and blade
  pass; the machine data behind the markers (bearing, teeth, blades, poles, line frequency) is editable here;
* every labelled peak shows its frequency AND amplitude (the same numbers as the peak table);
* cursors with exact read-outs in a table under the plot: **Single** (frequency, CPM, order, amplitude, nearest
  marker), **Harmonic** (1X..10X of the cursor: frequency, amplitude, % and dB of the fundamental), **Sideband**
  (carrier +-1..+-5 x spacing: frequency, amplitude, dB re carrier; spacing from a second click, a number, 1X or
  2 x line frequency) and **Delta** (cursors A and B: frequencies, delta f in Hz / CPM / orders, amplitude ratio
  in dB); the table can be copied;
* a six-band overlay (the band ranges shaded with their velocity RMS, :mod:`mmdesk.bands`);
* peak table (firmware peaks for velocity, local maxima otherwise; click a row = a click on the spectrum at that
  peak), time waveform (selectable length), envelope spectrum with the bearing SNR chips, order amplitudes,
  per-axis velocity (with the axial-axis setting), spectrum waterfall;
* **Measurement setup…** opens the sensor / analysis / running-speed settings (sample rate, samples, range,
  window, averages, velocity and envelope bands, speed);
* spectra arrive as linear g per bin; velocity and displacement are derived here (v = a / 2 pi f) with the
  device's ``vib.lo`` / ``vib.hi`` band, so the same data feeds every quantity.  Missing spectra and the waveform
  are requested from the device when the page is shown (Refresh forces it).

Settings are remembered in the preferences (``vib.source``, ``vib.axis``, ``vib.quant``, ``vib.det``, ``vib.log``,
``vib.fmax``, ``vib.fam``, ``vib.peaks``, ``vib.cursor``, ``vib.bands``, ``vib.wpts``).
"""
from __future__ import annotations

import csv
import math
import os
from collections import deque

import numpy as np

from ... import bands as six
from ... import kb
from ...proto import mp
from ...qt import Qt, QtWidgets
from ...units import DASH, file_stamp, fmt_sig, is_num
from .. import theme
from ..base import View
from ..setup_panel import show_setup
from ..widgets import Card, ViewHeader, button, combo, label, set_combo
from . import _shared as S

SOURCES = [("adxl", "ADXL345 (mounted)"), ("imu", "Onboard IMU")]
AXES = [("z", "Z (radial)"), ("x", "X (axial)"), ("y", "Y (radial)")]
QUANT = [("vel", "Velocity"), ("acc", "Acceleration"), ("disp", "Displacement")]
DETECT = [("rms", "RMS"), ("pk", "Peak"), ("pp", "Peak-peak")]
DETECT_K = {"rms": (1.0, ""), "pk": (math.sqrt(2.0), " pk"), "pp": (2.0 * math.sqrt(2.0), " pk-pk")}
SCALE = [("lin", "Linear"), ("log", "Log")]
FREQ = [("Hz", "Hz"), ("CPM", "CPM"), ("Orders", "Orders")]
FMAX = [("0", "Full range"), ("100", "100 Hz"), ("250", "250 Hz"), ("500", "500 Hz"), ("1000", "1 kHz")]
PEAKS = [("0", "None"), ("3", "3"), ("5", "5"), ("8", "8"), ("12", "12")]
CURSORS = [("single", "Single"), ("harmonic", "Harmonic"), ("sideband", "Sideband"), ("delta", "Delta")]
WPTS = [("1024", "1,024"), ("2048", "2,048"), ("4096", "4,096"), ("0", "Full capture")]
FAMILIES = [("harm", "Harmonics 1X–10X", "series1"), ("brg", "Bearing", "series2"),
            ("line", "2× line freq", "series7"), ("mesh", "Gear / blade", "series6")]
FAMILY_TIPS = {"harm": "Needs the running speed", "brg": "Select a bearing under Machine data below",
               "line": "Needs the running speed", "mesh": "Set gear teeth or blades under Machine data below"}
CURSOR_HINTS = {
    "single": "Click the spectrum (or a peak in the table) to place the cursor; click it again to remove it.",
    "harmonic": "Click the fundamental: the table lists 1X..10X of the cursor frequency (largest bin within "
                "±(1 + n/2) bins of n × f).",
    "sideband": "Click the carrier, then a sideband (or type the spacing / use 1X or 2×LF); Shift+click picks the "
                "spacing again. Sidebands: the largest bin within ±(1 + |k|) bins of carrier ± k × spacing.",
    "delta": "Click cursor A, then cursor B (further clicks move B, Shift+click moves A); click a cursor to remove "
             "it.",
}
READOUT_HINT = "Hover the spectrum for a readout, click to place a cursor."
MARKER_FIELDS = [("m.brg", "Bearing"), ("m.brg.n", "Balls"), ("m.brg.d", "Ball dia."), ("m.brg.pd", "Pitch dia."),
                 ("m.brg.ang", "Contact angle"), ("m.teeth", "Gear teeth"), ("m.blades", "Blades / vanes"),
                 ("m.poles", "Motor poles"), ("m.line", "Line frequency")]
CUSTOM_BRG = ("m.brg.n", "m.brg.d", "m.brg.pd", "m.brg.ang")
WF_REF = 1e-5            # dB re 10 ug
LOCAL_HISTORY = 120


def _opt(p, key: str, default: str, choices: list) -> str:
    v = str(p.get(key, default))
    return v if v in dict(choices) else default


class VibrationView(View):
    view_id, title, subtitle, icon, order = "vibration", "Vibration", "Spectrum, cursors, waveform and bearing " \
        "analysis", "vibration", 20
    scrollable = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        p = ctx.prefs
        self.source = _opt(p, "vib.source", "adxl", SOURCES)
        self.axis = _opt(p, "vib.axis", "z", AXES)
        self.quant = _opt(p, "vib.quant", "vel", QUANT)
        self.det = _opt(p, "vib.det", "rms", DETECT)
        self.log = bool(p.get("vib.log", False))
        self.fmax = _opt(p, "vib.fmax", "500", FMAX)
        self.npeaks = _opt(p, "vib.peaks", "5", PEAKS)
        self.cursor_mode = _opt(p, "vib.cursor", "single", CURSORS)
        self.show_bands = bool(p.get("vib.bands", False))
        self.wpts = _opt(p, "vib.wpts", "2048", WPTS)
        fam = p.get("vib.fam", {})
        self.fam = {k: True for k, _l, _c in FAMILIES}
        if isinstance(fam, dict):
            self.fam.update({k: bool(v) for k, v in fam.items() if k in self.fam})
        self.requested: set[str] = set()
        self.current: dict | None = None
        self._local_hist: dict[str, deque] = {}
        self._readout: dict = {}

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 16)
        root.setSpacing(12)
        self.header = ViewHeader("Vibration", "Spectrum, cursors, waveform and bearing analysis")
        self.btn_setup = button("Measurement setup…", None, on_click=self._on_setup,
                                tip="Sample rate, samples (resolution), range, window, averages, velocity and envelope "
                                    "bands, running speed")
        self.header.add(self.btn_setup)
        root.addWidget(self.header)

        # ---- controls ------------------------------------------------------------
        self.cb_source = combo(S.choices(SOURCES), self.source, self._on_source)
        self.cb_axis = combo(S.choices(AXES), self.axis, self._on_axis)
        self.cb_quant = combo(S.choices(QUANT), self.quant, self._on_quant)
        self.cb_det = combo(S.choices(DETECT), self.det, self._on_det)
        self.cb_det.setToolTip("Amplitude detection of every spectrum value, label, cursor and peak: RMS, peak "
                               "(RMS × √2) or peak-to-peak (RMS × 2√2), sine convention")
        self.cb_scale = combo(S.choices(SCALE), "log" if self.log else "lin", self._on_scale)
        self.cb_freq = combo(S.choices(FREQ), S.freq_mode(ctx), self._on_freq)
        self.cb_fmax = combo(S.choices(FMAX), self.fmax, self._on_fmax)
        self.cb_peaks = combo(S.choices(PEAKS), self.npeaks, self._on_peaks)
        self.cb_peaks.setToolTip("How many peaks get a label with frequency and amplitude")
        self.fam_btns: dict[str, QtWidgets.QPushButton] = {}
        items = [S.field("Sensor", self.cb_source), S.field("Axis", self.cb_axis), S.field("Quantity", self.cb_quant),
                 S.field("Detection", self.cb_det), S.field("Amplitude", self.cb_scale),
                 S.field("Frequency", self.cb_freq), S.field("Range", self.cb_fmax),
                 S.field("Peak labels", self.cb_peaks)]
        for key, text, tok in FAMILIES:
            b = button(text, "sm", checkable=True)
            b.setChecked(self.fam[key])
            b.setIcon(S.swatch_icon(tok))
            b.toggled.connect(lambda on, k=key: self._on_family(k, on))
            self.fam_btns[key] = b
            items.append(b)
        self.btn_bands = button("Six bands", "sm", checkable=True,
                                tip="Shade the six bands (orders of 1X) on the spectrum with their velocity RMS")
        self.btn_bands.setChecked(self.show_bands)
        self.btn_bands.toggled.connect(self._on_bands_toggle)
        items.append(self.btn_bands)
        panel = QtWidgets.QFrame()
        panel.setObjectName("card")
        pl = QtWidgets.QHBoxLayout(panel)
        pl.setContentsMargins(14, 10, 14, 12)
        pl.setSpacing(12)
        pl.addWidget(S.flow(*items), 1)
        btns = QtWidgets.QHBoxLayout()
        btns.setSpacing(6)
        btns.addWidget(button("Measure", "primary", tip="One capture and analysis now", on_click=self._on_measure))
        btns.addWidget(button("Refresh", None, tip="Request the spectra and the waveform again",
                              on_click=self._on_refresh))
        btns.addWidget(button("Reset zoom", None, on_click=self._on_reset_zoom))
        btns.addWidget(button("CSV", None, tip="Export the displayed spectrum", on_click=self._on_csv))
        pl.addLayout(btns)
        pl.setAlignment(btns, Qt.AlignmentFlag.AlignBottom)
        root.addWidget(panel)

        # ---- main spectrum -----------------------------------------------------------
        self.card_main = Card("Spectrum")
        self.main = S.SpecPlot(y_label="Velocity (mm/s RMS)", log_y=self.log, min_height=380,
                               peak_labels=int(self.npeaks), cursor_mode=self.cursor_mode,
                               max_hz=None if self.fmax == "0" else float(self.fmax))
        self.main.cursorInfo.connect(self._on_cursor)
        self.main.cursorsChanged.connect(self._render_cursor_table)
        self.main.spacingPicked.connect(self._on_spacing_picked)
        self.card_main.add(self.main, 1)
        self.readout = label(READOUT_HINT, "mono")
        self.readout.setTextFormat(Qt.TextFormat.RichText)
        self.card_main.add(self.readout)
        # cursor tools
        self.cb_cursor = combo(S.choices(CURSORS), self.cursor_mode, self._on_cursor_mode)
        self.sp_spacing = S._NoWheelDSpin()
        self.sp_spacing.setDecimals(3)
        self.sp_spacing.setRange(0.0, 100000.0)
        self.sp_spacing.setSuffix(" Hz")
        self.sp_spacing.setSpecialValueText("click")
        self.sp_spacing.setKeyboardTracking(False)
        self.sp_spacing.setToolTip("Sideband spacing (Hz); 0 = the next click after the carrier sets it")
        self.sp_spacing.valueChanged.connect(self._on_spacing_edit)
        self.btn_sp_1x = button("1X", "sm", tip="Spacing = running speed", on_click=self._spacing_1x)
        self.btn_sp_lf = button("2×LF", "sm", tip="Spacing = 2 × line frequency", on_click=self._spacing_2lf)
        self.btn_sp_pick = button("Pick by click", "sm", tip="Clear the spacing: the next click after the carrier "
                                                             "sets it", on_click=self._spacing_pick)
        self.sb_box = QtWidgets.QWidget()
        sbl = QtWidgets.QHBoxLayout(self.sb_box)
        sbl.setContentsMargins(0, 0, 0, 0)
        sbl.setSpacing(6)
        sbl.addWidget(label("Spacing", "small"))
        sbl.addWidget(self.sp_spacing)
        for b in (self.btn_sp_1x, self.btn_sp_lf, self.btn_sp_pick):
            sbl.addWidget(b)
        self.btn_clear = button("Clear cursors", "sm", on_click=self._on_clear_cursors)
        self.btn_copy = button("Copy read-out", "sm", tip="Copy the read-out table (tab separated)",
                               on_click=self._on_copy_readout)
        tools = QtWidgets.QHBoxLayout()
        tools.setSpacing(8)
        tools.addWidget(label("Cursor", "small"))
        tools.addWidget(self.cb_cursor)
        tools.addWidget(self.sb_box)
        tools.addStretch(1)
        tools.addWidget(self.btn_clear)
        tools.addWidget(self.btn_copy)
        self.card_main.add(tools)
        self.cursor_hint = S.note(CURSOR_HINTS[self.cursor_mode])
        self.card_main.add(self.cursor_hint)
        self.cursor_table = S.ReadoutTable(max_visible_rows=12)
        self.card_main.add(self.cursor_table)
        self.cursor_caption = S.note("")
        self.card_main.add(self.cursor_caption)
        self.marker_note = S.note("")
        self.card_main.add(self.marker_note)
        # machine data behind the markers
        self.mk_toggle = S.LinkToggle("Machine data for the markers (bearing, gear, blades, poles, line frequency)")
        self.mk_toggle.toggled.connect(self._on_mk_toggle)
        self.card_main.add(self.mk_toggle)
        self.mk_fields = {k: S.SettingField(ctx, k, t, min_width=110 if k != "m.brg" else 170) for k, t in MARKER_FIELDS}
        for f in self.mk_fields.values():
            f.applied.connect(lambda _k: self.redraw.mark("markers", "envelope"))
        self.mk_box = S.flow(*self.mk_fields.values(), spacing=10)
        self.mk_box.setVisible(False)
        self.card_main.add(self.mk_box)
        root.addWidget(self.card_main)
        self.sb_box.setVisible(self.cursor_mode == "sideband")
        self.cursor_table.hide()

        # ---- peaks | waveform -------------------------------------------------------------
        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(12)
        self.card_peaks = Card("Peaks")
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setToolTip("Click a row: a cursor click at that peak (by the cursor mode)")
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(True)
        for c in range(4):
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.cellClicked.connect(self._on_peak_clicked)
        self.card_peaks.add(self.table)
        self.peaks_empty = label("No peaks yet", "muted")
        self.peaks_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.peaks_empty.setMinimumHeight(80)
        self.card_peaks.add(self.peaks_empty)
        self.card_peaks.body.addStretch(1)
        self._peaks: list[tuple] = []
        self.card_wave = Card("Waveform")
        self.wave = S.WavePlot(y_label="Acceleration (g)", min_height=240, series=0, empty_text="No waveform yet")
        self.card_wave.add(self.wave, 1)
        self.cb_wpts = combo(S.choices(WPTS), self.wpts, self._on_wpts)
        self.cb_wpts.setToolTip("Waveform length to request (the device averages longer captures down to it)")
        wb = QtWidgets.QHBoxLayout()
        wb.addWidget(button("Capture waveform", "sm", tip="Request the time waveform of this sensor and axis",
                            on_click=lambda: self.request_wave(True)))
        wb.addWidget(label("Points", "small"))
        wb.addWidget(self.cb_wpts)
        wb.addStretch(1)
        self.wave_info = label("", "small")
        wb.addWidget(self.wave_info)
        self.card_wave.add(wb)
        row1.addWidget(self.card_peaks, 1)
        row1.addWidget(self.card_wave, 1)
        root.addLayout(row1)

        # ---- envelope | orders ---------------------------------------------------------------
        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(12)
        self.card_env = Card("Envelope spectrum (bearing demodulation)")
        self.card_env.add_header_widget(button("Envelope band…", "sm", tip="Envelope band-pass (enva.lo / enva.hi) "
                                                                         "and the other analysis settings",
                                               on_click=self._on_env_setup))
        self.env = S.SpecPlot(y_label="Envelope (g)", min_height=240, series=3, peak_labels=3, max_hz=500,
                              empty_text="No envelope spectrum yet")
        self.card_env.add(self.env, 1)
        self.env_chips = S.flow(spacing=6)
        self.card_env.add(self.env_chips)
        self.env_note = S.note("Band-pass, rectify, low-pass. Bearing defects show as peaks at BPFO / BPFI / 2×BSF "
                               "and their harmonics even when the raw spectrum is buried.")
        self.card_env.add(self.env_note)
        self.card_orders = Card("Order amplitudes (velocity, mm/s RMS)")
        self.orders = S.BarChart(y_label="mm/s RMS", min_height=240, empty_text="Order amplitudes appear after a "
                                                                                 "measurement")
        self.card_orders.add(self.orders, 1)
        row2.addWidget(self.card_env, 1)
        row2.addWidget(self.card_orders, 1)
        root.addLayout(row2)

        # ---- per-axis | waterfall -----------------------------------------------------------------
        row3 = QtWidgets.QHBoxLayout()
        row3.setSpacing(12)
        self.card_axes = Card("Per-axis velocity RMS")
        self.axial_field = S.SettingField(ctx, "m.axial", "Axial axis", vertical=False, min_width=90)
        self.axial_field.applied.connect(lambda _k: self.redraw.mark("bars"))
        self.card_axes.add_header_widget(self.axial_field)
        self.axes = S.BarChart(y_label="mm/s RMS", min_height=240, empty_text="Per-axis levels appear after a "
                                                                              "measurement")
        self.card_axes.add(self.axes, 1)
        self.card_wf = Card("Waterfall")
        self.wf = S.Waterfall(min_height=260)
        self.card_wf.add(self.wf, 1)
        self.wf_note = S.note("")
        self.card_wf.add(self.wf_note)
        row3.addWidget(self.card_axes, 1)
        row3.addWidget(self.card_wf, 1)
        root.addLayout(row3)
        root.addStretch(1)

        # ---- wiring --------------------------------------------------------------------------------
        self.redraw = S.Coalescer(self, [("spectrum", self.render_spectrum), ("markers", self.render_markers),
                                         ("peaks", self.render_peaks), ("envelope", self.render_envelope),
                                         ("wave", self.render_wave), ("bars", self.render_bars),
                                         ("waterfall", self.render_waterfall)])
        st = self.store
        st.spectrum.connect(self._on_spectrum)
        st.features.connect(self._on_features)
        st.waveform.connect(self._on_waveform)
        st.settings.connect(self._on_settings)
        st.schema.connect(lambda *_: self.redraw.mark("spectrum", "envelope"))
        st.deviceChanged.connect(self._on_device_changed)
        for sig in (st.connected, st.disconnected, st.stateChanged):
            sig.connect(self._on_device)
        ctx.prefs.changed.connect(self._on_pref)
        self.redraw.mark_all()

    # ------------------------------------------------------------------- lifecycle ---
    def on_show(self) -> None:
        set_combo(self.cb_freq, S.freq_mode(self.ctx))
        self.ensure()
        self._refresh_spectra()
        self.redraw.now()

    def _refresh_spectra(self) -> None:
        """Spectra this link is not pushed (Bluetooth: IMU, X / Y axes) are fetched again after every analysis."""
        d = self.ctx.device
        feat = (getattr(d, "features", None) or {}).get(self.source) if d is not None else None
        S.refresh_spectra(self, [self._slot(), self._env_slot()], feat.get("cid") if isinstance(feat, dict) else None,
                          missing=False)

    def on_hide(self) -> None:
        self.redraw.stop()

    def on_theme(self) -> None:
        for key, _t, tok in FAMILIES:
            self.fam_btns[key].setIcon(S.swatch_icon(tok))
        self.redraw.mark_all()

    # --------------------------------------------------------------------- data ---
    def _dev(self):
        return self.ctx.device

    def _slot(self) -> str:
        return f"{self.source}_{self.axis}"

    def _env_slot(self) -> str:
        return f"{self.source}_env"

    def _spec(self, name: str):
        d = self._dev()
        return (getattr(d, "spectra", None) or {}).get(name) if d is not None else None

    def _features(self) -> dict | None:
        d = self._dev()
        f = (getattr(d, "features", None) or {}).get(self.source) if d is not None else None
        return f if isinstance(f, dict) else None

    def _axis_features(self, axis: str | None = None) -> dict | None:
        f = self._features()
        ax = (f or {}).get("axes") or {}
        a = ax.get(axis or self.axis) if isinstance(ax, dict) else None
        return a if isinstance(a, dict) else None

    def _det(self) -> tuple[float, str]:
        return DETECT_K.get(self.det, (1.0, ""))

    def ensure(self, force: bool = False) -> None:
        """Request the spectra (and the waveform) this page shows when the device has not sent them yet."""
        d = self.ctx.connected_device
        if d is None:
            return
        for s in (self._slot(), self._env_slot()):
            if s not in mp.SLOTS:
                continue
            if not force and (s in (d.spectra or {}) or s in self.requested):
                continue
            self.requested.add(s)
            self.run(S.quietly(d.request_spectrum(s)))
        self.request_wave(False)

    def request_wave(self, force: bool) -> None:
        d = self.ctx.connected_device
        if d is None:
            if force:
                self.toast(S.CONNECT_FIRST, "info")
            return
        key = f"wave:{self.source}:{self.axis}"
        if not force and (key in self.requested or f"{self.source}:{self.axis}" in (d.waveforms or {})):
            return
        self.requested.add(key)
        coro = d.request_waveform(self.source, self.axis, int(self.wpts))
        if force:
            self.run(coro, "Waveform request failed")
        else:
            self.run(S.quietly(coro))

    # ------------------------------------------------------------------ signals ---
    def _on_spectrum(self, spec) -> None:
        name = getattr(spec, "slot_name", None)
        if not name:
            return
        if name not in self.store.waterfall and name.startswith(("adxl_", "imu_")) and not name.endswith("_env"):
            self._local_hist.setdefault(name, deque(maxlen=LOCAL_HISTORY)).append(spec)
        if name == self._slot():
            self.redraw.mark("spectrum", "waterfall")
        elif name == self._env_slot():
            self.redraw.mark("envelope")

    def _on_features(self, obj: dict) -> None:
        if (obj or {}).get("src") == self.source:
            if self.is_shown:
                S.refresh_spectra(self, [self._slot(), self._env_slot()], obj.get("cid"))
            self.redraw.mark("peaks", "bars", "envelope")
            if self.show_bands:
                self.redraw.mark("spectrum")

    def _on_waveform(self, w) -> None:
        if getattr(w, "key", None) == f"{self.source}:{self.axis}":
            self.redraw.mark("wave")

    def _on_settings(self, *_a) -> None:
        self.redraw.mark("spectrum", "envelope", "bars")

    def _on_device_changed(self, *_a) -> None:
        self._local_hist.clear()
        self._on_device()

    def _on_device(self, *_a) -> None:
        self.requested.clear()
        self.redraw.mark_all()
        if self.is_shown:
            self.ensure()

    def _on_pref(self, key: str, _v) -> None:
        if str(key).startswith("units."):
            set_combo(self.cb_freq, S.freq_mode(self.ctx))
            self.redraw.mark("spectrum", "bars", "wave", "waterfall", "envelope", "peaks")

    # ----------------------------------------------------------------- controls ---
    def _on_source(self, v) -> None:
        self.source = v
        self.ctx.prefs.set("vib.source", v)
        self.main.unpin()
        self.main.reset_view()
        self.ensure()
        self.redraw.mark_all()

    def _on_axis(self, v) -> None:
        self.axis = v
        self.ctx.prefs.set("vib.axis", v)
        self.ensure()
        self.redraw.mark_all()

    def _on_quant(self, v) -> None:
        self.quant = v
        self.ctx.prefs.set("vib.quant", v)
        self.main.reset_view()
        self.redraw.mark("spectrum")

    def _on_det(self, v) -> None:
        self.det = v
        self.ctx.prefs.set("vib.det", v)
        self.redraw.mark("spectrum")

    def _on_scale(self, v) -> None:
        self.log = v == "log"
        self.ctx.prefs.set("vib.log", self.log)
        self.main.set_log_y(self.log)
        self.redraw.mark("spectrum")

    def _on_freq(self, v) -> None:
        self.ctx.prefs.set("units.freq", v)          # global preference: every view follows

    def _on_fmax(self, v) -> None:
        self.fmax = str(v)
        self.ctx.prefs.set("vib.fmax", self.fmax)
        self.main.set_range(None, None if self.fmax == "0" else float(self.fmax))
        self.redraw.mark("spectrum", "waterfall")

    def _on_peaks(self, v) -> None:
        self.npeaks = str(v)
        self.ctx.prefs.set("vib.peaks", self.npeaks)
        self.main.set_peak_labels(int(self.npeaks))

    def _on_family(self, key: str, on: bool) -> None:
        self.fam[key] = bool(on)
        self.ctx.prefs.set("vib.fam", dict(self.fam))
        self.redraw.mark("markers")

    def _on_bands_toggle(self, on: bool) -> None:
        self.show_bands = bool(on)
        self.ctx.prefs.set("vib.bands", self.show_bands)
        self.redraw.mark("spectrum")

    def _on_mk_toggle(self, on: bool) -> None:
        self.mk_box.setVisible(bool(on))
        self._sync_marker_fields()

    def _sync_marker_fields(self) -> None:
        custom = S.setting_index(self.ctx, "m.brg", 0) == 1
        for k in CUSTOM_BRG:
            self.mk_fields[k].setVisible(custom)

    def _on_measure(self) -> None:
        S.device_action(self, lambda d: d.measure(), "Measurement started", "Measure failed")

    def _on_setup(self) -> None:
        show_setup(self.ctx, self, ("adxl", "imu", "analysis", "speed"), "Measurement setup · Vibration")

    def _on_env_setup(self) -> None:
        show_setup(self.ctx, self, ("analysis",), "Spectrum analysis")

    def _on_refresh(self) -> None:
        if self.ctx.connected_device is None:
            self.toast(S.CONNECT_FIRST, "info")
            return
        self.requested.clear()
        self.ensure(True)

    def _on_reset_zoom(self) -> None:
        self.main.reset_view()
        self.env.reset_view()
        self.wave.reset_view()

    def _on_wpts(self, v) -> None:
        self.wpts = str(v)
        self.ctx.prefs.set("vib.wpts", self.wpts)

    def _on_peak_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._peaks):
            self.main.click_at(self._peaks[row][0])

    def _on_csv(self) -> None:
        cur = self.current
        if not cur:
            self.toast("No spectrum to export yet.", "info")
            return
        name = f"machinemedic-{self._slot()}-{self.quant}-{file_stamp()}.csv"
        path = self.ctx.save_path("Export spectrum as CSV", name, "CSV files (*.csv);;All files (*.*)")
        if not path:
            return
        try:
            df = float(cur["spec"].df)
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh, lineterminator="\r\n")
                w.writerow(["frequency_hz", "amplitude_" + cur["unit"].replace(" ", "_")])
                for k, v in enumerate(cur["vals"]):
                    w.writerow([f"{k * df:.4f}", repr(float(v))])
        except OSError as e:
            self.toast(f"Could not save the CSV: {e}", "error")
            return
        self.toast(f"Saved {os.path.basename(path)}", "ok")

    def _on_cursor(self, c) -> None:
        if not c:
            self.readout.setText(READOUT_HINT)
            return
        cur = self.current or {}
        sp = cur.get("sp")
        f = float(c["f"])
        parts = [f"<b>{f:.{1 if f >= 100 else 2}f} Hz</b>", f"{round(f * 60):,} CPM"]
        if sp:
            parts.append(f"{f / sp:.2f}X")
        v = c.get("value")
        unit = c.get("unit") or cur.get("unit") or ""
        txt = "&nbsp;&nbsp;".join(parts) + "&nbsp;&nbsp;&nbsp;" + (f"<b>{fmt_sig(v, 3)} {S.esc(unit)}</b>" if is_num(v)
                                                                   else DASH)
        if c.get("marker"):
            txt += f"&nbsp;&nbsp;&nbsp;≈ {S.esc(c['marker'].get('label'))}"
        if c.get("pinned"):
            txt += "&nbsp;&nbsp;&nbsp;(pinned)"
        self.readout.setText(txt)

    # ------------------------------------------------------------------ cursors ---
    def _on_cursor_mode(self, v) -> None:
        self.cursor_mode = str(v)
        self.ctx.prefs.set("vib.cursor", self.cursor_mode)
        self.sb_box.setVisible(self.cursor_mode == "sideband")
        self.cursor_hint.setText(CURSOR_HINTS.get(self.cursor_mode, ""))
        self.main.set_cursor_mode(self.cursor_mode)
        self._render_cursor_table()

    def _on_spacing_edit(self, v: float) -> None:
        self.main.set_spacing(v if v > 0 else None)

    def _on_spacing_picked(self, hz: float) -> None:
        self.sp_spacing.blockSignals(True)
        self.sp_spacing.setValue(float(hz))
        self.sp_spacing.blockSignals(False)

    def _set_spacing(self, hz: float | None, what: str) -> None:
        if not is_num(hz) or hz <= 0:
            self.toast(f"{what} unknown: " + ("set the running speed (Measurement setup ▸ Running speed)"
                                              if what == "1X" else "set the line frequency"), "info")
            return
        self.sp_spacing.setValue(float(hz))          # -> _on_spacing_edit

    def _spacing_1x(self) -> None:
        self._set_spacing((self.current or {}).get("sp") or S.speed_hz(self.ctx), "1X")

    def _spacing_2lf(self) -> None:
        line = S.setting_num(self.ctx, "m.line", 50.0)
        self._set_spacing(2.0 * line if is_num(line) else None, "2×LF")

    def _spacing_pick(self) -> None:
        self.sp_spacing.setValue(0.0)
        self.toast("Click the carrier (if not placed yet), then a sideband: the distance becomes the spacing.", "info")

    def _on_clear_cursors(self) -> None:
        self.main.clear_cursors()
        self._render_cursor_table()

    def _on_copy_readout(self) -> None:
        if not self.cursor_table.isVisible() or not self.cursor_table.rowCount():
            self.toast("No cursor read-out to copy yet.", "info")
            return
        cb = QtWidgets.QApplication.clipboard()
        if cb is not None:
            cb.setText(self.cursor_table.tsv() + "\n" + self.cursor_caption.text())
            self.toast("Read-out copied", "ok")

    def readout_rows(self) -> dict:
        """The cursor read-out computed from the plotted spectrum: ``{mode, headers, rows, data}`` (tests, copy)."""
        return dict(self._readout)

    def _render_cursor_table(self) -> None:
        p = self.main
        cur = self.current or {}
        mode = p.cursor_mode
        st = p.cursor_state()
        unit = cur.get("unit") or p._unit or ""
        sp = cur.get("sp")
        freqs, vals = p._freqs, p._vals
        a = st["a"]
        self._readout = {"mode": mode, "headers": [], "rows": [], "data": None}
        if not freqs.size or a is None:
            self.cursor_table.clear_table()
            self.cursor_table.hide()
            self.cursor_caption.setText("")
            return
        amp_h = f"Amplitude ({unit})"
        df = float(freqs[1] - freqs[0]) if freqs.size > 1 else 0.0
        caption = (f"Δf = {fmt_sig(df, 3)} Hz: frequencies are bin centres (±{fmt_sig(df / 2, 2)} Hz); amplitudes "
                   f"in {unit} of the plotted spectrum.")
        if mode == "harmonic":
            data = S.harmonic_table(freqs, vals, a, 10, sp)
            headers = ["Harmonic", "Frequency", "Order", amp_h, "% of 1×", "dB re 1×"]
            rows = [[f"{r['n']}×", S.fmt_hz_exact(r["f"]), S.fmt_order(r["f"], sp), S.fmt_amp(r["amp"]),
                     f"{r['pct']:.1f} %" if is_num(r["pct"]) else DASH,
                     f"{r['db']:+.1f} dB" if is_num(r["db"]) else ("0.0 dB" if r["n"] == 1 else DASH)]
                    for r in data]
            caption += " n× = the largest bin within ±(1 + n/2) bins of n × the cursor frequency."
        elif mode == "sideband":
            s = st["spacing"]
            data = S.sideband_table(freqs, vals, a, s, 5, sp)
            headers = ["Line", "Frequency", "Order", amp_h, "dB re carrier", "% of carrier"]
            rows = []
            for r in data:
                k = r["k"]
                name = "Carrier" if k == 0 else (f"+{k}" if k > 0 else f"−{-k}")
                rows.append([name, S.fmt_hz_exact(r["f"]), S.fmt_order(r["f"], sp), S.fmt_amp(r["amp"]),
                             f"{r['db']:+.1f} dB" if is_num(r["db"]) else DASH,
                             f"{r['pct']:.1f} %" if is_num(r["pct"]) and k != 0 else ("100 %" if k == 0 else DASH)])
            if s:
                caption += (f" Spacing {fmt_sig(s, 5)} Hz" + (f" = {s / sp:.3f}X" if sp else "") +
                            "; a sideband is the largest bin within ±(1 + |k|) bins of carrier ± k × spacing.")
            else:
                caption += " No spacing yet: click a sideband, type it or use 1X / 2×LF."
        elif mode == "delta":
            data = S.delta_table(freqs, vals, a, st["b"], sp)
            headers = ["Cursor", "Frequency", "CPM", "Order", amp_h]
            rows = []
            if data is not None:
                ra, rb = data["a"], data["b"]
                rows.append(["A", S.fmt_hz_exact(ra["f"]), f"{round(ra['cpm']):,}", S.fmt_order(ra["f"], sp),
                             S.fmt_amp(ra["amp"])])
                if rb is not None:
                    rows.append(["B", S.fmt_hz_exact(rb["f"]), f"{round(rb['cpm']):,}", S.fmt_order(rb["f"], sp),
                                 S.fmt_amp(rb["amp"])])
                    ratio = (f"×{fmt_sig(data['ratio'], 4)} ({data['db']:+.2f} dB)"
                             if is_num(data["ratio"]) and is_num(data["db"]) else DASH)
                    rows.append(["B − A", f"{data['df']:+.2f} Hz", f"{data['dcpm']:+,.0f}",
                                 f"{data['dorders']:+.3f}X" if is_num(data["dorders"]) else DASH, ratio])
                else:
                    rows.append(["B", "click the spectrum", "", "", ""])
            caption += " B − A: frequency difference and amplitude ratio B / A."
        else:
            data = S.cursor_row(freqs, vals, a, sp)
            headers = ["Cursor", "Frequency", "CPM", "Order", amp_h, "Nearest marker"]
            rows = []
            if data is not None:
                mk = p.nearest_marker(data["f"])
                rows.append(["A", S.fmt_hz_exact(data["f"]), f"{round(data['cpm']):,}", S.fmt_order(data["f"], sp),
                             S.fmt_amp(data["amp"]), (mk or {}).get("label") or ""])
        self._readout = {"mode": mode, "headers": headers, "rows": rows, "data": data}
        if not rows:
            self.cursor_table.clear_table()
            self.cursor_table.hide()
            self.cursor_caption.setText("")
            return
        bold = [len(rows) - 1] if mode == "delta" and len(rows) == 3 else ([0] if mode == "harmonic" else [])
        if mode == "sideband":
            bold = [i for i, r in enumerate(rows) if r[0] == "Carrier"]
        self.cursor_table.set_table(headers, rows, left_cols=(0,), bold_rows=bold)
        self.cursor_table.show()
        self.cursor_caption.setText(caption)

    # ---------------------------------------------------------------- rendering ---
    def render_spectrum(self) -> None:
        ctx = self.ctx
        s = self._spec(self._slot())
        k, unit = S.display_factor(ctx, self.quant)
        kd, suffix = self._det()
        unit_d = unit + suffix
        det_word = {"rms": "RMS", "pk": "peak", "pp": "peak-peak"}.get(self.det, "RMS")
        qlabel = dict(QUANT)[self.quant]
        self.card_main.set_title(f"{qlabel} spectrum · {dict(SOURCES)[self.source]} · axis {self.axis.upper()}")
        if s is None or not len(getattr(s, "values", [])):
            self.current = None
            self.main.set_empty_text(f"No {self._slot()} spectrum yet. Press Measure or Refresh."
                                     if self._dev() is not None and S.is_connected(ctx) else S.NOT_CONNECTED)
            self.main.clear_data()
            self.marker_note.setText("")
            self.readout.setText(READOUT_HINT)
            self._render_cursor_table()
            self.redraw.mark("peaks", "envelope")
            return
        lo, hi = S.vel_low(ctx), S.vel_high(ctx)
        vals = S.scaled(S.convert_spectrum(s.values, s.df, self.quant, lo, hi), k * kd)
        sp = S.speed_hz(ctx, s)
        self.current = {"spec": s, "vals": vals, "unit": unit_d, "sp": sp, "k": k * kd}
        top = None if self.fmax == "0" else float(self.fmax)
        if self.main.max_hz != top:
            self.main.set_range(None, top)
        if self.main.log_y() != self.log:
            self.main.set_log_y(self.log)
        if self.main.cursor_mode != self.cursor_mode:
            self.main.set_cursor_mode(self.cursor_mode)
        self.main.set_freq_mode(S.freq_mode(ctx), sp)
        self.main.set_spectrum(s.df, vals, unit_d, y_label=f"{qlabel} ({unit} {det_word})")
        self.main.set_bands([] if self.quant == "acc" else [(0.0, lo), (hi, s.df * len(vals))])
        self._render_band_overlay()
        self.render_markers()
        self.render_peaks()
        self.main.refresh_pinned()

    def _render_band_overlay(self) -> None:
        if not self.show_bands:
            self.main.set_band_overlay([])
            return
        d = self._dev()
        try:
            b, _src = six.for_axis(d, self.source, self.axis) if d is not None else (None, "")
        except Exception:
            b = None
        kv, vu = S.display_factor(self.ctx, "vel")
        self.main.set_band_overlay(S.band_overlay(b, kv, vu))
        if b is None:
            self.btn_bands.setToolTip("No bands yet: they need a running speed (Measurement setup ▸ Running speed)")
        else:
            self.btn_bands.setToolTip("Shade the six bands (orders of 1X) on the spectrum with their velocity RMS")

    def render_markers(self) -> None:
        cur = self.current
        self._sync_marker_fields()
        if not cur:
            return
        ctx = self.ctx
        lines = S.order_lines(ctx, cur["sp"])
        nyq = float(cur["spec"].df) * len(cur["vals"])
        self.main.set_markers([m for m in lines if self.fam.get(m["group"], True) and 0 < m["f"] < nyq])
        for key, b in self.fam_btns.items():
            has = any(m["group"] == key for m in lines)
            b.setEnabled(has)
            b.setToolTip("" if has else FAMILY_TIPS[key])
        parts = []
        sp = cur["sp"]
        if sp:
            spec_sp = getattr(cur["spec"], "speed_hz", None)
            nominal = not S.speed_info(ctx, self.source).get("hz") and not (is_num(spec_sp) and spec_sp > 0)
            parts.append(f"1X = {sp:.2f} Hz ({round(sp * 60)} RPM)" +
                         (", the profile's nominal speed (no speed estimate; the six bands need a measured or "
                          "manual 1X)" if nominal else ""))
        else:
            parts.append("Running speed unknown: set it in Measurement setup ▸ Running speed or wait for the auto "
                         "speed to lock; the order markers need it.")
        brg = S.bearing(ctx)
        if brg and brg.get("orders"):
            o = brg["orders"]
            parts.append(f"{brg['name']}: BPFO {o['bpfo']:.2f}X, BPFI {o['bpfi']:.2f}X, BSF {o['bsf']:.2f}X, "
                         f"FTF {o['ftf']:.3f}X")
        elif brg:
            parts.append(f"{brg['name']}: geometry unknown to the dashboard")
        self.marker_note.setText(" · ".join(parts))
        self.render_envelope()

    def _peak_list(self) -> list[tuple]:
        cur = self.current
        if not cur:
            return []
        ax = self._axis_features()
        kv, _u = S.display_factor(self.ctx, "vel")
        kd, _s = self._det()
        peaks = (ax or {}).get("peaks")
        if self.quant == "vel" and isinstance(peaks, list) and peaks:
            out = []
            for p in peaks[:12]:
                if isinstance(p, (list, tuple)) and len(p) >= 2 and is_num(p[0]) and is_num(p[1]):
                    out.append((float(p[0]), float(p[1]) * kv * kd, p[2] if len(p) > 2 and is_num(p[2]) else None))
            if out:
                return out
        # local fallback: strongest local maxima of the displayed spectrum
        v = cur["vals"]
        df = float(cur["spec"].df)
        n = len(v)
        lo = max(2, int(math.ceil((2.0 if self.quant == "acc" else S.vel_low(self.ctx)) / df)))
        if n - 1 <= lo:
            return []
        idx = np.arange(lo, n - 1)
        with np.errstate(invalid="ignore"):
            m = (v[idx] > v[idx - 1]) & (v[idx] >= v[idx + 1]) & (v[idx] > 0)
        idx = idx[m]
        idx = idx[np.argsort(v[idx])[::-1]][:12]
        return [(float(i * df), float(v[i]), None) for i in idx]

    def render_peaks(self) -> None:
        lst = self._peak_list()
        self._peaks = lst
        self.main.set_peak_list([(f, a) for f, a, _p in lst] if lst else None)
        if not lst:
            self.table.hide()
            self.peaks_empty.show()
            return
        cur = self.current
        sp = cur["sp"]
        unit = cur["unit"]
        lines = S.order_lines(self.ctx, sp)
        df = float(cur["spec"].df)
        self.card_peaks.set_title(f"Peaks · {dict(QUANT)[self.quant].lower()}")
        self.table.setHorizontalHeaderLabels(["Frequency", "Order", f"Amp ({unit})", "Prominence", "Match"])
        self.table.setRowCount(len(lst))
        accent = theme.color("accent")
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for r, (f, a, prom) in enumerate(lst):
            tol = max(0.025 * f, df * 1.5)
            near = sorted((m for m in lines if abs(m["f"] - f) <= tol), key=lambda m: abs(m["f"] - f))
            cells = [S.fmt_freq_pref(self.ctx, f, sp), f"{f / sp:.2f}X" if sp else DASH,
                     (f"{a:.0f}" if a >= 100 else fmt_sig(a, 3)), f"{prom:.0f} dB" if is_num(prom) else DASH,
                     near[0]["label"] if near else ""]
            for c, text in enumerate(cells):
                it = QtWidgets.QTableWidgetItem(text)
                if c < 4:
                    it.setTextAlignment(right)
                else:
                    it.setForeground(accent)
                    f2 = it.font()
                    f2.setBold(True)
                    it.setFont(f2)
                it.setToolTip("Click: a cursor click at this peak")
                self.table.setItem(r, c, it)
        self.table.resizeRowsToContents()
        h = self.table.horizontalHeader().height() + sum(self.table.rowHeight(i) for i in range(len(lst))) + 4
        self.table.setFixedHeight(h)
        self.peaks_empty.hide()
        self.table.show()

    def render_wave(self) -> None:
        d = self._dev()
        w = (getattr(d, "waveforms", None) or {}).get(f"{self.source}:{self.axis}") if d is not None else None
        k, unit = S.display_factor(self.ctx, "acc")
        self.card_wave.set_title(f"Waveform · {self.source.upper()} {self.axis.upper()}")
        if w is None or not len(getattr(w, "samples", [])):
            self.wave.set_empty_text("Press Capture waveform to record one" if S.is_connected(self.ctx)
                                     else S.NOT_CONNECTED)
            self.wave.clear_wave()
            self.wave_info.setText("")
            return
        self.wave.set_wave(S.scaled(w.samples, k), w.fs, unit, y_label=f"Acceleration ({unit})", name="Acceleration")
        y = np.asarray(w.samples, dtype=float) * k
        y = y[np.isfinite(y)]
        if y.size:
            ac = y - float(np.mean(y))
            rms = float(np.sqrt(np.mean(ac * ac)))
            pk = float(np.max(np.abs(ac)))
            self.wave_info.setText(f"{y.size:,} pts · {y.size / float(w.fs):.3f} s at {float(w.fs):,.0f} Hz · "
                                   f"RMS {fmt_sig(rms, 3)} · peak {fmt_sig(pk, 3)} {unit} (DC removed)")
        else:
            self.wave_info.setText("")

    def render_envelope(self) -> None:
        ctx = self.ctx
        slot = self._env_slot()
        s = self._spec(slot) if slot in mp.SLOTS else None
        S.clear_layout(self.env_chips.layout())
        fe = (self._features() or {}).get("env") or {}
        band = fe.get("band") if isinstance(fe, dict) else None
        lo, hi = S.setting_num(ctx, "enva.lo", None), S.setting_num(ctx, "enva.hi", None)
        if isinstance(band, (list, tuple)) and len(band) >= 2 and is_num(band[0]) and is_num(band[1]):
            lo, hi = band[0], band[1]
        self.card_env.set_title("Envelope spectrum (bearing demodulation)" +
                                (f" · band {lo:,.0f}–{hi:,.0f} Hz" if is_num(lo) and is_num(hi) else ""))
        if s is None or not len(getattr(s, "values", [])):
            if slot not in mp.SLOTS:
                txt = "The onboard IMU has no envelope spectrum; select the ADXL345."
            else:
                txt = "No envelope spectrum yet" if S.is_connected(ctx) else S.NOT_CONNECTED
            self.env.set_empty_text(txt)
            self.env.clear_data()
            self.env_chips.layout().addWidget(label("Bearing SNR appears after a measurement with a bearing selected.",
                                                    "small"))
            return
        sp = S.speed_hz(ctx, s) or (self.current or {}).get("sp")
        unit = s.unit or "g"
        self.env.set_freq_mode(S.freq_mode(ctx), sp)
        self.env.set_spectrum(s.df, s.values, unit, y_label=f"Envelope ({unit})")
        self.env.set_markers([m for m in S.order_lines(ctx, sp) if m["group"] == "brg"] if sp and self.fam.get("brg")
                             else [])
        defects = fe.get("defects") if isinstance(fe, dict) else None
        n = 0
        if isinstance(defects, dict):
            for key, v in defects.items():
                if not isinstance(v, (list, tuple)) or not v:
                    continue
                snr = v[0]
                hn = int(v[1]) if len(v) > 1 and is_num(v[1]) else 0
                hit = is_num(snr) and snr >= 6 and hn >= 1
                chip = S.DotChip(f"{str(key).upper()} {snr:.1f} dB" if is_num(snr) else f"{str(key).upper()} {DASH}",
                                 "warn" if hit else "ok", f"{hn} harm",
                                 "Envelope SNR (dB) and number of harmonics found")
                self.env_chips.layout().addWidget(chip)
                n += 1
        if not n:
            self.env_chips.layout().addWidget(label("Bearing SNR appears after a measurement with a bearing selected.",
                                                    "small"))

    def render_bars(self) -> None:
        kv, vu = S.display_factor(self.ctx, "vel")
        feat = self._features()
        ax = self._axis_features()
        self.card_orders.set_title(f"Order amplitudes (velocity, {vu} RMS)")
        self.orders.set_labels(None, f"{vu} RMS")
        self.axes.set_labels(None, f"{vu} RMS")
        orders = (ax or {}).get("orders")
        has_conn = S.is_connected(self.ctx)
        if isinstance(orders, list) and orders:
            vals = [v * kv if is_num(v) else None for v in orders[:len(kb.ORDER_LABELS)]]
            self.orders.show_bars(kb.ORDER_LABELS, vals, ["series1"] * len(kb.ORDER_LABELS),
                                  value_fmt=lambda v: fmt_sig(v, 2))
        else:
            self.orders.set_empty_text("Order amplitudes appear after a measurement" if has_conn else S.NOT_CONNECTED)
            self.orders.show_bars(kb.ORDER_LABELS, [None] * len(kb.ORDER_LABELS))
        ai = S.setting_index(self.ctx, "m.axial", -1) if S.setting_raw(self.ctx, "m.axial") is not None else -1
        axial = "xyz"[ai] if 0 <= ai < 3 else str((feat or {}).get("axial") or "x")
        labels, vals = [], []
        for a in ("x", "y", "z"):
            labels.append(f"{a.upper()} {'axial' if a == axial else 'radial'}")
            fa = self._axis_features(a)
            v = (fa or {}).get("velRms")
            vals.append(v * kv if is_num(v) else None)
        if not any(v is not None for v in vals):
            self.axes.set_empty_text("Per-axis levels appear after a measurement" if has_conn else S.NOT_CONNECTED)
        self.axes.show_bars(labels, vals, ["series1", "series2", "series3"], value_fmt=lambda v: fmt_sig(v, 3))

    def render_waterfall(self) -> None:
        slot = self._slot()
        hist = self.store.waterfall.get(slot)
        if hist is None:
            hist = self._local_hist.get(slot) or []
        self.card_wf.set_title(f"Waterfall · {slot}")
        fmax = float(self.fmax) if self.fmax != "0" else 1000.0
        n = self.wf.show_spectra(list(hist), WF_REF, fmax=fmax, mode=S.freq_mode(self.ctx),
                                 speed=S.speed_hz(self.ctx, self._spec(slot)))
        self.wf_note.setText(f"{n} spectra, newest at the top; colour = acceleration in dB re 10 µg. Lines that move "
                             f"with speed are orders; fixed lines are resonances or electrical." if n
                             else "Spectra stack up here as they arrive.")


VIEW = VibrationView
