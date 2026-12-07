# SPDX-License-Identifier: MIT
"""Reusable widgets: cards, KPI tiles, badges, chips, gauges, health ring, confidence bars, toasts.

Colours come from :mod:`mmdesk.ui.theme`; painted widgets repaint on ``THEME.changed``.
"""
from __future__ import annotations

import math
from typing import Iterable

from ..qt import Qt, QtCore, QtGui, QtWidgets, Signal
from ..units import DASH, is_num
from . import icons, theme
from .theme import THEME, color


# ------------------------------------------------------------------ helpers ---
def label(text: str = "", role: str | None = None, wrap: bool = False, selectable: bool = False) -> QtWidgets.QLabel:
    lb = QtWidgets.QLabel(text)
    if role:
        theme.set_role(lb, role)
    if wrap:
        lb.setWordWrap(True)
    if selectable:
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lb


_ICON_TOKEN = {"primary": "accentInk", "danger": "alarmInk", "record": "alarmInk"}


class IconButton(QtWidgets.QPushButton):
    """QPushButton whose line icon is re-tinted when the theme changes (light icons on a light theme otherwise)."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self._icon_name: str | None = None
        self._icon_size = 16
        THEME.changed.connect(self._retint)

    def set_icon_name(self, name: str | None, size: int = 16) -> None:
        self._icon_name, self._icon_size = name, size
        self._retint()

    def _retint(self, *_args) -> None:
        if not self._icon_name:
            return
        tok = _ICON_TOKEN.get(str(self.property("variant") or ""), "text")
        self.setIcon(icons.icon(self._icon_name, theme.hex_color(tok), self._icon_size))
        self.setIconSize(QtCore.QSize(self._icon_size, self._icon_size))


class IconToolButton(QtWidgets.QToolButton):
    """QToolButton with a theme-following line icon (see :class:`IconButton`)."""

    def __init__(self) -> None:
        super().__init__()
        self._icon_name: str | None = None
        self._icon_size = 16
        self._icon_token = "text2"
        THEME.changed.connect(self._retint)

    def set_icon_name(self, name: str | None, size: int = 16, token: str = "text2") -> None:
        self._icon_name, self._icon_size, self._icon_token = name, size, token
        self._retint()

    def _retint(self, *_args) -> None:
        if self._icon_name:
            self.setIcon(icons.icon(self._icon_name, theme.hex_color(self._icon_token), self._icon_size))
            self.setIconSize(QtCore.QSize(self._icon_size, self._icon_size))


def button(text: str = "", variant: str | None = None, icon_name: str | None = None, tip: str = "",
           checkable: bool = False, on_click=None) -> IconButton:
    b = IconButton(text)
    if variant:
        theme.set_variant(b, variant)
    if icon_name:
        b.set_icon_name(icon_name)
    if tip:
        b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click is not None:
        b.clicked.connect(lambda *_: on_click())
    return b


def tool_button(icon_name: str, tip: str = "", on_click=None, checkable: bool = False, size: int = 16
                ) -> IconToolButton:
    b = IconToolButton()
    b.set_icon_name(icon_name, size)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setAutoRaise(True)
    theme.set_variant(b, "ghost")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click is not None:
        b.clicked.connect(lambda *_: on_click())
    return b


def hbox(*items, spacing: int = 8, margins=(0, 0, 0, 0), stretch_last: bool = False) -> QtWidgets.QHBoxLayout:
    lay = QtWidgets.QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        _add(lay, it)
    if stretch_last:
        lay.addStretch(1)
    return lay


def vbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QtWidgets.QVBoxLayout:
    lay = QtWidgets.QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for it in items:
        _add(lay, it)
    return lay


def _add(lay: QtWidgets.QBoxLayout, it) -> None:
    if it is None:
        return
    if it == "stretch":
        lay.addStretch(1)
    elif isinstance(it, int):
        lay.addSpacing(it)
    elif isinstance(it, QtWidgets.QLayout):
        lay.addLayout(it)
    else:
        lay.addWidget(it)


def divider() -> QtWidgets.QFrame:
    f = QtWidgets.QFrame()
    f.setObjectName("divider")
    f.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    return f


def combo(items: Iterable, current=None, on_change=None, min_width: int = 0) -> QtWidgets.QComboBox:
    """Combo box; ``items`` are labels or (label, data) pairs. ``on_change(data)``."""
    cb = QtWidgets.QComboBox()
    for it in items:
        if isinstance(it, (tuple, list)):
            cb.addItem(str(it[0]), it[1])
        else:
            cb.addItem(str(it), it)
    if current is not None:
        i = cb.findData(current)
        if i >= 0:
            cb.setCurrentIndex(i)
    if min_width:
        cb.setMinimumWidth(min_width)
    if on_change is not None:
        cb.currentIndexChanged.connect(lambda _i: on_change(cb.currentData()))
    return cb


def set_combo(cb: QtWidgets.QComboBox, data, block: bool = True) -> None:
    i = cb.findData(data)
    if i >= 0 and i != cb.currentIndex():
        if block:
            cb.blockSignals(True)
        cb.setCurrentIndex(i)
        if block:
            cb.blockSignals(False)


def scroll(widget: QtWidgets.QWidget) -> QtWidgets.QScrollArea:
    sa = QtWidgets.QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    sa.setWidget(widget)
    return sa


class _Repaint:
    """Mixin: repaint when the theme changes.  A bound method (not a lambda), so Qt drops the connection when the
    widget is deleted; a lambda would keep firing into the deleted C++ object."""

    def _repaint_on_theme(self, *_args) -> None:
        self.update()


# --------------------------------------------------------------------- card ---
class Card(QtWidgets.QFrame):
    """Panel with an optional upper-case title, right-aligned header widgets and a body layout (``card.body``)."""

    def __init__(self, title: str = "", parent: QtWidgets.QWidget | None = None, soft: bool = False,
                 margins: int = 14, spacing: int = 10) -> None:
        super().__init__(parent)
        self.setObjectName("cardSoft" if soft else "card")
        self._outer = QtWidgets.QVBoxLayout(self)
        self._outer.setContentsMargins(margins, margins - 2, margins, margins)
        self._outer.setSpacing(spacing)
        self.header = QtWidgets.QHBoxLayout()
        self.header.setSpacing(8)
        self.title_label = label(title.upper(), "cardTitle")
        self.header.addWidget(self.title_label)
        self.header.addStretch(1)
        self._outer.addLayout(self.header)
        if not title:
            self.title_label.hide()
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(spacing)
        self._outer.addLayout(self.body, 1)

    def set_title(self, title: str) -> None:
        self.title_label.setText(title.upper())
        self.title_label.setVisible(bool(title))

    def add_header_widget(self, w: QtWidgets.QWidget) -> QtWidgets.QWidget:
        self.header.addWidget(w)
        return w

    def add(self, item, stretch: int = 0):
        if isinstance(item, QtWidgets.QLayout):
            self.body.addLayout(item, stretch)
        else:
            self.body.addWidget(item, stretch)
        return item


class KpiTile(Card):
    """Card with a big value + unit and a muted subtitle (``set(value_text, unit, sub)``)."""

    def __init__(self, title: str, unit: str = "", sub: str = "", parent=None) -> None:
        super().__init__(title, parent, margins=14, spacing=2)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self.value = label(DASH, "kpi")
        self.unit = label(unit, "kpiUnit")
        row.addWidget(self.value, 0, Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.unit, 0, Qt.AlignmentFlag.AlignBottom)
        row.addStretch(1)
        self.body.addLayout(row)
        self.sub = label(sub, "small")
        self.sub.setWordWrap(True)
        self.body.addWidget(self.sub)
        self.body.addStretch(1)
        self.setMinimumHeight(96)

    def set(self, value: str | None = None, unit: str | None = None, sub: str | None = None,
            color_name: str | None = None) -> None:
        if value is not None:
            self.value.setText(value)
        if unit is not None:
            self.unit.setText(unit)
        if sub is not None:
            self.sub.setText(sub)
        self.value.setStyleSheet(f"color: {theme.hex_color(color_name)};" if color_name else "")


class Badge(QtWidgets.QLabel):
    """Pill label; ``set(text, variant)`` with variant ok/watch/warn/alarm/accent/muted."""

    def __init__(self, text: str = "", variant: str = "muted") -> None:
        super().__init__(text)
        theme.set_role(self, "badge")
        self.set(text, variant)

    def set(self, text: str | None = None, variant: str | None = None) -> None:
        if text is not None:
            self.setText(text)
            if not text:
                self.hide()
            elif self.parent() is not None:
                # never show() a parentless badge: Qt would open it as its own top-level window
                self.show()
        if variant is not None:
            theme.set_variant(self, variant)


def severity_badge(level, text: str | None = None) -> Badge:
    from ..units import SEVERITY_LABEL
    lv = max(0, min(3, int(level or 0)))
    return Badge(text or SEVERITY_LABEL[lv], theme.SEVERITY_NAMES[lv])


class Chip(QtWidgets.QLabel):
    """Sensor chip: ``set_state('on'|'off'|'missing')``."""

    def __init__(self, text: str, state: str = "off", tip: str = "") -> None:
        super().__init__(text)
        theme.set_role(self, "chip")
        self.set_state(state)
        if tip:
            self.setToolTip(tip)

    def set_state(self, state: str) -> None:
        theme.set_variant(self, state)


# ------------------------------------------------------------------- gauge ---
class Gauge(_Repaint, QtWidgets.QWidget):
    """Arc gauge (270 deg) with coloured zones, a value marker and centred text.

    ``set_zones([(upper_bound, color_token, label), ...])``, ``set_value(v, text, unit, sub)``."""

    def __init__(self, vmin: float = 0.0, vmax: float = 10.0, parent=None, log: bool = False) -> None:
        super().__init__(parent)
        self.vmin, self.vmax, self.log = vmin, vmax, log
        self.zones: list[tuple[float, str, str]] = []
        self.value: float | None = None
        self.text = DASH
        self.unit = ""
        self.sub = ""
        self.sub_color = "muted"
        self.setMinimumSize(180, 150)
        THEME.changed.connect(self._repaint_on_theme)

    def set_range(self, vmin: float, vmax: float) -> None:
        self.vmin, self.vmax = vmin, vmax
        self.update()

    def set_zones(self, zones: list[tuple[float, str, str]]) -> None:
        self.zones = list(zones)
        self.update()

    def set_value(self, v, text: str | None = None, unit: str | None = None, sub: str | None = None,
                  sub_color: str | None = None) -> None:
        self.value = float(v) if is_num(v) else None
        if text is not None:
            self.text = text
        if unit is not None:
            self.unit = unit
        if sub is not None:
            self.sub = sub
        if sub_color is not None:
            self.sub_color = sub_color
        self.update()

    def _frac(self, v: float) -> float:
        lo, hi = self.vmin, self.vmax
        if self.log:
            lo, hi, v = math.log10(max(lo, 1e-6)), math.log10(max(hi, 1e-6)), math.log10(max(v, 1e-6))
        return max(0.0, min(1.0, (v - lo) / (hi - lo) if hi > lo else 0.0))

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        side = min(w, h * 1.18)
        thick = max(8.0, side * 0.07)
        r = side / 2 - thick
        cx, cy = w / 2, h / 2 + side * 0.06
        rect = QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r)
        start, span = 225.0, -270.0
        # track
        pen = QtGui.QPen(color("panel3"), thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.drawArc(rect, int(start * 16), int(span * 16))
        # zones (dimmed) and the filled part up to the value
        prev = self.vmin
        for (upper, cname, _lbl) in self.zones:
            f0, f1 = self._frac(prev), self._frac(min(upper, self.vmax))
            if f1 > f0:
                c = color(cname)
                c.setAlphaF(0.35)
                pen = QtGui.QPen(c, thick * 0.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                p.drawArc(rect, int((start + span * f0) * 16), int(span * (f1 - f0) * 16))
            prev = upper
        if self.value is not None:
            fv = self._frac(self.value)
            vc = color("accent")
            for (upper, cname, _lbl) in self.zones:
                if self.value < upper:
                    vc = color(cname)
                    break
            else:
                if self.zones:
                    vc = color(self.zones[-1][1])
            pen = QtGui.QPen(vc, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect, int(start * 16), int(span * fv * 16))
            ang = math.radians(start + span * fv)
            mx, my = cx + r * math.cos(ang), cy - r * math.sin(ang)
            p.setPen(QtGui.QPen(color("panel"), 2))
            p.setBrush(QtGui.QBrush(color("text")))
            p.drawEllipse(QtCore.QPointF(mx, my), thick * 0.55, thick * 0.55)
        # boundary labels
        p.setPen(color("muted"))
        p.setFont(theme.font(7.5))
        prev = self.vmin
        for (upper, _c, _lbl) in self.zones[:-1]:
            fz = self._frac(upper)
            ang = math.radians(start + span * fz)
            tx, ty = cx + (r - thick * 1.6) * math.cos(ang), cy - (r - thick * 1.6) * math.sin(ang)
            s = f"{upper:g}"
            p.drawText(QtCore.QRectF(tx - 22, ty - 8, 44, 16), Qt.AlignmentFlag.AlignCenter, s)
        # centre text
        p.setPen(color("text"))
        p.setFont(theme.font(max(14.0, side * 0.12), 700))
        p.drawText(QtCore.QRectF(cx - r, cy - side * 0.16, 2 * r, side * 0.2), Qt.AlignmentFlag.AlignCenter, self.text)
        p.setPen(color("muted"))
        p.setFont(theme.font(max(8.0, side * 0.05)))
        p.drawText(QtCore.QRectF(cx - r, cy + side * 0.03, 2 * r, side * 0.08), Qt.AlignmentFlag.AlignCenter, self.unit)
        if self.sub:
            p.setPen(color(self.sub_color))
            p.setFont(theme.font(max(8.5, side * 0.055), 700))
            p.drawText(QtCore.QRectF(cx - r, cy + side * 0.11, 2 * r, side * 0.09), Qt.AlignmentFlag.AlignCenter, self.sub)
        p.end()


class HealthRing(_Repaint, QtWidgets.QWidget):
    """Ring 0..100 coloured by health (>= 80 ok, >= 60 watch, >= 40 warn, else alarm)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.value: float | None = None
        self.caption = ""
        self.setMinimumSize(150, 150)
        THEME.changed.connect(self._repaint_on_theme)

    def set_value(self, v, caption: str = "") -> None:
        self.value = float(v) if is_num(v) else None
        self.caption = caption
        self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        side = min(w, h)
        thick = max(8.0, side * 0.075)
        r = side / 2 - thick
        cx, cy = w / 2, h / 2
        rect = QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r)
        p.setPen(QtGui.QPen(color("panel3"), thick))
        p.drawEllipse(rect)
        if self.value is not None:
            c = theme.health_color(self.value)
            p.setPen(QtGui.QPen(c, thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(rect, 90 * 16, int(-360 * 16 * max(0.0, min(100.0, self.value)) / 100.0))
        p.setPen(color("text"))
        p.setFont(theme.font(max(14.0, side * 0.17), 700))
        txt = DASH if self.value is None else f"{self.value:.0f}"
        p.drawText(QtCore.QRectF(cx - r, cy - side * 0.16, 2 * r, side * 0.22), Qt.AlignmentFlag.AlignCenter, txt)
        p.setPen(color("muted"))
        p.setFont(theme.font(max(8.0, side * 0.055)))
        p.drawText(QtCore.QRectF(cx - r, cy + side * 0.06, 2 * r, side * 0.1), Qt.AlignmentFlag.AlignCenter,
                   self.caption or ("health %" if self.value is not None else "no data"))
        p.end()


class ConfidenceBar(_Repaint, QtWidgets.QWidget):
    """Thin horizontal bar 0..100 % in a severity colour."""

    def __init__(self, value: float = 0.0, level: int = 0, parent=None) -> None:
        super().__init__(parent)
        self.value = value
        self.level = level
        self.setFixedHeight(7)
        self.setMinimumWidth(60)
        THEME.changed.connect(self._repaint_on_theme)

    def set(self, value: float, level: int) -> None:
        self.value, self.level = value, level
        self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(0, 0, self.width(), self.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color("panel3"))
        p.drawRoundedRect(r, 3, 3)
        f = max(0.0, min(1.0, (self.value or 0) / 100.0))
        if f > 0:
            p.setBrush(theme.severity_color(self.level))
            p.drawRoundedRect(QtCore.QRectF(0, 0, self.width() * f, self.height()), 3, 3)
        p.end()


class Sparkline(_Repaint, QtWidgets.QWidget):
    """Tiny area chart of the last values (no axes)."""

    def __init__(self, parent=None, color_name: str = "accent") -> None:
        super().__init__(parent)
        self.values: list[float] = []
        self.color_name = color_name
        self.setMinimumHeight(40)
        THEME.changed.connect(self._repaint_on_theme)

    def set_values(self, values: Iterable) -> None:
        self.values = [float(v) for v in values if is_num(v)]
        self.update()

    def paintEvent(self, _e) -> None:
        v = self.values
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if len(v) < 2:
            p.setPen(color("muted"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "waiting for data")
            p.end()
            return
        lo, hi = min(v), max(v)
        if hi - lo < 1e-12:
            hi = lo + 1.0
        pad = 4
        pts = [QtCore.QPointF(pad + (w - 2 * pad) * i / (len(v) - 1), h - pad - (h - 2 * pad) * (x - lo) / (hi - lo))
               for i, x in enumerate(v)]
        path = QtGui.QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        fill = QtGui.QPainterPath(path)
        fill.lineTo(pts[-1].x(), h - pad)
        fill.lineTo(pts[0].x(), h - pad)
        fill.closeSubpath()
        c = color(self.color_name)
        fc = QtGui.QColor(c)
        fc.setAlphaF(0.15)
        p.fillPath(fill, fc)
        p.setPen(QtGui.QPen(c, 1.6))
        p.drawPath(path)
        p.setBrush(c)
        p.drawEllipse(pts[-1], 2.5, 2.5)
        p.end()


class LevelBar(_Repaint, QtWidgets.QWidget):
    """Horizontal meter with zone boundaries (e.g. dB(A) or per-axis velocity)."""

    def __init__(self, vmin: float = 0.0, vmax: float = 100.0, parent=None) -> None:
        super().__init__(parent)
        self.vmin, self.vmax = vmin, vmax
        self.value: float | None = None
        self.marks: list[tuple[float, str]] = []      # (value, color token)
        self.bar_color = "accent"
        self.setFixedHeight(12)
        THEME.changed.connect(self._repaint_on_theme)

    def set(self, value, bar_color: str | None = None, marks: list[tuple[float, str]] | None = None) -> None:
        self.value = float(value) if is_num(value) else None
        if bar_color:
            self.bar_color = bar_color
        if marks is not None:
            self.marks = marks
        self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color("panel3"))
        p.drawRoundedRect(QtCore.QRectF(0, 2, w, h - 4), 4, 4)
        span = (self.vmax - self.vmin) or 1.0
        if self.value is not None:
            f = max(0.0, min(1.0, (self.value - self.vmin) / span))
            p.setBrush(color(self.bar_color))
            p.drawRoundedRect(QtCore.QRectF(0, 2, w * f, h - 4), 4, 4)
        for v, cname in self.marks:
            x = w * max(0.0, min(1.0, (v - self.vmin) / span))
            p.setPen(QtGui.QPen(color(cname), 2))
            p.drawLine(QtCore.QPointF(x, 0), QtCore.QPointF(x, h))
        p.end()


# ------------------------------------------------------------------ banner ---
class Banner(QtWidgets.QFrame):
    """Alarm / notice banner: icon, badge, text, action buttons and a close button (``closable=False``: none, for
    notices that go away only when their cause does)."""

    closed = Signal()

    def __init__(self, parent=None, closable: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("banner")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 8, 8)
        lay.setSpacing(10)
        self.icon = QtWidgets.QLabel()
        self.badge = Badge("", "alarm")
        self.text = label("", None, wrap=True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.icon)
        lay.addWidget(self.badge)
        lay.addWidget(self.text, 1)
        self.actions = QtWidgets.QHBoxLayout()
        self.actions.setSpacing(6)
        lay.addLayout(self.actions)
        self.close_btn = tool_button("close", "Dismiss", self._close)
        lay.addWidget(self.close_btn)
        self.close_btn.setVisible(closable)
        self.hide()

    def show_message(self, html: str, variant: str = "alarm", badge: str = "", actions: list[tuple[str, object]] = ()
                     ) -> None:
        self.setProperty("variant", variant)
        self.style().unpolish(self)
        self.style().polish(self)
        tok = {"alarm": "alarm", "warn": "warn", "watch": "watch", "info": "accent"}.get(variant, "alarm")
        self.icon.setPixmap(icons.pixmap("alert", theme.hex_color(tok), 20))
        self.badge.set(badge, {"info": "accent"}.get(variant, variant))
        self.text.setText(html)
        while self.actions.count():
            it = self.actions.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for text, fn in actions:
            self.actions.addWidget(button(text, "sm", on_click=fn))
        self.show()

    def _close(self) -> None:
        self.hide()
        self.closed.emit()


# ------------------------------------------------------------------- toasts ---
class ToastHost(QtCore.QObject):
    """Stacked toasts in the bottom-right corner of ``parent`` (auto-hide after a few seconds)."""

    def __init__(self, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        self.parent_w = parent
        self.toasts: list[QtWidgets.QFrame] = []
        parent.installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.parent_w and ev.type() == QtCore.QEvent.Type.Resize:
            self._layout()
        return False

    def show(self, msg: str, kind: str = "info", ms: int | None = None) -> None:
        f = QtWidgets.QFrame(self.parent_w)
        f.setObjectName("toast")
        f.setProperty("variant", kind)
        lay = QtWidgets.QHBoxLayout(f)
        lay.setContentsMargins(12, 9, 6, 9)
        lb = QtWidgets.QLabel(msg)
        lb.setWordWrap(True)
        lb.setMaximumWidth(380)
        lay.addWidget(lb, 1)
        x = tool_button("close", "Dismiss", lambda: self._remove(f), size=12)
        lay.addWidget(x, 0, Qt.AlignmentFlag.AlignTop)
        f.adjustSize()
        f.show()
        f.raise_()
        self.toasts.append(f)
        while len(self.toasts) > 5:
            self._remove(self.toasts[0])
        self._layout()
        QtCore.QTimer.singleShot(ms if ms is not None else (7000 if kind == "error" else 4000), lambda: self._remove(f))

    def _remove(self, f: QtWidgets.QFrame) -> None:
        if f in self.toasts:
            self.toasts.remove(f)
            f.hide()
            f.deleteLater()
            self._layout()

    def _layout(self) -> None:
        pw, ph = self.parent_w.width(), self.parent_w.height()
        y = ph - 40
        for f in reversed(self.toasts):
            f.adjustSize()
            y -= f.height()
            f.move(pw - f.width() - 20, y)
            y -= 8


# ------------------------------------------------------------- view header ---
class ViewHeader(QtWidgets.QWidget):
    """Title + subtitle on the left, action widgets on the right."""

    def __init__(self, title: str, subtitle: str = "", parent=None) -> None:
        super().__init__(parent)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(10)
        self.title = label(title, "viewTitle")
        self.subtitle = label(subtitle, "viewSubtitle")
        lay.addWidget(self.title, 0, Qt.AlignmentFlag.AlignBaseline)
        lay.addWidget(self.subtitle, 0, Qt.AlignmentFlag.AlignBaseline)
        lay.addStretch(1)
        self.actions = QtWidgets.QHBoxLayout()
        self.actions.setSpacing(8)
        lay.addLayout(self.actions)

    def add(self, w: QtWidgets.QWidget) -> QtWidgets.QWidget:
        self.actions.addWidget(w)
        return w


class EmptyState(QtWidgets.QWidget):
    """Centred muted message (optionally with a button) for 'no data / not connected' states."""

    def __init__(self, text: str, button_text: str = "", on_click=None, parent=None) -> None:
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addStretch(1)
        self.text = label(text, "muted", wrap=True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.text)
        if button_text:
            b = button(button_text, "primary", on_click=on_click)
            row = QtWidgets.QHBoxLayout()
            row.addStretch(1)
            row.addWidget(b)
            row.addStretch(1)
            lay.addLayout(row)
        lay.addStretch(1)
