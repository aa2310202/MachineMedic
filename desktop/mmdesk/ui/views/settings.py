# SPDX-License-Identifier: MIT
"""Settings page (order 90): an editor generated from the device's settings registry.

Every entry of the ``schema`` (docs/protocol.md section 4.2) gets a
row, so a setting added to the firmware appears here without changes to the app:

* groups and sub-groups from the ``group`` path ("Sensors/ADXL345" -> Sensors > ADXL345), collapsible; the open
  groups are remembered (pref ``settings.open``);
* search over key, label, help, group and option labels (``/`` focuses it), an "Advanced" switch for advanced and
  calibration entries (pref ``settings.showAdvanced``) and a "Non-default" filter;
* one editor per type: switch (bool), drop-down (enum, enum16), number box with min / max / step / unit (u8, u16,
  float), text box (string); read-only entries are shown disabled;
* badges: edited (staged, not applied yet), modified (differs from the default), profile (stored in the active
  machine profile), reboot (takes effect after a restart), advanced, read-only, no value;
* staged edits: "Apply" (Ctrl+Enter) writes only the changed keys, one ``set`` at a time in schema order; the device
  validates each value and the reason of a rejected one is shown under its row.  "Revert" drops the edits, the
  ↺ button stages the default of one entry;
* Save to flash, Defaults (asks first; keeps the calibration unless unticked), Reload, machine profile switch,
  export / import of the settings as JSON, and a "Restart required" banner with "Reboot now";
* values that change on the device (knob, another app, ``defaults``) are re-read and shown live.

Raw values follow the protocol: bool ``0``/``1``, enum = option index, enum16 = the value itself, numbers as
decimal text, strings verbatim.
"""
from __future__ import annotations

import math
import os
import time
from typing import Any, Callable

from ...device import DeviceError
from ...qt import Qt, QtCore, QtGui, QtWidgets, Signal
from ...units import DASH, file_stamp, is_num
from .. import icons, theme
from ..base import View
from ..theme import THEME, color
from ..widgets import Badge, Banner, Card, ViewHeader, button
from ._kit_c import (Collapsible, Combo, EmptyPanel, FloatSpin, IconSet, IntSpin, LabeledSwitch, Switch, badge,
                     confirm_with_option, esc, icon_button, ink, mono_span, num, num_text, plain, read_json, rich,
                     safe_name, set_enabled, write_json)

CTL_WIDTH = 290
DEFAULT_OPEN = ["Sensors"]


# ============================================================ schema helpers ===
#  The staged settings editor, on the normalised descriptors of Device.schema.
def flags_of(d: dict | None) -> list:
    f = (d or {}).get("flags")
    return f if isinstance(f, list) else []


def has(d: dict | None, flag: str) -> bool:
    return flag in flags_of(d)


def is_numeric(d: dict | None) -> bool:
    return bool(d) and d.get("type") in ("u8", "u16", "float")


def is_enum(d: dict | None) -> bool:
    return bool(d) and d.get("type") in ("enum", "enum16")


def options(d: dict | None) -> list:
    o = (d or {}).get("options")
    return list(o) if isinstance(o, list) else []


def decimals(d: dict | None) -> int:
    if not d or d.get("type") != "float":
        return 0
    dec = num(d.get("dec"))
    if dec is not None:
        return max(0, min(6, int(dec)))
    s = num(d.get("step"))
    if s is not None and 0 < s < 1:
        return min(6, math.ceil(-math.log10(s) - 1e-9))
    return 2


def default_raw(d: dict) -> str | None:
    """Protocol text of the default value (None when the schema has none)."""
    if d.get("type") == "string":
        v = d.get("def") if d.get("def") is not None else d.get("defS")
        return "" if v is None else str(v)
    v = d.get("def")
    if v is None or v == "":
        return None
    return num_text(v)


def max_len(d: dict) -> int:
    v = num(d.get("size"))
    if v is not None and v > 1:
        return int(v) - 1
    for k in ("maxLen", "max"):
        v = num(d.get(k))
        if v is not None and v > 0:
            return int(v)
    return 15


def same_raw(d: dict | None, a: Any, b: Any) -> bool:
    """Equality on the protocol level; numbers are compared at display precision."""
    if a is None or b is None:
        return a is None and b is None
    if not d or d.get("type") == "string":
        return str(a) == str(b)
    sa, sb = str(a).strip(), str(b).strip()
    if sa == "" or sb == "":            # an empty number box is an incomplete edit, never equal to a value
        return sa == sb
    x, y = num(sa), num(sb)
    if x is None or y is None:
        return str(a) == str(b)
    tol = 0.5 * 10 ** -decimals(d) + 1e-9 if d.get("type") == "float" else 1e-9
    return abs(x - y) <= tol


def enum16_values(d: dict) -> list:
    vals = d.get("values")
    return list(vals) if isinstance(vals, list) else [num(o) for o in options(d)]


def enum16_index(d: dict, raw: Any) -> int:
    x = num(raw)
    if x is None:
        return -1
    for i, v in enumerate(enum16_values(d)):
        if num(v) == x:
            return i
    return -1


def format_raw(d: dict, raw: Any) -> str:
    """Human readable text: ``3200 Hz``, ``On``, ``Hann``."""
    if raw is None:
        return DASH
    raw = str(raw)
    unit = " " + d["unit"] if d.get("unit") else ""
    t = d.get("type")
    if t == "bool":
        return "On" if raw in ("1", "true") else "Off"
    if t == "enum":
        n = num(raw)
        opts = options(d)
        return str(opts[int(n)]) if n is not None and n.is_integer() and 0 <= n < len(opts) else raw
    if t == "enum16":
        i = enum16_index(d, raw)
        opts = options(d)
        return (str(opts[i]) if 0 <= i < len(opts) else raw) + unit
    if t == "float":
        n = num(raw)
        return f"{n:.{decimals(d)}f}{unit}" if n is not None else raw
    if t in ("u8", "u16"):
        return raw + unit
    return "(empty)" if raw == "" else raw


def validate(d: dict | None, raw: Any) -> str | None:
    """Error text for a value the device would reject for sure, else None (the device validates again)."""
    if not d:
        return None
    if is_numeric(d):
        if raw is None or str(raw).strip() == "":
            return "enter a number"
        n = num(raw)
        if n is None:
            return "not a number"
        if d.get("type") != "float" and not n.is_integer():
            return "whole numbers only"
        lo, hi = num(d.get("min")), num(d.get("max"))
        if lo is not None and n < lo - 1e-9:
            return f"minimum {num_text(lo)}"
        if hi is not None and n > hi + 1e-9:
            return f"maximum {num_text(hi)}"
    if d.get("type") == "string":
        s = "" if raw is None else str(raw)
        mx = max_len(d)
        if len(s) > mx:
            return f"at most {mx} characters"
        if "\r" in s or "\n" in s:
            return "single line only"
    return None


def range_text(d: dict) -> str:
    if is_numeric(d):
        lo, hi = num(d.get("min")), num(d.get("max"))
        if lo is not None and hi is not None:
            return f"{num_text(lo)}…{num_text(hi)}" + (" " + d["unit"] if d.get("unit") else "")
    return ""


def protocol_value(d: dict | None, raw: str) -> str:
    """Text sent after ``set <key>``: an empty string has to be quoted, everything else goes verbatim."""
    if d is not None and d.get("type") == "string" and raw == "":
        return '""'
    return raw


# ================================================================= one row ===
BADGES = {
    "edited": ("edited", "watch", "Changed here, not applied to the device yet"),
    "modified": ("modified", "ok", ""),
    "profile": ("profile", "muted", "Stored in the active machine profile"),
    "reboot": ("reboot", "warn", "Takes effect after a restart"),
    "advanced": ("advanced", "muted", "Advanced setting"),
    "readonly": ("read-only", "muted", "Reported by the device"),
    "novalue": ("no value", "alarm", "The device did not report this setting"),
}
BADGE_ORDER = list(BADGES)


class SettingField(QtWidgets.QFrame):
    """One settings row: label + badges, help and key line on the left; editor, unit and ↺ (stage the default)
    on the right; the device's reason for a rejected value below.  A watch-coloured bar marks a staged edit, an
    alarm-coloured one an error."""

    def __init__(self, form: "SettingsForm", d: dict) -> None:
        super().__init__()
        self.setObjectName("setRow")
        self.form, self.d = form, d
        self.key: str = d["key"]
        self.typing = False                 # the editor has the focus: device updates must not overwrite it
        self.error: str | None = None
        self.modified = False
        self.top_line = True
        self.state = ""                     # '' | 'pending' | 'error'
        self.default = default_raw(d)
        self.readonly = has(d, "readonly")
        self.hay = " ".join(str(x) for x in [d.get("key"), d.get("label"), d.get("help"), d.get("group"),
                                              *options(d)] if x is not None).lower()
        self._badges: dict[str, Badge] = {}
        self.err_label: QtWidgets.QLabel | None = None
        self.err_row: QtWidgets.QWidget | None = None
        self.err_icon: QtWidgets.QLabel | None = None

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 0, 10)
        lay.setSpacing(4)
        self._lay = lay
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(16)
        meta = QtWidgets.QVBoxLayout()
        meta.setSpacing(2)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        self.title = plain(d.get("label") or self.key, "h3")
        top.addWidget(self.title)
        self.badge_box = QtWidgets.QHBoxLayout()
        self.badge_box.setSpacing(4)
        top.addLayout(self.badge_box)
        top.addStretch(1)
        meta.addLayout(top)
        if d.get("help"):
            meta.addWidget(plain(d["help"], "muted", wrap=True))
        parts = [self.key]
        if self.default is not None and d.get("type") != "string":
            parts.append("default " + format_raw(d, self.default))
        rng = range_text(d)
        if rng:
            parts.append(rng)
        self.meta = rich(mono_span(" · ".join(parts)), "small", wrap=True)
        meta.addWidget(self.meta)
        row.addLayout(meta, 1)

        self.ctl = QtWidgets.QWidget()
        self.ctl.setFixedWidth(CTL_WIDTH)
        cl = QtWidgets.QHBoxLayout(self.ctl)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        self.editor, self._get, self._set = self._make_editor()
        if d.get("type") == "bool":
            cl.addStretch(1)
            cl.addWidget(self.editor)
        else:
            cl.addWidget(self.editor, 1)
        self.unit_label = None
        if d.get("unit") and d.get("type") not in ("enum16", "bool"):
            self.unit_label = plain(d["unit"], "muted")
            cl.addWidget(self.unit_label)
        self.reset = QtWidgets.QToolButton()
        self.reset.setText("↺")
        theme.set_variant(self.reset, "ghost")
        self.reset.setToolTip("Stage the default value" + (f" ({format_raw(d, self.default)})"
                                                           if self.default is not None else ""))
        self.reset.setAccessibleName(f"Reset {d.get('label') or self.key} to default")
        self.reset.setCursor(Qt.CursorShape.PointingHandCursor)
        sp = self.reset.sizePolicy()
        sp.setRetainSizeWhenHidden(True)
        self.reset.setSizePolicy(sp)
        self.reset.clicked.connect(self._stage_default)
        self.reset.setVisible(False)
        cl.addWidget(self.reset)
        row.addWidget(self.ctl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(row)
        self.editor.installEventFilter(self)
        if self.readonly:
            self.editor.setEnabled(False)

    # -- editor --------------------------------------------------------------
    @property
    def kind(self) -> str:
        t = self.d.get("type")
        return "bool" if t == "bool" else "enum" if is_enum(self.d) else "number" if is_numeric(self.d) else "text"

    def _make_editor(self) -> tuple[QtWidgets.QWidget, Callable[[], str], Callable[[str | None], None]]:
        d = self.d
        t = d.get("type")
        name = d.get("label") or self.key
        if t == "bool":
            w = Switch(False, name)

            def get() -> str:
                return "1" if w.isChecked() else "0"

            def set_(raw):
                w.blockSignals(True)
                w.setChecked(raw in ("1", "true"))
                w.blockSignals(False)
                w.update()

            w.toggled.connect(lambda _on: self._on_input(get()))
            return w, get, set_
        if is_enum(d):
            w = Combo()
            opts = options(d)
            vals = enum16_values(d) if t == "enum16" else None
            unit = d.get("unit") or ""
            for i, lb in enumerate(opts):
                value = num_text(vals[i]) if vals is not None and i < len(vals) else str(i)
                text = f"{lb} {unit}" if t == "enum16" and unit else str(lb)
                w.addItem(text, value)
            w.setAccessibleName(name)

            def get() -> str:
                v = w.currentData()
                return "" if v is None else str(v)

            def set_(raw):
                w.blockSignals(True)
                if raw is None:
                    w.setCurrentIndex(-1)
                else:
                    n = num(raw)
                    want = num_text(n) if n is not None else str(raw)
                    w.setCurrentIndex(w.findData(want))
                w.blockSignals(False)

            w.currentIndexChanged.connect(lambda _i: self._on_input(get()))
            return w, get, set_
        if is_numeric(d):
            lo, hi, step = num(d.get("min")), num(d.get("max")), num(d.get("step"))
            dec = decimals(d)
            if t == "float":
                w = FloatSpin(lo, hi, step if step and step > 0 else 10 ** -dec if dec else 1.0, dec)
            else:
                w = IntSpin(lo, hi, step if step and step >= 1 else 1)
            w.setAccessibleName(name)
            w.setKeyboardTracking(True)

            def get() -> str:
                if not w.cleanText().strip():
                    return ""
                return num_text(round(w.value(), dec)) if t == "float" else str(int(w.value()))

            def set_(raw):
                w.blockSignals(True)
                n = num(raw)
                if n is None:
                    w.clear()
                else:
                    w.setValue(n)
                w.blockSignals(False)

            w.valueChanged.connect(lambda _v: self._on_input(get()))
            return w, get, set_
        w = QtWidgets.QLineEdit()
        w.setMaxLength(max_len(d))
        w.setAccessibleName(name)
        if self.key == "ble.name":
            w.setPlaceholderText("automatic (MachineMedic-XXXX)")

        def get() -> str:
            return w.text()

        def set_(raw):
            if w.text() != ("" if raw is None else str(raw)):
                w.setText("" if raw is None else str(raw))

        w.textEdited.connect(lambda _s: self._on_input(get()))
        return w, get, set_

    def _on_input(self, raw: str) -> None:
        self.form.stage(self.key, raw, from_input=True)

    def _stage_default(self) -> None:
        if self.default is not None:
            self.form.stage(self.key, self.default)

    def value_text(self) -> str:
        """What the editor shows as protocol text (tests)."""
        return self._get()

    def eventFilter(self, obj, ev) -> bool:
        et = ev.type()
        if et == QtCore.QEvent.Type.FocusIn:
            self.typing = True
        elif et == QtCore.QEvent.Type.FocusOut:
            self.typing = False
            self.render()
        return False

    # -- state ---------------------------------------------------------------
    def set_error(self, msg: str | None) -> None:
        """Show the reason a value is invalid or was rejected by the device (None clears it)."""
        self.error = msg or None
        if msg and self.err_row is None:
            self.err_row = QtWidgets.QWidget()
            hl = QtWidgets.QHBoxLayout(self.err_row)
            hl.setContentsMargins(0, 2, 0, 0)
            hl.setSpacing(6)
            self.err_icon = QtWidgets.QLabel()
            self.err_icon.setFixedSize(14, 14)
            self.err_label = plain("", None, wrap=True)
            self.err_label.setAccessibleName("Error")
            ink(self.err_label, "alarmInk")
            hl.addWidget(self.err_icon, 0, Qt.AlignmentFlag.AlignTop)
            hl.addWidget(self.err_label, 1)
            self._lay.addWidget(self.err_row)
            self._err_icon_theme()
            THEME.changed.connect(self._err_icon_theme)
        if self.err_row is not None:
            self.err_label.setText(msg or "")
            self.err_row.setVisible(bool(msg))
        self._update_state()

    def _err_icon_theme(self, *_a) -> None:
        if self.err_icon is not None:
            self.err_icon.setPixmap(icons.pixmap("alert", theme.hex_color("alarmInk"), 14))

    def _update_state(self) -> None:
        state = "error" if self.error else "pending" if self.key in self.form.pending else ""
        if state != self.state:
            self.state = state
            self.update()

    def _show_badge(self, name: str, on: bool) -> None:
        b = self._badges.get(name)
        if not on:
            if b is not None and not b.isHidden():
                b.setVisible(False)
            return
        if b is None:
            text, variant, tip = BADGES[name]
            if name == "modified":
                tip = f"Differs from the default ({format_raw(self.d, self.default)})"
            b = badge(text, variant, tip)
            idx = sum(1 for n in self._badges if BADGE_ORDER.index(n) < BADGE_ORDER.index(name))
            self.badge_box.insertWidget(idx, b)
            self._badges[name] = b
        if b.isHidden():
            b.setVisible(True)

    def badges(self) -> list[str]:
        """Names of the badges shown (tests)."""
        return [n for n in BADGE_ORDER if n in self._badges and not self._badges[n].isHidden()]

    def render(self) -> None:
        d = self.d
        dev_raw = self.form.device_raw(self.key)
        pending = self.key in self.form.pending
        cur = self.form.pending[self.key] if pending else dev_raw
        if not self.typing:
            self._set(cur)
        de = self.default
        self.modified = de is not None and dev_raw is not None and not same_raw(d, dev_raw, de)
        self.reset.setVisible(not self.readonly and de is not None and cur is not None and not same_raw(d, cur, de))
        self._show_badge("edited", pending)
        self._show_badge("modified", self.modified)
        self._show_badge("profile", has(d, "profile"))
        self._show_badge("reboot", has(d, "reboot"))
        self._show_badge("advanced", has(d, "advanced"))
        self._show_badge("readonly", self.readonly)
        # only once values arrived: right after connecting the map is still empty
        self._show_badge("novalue", dev_raw is None and self.form.settings_count() > 0)
        self._update_state()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if not self.top_line and not self.state:
            return
        p = QtGui.QPainter(self)
        if self.top_line:
            p.setPen(QtGui.QPen(color("border"), 1))
            p.drawLine(0, 0, self.width(), 0)
        if self.state:
            p.fillRect(QtCore.QRectF(0, 1, 3, self.height() - 1), color("alarm" if self.state == "error" else "watch"))
        p.end()


# ============================================================ staging form ===
class SettingsForm(QtCore.QObject):
    """Staged edits of a set of descriptors; ``apply()`` writes them in schema order, one ``set`` per key (the
    firmware validates every value)."""

    changed = Signal(object)            # key or None

    def __init__(self, get_device: Callable[[], Any]) -> None:
        super().__init__()
        self.get_device = get_device
        self.pending: dict[str, str] = {}
        self.fields: dict[str, SettingField] = {}
        self.busy = False

    def device(self):
        return self.get_device()

    def device_raw(self, key: str) -> str | None:
        d = self.device()
        s = getattr(d, "settings", None) if d is not None else None
        if not s:
            return None
        v = s.get(key)
        return None if v is None else str(v)

    def settings_count(self) -> int:
        d = self.device()
        s = getattr(d, "settings", None) if d is not None else None
        return len(s) if s else 0

    def descriptor(self, key: str) -> dict | None:
        f = self.fields.get(key)
        if f is not None:
            return f.d
        d = self.device()
        return d.schema_by_key.get(key) if d is not None else None

    def current(self, key: str) -> str | None:
        return self.pending[key] if key in self.pending else self.device_raw(key)

    def stage(self, key: str, raw: Any, from_input: bool = False) -> None:
        raw = "" if raw is None else str(raw)
        f = self.fields.get(key)
        d = f.d if f is not None else self.descriptor(key)
        dev_raw = self.device_raw(key)
        # staging the device's own value is the same as "no edit"
        if d is not None and dev_raw is not None and same_raw(d, raw, dev_raw):
            self.pending.pop(key, None)
        else:
            self.pending[key] = raw
        if f is not None:
            f.set_error(validate(d, raw) if d else None)
            if not from_input:
                f.typing = False
            f.render()
        self.changed.emit(key)

    def unstage(self, key: str) -> None:
        self.pending.pop(key, None)
        f = self.fields.get(key)
        if f is not None:
            f.set_error(None)
            f.render()
        self.changed.emit(key)

    def revert(self) -> None:
        keys = list(self.pending)
        self.pending.clear()
        for k in keys:
            f = self.fields.get(k)
            if f is not None:
                f.set_error(None)
                f.typing = False
                f.render()
        self.changed.emit(None)

    def render_all(self) -> None:
        for f in self.fields.values():
            f.render()

    def device_changed(self, keys: list | None = None) -> None:
        """The device reported new values: drop staged edits that now match, redraw."""
        for k in (keys if keys else list(self.fields)):
            f = self.fields.get(k)
            if f is None:
                continue
            if k in self.pending and same_raw(f.d, self.pending[k], self.device_raw(k)):
                del self.pending[k]
            f.render()
        self.changed.emit(None)

    def pending_keys(self) -> list[str]:
        order = {k: i for i, k in enumerate(self.fields)}
        return sorted(self.pending, key=lambda k: order.get(k, len(order)))

    def invalid_keys(self) -> list[str]:
        out = []
        for k in self.pending_keys():
            d = self.descriptor(k)
            if d is not None and validate(d, self.pending[k]):
                out.append(k)
        return out

    async def apply(self, on_progress: Callable[[int, int, str | None], None] | None = None) -> dict:
        """Write the staged edits -> ``{"ok": [keys], "failed": [(key, err)], "reboot": [keys]}``."""
        dev = self.device()
        out: dict[str, list] = {"ok": [], "failed": [], "reboot": []}
        if dev is None or self.busy:
            return out
        keys = self.pending_keys()
        self.busy = True
        self.changed.emit(None)
        try:
            for i, key in enumerate(keys):
                if key not in self.pending:          # unstaged meanwhile
                    continue
                raw = self.pending[key]
                d = self.descriptor(key)
                if on_progress:
                    on_progress(i, len(keys), key)
                invalid = validate(d, raw) if d else None
                if invalid:
                    out["failed"].append((key, invalid))
                    continue
                try:
                    r = await dev.set(key, protocol_value(d, raw))
                    if isinstance(r, dict) and r.get("ok") is False:
                        raise DeviceError(r.get("err") or "rejected by the device")
                    if self.pending.get(key) == raw:
                        self.pending.pop(key, None)
                    f = self.fields.get(key)
                    if f is not None:
                        f.set_error(None)
                    if (isinstance(r, dict) and r.get("reboot")) or has(d, "reboot"):
                        out["reboot"].append(key)
                    out["ok"].append(key)
                except Exception as e:  # noqa: BLE001 - every failure is reported on its row
                    msg = str(e) or e.__class__.__name__
                    out["failed"].append((key, msg))
                    f = self.fields.get(key)
                    if f is not None:
                        f.set_error(msg)
                f = self.fields.get(key)
                if f is not None:
                    f.render()
        finally:
            self.busy = False
            if on_progress:
                on_progress(len(keys), len(keys), None)
            self.changed.emit(None)
        return out


# ================================================================== groups ===
class _Sub:
    def __init__(self, name: str) -> None:
        self.name = name
        self.widget = QtWidgets.QWidget()
        self.layout = QtWidgets.QVBoxLayout(self.widget)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)
        if name:
            t = plain(name.upper(), "cardTitle")
            t.setContentsMargins(0, 12, 0, 4)
            self.layout.addWidget(t)
        self.fields: list[SettingField] = []

    def add(self, f: SettingField) -> None:
        self.fields.append(f)
        self.layout.addWidget(f)


class _Group:
    def __init__(self, name: str, opened: bool) -> None:
        self.name = name
        self.card = Collapsible(name, opened)
        self.subs: dict[str, _Sub] = {}

    def sub(self, name: str) -> _Sub:
        s = self.subs.get(name)
        if s is None:
            s = _Sub(name)
            self.subs[name] = s
            self.card.add(s.widget)
        return s


# ==================================================================== view ===
class SettingsView(View):
    view_id, title, subtitle, icon, order = ("settings", "Settings", "Every setting of the device, from its registry",
                                             "settings", 90)
    scrollable = False        # the toolbar stays on top, the groups scroll below it

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.prefs = ctx.prefs
        self.form = SettingsForm(lambda: self.store.device)
        self.form.changed.connect(lambda *_: self._update_toolbar())
        self.groups: list[_Group] = []
        self.reboot_keys: list[str] = []
        self._dirty = True
        self._rebuild_queued = False
        self._last_settings_at = 0.0
        self._event_at = 0.0
        self._icons = IconSet()
        self._build()

        st = self.store
        st.deviceChanged.connect(self._on_device_changed)
        st.connected.connect(lambda *_: self._schedule_rebuild())
        st.disconnected.connect(self._on_disconnected)
        st.schema.connect(lambda *_: self._schedule_rebuild())
        st.settings.connect(self._on_settings)
        st.deviceEvent.connect(self._on_device_event)
        st.hello.connect(lambda *_: self._update_profile_select())
        st.stateChanged.connect(self._on_state)

        self._refresh_timer = QtCore.QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._fallback_refresh)

        sc = QtGui.QShortcut(QtGui.QKeySequence("/"), self)
        sc.activated.connect(self._focus_search)
        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            QtGui.QShortcut(QtGui.QKeySequence(seq), self).activated.connect(self._apply_shortcut)
        self.rebuild()

    # ------------------------------------------------------------- build ---
    def _build(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        self.header = ViewHeader(self.title, self.subtitle)
        self.btn_export = icon_button(self._icons, "Export", "download", "ghost",
                                      "Save the settings of the device as a JSON file", self._export_clicked)
        self.btn_import = icon_button(self._icons, "Import", "upload", "ghost",
                                      "Stage the settings of a JSON file (review, then Apply)", self._import_clicked)
        self.btn_reload = icon_button(self._icons, "Reload", "refresh", "ghost",
                                      "Read schema and values from the device again", self._reload_clicked)
        for b in (self.btn_export, self.btn_import, self.btn_reload):
            self.header.add(b)
        root.addWidget(self.header)

        tb = Card(margins=12, spacing=10)
        r1 = QtWidgets.QHBoxLayout()
        r1.setSpacing(14)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search settings  ( / )")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(220)
        self.search.setMaximumWidth(360)
        self.search.setAccessibleName("Search settings")
        self.search.textChanged.connect(lambda *_: self._apply_filter())
        r1.addWidget(self.search, 1)
        self.adv = LabeledSwitch("Advanced", bool(self.prefs.get("settings.showAdvanced", False)),
                                 "Show advanced and calibration settings")
        self.adv.toggled.connect(self._on_adv)
        self.nondef = LabeledSwitch("Non-default", False, "Show only settings that differ from their default")
        self.nondef.toggled.connect(lambda *_: self._apply_filter())
        r1.addWidget(self.adv)
        r1.addWidget(self.nondef)
        r1.addStretch(1)
        r1.addWidget(plain("Profile", "muted"))
        self.profile = Combo()
        self.profile.setMinimumWidth(210)
        self.profile.setToolTip("Active machine profile (settings marked 'profile' belong to it)")
        self.profile.setAccessibleName("Active machine profile")
        self.profile.activated.connect(self._on_profile_activated)
        r1.addWidget(self.profile)
        tb.add(r1)
        r2 = QtWidgets.QHBoxLayout()
        r2.setSpacing(8)
        self.btn_apply = button("Apply", "primary", tip="Write the edited settings to the device (Ctrl+Enter)",
                                on_click=self._apply_clicked)
        self.btn_revert = button("Revert", None, tip="Drop the staged edits", on_click=self.form.revert)
        self.btn_save = icon_button(self._icons, "Save to flash", "save", None,
                                    "Settings are saved automatically 3 s after a change; this saves now",
                                    self._save_clicked)
        self.btn_defaults = button("Defaults…", "danger", tip="Restore the factory defaults of all settings",
                                   on_click=self._defaults_clicked)
        for b in (self.btn_apply, self.btn_revert, self.btn_save, self.btn_defaults):
            r2.addWidget(b)
        r2.addStretch(1)
        self.count_label = plain("", "muted")
        r2.addWidget(self.count_label)
        tb.add(r2)
        root.addWidget(tb)

        self.banner = Banner()
        self.banner.closed.connect(self._reboot_later)
        root.addWidget(self.banner)
        self.status = plain("", "muted", wrap=True)
        root.addWidget(self.status)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setObjectName("viewScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QtWidgets.QWidget()
        self.inner_layout = QtWidgets.QVBoxLayout(inner)
        self.inner_layout.setContentsMargins(0, 0, 4, 16)
        self.inner_layout.setSpacing(10)
        self.empty = EmptyPanel()
        self.inner_layout.addWidget(self.empty)
        self.groups_box = QtWidgets.QWidget()
        self.groups_layout = QtWidgets.QVBoxLayout(self.groups_box)
        self.groups_layout.setContentsMargins(0, 0, 0, 0)
        self.groups_layout.setSpacing(10)
        self.inner_layout.addWidget(self.groups_box)
        self.inner_layout.addStretch(1)
        self.scroll.setWidget(inner)
        root.addWidget(self.scroll, 1)

    # ---------------------------------------------------------- lifecycle ---
    def on_show(self) -> None:
        if self._dirty:
            self.rebuild()
        else:
            self.form.render_all()
            self._apply_filter()
        self._update_toolbar()

    def on_theme(self) -> None:
        self._icons.refresh()

    def _on_state(self, *_a) -> None:
        self._update_toolbar()
        if not self.groups:                   # empty state: "Not connected" <-> "Connecting…"
            self._schedule_rebuild()

    def _drop_staged(self) -> None:
        """Staged edits belong to one device connection."""
        if self.form.pending:
            self.form.revert()

    def _on_device_changed(self, *_a) -> None:
        self._drop_staged()
        self.reboot_keys.clear()
        self._update_reboot_banner()
        self._schedule_rebuild()

    def _on_disconnected(self, *_a) -> None:
        self._drop_staged()
        self._schedule_rebuild()

    def _schedule_rebuild(self) -> None:
        self._dirty = True
        if not self.is_shown or self._rebuild_queued:
            return
        self._rebuild_queued = True
        QtCore.QTimer.singleShot(0, self._run_queued_rebuild)

    def _run_queued_rebuild(self) -> None:
        self._rebuild_queued = False
        if self._dirty:
            self.rebuild()

    # ---------------------------------------------------------- rendering ---
    def _open_groups(self) -> list[str]:
        v = self.prefs.get("settings.open", DEFAULT_OPEN)
        return list(v) if isinstance(v, (list, tuple)) else list(DEFAULT_OPEN)

    def rebuild(self) -> None:
        """Build one row per schema entry (keeps staged edits of keys that still exist)."""
        self._dirty = False
        d = self.store.device
        schema = [x for x in (d.schema if d is not None else []) or [] if isinstance(x, dict) and x.get("key")
                  and x["key"] != "profile"]
        keep = dict(self.form.pending)
        self.form.fields.clear()
        self.form.pending.clear()
        for g in self.groups:
            g.card.hide()
            g.card.setParent(None)
            g.card.deleteLater()
        self.groups = []

        if d is None or not d.is_connected:
            if d is not None and d.state in ("connecting", "reconnecting"):
                self._show_empty("Connecting…", "The settings registry is read from the device after connecting.")
            else:
                self._show_empty("Not connected",
                                 "Connect a MachineMedic (USB, Bluetooth or the Demo) to edit its settings.")
            self._finish_rebuild()
            return
        if not schema:
            self._show_empty("Loading the settings registry…", "The schema is read from the device after connecting.",
                             ("Read schema now", self._reload_clicked))
            self._finish_rebuild()
            return
        self.empty.hide()
        opened = set(self._open_groups())
        by_top: dict[str, _Group] = {}
        self.groups_box.setUpdatesEnabled(False)
        try:
            for desc in schema:
                path = [s.strip() for s in str(desc.get("group") or "Other").split("/") if s.strip()]
                top = path[0] if path else "Other"
                sub = " / ".join(path[1:])
                g = by_top.get(top)
                if g is None:
                    g = _Group(top, top in opened)
                    g.card.toggled.connect(lambda on, name=top: self._on_group_toggled(name, on))
                    by_top[top] = g
                    self.groups.append(g)
                    self.groups_layout.addWidget(g.card)
                f = SettingField(self.form, desc)
                self.form.fields[desc["key"]] = f
                g.sub(sub).add(f)
            for k, v in keep.items():              # restore staged edits that still map to a setting
                if k in self.form.fields:
                    self.form.pending[k] = v
            self.form.render_all()
            for k in keep:
                f = self.form.fields.get(k)
                if f is not None and k in self.form.pending:
                    f.set_error(validate(f.d, self.form.pending[k]))
        finally:
            self.groups_box.setUpdatesEnabled(True)
        self._finish_rebuild()

    def _finish_rebuild(self) -> None:
        self._update_profile_select()
        self._apply_filter()
        self._update_toolbar()

    def _show_empty(self, title: str, text: str, action=None) -> None:
        self.empty.set(title, text, action)
        self.empty.show()
        self.status.setText("")

    def _on_group_toggled(self, name: str, on: bool) -> None:
        if self.search.text().strip():           # a search opens groups temporarily
            return
        s = [x for x in self._open_groups() if x != name]
        if on:
            s.append(name)
        self.prefs.set("settings.open", s)

    def _on_adv(self, on: bool) -> None:
        self.prefs.set("settings.showAdvanced", bool(on))
        self._apply_filter()

    def _apply_filter(self) -> None:
        q = self.search.text().strip().lower()
        words = q.split() if q else []
        adv = self.adv.isChecked()
        nondef = self.nondef.isChecked()
        shown = hidden_adv = 0
        opened = set(self._open_groups()) if not words else set()
        self.groups_box.setUpdatesEnabled(False)
        try:
            for g in self.groups:
                g_shown = g_total = 0
                for s in g.subs.values():
                    s_shown = 0
                    for f in s.fields:
                        g_total += 1
                        is_adv = has(f.d, "advanced") or has(f.d, "cal")
                        pend = f.key in self.form.pending
                        match = all(w in f.hay for w in words)
                        nd = not nondef or f.modified or pend
                        # a search hit or a staged edit is always shown, even when advanced
                        ok = match and nd and (adv or not is_adv or bool(words) or pend)
                        if match and nd and not ok:
                            hidden_adv += 1
                        f.top_line = ok and s_shown > 0
                        if f.isHidden() == ok:
                            f.setVisible(ok)
                        if ok:
                            s_shown += 1
                            g_shown += 1
                        f.update()
                    s.widget.setVisible(s_shown > 0)
                g.card.setVisible(g_shown > 0)
                g.card.set_count(f"{g_shown} of {g_total}" if words or nondef else f"{g_shown}")
                if words:
                    g.card.set_open(g_shown > 0)
                else:
                    g.card.set_open(g.name in opened)
                shown += g_shown
        finally:
            self.groups_box.setUpdatesEnabled(True)
        if self.groups:
            self.status.setText((f"{shown} matching settings" if words or nondef else f"{shown} settings")
                                + (f" · {hidden_adv} advanced hidden" if hidden_adv else ""))
            if words and not shown:
                self.status.setText(f"No setting matches “{q}”" + (f" · {hidden_adv} advanced hidden"
                                                                   if hidden_adv else ""))

    def _update_toolbar(self) -> None:
        d = self.store.device
        online = d is not None and d.is_connected
        n = len(self.form.pending)
        bad = len(self.form.invalid_keys())
        busy = self.form.busy
        self.btn_apply.setText(f"Apply ({n})" if n else "Apply")
        self.btn_apply.setEnabled(online and n > 0 and not busy and bad == 0)
        self.btn_apply.setToolTip(f"{bad} value(s) are invalid - fix them first" if bad
                                  else "Write the edited settings to the device (Ctrl+Enter)")
        self.btn_revert.setEnabled(n > 0 and not busy)
        for b in (self.btn_save, self.btn_export, self.btn_import, self.btn_reload):
            b.setEnabled(online and not busy)
        set_enabled(self.btn_defaults, online and not busy, "danger")
        self.profile.setEnabled(online and not busy)
        self.count_label.setText(f"{n} staged edit{'s' if n != 1 else ''}" + (f" · {bad} invalid" if bad else "")
                                 if n else "")

    # ------------------------------------------------------------ profiles ---
    def _profile_state(self) -> tuple[list[str], int | None]:
        d = self.store.device
        hello = (d.hello if d is not None else None) or {}
        names = [str(x) for x in hello.get("profiles")][:4] if isinstance(hello.get("profiles"), list) else []
        active = None
        raw = self.form.device_raw("profile")
        if num(raw) is not None:
            active = int(num(raw)) - 1
        elif d is not None and d.live and is_num(d.live.get("activeProfile")):
            active = int(d.live["activeProfile"])
        elif is_num(hello.get("active")):
            active = int(hello["active"])
        if active is not None and not 0 <= active <= 3:
            active = None
        nm = self.form.device_raw("m.name")
        if active is not None and nm:
            while len(names) <= active:
                names.append("")
            names[active] = nm
        return names, active

    def _update_profile_select(self) -> None:
        names, active = self._profile_state()
        self.profile.blockSignals(True)
        self.profile.clear()
        for i in range(4):
            nm = names[i] if i < len(names) and names[i] else f"Machine {i + 1}"
            self.profile.addItem(f"{i + 1} · {nm}", i)
        self.profile.setCurrentIndex(active if active is not None else -1)
        self.profile.blockSignals(False)

    def _on_profile_activated(self, idx: int) -> None:
        target = self.profile.itemData(idx)
        d = self.connected_device
        _names, active = self._profile_state()
        if d is None or target is None or target == active:
            self._update_profile_select()
            return
        prof = [k for k in self.form.pending if has(self.form.descriptor(k), "profile")]
        if prof and not self.ctx.confirm(f"Discard {len(prof)} staged change(s) to profile settings and switch to "
                                         f"profile {target + 1}?", "Switch profile", "Switch"):
            self._update_profile_select()
            return
        for k in prof:
            self.form.unstage(k)
        self.run(self._switch_profile(d, int(target)))

    async def _switch_profile(self, d, target: int) -> None:
        try:
            r = await d.set_profile(target + 1)
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
            self.form.device_changed(None)
            self._update_profile_select()
            self._apply_filter()
            self.toast(f"Profile {target + 1} active", "ok")
        except Exception as e:  # noqa: BLE001
            self.toast(f"Profile switch failed: {e}", "error")
            self._update_profile_select()

    # ------------------------------------------------------------- reboot ---
    def _update_reboot_banner(self) -> None:
        if not self.reboot_keys:
            self.banner.hide()
            return
        labels = [(self.form.descriptor(k) or {}).get("label") or k for k in self.reboot_keys]
        self.banner.show_message("Takes effect after a reboot: " + esc(", ".join(labels)), "warn", "Restart required",
                                 [("Reboot now", self._reboot_now), ("Later", self._reboot_later)])

    def _reboot_later(self) -> None:
        self.reboot_keys.clear()
        self.banner.hide()

    def _reboot_now(self) -> None:
        d = self.connected_device
        if d is None:
            return
        if not self.ctx.confirm("Reboot the device now? The connection drops; it reconnects by itself over USB.",
                                "Reboot", "Reboot"):
            return

        async def go():
            await d.reboot()
            self._reboot_later()
            self.toast("Rebooting…", "info")

        self.run(go(), "Reboot failed")

    # ------------------------------------------------------------ actions ---
    def _focus_search(self) -> None:
        if self.is_shown:
            self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self.search.selectAll()

    def _apply_shortcut(self) -> None:
        if self.is_shown and self.btn_apply.isEnabled():
            self._apply_clicked()

    def _apply_clicked(self) -> None:
        if not self.form.pending or self.form.busy or self.connected_device is None:
            return
        self.run(self.apply_changes(), "Apply failed")

    async def apply_changes(self) -> dict:
        def progress(i: int, n: int, key: str | None) -> None:
            self.status.setText(f"Applying {i + 1}/{n}: {key}…" if key else "")
            self._update_toolbar()

        res = await self.form.apply(progress)
        for k in res["reboot"]:
            if k not in self.reboot_keys:
                self.reboot_keys.append(k)
        self._update_reboot_banner()
        if res["failed"]:
            self.toast(f"{len(res['ok'])} applied, {len(res['failed'])} rejected: "
                       + ", ".join(k for k, _e in res["failed"]), "error")
            self._apply_filter()
            self.status.setText(" · ".join(f"{k}: {e}" for k, e in res["failed"]))
        elif res["ok"]:
            n = len(res["ok"])
            self.toast(f"{n} setting{'s' if n > 1 else ''} applied", "ok")
            self._apply_filter()
        self.form.render_all()
        self._update_toolbar()
        return res

    def _save_clicked(self) -> None:
        d = self.connected_device
        if d is not None:
            self.run(self._save(d), "Save failed")

    async def _save(self, d) -> None:
        r = await d.save()
        if isinstance(r, dict) and r.get("ok") is False:
            raise DeviceError(r.get("err") or "save failed")
        deferred = isinstance(r, dict) and r.get("deferred")
        self.toast("Settings saved to flash" + (" (after the running capture)" if deferred else ""), "ok")

    def _defaults_clicked(self) -> None:
        d = self.connected_device
        if d is None:
            return
        ok, keep = confirm_with_option(
            self.ctx.window, "Restore the factory defaults of ALL settings, including the four machine profiles?\n\n"
            "Staged edits are discarded.", "Restore defaults", "Restore defaults",
            "Keep the calibration values (recommended: they belong to this unit)", True, danger=True)
        if ok:
            self.run(self.restore_defaults(keep), "Defaults failed")

    async def restore_defaults(self, keep_cal: bool = True) -> None:
        d = self.connected_device
        if d is None:
            return
        r = await d.defaults(keep_cal)          # re-reads every value afterwards
        if isinstance(r, dict) and r.get("ok") is False:
            raise DeviceError(r.get("err") or "defaults failed")
        self.form.revert()
        self.form.device_changed(None)
        self._update_profile_select()
        self._apply_filter()
        self.toast("Defaults restored" + (" (calibration kept)" if keep_cal else " (calibration reset)"), "ok")

    def _reload_clicked(self) -> None:
        if self.store.device is not None:
            self.run(self._reload_all())

    async def _reload_all(self) -> None:
        d = self.store.device
        if d is None:
            return
        self.status.setText("Reading schema and values…")
        try:
            await d.refresh_schema()
            await d.refresh_settings()
        except Exception as e:  # noqa: BLE001
            self.toast(f"Reload failed: {e}", "error")
        if self._dirty:
            self.rebuild()
        else:
            self.form.device_changed(None)
            self._apply_filter()

    async def _refresh_from_device(self) -> None:
        d = self.connected_device
        if d is None:
            return
        try:
            await d.refresh_settings()
        except Exception as e:  # noqa: BLE001
            self.toast(f"Could not read settings: {e}", "error")
        self.form.device_changed(None)
        self._update_profile_select()
        self._apply_filter()

    # ------------------------------------------------------ export / import ---
    def export_doc(self) -> tuple[dict, int]:
        d = self.store.device
        hello = (d.hello if d is not None else None) or {}
        values: dict[str, str] = {}
        for desc in (d.schema if d is not None else []) or []:
            k = desc.get("key")
            if not k or has(desc, "readonly"):
                continue
            raw = self.form.device_raw(k)
            if raw is not None:
                values[k] = raw
        _names, active = self._profile_state()
        doc = {
            "format": "machinemedic-settings", "version": 1,
            "exported": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "device": {k: hello.get(k) for k in ("name", "id", "fw", "proto", "board", "rev")},
            "activeProfile": active + 1 if active is not None else None,
            "note": "Profile settings (m.*) are those of the active profile. cal.* values are specific to this unit.",
            "settings": values,
        }
        return doc, len(values)

    def export_to(self, path: str) -> int:
        doc, n = self.export_doc()
        write_json(path, doc)
        return n

    def _export_clicked(self) -> None:
        d = self.connected_device
        if d is None:
            return
        name = f"machinemedic-settings_{safe_name((d.hello or {}).get('name'))}_{file_stamp()}.json"
        path = self.ctx.save_path("Export settings", name, "JSON files (*.json);;All files (*.*)")
        if not path:
            return
        try:
            n = self.export_to(path)
        except OSError as e:
            self.toast(f"Export failed: {e}", "error")
            return
        self.toast(f"Exported {n} settings to {os.path.basename(path)}", "ok")

    def _import_clicked(self) -> None:
        if self.connected_device is None:
            return
        path = self.ctx.open_path("Import settings", "JSON files (*.json);;All files (*.*)")
        if not path:
            return

        def ask_cal(n: int, origin: str) -> bool:
            return self.ctx.confirm(f"The file contains {n} calibration value(s){origin}. Calibration is specific to "
                                    "one unit. Import the calibration values too?", "Import calibration?",
                                    "Import them too")

        self.import_from(path, ask_cal)

    def import_from(self, path: str, ask_cal: Callable[[int, str], bool] | None = None) -> dict:
        """Stage the values of a settings file (synchronous: ``ask_cal`` may show a modal dialog)."""
        counts = {"staged": 0, "unknown": 0, "skipped": 0, "same": 0}
        fname = os.path.basename(path)
        try:
            doc = read_json(path)
        except (OSError, ValueError) as e:
            self.toast(f"Not a valid JSON file: {fname} ({e})", "error")
            return counts
        values = doc.get("settings") if isinstance(doc, dict) and isinstance(doc.get("settings"), dict) else doc
        if not isinstance(values, dict) or not values:
            self.toast("No settings found in the file", "error")
            return counts
        d = self.store.device
        schema = {x["key"]: x for x in ((d.schema if d is not None else []) or []) if x.get("key")}
        cal_keys = [k for k in values if k in schema and (has(schema[k], "cal") or str(k).startswith("cal."))]
        include_cal = False
        if cal_keys:
            dev_info = doc.get("device") if isinstance(doc, dict) else None
            origin = f" from {dev_info['name']}" if isinstance(dev_info, dict) and dev_info.get("name") else ""
            include_cal = bool(ask_cal(len(cal_keys), origin)) if ask_cal else False
        for k, v in values.items():
            x = schema.get(k)
            if x is None or k == "profile":
                counts["unknown"] += 1
                continue
            if has(x, "readonly") or (not include_cal and k in cal_keys):
                counts["skipped"] += 1
                continue
            raw = num_text(v) if isinstance(v, (bool, int, float)) else ("" if v is None else str(v))
            if same_raw(x, raw, self.form.device_raw(k)):
                counts["same"] += 1
                continue
            self.form.stage(k, raw)
            counts["staged"] += 1
        self._apply_filter()
        extra = ", ".join(t for t in (f"{counts['unknown']} unknown" if counts["unknown"] else "",
                                      f"{counts['skipped']} skipped" if counts["skipped"] else "",
                                      f"{counts['same']} unchanged" if counts["same"] else "") if t)
        if counts["staged"]:
            self.toast(f"{counts['staged']} setting(s) staged from {fname} - review and Apply"
                       + (f" ({extra})" if extra else ""), "info")
        else:
            self.toast("Nothing to import" + (f" ({extra})" if extra else ""), "warn")
        return counts

    # ------------------------------------------------------- store events ---
    def _on_settings(self, det) -> None:
        self._last_settings_at = time.monotonic()
        x = det if isinstance(det, dict) else {}
        ch = x.get("changed")
        self.form.device_changed(ch if isinstance(ch, list) else None)
        if not isinstance(ch, list) or "profile" in ch or "m.name" in ch:
            self._update_profile_select()
        self._apply_filter()

    def _on_device_event(self, ev) -> None:
        """Settings changed on the device itself (knob, another link): the Device re-reads them and emits
        ``settings``; if that does not happen in time, read them here."""
        if not isinstance(ev, dict) or ev.get("ev") not in ("settings", "profile"):
            return
        self._event_at = time.monotonic()
        self._refresh_timer.start(1500)

    def _fallback_refresh(self) -> None:
        if self._last_settings_at >= self._event_at:
            return
        if self.connected_device is not None:
            self.run(self._refresh_from_device())


VIEW = SettingsView
