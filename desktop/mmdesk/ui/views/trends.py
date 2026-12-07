# SPDX-License-Identifier: MIT
"""Trends page (order 50): how the machine changes over days and weeks.

What it shows:

* **Device log** - the unit stores one 32-byte record per measurement in flash (manual, scheduled, alarm).
  *Download log* pages it over the link (``log count``, then ``log get`` in steps of 64 records) with a
  progress bar and *Cancel download* (the records read so far are kept); a slot torn by a power loss is
  skipped by the firmware.  *Log now* writes a record (and appends it to a downloaded log), *Clear device
  log* erases the log after a confirmation.
* **This session** - the live values seen since connecting (``store.live_history``, the last hour); no
  download needed, redrawn at most every 2 s while the page is visible.
* Charts of velocity, acceleration, kurtosis, crest factor, 1X / 2X amplitude, running speed, dB(A),
  temperature, health and anomaly score over time (date axis), in the display units, with the active
  profile's limits as dashed lines (velocity: ISO zone C / D in ISO mode, else the custom limits) and the
  start of each warning / alarm run marked by a dot in its severity colour (the hover read-out names it).
* Records without a valid clock (the unit was never time-synced: ``time`` = seconds since boot) switch the
  x axis to the record number, so nothing is plotted at 1970; the alarm table then shows the uptime.
* Filters by machine profile and measuring point, CSV export (the columns of ``mmproto.TREND_COLUMNS``
  plus ``time_iso``) and a table of the latest alarm records.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

import numpy as np

from ...device import DeviceError
from ...proto import mp
from ...qt import QtWidgets
from ...units import (DASH, UNITS, convert, file_stamp, fmt_acc, fmt_datetime, fmt_duration, fmt_time, fmt_vel, is_num,
                      iso_limits, unit_index, unit_label)
from .. import theme
from ..base import View
from ..widgets import Card, ViewHeader, button, label, set_combo, severity_badge
from . import _kit_b as kit

LOG_STEP = 64          # records per "log get": Cancel reacts quickly and the progress is smooth (BLE: few kB/s)
EMPTY_TEXT = "No data - download the device log or wait for live data"


@dataclass(frozen=True)
class Metric:
    key: str
    title: str
    kind: str | None          # unit conversion: 'vel' | 'acc' | 'temp' | None (fixed unit)
    unit: str
    dec: int
    series: int
    zero: bool = False
    ymin: float | None = None
    ymax: float | None = None
    limits: tuple = ()        # ((setting key, label, colour token), ...); velocity limits are special


METRICS = [
    Metric("velRms", "Velocity RMS", "vel", "mm/s", 2, 0, zero=True),
    Metric("accRms", "Acceleration RMS", "acc", "g", 3, 1, zero=True,
           limits=(("m.accw", "warn", "watch"), ("m.acca", "alarm", "alarm"))),
    Metric("kurtosis", "Kurtosis", None, "", 2, 2, limits=(("m.kurtw", "warn", "watch"),)),
    Metric("crest", "Crest factor", None, "", 2, 3, zero=True, limits=(("m.crestw", "warn", "watch"),)),
    Metric("amp1x", "1X amplitude", "vel", "mm/s", 2, 0, zero=True),
    Metric("amp2x", "2X amplitude", "vel", "mm/s", 2, 2, zero=True),
    Metric("rpm", "Running speed", None, "RPM", 0, 6),
    Metric("micDbA", "Sound level", None, "dB(A)", 1, 4, limits=(("m.dbw", "warn", "watch"),)),
    Metric("tempC", "Temperature", "temp", "°C", 1, 5, limits=(("m.tempw", "warn", "watch"),)),
    Metric("health", "Health", None, "%", 0, 0, ymin=0.0, ymax=100.0),
    Metric("anomaly", "Anomaly score", None, "", 1, 1, zero=True, limits=(("m.anomw", "warn", "watch"),)),
]

# mmproto.TREND_COLUMNS (the command line tool's CSV) plus the ISO time
CSV_COLUMNS = list(mp.TREND_COLUMNS)
CSV_COLUMNS.insert(CSV_COLUMNS.index("time") + 1 if "time" in CSV_COLUMNS else 0, "time_iso")


def _level(r: dict) -> int:
    """Severity 0..3 of a record (the alarm flag counts as alarm)."""
    lv = int(r["level"]) if is_num(r.get("level")) else 0
    return 3 if r.get("alarm") else max(0, min(3, lv))


def _fault_name(key) -> str:
    if not key or key == "none":
        return DASH
    try:
        from ... import kb  # optional (fault knowledge base)
        return kb.get(key)["name"]
    except Exception:
        return str(key).replace("_", " ")


def session_record(lv: dict) -> dict:
    """One LIVE dict (``store.live_history``) -> the record shape of the device log."""
    t = lv.get("receivedAt")
    level = int(lv["alarmLevel"]) if is_num(lv.get("alarmLevel")) else 0
    mic = lv.get("xmicDbA") if lv.get("xmicDbA") is not None else lv.get("pdmDbA")
    return {
        "time": float(t) if is_num(t) else time.time(), "timeValid": True,
        "profile": int(lv["activeProfile"]) if is_num(lv.get("activeProfile")) else 0,
        "point": None,             # the live stream does not carry the measuring point
        "velRms": lv.get("velRms"), "accRms": lv.get("accRms"), "accPeak": lv.get("accPeak"),
        "kurtosis": lv.get("kurtosis"), "crest": lv.get("crest"), "rpm": lv.get("rpm"),
        "amp1x": lv.get("amp1x"), "amp2x": lv.get("amp2x"), "micDbA": mic, "tempC": lv.get("tempC"),
        "health": lv.get("health"), "anomaly": lv.get("anomaly"),
        "alarm": level >= 3, "level": level,
        "topFaultKey": lv.get("topFaultKey"), "topConf": lv.get("topConf"),
    }


def session_records(history) -> list[dict]:
    """``store.live_history`` -> device-log shaped records."""
    return [session_record(lv) for lv in history if lv]


def column(recs: list[dict], key: str) -> np.ndarray:
    """One field of the records as float64 (None / NaN / non-numbers -> NaN)."""
    vals = [r.get(key) for r in recs]
    try:
        a = np.array(vals, dtype=float)                    # None -> NaN
    except (TypeError, ValueError):
        a = np.array([float(v) if is_num(v) else np.nan for v in vals], dtype=float)
    if a.size:
        a[~np.isfinite(a)] = np.nan
    return a


class TrendsView(View):
    view_id, title, subtitle, icon, order = "trends", "Trends", "How the machine changes over days and weeks", "trends", 50

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.source = "session"            # 'device' | 'session'
        self.log: list[dict] = []
        self.loaded_at: float | None = None
        self.profile: object = "all"       # 'all' | 0..3
        self.point: object = "all"
        self.busy = False
        self._cancel = False
        self._dirty = True
        self._filter_sig: dict[str, object] = {"profile": None, "point": None}
        self._sess_cache: dict[int, tuple[dict, dict]] = {}   # id(LIVE dict) -> (LIVE dict, record)
        self._build()
        self._tick = kit.Throttle(2000, self.refresh, self)   # a redraw every 2 s is plenty
        st = self.store
        st.live.connect(self._on_live)
        st.deviceChanged.connect(self._on_device)
        for sig in (st.stateChanged, st.connected, st.disconnected):
            sig.connect(lambda *_: self._render_buttons())
        st.settings.connect(lambda *_: self._schedule())        # limit lines follow the profile settings
        st.hello.connect(lambda *_: self._schedule())           # profile names in the filter
        self.ctx.prefs.changed.connect(self._on_pref)
        self._set_source(self.source)

    # ------------------------------------------------------------------ build --
    def _build(self) -> None:
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 4, 16)
        lay.setSpacing(12)
        lay.addWidget(ViewHeader(self.title, self.subtitle))

        bar = Card()
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        seg, self.seg_buttons = kit.segmented([("device", "Device log"), ("session", "This session")], self.source,
                                              self._set_source)
        seg.setToolTip("Data source")
        row.addWidget(seg)
        row.addSpacing(10)
        row.addWidget(label("Profile", "muted"))
        self.cb_profile = kit.NoWheelCombo()
        self.cb_profile.setMinimumWidth(150)
        self.cb_profile.activated.connect(lambda *_: self._on_filter("profile", self.cb_profile.currentData()))
        row.addWidget(self.cb_profile)
        row.addSpacing(4)
        row.addWidget(label("Point", "muted"))
        self.cb_point = kit.NoWheelCombo()
        self.cb_point.setMinimumWidth(130)
        self.cb_point.activated.connect(lambda *_: self._on_filter("point", self.cb_point.currentData()))
        row.addWidget(self.cb_point)
        row.addStretch(1)
        self.btn_dl = button("Download log", "primary", tip="Read the trend log stored on the device",
                             on_click=self._on_download)
        self.btn_now = button("Log now", None, tip="Write a trend record on the device now (log now)",
                              on_click=self._on_log_now)
        self.btn_csv = button("Export CSV", None, tip="Save the records shown as a CSV file", on_click=self._on_export)
        self.btn_clear = button("Clear device log", "danger", tip="Erase the trend log on the device",
                                on_click=self._on_clear)
        for b in (self.btn_dl, self.btn_now, self.btn_csv, self.btn_clear):
            row.addWidget(b)
        bar.add(row)
        self.prog_box = QtWidgets.QWidget()
        pl = QtWidgets.QVBoxLayout(self.prog_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(4)
        self.prog_text = label("", "muted")
        self.prog_bar = kit.progress_bar()
        pl.addWidget(self.prog_text)
        pl.addWidget(self.prog_bar)
        self.prog_box.hide()
        bar.add(self.prog_box)
        self.summary = label("", "muted", wrap=True)
        bar.add(self.summary)
        lay.addWidget(bar)

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(12)
        self.charts: list[tuple[Metric, kit.TrendChart, Card, QtWidgets.QLabel]] = []
        for i, m in enumerate(METRICS):
            card = Card("", margins=12, spacing=6)
            card.title_label.setText(m.title)
            theme.set_role(card.title_label, "h3")
            card.title_label.show()
            stat = label(DASH, "small")
            card.add_header_widget(stat)
            chart = kit.TrendChart(series=m.series, dec=m.dec, unit=m.unit, zero=m.zero, ymin=m.ymin, ymax=m.ymax,
                                   empty_text=EMPTY_TEXT, min_height=170)
            card.add(chart, 1)
            r, c = divmod(i, 2)
            span = 2 if (i == len(METRICS) - 1 and len(METRICS) % 2) else 1
            grid.addWidget(card, r, c, 1, span)
            self.charts.append((m, chart, card, stat))
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        alarms = Card("Recent alarm records")
        self.alarm_table = kit.GridTable([("When", "l"), ("Profile", "l"), ("Level", "l"), ("Vel RMS", "r"),
                                          ("Acc RMS", "r"), ("Top finding", "l")], stretch=5)
        self.alarm_empty = label("No alarm records in the selection.", "muted")
        alarms.add(self.alarm_table)
        alarms.add(self.alarm_empty)
        lay.addWidget(alarms)
        lay.addStretch(1)

    # -------------------------------------------------------------- lifecycle --
    def on_show(self) -> None:
        self._render_buttons()
        self.refresh()

    def on_hide(self) -> None:
        pass

    def _schedule(self) -> None:
        if self.is_shown:
            self._tick()
        else:
            self._dirty = True

    def _on_live(self, _obj: dict) -> None:
        if self.is_shown and self.source == "session":
            self._tick()
        elif self.source == "session":
            self._dirty = True

    def _on_device(self, _dev) -> None:
        self.log, self.loaded_at = [], None
        self._render_buttons()
        if self.is_shown:
            self.refresh()
        else:
            self._dirty = True

    def _on_pref(self, key: str, _value) -> None:
        if key.startswith("units."):
            self._schedule()

    # ------------------------------------------------------------------- data --
    def _all_records(self) -> list[dict]:
        return self._session_records() if self.source == "session" else self.log

    def _session_records(self) -> list[dict]:
        """``store.live_history`` as records; a LIVE dict is converted once (the history only appends)."""
        cache, new, out = self._sess_cache, {}, []
        for lv in self.store.live_history:
            if not lv:
                continue
            hit = cache.get(id(lv))
            rec = hit[1] if hit is not None and hit[0] is lv else session_record(lv)
            new[id(lv)] = (lv, rec)              # keeps lv alive while cached: its id cannot be reused
            out.append(rec)
        self._sess_cache = new
        return out

    def _filtered(self, recs: list[dict] | None = None) -> list[dict]:
        recs = self._all_records() if recs is None else recs
        p, q = self.profile, self.point
        return [r for r in recs if (p == "all" or r.get("profile") == p) and (q == "all" or r.get("point") == q)]

    def _profile_label(self, v) -> str:
        if not is_num(v):
            return DASH
        v = int(v)
        dev = self.device
        names = ((dev.hello or {}).get("profiles") if dev is not None else None) or []
        name = names[v] if isinstance(names, list) and 0 <= v < len(names) and names[v] else ""
        return f"Profile {v + 1}" + (f" · {name}" if name else "")

    def _point_label(self, v) -> str:
        dev = self.device
        d = dev.schema_by_key.get("m.point") if dev is not None else None
        opts = kit.options(d)
        if is_num(v) and 0 <= int(v) < len(opts):
            return str(opts[int(v)])
        return f"Point {v}"

    def _update_filters(self, recs: list[dict] | None = None) -> None:
        recs = self._all_records() if recs is None else recs
        for key, cb, all_text, fn in (("profile", self.cb_profile, "All profiles", self._profile_label),
                                      ("point", self.cb_point, "All points", self._point_label)):
            vals = sorted({int(r[key]) for r in recs if is_num(r.get(key))})
            labels = [fn(v) for v in vals]
            sig = (tuple(vals), tuple(labels))
            if self._filter_sig[key] != sig:
                self._filter_sig[key] = sig
                cb.blockSignals(True)
                cb.clear()
                cb.addItem(all_text, "all")
                for v, text in zip(vals, labels):
                    cb.addItem(text, v)
                cb.blockSignals(False)
            cur = getattr(self, key)
            if cur != "all" and cur not in vals:
                cur = "all"
            setattr(self, key, cur)
            set_combo(cb, cur)
            cb.setEnabled(bool(vals))

    @staticmethod
    def _unit_dec(m: Metric, u: dict) -> tuple[str, int]:
        if m.kind in ("vel", "acc"):
            d = UNITS[m.kind][unit_index(m.kind, u.get(m.kind))]
            return d["label"], d["dec"]
        if m.kind == "temp":
            return unit_label("temp", u.get("temp")), m.dec
        return m.unit, m.dec

    @staticmethod
    def _conv(m: Metric, v, u: dict) -> float:
        if not is_num(v):
            return float("nan")
        if m.kind:
            c = convert(m.kind, v, u.get(m.kind))
            return float("nan") if c is None else float(c)
        return float(v)

    @staticmethod
    def _conv_array(m: Metric, a: np.ndarray, u: dict) -> np.ndarray:
        """Firmware units -> display units, vectorised (same factors as units.convert)."""
        if m.kind in ("vel", "acc"):
            return a * UNITS[m.kind][unit_index(m.kind, u.get(m.kind))]["k"]
        if m.kind == "temp" and unit_index("temp", u.get("temp")) == 1:
            return a * 9.0 / 5.0 + 32.0
        return a

    def _limits(self, m: Metric, u: dict) -> list[dict]:
        dev = self.device
        if dev is None or not dev.settings:
            return []

        def val(key: str) -> float | None:
            return kit.to_float(kit.device_raw(dev, key))

        if m.key == "velRms":
            mode = kit.device_raw(dev, "m.alarm")
            if mode is not None and mode != "1":          # ISO zones: warning in zone C, alarm in zone D
                lim = iso_limits(int(val("m.iso") or 0))
                pairs = [(lim["bc"], "zone C", "watch"), (lim["cd"], "zone D", "alarm")]
            else:
                pairs = [(val("m.velw"), "warn", "watch"), (val("m.vela"), "alarm", "alarm")]
        else:
            pairs = [(val(k), lab, col) for k, lab, col in m.limits]
        out = []
        for v, lab, col in pairs:
            if v is not None and v > 0:
                out.append({"y": self._conv(m, v, u), "label": lab, "color": col})
        return out

    # ---------------------------------------------------------------- render --
    def refresh(self) -> None:
        if not self.is_shown:
            self._dirty = True
            return
        self._dirty = False
        all_recs = self._all_records()
        self._update_filters(all_recs)
        recs = self._filtered(all_recs)
        use_time = bool(recs) and all(r.get("timeValid") for r in recs)
        if use_time:
            recs = sorted(recs, key=lambda r: r.get("time") or 0)
        n = len(recs)
        x = column(recs, "time") if use_time else np.arange(1, n + 1, dtype=float)
        levels = np.array([_level(r) for r in recs], dtype=int)
        run = np.where(levels >= 2, np.minimum(levels, 3), 0)
        # mark the onset of each warning / alarm run, not every sample of it
        onsets = [i for i in range(n) if run[i] and (i == 0 or run[i - 1] != run[i])]
        u = self.ctx.units()
        for m, chart, card, stat in self.charts:
            unit, dec = self._unit_dec(m, u)
            y = self._conv_array(m, column(recs, m.key), u)
            chart.set_data(x, y, levels=levels, marks=onsets, limits=self._limits(m, u), time_mode=use_time or n == 0,
                           unit=unit, dec=dec)
            card.title_label.setText(m.title + (f" ({unit})" if unit else ""))
            vals = y[np.isfinite(y)] if y.size else y
            stat.setText(f"last {vals[-1]:.{dec}f}  ·  max {vals.max():.{dec}f}" if vals.size else DASH)
        self._render_alarms(recs, u)
        if self.source == "device":
            if self.log:
                t = f"{n} of {len(self.log)} records shown" + (
                    f" · downloaded {fmt_time(self.loaded_at)}" if self.loaded_at else "")
            elif self.loaded_at:
                t = f"The device log is empty (read {fmt_time(self.loaded_at)})."
            else:
                t = 'The device log has not been downloaded yet. Connect a device and press "Download log".'
        else:
            t = f"{n} live samples from this session (the last hour is kept)."
        if not use_time and n:
            t += " Some records have no clock time, so the x axis is the record number."
        if n:
            t += "  Dots mark the start of each warning (orange) or alarm (red) run; dashed lines are the active " \
                 "profile's limits."
        self.summary.setText(t)
        self.btn_csv.setEnabled(n > 0)

    def _render_alarms(self, recs: list[dict], u: dict) -> None:
        al = [r for r in recs if r.get("alarm")][-12:][::-1]
        rows = []
        for r in al:
            when = (fmt_datetime(r.get("time")) if r.get("timeValid")
                    else "uptime " + fmt_duration(r.get("time")))
            rows.append([when, self._profile_label(r.get("profile")), severity_badge(_level(r)),
                         fmt_vel(r.get("velRms"), u.get("vel")), fmt_acc(r.get("accRms"), u.get("acc")),
                         _fault_name(r.get("topFaultKey"))])
        self.alarm_table.set_rows(rows)
        self.alarm_table.setVisible(bool(rows))
        self.alarm_empty.setVisible(not rows)

    def _render_buttons(self) -> None:
        online = self.ctx.connected_device is not None
        dev_src = self.source == "device"
        for b in (self.btn_dl, self.btn_now, self.btn_clear):
            b.setVisible(dev_src)
        self.btn_dl.setEnabled(online or self.busy)
        self.btn_now.setEnabled(online and not self.busy)
        kit.set_enabled(self.btn_clear, online and not self.busy)
        hint = "" if online else " (connect a device first)"
        self.btn_dl.setToolTip(("Stop after the current page" if self.busy
                                else "Read the trend log stored on the device") + ("" if self.busy else hint))
        self.btn_now.setToolTip("Write a trend record on the device now (log now)" + hint)
        self.btn_clear.setToolTip("Erase the trend log on the device" + hint)

    # ---------------------------------------------------------------- actions --
    def _set_source(self, sid: str) -> None:
        self.source = sid if sid in ("device", "session") else "session"
        for k, b in self.seg_buttons.items():
            b.setChecked(k == self.source)
        self.profile = self.point = "all"
        self._render_buttons()
        self.refresh()

    def _on_filter(self, key: str, value) -> None:
        setattr(self, key, value if value is not None else "all")
        self.refresh()

    def _set_busy(self, b: bool) -> None:
        self.busy = b
        self.btn_dl.setText("Cancel download" if b else "Download log")
        self.prog_box.setVisible(b)
        self._render_buttons()

    def _on_download(self) -> None:
        if self.busy:
            self._cancel = True
            self.btn_dl.setText("Cancelling…")
            return
        dev = self.ctx.connected_device
        if dev is None:
            self.toast("Connect a device first.", "warn")
            return
        self._cancel = False
        self._set_busy(True)
        self.prog_bar.setValue(0)
        self.prog_text.setText("Reading log size...")
        self.run(self._download(dev))

    async def _download(self, dev) -> None:
        out: list[dict] = []
        total = 0
        failed: str | None = None
        try:
            c = await dev.log_count()
            if isinstance(c, dict) and c.get("ok") is False:
                raise DeviceError(c.get("err") or "log count failed")
            total = int((c or {}).get("count") or 0)
            pos = 0
            while pos < total and not self._cancel:
                n = min(LOG_STEP, total - pos)
                recs = await dev.log_get(pos, n)
                pos += n
                if not recs:
                    break
                out.extend(recs)
                self.prog_bar.setValue(int(round(100 * min(pos, total) / total)))
                self.prog_text.setText(f"{len(out)} / {total} records")
        except Exception as e:  # noqa: BLE001 - shown as a toast, the records read so far are kept
            failed = str(e) or e.__class__.__name__
        cancelled = self._cancel
        if self.store.device is dev and (out or failed is None):
            self.log, self.loaded_at = out, time.time()
            self.profile = self.point = "all"
        self._set_busy(False)
        if failed is not None:
            self.toast("Log download failed: " + failed + (f" (kept {len(out)} records)" if out else ""), "error")
        elif not total:
            self.toast("The device log is empty.", "ok")
        elif cancelled:
            self.toast(f"Download canceled - kept {len(out)} records.", "warn")
        else:
            self.toast(f"Downloaded {len(out)} records.", "ok")
        self.refresh()

    def _on_log_now(self) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            self.toast("Connect a device first.", "warn")
            return
        self.run(self._log_now(dev))

    async def _log_now(self, dev) -> None:
        try:
            r = await dev.log_now()
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
        except Exception as e:  # noqa: BLE001
            self.toast("Log now failed: " + (str(e) or e.__class__.__name__), "error")
            return
        count = (r or {}).get("count") if isinstance(r, dict) else None
        cap = (r or {}).get("capacity") if isinstance(r, dict) else None
        self.toast("Trend record written" + (f" ({count} of {cap} in the log)." if is_num(count) and is_num(cap)
                                             else f" ({count} in the log)." if is_num(count) else "."), "ok")
        # a downloaded log gets the new record right away (it is the newest: index count - 1)
        if self.loaded_at is not None and is_num(count) and int(count) > 0 and self.store.device is dev:
            try:
                recs = await dev.log_get(int(count) - 1, 1)
            except Exception:  # noqa: BLE001 - the next download brings it anyway
                recs = []
            for rec in recs:
                if not any(o.get("index") == rec.get("index") and o.get("time") == rec.get("time") for o in self.log):
                    self.log.append(rec)
            self.refresh()

    def _on_clear(self) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            self.toast("Connect a device first.", "warn")
            return
        if not self.ctx.confirm("Erase the trend log stored on the device? This cannot be undone. Download it first "
                                "if you need it.", "Clear device log", "Erase log", danger=True):
            return
        self.run(self._clear(dev))

    async def _clear(self, dev) -> None:
        try:
            r = await dev.log_clear()
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
            self.log, self.loaded_at = [], None
            self.toast("Device log cleared.", "ok")
        except Exception as e:  # noqa: BLE001
            self.toast("Could not clear the log: " + (str(e) or e.__class__.__name__), "error")
        self.refresh()

    def export_rows(self) -> list[dict]:
        """The filtered records in the CSV shape (also used by the tests)."""
        rows = []
        for r in self._filtered():
            o = dict(r)
            t = r.get("time")
            o["time"] = int(round(float(t))) if is_num(t) else None
            o["time_iso"] = kit.iso_utc(t) if r.get("timeValid") else ""
            o["timeValid"] = bool(r.get("timeValid"))
            o["alarm"] = bool(r.get("alarm"))
            rows.append(o)
        return rows

    def _on_export(self) -> None:
        rows = self.export_rows()
        if not rows:
            return
        name = f"machinemedic-trend-{self.source}-{file_stamp()}.csv"
        path = self.ctx.save_path("Export trend data as CSV", name, "CSV files (*.csv);;All files (*.*)")
        if not path:
            return
        try:
            kit.write_csv(path, rows, CSV_COLUMNS)
        except OSError as e:
            self.toast(f"Export failed: {e}", "error")
            return
        self.toast(f"Exported {len(rows)} records to {os.path.basename(path)}", "ok")


VIEW = TrendsView
