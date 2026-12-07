# SPDX-License-Identifier: MIT
"""Private helpers of the Settings, Device and Help pages (``settings.py``, ``device_view.py``, ``help.py``).

* painted widgets in the app's theme: a toggle :class:`Switch`, sensor :class:`Dot`, self-test
  :class:`StatusIcon`, numbered :class:`StepNumber`, a themed inline SVG (:class:`ThemedSvg`) and the zoom-and-pan
  :class:`SvgCanvas` of the wiring diagram;
* inputs that are safe inside scroll areas (the mouse wheel scrolls the page unless the input has the focus):
  :class:`Combo`, :class:`IntSpin`, :class:`FloatSpin`; a console line with history (:class:`HistoryLineEdit`);
* layout pieces: :class:`Collapsible` card, :class:`Disclosure`, :class:`KVGrid`, :class:`GridTable`,
  :class:`FlowLayout`, :class:`EmptyPanel`, :class:`LabeledSwitch`;
* :func:`badge` (a :class:`~mmdesk.ui.widgets.Badge` that is created hidden; ``Badge("text")`` would briefly show
  itself as a top-level window), :func:`ink` (label text colour from a theme token, kept in sync with the theme),
  :class:`IconSet` (button icons that follow the theme);
* files, clipboard, URLs and the repository folder.

Colours always come from theme tokens and follow ``THEME.changed``.
"""
from __future__ import annotations

import html
import json
import math
import os
import sys
import weakref
from typing import Any, Callable, Iterable, Sequence

import numpy as np

from ...qt import QT_LIB, Qt, QtCore, QtGui, QtWidgets, Signal
from ...units import DASH
from .. import icons, theme
from ..theme import THEME, color
from ..widgets import Badge, button, label

if QT_LIB == "PyQt6":  # pragma: no cover - development installs
    from PyQt6 import QtSvg  # type: ignore
else:
    from PySide6 import QtSvg  # type: ignore

REPO_URL = "https://github.com/aa2310202/MachineMedic"          # the project's public home
MONO_CSS = 'font-family: "Cascadia Mono", Consolas, monospace;'


# ================================================================ text helpers ===
def esc(s: Any) -> str:
    """HTML-escape text that is inserted into rich text (device strings are never trusted markup)."""
    return html.escape("" if s is None else str(s), quote=False)


def plain(text: str = "", role: str | None = None, wrap: bool = False, selectable: bool = False) -> QtWidgets.QLabel:
    """A label that never interprets its text as HTML."""
    lb = label("", role, wrap, selectable)
    lb.setTextFormat(Qt.TextFormat.PlainText)
    lb.setText("" if text is None else str(text))
    return lb


def rich(html_text: str = "", role: str | None = None, wrap: bool = True, selectable: bool = False) -> QtWidgets.QLabel:
    lb = label("", role, wrap, selectable)
    lb.setTextFormat(Qt.TextFormat.RichText)
    lb.setText(html_text)
    return lb


def mono_span(text: str) -> str:
    return f"<span style='font-family:\"Cascadia Mono\",Consolas,monospace'>{esc(text)}</span>"


def safe_name(s: Any) -> str:
    out = "".join(ch if (ch.isalnum() and ch.isascii()) or ch in "._-" else "_" for ch in str(s or "device"))
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_")[:40] or "device"


def num(v: Any) -> float | None:
    """Finite float of a number or numeric text, else None (``""``, ``None``, NaN, text)."""
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(str(v).strip()) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def num_text(v: Any) -> str:
    """Protocol text of a number like JavaScript's ``String(n)``: ``800``, ``0.5``, ``-12.25``."""
    if v is True:
        return "1"
    if v is False:
        return "0"
    if isinstance(v, (float, np.floating)):
        v = float(v)
        if math.isfinite(v) and v.is_integer():
            return str(int(v))
        return repr(v)
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    return "" if v is None else str(v)


def pretty_json(obj: Any) -> str:
    def default(o):
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return float(o)
        if isinstance(o, (bytes, bytearray)):
            return list(o)
        return str(o)
    try:
        return json.dumps(obj, indent=2, ensure_ascii=False, default=default)
    except (TypeError, ValueError):
        return str(obj)


# ============================================================== files / system ===
def write_json(path: str, obj: Any) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(pretty_json(obj))
        fh.write("\n")


def read_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def copy_text(text: str) -> bool:
    cb = QtGui.QGuiApplication.clipboard()
    if cb is None:
        return False
    try:
        cb.setText(text)
        return True
    except Exception:  # pragma: no cover - platform without a clipboard
        return False


def open_url(url: str) -> bool:
    return bool(QtGui.QDesktopServices.openUrl(QtCore.QUrl(url)))


def open_local(path: str) -> bool:
    return bool(QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.path.abspath(path))))


def repo_root() -> str | None:
    """The repository checkout this app runs from or sits in (it holds ``docs/user-manual.md``), else None."""
    here = os.path.dirname(os.path.abspath(__file__))                       # desktop/mmdesk/ui/views
    cands = [os.path.abspath(os.path.join(here, "..", "..", "..", ".."))]   # source tree: the repository
    starts = []
    if getattr(sys, "frozen", False):
        starts.append(os.path.dirname(os.path.abspath(sys.executable)))      # e.g. desktop/dist/MachineMedic.exe
    starts.append(os.getcwd())
    for s in starts:
        p = s
        for _ in range(4):
            cands.append(p)
            parent = os.path.dirname(p)
            if parent == p:
                break
            p = parent
    seen = set()
    for c in cands:
        if c in seen:
            continue
        seen.add(c)
        if os.path.isfile(os.path.join(c, "docs", "user-manual.md")):
            return c
    return None


def find_asset(name: str, fallbacks: Sequence[str] = ()) -> str | None:
    """``desktop/assets/<name>`` (or the bundled copy), else the first existing repository fallback path."""
    from .. import assets_path
    p = assets_path(name)
    if p and os.path.isfile(p):
        return p
    root = repo_root()
    for rel in fallbacks:
        if root and os.path.isfile(os.path.join(root, rel)):
            return os.path.join(root, rel)
    return None


# ================================================================ theme helpers ===
_INKED: "weakref.WeakKeyDictionary[QtWidgets.QWidget, str]" = weakref.WeakKeyDictionary()


def ink(w: QtWidgets.QWidget, token: str | None, extra_css: str = "") -> QtWidgets.QWidget:
    """Text colour of ``w`` from a theme token (``alarmInk``, ``accent`` ...), updated when the theme changes.
    ``None`` restores the colour of the widget's role."""
    if token:
        _INKED[w] = token + "\x00" + extra_css
        w.setStyleSheet(f"color: {theme.hex_color(token)}; {extra_css}")
    else:
        _INKED.pop(w, None)
        w.setStyleSheet(extra_css)
    return w


def _reink(*_a) -> None:
    for w, spec in list(_INKED.items()):
        tok, _, extra = spec.partition("\x00")
        try:
            w.setStyleSheet(f"color: {theme.hex_color(tok)}; {extra}")
        except RuntimeError:
            pass


THEME.changed.connect(_reink)


class IconSet:
    """Remembers which icon each button shows and recolours it when the theme changes (``refresh()``)."""

    def __init__(self) -> None:
        self.items: list[tuple[Any, str, str, int]] = []

    def add(self, w, name: str, token: str = "text", size: int = 16):
        self.items.append((w, name, token, size))
        self._apply(w, name, token, size)
        return w

    def refresh(self) -> None:
        for it in list(self.items):
            try:
                self._apply(*it)
            except RuntimeError:          # widget deleted
                self.items.remove(it)

    @staticmethod
    def _apply(w, name: str, token: str, size: int) -> None:
        w.setIcon(icons.icon(name, theme.hex_color(token), size))
        w.setIconSize(QtCore.QSize(size, size))


def icon_button(icons_set: IconSet, text: str, icon_name: str, variant: str | None = None, tip: str = "",
                on_click=None) -> QtWidgets.QPushButton:
    b = button(text, variant, None, tip, on_click=on_click)
    icons_set.add(b, icon_name, "accentInk" if variant == "primary" else "text")
    return b


def set_enabled(w: QtWidgets.QWidget, on: bool, variant: str | None = None) -> None:
    """Enable / disable a button.  A coloured variant (``danger``) is dropped while disabled: the style sheet has
    no disabled rule for it, so a disabled danger button would still look active."""
    on = bool(on)
    if variant:
        want = variant if on else ""
        if (w.property("variant") or "") != want:
            theme.set_variant(w, want)
    if w.isEnabled() != on:
        w.setEnabled(on)


def badge(text: str = "", variant: str = "muted", tip: str = "") -> Badge:
    """A Badge that starts hidden.  (``Badge("text")`` calls ``setVisible(True)`` before it has a parent, which
    flashes a top-level window.)  Call ``.set(text)`` or ``.show()`` once it sits in a layout."""
    b = Badge("", variant)
    b.setText(text)
    if tip:
        b.setToolTip(tip)
    return b


# ===================================================================== dialogs ===
def confirm_with_option(parent: QtWidgets.QWidget | None, text: str, title: str, ok: str, option_text: str,
                        option_default: bool = True, danger: bool = False) -> tuple[bool, bool]:
    """Modal question with a check box -> (accepted, checked).  Plain (synchronous) slots only."""
    box = QtWidgets.QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QtWidgets.QMessageBox.Icon.Warning if danger else QtWidgets.QMessageBox.Icon.Question)
    cb = QtWidgets.QCheckBox(option_text)
    cb.setChecked(option_default)
    box.setCheckBox(cb)
    okb = box.addButton(ok, QtWidgets.QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
    theme.set_variant(okb, "danger" if danger else "primary")
    box.setDefaultButton(cancel if danger else okb)
    box.exec()
    accepted = box.clickedButton() is okb
    checked = cb.isChecked()
    box.deleteLater()
    return accepted, checked


# ============================================================== painted widgets ===
class Switch(QtWidgets.QAbstractButton):
    """Toggle switch (a checkable button) painted with theme colours; Space toggles it."""

    W, H = 36.0, 20.0

    def __init__(self, checked: bool = False, tip: str = "", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(bool(checked))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        if tip:
            self.setToolTip(tip)
            self.setAccessibleName(tip)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(int(self.W) + 4, int(self.H) + 4)

    def minimumSizeHint(self) -> QtCore.QSize:
        return self.sizeHint()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.W, self.H
        x0, y0 = (self.width() - w) / 2.0, (self.height() - h) / 2.0
        track = QtCore.QRectF(x0, y0, w, h)
        on = self.isChecked()
        en = self.isEnabled()
        fill = color("accent") if on else color("panel3")
        edge = color("accent") if on else color("borderStrong")
        knob = color("text") if THEME.dark else color("panel")
        if not en:
            for c in (fill, edge, knob):
                c.setAlphaF(c.alphaF() * 0.45)
        p.setPen(QtGui.QPen(edge, 1.0))
        p.setBrush(fill)
        p.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5), h / 2, h / 2)
        d = h - 6
        kx = x0 + w - d - 3 if on else x0 + 3
        p.setPen(QtGui.QPen(color("borderStrong") if not THEME.dark and not on else Qt.PenStyle.NoPen))
        p.setBrush(knob)
        p.drawEllipse(QtCore.QRectF(kx, y0 + 3, d, d))
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
            ring = color("accent")
            ring.setAlphaF(0.55)
            p.setPen(QtGui.QPen(ring, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(track.adjusted(-1.5, -1.5, 1.5, 1.5), h / 2 + 1.5, h / 2 + 1.5)
        p.end()


class ClickLabel(QtWidgets.QLabel):
    clicked = Signal()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class LabeledSwitch(QtWidgets.QWidget):
    """Switch + text; clicking the text toggles the switch too."""

    toggled = Signal(bool)

    def __init__(self, text: str, checked: bool = False, tip: str = "") -> None:
        super().__init__()
        self.switch = Switch(checked, tip or text)
        self.text = ClickLabel(text)
        self.text.setCursor(Qt.CursorShape.PointingHandCursor)
        if tip:
            self.setToolTip(tip)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.switch)
        lay.addWidget(self.text)
        self.switch.toggled.connect(self.toggled.emit)
        self.text.clicked.connect(lambda: self.switch.isEnabled() and self.switch.toggle())

    def isChecked(self) -> bool:
        return self.switch.isChecked()

    def setChecked(self, on: bool) -> None:
        self.switch.setChecked(bool(on))


class Dot(QtWidgets.QWidget):
    """Small status dot in a theme colour (``ok`` gets a soft halo)."""

    def __init__(self, token: str = "muted", size: int = 10) -> None:
        super().__init__()
        self.token = token
        self._size = size
        self.setFixedSize(size + 6, size + 6)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    def set_token(self, token: str) -> None:
        if token != self.token:
            self.token = token
            self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        c = QtCore.QPointF(self.width() / 2, self.height() / 2)
        r = self._size / 2
        p.setPen(Qt.PenStyle.NoPen)
        if self.token == "ok":
            p.setBrush(color("ok", 0.25))
            p.drawEllipse(c, r + 3, r + 3)
        p.setBrush(color(self.token))
        p.drawEllipse(c, r, r)
        p.end()


class StatusIcon(QtWidgets.QWidget):
    """Self-test status: pending (empty ring), running (spinning arc), pass (check), fail (cross), warn (!),
    skip (dash).  Drawn as paths, so no font has to carry the symbols."""

    FILL = {"pass": "ok", "fail": "alarm", "warn": "warn"}

    def __init__(self, status: str = "pending", size: int = 22) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.status = ""
        self._angle = 0
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._spin)
        THEME.changed.connect(self._on_theme)
        self.set_status(status)

    def _on_theme(self, *_a) -> None:
        self.update()

    def set_status(self, status: str) -> None:
        status = status if status in ("pending", "running", "pass", "fail", "warn", "skip") else "pending"
        if status == self.status:
            return
        self.status = status
        self.setToolTip(status)
        if status == "running":
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _spin(self) -> None:
        self._angle = (self._angle + 30) % 360
        self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        s = float(min(self.width(), self.height()))
        r = QtCore.QRectF(1.0, 1.0, s - 2.0, s - 2.0)
        st = self.status
        tok = self.FILL.get(st)
        if tok:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color(tok))
            p.drawEllipse(r)
            pen = QtGui.QPen(color("bg"), max(1.8, s * 0.1), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                             Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            if st == "pass":
                path = QtGui.QPainterPath(QtCore.QPointF(s * 0.29, s * 0.52))
                path.lineTo(s * 0.44, s * 0.67)
                path.lineTo(s * 0.72, s * 0.35)
                p.drawPath(path)
            elif st == "fail":
                a, b = s * 0.34, s * 0.66
                p.drawLine(QtCore.QPointF(a, a), QtCore.QPointF(b, b))
                p.drawLine(QtCore.QPointF(b, a), QtCore.QPointF(a, b))
            else:  # warn
                p.drawLine(QtCore.QPointF(s / 2, s * 0.27), QtCore.QPointF(s / 2, s * 0.56))
                p.setBrush(color("bg"))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QtCore.QPointF(s / 2, s * 0.72), s * 0.065, s * 0.065)
        elif st == "running":
            ring = color("accent")
            ring.setAlphaF(0.28)
            p.setPen(QtGui.QPen(ring, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r.adjusted(1, 1, -1, -1))
            p.setPen(QtGui.QPen(color("accent"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(r.adjusted(1, 1, -1, -1), int(-self._angle * 16), int(110 * 16))
        else:
            p.setPen(QtGui.QPen(color("borderStrong"), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r.adjusted(0.5, 0.5, -0.5, -0.5))
            if st == "skip":
                p.setPen(QtGui.QPen(color("muted"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QtCore.QPointF(s * 0.33, s / 2), QtCore.QPointF(s * 0.67, s / 2))
        p.end()


class StepNumber(QtWidgets.QWidget):
    """Accent circle with a step number (Help ▸ Quick start)."""

    def __init__(self, n: int, size: int = 26) -> None:
        super().__init__()
        self.n = n
        self.setFixedSize(size, size)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color("accent"))
        p.drawEllipse(QtCore.QRectF(0, 0, self.width(), self.height()))
        p.setPen(color("accentInk"))
        p.setFont(theme.font(10, 700))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(self.n))
        p.end()


class ThemedSvg(QtWidgets.QWidget):
    """Inline SVG drawing whose ``{fg}`` / ``{muted}`` / ``{accent}`` placeholders take the theme colours; keeps
    the aspect ratio of its view box."""

    def __init__(self, template: str, max_width: int = 260) -> None:
        super().__init__()
        self.template = template
        self.renderer = QtSvg.QSvgRenderer()
        self._aspect = 1.0
        self.setMaximumWidth(max_width)
        self.setMinimumWidth(120)
        sp = QtWidgets.QSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)
        self._load()
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self._load()
        self.update()

    def _load(self) -> None:
        svg = self.template.replace("{fg}", theme.hex_color("text")).replace("{muted}", theme.hex_color("muted")) \
            .replace("{accent}", theme.hex_color("accent"))
        self.renderer.load(QtCore.QByteArray(svg.encode("utf-8")))
        vb = self.renderer.viewBoxF()
        self._aspect = (vb.height() / vb.width()) if vb.width() > 0 else 1.0

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        return int(round(w * self._aspect))

    def sizeHint(self) -> QtCore.QSize:
        w = self.maximumWidth()
        return QtCore.QSize(w, self.heightForWidth(w))

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w = self.width()
        h = min(self.height(), int(w * self._aspect))
        self.renderer.render(p, QtCore.QRectF(0, (self.height() - h) / 2, w, h))
        p.end()


# ====================================================================== inputs ===
class Combo(QtWidgets.QComboBox):
    """Combo box that lets the mouse wheel scroll the page unless it has the focus."""

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)

    def wheelEvent(self, e) -> None:
        if not self.hasFocus():
            e.ignore()
            return
        super().wheelEvent(e)


class _SpinMixin:
    """Free typing (out-of-range values are reported by the form, not silently clamped), arrow / wheel steps
    clamped to the descriptor's limits, wheel only with the focus."""

    lo: float | None
    hi: float | None

    def _clamp(self, v: float) -> float:
        if self.lo is not None:
            v = max(self.lo, v)
        if self.hi is not None:
            v = min(self.hi, v)
        return v

    def stepBy(self, steps: int) -> None:  # type: ignore[override]
        self.setValue(self._clamp(self.value() + steps * self.singleStep()))
        self.selectAll()

    def stepEnabled(self):  # type: ignore[override]
        F = QtWidgets.QAbstractSpinBox.StepEnabledFlag
        if self.isReadOnly() or not self.isEnabled():
            return F.StepNone
        up = self.hi is None or self.value() < self.hi - 1e-12
        down = self.lo is None or self.value() > self.lo + 1e-12
        if up and down:
            return F.StepUpEnabled | F.StepDownEnabled
        if up:
            return F.StepUpEnabled
        if down:
            return F.StepDownEnabled
        return F.StepNone

    def wheelEvent(self, e) -> None:
        if not self.hasFocus():
            e.ignore()
            return
        super().wheelEvent(e)  # type: ignore[misc]


class IntSpin(_SpinMixin, QtWidgets.QSpinBox):
    def __init__(self, lo: float | None = None, hi: float | None = None, step: float = 1) -> None:
        super().__init__()
        self.lo, self.hi = lo, hi
        self.setRange(-2_000_000_000, 2_000_000_000)
        self.setSingleStep(max(1, int(round(step or 1))))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccelerated(True)
        self.setLocale(QtCore.QLocale.c())

    def setValue(self, v) -> None:  # noqa: N802 - Qt naming
        super().setValue(int(round(float(v))))


class FloatSpin(_SpinMixin, QtWidgets.QDoubleSpinBox):
    def __init__(self, lo: float | None = None, hi: float | None = None, step: float = 0.1, decimals: int = 2) -> None:
        super().__init__()
        self.lo, self.hi = lo, hi
        self.setDecimals(max(0, min(6, int(decimals))))
        self.setRange(-1e12, 1e12)
        self.setSingleStep(step if step and step > 0 else 10 ** -max(0, int(decimals)))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccelerated(True)
        self.setLocale(QtCore.QLocale.c())


class HistoryLineEdit(QtWidgets.QLineEdit):
    """Command line: Enter submits, Esc clears, Up / Down browse ``history`` (a list shared with the owner)."""

    submitted = Signal(str)

    def __init__(self, history: list[str]) -> None:
        super().__init__()
        self.history = history
        self.idx = -1
        self.draft = ""

    def reset_position(self) -> None:
        self.idx = -1
        self.draft = ""

    def keyPressEvent(self, e) -> None:
        k = e.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()
            self.submitted.emit(self.text())
            return
        if k == Qt.Key.Key_Escape:
            e.accept()
            self.clear()
            self.reset_position()
            return
        if k == Qt.Key.Key_Up and self.history:
            e.accept()
            if self.idx == -1:
                self.draft = self.text()
                self.idx = len(self.history)
            self.idx = max(0, self.idx - 1)
            self.setText(self.history[self.idx])
            return
        if k == Qt.Key.Key_Down and self.idx != -1:
            e.accept()
            self.idx += 1
            if self.idx >= len(self.history):
                self.idx = -1
                self.setText(self.draft)
            else:
                self.setText(self.history[self.idx])
            return
        super().keyPressEvent(e)


# ===================================================================== layouts ===
class FlowLayout(QtWidgets.QLayout):
    """Left-to-right layout that wraps its items onto new lines (quick command chips)."""

    def __init__(self, parent: QtWidgets.QWidget | None = None, hspacing: int = 6, vspacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list[QtWidgets.QLayoutItem] = []
        self._h, self._v = hspacing, vspacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QtCore.QRect(0, 0, width, 0), True)

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QtCore.QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QtCore.QSize:  # noqa: N802
        s = QtCore.QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect: QtCore.QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = r.x(), r.y(), 0
        for it in self._items:
            if it.isEmpty():
                continue
            hint = it.sizeHint()
            nx = x + hint.width() + self._h
            if nx - self._h > r.right() + 1 and line_h > 0:
                x = r.x()
                y += line_h + self._v
                nx = x + hint.width() + self._h
                line_h = 0
            if not test_only:
                it.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), hint))
            x = nx
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


class _Header(QtWidgets.QWidget):
    """Clickable header row (arrow + title + right-aligned widgets); Space / Enter toggle it."""

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()
            self.clicked.emit()
            return
        super().keyPressEvent(e)


class Collapsible(QtWidgets.QFrame):
    """Card with a header that opens and closes its body."""

    toggled = Signal(bool)

    def __init__(self, title: str, opened: bool = True, soft: bool = False, title_role: str = "h3",
                 body_margins: tuple[int, int, int, int] = (14, 0, 14, 10)) -> None:
        super().__init__()
        self.setObjectName("cardSoft" if soft else "card")
        self._open = bool(opened)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.head = _Header()
        hl = QtWidgets.QHBoxLayout(self.head)
        hl.setContentsMargins(12, 10, 14, 10)
        hl.setSpacing(8)
        self.arrow = QtWidgets.QLabel()
        self.arrow.setFixedSize(14, 14)
        self.title = plain(title, title_role, wrap=True)
        self.count = plain("", "muted")
        hl.addWidget(self.arrow, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(self.title, 1)
        hl.addWidget(self.count, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addWidget(self.head)
        self.body = QtWidgets.QWidget()
        self.body_layout = QtWidgets.QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(*body_margins)
        self.body_layout.setSpacing(0)
        outer.addWidget(self.body)
        self.head.clicked.connect(self._on_click)
        THEME.changed.connect(self._on_theme)
        self._apply()

    def _on_theme(self, *_a) -> None:
        self._apply()

    def _apply(self) -> None:
        self.arrow.setPixmap(icons.pixmap("down" if self._open else "right", theme.hex_color("muted"), 14))
        self.body.setVisible(self._open)
        self.head.setAccessibleName(f"{self.title.text()} ({'open' if self._open else 'closed'})")

    def _on_click(self) -> None:
        self.set_open(not self._open)
        self.toggled.emit(self._open)

    def is_open(self) -> bool:
        return self._open

    def set_open(self, on: bool) -> None:
        on = bool(on)
        if on != self._open:
            self._open = on
            self._apply()

    def set_count(self, text: str) -> None:
        self.count.setText(text)

    def add(self, w) -> None:
        if isinstance(w, QtWidgets.QLayout):
            self.body_layout.addLayout(w)
        else:
            self.body_layout.addWidget(w)


class Disclosure(QtWidgets.QWidget):
    """Question that opens to show its answer (troubleshooting entries)."""

    def __init__(self, title: str, body_html: str, top_line: bool = True) -> None:
        super().__init__()
        self._open = False
        self._top_line = top_line
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(6)
        self.head = _Header()
        hl = QtWidgets.QHBoxLayout(self.head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        self.arrow = QtWidgets.QLabel()
        self.arrow.setFixedSize(12, 12)
        self.title = plain(title, "h3", wrap=True)
        hl.addWidget(self.arrow, 0, Qt.AlignmentFlag.AlignTop)
        hl.addWidget(self.title, 1)
        lay.addWidget(self.head)
        self.body = rich(body_html, None, wrap=True, selectable=True)
        self.body.setContentsMargins(20, 0, 0, 0)
        lay.addWidget(self.body)
        self.head.clicked.connect(lambda: self.set_open(not self._open))
        THEME.changed.connect(self._on_theme)
        self._apply()

    def _on_theme(self, *_a) -> None:
        self._apply()
        self.update()

    def _apply(self) -> None:
        self.arrow.setPixmap(icons.pixmap("down" if self._open else "right", theme.hex_color("muted"), 12))
        self.body.setVisible(self._open)

    def set_open(self, on: bool) -> None:
        self._open = bool(on)
        self._apply()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self._top_line:
            p = QtGui.QPainter(self)
            p.setPen(QtGui.QPen(color("border"), 1))
            p.drawLine(0, 0, self.width(), 0)
            p.end()


class _KVRow:
    __slots__ = ("key", "value", "badge", "box", "plain")


class KVGrid(QtWidgets.QWidget):
    """Definition list: muted key | value [muted note, inline] [badge].
    ``set_rows([(key, value, note, (badge_text, variant))])`` reuses its labels, so it can be refreshed every second.
    Values and notes are device text: they are escaped, never interpreted as markup."""

    def __init__(self) -> None:
        super().__init__()
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        self._rows: list[_KVRow] = []
        self._last: list[tuple] = []
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        for r in self._rows:
            r.value.setText("")          # the muted note colour is part of the rich text
        self.set_rows(self._last)

    def _row(self, i: int) -> _KVRow:
        while len(self._rows) <= i:
            r = _KVRow()
            r.key = plain("", "muted")
            r.key.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            r.box = QtWidgets.QWidget()
            hl = QtWidgets.QHBoxLayout(r.box)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(8)
            r.value = rich("", None, wrap=True, selectable=True)
            r.value.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
            r.badge = badge("", "warn")
            r.plain = ""
            hl.addWidget(r.value, 1)
            hl.addWidget(r.badge, 0, Qt.AlignmentFlag.AlignTop)
            n = len(self._rows)
            self.grid.addWidget(r.key, n, 0, Qt.AlignmentFlag.AlignTop)
            self.grid.addWidget(r.box, n, 1)
            self._rows.append(r)
        return self._rows[i]

    def set_rows(self, rows: Iterable[tuple]) -> None:
        rows = list(rows)
        self._last = rows
        muted = theme.hex_color("muted")
        for i, row in enumerate(rows):
            key, value = row[0], row[1]
            note = row[2] if len(row) > 2 else None
            bd = row[3] if len(row) > 3 else None
            r = self._row(i)
            r.key.setText(str(key))
            val = DASH if value is None or value == "" else str(value)
            html = esc(val)
            if note:
                html += f"&nbsp;&nbsp;<span style='color:{muted}'>{esc(note)}</span>"
            if r.value.text() != html:
                r.value.setText(html)
            r.plain = val + (f"  {note}" if note else "")
            if bd:
                r.badge.set(bd[0], bd[1])
            elif not r.badge.isHidden():
                r.badge.setVisible(False)
            if r.key.isHidden():
                r.key.setVisible(True)
                r.box.setVisible(True)
        for r in self._rows[len(rows):]:
            r.key.setVisible(False)
            r.box.setVisible(False)

    def value(self, key: str) -> str | None:
        """Plain text of the row ``key`` (value and note), None if absent."""
        for r in self._rows:
            if not r.key.isHidden() and r.key.text() == key:
                return r.plain
        return None

    def text(self) -> str:
        """Visible rows as ``key: value  note`` lines (tests, copying)."""
        return "\n".join(f"{r.key.text()}: {r.plain}" for r in self._rows if not r.key.isHidden())


class GridTable(QtWidgets.QWidget):
    """Static table: header row + rows separated by thin lines.  Cells are text (rich text allowed) or widgets."""

    def __init__(self, headers: Sequence[str], rows: Sequence[Sequence[Any]], stretch: Sequence[int] = (),
                 bold_first: bool = False, wrap_cols: Sequence[int] | None = None) -> None:
        super().__init__()
        g = QtWidgets.QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(0)
        self._rows_y: list[int] = []
        r = 0
        if headers:
            for c, h in enumerate(headers):
                lb = plain(h.upper(), "cardTitle")
                lb.setContentsMargins(0, 2, 0, 6)
                g.addWidget(lb, r, c, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
            r += 1
        for row in rows:
            for c, cell in enumerate(row):
                if isinstance(cell, QtWidgets.QWidget):
                    w = cell
                elif isinstance(cell, QtWidgets.QLayout):
                    w = QtWidgets.QWidget()
                    w.setLayout(cell)
                else:
                    wrap = wrap_cols is None or c in wrap_cols
                    w = rich(str(cell), "h3" if (bold_first and c == 0) else None, wrap=wrap)
                w.setContentsMargins(0, 7, 0, 7)
                g.addWidget(w, r, c, Qt.AlignmentFlag.AlignTop)
            self._rows_y.append(r)
            r += 1
        for c, s in enumerate(stretch):
            g.setColumnStretch(c, s)
        self._grid = g

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if not self._rows_y:
            return
        p = QtGui.QPainter(self)
        p.setPen(QtGui.QPen(color("border"), 1))
        for r in self._rows_y:
            rect = self._grid.cellRect(r, 0)
            if rect.isValid():
                y = rect.top()
                p.drawLine(0, y, self.width(), y)
        p.end()


class EmptyPanel(QtWidgets.QFrame):
    """Card with a title, a muted explanation and an optional action button (empty / not connected states)."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("card")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(24, 28, 24, 28)
        lay.setSpacing(8)
        self.title = plain("", "h2")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text = plain("", "muted", wrap=True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn = button("", None)
        self.btn.clicked.connect(self._click)
        self._fn: Callable[[], None] | None = None
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.btn)
        row.addStretch(1)
        lay.addWidget(self.title)
        lay.addWidget(self.text)
        lay.addLayout(row)
        self.btn.hide()

    def set(self, title: str, text: str = "", action: tuple[str, Callable[[], None]] | None = None) -> None:
        self.title.setText(title)
        self.text.setText(text)
        self.text.setVisible(bool(text))
        if action:
            self.btn.setText(action[0])
            self._fn = action[1]
            self.btn.show()
        else:
            self._fn = None
            self.btn.hide()

    def _click(self) -> None:
        if self._fn is not None:
            self._fn()


# ================================================================== SVG canvas ===
class SvgCanvas(QtWidgets.QWidget):
    """Zoom-and-pan view of an SVG file (the wiring diagram).

    Wheel zooms around the pointer once the canvas has the focus (click it) or with Ctrl held; otherwise the wheel
    scrolls the page.  Drag pans, double-click toggles fit / 2.5x, keys ``+`` ``-`` ``0`` and the arrows work while
    it has the focus.  The drawing is cached as a pixmap per zoom level (re-rendered shortly after zooming)."""

    zoomChanged = Signal(float)
    MAX_CACHE_PX = 14_000_000

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.renderer = QtSvg.QSvgRenderer()
        self.nw = self.nh = 0.0
        self.s, self.x, self.y, self.fit = 1.0, 0.0, 0.0, 1.0
        self._autofit = True
        self._drag: tuple[QtCore.QPointF, float, float] | None = None
        self._cache: tuple[QtGui.QPixmap, float] | None = None
        self.message = ""
        self.setMinimumHeight(280)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName("Wiring diagram - + and - zoom, 0 fits, arrows or drag pan")
        self._rerender = QtCore.QTimer(self)
        self._rerender.setSingleShot(True)
        self._rerender.setInterval(140)
        self._rerender.timeout.connect(self._render_cache)
        THEME.changed.connect(self._on_theme)

    def _on_theme(self, *_a) -> None:
        self.update()

    # -- loading -----------------------------------------------------------
    def load(self, path: str | None) -> bool:
        ok = bool(path) and os.path.isfile(path) and self.renderer.load(path)
        if not ok:
            self.nw = self.nh = 0.0
            self.message = "not found"
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
            return False
        vb = self.renderer.viewBoxF()
        size = self.renderer.defaultSize()
        self.nw = float(size.width() or vb.width() or 1200)
        self.nh = float(size.height() or vb.height() or 800)
        self.message = ""
        self._cache = None
        self.fit_view()
        return True

    @property
    def loaded(self) -> bool:
        return self.nw > 0

    # -- geometry ----------------------------------------------------------
    def fit_view(self) -> None:
        if not self.loaded:
            return
        bw, bh = max(1, self.width()), max(1, self.height())
        self.fit = min(bw / self.nw, bh / self.nh)
        self.s = self.fit
        self.x = (bw - self.nw * self.s) / 2
        self.y = (bh - self.nh * self.s) / 2
        self._autofit = True
        self._changed()

    def zoom_to(self, s: float, cx: float | None = None, cy: float | None = None) -> None:
        if not self.loaded:
            return
        if cx is None or cy is None:
            cx, cy = self.width() / 2, self.height() / 2
        ns = max(min(self.fit, 1.0) * 0.5, min(8.0, s))
        self.x = cx - (cx - self.x) * (ns / self.s)
        self.y = cy - (cy - self.y) * (ns / self.s)
        self.s = ns
        self._autofit = abs(ns - self.fit) < 1e-9
        self._clamp()
        self._changed()

    def zoom_by(self, f: float, cx: float | None = None, cy: float | None = None) -> None:
        self.zoom_to(self.s * f, cx, cy)

    def pan(self, dx: float, dy: float) -> None:
        self.x += dx
        self.y += dy
        self._clamp()
        self.update()

    def _clamp(self) -> None:
        bw, bh = self.width(), self.height()
        iw, ih = self.nw * self.s, self.nh * self.s
        min_x, max_x = min(0, bw - iw) - bw / 3, max(0, bw - iw) + bw / 3
        min_y, max_y = min(0, bh - ih) - bh / 3, max(0, bh - ih) + bh / 3
        self.x = max(min_x, min(max_x, self.x))
        self.y = max(min_y, min(max_y, self.y))

    def _changed(self) -> None:
        if self._cache is None or abs(self._cache[1] - self.s) > 1e-9:
            self._rerender.start()
        self.zoomChanged.emit(self.s)
        self.update()

    def _render_cache(self) -> None:
        if not self.loaded:
            return
        dpr = self.devicePixelRatioF() or 1.0
        w, h = int(math.ceil(self.nw * self.s * dpr)), int(math.ceil(self.nh * self.s * dpr))
        if w <= 0 or h <= 0 or w * h > self.MAX_CACHE_PX:
            self._cache = None
            self.update()
            return
        pm = QtGui.QPixmap(w, h)
        pm.fill(Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing)
        self.renderer.render(p, QtCore.QRectF(0, 0, w, h))
        p.end()
        pm.setDevicePixelRatio(dpr)
        self._cache = (pm, self.s)
        self.update()

    # -- events ------------------------------------------------------------
    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._autofit:
            self.fit_view()
        else:
            self._clamp()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self.loaded and self._autofit:
            self.fit_view()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        r = QtCore.QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color("panel2"))
        p.drawRoundedRect(r, 8, 8)
        if self.loaded:
            target = QtCore.QRectF(self.x, self.y, self.nw * self.s, self.nh * self.s)
            p.save()
            clip = QtGui.QPainterPath()
            clip.addRoundedRect(r.adjusted(1, 1, -1, -1), 7, 7)
            p.setClipPath(clip)
            if self._cache is not None:
                pm, _scale = self._cache
                p.drawPixmap(target, pm, QtCore.QRectF(0, 0, pm.width(), pm.height()))
            else:
                self.renderer.render(p, target)
            p.restore()
        p.setPen(QtGui.QPen(color("accent") if self.hasFocus() else color("border"), 1.5 if self.hasFocus() else 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        p.end()

    def wheelEvent(self, e) -> None:
        if not self.loaded or not (self.hasFocus() or e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            e.ignore()
            return
        dy = e.angleDelta().y()
        if not dy:
            e.ignore()
            return
        pos = e.position()
        self.zoom_by(1.2 ** (1 if dy > 0 else -1), pos.x(), pos.y())
        e.accept()

    def mousePressEvent(self, e) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if self.loaded and e.button() == Qt.MouseButton.LeftButton:
            self._drag = (e.position(), self.x, self.y)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._drag is not None:
            p0, ox, oy = self._drag
            d = e.position() - p0
            self.x, self.y = ox + d.x(), oy + d.y()
            self._autofit = False
            self._clamp()
            self.update()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self._drag is not None:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor if self.loaded else Qt.CursorShape.ArrowCursor)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if not self.loaded:
            return
        if self.s > self.fit * 1.05:
            self.fit_view()
        else:
            pos = e.position()
            self.zoom_to(self.fit * 2.5, pos.x(), pos.y())

    def keyPressEvent(self, e) -> None:
        k = e.key()
        if not self.loaded:
            super().keyPressEvent(e)
            return
        if k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1.25)
        elif k in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            self.zoom_by(1 / 1.25)
        elif k == Qt.Key.Key_0:
            self.fit_view()
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 60
            dx = step if k == Qt.Key.Key_Left else -step if k == Qt.Key.Key_Right else 0
            dy = step if k == Qt.Key.Key_Up else -step if k == Qt.Key.Key_Down else 0
            self._autofit = False
            self.pan(dx, dy)
        else:
            super().keyPressEvent(e)
            return
        e.accept()

    def focusInEvent(self, e) -> None:
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        self.update()


__all__ = [
    "REPO_URL", "MONO_CSS", "esc", "plain", "rich", "mono_span", "safe_name", "num", "num_text", "pretty_json",
    "write_json", "read_json", "copy_text", "open_url", "open_local", "repo_root", "find_asset", "ink", "IconSet",
    "icon_button", "set_enabled", "badge", "confirm_with_option", "Switch", "ClickLabel", "LabeledSwitch", "Dot", "StatusIcon",
    "StepNumber", "ThemedSvg", "Combo", "IntSpin", "FloatSpin", "HistoryLineEdit", "FlowLayout", "Collapsible",
    "Disclosure", "KVGrid", "GridTable", "EmptyPanel", "SvgCanvas",
]
