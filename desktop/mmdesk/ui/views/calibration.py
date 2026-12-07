# SPDX-License-Identifier: MIT
"""Calibration page (order 70): guided calibration wizards and the stored calibration values.

The firmware owns the wizard logic (App: CalState); this page

1. lists the wizards (``cal list``, with a built-in fallback list),
2. starts one (``cal start <type>``),
3. mirrors the state the device reports in ``cal`` events and replies (``step`` 0-based, ``steps``, ``prompt``,
   ``busy``, ``needsValue`` with ``valueLabel`` / ``valueMin`` / ``valueMax`` / ``valueDefault`` / ``valueStep``,
   ``done`` / ``ok`` (``passed`` in replies) / ``result``) and
4. answers with ``cal confirm [value]`` or ``cal cancel``.

A wizard started on the device itself shows up here too (``cal status`` when the page is shown, or when the
device reports the calibrate mode).  While a wizard runs, the matching live reading (tilt, dB(A), battery
voltage, g RMS) is shown next to the prompt so the user can sanity-check it.

The calibration settings (flag ``cal`` / ``cal.*`` keys) are listed with their defaults; *Edit values* opens the
staged settings editor for them.  The explanations follow docs/calibration.md.
"""
from __future__ import annotations

import time

from ...device import DeviceError
from ...qt import Qt, QtCore, QtGui, QtWidgets
from ...units import DASH, is_num
from .. import theme
from ..base import View
from ..theme import THEME, color
from ..widgets import Badge, Card, ViewHeader, button, divider, label
from . import _kit_b as kit

# CalType order of the firmware (App.h) - used when an event carries a number.
CAL_KEYS = ["adxl_flat", "adxl_6pt", "imu_flat", "xmic_spl", "pdm_spl", "battery", "adxl_ref"]

# Text for each wizard (docs/calibration.md); ``live`` picks the reading shown while it runs.
WIZARDS = {
    "adxl_flat": {
        "name": "Accelerometer offset (flat)", "live": "tilt", "time": "~10 s",
        "needs": "a level, vibration-free table",
        "text": "Put the device on a level table, nut down, and keep it still. Removes the zero-g offset of the "
                "ADXL345 so tilt angles and the gravity level are right. Vibration amplitudes are AC and hardly "
                "affected.",
    },
    "adxl_6pt": {
        "name": "Accelerometer 6-point", "live": "tilt", "time": "~2 min",
        "needs": "a square block to rest the device against",
        "text": "Hold the device still with each axis pointing straight up, then straight down (six positions, any "
                "order). Determines offset and gain of every axis - the most accurate accelerometer calibration.",
    },
    "adxl_ref": {
        "name": "Accelerometer reference", "live": "acc", "time": "~30 s",
        "needs": "a reference vibration (calibrated shaker or reference accelerometer)",
        "text": "Mount the sensor on a vibration source of known level and enter that level in g RMS (not peak, "
                "not m/s²). Trims the gain of the measuring axis. Run the 6-point wizard first.",
    },
    "imu_flat": {
        "name": "Onboard IMU offset", "live": "tilt", "time": "~10 s",
        "needs": "a level table",
        "text": "Lay the device flat and still. Removes the offset of the Nano's onboard accelerometer, which is "
                "used for tilt and as a secondary vibration channel.",
    },
    "xmic_spl": {
        "name": "External microphone level", "live": "xmic", "time": "~30 s",
        "needs": "a sound level meter or a 94 dB / 1 kHz calibrator",
        "text": "Hold the external mic module's capsule right next to the sound level meter's microphone (or into "
                "the calibrator opening) and enter the reference reading in dB. Sets the dBFS → dB SPL offset for the "
                "current gain setting.",
    },
    "pdm_spl": {
        "name": "Onboard microphone level", "live": "pdm", "time": "~30 s",
        "needs": "a sound level meter or a calibrator",
        "text": "Hold the device so the onboard microphone (the small hole on the Nano) is next to the reference "
                "meter and enter its reading in dB. Valid only at the PDM gain it was measured with.",
    },
    "battery": {
        "name": "Battery voltage", "live": "batt", "time": "~20 s",
        "needs": "a multimeter",
        "text": "Measure the battery voltage at the power switch / TP4056 OUT+ with a multimeter and enter it. "
                "Corrects the divider ratio behind the battery percentage and the low-battery cut-off.",
    },
}

INTRO = ("Each wizard walks through its steps on the device; follow the prompt here or on the screen of the device. "
         "Results are stored in flash with the settings. Keep the machine you measure on switched off while "
         "calibrating.")
HOW = ("Recommended order for a new device: 6-point (or flat), then IMU flat, then the microphones, then the battery; "
       "the accelerometer reference is optional. A running wizard pauses recording. If a step cannot be used the "
       "wizard stays on it and says why - fix the cause and confirm again. Success stores the values at once; a "
       "failure or a cancel stores nothing. Changing a sensor setting while a step measures restarts that step.")
VALUES_INTRO = ("Written by the wizards and stored per device (accelerometer reading = (raw - offset) × gain). "
                "Copying them to another unit gives wrong readings. Defaults with \"keep calibration\" leave them alone.")


def _num(*vals) -> float | None:
    for v in vals:
        f = kit.to_float(v) if not isinstance(v, bool) else None
        if f is not None:
            return f
    return None


def parse_list(res) -> list[dict] | None:
    """``cal list`` reply: ``{types|list|cals|items|wizards: [...]}`` with strings or ``{key|type|id, name|label}``."""
    if not isinstance(res, dict):
        return None
    arr = next((res.get(k) for k in ("types", "list", "cals", "items", "wizards") if isinstance(res.get(k), list)), None)
    if not arr:
        return None
    out = []
    for x in arr:
        if isinstance(x, dict):
            key = next((x.get(k) for k in ("key", "type", "id", "name") if x.get(k) is not None), None)
            name = x.get("name") or x.get("label") or x.get("title")
        else:
            key, name = x, None
        if key is None:
            continue
        if isinstance(key, (int, float)) and not isinstance(key, bool):
            k = CAL_KEYS[int(key)] if 0 <= int(key) < len(CAL_KEYS) else str(key)
        else:
            k = str(key)
        out.append({"key": k, "name": str(name) if name else None})
    return out or None


def norm_state(e, prev_type: str | None = None) -> dict | None:
    """A CalState (event or reply) -> a normalised dict (field names follow App.h); None when it carries none."""
    if not isinstance(e, dict):
        return None
    if e.get("type") is None and e.get("step") is None and e.get("prompt") is None and e.get("done") is None:
        return None
    t = e.get("type")
    if isinstance(t, (int, float)) and not isinstance(t, bool):
        t = CAL_KEYS[int(t)] if 0 <= int(t) < len(CAL_KEYS) else str(t)
    elif t is not None:
        t = str(t)
    else:
        t = prev_type
    lab = e.get("valueLabel") if e.get("valueLabel") is not None else e.get("label")
    return {
        "type": t,
        "step": int(_num(e.get("step")) or 0),
        "steps": max(1, int(_num(e.get("steps")) or 1)),
        "prompt": str(e["prompt"]) if e.get("prompt") is not None else "",
        "needsValue": bool(e.get("needsValue")),
        "valueLabel": str(lab) if lab is not None else "Value",
        "vmin": _num(e.get("valueMin"), e.get("min")),
        "vmax": _num(e.get("valueMax"), e.get("max")),
        "vdef": _num(e.get("valueDefault"), e.get("def"), e.get("default")),
        "vstep": _num(e.get("valueStep"), e.get("stepValue"), e.get("inc")),
        "busy": bool(e.get("busy")),
        "done": bool(e.get("done")),
        # outcome: ``passed`` in replies (``ok`` is the command status there), ``ok`` in events
        "ok": bool(e["passed"]) if e.get("passed") is not None else bool(e.get("ok")),
        "result": str(e["result"]) if e.get("result") is not None else "",
        "active": bool(e["active"]) if e.get("active") is not None else not e.get("done"),
    }


def rejected(res) -> bool:
    """``accepted`` = the command was taken (Device.cal); a finished-but-failed wizard is not a rejection."""
    if not isinstance(res, dict):
        return False
    if res.get("accepted") is not None:
        return res["accepted"] is False
    return res.get("ok") is False and bool(res.get("err"))


def _clear_layout(lay: QtWidgets.QLayout) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()


class StepBar(QtWidgets.QWidget):
    """One segment per wizard step: done = ok colour, current = accent, to come = grey."""

    def __init__(self) -> None:
        super().__init__()
        self.steps, self.step, self.done = 1, 0, False
        self.setFixedHeight(6)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    def set(self, steps: int, step: int, done: bool) -> None:
        self.steps, self.step, self.done = max(1, int(steps)), max(0, int(step)), bool(done)
        self.setToolTip("finished" if done else f"step {min(self.step + 1, self.steps)} of {self.steps}")
        self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        n, gap = self.steps, 6.0
        w = (self.width() - gap * (n - 1)) / n
        for i in range(n):
            tok = "ok" if (self.done or i < self.step) else "accent" if i == self.step else "panel3"
            p.setBrush(color(tok))
            p.drawRoundedRect(QtCore.QRectF(i * (w + gap), 0, w, self.height()), 3, 3)
        p.end()


class ValueEdit(QtWidgets.QLineEdit):
    """Reference value entry; Up / Down step it like the device's knob (``valueStep``, clamped to the limits)."""

    def __init__(self) -> None:
        super().__init__()
        self.step = 1.0
        self.vmin: float | None = None
        self.vmax: float | None = None

    def keyPressEvent(self, e: QtGui.QKeyEvent) -> None:
        k = e.key()
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            v = kit.to_float(self.text())
            if v is None:
                v = self.vmin if self.vmin is not None else 0.0
            v += self.step if k == Qt.Key.Key_Up else -self.step
            if self.vmin is not None:
                v = max(self.vmin, v)
            if self.vmax is not None:
                v = min(self.vmax, v)
            dec = 0 if float(self.step).is_integer() else max(1, len(kit.num_text(self.step).split(".")[-1]))
            self.setText(kit.trim_zeros(f"{v:.{dec}f}"))
            self.textEdited.emit(self.text())
            return
        super().keyPressEvent(e)


class CalibrationView(View):
    view_id, title, subtitle, icon, order = (
        "calibration", "Calibration", "Guided wizards and the stored calibration values", "calibration", 70)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.wizards: list[dict] | None = None     # from ``cal list`` (merged with WIZARDS)
        self.list_source = "builtin"
        self.cal: dict | None = None                # last CalState from the device (normalised)
        self.edit_form: kit.SettingsForm | None = None
        self.editing = False
        self.last_live: dict | None = None
        self.modes = kit.ModeTracker()      # calibrate mode: newest of the mode event and LIVE
        self._draft: tuple | None = None           # (type, step, text) typed into the value box
        self._value_key: tuple | None = None
        self._cancelled_at = -1e9
        self._status_at = -1e9
        self._tiles: dict[str, Card] = {}
        self._tile_sig: tuple | None = None
        self._build()
        st = self.store
        st.deviceChanged.connect(self._on_device)
        st.connected.connect(self._on_connected)
        st.disconnected.connect(self._on_disconnected)
        st.reconnecting.connect(lambda *_: self._render_all())     # the link is gone for now: disable actions
        st.schema.connect(self._on_schema)
        st.settings.connect(self._on_settings)
        st.deviceEvent.connect(self._on_event)
        st.live.connect(self._on_live)
        self._render_all()

    # ---------------------------------------------------------------- helpers --
    def _dev(self):
        return self.store.device

    def _online(self) -> bool:
        return self.ctx.connected_device is not None

    def _wizard_info(self, key: str | None) -> dict:
        w = WIZARDS.get(key or "", {})
        from_list = next((x for x in (self.wizards or []) if x["key"] == key), None)
        return {"key": key, "name": (from_list or {}).get("name") or w.get("name") or (key or "Calibration"),
                "text": w.get("text", ""), "needs": w.get("needs", ""), "time": w.get("time", ""),
                "live": w.get("live")}

    def _is_running(self, raw: dict, st: dict | None) -> bool:
        """An idle firmware may report a zeroed CalState: only a prompt, an explicit ``active`` or the calibrate
        mode count."""
        if not st or st["done"]:
            return False
        d = self._dev()
        lv = (d.live if d is not None else None) or self.last_live or {}
        return raw.get("active") is True or bool(st["prompt"]) or st["busy"] or self.modes.mode(lv) == "calibrate"

    # ------------------------------------------------------------------ build --
    def _build(self) -> None:
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 4, 16)
        lay.setSpacing(12)
        lay.addWidget(ViewHeader(self.title, self.subtitle))
        lay.addWidget(self._build_runner())
        lay.addWidget(self._build_wizards())
        lay.addWidget(self._build_values())
        lay.addStretch(1)

    def _build_runner(self) -> QtWidgets.QWidget:
        card = self.run_card = Card("Calibration")
        self.run_step = label("", "muted")
        card.add_header_widget(self.run_step)
        self.step_bar = StepBar()
        card.add(self.step_bar)
        # finished
        self.result_box = Card("", soft=True, margins=12, spacing=6)
        rrow = QtWidgets.QHBoxLayout()
        rrow.setSpacing(10)
        self.result_badge = Badge("", "ok")
        self.result_text = label("", None, wrap=True)
        rrow.addWidget(self.result_badge, 0, Qt.AlignmentFlag.AlignTop)
        rrow.addWidget(self.result_text, 1)
        self.result_box.add(rrow)
        card.add(self.result_box)
        self.done_row = QtWidgets.QWidget()
        dl = QtWidgets.QHBoxLayout(self.done_row)
        dl.setContentsMargins(0, 0, 0, 0)
        self.btn_close = button("Close", "primary", on_click=lambda: self._set_state(None))
        self.btn_again = button("Run again", None, on_click=self._run_again)
        dl.addWidget(self.btn_close)
        dl.addWidget(self.btn_again)
        dl.addStretch(1)
        card.add(self.done_row)
        # running
        self.prompt = label("", "h2", wrap=True)
        self.prompt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.add(self.prompt)
        self.live_box = Card("", soft=True, margins=10, spacing=0)
        ll = QtWidgets.QHBoxLayout()
        ll.setSpacing(10)
        self.live_name = label("", "muted")
        self.live_value = label("", "h3")
        ll.addWidget(self.live_name)
        ll.addWidget(self.live_value)
        self.live_box.add(ll)
        lrow = QtWidgets.QHBoxLayout()
        lrow.addWidget(self.live_box)
        lrow.addStretch(1)
        self.live_wrap = QtWidgets.QWidget()
        self.live_wrap.setLayout(lrow)
        lrow.setContentsMargins(0, 0, 0, 0)
        card.add(self.live_wrap)
        self.value_row = QtWidgets.QWidget()
        vl = QtWidgets.QHBoxLayout(self.value_row)
        vl.setContentsMargins(0, 4, 0, 4)
        vl.setSpacing(10)
        self.value_label = label("Value", "h3")
        self.value_input = ValueEdit()
        self.value_input.setFixedWidth(140)
        self.value_input.setFont(theme.font(12))
        self.value_input.textEdited.connect(self._on_value_typed)
        self.value_input.returnPressed.connect(self._confirm)
        self.value_range = label("", "muted")
        vl.addWidget(self.value_label)
        vl.addWidget(self.value_input)
        vl.addWidget(self.value_range)
        vl.addStretch(1)
        card.add(self.value_row)
        self.act_row = QtWidgets.QWidget()
        al = QtWidgets.QHBoxLayout(self.act_row)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        self.btn_confirm = button("Confirm", "primary", tip="The device's click: measure this step or accept the value",
                                  on_click=self._confirm)
        self.btn_cancel = button("Cancel", "ghost", tip="Cancel the wizard; nothing is stored", on_click=self._cancel_wizard)
        self.busy_box = QtWidgets.QWidget()
        bl = QtWidgets.QHBoxLayout(self.busy_box)
        bl.setContentsMargins(6, 0, 0, 0)
        bl.setSpacing(8)
        bl.addWidget(kit.Spinner(16))
        bl.addWidget(label("Measuring - keep the device still", "muted"))
        for w in (self.btn_confirm, self.btn_cancel, self.busy_box):
            al.addWidget(w)
        al.addStretch(1)
        card.add(self.act_row)
        card.hide()
        return card

    def _build_wizards(self) -> QtWidgets.QWidget:
        card = Card("Calibration wizards")
        card.add(label(INTRO, "muted", wrap=True))
        card.add(label(HOW, "small", wrap=True))
        self.wiz_grid = kit.ResponsiveGrid(min_width=250, max_cols=4)
        card.add(self.wiz_grid)
        self.wiz_note = label("", "muted", wrap=True)
        card.add(self.wiz_note)
        return card

    def _build_values(self) -> QtWidgets.QWidget:
        card = Card("Calibration values")
        card.add(label(VALUES_INTRO, "muted", wrap=True))
        self.val_table = kit.GridTable([("Value", "l"), ("Key", "l"), ("Current", "r"), ("Default", "r"),
                                        ("Status", "l")], stretch=4)
        card.add(self.val_table)
        self.val_empty = label("", "muted")
        card.add(self.val_empty)
        trow = QtWidgets.QHBoxLayout()
        self.edit_toggle = button("Edit values (advanced)", None, on_click=self._toggle_edit)
        trow.addWidget(self.edit_toggle)
        trow.addStretch(1)
        card.add(trow)
        self.edit_box = QtWidgets.QWidget()
        el = QtWidgets.QVBoxLayout(self.edit_box)
        el.setContentsMargins(0, 6, 0, 0)
        el.setSpacing(6)
        el.addWidget(label("Only change these by hand if you know the correct values (e.g. restoring them after a "
                           "firmware update).", "muted", wrap=True))
        self.edit_fields = QtWidgets.QWidget()
        self.edit_lay = QtWidgets.QVBoxLayout(self.edit_fields)
        self.edit_lay.setContentsMargins(0, 0, 0, 0)
        self.edit_lay.setSpacing(0)
        el.addWidget(self.edit_fields)
        erow = QtWidgets.QHBoxLayout()
        erow.setSpacing(8)
        self.btn_e_apply = button("Apply", "primary", on_click=self._apply_edit)
        self.btn_e_revert = button("Revert", None, on_click=lambda: self.edit_form.revert() if self.edit_form else None)
        self.btn_e_defaults = button("Reset all to defaults", "danger",
                                     tip="Stage the default of every calibration value (Apply to write)",
                                     on_click=self._stage_defaults)
        for b in (self.btn_e_apply, self.btn_e_revert, self.btn_e_defaults):
            erow.addWidget(b)
        erow.addStretch(1)
        el.addLayout(erow)
        self.edit_box.hide()
        card.add(self.edit_box)
        return card

    # -------------------------------------------------------------- lifecycle --
    def on_show(self) -> None:
        self._render_all()
        dev = self.ctx.connected_device
        if dev is not None:
            if not self.wizards:
                self.run(self._load_list())
            if self.cal or self.modes.mode(dev.live) == "calibrate":
                self.run(self._load_status())

    def _on_device(self, _dev) -> None:
        self.modes.reset()
        self.wizards = None
        self.list_source = "builtin"
        self.cal = None
        self._value_key = None
        if self.editing:
            self.editing = False
            self.edit_box.hide()
            self.edit_toggle.setText("Edit values (advanced)")
        self._render_all()

    def _on_connected(self, _info) -> None:
        self._render_all()
        if self.is_shown:
            self.run(self._load_list())
            self.run(self._load_status())

    def _on_disconnected(self, _reason) -> None:
        if self.cal and not self.cal["done"]:
            self.cal = None
        self._render_all()

    def _on_schema(self, _schema) -> None:
        self._render_values()
        if self.editing:
            self._build_editor()

    def _on_settings(self, det) -> None:
        if self.edit_form is not None:
            changed = det.get("changed") if isinstance(det, dict) else None
            self.edit_form.device_changed(changed if isinstance(changed, list) else None)
        self._render_values()

    def _on_live(self, lv: dict) -> None:
        if not isinstance(lv, dict):
            return
        self.last_live = lv
        if self.is_shown and self.cal and not self.cal["done"]:
            self._render_live_reading()
        # a calibration started on the device while this page is open
        if self.is_shown and self.modes.mode(lv) == "calibrate" and not self.cal:
            self.run(self._load_status())

    def _render_all(self) -> None:
        self._render_wizards()
        self._render_runner()
        self._render_values()

    # ---------------------------------------------------------------- wizards --
    def _make_tile(self, key: str) -> Card:
        w = self._wizard_info(key)
        tile = Card("", soft=True, margins=14, spacing=8)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label(w["name"], "h3", wrap=True), 1)
        badge = Badge("running", "accent")
        badge.hide()
        head.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        tile.add(head)
        if w["text"]:
            tile.add(label(w["text"], None, wrap=True))
        if w["needs"]:
            tile.add(label("You need: " + w["needs"] + (" · " + w["time"] if w["time"] else ""), "small", wrap=True))
        tile.body.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(label(key, "small"))
        row.addStretch(1)
        btn = button("Start", "primary", tip=f"cal start {key}", on_click=lambda k=key: self._on_tile(k))
        row.addWidget(btn)
        tile.add(row)
        tile.setProperty("calKey", key)
        tile._mm_badge = badge          # type: ignore[attr-defined]
        tile._mm_btn = btn              # type: ignore[attr-defined]
        return tile

    def _render_wizards(self) -> None:
        keys = [w["key"] for w in self.wizards] if self.wizards else list(CAL_KEYS)
        sig = tuple((k, self._wizard_info(k)["name"]) for k in keys)
        if sig != self._tile_sig:
            self._tile_sig = sig
            self._tiles = {k: self._make_tile(k) for k in keys}
            self.wiz_grid.set_widgets(list(self._tiles.values()))
        on = self._online()
        c = self.cal
        running = bool(c and c["active"] and not c["done"])
        for key, tile in self._tiles.items():
            active = running and c["type"] == key
            btn: QtWidgets.QPushButton = tile._mm_btn       # type: ignore[attr-defined]
            btn.setText("Running…" if active else "Start")
            theme.set_variant(btn, "ghost" if active else "primary")
            btn.setEnabled(on and (not running or active))
            btn.setToolTip("Show the running wizard" if active else f"cal start {key}")
            tile._mm_badge.setVisible(active)               # type: ignore[attr-defined]
        self.wiz_note.setText("Connect the device to run a calibration." if not on else
                              'Wizard list: built-in (the device did not answer "cal list").'
                              if self.list_source == "builtin" else "")
        self.wiz_note.setVisible(bool(self.wiz_note.text()))

    def _on_tile(self, key: str) -> None:
        c = self.cal
        if c and c["active"] and not c["done"] and c["type"] == key:
            kit.scroll_into_view(self.run_card)
            return
        self._start_wizard(key)

    async def _load_list(self) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            return
        try:
            lst = parse_list(await dev.cal("list"))
            if lst:
                self.wizards, self.list_source = lst, "device"
        except Exception:  # noqa: BLE001 - keep the built-in list
            pass
        self._render_wizards()

    async def _load_status(self) -> None:
        dev = self.ctx.connected_device
        now = time.monotonic()
        if dev is None or now - self._status_at < 4.0:
            return
        self._status_at = now
        try:
            res = await dev.cal("status")
            st = norm_state(res, self.cal["type"] if self.cal else None)
            if self._is_running(res if isinstance(res, dict) else {}, st) or (st and st["done"] and self.cal
                                                                               and not self.cal["done"]):
                self._set_state(st)
        except Exception:  # noqa: BLE001 - no wizard running
            pass

    def _start_wizard(self, key: str) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            self.toast("Connect a device first.", "warn")
            return
        self._set_state({"type": key, "step": 0, "steps": 1, "prompt": "Starting…", "needsValue": False,
                         "valueLabel": "Value", "vmin": None, "vmax": None, "vdef": None, "vstep": None, "busy": True,
                         "done": False, "ok": False, "result": "", "active": True})
        kit.scroll_into_view(self.run_card)
        self.run(self._start_async(dev, key))

    async def _start_async(self, dev, key: str) -> None:
        try:
            res = await dev.cal("start", key)
            if rejected(res):
                raise DeviceError(res.get("err") or "rejected")
            st = norm_state(res, key)
            if st and st["prompt"]:
                self._set_state(st)
        except Exception as e:  # noqa: BLE001
            self._set_state(None)
            self.toast("Could not start the calibration: " + (str(e) or e.__class__.__name__), "error")

    def _run_again(self) -> None:
        if self.cal and self.cal.get("type"):
            self._start_wizard(self.cal["type"])

    # ---------------------------------------------------------- active wizard --
    def _live_reading(self, kind: str | None) -> tuple[str, str] | None:
        d = self._dev()
        lv = (d.live if d is not None else None) or self.last_live
        if not lv:
            return None

        def f(v, dec: int) -> str:
            return f"{float(v):.{dec}f}" if is_num(v) else DASH

        if kind == "tilt":
            return "Tilt", f"pitch {f(lv.get('tiltPitch'), 1)}°  roll {f(lv.get('tiltRoll'), 1)}°"
        if kind == "acc":
            return "Measured now", f"{f(lv.get('accRms'), 3)} g RMS"
        if kind == "xmic":
            return "External mic now", f"{f(lv.get('xmicDbA'), 1)} dB(A)"
        if kind == "pdm":
            return "Onboard mic now", f"{f(lv.get('pdmDbA'), 1)} dB(A)"
        if kind == "batt":
            return "Battery reads", f"{f(lv.get('battV'), 3)} V"
        return None

    def _render_runner(self) -> None:
        c = self.cal
        if not c:
            self.run_card.hide()
            self._value_key = None
            return
        self.run_card.show()
        w = self._wizard_info(c["type"])
        self.run_card.set_title(w["name"])
        step_no = min(c["step"] + 1, c["steps"])
        self.run_step.setText("finished" if c["done"] else f"step {step_no} of {c['steps']}")
        self.step_bar.set(c["steps"], c["step"], c["done"])
        on = self._online()
        done = c["done"]
        for wd in (self.result_box, self.done_row):
            wd.setVisible(done)
        for wd in (self.prompt, self.act_row):
            wd.setVisible(not done)
        if done:
            self.live_wrap.hide()
            self.value_row.hide()
            ok = c["ok"]
            self.result_badge.set("Calibration saved" if ok else "Calibration not applied", "ok" if ok else "alarm")
            self.result_text.setText(c["result"] or ("The new values are active." if ok else "Nothing was changed."))
            self.btn_again.setEnabled(on)
            self._value_key = None
            return
        self.prompt.setText(c["prompt"] or "Follow the instructions on the device.")
        self._render_live_reading()
        self.value_row.setVisible(c["needsValue"])
        focus = False
        if c["needsValue"]:
            self.value_label.setText(c["valueLabel"])
            self.value_input.setAccessibleName(c["valueLabel"])
            self.value_input.step = c["vstep"] or 1.0
            self.value_input.vmin, self.value_input.vmax = c["vmin"], c["vmax"]
            if c["vmin"] is not None and c["vmax"] is not None:
                self.value_range.setText(f"{kit.num_text(c['vmin'])} … {kit.num_text(c['vmax'])}"
                                         + ("   (↑ / ↓ steps " + kit.num_text(c["vstep"]) + ")" if c["vstep"] else ""))
            else:
                self.value_range.setText("")
            key = (c["type"], c["step"])
            if self._value_key != key:          # a new step: the draft of this step, else the default
                self._value_key = key
                keep = self._draft[2] if self._draft and self._draft[:2] == key else None
                self.value_input.setText(keep if keep is not None else
                                         kit.num_text(c["vdef"]) if c["vdef"] is not None else "")
                focus = True
        else:
            self._value_key = None
        self.value_input.setEnabled(not c["busy"])
        self.btn_confirm.setText("Measuring…" if c["busy"] else
                                 "Confirm && finish" if c["step"] + 1 >= c["steps"] else "Confirm")   # && = a literal ampersand
        self.btn_confirm.setEnabled(not c["busy"] and on)
        self.btn_cancel.setEnabled(on)
        self.busy_box.setVisible(c["busy"])
        if focus and c["needsValue"] and not c["busy"] and self.is_shown:
            QtCore.QTimer.singleShot(0, self._focus_value)

    def _render_live_reading(self) -> None:
        """The reading that matches the running wizard (it appears as soon as a LIVE frame is there)."""
        c = self.cal
        reading = self._live_reading(self._wizard_info(c["type"])["live"]) if c and not c["done"] else None
        self.live_wrap.setVisible(reading is not None)
        if reading:
            self.live_name.setText(reading[0])
            self.live_value.setText(reading[1])

    def _focus_value(self) -> None:
        if self.value_row.isVisible() and self.value_input.isEnabled():
            self.value_input.setFocus()
            self.value_input.selectAll()

    def _on_value_typed(self, text: str) -> None:
        if self.cal:
            self._draft = (self.cal["type"], self.cal["step"], text)

    def _confirm(self) -> None:
        dev = self.ctx.connected_device
        c = self.cal
        if dev is None or not c or c["busy"] or c["done"]:
            return
        value = None
        if c["needsValue"]:
            txt = self.value_input.text().strip()
            value = kit.to_float(txt)
            if txt == "" or value is None:
                self.toast("Enter the reference value first", "warn")
                return
            lo, hi = c["vmin"], c["vmax"]
            if (lo is not None and value < lo) or (hi is not None and value > hi):
                if lo is not None and hi is not None:
                    msg = f"Value must be between {kit.num_text(lo)} and {kit.num_text(hi)}"
                else:
                    msg = f"Value must be at least {kit.num_text(lo)}" if lo is not None else \
                        f"Value must be at most {kit.num_text(hi)}"
                self.toast(msg, "warn")
                return
        c["busy"] = True
        self._render_runner()
        self.run(self._confirm_async(dev, value))

    async def _confirm_async(self, dev, value: float | None) -> None:
        try:
            res = await (dev.cal("confirm", kit.num_text(value)) if value is not None else dev.cal("confirm"))
            if rejected(res):
                raise DeviceError(res.get("err") or "rejected")
            st = norm_state(res, self.cal["type"] if self.cal else None)
            if st and (st["prompt"] or st["done"]):
                self._set_state(st)
        except Exception as e:  # noqa: BLE001
            if self.cal:
                self.cal["busy"] = False
                self._render_runner()
            self.toast("Confirm failed: " + (str(e) or e.__class__.__name__), "error")

    def _cancel_wizard(self) -> None:
        self._cancelled_at = time.monotonic()
        dev = self.ctx.connected_device
        if dev is None:
            self._set_state(None)
            return
        self.run(self._cancel_async(dev))

    async def _cancel_async(self, dev) -> None:
        try:
            await dev.cal("cancel")
        except Exception:  # noqa: BLE001 - a state event or the close tells
            pass
        self.toast("Calibration cancelled", "info")
        self._set_state(None)

    def _set_state(self, st: dict | None) -> None:
        # the device confirms a cancel with a final "not ok" state: already handled
        if st and st["done"] and not st["ok"] and time.monotonic() - self._cancelled_at < 3.0:
            st = None
        was_done = bool(self.cal and self.cal["done"])
        self.cal = st
        if st and st["done"] and not was_done:
            self.toast("Calibration finished" if st["ok"] else "Calibration failed: " + (st["result"] or "see details"),
                       "ok" if st["ok"] else "error")
            if st["ok"]:
                self.run(self._refresh_values())
        self._render_runner()
        self._render_wizards()

    def _on_event(self, e) -> None:
        self.modes.on_event(e)
        if not isinstance(e, dict) or e.get("ev") != "cal":
            return
        st = norm_state(e, self.cal["type"] if self.cal else None)
        if not st:
            return
        # a "cancelled" state (not active, not done) closes the runner
        if not st["done"] and e.get("active") is False:
            self._set_state(None)
            return
        if not st["done"] and not self._is_running(e, st) and not self.cal:
            return
        self._set_state(st)

    # ----------------------------------------------------------------- values --
    def _cal_descriptors(self) -> list[dict]:
        d = self._dev()
        schema = (d.schema if d is not None else None) or []
        return [x for x in schema if x.get("key") and (str(x["key"]).startswith("cal.") or kit.has(x, "cal")
                                                       or str(x.get("group") or "").lower().startswith("calibration"))]

    def _render_values(self) -> None:
        d = self._dev()
        lst = self._cal_descriptors()
        on = self._online()
        rows = []
        for desc in lst:
            raw = kit.device_raw(d, desc["key"])
            dflt = kit.default_raw(desc)
            changed = dflt is not None and raw is not None and not kit.same_raw(desc, raw, dflt)
            rows.append([desc.get("label") or desc["key"], (desc["key"], "small"), kit.format_raw(desc, raw),
                         (kit.format_raw(desc, dflt) if dflt is not None else DASH, "muted"),
                         Badge("calibrated", "ok") if changed else label("default", "muted")])
        self.val_table.set_rows(rows)
        self.val_table.setVisible(bool(rows))
        self.val_empty.setText("Not connected." if not on else
                               "The device reports no calibration settings." if not lst else "")
        self.val_empty.setVisible(bool(self.val_empty.text()))
        self.edit_toggle.setEnabled(on and bool(lst))
        if self.editing and self.edit_form is not None:
            self.edit_form.render_all()
            self._update_edit_toolbar()

    def _toggle_edit(self) -> None:
        self.editing = not self.editing
        self.edit_toggle.setText("Close editor" if self.editing else "Edit values (advanced)")
        self.edit_box.setVisible(self.editing)
        if not self.editing:
            if self.edit_form is not None:
                self.edit_form.revert()
            return
        self._build_editor()

    def _build_editor(self) -> None:
        _clear_layout(self.edit_lay)
        if self.edit_form is not None:
            try:
                self.edit_form.changed.disconnect(self._update_edit_toolbar)
            except (RuntimeError, TypeError):
                pass
        self.edit_form = kit.SettingsForm(self._dev)
        self.edit_form.changed.connect(self._update_edit_toolbar)
        for i, desc in enumerate(self._cal_descriptors()):
            if i:
                self.edit_lay.addWidget(divider())
            self.edit_lay.addWidget(self.edit_form.field(desc))
        self.edit_form.render_all()
        self._update_edit_toolbar()

    def _update_edit_toolbar(self, *_a) -> None:
        f = self.edit_form
        if f is None:
            return
        n = len(f.pending)
        self.btn_e_apply.setText(f"Apply ({n})" if n else "Apply")
        self.btn_e_apply.setEnabled(bool(n) and not f.busy and self._online() and not f.invalid_keys())
        self.btn_e_revert.setEnabled(bool(n) and not f.busy)
        kit.set_enabled(self.btn_e_defaults, not f.busy and self._online())

    def _stage_defaults(self) -> None:
        if self.edit_form is None:
            return
        for desc in self._cal_descriptors():
            dflt = kit.default_raw(desc)
            if dflt is not None and desc["key"] in self.edit_form.fields:
                self.edit_form.stage(desc["key"], dflt)

    def _apply_edit(self) -> None:
        f = self.edit_form
        if f is None or not f.pending or f.busy:
            return
        if not self.ctx.confirm(f"Write {len(f.pending)} calibration value(s) to the device?", "Calibration values",
                                "Write values", danger=True):
            return
        self.run(self._apply_edit_async(f))

    async def _apply_edit_async(self, f: kit.SettingsForm) -> None:
        res = await f.apply()
        if res["failed"]:
            self.toast(f"{len(res['failed'])} value(s) rejected: " +
                       ", ".join(f"{x['key']} ({x['err']})" for x in res["failed"]), "error")
        elif res["ok"]:
            self.toast(f"{len(res['ok'])} calibration value(s) written", "ok")
        self._render_values()

    async def _refresh_values(self) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            return
        try:
            await dev.refresh_settings()
        except Exception:  # noqa: BLE001 - the settings event re-renders anyway
            pass
        self._render_values()


VIEW = CalibrationView
