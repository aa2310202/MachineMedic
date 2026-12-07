# SPDX-License-Identifier: MIT
"""Automatic Diagnostic (order 65): the device's optional automatic fault detection (firmware 1.4.0 ``autodiag``).

Manual analysis is the normal mode of the device and of this app (measurements, spectra, six bands, levels: the
analyst draws the conclusions).  This page switches the device's own diagnosis on and off and holds everything
that belongs to it:

* **status and control**: Off / Running (setup, since when, analyses of this run), Start / Stop
  (``autodiag start auto|profile`` / ``autodiag stop``) and what changes while it runs;
* **setup**, chosen before Start: *Auto* (no machine knowledge: the device estimates the running speed, rules that
  need bearing / gear / blade / pole data are skipped) or *Machine details* (the active machine profile), with the
  profile selector (``profile n``) and an inline editor for the profile settings the rules use plus the options
  ``diag.auto`` (start at power-up) and ``diag.minconf`` (the staged editor of ``_kit_b``: edits are staged, one
  *Apply* writes them; the apply bar stays on top while the page scrolls);
* **results** of the run, or of the last run (greyed, with its time) once it stopped: health ring, top findings with
  confidence bars and severity badges, ISO zone / speed / anomaly / sensors, one card per finding (severity colour
  and word, confidence, evidence, advice, sensor chips, an expandable knowledge-base section; cards are updated in
  place so an open section stays open), the rules that were not assessable with a button that enables them;
* **alarms and baseline**: alarm outputs (``al.*``), the profile thresholds, Acknowledge (``ack``) and the healthy
  baseline (``baseline learn n`` / ``clear`` / ``status``, progress from ``baseline`` events);
* the session history of health and anomaly (one point per analysis) and the fault-to-sensor matrix;
* the navigation badge shows the number of findings in the colour of the worst one while it runs (also while the
  page is hidden) and is cleared when it stops.

Older firmware (no ``autodiag`` in HELLO) always diagnoses: the results are shown as usual (with *Measure once*
while there are none), Start / Stop and the Auto setup are disabled and a note says that they need firmware 1.4.0.
Without a device the page explains the two modes.
"""
from __future__ import annotations

import math
import time
from collections import deque

import numpy as np
import pyqtgraph as pg

from ... import kb
from ...device import DeviceError
from ...qt import Qt, QtCore, QtWidgets, Signal
from ...units import DASH, SEVERITY_LABEL, fmt_time, fmt_vel, is_num
from .. import theme
from ..base import View
from ..plots import ThemedPlot
from ..theme import THEME, color
from ..widgets import Badge, Card, HealthRing, KpiTile, ViewHeader, button, divider, label
from . import _kit_b as kit
from . import _shared as S

SETUP_NAMES = {"auto": "Auto", "profile": "Machine details"}
SETUP_OPTIONS = [
    ("auto", "Auto", "I don't know the machine details",
     "The device estimates the running speed by itself over the whole plausible range and treats the machine as "
     "generic. Rules that need bearing, gear, blade or motor-pole data are skipped and listed as not assessable. The "
     "ISO class and the line frequency still come from the active profile."),
    ("profile", "Machine details", "Use the active machine profile",
     "The device uses what you enter below: speed (searched around the RPM, or exact), machine type, bearing, gear "
     "teeth, blades, motor poles, axial axis and ISO class. More rules can run and their findings are more "
     "specific."),
]
MANUAL_TEXT = ("The default. Measure once or Record, then read the spectra, six bands, waveforms and levels yourself "
               "on the analysis pages. The device draws no conclusions: no findings, no health score, no alarms.")
AUTO_TEXT = ("Optional. The device records continuously, diagnoses every capture (findings with confidence, health "
             "score, baseline anomaly) and raises alarms: alarm LED, buzzer, the alarm banner and log entries. "
             "Stopping the recording also stops it.")
HEALTHY_TEXT = ("Every rule that could run is within its limits. Rules that could not run are listed under "
                "“Not assessable”.")
FW_NEEDED = "1.4.0"

# The inline editor: profile settings by section (keys the firmware does not have are left out).
DETAIL_SECTIONS = [
    ("machine", "Machine", ["m.type", "m.axial"]),
    ("speed", "Speed", ["m.speed", "m.rpm", "m.rpmtol"]),
    ("drive", "Drive train", ["m.poles", "m.teeth", "m.blades"]),
]
BEARING_KEY = "m.brg"
GEOMETRY_KEYS = ["m.brg.n", "m.brg.d", "m.brg.pd", "m.brg.ang"]
COMMON_KEYS = ["m.iso", "m.line"]                      # profile settings the Auto setup uses too
OPTION_KEYS = ["diag.auto", "diag.minconf"]
ALARM_KEYS = ["al.en", "al.led", "al.latch", "al.buzzer"]
THRESHOLD_KEYS = ["m.alarm", "m.velw", "m.vela", "m.accw", "m.acca", "m.kurtw", "m.crestw", "m.dbw", "m.tempw",
                  "m.anomw"]
MACHINE_ONLY = {k for _sid, _t, keys in DETAIL_SECTIONS for k in keys} | {BEARING_KEY} | set(GEOMETRY_KEYS)

# Not assessable: the knowledge base points at the Machine page; the field that enables a rule is on this page.
NA_FIELD = {
    "unbalance": "m.rpm", "misalignment": "m.rpm", "bent_shaft": "m.rpm", "looseness": "m.rpm", "subsync": "m.rpm",
    "rub": "m.rpm", "bearing_outer": BEARING_KEY, "bearing_inner": BEARING_KEY, "bearing_ball": BEARING_KEY,
    "bearing_cage": BEARING_KEY, "gear_mesh": "m.teeth", "blade_pass": "m.blades", "electrical": "m.line",
    "rotor_bar": "m.poles", "cavitation": "m.type",
}
AUTO_SKIPPED = {"bearing_outer", "bearing_inner", "bearing_ball", "bearing_cage", "gear_mesh", "blade_pass",
                "rotor_bar"}                       # rules the Auto setup cannot run (no machine data)

SUMMARY = [("iso", "ISO zone"), ("speed", "Speed"), ("anom", "Anomaly"), ("sensors", "Sensors used")]
HISTORY = 3600                                     # DIAG points kept for the session chart


def _sensor_name(s: str) -> str:
    return S.SENSOR_NAMES.get(s, s)


def _health_word(h) -> str:
    if not is_num(h):
        return ""
    h = float(h)
    return "Healthy" if h >= 80 else "Fair" if h >= 60 else "Poor" if h >= 40 else "Critical"


def _baseline_reset() -> dict:
    return {"valid": None, "count": None, "target": None, "learning": False, "created": None}


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# ============================================================ small widgets ===
class FindingCard(QtWidgets.QFrame):
    """One finding: severity strip, name, badge, confidence, evidence / advice / sensors, knowledge base."""

    def __init__(self, key: str, expanded: bool, on_toggle) -> None:
        super().__init__()
        self.setObjectName("card")
        self.key = key
        self._on_toggle = on_toggle
        self._sens_sig: tuple | None = None
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(6, 12, 16, 14)
        outer.setSpacing(12)
        self.strip = S.SevStrip(0, 5)
        outer.addWidget(self.strip)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(10)
        outer.addLayout(col, 1)

        head = QtWidgets.QHBoxLayout()
        head.setSpacing(10)
        self.name = label("", "h2", wrap=True)
        head.addWidget(self.name, 1)
        self.badge = Badge("", "muted")
        head.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.conf = S.SafeConfidenceBar(0, 0)
        self.conf.setFixedHeight(10)
        self.conf.setMinimumWidth(140)
        self.conf.setMaximumWidth(220)
        self.conf.setToolTip("Confidence of the rule")
        head.addWidget(self.conf, 0, Qt.AlignmentFlag.AlignVCenter)
        self.pct = label("", "kpiSmall")
        self.pct.setMinimumWidth(58)
        self.pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.pct)
        col.addLayout(head)

        body = QtWidgets.QGridLayout()
        body.setHorizontalSpacing(16)
        body.setVerticalSpacing(6)
        body.setColumnMinimumWidth(0, 110)
        body.setColumnStretch(1, 1)
        self.ev = label("", None, wrap=True, selectable=True)
        self.advice = label("", None, wrap=True, selectable=True)
        self.sens = S.flow(spacing=6)
        for r, (title, w) in enumerate((("Evidence", self.ev), ("Advice", self.advice), ("Sensors", self.sens))):
            body.addWidget(label(title.upper(), "cardTitle"), r, 0, Qt.AlignmentFlag.AlignTop)
            body.addWidget(w, r, 1)
        col.addLayout(body)

        col.addWidget(divider())
        self.toggle = S.LinkToggle("What it means and what to do", bool(expanded))
        self.toggle.setToolTip("Knowledge base: signature, actions, how to confirm")
        self.toggle.toggled.connect(self._flip)
        col.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.details = label("", None, wrap=True, selectable=True)
        self.details.setTextFormat(Qt.TextFormat.RichText)
        col.addWidget(self.details)
        self.expanded = bool(expanded)
        self.render_details()
        self._apply_expanded()

    def _flip(self, on: bool) -> None:
        self.expanded = bool(on)
        self._apply_expanded()
        if self._on_toggle:
            self._on_toggle(self.key, self.expanded)

    def _apply_expanded(self) -> None:
        if self.toggle.expanded != self.expanded:
            self.toggle.set_expanded(self.expanded)
        self.details.setVisible(self.expanded)

    def render_details(self) -> None:
        info = kb.get(self.key)
        t2 = theme.hex_color("text2")
        parts = []
        if info.get("summary"):
            parts.append(f"<p style='color:{t2}'>{S.esc(info['summary'])}</p>")
        if info.get("signature"):
            parts.append(f"<p style='color:{t2}'><b>Signature:</b> {S.esc(info['signature'])}</p>")
        if info.get("actions"):
            items = "".join(f"<li>{S.esc(a)}</li>" for a in info["actions"])
            parts.append(f"<p style='color:{t2}'><b>Actions</b></p><ol style='margin-top:0'>{items}</ol>")
        if info.get("confirm"):
            parts.append(f"<p style='color:{t2}'><b>To confirm:</b> {S.esc(info['confirm'])}</p>")
        if info.get("severityHints"):
            parts.append(f"<p style='color:{t2}'><b>Severity:</b> {S.esc(info['severityHints'])}</p>")
        self.details.setText("".join(parts) or "<p>No knowledge-base entry for this rule.</p>")

    def set_finding(self, f: dict) -> None:
        lvl = S.sev_level(f)
        info = kb.get(f.get("f"))
        sv = kb.sev(lvl)
        conf = max(0.0, min(100.0, float(f.get("c")))) if is_num(f.get("c")) else 0.0
        name = f.get("name") or info["name"]
        self.strip.set_level(lvl)
        self.name.setText(str(name))
        self.badge.set(sv["label"], S.SEV_CSS[lvl])
        self.conf.set(conf, lvl)
        self.pct.setText(f"{int(conf)}%")
        self.ev.setText(str(f.get("ev") or DASH))
        self.advice.setText(str(f.get("advice") or (info["actions"][0] if info.get("actions") else DASH)))
        sens = tuple(str(s) for s in (f.get("sens") or []) if s) if isinstance(f.get("sens"), list) else ()
        if sens != self._sens_sig:
            self._sens_sig = sens
            lay = self.sens.layout()
            S.clear_layout(lay)
            for s in sens:
                role = kb.matrix_role(self.key, s)
                state = "primary" if role == "P" else "supporting" if role == "S" else "info"
                lay.addWidget(S.DotChip(_sensor_name(s), state,
                                        "primary" if role == "P" else "supporting" if role == "S" else "",
                                        "Primary evidence for this fault" if role == "P" else
                                        "Supporting evidence" if role == "S" else ""))
            if not sens:
                lay.addWidget(label(DASH, "muted"))
        self.setAccessibleName(f"{name}, {sv['label']}, {int(conf)} percent confidence")


class SetupOption(QtWidgets.QFrame):
    """One setup choice: radio + title, a one-line promise and what it does; outlined in the accent colour when
    selected (the radio and the outline say it, not the colour alone).  ``picked(key)`` on a click anywhere."""

    picked = Signal(str)

    def __init__(self, key: str, title: str, tagline: str, text: str, group: QtWidgets.QButtonGroup) -> None:
        super().__init__()
        self.key = key
        self.selected = False
        self.setObjectName("cardSoft")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(4)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(8)
        self.radio = QtWidgets.QRadioButton()
        self.radio.setAccessibleName(f"{title} setup: {tagline}")
        group.addButton(self.radio)
        self.radio.clicked.connect(self._emit)
        top.addWidget(self.radio, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title = label(title, "h3")
        top.addWidget(self.title)
        top.addStretch(1)
        self.badge = Badge("", "ok")
        top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(top)
        self.tag = label(tagline, "muted", wrap=True)
        lay.addWidget(self.tag)
        self.text = label(text, "small", wrap=True)
        lay.addWidget(self.text)
        self.note = label("", "small", wrap=True)
        self.note.hide()
        lay.addWidget(self.note)
        lay.addStretch(1)
        THEME.changed.connect(self._restyle)       # bound method: dropped by Qt with the widget

    def mousePressEvent(self, e) -> None:
        e.accept()                                 # so the release comes here (labels do not take the mouse)

    def mouseReleaseEvent(self, e) -> None:
        if self.isEnabled() and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self._emit()

    def _emit(self, *_a) -> None:
        if self.isEnabled():
            self.picked.emit(self.key)

    def set_selected(self, on: bool) -> None:
        on = bool(on)
        if on and not self.radio.isChecked():
            self.radio.setChecked(True)            # the exclusive group unchecks the other option
        if on != self.selected:
            self.selected = on
            self._restyle()

    def set_badge(self, text: str) -> None:
        self.badge.set(text, "ok")

    def set_note(self, text: str) -> None:
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def _restyle(self, *_a) -> None:
        try:
            if self.selected:
                self.setStyleSheet(f"QFrame#cardSoft {{ border: 1px solid {theme.hex_color('accent')}; "
                                   f"background: {theme.hex_color('accentSoft')}; }}")
            else:
                self.setStyleSheet("")
        except RuntimeError:                       # the C++ object is gone
            pass


class _HistoryPlot(ThemedPlot):
    """The session chart.  A modest size hint: QGraphicsView derives its hint from the scene (~480 px), and the
    height-for-width layout of this page (wrapping labels) would give the chart that much height."""

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(420, max(120, self.minimumHeight()))


class _Section(QtWidgets.QWidget):
    """A titled group of setting rows inside a card.  The rows belong to the settings form and are rebuilt with it;
    the title and the notes after the rows (``extra``) stay."""

    def __init__(self, title: str) -> None:
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.title = kit.section_title(title)
        lay.addWidget(self.title)
        self.rows = QtWidgets.QWidget()
        self.rows_lay = QtWidgets.QVBoxLayout(self.rows)
        self.rows_lay.setContentsMargins(0, 0, 0, 0)
        self.rows_lay.setSpacing(0)
        lay.addWidget(self.rows)
        self.extra = QtWidgets.QVBoxLayout()
        self.extra.setContentsMargins(0, 2, 0, 0)
        self.extra.setSpacing(6)
        lay.addLayout(self.extra)
        self.count = 0

    def clear(self) -> None:
        S.clear_layout(self.rows_lay)
        self.count = 0

    def add(self, w: QtWidgets.QWidget) -> None:
        if self.count:
            self.rows_lay.addWidget(divider())
        self.rows_lay.addWidget(w)
        self.count += 1


# ===================================================================== view ===
class AutoDiagView(View):
    view_id, title, subtitle, icon, order = (
        "autodiag", "Automatic Diagnostic", "Optional: let the device detect faults automatically", "diagnosis", 65)
    scrollable = False            # own scroll area: the apply bar stays visible while the page scrolls

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.form = kit.SettingsForm(self._dev)
        self.form.changed.connect(self._on_form_change)
        self.setup = "auto"                 # the setup Start sends; follows the device until the user picks one
        self._setup_user = False
        self._was_on = False
        self._since: float | None = None    # when this app saw the run start
        self._since_joined = False          # ... or it was already running when the app connected
        self._stopped_at: float | None = None
        self._run_count = 0                 # analyses received in this run
        self._result_setup: str | None = None
        self._busy = False                  # start / stop in flight
        self._badge: tuple | None = None
        self._cards: dict[str, FindingCard] = {}
        self._expanded: dict[str, bool] = {}
        self._hist: deque = deque(maxlen=HISTORY)       # (time, health, anomaly x10) per DIAG
        self._bands: list = []
        self._na_sig: tuple | None = None
        self._fx: QtWidgets.QGraphicsOpacityEffect | None = None
        self._form_supported: bool | None = None
        self._details_open = True
        self._pending_focus: str | None = None
        self._live_at = 0.0
        self.names = ["", "", "", ""]
        self.baseline = _baseline_reset()
        self.modes = kit.ModeTracker()       # baseline running: newest of the mode event and LIVE
        self._build()
        self.redraw = S.Coalescer(self, [("status", self.render_status), ("setup", self.render_setup),
                                         ("results", self.render_results), ("findings", self.render_findings),
                                         ("na", self.render_na), ("history", self.render_history),
                                         ("matrix", self.render_matrix), ("alarms", self.render_alarms),
                                         ("baseline", self.render_baseline)])
        st = self.store
        st.deviceChanged.connect(self._on_device_changed)
        st.connected.connect(self._on_connected)
        st.disconnected.connect(self._on_disconnected)
        st.reconnecting.connect(self._on_state)
        st.stateChanged.connect(self._on_state)
        st.hello.connect(self._on_hello)
        st.autodiag.connect(self._on_autodiag)
        st.diag.connect(self._on_diag)
        st.schema.connect(self._on_schema)
        st.settings.connect(self._on_settings)
        st.deviceEvent.connect(self._on_event)
        st.live.connect(self._on_live)
        ctx.prefs.changed.connect(self._on_pref)
        self._bands_theme()
        self._reset_run_state()
        self._details_open = not self._running()
        self.details_toggle.set_expanded(self._details_open)
        self._rebuild_form()
        self.update_badge()
        self.redraw.mark_all()

    # ------------------------------------------------------------- helpers ---
    def _dev(self):
        return self.store.device

    def _online(self) -> bool:
        return self.ctx.connected_device is not None

    def _ad(self) -> dict:
        d = self._dev()
        ad = getattr(d, "autodiag", None) if d is not None else None
        return ad if isinstance(ad, dict) else {}

    def _supported(self) -> bool:
        return bool(self._ad().get("supported"))

    def _hello(self) -> dict | None:
        d = self._dev()
        h = getattr(d, "hello", None) if d is not None else None
        return h if isinstance(h, dict) else None

    def _old_fw(self) -> bool:
        """A device whose firmware cannot switch the diagnosis (no ``autodiag`` in HELLO): it always diagnoses."""
        return self._hello() is not None and not self._supported()

    def _running(self) -> bool:
        """Automatic Diagnostic is on (as far as the device last told; older firmware: always)."""
        return self._hello() is not None and bool(self._ad().get("on"))

    def _live_results(self) -> bool:
        return self._online() and self._running()

    def _run_setup(self) -> str:
        s = self._ad().get("setup")
        return s if s in SETUP_NAMES else "auto"

    def _live(self) -> dict | None:
        d = self._dev()
        lv = getattr(d, "live", None) if d is not None else None
        return lv if isinstance(lv, dict) else None

    def _diag(self) -> dict | None:
        """The DIAG to show: the run's newest while it runs (None until its first analysis), else the last one."""
        d = self._dev()
        if d is None:
            return None
        if self._live_results():
            dg = getattr(d, "diag", None)
        else:
            dg = getattr(d, "last_diag", None) or getattr(d, "diag", None)
        return dg if isinstance(dg, dict) else None

    @staticmethod
    def _sorted_findings(dg: dict | None) -> list[dict] | None:
        lst = dg.get("findings") if isinstance(dg, dict) else None
        if not isinstance(lst, list):
            return None
        out = [f for f in lst if isinstance(f, dict)]
        out.sort(key=lambda f: (-S.sev_level(f), -(f.get("c") if is_num(f.get("c")) else 0)))
        return out

    def _active_profile(self) -> int:
        d = self._dev()
        raw = kit.to_float(kit.device_raw(d, "profile"))
        if raw is not None:
            return int(max(1, min(4, raw))) - 1
        lv = self._live() or {}
        if is_num(lv.get("activeProfile")):
            return int(max(0, min(3, lv["activeProfile"])))
        h = self._hello() or {}
        if is_num(h.get("active")):
            return int(max(0, min(3, h["active"])))
        return 0

    # --------------------------------------------------------------- build ---
    def _build(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        outer.addWidget(self._build_apply_bar())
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
        lay.addWidget(self._build_status())
        lay.addWidget(self._build_setup())
        lay.addWidget(self._build_results())
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._build_alarms(), 1)
        row.addWidget(self._build_baseline(), 1)
        lay.addLayout(row)
        lay.addWidget(self._build_thresholds())
        lay.addWidget(self._build_history())
        lay.addWidget(self._build_matrix())
        lay.addStretch(1)

    def _build_apply_bar(self) -> QtWidgets.QWidget:
        self.apply_bar = QtWidgets.QFrame()
        self.apply_bar.setObjectName("banner")
        theme.set_variant(self.apply_bar, "watch")
        al = QtWidgets.QHBoxLayout(self.apply_bar)
        al.setContentsMargins(14, 8, 10, 8)
        al.setSpacing(10)
        self.ab_badge = Badge("", "watch")
        self.ab_text = label("", "muted")
        self.btn_apply = button("Apply", "primary", tip="Write the edited settings to the device", on_click=self._apply)
        self.btn_revert = button("Revert", None, tip="Drop the edits", on_click=self._revert)
        al.addWidget(self.ab_badge)
        al.addWidget(self.ab_text)
        al.addStretch(1)
        al.addWidget(self.btn_apply)
        al.addWidget(self.btn_revert)
        self.apply_bar.hide()
        return self.apply_bar

    def _build_status(self) -> QtWidgets.QWidget:
        card = Card("Status")
        self.card_status = card
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(12)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(4)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(10)
        self.st_badge = Badge("Not connected", "muted")
        head.addWidget(self.st_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.st_title = label("", "h2", wrap=True)
        head.addWidget(self.st_title, 1)
        col.addLayout(head)
        self.st_detail = label("", "muted", wrap=True)
        col.addWidget(self.st_detail)
        top.addLayout(col, 1)
        self.btn_switch = button("", None, on_click=self._switch_setup)
        self.btn_start = button("Start", "primary", "play", on_click=self._start)
        self.btn_stop = button("Stop", "danger", "stop", tip="Stop Automatic Diagnostic: back to manual analysis",
                               on_click=self._stop)
        for b in (self.btn_switch, self.btn_start, self.btn_stop):
            top.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        self.btn_switch.hide()
        card.add(top)
        self.old_note = QtWidgets.QFrame()
        self.old_note.setObjectName("banner")
        theme.set_variant(self.old_note, "info")
        nl = QtWidgets.QHBoxLayout(self.old_note)
        nl.setContentsMargins(12, 8, 12, 8)
        self.old_note_text = label("", None, wrap=True)
        nl.addWidget(self.old_note_text, 1)
        self.old_note.hide()
        card.add(self.old_note)
        modes = QtWidgets.QHBoxLayout()
        modes.setSpacing(12)
        self.mode_manual, self.mode_manual_badge = self._mode_box("Manual analysis", "default", MANUAL_TEXT)
        self.mode_auto, self.mode_auto_badge = self._mode_box("Automatic Diagnostic", "optional", AUTO_TEXT)
        modes.addWidget(self.mode_manual, 1)
        modes.addWidget(self.mode_auto, 1)
        card.add(modes)
        return card

    @staticmethod
    def _mode_box(title: str, tag: str, text: str) -> tuple[QtWidgets.QFrame, Badge]:
        f = QtWidgets.QFrame()
        f.setObjectName("cardSoft")
        lay = QtWidgets.QVBoxLayout(f)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label(title, "h3"))
        head.addWidget(label(tag, "small"))
        head.addStretch(1)
        badge = Badge("", "ok")
        head.addWidget(badge)
        lay.addLayout(head)
        lay.addWidget(label(text, "small", wrap=True))
        return f, badge

    def _build_setup(self) -> QtWidgets.QWidget:
        card = Card("Setup")
        self.card_setup = card
        self.setup_intro = label("How the device should diagnose. The choice is sent with Start.", "muted", wrap=True)
        card.add(self.setup_intro)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(12)
        self.setup_group = QtWidgets.QButtonGroup(self)
        self.setup_group.setExclusive(True)
        self.opts: dict[str, SetupOption] = {}
        for key, title, tag, text in SETUP_OPTIONS:
            o = SetupOption(key, title, tag, text, self.setup_group)
            o.picked.connect(self._pick_setup)
            self.opts[key] = o
            row.addWidget(o, 1)
        card.add(row)

        self.prof_row = QtWidgets.QWidget()
        pl = QtWidgets.QVBoxLayout(self.prof_row)
        pl.setContentsMargins(0, 2, 0, 0)
        pl.setSpacing(4)
        pr = QtWidgets.QHBoxLayout()
        pr.setSpacing(10)
        pr.addWidget(label("Machine profile", "h3"))
        self.prof_box, self.prof_buttons = kit.segmented([(str(i), str(i + 1)) for i in range(4)], "0",
                                                         self._on_profile_click)
        for i, b in self.prof_buttons.items():
            b.setAccessibleName(f"Profile {int(i) + 1}")
        pr.addWidget(self.prof_box)
        pr.addStretch(1)
        pl.addLayout(pr)
        self.prof_hint = label("", "small", wrap=True)
        pl.addWidget(self.prof_hint)
        card.add(self.prof_row)

        trow = QtWidgets.QHBoxLayout()
        trow.setSpacing(10)
        self.details_toggle = S.LinkToggle("Machine details and options", True)
        self.details_toggle.setToolTip("Show or hide the settings of the setup")
        self.details_toggle.toggled.connect(self._on_details_toggled)
        trow.addWidget(self.details_toggle, 0, Qt.AlignmentFlag.AlignTop)
        self.details_summary = label("", "small", wrap=True)
        trow.addWidget(self.details_summary, 1)
        card.add(trow)

        self.details = QtWidgets.QWidget()
        dl = QtWidgets.QVBoxLayout(self.details)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(8)
        self.form_empty = label("", "muted", wrap=True)
        dl.addWidget(self.form_empty)
        self.form_cols = QtWidgets.QWidget()
        cols = QtWidgets.QHBoxLayout(self.form_cols)
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(28)
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(16)
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(16)
        self.sections: dict[str, _Section] = {}
        for sid, title, _keys in DETAIL_SECTIONS:
            self.sections[sid] = _Section(title)
            left.addWidget(self.sections[sid])
        self.speed_note = label("", "small", wrap=True)
        self.sections["speed"].extra.addWidget(self.speed_note)
        self.auto_box = QtWidgets.QFrame()
        self.auto_box.setObjectName("cardSoft")
        ab = QtWidgets.QVBoxLayout(self.auto_box)
        ab.setContentsMargins(12, 10, 12, 12)
        ab.setSpacing(6)
        ab.addWidget(kit.section_title("Machine details"))
        ab.addWidget(label("Not needed in the Auto setup: the device estimates the running speed and skips the rules "
                           "that need bearing, gear, blade or motor-pole data. Enter them to let those rules run.",
                           "muted", wrap=True))
        brow = QtWidgets.QHBoxLayout()
        self.btn_use_details = button("Enter machine details", "ghost", tip="Switch the setup to Machine details",
                                      on_click=lambda: self._pick_setup("profile"))
        brow.addWidget(self.btn_use_details)
        brow.addStretch(1)
        ab.addLayout(brow)
        left.addWidget(self.auto_box)
        left.addStretch(1)
        self.sections["bearing"] = _Section("Bearing")
        self.geo = _Section("Custom bearing geometry")
        self.sections["bearing"].extra.addWidget(self.geo)
        right.addWidget(self.sections["bearing"])
        self.sections["common"] = _Section("Used by both setups")
        right.addWidget(self.sections["common"])
        self.sections["options"] = _Section("Options")
        self.opt_note = label("", "small", wrap=True)
        self.sections["options"].extra.addWidget(self.opt_note)
        right.addWidget(self.sections["options"])
        right.addStretch(1)
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        dl.addWidget(self.form_cols)
        card.add(self.details)
        return card

    def _build_results(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        self.results_section = w
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(12)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(label("Results", "h2"), 0, Qt.AlignmentFlag.AlignVCenter)
        self.res_badge = Badge("", "muted")
        head.addWidget(self.res_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.res_meta = label("", "muted", wrap=True)
        head.addWidget(self.res_meta, 1)
        lay.addLayout(head)

        self.res_empty = Card()
        self.res_empty_title = label("No results yet", "h3")
        self.res_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.res_empty_text = label("", "muted", wrap=True)
        self.res_empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.res_empty.add(self.res_empty_title)
        self.res_empty.add(self.res_empty_text)
        mrow = QtWidgets.QHBoxLayout()
        mrow.addStretch(1)
        self.btn_measure = button("Measure once", "primary", tip="One capture and analysis now",
                                  on_click=self._measure)
        mrow.addWidget(self.btn_measure)
        mrow.addStretch(1)
        self.res_empty.add(mrow)
        self.btn_measure.hide()                      # older firmware only: it diagnoses each capture
        self.res_empty.setMinimumHeight(96)
        lay.addWidget(self.res_empty)

        # everything of one run; greyed (opacity) when it is the last run's
        self.results_box = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(self.results_box)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(12)
        hero = QtWidgets.QHBoxLayout()
        hero.setSpacing(12)
        self.card_health = Card("Machine health")
        self.ring = HealthRing()
        self.ring.setMinimumHeight(190)
        self.ring.setToolTip("Combined score of all findings (100 = no fault)")
        self.card_health.add(self.ring, 1)
        self.health_sub = label("Combined score of all findings", "small", wrap=True)
        self.health_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.card_health.add(self.health_sub)
        hero.addWidget(self.card_health, 1)

        self.card_top = Card("Top findings")
        top_box = QtWidgets.QWidget()
        self.top_lay = QtWidgets.QVBoxLayout(top_box)
        self.top_lay.setContentsMargins(0, 0, 0, 0)
        self.top_lay.setSpacing(0)
        self.top_empty = label("The device reported no findings list.", "muted", wrap=True)
        self.top_lay.addWidget(self.top_empty)
        self.top_healthy = S.HealthyBanner("No faults found", "All rules that could run are within their limits.")
        self.top_lay.addWidget(self.top_healthy)
        self.top_rows: list[S.FindingMini] = []
        self.top_divs: list[QtWidgets.QWidget] = []
        for i in range(4):                           # built once, updated in place (never deleted)
            if i:
                dv = divider()
                self.top_divs.append(dv)
                self.top_lay.addWidget(dv)
            r = S.FindingMini()
            self.top_rows.append(r)
            self.top_lay.addWidget(r)
        for x in [self.top_empty, self.top_healthy] + self.top_rows + self.top_divs:
            x.hide()
        self.card_top.add(top_box)
        self.card_top.body.addStretch(1)
        hero.addWidget(self.card_top, 2)
        rl.addLayout(hero)

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(12)
        self.tiles: dict[str, KpiTile] = {}
        for i, (key, title) in enumerate(SUMMARY):
            t = KpiTile(title)
            self.tiles[key] = t
            grid.addWidget(t, 0, i)
            grid.setColumnStretch(i, 1)
        theme.set_role(self.tiles["sensors"].value, "kpiSmall")
        self.tiles["sensors"].value.setWordWrap(True)
        rl.addLayout(grid)

        self.healthy = S.HealthyBanner("No faults found", HEALTHY_TEXT)
        self.healthy.hide()
        rl.addWidget(self.healthy)
        self.find_box = QtWidgets.QWidget()
        self.find_lay = QtWidgets.QVBoxLayout(self.find_box)
        self.find_lay.setContentsMargins(0, 0, 0, 0)
        self.find_lay.setSpacing(12)
        rl.addWidget(self.find_box)

        self.card_na = Card("Not assessable")
        self.card_na.add(label("Rules that could not run on this capture, why, and what lets them run.", "muted",
                               wrap=True))
        self.na_box = QtWidgets.QWidget()
        self.na_lay = QtWidgets.QVBoxLayout(self.na_box)
        self.na_lay.setContentsMargins(0, 0, 0, 0)
        self.na_lay.setSpacing(8)
        self.card_na.add(self.na_box)
        self.card_na.hide()
        rl.addWidget(self.card_na)
        lay.addWidget(self.results_box)
        return w

    def _build_alarms(self) -> QtWidgets.QWidget:
        card = Card("Alarms")
        self.card_alarms = card
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label("Alarm state", "muted"))
        self.al_badge = Badge(SEVERITY_LABEL[0], "ok")
        row.addWidget(self.al_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.al_text = label("", "muted", wrap=True)
        row.addWidget(self.al_text, 1)
        self.btn_ack = button("Acknowledge", None, tip="Clear a latched alarm (ack)", on_click=self._ack)
        row.addWidget(self.btn_ack, 0, Qt.AlignmentFlag.AlignVCenter)
        card.add(row)
        self.al_note = label("", "small", wrap=True)
        card.add(self.al_note)
        self.al_section = _Section("Alarm outputs")
        card.add(self.al_section)
        card.body.addStretch(1)
        return card

    def _build_thresholds(self) -> QtWidgets.QWidget:
        card = Card("Thresholds")
        self.card_thr = card
        card.add(label("Fixed limits of the active profile. While Automatic Diagnostic runs every analysis is checked "
                       "against them, in addition to the findings.", "muted", wrap=True))
        cols = QtWidgets.QHBoxLayout()
        cols.setSpacing(28)
        self.thr_left = _Section("Velocity and acceleration")
        self.thr_right = _Section("Impacts, sound, temperature, anomaly")
        cols.addWidget(self.thr_left, 1, Qt.AlignmentFlag.AlignTop)
        cols.addWidget(self.thr_right, 1, Qt.AlignmentFlag.AlignTop)
        card.add(cols)
        self.thr_note = label("", "small", wrap=True)
        card.add(self.thr_note)
        return card

    def _build_baseline(self) -> QtWidgets.QWidget:
        card = Card("Healthy baseline")
        self.card_baseline = card
        card.add(label("Learn while the machine is known to be in good condition, at its normal load and speed, with "
                       "the sensor at its usual point. Afterwards every analysis gets an anomaly score: about 1 is "
                       "normal scatter, above the profile's anomaly threshold (m.anomw) the device reports a deviation - "
                       "even for faults no rule describes.", "muted", wrap=True))
        self.bl_status = kit.KvList()
        card.add(self.bl_status)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(label("Captures", "muted"))
        n = self.ctx.prefs.get("machine.baselineN", 10)
        self.bl_n = kit.NoWheelSpin(3, 50, int(n) if is_num(n) else 10)
        self.bl_n.setAccessibleName("Captures to learn")
        row.addWidget(self.bl_n)
        self.bl_learn = button("Learn baseline", "primary", on_click=self._learn_baseline)
        self.bl_cancel = button("Cancel", None, on_click=self._cancel_task)
        self.bl_cancel.hide()
        self.bl_clear = button("Clear", "danger", on_click=self._clear_baseline)
        for b in (self.bl_learn, self.bl_cancel, self.bl_clear):
            row.addWidget(b)
        row.addStretch(1)
        card.add(row)
        self.bl_prog = kit.progress_bar()
        self.bl_prog_text = label("", "muted", wrap=True)
        self.bl_prog.hide()
        self.bl_prog_text.hide()
        card.add(self.bl_prog)
        card.add(self.bl_prog_text)
        card.body.addStretch(1)
        return card

    def _build_history(self) -> QtWidgets.QWidget:
        self.card_hist = Card("Health and anomaly this session")
        self.hist = _HistoryPlot(x_label="Time", y_label="score", min_height=220)
        self.hist.setAxisItems({"bottom": pg.DateAxisItem(orientation="bottom")})
        self.hist.apply_theme()
        self.hist.plotItem.getViewBox().setMouseEnabled(x=True, y=False)
        self.hist.add_legend()
        self.c_health = self.hist.add_curve("Health (0-100)", 5, 1.6)
        self.c_anom = self.hist.add_curve("Anomaly ×10", 4, 1.4)
        for c in (self.c_health, self.c_anom):           # one dot per analysis (a run may have a single one)
            c.setSymbol("o")
            c.setSymbolSize(5)
            c.setSymbolPen(None)
        self._style_history()
        self.hist.set_hover_format(lambda x, y: f"{fmt_time(x)}   {y:.0f}")
        self.hist.plotItem.setYRange(0, 100, padding=0.02)
        self.card_hist.add(self.hist, 1)
        self.hist_note = S.note("")
        self.card_hist.add(self.hist_note)
        return self.card_hist

    def _build_matrix(self) -> QtWidgets.QWidget:
        self.card_matrix = Card("Which sensor sees which fault")
        self.btn_matrix = button("Show", "sm", on_click=self._toggle_matrix)
        self.card_matrix.add_header_widget(self.btn_matrix)
        self.matrix_box = QtWidgets.QWidget()
        self.matrix_grid = QtWidgets.QGridLayout(self.matrix_box)
        self.matrix_grid.setContentsMargins(0, 0, 0, 0)
        self.matrix_grid.setHorizontalSpacing(18)
        self.matrix_grid.setVerticalSpacing(4)
        self.card_matrix.add(self.matrix_box)
        self.matrix_note = S.note("● primary evidence   ○ supporting evidence")
        self.card_matrix.add(self.matrix_note)
        self.matrix_box.hide()
        self.matrix_note.hide()
        return self.card_matrix

    # ----------------------------------------------------------- lifecycle ---
    def on_show(self) -> None:
        if not self.form.fields and self._online():
            self._rebuild_form()
        self._na_sig = None
        self.redraw.now()
        if self._online() and self.baseline["valid"] is None:
            self.run(self._refresh_baseline_status())

    def on_hide(self) -> None:
        self.redraw.stop()

    def on_theme(self) -> None:
        self._bands_theme()
        self._style_history()
        for c in self._cards.values():
            c.render_details()
        self._na_sig = None
        self.redraw.mark_all()

    def _reset_run_state(self) -> None:
        """A new device (or none): forget the run bookkeeping and the session history."""
        on = self._running()
        self._was_on = on
        self._since = time.time() if on else None
        self._since_joined = on                 # it was running before this page saw it start
        self._stopped_at = None
        self._run_count = 0
        self._result_setup = None
        self._busy = False
        self._setup_user = False
        self._na_sig = None
        self._hist.clear()
        dg = self._diag()
        if dg is not None:                      # a device that already has a result (page built after connecting)
            self._add_history(dg)
            self._result_setup = self._run_setup() if self._supported() else "profile"
        self._sync_setup()

    def _sync_setup(self) -> None:
        """The setup selection follows the device unless the user picked one here; older firmware: the profile."""
        if self._old_fw():
            self.setup = "profile"
            self._setup_user = False
            return
        ad = self._ad()
        if not self._setup_user and ad.get("supported") and ad.get("setup") in SETUP_NAMES:
            self.setup = ad["setup"]

    def _track_run(self) -> None:
        """Run bookkeeping on an on / off transition (since when, analyses of the run, history break)."""
        on = self._running()
        if on and not self._was_on:
            d = self._dev()
            self._since = time.time()
            self._since_joined = d is not None and not d.is_connected     # seen in the connect handshake
            self._run_count = 0
            self._stopped_at = None
        elif not on and self._was_on:
            self._stopped_at = time.time()
            self._since = None
            self._hist.append((time.time(), math.nan, math.nan))           # the history line breaks here
        self._was_on = on

    def _on_device_changed(self, _dev) -> None:
        self.names = ["", "", "", ""]
        self.modes.reset()
        self.baseline = _baseline_reset()
        self._reset_run_state()
        self._set_details_expanded(not self._running())
        self._rebuild_form()
        self.update_badge()
        self.redraw.mark_all()

    def _on_connected(self, _info) -> None:
        self._rebuild_form()
        self._sync_setup()
        self.update_badge()
        self.redraw.mark_all()
        self.run(self._refresh_baseline_status())

    def _on_disconnected(self, _reason) -> None:
        self.baseline["learning"] = False
        self._busy = False
        self._rebuild_form()
        self.update_badge()
        self.redraw.mark_all()

    def _on_state(self, *_a) -> None:
        self.update_badge()
        self.redraw.mark("status", "setup", "results", "findings", "na", "alarms", "baseline")

    def _on_hello(self, *_a) -> None:
        self._sync_setup()
        if self._form_supported is not None and self._form_supported != self._supported():
            self._rebuild_form()                   # the option labels follow the firmware generation
        self._na_sig = None
        self.update_badge()
        self.redraw.mark_all()

    def _on_autodiag(self, *_a) -> None:
        was = self._was_on
        self._track_run()
        if was != self._was_on:
            self._setup_user = False
            self._set_details_expanded(not self._was_on)     # collapsed while it runs, open when it stops
        self._sync_setup()
        self._na_sig = None
        self.update_badge()
        self.redraw.mark_all()

    def _add_history(self, dg: dict) -> None:
        t = dg.get("receivedAt") if is_num(dg.get("receivedAt")) else time.time()
        h = float(dg["health"]) if is_num(dg.get("health")) else math.nan
        a = min(100.0, float(dg["anomaly"]) * 10) if is_num(dg.get("anomaly")) else math.nan
        self._hist.append((float(t), h, a))

    def _on_diag(self, dg) -> None:
        if isinstance(dg, dict):
            self._add_history(dg)
            if self._running():
                self._run_count += 1
            self._result_setup = self._run_setup() if self._supported() else "profile"
        self.update_badge()
        self.redraw.mark("status", "results", "findings", "na", "history")

    def _on_schema(self, *_a) -> None:
        self._rebuild_form()
        self.redraw.mark_all()

    def _on_settings(self, det) -> None:
        changed = det.get("changed") if isinstance(det, dict) else None
        self.form.device_changed(changed if isinstance(changed, list) else None)
        self._na_sig = None
        self.redraw.mark("status", "setup", "na", "alarms", "baseline")

    def _on_live(self, _lv) -> None:
        now = time.monotonic()
        if now - self._live_at < 1.0:            # alarm state / anomaly / baseline flag: 1 Hz is plenty
            return
        self._live_at = now
        self.redraw.mark("alarms", "baseline")

    def _on_pref(self, key: str, _v) -> None:
        if str(key).startswith("units."):
            self.redraw.mark("results")

    def _on_event(self, e) -> None:
        if not isinstance(e, dict):
            return
        self.modes.on_event(e)
        ev = e.get("ev")
        if ev == "baseline":
            self._on_baseline_event(e)
        elif ev in ("alarm", "alarm_clear"):
            self.redraw.mark("alarms")
        elif ev == "profile":
            # profile switched (here or on the device): staged edits and the baseline belong to the old one
            self.form.revert()
            self.baseline = _baseline_reset()
            if self._online():
                self.run(self._refresh_baseline_status())
            self.redraw.mark("setup", "alarms", "baseline")
        elif ev == "mode":
            if e.get("mode") != "baseline" and self.baseline["learning"]:
                self.baseline["learning"] = False
                self.run(self._refresh_baseline_status())
            self.redraw.mark("baseline", "status")

    # ---------------------------------------------------------------- badge ---
    def update_badge(self) -> None:
        """Number of findings in the colour of the worst one while it runs; cleared otherwise (page hidden too)."""
        lst = self._sorted_findings(self._diag()) if self._live_results() else None
        if lst:
            worst = max(S.sev_level(f) for f in lst)
            b = (str(len({str(f.get("f")) for f in lst})), S.SEV_CSS[worst])
        else:
            b = ("", "")
        if b != self._badge:
            self._badge = b
            self.ctx.set_badge(self.view_id, *b)

    # ------------------------------------------------------- start / stop ---
    def _start(self) -> None:
        self._start_with(self.setup)

    def _switch_setup(self) -> None:
        self._start_with(self.setup)              # "autodiag start <setup>" while it runs changes the setup

    def _start_with(self, setup: str) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            self.toast(S.CONNECT_FIRST, "info")
            return
        if not self._supported():
            self.toast(f"This firmware always diagnoses; Start / Stop need firmware {FW_NEEDED}.", "warn")
            return
        n = len(self.form.pending)
        if n:
            if self.form.invalid_keys():
                self.toast("Fix the invalid values (or press Revert) before starting.", "warn")
                return
            if not self.ctx.confirm(f"Apply {_plural(n, 'unapplied change', 'unapplied changes')} before starting "
                                    "Automatic Diagnostic?", "Start Automatic Diagnostic", "Apply and start"):
                return
        self.run(self._start_async(dev, setup, bool(n)))

    async def _start_async(self, dev, setup: str, apply_first: bool) -> None:
        self._busy = True
        was_on = self._running()
        self.redraw.now("status")
        try:
            if apply_first:
                res = await self.form.apply()
                if res["failed"]:
                    self.toast("Not started: " + ", ".join(f"{x['key']} ({x['err']})" for x in res["failed"]) +
                               " rejected", "error")
                    return
            await dev.autodiag_start(setup)
            name = SETUP_NAMES.get(setup, setup)
            self.toast(f"Automatic Diagnostic now uses the {name} setup" if was_on else
                       f"Automatic Diagnostic started ({name} setup)", "ok")
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.toast("Start failed: " + (str(e) or e.__class__.__name__), "error")
        finally:
            self._busy = False
            self._on_form_change()
            self.redraw.mark("status", "setup")

    def _stop(self) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            self.toast(S.CONNECT_FIRST, "info")
            return
        if not self._supported():
            self.toast(f"This firmware always diagnoses; Start / Stop need firmware {FW_NEEDED}.", "warn")
            return
        self.run(self._stop_async(dev))

    async def _stop_async(self, dev) -> None:
        self._busy = True
        self.redraw.now("status")
        try:
            await dev.autodiag_stop()
            self.toast("Automatic Diagnostic stopped: back to manual analysis", "ok")
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.toast("Stop failed: " + (str(e) or e.__class__.__name__), "error")
        finally:
            self._busy = False
            self.redraw.mark("status", "setup")

    def _ack(self) -> None:
        S.device_action(self, lambda d: d.ack(), "Alarm acknowledged", "Acknowledge failed",
                        lambda _r: self.redraw.mark("alarms"))

    def _measure(self) -> None:
        S.device_action(self, lambda d: d.measure(), "Measurement started", "Measure failed")

    # ---------------------------------------------------------------- setup ---
    def _pick_setup(self, key: str) -> None:
        if key not in SETUP_NAMES or (key == "auto" and self._old_fw()):
            self.redraw.now("setup")
            return
        self.setup = key
        self._setup_user = True
        if key == "profile" and not self._details_open:
            self._set_details_expanded(True)
        self.redraw.now("setup", "status")

    def _on_details_toggled(self, on: bool) -> None:
        self._details_open = bool(on)
        self.redraw.now("setup")

    def _set_details_expanded(self, on: bool) -> None:
        self._details_open = bool(on)
        if self.details_toggle.expanded != self._details_open:
            self.details_toggle.set_expanded(self._details_open)
        self.redraw.mark("setup")

    def _on_profile_click(self, key: str) -> None:
        try:
            i = int(key)
        except (TypeError, ValueError):
            return
        dev = self.ctx.connected_device
        if dev is None or i == self._active_profile():
            self._render_profiles()
            return
        n = len(self.form.pending)
        if n and not self.ctx.confirm(f"Discard {_plural(n, 'unapplied change', 'unapplied changes')} and switch to "
                                      f"profile {i + 1}?", "Switch profile", "Discard and switch", danger=True):
            self._render_profiles()
            return
        self.form.revert()
        self.run(self._switch_profile_async(dev, i))

    async def _switch_profile_async(self, dev, i: int) -> None:
        try:
            r = await dev.set_profile(i + 1)          # "profile n", then the settings are read again
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
            self.baseline = _baseline_reset()
            self.toast(f"Profile {i + 1} active", "ok")
            self.run(self._refresh_baseline_status())
        except Exception as e:  # noqa: BLE001
            self.toast("Profile switch failed: " + (str(e) or e.__class__.__name__), "error")
        self._render_profiles()
        self.redraw.mark("setup", "alarms", "baseline")

    def _focus_setting(self, key: str) -> None:
        """Show a setting of the inline editor (switching to Machine details for a machine-only one)."""
        if key in MACHINE_ONLY and self.setup != "profile" and not self._old_fw():
            self.setup = "profile"
            self._setup_user = True
        self._set_details_expanded(True)
        self.redraw.now("setup", "status")
        if key not in self.form.fields:
            self.ctx.navigate("machine")
            return
        self._pending_focus = key
        QtCore.QTimer.singleShot(0, self._do_focus)

    def _do_focus(self) -> None:
        key, self._pending_focus = self._pending_focus, None
        f = self.form.fields.get(key) if key else None
        if f is None:
            return
        try:
            kit.scroll_into_view(f)
            f.input.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:                       # the row was rebuilt meanwhile
            pass

    def _goto(self, w: QtWidgets.QWidget) -> None:
        try:
            self.page_scroll.ensureWidgetVisible(w, 20, 20)
        except RuntimeError:
            pass

    # ----------------------------------------------------------------- form ---
    def _all_sections(self) -> list[_Section]:
        return list(self.sections.values()) + [self.geo, self.al_section, self.thr_left, self.thr_right]

    def _option_override(self, key: str, d: dict) -> dict | None:
        """Desktop wording of the two options (``diag.auto`` means "start at power-up" since firmware 1.4.0; older
        firmware keeps its own label and help)."""
        if key == "diag.auto" and self._supported():
            hlp = str(d.get("help") or "")
            return {"label": "Start at power-up",
                    "help": hlp if ("power" in hlp.lower() or "boot" in hlp.lower()) else
                    "Start Automatic Diagnostic when the device is switched on"}
        if key == "diag.minconf":
            return {"label": "Minimum confidence"}
        return None

    def _rebuild_form(self) -> None:
        """(Re)create the setting rows from the schema; one form, so one Apply writes everything.  Staged edits
        survive the rebuild.  Keys the firmware does not have are left out."""
        keep = dict(self.form.pending) if self.form is not None else {}
        for sec in self._all_sections():
            sec.clear()
        old = self.form
        self.form = kit.SettingsForm(self._dev)
        self.form.changed.connect(self._on_form_change)
        if old is not None:
            try:
                old.changed.disconnect(self._on_form_change)
            except (RuntimeError, TypeError):
                pass
            old.fields.clear()
        self._form_supported = self._supported()
        d = self._dev()
        schema = (d.schema if d is not None else None) or []
        if self._online() and schema:
            by_key = {x.get("key"): x for x in schema if isinstance(x, dict) and x.get("key")}

            def add(sec: _Section, key: str, override=None) -> None:
                dd = by_key.get(key)
                if dd:
                    ov = override(key, dd) if override else None
                    sec.add(self.form.field(dict(dd, **ov) if ov else dd))

            for sid, _title, keys in DETAIL_SECTIONS:
                for k in keys:
                    add(self.sections[sid], k)
            add(self.sections["bearing"], BEARING_KEY)
            for k in GEOMETRY_KEYS:
                add(self.geo, k)
            for k in COMMON_KEYS:
                add(self.sections["common"], k)
            for k in OPTION_KEYS:
                add(self.sections["options"], k, self._option_override)
            for k in ALARM_KEYS:
                add(self.al_section, k)
            for k in THRESHOLD_KEYS[:5]:
                add(self.thr_left, k)
            for k in THRESHOLD_KEYS[5:]:
                add(self.thr_right, k)
            for k, v in keep.items():
                f = self.form.fields.get(k)
                if f is not None:
                    self.form.pending[k] = v
                    f.set_error(kit.validate(f.d, v))
            self.form.render_all()
        self._on_form_change()

    def _on_form_change(self, *_a) -> None:
        self._render_apply_bar()
        self._render_dependent()
        if hasattr(self, "redraw"):
            self.redraw.mark("setup", "status")

    def _pending_scope(self) -> str:
        act = self._active_profile() + 1
        prof = [k for k in self.form.pending if kit.has(self.form.descriptor(k), "profile") or k.startswith("m.")]
        if not prof:
            return "Device settings"
        if len(prof) == len(self.form.pending):
            return f"Profile {act}"
        return f"Profile {act} and device settings"

    def _render_apply_bar(self) -> None:
        n = len(self.form.pending)
        busy = self.form.busy
        self.apply_bar.setVisible(bool(n) or busy)
        if not (n or busy):
            return
        bad = len(self.form.invalid_keys())
        self.ab_badge.set(_plural(n, "unapplied change", "unapplied changes"), "watch")
        self.ab_text.setText(f"{bad} invalid value(s) - fix before applying" if bad else self._pending_scope())
        self.btn_apply.setText("Applying…" if busy else "Apply")
        self.btn_apply.setEnabled(not bad and not busy and self._online())
        self.btn_revert.setEnabled(not busy)

    def _apply(self) -> None:
        if self.form.pending and not self.form.busy:
            self.run(self._apply_async())

    def _revert(self) -> None:
        self.form.revert()

    async def _apply_async(self) -> None:
        res = await self.form.apply()
        if res["failed"]:
            self.toast(f"{len(res['failed'])} rejected: " +
                       ", ".join(f"{x['key']} ({x['err']})" for x in res["failed"]), "error")
        elif res["ok"]:
            self.toast(f"{_plural(len(res['ok']), 'setting', 'settings')} applied", "ok")
        self._on_form_change()

    def _render_dependent(self) -> None:
        """Dim the settings that the current choices ignore (the firmware keeps them) and explain why."""
        f = self.form

        def dim(key: str, on: bool) -> None:
            fld = f.fields.get(key)
            if fld is not None:
                fld.set_dim(on)

        manual = f.current("m.speed") == "1"
        dim("m.rpmtol", manual)
        self.speed_note.setText(("Manual: the RPM above is used as the exact running speed (no search)." if manual
                                 else "Auto: the running speed is searched in the spectrum within ± tolerance around the "
                                      "RPM above.") if "m.speed" in f.fields else "")
        self.speed_note.setVisible("m.speed" in f.fields)
        iso_mode = f.current("m.alarm") != "1"
        for k in ("m.velw", "m.vela"):
            dim(k, iso_mode)
        self.thr_note.setText(("ISO zones: the velocity limits are the zone boundaries of the ISO class (warning at "
                               "C, alarm at D); the custom velocity limits are ignored." if iso_mode else
                               "Custom: warning and alarm use the velocity limits above.")
                              if "m.alarm" in f.fields else "")
        al_off = f.current("al.en") == "0"
        for k in ("al.led", "al.latch", "al.buzzer"):
            dim(k, al_off)
        custom = kit.to_float(f.current(BEARING_KEY)) == 1
        self.geo.setVisible(custom and self.geo.count > 0)

    def _text_of(self, key: str) -> str | None:
        d = self.form.descriptor(key)
        cur = self.form.current(key)
        if d is None or cur is None:
            return None
        t = kit.format_raw(d, cur)
        return None if t in ("", DASH) else t

    def _setup_summary(self) -> str:
        """One line with the numbers the run uses (shown while the details are collapsed)."""
        if not self._online():
            return ""
        act = self._active_profile()
        parts = [f"Profile {act + 1}" + (f" · {self.names[act]}" if self.names[act] else "")]
        if self.setup == "profile":
            parts.append(self._text_of("m.type"))
            rpm = self._text_of("m.rpm")
            if rpm:
                tol = self._text_of("m.rpmtol")
                parts.append(rpm + (" exact" if self.form.current("m.speed") == "1" else f" ± {tol}" if tol else ""))
            brg = kit.to_float(self.form.current(BEARING_KEY))
            if brg is not None and brg > 0:
                parts.append(f"bearing {self._text_of(BEARING_KEY)}")
            for key, one, many in (("m.teeth", "tooth", "teeth"), ("m.blades", "blade", "blades"),
                                   ("m.poles", "pole", "poles")):
                n = kit.to_float(self.form.current(key))
                if n is not None and n > 0:
                    parts.append(_plural(int(n), one, many))
        else:
            parts.append("speed estimated by the device")
        parts += [self._text_of("m.iso"), self._text_of("m.line")]
        return " · ".join(p for p in parts if p)

    # ============================================================ rendering ===
    def render_status(self) -> None:
        d = self._dev()
        online = self._online()
        hello = self._hello()
        supported = self._supported()
        old = self._old_fw()
        on = self._running()
        run_setup = self._run_setup()
        variant = "muted"
        if d is None:
            badge, title = "Not connected", "Not connected"
            detail = (S.NOT_CONNECTED + " Automatic Diagnostic can then be started with one of two setups: Auto, or "
                      "Machine details.")
        elif not online:
            st = str(getattr(d, "state", "") or "")
            badge = {"connecting": "Connecting…", "reconnecting": "Reconnecting…"}.get(st, "Disconnected")
            title = "Device not connected"
            detail = ("" if hello is None else
                      "Last known state: " + ("running." if on else "off (manual analysis)."))
        elif hello is None:
            badge, title, detail = "Connecting…", "Connecting…", ""
        elif old:
            badge, variant = "Always on", "ok"
            title = "Diagnosing every capture"
            n = self._run_count
            detail = (f"Firmware {hello.get('fw') or '?'} diagnoses every capture against the active machine profile. "
                      + (f"{_plural(n, 'analysis', 'analyses')} since the app connected." if n else ""))
        elif on:
            badge, variant = "Running", "ok"
            title = f"Running · {SETUP_NAMES[run_setup]} setup"
            bits = []
            if self._since:
                bits.append(f"since {fmt_time(self._since)}" +
                            (" (already running when the app connected)" if self._since_joined else ""))
            bits.append(_plural(self._run_count, "analysis", "analyses"))
            dg = getattr(d, "diag", None)
            if isinstance(dg, dict) and is_num(dg.get("receivedAt")):
                bits.append(f"last {fmt_time(dg['receivedAt'])}")
            detail = " · ".join(bits) + ". The device records continuously and raises alarms."
        else:
            badge, title = "Off", "Off · manual analysis"
            detail = "Choose a setup below and press Start." + (
                f" Stopped at {fmt_time(self._stopped_at)}." if self._stopped_at else "")
        self.st_badge.set(badge, variant)
        self.st_title.setText(title)
        self.st_detail.setText(detail)
        self.st_detail.setVisible(bool(detail))

        can = online and supported and not self._busy
        self.btn_start.setVisible(not on)
        self.btn_stop.setVisible(on)
        self.btn_start.setText("Starting…" if self._busy and not on else f"Start · {SETUP_NAMES.get(self.setup)}")
        why_not = ("Connect a device first" if not online else
                   f"This firmware always diagnoses; Start / Stop need firmware {FW_NEEDED}" if not supported else "")
        self.btn_start.setToolTip(why_not or f"Start Automatic Diagnostic with the {SETUP_NAMES.get(self.setup)} setup")
        self.btn_start.setEnabled(can)
        self.btn_stop.setText("Stopping…" if self._busy and on else "Stop")
        kit.set_enabled(self.btn_stop, can)
        self.btn_stop.setToolTip(why_not or "Stop Automatic Diagnostic: back to manual analysis")
        switch = online and supported and on and self.setup != run_setup
        self.btn_switch.setVisible(switch)
        if switch:
            self.btn_switch.setText(f"Switch to {SETUP_NAMES[self.setup]}")
            self.btn_switch.setToolTip(f"Continue with the {SETUP_NAMES[self.setup]} setup (autodiag start "
                                       f"{self.setup})")
            self.btn_switch.setEnabled(not self._busy)
        connected = d is not None and hello is not None
        self.mode_manual_badge.set("active" if connected and online and not on else "", "ok")
        self.mode_auto_badge.set("active" if connected and online and on else "", "ok")
        self.old_note.setVisible(old)
        if old:
            self.old_note_text.setText(
                f"This device runs firmware {hello.get('fw') or '?'}, which always diagnoses every capture against the "
                f"active machine profile. Start / Stop and the Auto setup need firmware {FW_NEEDED}; the results below "
                "are shown as usual.")

    def _render_profiles(self) -> None:
        d = self._dev()
        hello = self._hello() or {}
        profs = hello.get("profiles")
        if isinstance(profs, list):
            for i, n in enumerate(profs[:4]):
                if n and not self.names[i]:
                    self.names[i] = str(n)
        act = self._active_profile()
        nm = kit.device_raw(d, "m.name")
        if nm:
            self.names[act] = nm
        on = self._online()
        for key, b in self.prof_buttons.items():
            i = int(key)
            b.setText(f"{i + 1} · {self.names[i] or f'Machine {i + 1}'}")
            b.setToolTip("Active profile" if i == act else f"Switch to profile {i + 1}")
            b.setEnabled(on)
            if i == act and not b.isChecked():
                b.setChecked(True)
        self.prof_hint.setText(
            f"Machine details, thresholds and the baseline belong to profile {act + 1}. The device diagnoses against "
            "the active profile and the trend log records it.")

    def render_setup(self) -> None:
        d = self._dev()
        online = self._online()
        old = self._old_fw()
        supported = self._supported()
        on = self._running()
        run_setup = self._run_setup()
        if old:
            self.setup = run_setup = "profile"
        for key, o in self.opts.items():
            o.set_selected(key == self.setup)
            o.set_badge("in use" if online and on and key == run_setup else "")
            o.setEnabled(online and (supported or key == "profile"))
            o.set_note(f"Needs firmware {FW_NEEDED}" if old and key == "auto" else "")
        self.setup_intro.setText(
            "How the device should diagnose. The choice is sent with Start." if not old else
            "This firmware always uses the machine details of the active profile.")
        show = d is not None
        self.prof_row.setVisible(show and online)
        if show and online:
            self._render_profiles()
        self.details_toggle.setVisible(show)
        self.details_summary.setVisible(show and not self._details_open)
        self.details_summary.setText(self._setup_summary())
        self.details.setVisible(self._details_open or not show)
        schema = (getattr(d, "schema", None) if d is not None else None) or []
        ready = online and bool(schema) and bool(self.form.fields)
        if d is None:
            self.form_empty.setText("Connect a device (or start the demo) to enter the machine details.")
        elif not online:
            self.form_empty.setText("The device is not connected.")
        elif not ready:
            self.form_empty.setText("Waiting for the settings registry from the device…")
        self.form_empty.setVisible(not ready)
        self.form_cols.setVisible(ready)
        if not ready:
            return
        details = self.setup == "profile"
        for sid in ("machine", "speed", "drive", "bearing"):
            sec = self.sections[sid]
            sec.setVisible(details and sec.count > 0)
        self.auto_box.setVisible(not details)
        for sid in ("common", "options"):
            sec = self.sections[sid]
            sec.setVisible(sec.count > 0)
        boot = supported and "diag.auto" in self.form.fields
        self.opt_note.setVisible(boot)
        if boot:                                 # Start stores the setup (diag.setup); power-up uses the stored one
            self.opt_note.setText(f"At power-up the device uses the setup of the last Start (now: "
                                  f"{SETUP_NAMES[run_setup]}).")
        self._render_dependent()

    def _empty_text(self) -> tuple[str, str]:
        d = self._dev()
        if d is None:
            return "No results", (S.NOT_CONNECTED + " With Automatic Diagnostic running, the findings, the health "
                                  "score and the alarms appear here.")
        if not self._online():
            return "No results", "The device is not connected."
        if self._hello() is None:
            return "No results yet", "Connecting…"
        if self._old_fw():
            return "No diagnosis yet", ("This firmware diagnoses every capture: measure once (or Record on the "
                                        "Overview) and the results appear after the capture.")
        if self._running():
            return "Waiting for the first analysis", ("The device records continuously; the first results arrive after "
                                                      "its first capture (a few seconds).")
        return "No results yet", ("Choose a setup and press Start: the device then records continuously and diagnoses "
                                  "every capture.")

    def _set_stale(self, stale: bool) -> None:
        """Grey the results of the last run (they are not updated any more)."""
        if stale and self._fx is None:
            fx = QtWidgets.QGraphicsOpacityEffect(self.results_box)
            fx.setOpacity(0.5)
            self.results_box.setGraphicsEffect(fx)
            self._fx = fx
        elif not stale and self._fx is not None:
            self.results_box.setGraphicsEffect(None)      # Qt deletes the effect
            self._fx = None

    def render_results(self) -> None:
        ctx = self.ctx
        dg = self._diag()
        live = self._live_results()
        self._set_stale(dg is not None and not live)
        if dg is None:
            self.results_box.hide()
            self.res_badge.set("", None)
            self.res_meta.setText("")
            title, text = self._empty_text()
            self.res_empty_title.setText(title)
            self.res_empty_text.setText(text)
            self.btn_measure.setVisible(self._online() and self._old_fw())
            self.res_empty.show()
            return
        self.btn_measure.hide()
        self.res_empty.hide()
        self.results_box.show()
        t = dg.get("receivedAt")
        cid = dg.get("cid")
        cap = f"capture #{cid}" if cid is not None else ""
        setup = SETUP_NAMES.get(self._result_setup or "", "") if self._supported() else ""
        if live:
            self.res_badge.set("Live", "ok")
            self.res_meta.setText(" · ".join(x for x in (cap, fmt_time(t) if is_num(t) else "",
                                                         f"{setup} setup" if setup else "") if x))
        else:
            self.res_badge.set("Last run", "muted")
            when = f"Results from {fmt_time(t)}" if is_num(t) else "Results of the last run"
            why = ("Automatic Diagnostic is off: they are not updated." if self._online()
                   else "The device is not connected: they are not updated.")
            self.res_meta.setText(f"{when}" + (f" ({cap})" if cap else "") + f". {why}")

        # health ring (DIAG health: LIVE health is 0 while Automatic Diagnostic is off)
        lvl = int(dg["level"]) if is_num(dg.get("level")) else 0
        sv = kb.sev(lvl)
        hv = dg.get("health")
        self.ring.set_value(hv if is_num(hv) else None, _health_word(hv))
        self.health_sub.setText(f"Overall level: {sv['label']} - {sv['meaning']}")

        # top findings by confidence
        found = dg.get("findings")
        top: list[dict] = []
        if isinstance(found, list):
            top = sorted((f for f in found if isinstance(f, dict)),
                         key=lambda f: -(f.get("c") if is_num(f.get("c")) else 0))[:len(self.top_rows)]
        self.top_empty.setVisible(not isinstance(found, list))
        self.top_healthy.setVisible(isinstance(found, list) and not top)
        for i, row in enumerate(self.top_rows):
            if i < len(top):
                f = top[i]
                row.set(str(f.get("name") or kb.get(f.get("f"))["name"]), S.sev_level(f), f.get("c"))
                row.show()
            else:
                row.hide()
            if i:
                self.top_divs[i - 1].setVisible(i < len(top))

        # summary tiles
        iso = dg.get("iso") if isinstance(dg.get("iso"), dict) else None
        if iso:
            sub = (fmt_vel(iso.get("vel"), ctx.units().get("vel")) if is_num(iso.get("vel")) else "") + \
                  (f" · {iso['class']}" if iso.get("class") else "")
            z = iso.get("zone")
            self.tiles["iso"].set(str(z or DASH), "", sub + (f" · {kb.ZONES[z]['title']}" if z in kb.ZONES else ""))
        else:
            self.tiles["iso"].set(DASH, "", "")
        spd = dg.get("speed") if isinstance(dg.get("speed"), dict) else None
        if spd and is_num(spd.get("rpm")) and spd["rpm"] > 0:
            val, unit = f"{round(spd['rpm']):,}", "RPM"
        else:
            val, unit = DASH, ""
        sub = ""
        if spd:
            sub = (f"confidence {round(spd['conf'] * 100)} % · " if is_num(spd.get("conf")) else "") + str(
                spd.get("src") or "")
        self.tiles["speed"].set(val, unit, sub)
        an = dg.get("anomaly")
        self.tiles["anom"].set(S.fmt_fixed(an, 1), "", ("far from baseline" if an > 4 else "drifting" if an > 2
                                                        else "in family") if is_num(an) else "no baseline yet")
        sens = dg.get("sensors")
        names = ", ".join(_sensor_name(str(s)) for s in sens) if isinstance(sens, list) and sens else DASH
        self.tiles["sensors"].set(names, "", cap)

    def _toggled(self, key: str, on: bool) -> None:
        self._expanded[key] = on

    def render_findings(self) -> None:
        dg = self._diag()
        lst = self._sorted_findings(dg)
        # Cards are pooled per fault key (at most one per rule): detach them all, then re-add the current ones in
        # order.  Reusing them keeps an expanded knowledge-base section open while new results arrive.
        while self.find_lay.count():
            self.find_lay.takeAt(0)
        for c in self._cards.values():
            c.hide()
        if not lst:
            self.healthy.setVisible(lst is not None)
            self.find_box.setVisible(False)
            return
        self.healthy.hide()
        self.find_box.show()
        shown: set[str] = set()
        for i, f in enumerate(lst):
            key = str(f.get("f"))
            if key in shown:            # duplicate rule key: show it once
                continue
            shown.add(key)
            card = self._cards.get(key)
            if card is None:
                card = FindingCard(key, self._expanded.get(key, i == 0), self._toggled)
                card.setParent(self.find_box)
                self._cards[key] = card
            card.set_finding(f)
            self.find_lay.addWidget(card)
            card.show()

    def render_na(self) -> None:
        dg = self._diag()
        lst = [str(k) for k in dg.get("na") if k is not None] if dg and isinstance(dg.get("na"), list) else []
        d = self._dev()
        hello = self._hello() or {}
        hs = hello.get("sensors") if isinstance(hello.get("sensors"), dict) else {}
        lv = self._live()
        flags = lv.get("flags") if isinstance(lv, dict) and isinstance(lv.get("flags"), dict) else {}
        plugged = flags.get("xmicPlugged") if lv else None
        sens_state = tuple((s, (hs.get(s) or {}).get("enabled") if isinstance(hs.get(s), dict) else None,
                            S.setting_raw(self.ctx, s + ".en")) for s in kb.MATRIX_SENSORS)
        sig = (tuple(lst), self._result_setup, sens_state, plugged, id(d), self._supported(), tuple(self.form.fields))
        if sig == self._na_sig:
            return
        self._na_sig = sig
        S.clear_layout(self.na_lay)
        self.card_na.setVisible(bool(lst))
        if not lst:
            return

        def enabled(sid: str):
            s = hs.get(sid) if hs else None
            if isinstance(s, dict):
                return s.get("enabled") is not False
            v = S.setting_raw(self.ctx, sid + ".en")
            return None if v is None else v != "0"

        hint_ctx = {"enabled": enabled, "plugged": plugged}
        auto = self._result_setup == "auto"
        for key in lst:
            hint = kb.not_assessable(key, hint_ctx)
            row = QtWidgets.QFrame()
            row.setObjectName("cardSoft")
            rl = QtWidgets.QHBoxLayout(row)
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(10)
            nm = label(kb.get(key)["name"], "h3")
            nm.setMinimumWidth(170)
            rl.addWidget(nm)
            text = hint["text"] if hint else "This rule needs more information."
            if auto and key in AUTO_SKIPPED:
                text = "Skipped in the Auto setup: it needs machine details. " + text
            rl.addWidget(label(text, None, wrap=True), 1)
            act = hint.get("action") if hint else None
            if act:
                field = NA_FIELD.get(key) if act.get("view") == "machine" else None
                tip = ("Opens the healthy baseline below" if key == "anomaly" and act.get("view") else
                       "Opens the field in the machine details above" if field in self.form.fields else
                       f"Opens the {act['view']} page" if act.get("view") else f"Sets {act.get('setting')}")
                b = button(str(act.get("label") or "Fix"), "sm", tip=tip,
                           on_click=lambda k=key, a=act: self._run_action(k, a))
                rl.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
            self.na_lay.addWidget(row)

    def _run_action(self, key: str, a: dict) -> None:
        if a.get("view"):
            if key == "anomaly":
                self._goto(self.card_baseline)
                return
            field = NA_FIELD.get(key)
            if a.get("view") == "machine" and field and field in self.form.fields:
                self._focus_setting(field)
                return
            self.ctx.navigate(str(a["view"]))
            return
        key_s, value = a.get("setting"), a.get("value")
        if not key_s:
            return
        S.device_action(self, lambda d: d.set(key_s, value),
                        f"Setting {key_s} changed. It takes effect on the next measurement.",
                        f"Could not change {key_s}", lambda _r: self._mark_na())

    def _mark_na(self) -> None:
        self._na_sig = None
        self.redraw.mark("na")

    def _toggle_matrix(self) -> None:
        vis = not self.matrix_box.isVisible()
        self.matrix_box.setVisible(vis)
        self.matrix_note.setVisible(vis)
        self.btn_matrix.setText("Hide" if vis else "Show")
        if vis:
            self.redraw.now("matrix")

    def _bands_theme(self) -> None:
        for b in self._bands:
            self.hist.removeItem(b)
        self._bands = []
        for lo, hi, tok in ((0, 40, "alarm"), (40, 60, "warn"), (60, 80, "watch")):
            r = pg.LinearRegionItem(values=(lo, hi), orientation="horizontal", movable=False,
                                    brush=pg.mkBrush(color(tok, 0.08)), pen=pg.mkPen(None))
            r.setZValue(-10)
            self.hist.addItem(r, ignoreBounds=True)
            self._bands.append(r)

    def _style_history(self) -> None:
        for c, s in ((self.c_health, 5), (self.c_anom, 4)):
            c.setSymbolBrush(pg.mkBrush(theme.series(s)))

    def render_history(self) -> None:
        self.card_hist.setVisible(self._dev() is not None)
        arr = list(self._hist)[-1800:]
        if arr:
            t, h, a = (np.array(c, dtype=float) for c in zip(*arr))
        else:
            t = h = a = np.zeros(0)
        ok = np.isfinite(t)
        for curve, ys in ((self.c_health, h), (self.c_anom, a)):
            if (ok & np.isfinite(ys)).any():
                curve.setData(t[ok], ys[ok], connect="finite")      # NaN breaks the line (stops, missing values)
            else:
                curve.setData([], [])                               # nothing yet (e.g. no baseline: no anomaly)
        vb = self.hist.plotItem.getViewBox()
        pts = ok & (np.isfinite(h) | np.isfinite(a))
        if pts.any():                           # at least the last minute, so a few points do not fill the width
            x1 = float(t[pts].max())
            x0 = min(float(t[pts].min()), x1 - 60.0)
            pad = (x1 - x0) * 0.02
            vb.setXRange(x0 - pad, x1 + pad, padding=0)
        else:                                   # no history yet: the last minute, not 1970
            now = time.time()
            vb.setXRange(now - 60.0, now, padding=0)
        vb.setYRange(0, 100, padding=0.02)
        n = int(np.isfinite(h).sum())
        self.hist_note.setText("One point per analysis. Shaded bands: health below 80 is fair, below 60 poor, below 40 "
                               "critical." if n > 1 else
                               "The history builds up while Automatic Diagnostic runs and the app is connected.")

    def render_matrix(self) -> None:
        if not self.matrix_box.isVisible() and self.matrix_grid.count():
            return
        S.clear_layout(self.matrix_grid)
        sens = kb.MATRIX_SENSORS
        self.matrix_grid.addWidget(label("Fault", "cardTitle"), 0, 0)
        for j, s in enumerate(sens):
            h = label(kb.SENSORS[s]["short"], "cardTitle")
            h.setToolTip(kb.SENSORS[s]["name"])
            h.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.matrix_grid.addWidget(h, 0, j + 1)
        ok, acc, mut = theme.hex_color("okInk"), theme.hex_color("accent"), theme.hex_color("muted")
        for i, row in enumerate(kb.MATRIX_ROWS, start=1):
            self.matrix_grid.addWidget(label(kb.get(row["fault"])["name"]), i, 0)
            for j, s in enumerate(sens):
                r = row.get(s, "")
                txt = (f"<span style='color:{ok}; font-weight:800'>●</span>" if r == "P" else
                       f"<span style='color:{acc}; font-weight:700'>○</span>" if r == "S" else
                       f"<span style='color:{mut}'>·</span>")
                c = label(txt)
                c.setTextFormat(Qt.TextFormat.RichText)
                c.setAlignment(Qt.AlignmentFlag.AlignCenter)
                c.setToolTip("primary" if r == "P" else "supporting" if r == "S" else "")
                self.matrix_grid.addWidget(c, i, j + 1)
        self.matrix_grid.setColumnStretch(0, 1)

    def render_alarms(self) -> None:
        d = self._dev()
        online = self._online()
        on = self._running()
        supported = self._supported()
        self.card_alarms.setVisible(d is not None)
        self.card_thr.setVisible(d is not None)
        if d is None:
            return
        self.card_thr.set_title(f"Thresholds · profile {self._active_profile() + 1}")
        lv = self._live() or {}
        flags = lv.get("flags") if isinstance(lv.get("flags"), dict) else {}
        level = max(0, min(3, int(lv["alarmLevel"]))) if is_num(lv.get("alarmLevel")) else 0
        latched = bool(flags.get("alarmLatched"))
        if not on:                                 # manual analysis: no alarms (LIVE says 0 too on 1.4.0)
            level, latched = 0, False
        self.al_badge.set(SEVERITY_LABEL[level], S.SEV_CSS[level])
        if not online:
            text = "device not connected"
        elif latched:
            text = "latched: acknowledge to clear it"
        elif level:
            text = "active"
        else:
            text = "no alarm"
        self.al_text.setText(text)
        self.btn_ack.setEnabled(online and on and (latched or level > 0))
        if supported and not on:
            note = "Alarms are raised only while Automatic Diagnostic runs; in manual analysis the LED and the buzzer " \
                   "stay quiet."
        elif self._old_fw():
            note = "This firmware checks the alarms after every capture."
        else:
            note = "Raised by findings and by the thresholds below; a latched alarm stays until it is acknowledged."
        self.al_note.setText(note)
        self.al_section.setVisible(self.al_section.count > 0)
        self.thr_left.setVisible(self.thr_left.count > 0)
        self.thr_right.setVisible(self.thr_right.count > 0)

    # ============================================================ baseline ===
    async def _refresh_baseline_status(self) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            return
        try:
            r = await dev.baseline("status")
            if isinstance(r, dict) and r.get("ok") is not False:
                if r.get("valid") is not None:
                    self.baseline["valid"] = bool(r["valid"])
                if is_num(r.get("count")):
                    self.baseline["count"] = int(r["count"])
                # after a reconnect while learning: resume the progress bar (count / target)
                if is_num(r.get("target")) and r["target"] > 0:
                    self.baseline["target"] = int(r["target"])
                if r.get("learning") is not None:
                    self.baseline["learning"] = bool(r["learning"])
                c = r.get("created") or r.get("createdUnix") or r.get("time")
                self.baseline["created"] = c if is_num(c) and c > 1e9 else None
        except Exception:  # noqa: BLE001 - status unknown
            pass
        self.render_baseline()

    def render_baseline(self) -> None:
        d = self._dev()
        self.card_baseline.setVisible(d is not None)
        if d is None:
            return
        lv = self._live() or {}
        on = self._online()
        bl = self.baseline
        flags = lv.get("flags") if isinstance(lv.get("flags"), dict) else {}
        valid = bl["valid"] if bl["valid"] is not None else (bool(flags.get("baseline")) if lv else None)
        items: list[tuple[str, object]] = [("Profile", str(self._active_profile() + 1))]
        if not on:
            status: object = DASH
        elif valid is None:
            status = "unknown"
        else:
            status = Badge("learned", "ok") if valid else Badge("not learned", "watch")
        items.append(("Status", status))
        if valid and bl["count"]:
            items.append(("Captures", str(bl["count"])))
        if bl["created"]:
            items.append(("Learned", time.strftime("%Y-%m-%d %H:%M", time.localtime(bl["created"]))))
        anom = float(lv["anomaly"]) if is_num(lv.get("anomaly")) else None
        thr = kit.to_float(self.form.current("m.anomw"))
        if anom is not None:
            text = f"{anom:.2f}" + (f"  (threshold {kit.num_text(thr)})" if thr else "")
            items.append(("Anomaly now", Badge(text, "warn") if thr and anom >= thr else text))
        self.bl_status.set_items(items)
        learning = bool(bl["learning"]) or self.modes.mode(lv) == "baseline"
        self.bl_learn.setEnabled(on and not learning)
        kit.set_enabled(self.bl_clear, on and not learning and valid is not False)
        self.bl_cancel.setVisible(learning)
        self.bl_n.setEnabled(on and not learning)
        self.bl_prog.setVisible(learning)
        self.bl_prog_text.setVisible(learning)
        if learning:
            n = bl["count"] or 0
            t = bl["target"] or self.bl_n.value() or 10
            self.bl_prog.setValue(int(min(100, n / t * 100)))
            self.bl_prog_text.setText(f"Learning: capture {n} of {t} - keep the machine running steadily.")

    def _learn_baseline(self) -> None:
        dev = self.ctx.connected_device
        n = max(3, min(50, int(self.bl_n.value() or 10)))
        self.bl_n.setValue(n)
        self.ctx.prefs.set("machine.baselineN", n)
        if dev is None:
            return
        flags = (dev.live or {}).get("flags") or {}
        if flags.get("baseline") and not self.ctx.confirm("A baseline already exists for this profile. Replace it?",
                                                          "Learn baseline", "Replace"):
            return
        self.baseline.update({"learning": True, "count": 0, "target": n})
        self.render_baseline()
        self.run(self._learn_async(dev, n))

    async def _learn_async(self, dev, n: int) -> None:
        try:
            r = await dev.baseline("learn", n)
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
        except Exception as e:  # noqa: BLE001
            self.baseline["learning"] = False
            self.render_baseline()
            self.toast("Baseline learning could not start: " + (str(e) or e.__class__.__name__), "error")

    def _clear_baseline(self) -> None:
        dev = self.ctx.connected_device
        if dev is None or not self.ctx.confirm(f"Delete the learned baseline of profile {self._active_profile() + 1}?",
                                               "Clear baseline", "Delete", danger=True):
            return
        self.run(self._clear_baseline_async(dev))

    async def _clear_baseline_async(self, dev) -> None:
        try:
            r = await dev.baseline("clear")
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
            self.baseline = {"valid": False, "count": None, "target": None, "learning": False, "created": None}
            self.toast("Baseline cleared", "ok")
        except Exception as e:  # noqa: BLE001
            self.toast("Clear failed: " + (str(e) or e.__class__.__name__), "error")
        self.render_baseline()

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
        self.baseline["learning"] = False
        self.render_baseline()

    def _on_baseline_event(self, e: dict) -> None:
        bl = self.baseline
        if is_num(e.get("count")):
            bl["count"] = int(e["count"])
        if is_num(e.get("target")):
            bl["target"] = int(e["target"])
        bl["learning"] = not e.get("done") and not e.get("cancelled")
        if e.get("done"):
            bl["valid"] = (e.get("valid") is not False) if e.get("valid") is not None else (e.get("ok") is not False)
            self.toast(f"Baseline learned from {bl['count'] or bl['target']} captures" if bl["valid"]
                       else "Baseline learning failed", "ok" if bl["valid"] else "error")
            self.run(self._refresh_baseline_status())
        self.render_baseline()


VIEW = AutoDiagView
