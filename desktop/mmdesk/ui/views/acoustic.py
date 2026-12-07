# SPDX-License-Identifier: MIT
"""Acoustic (order 30): what the machine sounds like.

* dB(A) meter, dB SPL / peak / crest, octave-band bars with every band's level as a number (dB SPL and the
  A-weighted estimate dB(A) = band level + A(centre)), tonal descriptors ("Character");
* audio spectrum in dB SPL (external mic module or the onboard PDM mic), optional A-weighting per bin, log or
  linear frequency axis, 1X..4X markers (tones that follow the running speed are mechanical); every labelled peak
  shows its frequency AND level (the number of labels is selectable);
* acoustic envelope spectrum (cavitation / bearing demodulation) and the audio waterfall;
* listen: capture a clip on the device (``wave xmic <points>``, selectable length), play it (normalised, faded
  in/out, the volume starts low) and save it as a 16-bit WAV.  Playback writes a temporary WAV and plays it
  asynchronously with ``winsound`` (no QtMultimedia dependency);
* **Measurement setup…** opens the microphone and analysis settings (sample rate, samples, gain, input, FFT
  size, envelope band ...).

The numbers are only absolute if the microphone is calibrated (Calibration page); uncalibrated, treat them as
relative levels.  Settings are remembered as ``ac.mic``, ``ac.logx``, ``ac.aw``, ``ac.fmax``, ``ac.peaks``,
``ac.clip``.
"""
from __future__ import annotations

import os
import tempfile

import numpy as np

from ... import units
from ...proto import mp
from ...qt import Qt, QtCore, QtWidgets
from ...units import DASH, file_stamp, is_num
from ..base import View
from ..setup_panel import show_setup
from ..widgets import Card, Gauge, ViewHeader, button, combo, label
from . import _shared as S

try:  # Windows only; playback is disabled elsewhere
    import winsound  # type: ignore
except ImportError:  # pragma: no cover
    winsound = None

MICS = [("xmic", "External mic (module)"), ("pdm", "Onboard mic (PDM)")]
XSCALE = [("log", "Log frequency"), ("lin", "Linear frequency")]
FMAX = [("0", "Full range"), ("2000", "2 kHz"), ("5000", "5 kHz"), ("10000", "10 kHz")]
OCT_LABELS = ["63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]
OCT_CENTRES = [63.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0]
PEAKS = [("0", "None"), ("3", "3"), ("5", "5"), ("8", "8")]
CLIPS = [("2048", "2,048"), ("4096", "4,096"), ("8192", "8,192"), ("12288", "12,288"), ("0", "Full capture")]
DB_ZONES = [(70.0, "zoneA", ""), (85.0, "zoneB", ""), (100.0, "zoneC", ""), (130.0, "zoneD", "")]
CHARACTER = [
    ("Spectral centroid", "centroid", lambda v: f"{round(v)} Hz",
     "Where the “centre of mass” of the sound is: higher = brighter, hissier."),
    ("Flatness", "flatness", lambda v: f"{v:.2f}", "0 = pure tone, 1 = white noise."),
    ("Roll-off (85 %)", "rolloff", lambda v: f"{round(v)} Hz", "Frequency below which 85 % of the energy lies."),
    ("Hum 100/120 Hz", "hum", lambda v: f"{v:.1f} dB", "Level of mains-related hum above the floor."),
    ("Tonality", "tonality", lambda v: f"{v:.1f} dB", "Strongest tone above its surroundings."),
    ("Cavitation index", "cavitation", lambda v: f"{v:.2f}", "Broadband high-frequency crackle (pumps)."),
    ("Squeal index", "squeal", lambda v: f"{v:.2f}", "Narrow, loud high tone (rub, dry bearing, belt)."),
    ("Kurtosis", "kurt", lambda v: f"{v:.1f}", "Impulsiveness of the sound."),
]
NO_CLIP = "No capture yet. Press “Capture sound” to record a short clip on the device."
READOUT_HINT = "Hover the spectrum for a readout."


class AcousticView(View):
    view_id, title, subtitle, icon, order = "acoustic", "Acoustic", "Sound level, spectrum, envelope and playback", \
        "acoustic", 30
    scrollable = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        p = ctx.prefs
        self.mic = p.get("ac.mic", "xmic")
        self.logx = bool(p.get("ac.logx", True))
        self.aw = bool(p.get("ac.aw", False))
        self.fmax = str(p.get("ac.fmax", "0"))
        self.npeaks = str(p.get("ac.peaks", "3"))
        self.clip_pts = str(p.get("ac.clip", "8192"))
        if self.mic not in dict(MICS):
            self.mic = "xmic"
        if self.fmax not in dict(FMAX):
            self.fmax = "0"
        if self.npeaks not in dict(PEAKS):
            self.npeaks = "3"
        if self.clip_pts not in dict(CLIPS):
            self.clip_pts = "8192"
        self.requested: set[str] = set()
        self.clip: dict | None = None
        self._playing = False
        self._play_files: list[str] = []
        self._play_n = 0

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 16)
        root.setSpacing(12)
        self.header = ViewHeader("Acoustic", "Sound level, spectrum, envelope and playback")
        self.btn_setup = button("Measurement setup…", None, on_click=self._on_setup,
                                tip="Microphone sample rate, samples, gain and input, audio FFT size, envelope band")
        self.header.add(self.btn_setup)
        root.addWidget(self.header)

        # ---- controls ------------------------------------------------------------
        self.cb_mic = combo(S.choices(MICS), self.mic, self._on_mic)
        self.cb_x = combo(S.choices(XSCALE), "log" if self.logx else "lin", self._on_xscale)
        self.cb_max = combo(S.choices(FMAX), self.fmax, self._on_fmax)
        self.cb_peaks = combo(S.choices(PEAKS), self.npeaks, self._on_peaks)
        self.cb_peaks.setToolTip("How many peaks get a label with frequency and level")
        self.chk_aw = QtWidgets.QCheckBox("A-weighted")
        self.chk_aw.setChecked(self.aw)
        self.chk_aw.setToolTip("Apply the IEC 61672 A-weighting curve to every spectrum bin")
        self.chk_aw.toggled.connect(self._on_aw)
        self.mic_chip = S.DotChip(DASH, "off")
        panel = QtWidgets.QFrame()
        panel.setObjectName("card")
        pl = QtWidgets.QHBoxLayout(panel)
        pl.setContentsMargins(14, 10, 14, 12)
        pl.setSpacing(12)
        pl.addWidget(S.flow(S.field("Microphone", self.cb_mic), S.field("Axis", self.cb_x),
                            S.field("Range", self.cb_max), S.field("Peak labels", self.cb_peaks), self.chk_aw,
                            self.mic_chip), 1)
        btns = QtWidgets.QHBoxLayout()
        btns.setSpacing(6)
        btns.addWidget(button("Measure", "primary", tip="One capture and analysis now", on_click=self._on_measure))
        btns.addWidget(button("Refresh", None, tip="Request the spectra again", on_click=self._on_refresh))
        btns.addWidget(button("Reset zoom", None, on_click=self._on_reset_zoom))
        pl.addLayout(btns)
        pl.setAlignment(btns, Qt.AlignmentFlag.AlignBottom)
        root.addWidget(panel)

        # ---- meters ------------------------------------------------------------------
        row0 = QtWidgets.QHBoxLayout()
        row0.setSpacing(12)
        self.card_level = Card("Sound level")
        self.gauge = Gauge(30.0, 120.0)
        self.gauge.set_zones(DB_ZONES)
        self.gauge.setMinimumHeight(190)
        self.gauge.setToolTip("A-weighted sound level of the selected microphone")
        self.card_level.add(self.gauge, 1)
        self.g_sub = label("", "small", wrap=True)
        self.g_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.card_level.add(self.g_sub)
        self.card_oct = Card("Octave bands (dB SPL)")
        self.oct = S.BarChart(y_label="dB SPL", min_height=210, y_min=20.0, empty_text="Octave bands appear after a "
                                                                                       "measurement")
        self.card_oct.add(self.oct, 1)
        self.oct_table = S.ReadoutTable(max_visible_rows=3)
        self.oct_table.setToolTip("Full-octave band levels (IEC 61260). dB(A) ≈ band level + A-weighting at the "
                                  "band centre (an estimate; the dB(A) meter weights every bin)")
        self.card_oct.add(self.oct_table)
        self.card_char = Card("Character")
        self.kv = S.KvGrid()
        self.card_char.add(self.kv)
        self.card_char.body.addStretch(1)
        for w, k in ((self.card_level, 2), (self.card_oct, 4), (self.card_char, 2)):
            row0.addWidget(w, k)
        root.addLayout(row0)

        # ---- audio spectrum ------------------------------------------------------------
        self.card_spec = Card("dB SPL spectrum")
        self.spec = S.SpecPlot(y_label="dB SPL", min_height=360, series=2, peak_labels=int(self.npeaks), db=True,
                               dynamic_range_db=70,
                               log_x=self.logx, min_hz=20.0, max_hz=None if self.fmax == "0" else float(self.fmax),
                               empty_text="Waiting for an audio spectrum…")
        self.spec.cursorInfo.connect(self._on_cursor)
        self.card_spec.add(self.spec, 1)
        self.readout = label(READOUT_HINT, "mono")
        self.readout.setTextFormat(Qt.TextFormat.RichText)
        self.card_spec.add(self.readout)
        self.card_spec.add(S.note("Aim the external mic module at the area of interest. Tones that follow the running "
                                  "speed are mechanical; steady hum at 100/120 Hz is electrical; broadband hiss above "
                                  "2 kHz suggests cavitation or leaks."))
        root.addWidget(self.card_spec)

        # ---- envelope | waterfall ---------------------------------------------------------
        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(12)
        self.card_env = Card("Envelope spectrum")
        self.env = S.SpecPlot(y_label="Envelope (Pa)", min_height=240, series=3, peak_labels=3, max_hz=500,
                              empty_text="No envelope spectrum yet")
        self.card_env.add(self.env, 1)
        self.card_env.add(S.note("Demodulated 1–20 kHz band: periodic impacts (bearings, gears) show as lines, "
                                 "random impacts (cavitation) as a raised floor."))
        self.card_wf = Card("Waterfall")
        self.wf = S.Waterfall(min_height=240, empty_text="History builds up with every capture")
        self.card_wf.add(self.wf, 1)
        self.wf_note = S.note("")
        self.card_wf.add(self.wf_note)
        row2.addWidget(self.card_env, 1)
        row2.addWidget(self.card_wf, 1)
        root.addLayout(row2)

        # ---- listen ----------------------------------------------------------------------
        self.card_listen = Card("Listen")
        self.wave = S.WavePlot(y_label="Pressure (Pa)", min_height=170, series=2, empty_text=NO_CLIP)
        self.card_listen.add(self.wave, 1)
        self.btn_cap = button("Capture sound", "primary", tip="Record a short clip on the device",
                              on_click=self._capture)
        self.cb_clip = combo(S.choices(CLIPS), self.clip_pts, self._on_clip)
        self.cb_clip.setToolTip("Clip length in samples (the device averages a longer capture down to it)")
        self.btn_play = button("Play", None, on_click=self._toggle_play)
        self.btn_play.setEnabled(False)
        self.vol = QtWidgets.QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(25)
        self.vol.setFixedWidth(120)
        self.vol.setToolTip("Playback volume (applies to the next playback)")
        self.vol.setAccessibleName("Playback volume")
        self.btn_wav = button("Save WAV", None, tip="Save the clip as a 16-bit WAV file", on_click=self._save_wav)
        self.btn_wav.setEnabled(False)
        self.play_info = label(NO_CLIP, "small", wrap=True)
        lr = QtWidgets.QHBoxLayout()
        lr.setSpacing(8)
        for w in (self.btn_cap, label("Samples", "small"), self.cb_clip, self.btn_play, label("Volume", "small"),
                  self.vol, self.btn_wav):
            lr.addWidget(w)
        lr.addWidget(self.play_info, 1)
        self.card_listen.add(lr)
        if winsound is None:
            self.btn_play.setToolTip("Playback needs Windows (winsound)")
        root.addWidget(self.card_listen)
        root.addStretch(1)

        self._play_timer = QtCore.QTimer(self)
        self._play_timer.setSingleShot(True)
        self._play_timer.timeout.connect(self._stop)

        # ---- wiring ------------------------------------------------------------------------
        self.redraw = S.Coalescer(self, [("meters", self.render_meters), ("spectrum", self.render_spectrum),
                                         ("envelope", self.render_envelope), ("waterfall", self.render_waterfall),
                                         ("listen", self.load_existing)])
        st = self.store
        st.spectrum.connect(self._on_spectrum)
        st.features.connect(self._on_features)
        for sig in (st.live, st.features, st.hello):
            sig.connect(lambda *_: self.redraw.mark("meters"))
        st.settings.connect(lambda *_: self.redraw.mark("spectrum"))
        for sig in (st.deviceChanged, st.connected, st.disconnected, st.stateChanged):
            sig.connect(self._on_device)
        self.redraw.mark_all()

    # ------------------------------------------------------------------ lifecycle ---
    def on_show(self) -> None:
        self.ensure()
        d = self.ctx.device
        feat = (getattr(d, "features", None) or {}).get(self.mic) if d is not None else None
        S.refresh_spectra(self, [self.mic, self.mic + "_env"], feat.get("cid") if isinstance(feat, dict) else None,
                          missing=False)
        self.redraw.now()

    def _on_features(self, obj: dict) -> None:
        """Spectra this link is not pushed (Bluetooth: the onboard mic, the envelopes) are fetched again after every
        analysis of the shown microphone."""
        if self.is_shown and (obj or {}).get("src") == self.mic:
            S.refresh_spectra(self, [self.mic, self.mic + "_env"], obj.get("cid"))

    def on_hide(self) -> None:
        self.redraw.stop()
        self._stop()

    def on_theme(self) -> None:
        self.redraw.mark("meters", "spectrum", "envelope", "waterfall")

    # ----------------------------------------------------------------------- data ---
    def _dev(self):
        return self.ctx.device

    def _spec(self, name: str):
        d = self._dev()
        return (getattr(d, "spectra", None) or {}).get(name) if d is not None else None

    def _features(self) -> dict | None:
        d = self._dev()
        f = (getattr(d, "features", None) or {}).get(self.mic) if d is not None else None
        return f if isinstance(f, dict) else None

    def ensure(self, force: bool = False) -> None:
        d = self.ctx.connected_device
        if d is None:
            return
        for s in (self.mic, self.mic + "_env"):
            if s not in mp.SLOTS:
                continue
            if not force and (s in (d.spectra or {}) or s in self.requested):
                continue
            self.requested.add(s)
            self.run(S.quietly(d.request_spectrum(s)))

    # -------------------------------------------------------------------- signals ---
    def _on_spectrum(self, spec) -> None:
        name = getattr(spec, "slot_name", None)
        if name == self.mic:
            self.redraw.mark("spectrum", "waterfall")
        elif name == self.mic + "_env":
            self.redraw.mark("envelope")

    def _on_device(self, *_a) -> None:
        self.requested.clear()
        self._stop()
        self.redraw.mark_all()
        if self.is_shown:
            self.ensure()

    # ------------------------------------------------------------------- controls ---
    def _on_mic(self, v) -> None:
        self.mic = v
        self.ctx.prefs.set("ac.mic", v)
        self._stop()
        self.spec.unpin()
        self.ensure()
        self.redraw.mark_all()

    def _on_xscale(self, v) -> None:
        self.logx = v == "log"
        self.ctx.prefs.set("ac.logx", self.logx)
        self.spec.set_log_x(self.logx)
        self.redraw.mark("spectrum")

    def _on_fmax(self, v) -> None:
        self.fmax = str(v)
        self.ctx.prefs.set("ac.fmax", self.fmax)
        self.spec.set_range(20.0, None if self.fmax == "0" else float(self.fmax))
        self.redraw.mark("spectrum")

    def _on_aw(self, on: bool) -> None:
        self.aw = bool(on)
        self.ctx.prefs.set("ac.aw", self.aw)
        self.redraw.mark("spectrum")

    def _on_peaks(self, v) -> None:
        self.npeaks = str(v)
        self.ctx.prefs.set("ac.peaks", self.npeaks)
        self.spec.set_peak_labels(int(self.npeaks))

    def _on_clip(self, v) -> None:
        self.clip_pts = str(v)
        self.ctx.prefs.set("ac.clip", self.clip_pts)

    def _on_setup(self) -> None:
        show_setup(self.ctx, self, ("xmic", "pdm", "analysis"), "Measurement setup · Acoustic")

    def _on_measure(self) -> None:
        S.device_action(self, lambda d: d.measure(), "Measurement started", "Measure failed")

    def _on_refresh(self) -> None:
        if self.ctx.connected_device is None:
            self.toast(S.CONNECT_FIRST, "info")
            return
        self.requested.clear()
        self.ensure(True)

    def _on_reset_zoom(self) -> None:
        self.spec.reset_view()
        self.env.reset_view()
        self.wave.reset_view()

    def _on_cursor(self, c) -> None:
        if not c:
            self.readout.setText(READOUT_HINT)
            return
        f = float(c["f"])
        ftxt = f"{f / 1000:.2f} kHz" if f >= 1000 else f"{f:.1f} Hz"
        v = c.get("value")
        vtxt = f"{v:.1f} {S.esc(c.get('unit') or 'dB')}" if is_num(v) else DASH
        txt = f"<b>{ftxt}</b>&nbsp;&nbsp;&nbsp;<b>{vtxt}</b>"
        if c.get("pinned"):
            txt += "&nbsp;&nbsp;&nbsp;(pinned)"
        self.readout.setText(txt)

    # ------------------------------------------------------------------ rendering ---
    def _db_spectrum(self, s) -> np.ndarray:
        v = np.asarray(s.values, dtype=float)
        f = np.arange(v.size) * float(s.df)
        with np.errstate(divide="ignore", invalid="ignore"):
            db = np.where(v > 0, 20.0 * np.log10(np.where(v > 0, v, 1.0) / S.P_REF), 0.0)
        if self.aw:
            m = f > 0
            db[m] = db[m] + units.a_weight_db(f[m])
        db = np.where(np.isfinite(db), db, 0.0)
        return np.maximum(db, 0.0)

    def render_meters(self) -> None:
        d = self._dev()
        lv = getattr(d, "live", None) if d is not None else None
        f = self._features()
        if f and is_num(f.get("dba")):
            dba = f["dba"]
        elif lv:
            dba = lv.get("xmicDbA") if self.mic == "xmic" else lv.get("pdmDbA")
        else:
            dba = None
        self.gauge.set_value(dba if is_num(dba) else None, f"{dba:.1f}" if is_num(dba) else DASH, "dB(A)", "")
        if f and is_num(f.get("dbspl")):
            pk, cr = f.get("peakdb"), f.get("crest")
            self.g_sub.setText(f"{f['dbspl']:.1f} dB SPL · peak {f'{pk:.1f}' if is_num(pk) else DASH} dB · "
                               f"crest {f'{cr:.1f}' if is_num(cr) else DASH}")
        else:
            self.g_sub.setText("" if lv else ("No data" if S.is_connected(self.ctx) else S.NOT_CONNECTED))
        octs = (f or {}).get("octaves")
        vals = [v if is_num(v) else None for v in octs[:len(OCT_LABELS)]] if isinstance(octs, list) else []
        vals += [None] * (len(OCT_LABELS) - len(vals))
        if any(v is not None for v in vals):
            self.oct.show_bars(OCT_LABELS, vals, ["series3"] * len(OCT_LABELS), value_fmt=lambda v: f"{v:.1f}")
        else:
            self.oct.set_empty_text("Octave bands appear after a measurement" if S.is_connected(self.ctx)
                                    else S.NOT_CONNECTED)
            self.oct.show_bars(OCT_LABELS, [None] * len(OCT_LABELS))
        aw = [float(v + units.a_weight_db(fc)) if v is not None else None for v, fc in zip(vals, OCT_CENTRES)]
        self.oct_table.set_table(["Hz"] + OCT_LABELS,
                                 [["dB SPL"] + [f"{v:.1f}" if v is not None else DASH for v in vals],
                                  ["dB(A)"] + [f"{v:.1f}" if v is not None else DASH for v in aw]],
                                 left_cols=(0,))
        rows = []
        for name, key, fmt, tip in CHARACTER:
            v = (f or {}).get(key)
            rows.append((name, fmt(float(v)) if is_num(v) else DASH, tip))
        self.kv.set_rows(rows)
        # microphone status chip
        hello = getattr(d, "hello", None) if d is not None else None
        sens = (((hello or {}).get("sensors") or {}).get(self.mic)) if isinstance((hello or {}).get("sensors"), dict) \
            else None
        mic_name = dict(MICS)[self.mic]
        if d is None:
            state, txt = "off", "No device"
        elif isinstance(sens, dict) and sens.get("present") is False:
            state, txt = "missing", "not found"
        elif isinstance(sens, dict) and sens.get("enabled") is False:
            state, txt = "off", "disabled in settings"
        elif self.mic == "xmic" and lv and isinstance(lv.get("flags"), dict) and not lv["flags"].get("xmicPlugged"):
            state, txt = "warn", "not plugged in"
        else:
            state, txt = "ok", "ready"
        self.mic_chip.set(f"{mic_name}:", state, txt)

    def render_spectrum(self) -> None:
        ctx = self.ctx
        s = self._spec(self.mic)
        unit_txt = "dB(A)" if self.aw else "dB SPL"
        self.card_spec.set_title(f"{unit_txt} spectrum · {dict(MICS)[self.mic]}")
        top = None if self.fmax == "0" else float(self.fmax)
        if self.spec.max_hz != top:
            self.spec.set_range(20.0, top)
        self.spec.set_log_x(self.logx)
        if s is None or not len(getattr(s, "values", [])):
            self.spec.set_empty_text("Waiting for an audio spectrum…" if S.is_connected(ctx) else S.NOT_CONNECTED)
            self.spec.clear_data()
            self.readout.setText(READOUT_HINT)
            return
        db = self._db_spectrum(s)
        self.spec.set_freq_mode("Hz", None)
        self.spec.set_spectrum(s.df, db, unit_txt, y_label=unit_txt)
        sp = S.speed_hz(ctx, s)
        nyq = float(s.df) * len(s.values)
        self.spec.set_markers([{"f": n * sp, "label": f"{n}X", "color": "series2", "dash": [3, 4]}
                               for n in (1, 2, 3, 4) if n * sp < nyq] if sp else [])
        self.spec.refresh_pinned()

    def render_envelope(self) -> None:
        s = self._spec(self.mic + "_env")
        if s is None or not len(getattr(s, "values", [])):
            self.env.set_empty_text("No envelope spectrum yet" if S.is_connected(self.ctx) else S.NOT_CONNECTED)
            self.env.clear_data()
            return
        unit = s.unit or "Pa"
        self.env.set_freq_mode("Hz", None)
        self.env.set_spectrum(s.df, s.values, unit, y_label=f"Envelope ({unit})")

    def render_waterfall(self) -> None:
        hist = self.store.waterfall.get(self.mic) or []
        n = self.wf.show_spectra(list(hist), S.P_REF, fmax=8000.0, fmin=20.0)
        self.card_wf.set_title(f"Waterfall · {self.mic}")
        self.wf_note.setText(f"{n} spectra, newest at the top; colour = dB SPL, 20 Hz to 8 kHz." if n
                             else "Spectra stack up here as they arrive.")

    # ---------------------------------------------------------------------- listen ---
    def _set_clip(self, w) -> None:
        samples = np.asarray(getattr(w, "samples", []), dtype=float)
        fs = float(getattr(w, "fs", 0) or 0)
        if not samples.size or not fs > 0:
            self.load_existing()
            return
        self.clip = {"samples": samples, "fs": fs, "source": getattr(w, "source_name", None) or self.mic}
        self.wave.set_wave(samples, fs, "Pa", y_label="Pressure (Pa)", name="Pressure")
        self.btn_play.setEnabled(winsound is not None)
        self.btn_wav.setEnabled(True)
        self.play_info.setText(f"{samples.size / fs:.2f} s at {round(fs)} Hz · {samples.size} samples")

    def load_existing(self) -> None:
        d = self._dev()
        w = (getattr(d, "waveforms", None) or {}).get(self.mic) if d is not None else None
        if w is not None and len(getattr(w, "samples", [])):
            self._set_clip(w)
            return
        self.clip = None
        self._stop()
        self.wave.set_empty_text(NO_CLIP)
        self.wave.clear_wave()
        self.btn_play.setEnabled(False)
        self.btn_wav.setEnabled(False)
        self.play_info.setText(NO_CLIP)

    def _capture(self) -> None:
        d = self.ctx.connected_device
        if d is None:
            self.toast(S.CONNECT_FIRST, "info")
            return
        self.btn_cap.setEnabled(False)
        self.btn_cap.setText("Capturing…")
        fut = self.run(d.request_waveform(self.mic, None, int(self.clip_pts)), "Capture failed", self._set_clip)

        def _restore(_f) -> None:
            try:
                self.btn_cap.setEnabled(True)
                self.btn_cap.setText("Capture sound")
            except RuntimeError:
                pass
        fut.add_done_callback(_restore)

    def _play_path(self) -> str:
        self._play_n += 1
        path = os.path.join(tempfile.gettempdir(), f"machinemedic-play-{os.getpid()}-{self._play_n}.wav")
        for old in self._play_files[:-1]:       # the file of the previous playback may still be open briefly
            try:
                os.remove(old)
                self._play_files.remove(old)
            except OSError:
                pass
        self._play_files.append(path)
        return path

    def _toggle_play(self) -> None:
        if self._playing:
            self._stop()
            return
        if not self.clip:
            return
        if winsound is None:
            self.toast("Playback needs Windows (winsound).", "error")
            return
        try:
            data, fs = S.upsample_for_playback(self.clip["samples"], self.clip["fs"])
            gain = (self.vol.value() / 100.0) ** 2
            path = self._play_path()
            S.write_wav(path, data, fs, peak=0.9, fade_s=0.02, gain=gain, remove_dc=True)
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception as e:
            self._stop()
            self.toast(f"Playback failed: {e}", "error")
            return
        self._playing = True
        self.btn_play.setText("Stop")
        self._play_timer.start(int(len(data) / fs * 1000) + 200)

    def _stop(self) -> None:
        self._play_timer.stop()
        if self._playing and winsound is not None:
            try:
                winsound.PlaySound(None, 0)
            except Exception:
                pass
        self._playing = False
        try:
            self.btn_play.setText("Play")
        except RuntimeError:
            pass

    def _save_wav(self) -> None:
        if not self.clip:
            return
        name = f"machinemedic-{self.mic}-{file_stamp()}.wav"
        path = self.ctx.save_path("Save sound as WAV", name, "WAV audio (*.wav);;All files (*.*)")
        if not path:
            return
        try:
            S.write_wav(path, self.clip["samples"], self.clip["fs"], peak=0.98)
        except (OSError, ValueError) as e:
            self.toast(f"Could not save the WAV file: {e}", "error")
            return
        self.toast(f"Saved {os.path.basename(path)}", "ok")

    def closeEvent(self, e) -> None:  # pragma: no cover - window shutdown
        self._stop()
        super().closeEvent(e)


VIEW = AcousticView
