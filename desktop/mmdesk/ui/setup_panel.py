# SPDX-License-Identifier: MIT
"""Measurement setup: every device setting that shapes a manual measurement, in one panel, with the numbers that
follow from it (frequency resolution, record time, usable bandwidth, six-band edges in Hz).

Editors are generated from the device's settings schema, so ranges, options and help texts are the firmware's own.
A change is sent at once (``set key value``) and takes effect with the next capture or stream; an invalid value is
refused by the device and the editor returns to the device's value.

    panel = SetupPanel(ctx, sections=("adxl", "imu", "analysis"))      # embed
    show_setup(ctx, parent, sections=("adxl", "xmic"), title="Acquisition")  # non-modal dialog
"""
from __future__ import annotations

import math
import re
from typing import Iterable

from ..qt import Qt, QtCore, QtWidgets, Signal
from ..units import fmt_freq, fmt_sig
from .. import bands as six
from .widgets import Card, label

SECTIONS: dict[str, tuple[str, list[str]]] = {
    # adxl.bus: 3200 Hz needs SPI (applies after a restart; the panel says so)
    "adxl": ("ADXL345 (external accelerometer)", ["adxl.en", "adxl.odr", "adxl.range", "adxl.n", "adxl.bus"]),
    "imu": ("Onboard IMU (internal accelerometer)", ["imu.en", "imu.odr", "imu.range", "imu.n"]),
    "xmic": ("External mic", ["xmic.en", "xmic.input", "xmic.rate", "xmic.gain", "xmic.n", "xmic.detect"]),
    "pdm": ("Onboard mic (PDM)", ["pdm.en", "pdm.rate", "pdm.gain", "pdm.n"]),
    "analysis": ("Spectrum analysis", ["fft.win", "fft.avg", "fft.avgmode", "vib.lo", "vib.hi", "vib.hf",
                                       "enva.lo", "enva.hi", "envm.lo", "envm.hi", "audio.fft"]),
    "bands": ("Six bands (edges in orders of 1X)", list(six.EDGE_KEYS)),
    "speed": ("Running speed (1X)", ["m.speed", "m.rpm", "m.rpmtol", "m.line"]),
    "record": ("Record (repeated measurements)", ["mon.gap"]),
}
DEFAULT_SECTIONS = ("adxl", "imu", "xmic", "pdm", "analysis", "bands", "speed")

# What each sensor's numbers mean (shown under its section)
_SENSOR_RATE = {"adxl": "adxl.odr", "imu": "imu.odr", "xmic": "xmic.rate", "pdm": "pdm.rate"}
_SENSOR_N = {"adxl": "adxl.n", "imu": "imu.n", "xmic": "xmic.n", "pdm": "pdm.n"}


class _NoWheelCombo(QtWidgets.QComboBox):
    """Ignores the mouse wheel unless focused: scrolling the page must not change a setting."""

    def wheelEvent(self, e) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class _NoWheelSpin(QtWidgets.QSpinBox):
    def wheelEvent(self, e) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class _NoWheelDSpin(QtWidgets.QDoubleSpinBox):
    def wheelEvent(self, e) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


def rate_hz(dev, key: str) -> float | None:
    """Sample rate of a rate setting: enum16 values are Hz; the IMU's enum options read '~800 Hz'."""
    d = dev.descriptor(key) if dev is not None else None
    raw = dev.get_value(key) if dev is not None else None
    if d is None or raw is None:
        return None
    if d.get("type") == "enum16":
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None
    if d.get("type") == "enum":
        opts = d.get("options") or []
        try:
            txt = opts[int(raw)]
        except (TypeError, ValueError, IndexError):
            return None
        m = re.search(r"([\d.]+)", txt.replace(",", ""))
        return float(m.group(1)) if m else None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def derived_text(dev, sensor: str) -> str:
    """'fs 800 Hz · 2,048 samples · Δf 0.39 Hz · record 2.56 s · usable 0-360 Hz'."""
    fs = rate_hz(dev, _SENSOR_RATE[sensor])
    try:
        n = float(dev.get_value(_SENSOR_N[sensor]))
    except (TypeError, ValueError):
        n = None
    if not fs or not n:
        return ""
    parts = [f"fs {fs:,.0f} Hz", f"{n:,.0f} samples", f"Δf {fmt_sig(fs / n, 3)} Hz",
             f"record {n / fs:.2f} s"]
    if sensor == "adxl":
        parts.append(f"usable 0-{0.45 * fs:,.0f} Hz")      # ADXL345 output filter ~ ODR/2, roll-off before it
    elif sensor == "imu":
        parts.append(f"usable 0-{0.4 * fs:,.0f} Hz")
    else:
        try:
            seg = float(dev.get_value("audio.fft"))
            parts.append(f"FFT Δf {fmt_sig(fs / seg, 3)} Hz ({n / seg * 2 - 1:.0f} segments)")
        except (TypeError, ValueError):
            pass
        parts.append(f"audio band 0-{fs / 2:,.0f} Hz")
    return "  ·  ".join(parts)


class SetupPanel(QtWidgets.QWidget):
    """Grid of setting sections (see :data:`SECTIONS`).  ``applied(key)`` after the device accepted a change."""

    applied = Signal(str)

    def __init__(self, ctx, sections: Iterable[str] = DEFAULT_SECTIONS, columns: int = 2,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.store = ctx.store
        self.sections = [s for s in sections if s in SECTIONS]
        self.columns = max(1, columns)
        self._editors: dict[str, QtWidgets.QWidget] = {}
        self._derived: dict[str, QtWidgets.QLabel] = {}
        self._pending: set[str] = set()
        self._outer = QtWidgets.QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(8)
        self.note = label("", "small", wrap=True)
        self._outer.addWidget(self.note)
        self._grid_host = QtWidgets.QWidget()
        self._grid = QtWidgets.QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(10)
        self._outer.addWidget(self._grid_host)
        self.store.deviceChanged.connect(self._rebuild)
        self.store.schema.connect(self._rebuild)
        self.store.connected.connect(self._rebuild)
        self.store.disconnected.connect(self._rebuild)
        self.store.settings.connect(self._on_settings)
        self.store.live.connect(self._on_live)
        self._rebuild()

    # ------------------------------------------------------------- build ---
    def _rebuild(self, *_args) -> None:
        while self._grid.count():
            it = self._grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._editors.clear()
        self._derived.clear()
        dev = self.ctx.connected_device
        if dev is None or not dev.schema:
            self.note.setText("Connect a MachineMedic (or start the Demo) to change its measurement settings.")
            self.note.show()
            return
        self.note.setText("Changes go to the device at once and apply to the next capture or stream "
                          "(hover a name for the firmware's help).")
        for i, sec in enumerate(self.sections):
            title, keys = SECTIONS[sec]
            card = Card(title, soft=True, margins=12, spacing=6)
            form = QtWidgets.QGridLayout()
            form.setHorizontalSpacing(10)
            form.setVerticalSpacing(5)
            row = 0
            for key in keys:
                d = dev.descriptor(key)
                if d is None:
                    continue
                name = label(d.get("label") or key, "small")
                tip = (d.get("help") or "") + f"\n[{key}]"
                name.setToolTip(tip)
                ed = self._editor(d)
                ed.setToolTip(tip)
                form.addWidget(name, row, 0)
                form.addWidget(ed, row, 1)
                extra = label("", "small")
                if sec == "bands":
                    self._derived[key] = extra
                    form.addWidget(extra, row, 2)
                row += 1
            form.setColumnStretch(1, 1)
            card.add(form)
            if sec in _SENSOR_RATE:
                dl = label("", "small", wrap=True)
                self._derived[sec] = dl
                card.add(dl)
            if row == 0:
                card.add(label("Not available in this firmware.", "small"))
            r, c = divmod(i, self.columns)
            self._grid.addWidget(card, r, c)
        for c in range(self.columns):
            self._grid.setColumnStretch(c, 1)
        self._refresh_values(dev)

    def _editor(self, d: dict) -> QtWidgets.QWidget:
        key, t = d["key"], d.get("type")
        if t == "bool":
            w = QtWidgets.QCheckBox()
            w.toggled.connect(lambda v, k=key: self._send(k, bool(v)))
        elif t in ("enum", "enum16"):
            w = _NoWheelCombo()
            opts = d.get("options") or []
            vals = d.get("values") if t == "enum16" else list(range(len(opts)))
            unit = (" " + d["unit"]) if d.get("unit") and t == "enum16" else ""
            for o, v in zip(opts, vals or []):
                w.addItem(f"{o}{unit}", v)
            w.activated.connect(lambda _i, k=key, cb=w: self._send(k, cb.currentData()))
        elif t == "float":
            w = _NoWheelDSpin()
            dec = int(d.get("dec", 2))
            w.setDecimals(dec)
            w.setRange(float(d.get("min", 0)), float(d.get("max", 1e9)))
            w.setSingleStep(float(d.get("step") or 10 ** -dec) if float(d.get("step") or 0) > 0 else 10 ** -dec)
            if d.get("unit"):
                w.setSuffix(" " + d["unit"])
            w.setKeyboardTracking(False)
            w.editingFinished.connect(lambda k=key, sp=w: self._send(k, round(sp.value(), int(d.get("dec", 2)))))
        elif t in ("u8", "u16"):
            w = _NoWheelSpin()
            w.setRange(int(d.get("min", 0)), int(d.get("max", 65535)))
            w.setSingleStep(max(1, int(d.get("step") or 1)))
            if d.get("unit"):
                w.setSuffix(" " + d["unit"])
            w.setKeyboardTracking(False)
            w.editingFinished.connect(lambda k=key, sp=w: self._send(k, int(sp.value())))
        else:
            w = QtWidgets.QLineEdit()
            w.setMaxLength(int(d.get("max", 15)) or 15)
            w.editingFinished.connect(lambda k=key, le=w: self._send(k, le.text()))
        w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        w.setEnabled(not d.get("readonly"))
        self._editors[key] = w
        return w

    # ------------------------------------------------------------ values ---
    def _set_editor(self, key: str, raw) -> None:
        w = self._editors.get(key)
        dev = self.ctx.connected_device
        if w is None or dev is None or raw is None:
            return
        w.blockSignals(True)
        try:
            if isinstance(w, QtWidgets.QCheckBox):
                w.setChecked(bool(raw))
            elif isinstance(w, QtWidgets.QComboBox):
                i = w.findData(raw)
                if i < 0:
                    try:
                        i = w.findData(int(float(raw)))
                    except (TypeError, ValueError):
                        i = -1
                if i >= 0:
                    w.setCurrentIndex(i)
            elif isinstance(w, QtWidgets.QDoubleSpinBox):
                w.setValue(float(raw))
            elif isinstance(w, QtWidgets.QSpinBox):
                w.setValue(int(float(raw)))
            elif isinstance(w, QtWidgets.QLineEdit):
                w.setText(str(raw))
        except (TypeError, ValueError):
            pass
        finally:
            w.blockSignals(False)

    def _refresh_values(self, dev) -> None:
        for key in self._editors:
            self._set_editor(key, dev.get_value(key))
        self._refresh_derived(dev)

    def _refresh_derived(self, dev) -> None:
        for sec, lab in self._derived.items():
            if sec in _SENSOR_RATE:
                lab.setText(derived_text(dev, sec))
        if any(k in self._derived for k in six.EDGE_KEYS):
            f1 = six.speed_hz(dev, "adxl")
            for k in six.EDGE_KEYS:
                lab = self._derived.get(k)
                if lab is None:
                    continue
                try:
                    v = float(dev.get_value(k))
                except (TypeError, ValueError):
                    v = None
                lab.setText(f"= {fmt_freq(v * f1, 'Hz')}" if (v and f1) else "")

    def _on_settings(self, info: dict) -> None:
        dev = self.ctx.connected_device
        if dev is None or not self._editors:
            return
        for k in (info or {}).get("changed") or list(self._editors):
            if k in self._editors and k not in self._pending:
                self._set_editor(k, dev.get_value(k))
        self._refresh_derived(dev)

    def _on_live(self, _live: dict) -> None:
        if self.isVisible() and any(k in self._derived for k in six.EDGE_KEYS):
            dev = self.ctx.connected_device
            if dev is not None:
                self._refresh_derived(dev)

    # -------------------------------------------------------------- send ---
    def _send(self, key: str, value) -> None:
        dev = self.ctx.connected_device
        if dev is None:
            return
        if dev.get_value(key) == value:
            return
        self._pending.add(key)

        async def go():
            try:
                r = await dev.set(key, value)
            finally:
                self._pending.discard(key)
            if isinstance(r, dict) and r.get("ok") is False:
                self.ctx.toast(f"{key}: {r.get('err') or 'refused'}", "error")
                self._set_editor(key, dev.get_value(key))
                return
            self._refresh_derived(dev)
            self.applied.emit(key)
            if isinstance(r, dict) and r.get("reboot"):
                self.ctx.toast(f"{key} takes effect after a restart of the device", "warn")

        self.ctx.run(go(), f"Could not set {key}")


class SetupDialog(QtWidgets.QDialog):
    """Non-modal window around a :class:`SetupPanel`."""

    def __init__(self, ctx, sections: Iterable[str], title: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(False)
        self.resize(900, 620)
        lay = QtWidgets.QVBoxLayout(self)
        sa = QtWidgets.QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.panel = SetupPanel(ctx, sections)
        sa.setWidget(self.panel)
        lay.addWidget(sa, 1)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        b = QtWidgets.QPushButton("Close")
        b.clicked.connect(self.close)
        row.addWidget(b)
        lay.addLayout(row)


def show_setup(ctx, parent: QtWidgets.QWidget, sections: Iterable[str] = DEFAULT_SECTIONS,
               title: str = "Measurement setup") -> SetupDialog:
    """Open (or raise) the setup window of ``parent`` for ``sections``; returns it (``.panel.applied``)."""
    key = "_mm_setup_dialog_" + "_".join(sections)
    dlg = getattr(parent, key, None)
    if dlg is None:
        dlg = SetupDialog(ctx, list(sections), title, parent.window() if parent is not None else None)
        setattr(parent, key, dlg)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg
