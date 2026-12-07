# SPDX-License-Identifier: MIT
"""Colours, fonts and the Qt style sheet (dark default, light alternative).

Widgets read colours through :func:`color` and repaint on :attr:`THEME.changed`; plots restyle
themselves (see :mod:`mmdesk.ui.plots`).  Severity and ISO zones use ok / watch / warn / alarm colours and
are always named in text too, never by colour alone.
"""
from __future__ import annotations

import pyqtgraph as pg

from ..qt import QtCore, QtGui, QtWidgets, Signal

DARK = {
    "bg": "#0b0f14", "panel": "#141a21", "panel2": "#1b232c", "panel3": "#232d38", "border": "#263241",
    "borderStrong": "#35445a", "text": "#e6edf3", "text2": "#c2cdd8", "muted": "#8d9cad", "accent": "#4ba3ff",
    "accentInk": "#04172b", "accentSoft": "rgba(75,163,255,0.14)",
    "ok": "#0aac23", "watch": "#fbb315", "warn": "#f18a59", "alarm": "#dc3c3d",
    "okSoft": "rgba(10,172,35,0.16)", "watchSoft": "rgba(251,179,21,0.16)", "warnSoft": "rgba(241,138,89,0.16)",
    "alarmSoft": "rgba(220,60,61,0.18)", "okInk": "#3ed95a", "watchInk": "#fbb315", "warnInk": "#f6a07a",
    "alarmInk": "#ff7b7c", "zoneA": "#0aac23", "zoneB": "#9dc41c", "zoneC": "#f18a59", "zoneD": "#dc3c3d",
    "grid": "#222b35", "axis": "#3a4654",
    "series": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
    "heat": ["#141a21", "#0f3a73", "#1f6fd6", "#56b4ff", "#e8f4ff"],
}
LIGHT = {
    "bg": "#f3f5f8", "panel": "#ffffff", "panel2": "#f6f8fb", "panel3": "#eaeef3", "border": "#d8dfe7",
    "borderStrong": "#b9c4d0", "text": "#14202b", "text2": "#33414f", "muted": "#566475", "accent": "#0b63c5",
    "accentInk": "#ffffff", "accentSoft": "rgba(11,99,197,0.10)",
    "ok": "#0a8a1f", "watch": "#b07a00", "warn": "#c2571a", "alarm": "#c42a2b",
    "okSoft": "rgba(10,138,31,0.11)", "watchSoft": "rgba(176,122,0,0.13)", "warnSoft": "rgba(194,87,26,0.12)",
    "alarmSoft": "rgba(196,42,43,0.11)", "okInk": "#076d18", "watchInk": "#7d5700", "warnInk": "#9b420f",
    "alarmInk": "#a31f20", "zoneA": "#0a8a1f", "zoneB": "#7a9a10", "zoneC": "#d9742f", "zoneD": "#c42a2b",
    "grid": "#e3e8ee", "axis": "#aab6c3",
    "series": ["#1a6fd0", "#c8500f", "#008568", "#a06f00", "#c43474", "#0a8a1f", "#6a58d0", "#c9393a"],
    "heat": ["#ffffff", "#cfe4fb", "#5fa6ee", "#1f5fb8", "#0a2350"],
}
SEVERITY_NAMES = ["ok", "watch", "warn", "alarm"]
FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Cascadia Mono, Consolas"


class _Theme(QtCore.QObject):
    changed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.name = "dark"
        self.tokens = DARK

    @property
    def dark(self) -> bool:
        return self.name == "dark"

    def apply(self, name: str, app: QtWidgets.QApplication | None = None) -> None:
        self.name = "light" if name == "light" else "dark"
        self.tokens = LIGHT if self.name == "light" else DARK
        app = app or QtWidgets.QApplication.instance()
        pg.setConfigOptions(background=self.tokens["panel"], foreground=self.tokens["muted"], antialias=False)
        if app is not None:
            app.setPalette(self.palette())
            app.setStyleSheet(stylesheet(self.tokens))
        self.changed.emit(self.name)

    def palette(self) -> QtGui.QPalette:
        t = self.tokens
        p = QtGui.QPalette()
        R = QtGui.QPalette.ColorRole
        p.setColor(R.Window, QtGui.QColor(t["bg"]))
        p.setColor(R.WindowText, QtGui.QColor(t["text"]))
        p.setColor(R.Base, QtGui.QColor(t["panel2"]))
        p.setColor(R.AlternateBase, QtGui.QColor(t["panel3"]))
        p.setColor(R.Text, QtGui.QColor(t["text"]))
        p.setColor(R.Button, QtGui.QColor(t["panel2"]))
        p.setColor(R.ButtonText, QtGui.QColor(t["text"]))
        p.setColor(R.Highlight, QtGui.QColor(t["accent"]))
        p.setColor(R.HighlightedText, QtGui.QColor(t["accentInk"]))
        p.setColor(R.ToolTipBase, QtGui.QColor(t["panel3"]))
        p.setColor(R.ToolTipText, QtGui.QColor(t["text"]))
        p.setColor(R.PlaceholderText, QtGui.QColor(t["muted"]))
        p.setColor(R.Link, QtGui.QColor(t["accent"]))
        return p


THEME = _Theme()


def _rgba(s: str) -> QtGui.QColor:
    s = s.strip()
    if s.startswith("rgba"):
        parts = [x.strip() for x in s[s.index("(") + 1:s.rindex(")")].split(",")]
        r, g, b = (int(float(x)) for x in parts[:3])
        a = float(parts[3]) if len(parts) > 3 else 1.0
        return QtGui.QColor(r, g, b, int(round(a * 255)))
    return QtGui.QColor(s)


def color(name: str, alpha: float | None = None) -> QtGui.QColor:
    """Theme colour by token name (``accent``, ``muted``, ``ok`` ...) as a QColor."""
    c = _rgba(THEME.tokens.get(name, name))
    if alpha is not None:
        c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def hex_color(name: str) -> str:
    v = THEME.tokens.get(name, name)
    return v if isinstance(v, str) else str(v)


def series(i: int) -> QtGui.QColor:
    s = THEME.tokens["series"]
    return QtGui.QColor(s[int(i) % len(s)])


def series_hex(i: int) -> str:
    s = THEME.tokens["series"]
    return s[int(i) % len(s)]


def severity_name(level) -> str:
    try:
        return SEVERITY_NAMES[max(0, min(3, int(level)))]
    except (TypeError, ValueError):
        return "ok"


def severity_color(level, kind: str = "") -> QtGui.QColor:
    """kind: '' (main), 'Soft' (background tint) or 'Ink' (readable text on the tint)."""
    return color(severity_name(level) + kind)


def zone_color(zone) -> QtGui.QColor:
    if zone is None:
        return color("muted")
    if isinstance(zone, str):
        zone = "ABCD".find(zone.upper())
    return color("zone" + "ABCD"[max(0, min(3, int(zone)))]) if zone is not None and int(zone) >= 0 else color("muted")


def health_color(h) -> QtGui.QColor:
    try:
        h = float(h)
    except (TypeError, ValueError):
        return color("muted")
    return color("ok") if h >= 80 else color("watch") if h >= 60 else color("warn") if h >= 40 else color("alarm")


def mix(c1: QtGui.QColor, c2: QtGui.QColor, t: float) -> QtGui.QColor:
    t = max(0.0, min(1.0, t))
    return QtGui.QColor(int(c1.red() + (c2.red() - c1.red()) * t), int(c1.green() + (c2.green() - c1.green()) * t),
                        int(c1.blue() + (c2.blue() - c1.blue()) * t), int(c1.alpha() + (c2.alpha() - c1.alpha()) * t))


_CMAPS = {
    "inferno": [(0, 0, 4), (40, 11, 84), (101, 21, 110), (159, 42, 99), (212, 72, 66), (245, 125, 21),
                (250, 193, 39), (252, 255, 164)],
    "viridis": [(68, 1, 84), (70, 50, 127), (54, 92, 141), (39, 127, 142), (31, 161, 135), (74, 194, 109),
                (159, 218, 58), (253, 231, 37)],
    "gray": [(0, 0, 0), (255, 255, 255)],
}


def colormap(name: str = "inferno") -> pg.ColorMap:
    """pyqtgraph ColorMap; ``heat`` follows the theme (dark: navy -> white, light: white -> navy)."""
    if name == "heat":
        stops = [QtGui.QColor(c) for c in THEME.tokens["heat"]]
        cols = [(c.red(), c.green(), c.blue()) for c in stops]
    else:
        cols = _CMAPS.get(name, _CMAPS["inferno"])
    pos = [i / (len(cols) - 1) for i in range(len(cols))]
    return pg.ColorMap(pos, [tuple(c) + (255,) for c in cols])


def font(size: float = 10.0, weight: int | None = None, mono: bool = False) -> QtGui.QFont:
    f = QtGui.QFont(MONO_FAMILY.split(",")[0] if mono else FONT_FAMILY)
    f.setPointSizeF(size)
    if weight is not None:
        f.setWeight(QtGui.QFont.Weight(weight))
    return f


def set_role(w: QtWidgets.QWidget, role: str) -> QtWidgets.QWidget:
    """Style a widget by its ``role`` property (see :func:`stylesheet`) and re-polish it."""
    w.setProperty("role", role)
    st = w.style()
    st.unpolish(w)
    st.polish(w)
    return w


def set_variant(w: QtWidgets.QWidget, variant: str) -> QtWidgets.QWidget:
    """Buttons: ``primary``, ``ghost``, ``danger``, ``sm``; badges: ``ok``/``watch``/``warn``/``alarm``/``muted``/``accent``."""
    w.setProperty("variant", variant)
    st = w.style()
    st.unpolish(w)
    st.polish(w)
    return w


def _qss_images(t: dict) -> dict[str, str]:
    """Small SVGs the style sheet references (arrows, check mark), written once per colour to a cache dir."""
    import hashlib
    import os
    import tempfile
    d = os.path.join(tempfile.gettempdir(), "mmdesk-qss")
    os.makedirs(d, exist_ok=True)
    shapes = {
        "down": ('<path d="M3 5.5l5 5 5-5" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" '
                 'stroke-linejoin="round"/>', t["muted"]),
        "up": ('<path d="M3 10.5l5-5 5 5" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" '
               'stroke-linejoin="round"/>', t["muted"]),
        "check": ('<path d="M3.5 8.5l3 3 6-7" fill="none" stroke="{c}" stroke-width="2.2" stroke-linecap="round" '
                  'stroke-linejoin="round"/>', t["accentInk"]),
    }
    out = {}
    for name, (body, col) in shapes.items():
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">{body.format(c=col)}</svg>'
        h = hashlib.md5(svg.encode()).hexdigest()[:10]
        path = os.path.join(d, f"{name}-{h}.svg")
        if not os.path.exists(path):
            try:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(svg)
            except OSError:
                continue
        out[name] = path.replace("\\", "/")
    return out


def stylesheet(t: dict) -> str:
    img = _qss_images(t)
    arrow_down = f"image: url({img['down']}); width: 10px; height: 10px;" if "down" in img else ""
    arrow_up = f"image: url({img['up']}); width: 10px; height: 10px;" if "up" in img else ""
    check = f"image: url({img['check']});" if "check" in img else ""
    sev = ""
    for s in ("ok", "watch", "warn", "alarm"):
        sev += (f'QLabel[role="badge"][variant="{s}"] {{ background: {t[s + "Soft"]}; color: {t[s + "Ink"]}; '
                f'border: 1px solid {t[s]}; }}\n')
    return f"""
* {{ font-family: "{FONT_FAMILY}"; }}
QWidget {{ color: {t['text']}; font-size: 10pt; }}
QMainWindow, QDialog, QWidget#appRoot, QWidget#viewPage, QScrollArea#viewScroll > QWidget > QWidget {{ background: {t['bg']}; }}
QScrollArea {{ background: transparent; border: none; }}
QToolTip {{ background: {t['panel3']}; color: {t['text']}; border: 1px solid {t['borderStrong']}; padding: 4px 6px; }}

/* ---- header / nav ---- */
QFrame#header {{ background: {t['panel']}; border-bottom: 1px solid {t['border']}; }}
QLabel#brand {{ font-size: 13pt; font-weight: 700; }}
QListWidget#nav {{ background: {t['panel']}; border: none; border-right: 1px solid {t['border']}; padding: 8px 6px;
    outline: 0; font-size: 10.5pt; }}
QListWidget#nav::item {{ padding: 8px 10px; margin: 1px 2px; border-radius: 8px; color: {t['text2']}; }}
QListWidget#nav::item:hover {{ background: {t['panel2']}; }}
QListWidget#nav::item:selected {{ background: {t['accentSoft']}; color: {t['accent']}; font-weight: 600;
    border: 1px solid {t['border']}; }}
QFrame#pill {{ background: {t['panel2']}; border: 1px solid {t['border']}; border-radius: 15px; }}
QStatusBar {{ background: {t['panel']}; border-top: 1px solid {t['border']}; color: {t['muted']}; font-size: 9pt; }}
QStatusBar QLabel {{ color: {t['muted']}; font-size: 9pt; }}

/* ---- cards ---- */
QFrame#card {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QFrame#card QLabel {{ background: transparent; }}
QFrame#cardSoft {{ background: {t['panel2']}; border: 1px solid {t['border']}; border-radius: 8px; }}
QLabel[role="cardTitle"] {{ color: {t['muted']}; font-size: 8.5pt; font-weight: 700; letter-spacing: 0.6px; }}
QLabel[role="viewTitle"] {{ font-size: 16pt; font-weight: 700; }}
QLabel[role="viewSubtitle"] {{ color: {t['muted']}; font-size: 10pt; }}
QLabel[role="muted"] {{ color: {t['muted']}; }}
QLabel[role="small"] {{ color: {t['muted']}; font-size: 8.5pt; }}
QLabel[role="kpi"] {{ font-size: 20pt; font-weight: 700; }}
QLabel[role="kpiSmall"] {{ font-size: 14pt; font-weight: 700; }}
QLabel[role="kpiUnit"] {{ color: {t['muted']}; font-size: 10pt; }}
QLabel[role="h2"] {{ font-size: 12pt; font-weight: 700; }}
QLabel[role="h3"] {{ font-size: 10.5pt; font-weight: 700; }}
QLabel[role="mono"], QLineEdit[role="mono"], QPushButton[role="mono"] {{ font-family: "Cascadia Mono", Consolas, monospace; }}
QLabel[role="error"] {{ color: {t['alarmInk']}; }}
QLabel[role="ok"] {{ color: {t['okInk']}; }}
QLabel[role="link"] {{ color: {t['accent']}; }}
QLabel[role="badge"] {{ border-radius: 9px; padding: 1px 8px; font-size: 8.5pt; font-weight: 700;
    background: {t['panel3']}; color: {t['text2']}; border: 1px solid {t['borderStrong']}; }}
QLabel[role="badge"][variant="accent"] {{ background: {t['accentSoft']}; color: {t['accent']}; border: 1px solid {t['accent']}; }}
QLabel[role="badge"][variant="muted"] {{ background: {t['panel2']}; color: {t['muted']}; border: 1px solid {t['border']}; }}
{sev}
QLabel[role="chip"] {{ border-radius: 11px; padding: 2px 9px; font-size: 9pt; background: {t['panel2']};
    border: 1px solid {t['border']}; color: {t['muted']}; }}
QLabel[role="chip"][variant="on"] {{ color: {t['okInk']}; border: 1px solid {t['ok']}; background: {t['okSoft']}; }}
QLabel[role="chip"][variant="off"] {{ color: {t['muted']}; }}
QLabel[role="chip"][variant="missing"] {{ color: {t['alarmInk']}; border: 1px solid {t['alarm']}; background: {t['alarmSoft']}; }}
QFrame#banner {{ border-radius: 10px; border: 1px solid {t['alarm']}; background: {t['alarmSoft']}; }}
QFrame#banner[variant="warn"] {{ border: 1px solid {t['warn']}; background: {t['warnSoft']}; }}
QFrame#banner[variant="watch"] {{ border: 1px solid {t['watch']}; background: {t['watchSoft']}; }}
QFrame#banner[variant="info"] {{ border: 1px solid {t['accent']}; background: {t['accentSoft']}; }}
QFrame#banner QLabel {{ background: transparent; }}
QFrame#divider {{ background: {t['border']}; max-height: 1px; min-height: 1px; border: none; }}

/* ---- buttons ---- */
QPushButton, QToolButton {{ background: {t['panel2']}; color: {t['text']}; border: 1px solid {t['borderStrong']};
    border-radius: 7px; padding: 5px 12px; font-weight: 600; }}
QToolButton {{ padding: 4px 8px; }}
QPushButton:hover, QToolButton:hover {{ background: {t['panel3']}; border-color: {t['accent']}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {t['border']}; }}
QPushButton:checked, QToolButton:checked {{ background: {t['accentSoft']}; color: {t['accent']}; border-color: {t['accent']}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {t['muted']}; background: {t['panel']}; border-color: {t['border']}; }}
QPushButton[variant="primary"] {{ background: {t['accent']}; color: {t['accentInk']}; border: 1px solid {t['accent']}; }}
QPushButton[variant="primary"]:hover {{ background: {t['accent']}; border-color: {t['text']}; }}
QPushButton[variant="primary"]:disabled {{ background: {t['panel3']}; color: {t['muted']}; border-color: {t['border']}; }}
QPushButton[variant="ghost"], QToolButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; }}
QPushButton[variant="ghost"]:hover, QToolButton[variant="ghost"]:hover {{ background: {t['panel2']}; border-color: {t['border']}; }}
QPushButton[variant="danger"] {{ background: {t['alarmSoft']}; color: {t['alarmInk']}; border: 1px solid {t['alarm']}; }}
QPushButton[variant="danger"]:hover {{ background: {t['alarm']}; color: #ffffff; }}
QPushButton[variant="record"] {{ background: {t['alarmSoft']}; color: {t['alarmInk']}; border: 1px solid {t['alarm']}; }}
QPushButton[variant="record"]:checked {{ background: {t['alarm']}; color: #ffffff; }}
QPushButton[variant="danger"]:disabled, QPushButton[variant="record"]:disabled {{ color: {t['muted']};
    background: {t['panel']}; border-color: {t['border']}; }}
QPushButton[variant="sm"], QToolButton[variant="sm"] {{ padding: 2px 8px; font-size: 9pt; border-radius: 6px; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

/* ---- inputs ---- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QDateTimeEdit {{
    background: {t['panel2']}; color: {t['text']}; border: 1px solid {t['borderStrong']}; border-radius: 6px;
    padding: 4px 6px; selection-background-color: {t['accent']}; selection-color: {t['accentInk']}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {t['accent']}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {t['muted']}; background: {t['panel']}; }}
QComboBox {{ padding-right: 22px; }}
QComboBox::drop-down {{ border: none; width: 22px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ {arrow_down} }}
QComboBox QAbstractItemView {{ background: {t['panel2']}; color: {t['text']}; border: 1px solid {t['borderStrong']};
    selection-background-color: {t['accentSoft']}; selection-color: {t['accent']}; outline: 0; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 18px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 16px; border: none; background: transparent; subcontrol-origin: border; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ {arrow_up} }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ {arrow_down} }}
QPlainTextEdit#console {{ font-family: "Cascadia Mono", Consolas, monospace; font-size: 9.5pt; background: {t['bg']}; }}
QCheckBox, QRadioButton {{ spacing: 6px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; border: 1px solid {t['borderStrong']};
    background: {t['panel2']}; }}
QCheckBox::indicator {{ border-radius: 4px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; }}
QCheckBox::indicator:checked {{ {check} }}
QSlider::groove:horizontal {{ height: 4px; background: {t['panel3']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -6px 0; border-radius: 7px; background: {t['accent']}; }}
QProgressBar {{ background: {t['panel3']}; border: none; border-radius: 4px; height: 8px; text-align: center;
    color: {t['text']}; font-size: 8pt; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 4px; }}
QGroupBox {{ border: 1px solid {t['border']}; border-radius: 8px; margin-top: 14px; padding: 8px; background: {t['panel']}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {t['muted']}; font-weight: 700; }}

/* ---- tables, lists, tabs ---- */
QTableWidget, QTableView, QTreeWidget, QTreeView, QListWidget {{ background: {t['panel']}; alternate-background-color: {t['panel2']};
    border: 1px solid {t['border']}; border-radius: 8px; gridline-color: {t['border']};
    selection-background-color: {t['accentSoft']}; selection-color: {t['text']}; outline: 0; }}
QHeaderView::section {{ background: {t['panel2']}; color: {t['muted']}; border: none; border-bottom: 1px solid {t['border']};
    padding: 5px 6px; font-weight: 700; font-size: 9pt; }}
QTableCornerButton::section {{ background: {t['panel2']}; border: none; }}
QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 8px; top: -1px; background: {t['panel']}; }}
QTabBar::tab {{ background: transparent; color: {t['muted']}; padding: 6px 14px; border: none; border-bottom: 2px solid transparent;
    font-weight: 600; }}
QTabBar::tab:selected {{ color: {t['accent']}; border-bottom: 2px solid {t['accent']}; }}
QTabBar::tab:hover {{ color: {t['text']}; }}
QMenu {{ background: {t['panel2']}; border: 1px solid {t['borderStrong']}; padding: 4px; }}
QMenu::item {{ padding: 5px 22px 5px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['accentSoft']}; color: {t['accent']}; }}
QMenu::item:disabled {{ color: {t['muted']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 6px; }}
QSplitter::handle {{ background: {t['bg']}; }}
QSplitter::handle:hover {{ background: {t['accentSoft']}; }}

/* ---- scroll bars ---- */
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle {{ background: {t['panel3']}; border-radius: 5px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: {t['borderStrong']}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}

/* ---- toasts ---- */
QFrame#toast {{ background: {t['panel3']}; border: 1px solid {t['borderStrong']}; border-radius: 9px; }}
QFrame#toast[variant="ok"] {{ border-left: 4px solid {t['ok']}; }}
QFrame#toast[variant="warn"] {{ border-left: 4px solid {t['warn']}; }}
QFrame#toast[variant="error"] {{ border-left: 4px solid {t['alarm']}; }}
QFrame#toast[variant="info"] {{ border-left: 4px solid {t['accent']}; }}
QFrame#toast QLabel {{ background: transparent; }}
"""
