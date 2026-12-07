# SPDX-License-Identifier: MIT
"""Overview (order 10): the manual measurement summary, the page you leave open next to the machine.

Manual analysis is the default since 1.4.0: this page shows measurements, not a diagnosis (findings, machine
health and alarms live on the optional Automatic Diagnostic page, ``view_id "autodiag"``).

* header actions: Measure once, Record / Stop recording (``monitor on|off``), Hold / Resume and
  **Measurement setup…** (sample rates, samples, ranges, window, averages, bands, running speed);
* a status line for Automatic Diagnostic: off (Start… opens its page) / running with its top finding / always on
  with older firmware;
* overall velocity on the ISO 10816 zone scale of the selected machine class (a measurement reference, not a
  diagnosis; the class ``m.iso`` can be changed in the card) with the class limits and the per-axis levels;
* the six bands of the primary axis (mini bar chart with values; :mod:`mmdesk.bands`) and the largest spectral
  peaks (frequency, order, amplitude, nearest marker);
* KPI tiles: acceleration RMS / peak, crest factor, kurtosis, running speed (RPM, Hz, auto / manual, confidence),
  sound level, environment (temperature, humidity, pressure), battery, HF acceleration, displacement p-p;
* the measurement parameters in use per sensor (sample rate, samples, resolution, bandwidth, window, averages,
  capture time, range / gain) and the analysis bands, with editors for the settings the Measurement setup panel
  does not list: the Record capture gap (``mon.gap``), the measurement point (``m.point``) and the ADXL345 bus
  (``adxl.bus``: 3200 Hz needs SPI, applies after a restart);
* sensor chips, a mini velocity spectrum (1X / 2X / 3X markers with their amplitudes, peaks labelled with
  frequency and amplitude) and the session trend of the overall velocity.

Missing values show an em dash, never 0, so "no data" can not be mistaken for "perfect".  Redraws are coalesced
and paused while the page is hidden.
"""
from __future__ import annotations

import re

from ... import bands as six
from ... import dsp, kb, units
from ...qt import Qt, QtWidgets
from ...units import DASH, fmt_duration, fmt_sig, fmt_temp, is_num
from ..base import View
from ..setup_panel import show_setup
from ..widgets import Badge, Card, Gauge, KpiTile, Sparkline, ViewHeader, button, label
from . import _shared as S

HELP = {
    "acc": "Overall acceleration RMS of the primary axis, 10 Hz up to the sensor bandwidth.",
    "peak": "Largest instantaneous acceleration in the capture.",
    "crest": "Peak / RMS. A clean sine is 1.41; impacting pushes it above 4.",
    "kurt": "Kurtosis. 3 is Gaussian noise; a rising value points to impacts.",
    "rpm": "Running speed (1X) used for orders and the six bands: the auto estimate (with its confidence) or the "
           "manual RPM (Measurement setup ▸ Running speed).",
    "mic": "A-weighted sound level (dB SPL scale if the microphone is calibrated).",
    "temp": "Temperature inside the enclosure (a proxy for the surface it is mounted on), humidity and air pressure.",
    "batt": "Li-ion cell voltage and charge estimate.",
    "hf": "Acceleration RMS above the HF band edge (vib.hf) up to the sensor bandwidth, primary axis.",
    "disp": "Displacement peak-to-peak of the primary axis (from the velocity spectrum, vib.lo .. vib.hi).",
}
KPIS = [("acc", "Acceleration RMS"), ("peak", "Acceleration peak"), ("crest", "Crest factor"), ("kurt", "Kurtosis"),
        ("rpm", "Running speed"), ("mic", "Sound level"), ("temp", "Environment"), ("batt", "Battery"),
        ("hf", "HF acceleration"), ("disp", "Displacement p-p")]
SENSOR_BITS = [("adxl", 0, "ADXL345"), ("imu", 1, "IMU"), ("pdm", 2, "PDM mic"), ("xmic", 3, "Ext mic"),
               ("env", 4, "Env"), ("batt", 5, "Battery")]
SPEC_SLOTS = ("adxl_z", "adxl_y", "adxl_x")
ZONE_BADGE = ["ok", "watch", "warn", "alarm"]
AXIS_TOKENS = {"x": "series1", "y": "series2", "z": "series3"}
# sensor, name, rate key, samples key, range / gain key, vibration?
PARAM_SENSORS = [("adxl", "ADXL345", "adxl.odr", "adxl.n", "adxl.range", True),
                 ("imu", "IMU", "imu.odr", "imu.n", "imu.range", True),
                 ("xmic", "Ext mic", "xmic.rate", "xmic.n", "xmic.gain", False),
                 ("pdm", "PDM mic", "pdm.rate", "pdm.n", "pdm.gain", False)]
AVG_MODE = {"Linear": "linear", "Peak hold": "peak hold", "Exponential": "exp."}


def _hz(v) -> str:
    """Compact frequency for the parameter table: ``800 Hz``, ``32 kHz``."""
    if not is_num(v):
        return DASH
    return f"{v / 1000:g} kHz" if v >= 10000 else f"{v:,.0f} Hz"
RECORD_TIP = ("Start continuous captures (spectra, features, six bands) and the trend log; Automatic Diagnostic "
              "is separate (its own page)")


def _sig3(x: float) -> float:
    """Round to 3 significant digits (gauge boundary labels in in/s)."""
    return float(f"{x:.3g}")


def _rate_hz(ctx, key: str) -> float | None:
    """Sample rate of a rate setting: enum16 values are Hz; the IMU's enum options read '~800 Hz'."""
    d = S.setting_desc(ctx, key) or {}
    raw = S.setting_raw(ctx, key)
    if raw is None:
        return None
    if d.get("type") == "enum":
        opts = d.get("options") or []
        try:
            m = re.search(r"([\d.]+)", str(opts[int(float(raw))]).replace(",", ""))
            return float(m.group(1)) if m else None
        except (TypeError, ValueError, IndexError):
            return None
    try:
        v = float(raw)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


class OverviewView(View):
    view_id, title, subtitle, icon, order = "overview", "Overview", "Manual measurement summary", "overview", 10
    scrollable = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 16)
        root.setSpacing(12)

        # ---- header ------------------------------------------------------------
        self.header = ViewHeader("Overview", "Manual measurement summary")
        self.btn_measure = button("Measure once", "primary", on_click=self._on_measure,
                                  tip="One capture and analysis now (shortcut M)")
        self.btn_record = button("Record", "record", checkable=True, on_click=self._on_record, tip=RECORD_TIP)
        self.btn_hold = button("Hold", None, on_click=self._on_hold, tip="Freeze the device display and live values")
        self.btn_setup = button("Measurement setup…", None, on_click=self._on_setup,
                                tip="Sample rates, samples, ranges, window, averages, bands and running speed")
        for b in (self.btn_measure, self.btn_record, self.btn_hold, self.btn_setup):
            self.header.add(b)
        root.addWidget(self.header)

        # ---- Automatic Diagnostic status line ---------------------------------------
        self.ad_frame = QtWidgets.QFrame()
        self.ad_frame.setObjectName("cardSoft")
        al = QtWidgets.QHBoxLayout(self.ad_frame)
        al.setContentsMargins(12, 7, 8, 7)
        al.setSpacing(10)
        self.ad_chip = S.DotChip("Automatic Diagnostic", "off", "off")
        self.ad_text = label("", "small", wrap=True)
        self.ad_btn = button("Start…", "sm", on_click=lambda: self.ctx.navigate("autodiag"),
                             tip="Open the Automatic Diagnostic page (setup, start / stop, results, alarms)")
        al.addWidget(self.ad_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        al.addWidget(self.ad_text, 1)
        al.addWidget(self.ad_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.ad_frame)

        # ---- hero row: velocity | six bands | peaks ------------------------------------------
        hero = QtWidgets.QHBoxLayout()
        hero.setSpacing(12)
        self.card_vel = Card("Overall velocity · ISO reference")
        self.zone_badge = Badge(DASH, "muted")
        self.card_vel.add_header_widget(self.zone_badge)
        self.gauge = Gauge(0.0, 6.75)
        self.gauge.setMinimumHeight(190)
        self.gauge.setToolTip("Velocity RMS (vib.lo .. vib.hi) on the ISO 10816 zone scale of the machine class: a "
                              "measurement reference, not a diagnosis")
        self.card_vel.add(self.gauge, 1)
        self.vel_sub = label("ISO zone of the overall velocity", "small", wrap=True)
        self.vel_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.card_vel.add(self.vel_sub)
        self.vel_axes = label("", "small", wrap=True)
        self.vel_axes.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.card_vel.add(self.vel_axes)
        self.iso_field = S.SettingField(ctx, "m.iso", "Machine class", vertical=False, min_width=150, max_width=230)
        self.iso_field.applied.connect(lambda _k: self.redraw.mark("live"))
        self.card_vel.add(self.iso_field)

        self.card_bands = Card("Six bands")
        self.card_bands.add_header_widget(button("Six Bands ›", "ghost", tip="Open the six-band analysis",
                                                 on_click=lambda: self.ctx.navigate("bands")))
        self.bands_chart = S.BarChart(y_label="mm/s RMS", min_height=200, empty_text="The six bands appear after a "
                                                                                     "measurement")
        self.card_bands.add(self.bands_chart, 1)
        self.bands_sub = label("", "small", wrap=True)
        self.card_bands.add(self.bands_sub)

        self.card_peaks = Card("Largest peaks")
        self.card_peaks.add_header_widget(button("Vibration ›", "ghost", tip="Open the spectrum with cursors",
                                                 on_click=lambda: self.ctx.navigate("vibration")))
        self.peaks = S.ReadoutTable(max_visible_rows=8)
        self.peaks.setToolTip("The strongest lines of the primary axis' velocity spectrum")
        self.card_peaks.add(self.peaks)
        self.peaks_empty = label("Peaks appear after a measurement.", "muted", wrap=True)
        self.peaks_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.card_peaks.add(self.peaks_empty)
        self.peaks_sub = label("", "small", wrap=True)
        self.card_peaks.add(self.peaks_sub)
        self.card_peaks.body.addStretch(1)
        for w, s in ((self.card_vel, 4), (self.card_bands, 5), (self.card_peaks, 5)):
            hero.addWidget(w, s)
        root.addLayout(hero)

        # ---- KPI tiles --------------------------------------------------------------
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(12)
        self.kpi: dict[str, KpiTile] = {}
        for i, (key, title) in enumerate(KPIS):
            t = KpiTile(title)
            t.setToolTip(HELP.get(key, ""))
            self.kpi[key] = t
            grid.addWidget(t, i // 5, i % 5)
        for c in range(5):
            grid.setColumnStretch(c, 1)
        root.addLayout(grid)

        # ---- measurement parameters | sensors -----------------------------------------------
        prow = QtWidgets.QHBoxLayout()
        prow.setSpacing(12)
        self.card_params = Card("Measurement parameters in use")
        self.card_params.add_header_widget(button("Measurement setup…", "sm", on_click=self._on_setup))
        self.params = S.ReadoutTable(max_visible_rows=6)
        self.card_params.add(self.params)
        self.params_note = label("", "small", wrap=True)
        self.card_params.add(self.params_note)
        # settings of a manual measurement that the Measurement setup panel does not list
        self.gap_field = S.SettingField(ctx, "mon.gap", "Record: pause between captures", min_width=100,
                                        max_width=150)
        self.point_field = S.SettingField(ctx, "m.point", "Measurement point", min_width=120, max_width=170)
        self.bus_field = S.SettingField(ctx, "adxl.bus", "ADXL345 bus (3200 Hz needs SPI)", min_width=100,
                                        max_width=150)
        self.card_params.add(S.flow(self.gap_field, self.point_field, self.bus_field, spacing=16))
        self.card_sensors = Card("Sensors")
        self.chips_box = S.flow()
        self.chips_lay = self.chips_box.layout()
        self.chips: dict[str, S.DotChip] = {}
        for sid, _bit, name in SENSOR_BITS:
            c = S.DotChip(name, "off", "")
            self.chips[sid] = c
            self.chips_lay.addWidget(c)
        self.chip_profile = S.DotChip("Profile", "plain")
        self.chips_lay.addWidget(self.chip_profile)
        self.chips_none = label("No device connected.", "muted")
        self.card_sensors.add(self.chips_box)
        self.card_sensors.add(self.chips_none)
        self.card_sensors.body.addStretch(1)
        prow.addWidget(self.card_params, 2)
        prow.addWidget(self.card_sensors, 1)
        root.addLayout(prow)
        self._chips_key: object = None

        # ---- spectrum + session ---------------------------------------------------------
        bottom = QtWidgets.QHBoxLayout()
        bottom.setSpacing(12)
        self.card_spec = Card("Velocity spectrum (ADXL345, primary axis)")
        self.spec = S.SpecPlot(y_label="Velocity (mm/s RMS)", min_height=250, max_hz=500, peak_labels=3,
                               empty_text="Waiting for the first spectrum…")
        self.card_spec.add(self.spec, 1)
        self.card_spec.add(S.note("Peaks: frequency and amplitude. Hover for values, click to pin a cursor with its "
                                  "harmonics, scroll to zoom; the Vibration page has the cursor read-outs."))
        bottom.addWidget(self.card_spec, 2)
        self.card_session = Card("Session: overall velocity")
        self.spark = Sparkline(color_name="accent")
        self.spark.setMinimumHeight(110)
        self.card_session.add(self.spark, 1)
        self.session_info = label("Collecting…", "small", wrap=True)
        self.card_session.add(self.session_info)
        bottom.addWidget(self.card_session, 1)
        root.addLayout(bottom)
        root.addStretch(1)

        # ---- wiring ---------------------------------------------------------------------
        self.redraw = S.Coalescer(self, [("live", self.render_live), ("autodiag", self.render_autodiag),
                                         ("features", self.render_features), ("params", self.render_params),
                                         ("spectrum", self.render_spectrum), ("session", self.render_session),
                                         ("chips", self.render_chips)])
        st = self.store
        st.live.connect(lambda *_: self.redraw.mark("live", "session", "chips"))
        st.diag.connect(lambda *_: self.redraw.mark("autodiag"))
        st.autodiag.connect(lambda *_: self.redraw.mark("autodiag", "live"))
        st.features.connect(lambda *_: self.redraw.mark("features", "params", "live"))
        st.spectrum.connect(self._on_spectrum)
        st.settings.connect(lambda *_: self.redraw.mark("spectrum", "live", "features", "params"))
        st.schema.connect(lambda *_: self.redraw.mark("spectrum", "live", "features", "params"))
        for sig in (st.deviceChanged, st.stateChanged, st.connected, st.disconnected, st.hello):
            sig.connect(self._on_device)
        self.ctx.prefs.changed.connect(self._on_pref)
        self.redraw.mark_all()

    # ------------------------------------------------------------------ lifecycle ---
    def on_show(self) -> None:
        self._chips_key = None
        self.redraw.now()

    def on_hide(self) -> None:
        self.redraw.stop()

    def on_theme(self) -> None:
        self._chips_key = None
        self.redraw.mark_all()

    def _on_device(self, *_a) -> None:
        self._chips_key = None
        self.redraw.mark_all()

    def _on_spectrum(self, spec) -> None:
        name = getattr(spec, "slot_name", None)
        if name in SPEC_SLOTS:
            self.redraw.mark("spectrum", "features", "params")

    def _on_pref(self, key: str, _v) -> None:
        if str(key).startswith("units."):
            self.redraw.mark("live", "spectrum", "session", "features")

    # ------------------------------------------------------------------- actions ---
    def _live(self) -> dict | None:
        d = self.ctx.device
        return getattr(d, "live", None) if d is not None else None

    def _recording(self) -> bool:
        lv = self._live()
        return bool(lv) and lv.get("modeName") == "monitor"

    def _on_record(self) -> None:
        on = not self._recording()
        self.btn_record.setChecked(not on)          # the LIVE state decides, not the click
        S.device_action(self, lambda d: d.monitor(on), "Recording started" if on else "Recording stopped",
                        "Record failed", lambda _r: self.redraw.mark("live"))

    def _on_measure(self) -> None:
        S.device_action(self, lambda d: d.measure(), "Measurement started", "Measure failed")

    def _on_hold(self) -> None:
        lv = self._live() or {}
        on = not bool((lv.get("flags") or {}).get("hold"))
        S.device_action(self, lambda d: d.hold(on), "Display held" if on else "Live updates resumed", "Hold failed",
                        lambda _r: self.redraw.mark("live"))

    def _on_setup(self) -> None:
        show_setup(self.ctx, self, ("adxl", "imu", "xmic", "pdm", "analysis", "bands", "speed"), "Measurement setup")

    # ------------------------------------------------------------------- helpers ---
    def _features(self, src: str = "adxl") -> dict | None:
        d = self.ctx.device
        f = (getattr(d, "features", None) or {}).get(src) if d is not None else None
        return f if isinstance(f, dict) else None

    def _vib_src(self) -> str:
        """The vibration sensor the summary uses: the ADXL345, else the onboard IMU when only it has data."""
        if self._features("adxl") is None and self._features("imu") is not None:
            return "imu"
        return "adxl"

    def _primary(self, src: str) -> str:
        a = (self._features(src) or {}).get("primary")
        return a if a in ("x", "y", "z") else "z"

    def _axis_feat(self, src: str, axis: str) -> dict | None:
        ax = (self._features(src) or {}).get("axes")
        a = ax.get(axis) if isinstance(ax, dict) else None
        return a if isinstance(a, dict) else None

    def _iso(self) -> tuple[dict, float]:
        cls = S.setting_index(self.ctx, "m.iso", 0)
        lim = units.iso_limits(cls)
        return lim, round(lim["cd"] * 1.5 * 100) / 100

    # ----------------------------------------------------------------- rendering ---
    def render_live(self) -> None:
        ctx = self.ctx
        lv = self._live()
        k, vunit = S.display_factor(ctx, "vel")
        vdec = S.vel_decimals(ctx)
        lim, vmax = self._iso()
        conv = (lambda x: x * k) if k == 1 else (lambda x: _sig3(x * k))
        self.gauge.set_range(0.0, conv(vmax))
        self.gauge.set_zones([(conv(lim["ab"]), "zoneA", "A"), (conv(lim["bc"]), "zoneB", "B"),
                              (conv(lim["cd"]), "zoneC", "C"), (conv(vmax), "zoneD", "D")])
        # header buttons
        rec = self._recording()
        self.btn_record.setChecked(rec)
        self.btn_record.setText("Stop recording" if rec else "Record")
        self.btn_record.setToolTip("Stop the continuous captures" if rec else RECORD_TIP)
        held = bool(((lv or {}).get("flags") or {}).get("hold"))
        self.btn_hold.setText("Resume" if held else "Hold")
        ab, bc, cd = (S.fmt_fixed(lim[z] * k, vdec) for z in ("ab", "bc", "cd"))
        limits = f"{lim['label']}: A<{ab}  B<{bc}  C<{cd} {vunit} (zone D above)"
        if not lv:
            self.gauge.set_value(None, DASH, vunit, "")
            for t in self.kpi.values():
                t.set(DASH, "", "")
            self.zone_badge.set(DASH, "muted")
            self.zone_badge.show()
            self.vel_sub.setText(S.NOT_CONNECTED if not S.is_connected(ctx) else "Waiting for data…")
            self.vel_axes.setText(limits if S.is_connected(ctx) else "")
            return

        vel = lv.get("velRms")
        zn = lv.get("isoZoneName")
        zi = lv.get("isoZone")
        if zn not in kb.ZONES and is_num(vel):            # older LIVE without a zone: from the class limits
            zi = units.iso_zone_of(vel, S.setting_index(ctx, "m.iso", 0))
            zn = units.ZONES[zi] if zi is not None else None
        self.gauge.set_value(vel * k if is_num(vel) else None, S.fmt_fixed(vel * k, vdec) if is_num(vel) else DASH,
                             f"{vunit} RMS", f"{zn} · {kb.ZONES[zn]['title']}" if zn in kb.ZONES else "",
                             f"zone{zn}" if zn in kb.ZONES else "muted")
        self.zone_badge.set(f"Zone {zn}" if zn else DASH,
                            ZONE_BADGE[zi] if isinstance(zi, int) and 0 <= zi < 4 else "muted")
        self.zone_badge.show()
        self.vel_sub.setText(limits)
        flags = lv.get("flags") or {}

        ka, aunit = S.display_factor(ctx, "acc")
        adec = S.acc_decimals(ctx)
        src = self._vib_src()
        prim = self._primary(src)
        acc, pk = lv.get("accRms"), lv.get("accPeak")
        self.kpi["acc"].set(S.fmt_fixed(acc * ka, adec) if is_num(acc) else DASH, aunit,
                            f"RMS, axis {prim.upper()} (primary)")
        p2p = (self._axis_feat(src, prim) or {}).get("p2p")
        self.kpi["peak"].set(S.fmt_fixed(pk * ka, adec) if is_num(pk) else DASH, aunit,
                             f"peak-to-peak {S.fmt_fixed(p2p * ka, adec)} {aunit}" if is_num(p2p) else "0-peak")
        cr = lv.get("crest")
        self.kpi["crest"].set(S.fmt_fixed(cr, 2), "", ("impulsive" if cr > 6 else "elevated" if cr > 4 else "normal")
                              if is_num(cr) else "")
        ku = lv.get("kurtosis")
        self.kpi["kurt"].set(S.fmt_fixed(ku, 2), "", ("strong impacting" if ku > 6 else "some impacting" if ku > 4
                                                      else "near Gaussian") if is_num(ku) else "")
        self._render_speed(lv)
        xm, pm = lv.get("xmicDbA"), lv.get("pdmDbA")
        fx, fp = self._features("xmic") or {}, self._features("pdm") or {}
        if is_num(xm):
            extra = [f"{fx['dbspl']:.1f} dB SPL" if is_num(fx.get("dbspl")) else "",
                     f"peak {fx['peakdb']:.1f} dB" if is_num(fx.get("peakdb")) else "",
                     f"onboard {pm:.1f} dB(A)" if is_num(pm) else ""]
            self.kpi["mic"].set(f"{xm:.1f}", "dB(A)", "external mic · " + " · ".join(e for e in extra if e))
        elif is_num(pm):
            extra = [f"{fp['dbspl']:.1f} dB SPL" if is_num(fp.get("dbspl")) else ""]
            self.kpi["mic"].set(f"{pm:.1f}", "dB(A)", "onboard mic" + (" · " + extra[0] if extra[0] else ""))
        else:
            self.kpi["mic"].set(DASH, "dB(A)", "" if flags.get("xmicPlugged") else "no microphone data")
        tu = (ctx.units() or {}).get("temp")
        tc, hum, pres = lv.get("tempC"), lv.get("humidity"), lv.get("pressureHpa")
        ttext = fmt_temp(tc, tu)
        tval, _, tunit = ttext.partition(" ") if is_num(tc) else (DASH, "", units.unit_label("temp", tu))
        env = [f"{round(hum)} % RH" if is_num(hum) else "", f"{pres:,.1f} hPa" if is_num(pres) else ""]
        self.kpi["temp"].set(tval, tunit, " · ".join(e for e in env if e))
        bp, bv = lv.get("battPct"), lv.get("battV")
        usb = bool(flags.get("usbPower"))
        vtxt = f"{bv:.2f} V" if is_num(bv) and bv > 0.5 else ""
        self.kpi["batt"].set(f"{round(bp)}" if is_num(bp) else DASH, "%",
                             vtxt + ((" · " if vtxt else "") + "USB power" if usb else ""))
        hf = lv.get("hfRms")
        hf_lo = S.setting_num(ctx, "vib.hf", None)
        self.kpi["hf"].set(S.fmt_fixed(hf * ka, adec) if is_num(hf) else DASH, aunit,
                           f"RMS above {hf_lo:,.0f} Hz (vib.hf)" if is_num(hf_lo) else "RMS above the HF band edge")
        kd, dunit = S.display_factor(ctx, "disp")
        dpp = (self._axis_feat(src, prim) or {}).get("dispP2P")
        self.kpi["disp"].set(fmt_sig(dpp * kd, 3) if is_num(dpp) else DASH, dunit,
                             f"peak-to-peak, axis {prim.upper()}" if is_num(dpp) else "after a measurement")

    def _render_speed(self, lv: dict) -> None:
        rpm, conf = lv.get("rpm"), lv.get("speedConf")
        sp = (self._features(self._vib_src()) or {}).get("speed")
        sp = sp if isinstance(sp, dict) else {}
        manual = sp.get("src") == "manual" or (not sp and S.setting_index(self.ctx, "m.speed", 0) == 1)
        if is_num(rpm) and rpm > 0:
            how = "manual RPM" if manual else (f"auto, {round(conf * (100 if conf <= 1 else 1))} % confidence"
                                               if is_num(conf) else "auto estimate")
            self.kpi["rpm"].set(f"{round(rpm):,}", "RPM", f"1X = {rpm / 60:.2f} Hz · {how}")
        else:
            self.kpi["rpm"].set(DASH, "RPM", "speed unknown")
            self.kpi["rpm"].sub.setToolTip("Set the speed in Measurement setup ▸ Running speed (Speed mode Manual) "
                                           "or wait for the auto estimate")

    def render_autodiag(self) -> None:
        d = self.ctx.device
        if d is None or not S.is_connected(self.ctx):
            self.ad_chip.set("Automatic Diagnostic", "off", "")
            self.ad_text.setText("Not connected. Manual analysis is the default; Automatic Diagnostic (findings, "
                                 "machine health, alarms) is optional.")
            self.ad_btn.setText("Open…")
            return
        ad = getattr(d, "autodiag", None) or {}
        supported, on = bool(ad.get("supported")), bool(ad.get("on"))
        setup = "Machine details" if ad.get("setup") == "profile" else "Auto"
        diag = getattr(d, "diag", None)
        found = diag.get("findings") if isinstance(diag, dict) else None
        top = None
        if isinstance(found, list) and found:
            fs = [f for f in found if isinstance(f, dict)]
            if fs:
                top = max(fs, key=lambda f: (S.sev_level(f), f.get("c") if is_num(f.get("c")) else 0))
        if top is not None:
            lvl = S.sev_level(top)
            name = top.get("name") or kb.get(top.get("f"))["name"]
            conf = f", {int(top['c'])} %" if is_num(top.get("c")) else ""
            res = f"top finding: {name} ({kb.sev(lvl)['label']}{conf})"
        elif isinstance(found, list):
            res = "no faults found"
        else:
            res = "waiting for the first result"
        if supported and on:
            self.ad_chip.set("Automatic Diagnostic", "ok", "running")
            self.ad_text.setText(f"{setup} setup · {res}")
            self.ad_btn.setText("Open…")
        elif on:                                           # firmware before 1.4.0 diagnoses every capture
            fw = (getattr(d, "hello", None) or {}).get("fw") or "?"
            self.ad_chip.set("Automatic Diagnostic", "info", "always on")
            self.ad_text.setText(f"Firmware {fw} diagnoses every capture (start / stop needs 1.4.0) · {res}")
            self.ad_btn.setText("Open…")
        else:
            self.ad_chip.set("Automatic Diagnostic", "off", "off")
            self.ad_text.setText("Manual analysis: measurements only, no findings or alarms. Start Automatic "
                                 "Diagnostic on its page for findings, machine health and alarms.")
            self.ad_btn.setText("Start…" if supported else "Open…")

    def render_features(self) -> None:
        ctx = self.ctx
        k, vunit = S.display_factor(ctx, "vel")
        src = self._vib_src()
        prim = self._primary(src)
        sname = "ADXL345" if src == "adxl" else "IMU"
        # per-axis velocity under the gauge
        parts = []
        for a in ("x", "y", "z"):
            v = (self._axis_feat(src, a) or {}).get("velRms")
            if is_num(v):
                parts.append(f"{a.upper()} {fmt_sig(v * k, 3)}")
        self.vel_axes.setText((f"Per axis ({sname}, {vunit} RMS): " + " · ".join(parts)) if parts else
                              ("Per-axis levels appear after a measurement." if S.is_connected(ctx) else ""))
        # six bands of the primary axis
        d = ctx.device
        try:
            bands, source = six.for_axis(d, src, prim) if d is not None else (None, "")
        except Exception:
            bands, source = None, ""
        self.card_bands.set_title(f"Six bands · {sname} {prim.upper()} (primary)")
        self.bands_chart.set_labels(None, f"{vunit} RMS")
        vals = [b.rms * k if is_num(b.rms) else None for b in bands] if bands else [None] * 6
        if not S.is_connected(ctx):
            self.bands_chart.set_empty_text(S.NOT_CONNECTED)
        elif bands is None or not any(v is not None for v in vals):
            info = S.speed_info(ctx, src)
            self.bands_chart.set_empty_text("No running speed: the bands need 1X" if not info.get("hz") and
                                            (self._features(src) or ctx.device.spectra) else
                                            "The six bands appear after a measurement")
        self.bands_chart.show_bars(list(six.BAND_NAMES), vals, [AXIS_TOKENS.get(prim, "series1")] * 6,
                                   value_fmt=lambda v: fmt_sig(v, 3))
        f1 = S.bands_f1(bands)
        if bands and any(v is not None for v in vals):
            tot = six.total_rms(bands)
            dom = max((b for b in bands if is_num(b.rms)), key=lambda b: b.rms, default=None)
            txt = f"1X = {f1:.2f} Hz · " if f1 else ""
            txt += f"total {fmt_sig(tot * k, 3)} {vunit}" if is_num(tot) else ""
            if dom is not None and is_num(dom.pct):
                txt += f" · largest {dom.name} ({dom.pct:.0f} % of the energy)"
            txt += " · " + ("from the device" if source == "device" else "computed from the spectrum")
            self.bands_sub.setText(txt)
        else:
            self.bands_sub.setText("Velocity in six bands of the running speed (Sub-sync, 1X, 2X, 3X, 4-10X, >10X).")
        # largest peaks
        self._render_peaks(src, prim, k, vunit)

    def _render_peaks(self, src: str, prim: str, k: float, vunit: str) -> None:
        ctx = self.ctx
        info = S.speed_info(ctx, src)
        sp = info.get("hz")
        peaks = (self._axis_feat(src, prim) or {}).get("peaks")
        lst: list[tuple[float, float]] = []
        origin = "device"
        if isinstance(peaks, list):
            for p in peaks[:8]:
                if isinstance(p, (list, tuple)) and len(p) >= 2 and is_num(p[0]) and is_num(p[1]):
                    lst.append((float(p[0]), float(p[1])))
        if not lst:                                        # older data: from the velocity spectrum
            d = ctx.device
            s = (getattr(d, "spectra", None) or {}).get(f"{src}_{prim}") if d is not None else None
            if s is not None and len(getattr(s, "values", [])) > 8:
                origin = "spectrum"
                vel = S.convert_spectrum(s.values, s.df, "vel", S.vel_low(ctx), S.vel_high(ctx))
                try:
                    lst = dsp.find_peaks(s.freqs, vel, count=6, fmin=S.vel_low(ctx), min_rel_db=8.0)
                except Exception:
                    lst = []
        lst = sorted(lst, key=lambda p: -p[1])[:6]
        sname = "ADXL345" if src == "adxl" else "IMU"
        self.card_peaks.set_title(f"Largest peaks · {sname} {prim.upper()} velocity")
        if not lst:
            self.peaks.clear_table()
            self.peaks.hide()
            self.peaks_empty.setText("Peaks appear after a measurement." if S.is_connected(ctx) else S.NOT_CONNECTED)
            self.peaks_empty.show()
            self.peaks_sub.setText("")
            return
        lines = S.order_lines(ctx, sp)
        rows = []
        for i, (f, a) in enumerate(lst):
            near = min((m for m in lines if abs(m["f"] - f) <= max(0.025 * f, 1.0)), key=lambda m: abs(m["f"] - f),
                       default=None)
            rows.append([str(i + 1), S.fmt_freq_pref(ctx, f, sp), S.fmt_order(f, sp, 2), fmt_sig(a * k, 3),
                         near["label"] if near else ""])
        self.peaks.set_table(["#", "Frequency", "Order", f"Amp ({vunit})", "Near"], rows, left_cols=(0, 4),
                             stretch=(1, 2, 3))
        self.peaks_empty.hide()
        self.peaks.show()
        self.peaks_sub.setText(("Firmware peak list" if origin == "device" else "Local maxima of the spectrum") +
                               ("; orders of " + f"{sp:.2f} Hz" if sp else "; no speed: orders unknown"))

    def render_params(self) -> None:
        ctx = self.ctx
        d = ctx.device
        if d is None or not S.is_connected(ctx):
            self.params.clear_table()
            self.params.hide()
            self.params_note.setText(S.NOT_CONNECTED)
            return
        win = d.get_text("fft.win") if S.setting_raw(ctx, "fft.win") is not None else DASH
        navg = S.setting_num(ctx, "fft.avg", None)
        avg_mode = d.get_text("fft.avgmode") if S.setting_raw(ctx, "fft.avgmode") is not None else ""
        avg_mode = AVG_MODE.get(avg_mode, avg_mode.lower())
        rows, tips = [], []
        for sid, name, rate_key, n_key, rng_key, vib in PARAM_SENSORS:
            en = S.setting_raw(ctx, f"{sid}.en")
            if en is not None and str(en).lower() in ("0", "false", "off"):
                rows.append([name, "off", "", "", "", "", "", "", ""])
                tips.append(f"{name} is disabled ({sid}.en)")
                continue
            feat = self._features(sid) or {}
            from_feat = bool(feat)
            fs = feat.get("fs") if is_num(feat.get("fs")) else _rate_hz(ctx, rate_key)
            n = feat.get("n") if is_num(feat.get("n")) else S.setting_num(ctx, n_key, None)
            if vib:
                df = feat.get("df") if is_num(feat.get("df")) else (fs / n if is_num(fs) and is_num(n) and n else None)
                bw = feat.get("fmax") if is_num(feat.get("fmax")) else (0.45 * fs if is_num(fs) else None)
                spec = (getattr(d, "spectra", None) or {}).get(f"{sid}_z")
                done = getattr(spec, "averages", None) if spec is not None else None
                avg = (f"{int(navg)} {avg_mode}".strip() if is_num(navg) else DASH) + \
                      (f" ({int(done)} in view)" if is_num(done) and is_num(navg) and navg > 1 else "")
            else:
                fft_n = feat.get("fftN") if is_num(feat.get("fftN")) else S.setting_num(ctx, "audio.fft", None)
                df = feat.get("df") if is_num(feat.get("df")) else (fs / fft_n if is_num(fs) and is_num(fft_n) else None)
                bw = fs / 2 if is_num(fs) else None
                seg = feat.get("seg") if is_num(feat.get("seg")) else (
                    max(1, int(n // fft_n) * 2 - 1) if is_num(n) and is_num(fft_n) and fft_n else None)
                avg = f"{int(seg)} × {int(fft_n):,}" if is_num(fft_n) and is_num(seg) else DASH
            cap = n / fs if is_num(n) and is_num(fs) and fs > 0 else None
            rng = d.get_text(rng_key) if S.setting_raw(ctx, rng_key) is not None else ""
            rng = (f"±{rng.replace('g', ' g')}" if vib else f"gain {rng.split()[0]}") if rng else DASH
            rows.append([name, _hz(fs), f"{int(n):,}" if is_num(n) else DASH,
                         f"{fmt_sig(df, 3)} Hz" if is_num(df) else DASH, f"0–{_hz(bw)}" if is_num(bw) else DASH,
                         win or DASH, avg, (f"{cap:.3f} s" if cap < 1 else f"{cap:.2f} s") if is_num(cap) else DASH,
                         rng])
            tips.append((f"{name}: values of the last capture (FEATURES)" if from_feat else
                         f"{name}: from the settings (no capture yet)") +
                        ("" if vib else "; averages = Welch segments × FFT size"))
        self.params.set_table(["Sensor", "Sample rate", "Samples", "Δf", "Bandwidth", "Window", "Averages",
                               "Capture", "Range"], rows, left_cols=(0, 5, 6, 8), tips=tips)
        self.params.show()
        lo, hi = S.setting_num(ctx, "vib.lo", None), S.setting_num(ctx, "vib.hi", None)
        hf = S.setting_num(ctx, "vib.hf", None)
        ea = (S.setting_num(ctx, "enva.lo", None), S.setting_num(ctx, "enva.hi", None))
        em = (S.setting_num(ctx, "envm.lo", None), S.setting_num(ctx, "envm.hi", None))
        parts = []
        if is_num(lo) and is_num(hi):
            parts.append(f"velocity band {lo:g}–{hi:,.0f} Hz")
        if is_num(hf):
            parts.append(f"HF band from {hf:,.0f} Hz")
        if all(is_num(x) for x in ea):
            parts.append(f"envelope {ea[0]:,.0f}–{ea[1]:,.0f} Hz")
        if all(is_num(x) for x in em):
            parts.append(f"mic envelope {em[0]:,.0f}–{em[1]:,.0f} Hz")
        edges = six.edges_from(d)
        parts.append("six-band edges " + " / ".join(six._ord(e) for e in edges) + "X")
        self.params_note.setText("Analysis: " + " · ".join(parts) + ". Capture = samples / sample rate (one "
                                 "spectrum; averages combine that many captures).")

    def render_spectrum(self) -> None:
        ctx = self.ctx
        d = ctx.device
        spectra = (getattr(d, "spectra", None) or {}) if d is not None else {}
        prim = self._primary("adxl")
        order = [f"adxl_{prim}"] + [s for s in SPEC_SLOTS if s != f"adxl_{prim}"]
        name = next((n for n in order if spectra.get(n) is not None), None)
        s = spectra.get(name) if name else None
        k, unit = S.display_factor(ctx, "vel")
        if s is None or not len(getattr(s, "values", [])):
            self.spec.set_empty_text("Waiting for the first spectrum…" if S.is_connected(ctx) else S.NOT_CONNECTED)
            self.spec.clear_data()
            return
        self.card_spec.set_title(f"Velocity spectrum (ADXL345, axis {str(s.axis_name or prim).upper()})")
        lo, hi = S.vel_low(ctx), S.vel_high(ctx)
        vals = S.scaled(S.convert_spectrum(s.values, s.df, "vel", lo, hi), k)
        sp = S.speed_hz(ctx, s)
        self.spec.set_freq_mode(S.freq_mode(ctx), sp)
        self.spec.set_spectrum(s.df, vals, unit, y_label=f"Velocity ({unit} RMS)")
        self.spec.set_bands([(0.0, lo), (hi, s.df * len(vals))])
        marks = []
        if sp:
            for n in (1, 2, 3):
                p = S.peak_in_window(self.spec._freqs, vals, n * sp, 2)
                val = f" {fmt_sig(p[1], 3)}" if p is not None and is_num(p[1]) and p[1] > 0 else ""
                marks.append({"f": n * sp, "label": f"{n}X{val}", "color": "series2",
                              "dash": None if n == 1 else [4, 4]})
        self.spec.set_markers(marks)

    def render_session(self) -> None:
        hist = list(self.store.live_history)[-600:]
        k, unit = S.display_factor(self.ctx, "vel")
        vals = [x.get("velRms") * k for x in hist if is_num(x.get("velRms"))]
        self.spark.set_values(vals)
        if len(hist) > 1 and is_num(hist[-1].get("receivedAt")) and is_num(hist[0].get("receivedAt")):
            span = hist[-1]["receivedAt"] - hist[0]["receivedAt"]
            rng = (f" · min {fmt_sig(min(vals), 3)} · max {fmt_sig(max(vals), 3)} {unit} RMS" if vals else "")
            self.session_info.setText(f"{len(hist)} samples · {fmt_duration(span)} of this session{rng}")
        else:
            self.session_info.setText("Collecting…")

    def render_chips(self) -> None:
        d = self.ctx.device
        hello = getattr(d, "hello", None) if d is not None else None
        lv = getattr(d, "live", None) if d is not None else None
        key = None if not hello and not lv else (
            (lv or {}).get("modeName"), (lv or {}).get("sensorsPresent"), (lv or {}).get("sensorsEnabled"),
            ((lv or {}).get("flags") or {}).get("xmicPlugged"), (lv or {}).get("activeProfile"), bool(hello))
        if key == self._chips_key and key is not None:
            return
        self._chips_key = key
        if not hello and not lv:
            self.chips_box.hide()
            self.chips_none.show()
            return
        self.chips_none.hide()
        self.chips_box.show()
        mode = (lv or {}).get("modeName")
        recording = mode in ("monitor", "single", "baseline")
        hs_all = (hello or {}).get("sensors") or {}
        for sid, bit, name in SENSOR_BITS:
            hs = hs_all.get(sid) if isinstance(hs_all, dict) else None
            hs = hs if isinstance(hs, dict) else None
            sp, se = (lv or {}).get("sensorsPresent"), (lv or {}).get("sensorsEnabled")
            present = bool(int(sp) & (1 << bit)) if is_num(sp) else (hs.get("present") is not False if hs else None)
            enabled = bool(int(se) & (1 << bit)) if is_num(se) else (hs.get("enabled") is not False if hs else None)
            analysis = sid in ("adxl", "imu", "pdm", "xmic")
            if present is False:
                state, txt = "missing", "not found"
            elif enabled is False:
                state, txt = "off", "off"
            elif analysis and recording:
                state, txt = "rec", "recording"
            else:
                state, txt = "ok", "ready" if analysis else "ok"
            if (sid == "xmic" and present is not False and enabled is not False and lv
                    and not (lv.get("flags") or {}).get("xmicPlugged")):
                state, txt = "warn", "not detected"
            tip = ""
            if hs:
                tip = str(hs.get("bus") or hs.get("chip") or hs.get("chips") or "")
            self.chips[sid].set(name, state, txt, tip or kb.SENSORS.get(sid, {}).get("role", ""))
        if lv:
            p = int(lv.get("activeProfile") or 0)
            profs = (hello or {}).get("profiles")
            pname = f" · {profs[p]}" if isinstance(profs, list) and 0 <= p < len(profs) else ""
            self.chip_profile.set(f"Profile {p + 1}{pname}", "plain", "")
            self.chip_profile.show()
        else:
            self.chip_profile.hide()


VIEW = OverviewView
