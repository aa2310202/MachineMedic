# SPDX-License-Identifier: MIT
"""The application window: header (connect / status / units / theme), navigation, pages, alarm banner,
status bar and toasts."""
from __future__ import annotations

import asyncio
import os
import time
import traceback

from .. import APP_NAME, __version__
from ..device import Device
from ..links import BleLink, LinkError, SerialLink, list_serial_ports
from ..qt import Qt, QtCore, QtGui, QtWidgets
from ..units import DASH, fmt_bytes, fmt_vel, is_num
from . import icons, theme
from .base import AppContext, View
from .connect import BleDialog, PortDialog
from .theme import THEME
from .views import load_views
from .widgets import Banner, ToastHost, button, label

try:  # the simulator is optional at import time (development)
    from ..sim import SCENARIOS, SimLink
except Exception:  # pragma: no cover
    SCENARIOS, SimLink = [], None

MODE_NAME = {"idle": "Idle", "monitor": "Recording", "single": "Measuring", "stream": "Streaming", "bump": "Bump test",
             "baseline": "Learning baseline", "calibrate": "Calibrating", "selftest": "Self-test"}
LEVEL_TEXT = ["OK", "WATCH", "WARNING", "ALARM"]
LEVEL_VARIANT = ["info", "watch", "warn", "alarm"]


class _Dot(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(10, 10)
        self.state = "offline"
        THEME.changed.connect(self._repaint)

    def _repaint(self, *_args) -> None:
        self.update()

    def set_state(self, s: str) -> None:
        if s != self.state:
            self.state = s
            self.update()

    def paintEvent(self, _e) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        c = {"live": "ok", "stale": "watch", "reconnecting": "warn", "connecting": "accent"}.get(self.state, "muted")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.color(c))
        p.drawEllipse(QtCore.QRectF(1, 1, 8, 8))
        p.end()


class _ErrorView(View):
    def __init__(self, ctx, cls, err: str) -> None:
        super().__init__(ctx)
        self.view_id, self.title, self.icon, self.order = cls.view_id, cls.title, cls.icon, cls.order
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(label(f"The {cls.title} page failed to load.", "h2"))
        t = label(err, "mono", wrap=True, selectable=True)
        lay.addWidget(t)
        lay.addStretch(1)


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, store, start_view: str | None = None) -> None:
        super().__init__()
        self.store = store
        self.prefs = store.prefs
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(_app_icon())
        self.resize(1440, 900)
        self.setMinimumSize(1100, 680)
        self.ctx = AppContext(store, self)
        self.connecting: str | None = None
        self._closing_done = False
        self._banner_dismissed: tuple[int, str | None] | None = None
        self._last_live_at = 0.0
        self._rx_prev = (0, time.time())
        self._rx_rate = 0.0

        root = QtWidgets.QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_header())
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(0)
        body.setContentsMargins(0, 0, 0, 0)
        self.nav = QtWidgets.QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(236)       # "Automatic Diagnostic  [12]" (selected = semibold) fits, badge not elided
        self.nav.setIconSize(QtCore.QSize(18, 18))
        self.nav.currentRowChanged.connect(self._on_nav)
        body.addWidget(self.nav)
        content = QtWidgets.QVBoxLayout()
        content.setContentsMargins(20, 14, 20, 0)
        content.setSpacing(10)
        self.banner = Banner()
        content.addWidget(self.banner)
        self.banner.closed.connect(self._dismiss_banner)
        self.pages = QtWidgets.QStackedWidget()
        content.addWidget(self.pages, 1)
        body.addLayout(content, 1)
        outer.addLayout(body, 1)
        self._build_statusbar()
        self.toasts = ToastHost(root)
        self.ctx._toast = self.toasts.show
        self.ctx.navigateRequested.connect(self.navigate)
        self.ctx.badgeChanged.connect(self._set_badge)

        self.views: list[View] = []
        self._view_by_id: dict[str, int] = {}
        self._current: View | None = None
        self._load_views()

        store.deviceChanged.connect(lambda *_: self._render_connection())
        store.stateChanged.connect(lambda *_: self._render_connection())
        store.connected.connect(self._on_connected)
        store.disconnected.connect(self._on_disconnected)
        store.reconnecting.connect(self._on_reconnecting)
        store.live.connect(self._on_live)
        store.error.connect(lambda m: None)
        store.stream.connect(lambda *_: self._render_pill())
        store.autodiag.connect(self._on_autodiag)
        self.prefs.changed.connect(self._on_pref)
        THEME.changed.connect(self._on_theme)

        self._tick = QtCore.QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start(1000)
        self._install_shortcuts()
        self._render_connection()
        self._render_units_button()
        self._on_theme()
        self.navigate(start_view or self.prefs.get("nav.view") or "overview")

    # ------------------------------------------------------------ header ---
    def _build_header(self) -> QtWidgets.QWidget:
        h = QtWidgets.QFrame()
        h.setObjectName("header")
        h.setFixedHeight(56)
        lay = QtWidgets.QHBoxLayout(h)
        lay.setContentsMargins(16, 0, 14, 0)
        lay.setSpacing(10)
        self.logo = QtWidgets.QLabel()
        self.logo.setPixmap(_app_icon().pixmap(28, 28))
        lay.addWidget(self.logo)
        self.brand = QtWidgets.QLabel()
        self.brand.setObjectName("brand")
        lay.addWidget(self.brand)
        lay.addStretch(1)

        # disconnected: connect actions
        self.connect_box = QtWidgets.QWidget()
        cl = QtWidgets.QHBoxLayout(self.connect_box)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(6)
        self.btn_usb = button("USB", "primary", "usb", "Connect over USB (serial)", on_click=self.connect_usb)
        self.btn_ble = button("Bluetooth", None, "bluetooth", "Connect over Bluetooth LE", on_click=self.connect_ble)
        self.btn_demo = button("Demo", "ghost", "play", "Run the built-in simulator, no hardware needed",
                               on_click=lambda: self.connect_demo(None))
        self.demo_combo = QtWidgets.QComboBox()
        self.demo_combo.setToolTip("Demo scenario")
        for s in SCENARIOS:
            self.demo_combo.addItem(s["name"], s["id"])
        i = self.demo_combo.findData(self.prefs.get("demo.scenario"))
        if i >= 0:
            self.demo_combo.setCurrentIndex(i)
        self.demo_combo.currentIndexChanged.connect(self._on_demo_combo)
        for w in (self.btn_usb, self.btn_ble, self.btn_demo, self.demo_combo):
            cl.addWidget(w)
        if SimLink is None:
            self.btn_demo.setEnabled(False)
            self.demo_combo.setEnabled(False)
        lay.addWidget(self.connect_box)

        # connected: status pill + disconnect
        self.status_box = QtWidgets.QWidget()
        sl = QtWidgets.QHBoxLayout(self.status_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)
        self.pill = QtWidgets.QFrame()
        self.pill.setObjectName("pill")
        self.pill.setFixedHeight(32)
        pl = QtWidgets.QHBoxLayout(self.pill)
        pl.setContentsMargins(12, 0, 14, 0)
        pl.setSpacing(9)
        self.pill_dot = _Dot()
        self.pill_name = label("MachineMedic", "h3")
        self.pill_link = label("", "muted")
        self.pill_batt = label(DASH, "muted")
        self.pill_mode = label(DASH, "muted")
        for w in (self.pill_dot, self.pill_name, self.pill_link, self.pill_batt, self.pill_mode):
            pl.addWidget(w)
        sl.addWidget(self.pill)
        self.status_scenario = QtWidgets.QComboBox()
        for s in SCENARIOS:
            self.status_scenario.addItem(s["name"], s["id"])
        self.status_scenario.currentIndexChanged.connect(self._on_status_scenario)
        sl.addWidget(self.status_scenario)
        self.btn_disconnect = button("Disconnect", "sm", on_click=self.disconnect)
        sl.addWidget(self.btn_disconnect)
        lay.addWidget(self.status_box)

        self.btn_units = QtWidgets.QToolButton()
        self.btn_units.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_units.setToolTip("Display units")
        self.units_menu = QtWidgets.QMenu(self)
        self.btn_units.setMenu(self.units_menu)
        self._build_units_menu()
        lay.addWidget(self.btn_units)
        self.btn_theme = QtWidgets.QToolButton()
        self.btn_theme.setToolTip("Toggle light / dark theme (T)")
        self.btn_theme.clicked.connect(self.toggle_theme)
        lay.addWidget(self.btn_theme)
        return h

    def _build_units_menu(self) -> None:
        m = self.units_menu
        m.clear()
        groups = [("Velocity", "units.vel", ["mm/s", "in/s"]), ("Acceleration", "units.acc", ["g", "m/s²"]),
                  ("Temperature", "units.temp", ["°C", "°F"]), ("Frequency", "units.freq", ["Hz", "CPM", "Orders"])]
        for title, key, opts in groups:
            m.addSection(title)
            ag = QtGui.QActionGroup(m)
            ag.setExclusive(True)
            cur = self.prefs.get(key)
            for o in opts:
                a = m.addAction(o)
                a.setCheckable(True)
                a.setChecked(o == cur)
                a.triggered.connect(lambda _c=False, k=key, v=o: self.prefs.set(k, v))
                ag.addAction(a)

    def _render_units_button(self) -> None:
        u = self.prefs.units()
        self.btn_units.setText(f"{u['vel']} · {u['acc']} · {u['freq']}")

    def _on_pref(self, key: str, _v) -> None:
        if key.startswith("units."):
            self._render_units_button()
            self._build_units_menu()

    # --------------------------------------------------------- status bar ---
    def _build_statusbar(self) -> None:
        sb = QtWidgets.QStatusBar()
        self.setStatusBar(sb)
        self.sb_link = QtWidgets.QLabel("Not connected")
        self.sb_rate = QtWidgets.QLabel("")
        self.sb_frames = QtWidgets.QLabel("")
        self.sb_fw = QtWidgets.QLabel(f"{APP_NAME} Desktop {__version__}")
        sb.addWidget(self.sb_link, 1)
        sb.addPermanentWidget(self.sb_rate)
        sb.addPermanentWidget(self.sb_frames)
        sb.addPermanentWidget(self.sb_fw)

    def _on_tick(self) -> None:
        d = self.store.device
        if d is None:
            self.sb_rate.setText("")
            self.sb_frames.setText("")
            return
        st = d.stats
        now = time.time()
        b0, t0 = self._rx_prev
        dt = max(1e-3, now - t0)
        self._rx_rate = 0.6 * self._rx_rate + 0.4 * (st["rx_bytes"] - b0) / dt
        self._rx_prev = (st["rx_bytes"], now)
        self.sb_rate.setText(f"RX {fmt_bytes(self._rx_rate)}/s")
        gaps = st["seq_gaps"] + st["raw_gaps"]
        self.sb_frames.setText(f"{st['frames']:,} frames · {st['crc_errors']} CRC err · {gaps} gaps")
        self._render_pill()

    # -------------------------------------------------------------- views ---
    def _load_views(self) -> None:
        for cls in load_views():
            try:
                v = cls(self.ctx)
            except Exception:
                err = traceback.format_exc()
                traceback.print_exc()
                v = _ErrorView(self.ctx, cls, err)
            v.setObjectName("viewPage")
            if getattr(cls, "scrollable", True) and not isinstance(v, _ErrorView):
                sa = QtWidgets.QScrollArea()
                sa.setObjectName("viewScroll")
                sa.setWidgetResizable(True)
                sa.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
                sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                sa.setWidget(v)
                page = sa
            else:
                page = v
            self.pages.addWidget(page)
            self._view_by_id[cls.view_id] = len(self.views)
            self.views.append(v)
            it = QtWidgets.QListWidgetItem(cls.title)
            it.setData(Qt.ItemDataRole.UserRole, cls.view_id)
            it.setToolTip(cls.subtitle or cls.title)
            self.nav.addItem(it)
        self._refresh_nav_icons()

    def _refresh_nav_icons(self) -> None:
        muted, acc = theme.hex_color("text2"), theme.hex_color("accent")
        for i, v in enumerate(self.views):
            it = self.nav.item(i)
            it.setIcon(icons.icon(type(v).icon if not isinstance(v, _ErrorView) else v.icon, muted, 18, acc))

    def navigate(self, view_id: str) -> None:
        i = self._view_by_id.get(view_id)
        if i is None:
            i = 0 if self.views else None
        if i is None:
            return
        if self.nav.currentRow() != i:
            self.nav.setCurrentRow(i)
        else:
            self._on_nav(i)

    def _on_nav(self, i: int) -> None:
        if i < 0 or i >= len(self.views):
            return
        v = self.views[i]
        if self._current is v and v.is_shown:
            return
        if self._current is not None and self._current.is_shown:
            self._current.is_shown = False
            try:
                self._current.on_hide()
            except Exception:
                traceback.print_exc()
        self.pages.setCurrentIndex(i)
        self._current = v
        v.is_shown = True
        try:
            v.on_show()
        except Exception:
            traceback.print_exc()
        self.prefs.set("nav.view", type(v).view_id if not isinstance(v, _ErrorView) else v.view_id)
        self._update_title()

    def _set_badge(self, view_id: str, text: str, kind: str) -> None:
        i = self._view_by_id.get(view_id)
        if i is None:
            return
        v = self.views[i]
        title = type(v).title if not isinstance(v, _ErrorView) else v.title
        it = self.nav.item(i)
        it.setText(f"{title}  [{text}]" if text else title)
        if text and kind in ("alarm", "warn", "watch"):
            it.setForeground(theme.color({"warn": "warnInk", "watch": "watchInk"}.get(kind, "alarmInk")))
        else:
            it.setData(Qt.ItemDataRole.ForegroundRole, None)

    # ------------------------------------------------------------ connect ---
    def connect_usb(self) -> None:
        if self.connecting:
            return
        ports = list_serial_ports()
        arduinos = [p for p in ports if p.is_arduino]
        if len(arduinos) == 1:
            self._start_connect(SerialLink(arduinos[0].device))
            return
        dlg = PortDialog(self, self.prefs.get("connect.last_port") or "")
        dlg.chosen.connect(lambda p: self._start_connect(SerialLink(p.device)))
        dlg.finished.connect(dlg.deleteLater)
        dlg.open()

    def connect_ble(self) -> None:
        if self.connecting:
            return
        dlg = BleDialog(self, self.prefs.get("connect.last_ble") or "")
        dlg.chosen.connect(lambda d: self._start_connect(BleLink(d.address, d.name)))
        dlg.finished.connect(dlg.deleteLater)
        dlg.open()

    def connect_demo(self, scenario: str | None = None) -> None:
        if self.connecting or SimLink is None:
            return
        sc = scenario or self.demo_combo.currentData() or (SCENARIOS[0]["id"] if SCENARIOS else "healthy")
        self._start_connect(SimLink(sc))

    def _start_connect(self, link) -> None:
        self.connecting = link.kind
        self._render_connection()
        self.ctx.run(self._connect(link))

    async def _connect(self, link) -> None:
        try:
            old = self.store.device
            if old is not None:
                try:
                    await asyncio.wait_for(old.close(), 3.0)
                except Exception:
                    pass
            dev = Device(link)
            self.store.set_device(dev)
            try:
                await dev.open()
            except Exception as e:
                self.store.set_device(None)
                self.ctx.toast(_friendly_connect_error(link.kind, e), "error")
                return
            if link.kind == "serial":
                self.prefs.set("connect.last_port", getattr(link, "port", ""))
            elif link.kind == "ble":
                self.prefs.set("connect.last_ble", getattr(link, "address", ""))
            elif link.kind == "sim":
                self.prefs.set("demo.scenario", getattr(link, "scenario", ""))
            h = dev.hello or {}
            self.ctx.toast(f"Connected to {h.get('name', dev.name)} (firmware {h.get('fw', '?')})", "ok")
        finally:
            self.connecting = None
            self._render_connection()

    def disconnect(self) -> None:
        d = self.store.device
        if d is None:
            return
        self.ctx.run(d.close("user"))

    def _on_connected(self, info: dict) -> None:
        self._banner_dismissed = None
        if info.get("reconnected"):
            self.ctx.toast("Reconnected", "ok")
        self._render_connection()

    def _on_disconnected(self, reason: str) -> None:
        self.banner.hide()
        if reason and reason != "user":
            self.ctx.toast(f"Disconnected: {reason}", "warn")
        self._render_connection()

    def _on_reconnecting(self, info: dict) -> None:
        self._render_connection()
        if info.get("attempt") == 1:
            self.ctx.toast(f"Connection lost ({info.get('reason')}). Reconnecting ...", "warn")

    def _on_demo_combo(self, _i: int) -> None:
        self.prefs.set("demo.scenario", self.demo_combo.currentData())

    def _on_status_scenario(self, _i: int) -> None:
        d = self.store.device
        sid = self.status_scenario.currentData()
        if d is not None and d.kind == "sim" and sid and hasattr(d.link, "set_scenario") and d.link.scenario != sid:
            d.link.set_scenario(sid)
            self.prefs.set("demo.scenario", sid)
            self._banner_dismissed = None
            self.ctx.toast(f"Scenario: {self.status_scenario.currentText()}", "info")

    def _render_connection(self) -> None:
        d = self.store.device
        online = d is not None and d.state in ("connected", "reconnecting", "connecting") and not self.connecting
        self.connect_box.setVisible(not online)
        self.status_box.setVisible(online)
        for b, kind in ((self.btn_usb, "serial"), (self.btn_ble, "ble"), (self.btn_demo, "sim")):
            b.setEnabled(not self.connecting)
            b.setText({"serial": "USB", "ble": "Bluetooth", "sim": "Demo"}[kind] +
                      (" ..." if self.connecting == kind else ""))
        if SimLink is None:
            self.btn_demo.setEnabled(False)
        is_sim = d is not None and d.kind == "sim"
        self.status_scenario.setVisible(is_sim)
        if is_sim:
            self.status_scenario.blockSignals(True)
            i = self.status_scenario.findData(getattr(d.link, "scenario", ""))
            if i >= 0:
                self.status_scenario.setCurrentIndex(i)
            self.status_scenario.blockSignals(False)
        if d is None or d.state == "disconnected":
            self.sb_link.setText("Not connected. Use USB, Bluetooth or the Demo.")
        else:
            h = d.hello or {}
            kind = {"ble": "Bluetooth", "serial": "USB", "sim": "Simulator"}.get(d.kind, d.kind)
            self.sb_link.setText(f"{h.get('name', d.name)} · firmware {h.get('fw', '?')} · {kind} "
                                 f"· {d.link.describe()}")
        self._render_pill()

    def _render_pill(self) -> None:
        d = self.store.device
        if d is None:
            return
        live = d.live or {}
        hello = d.hello or {}
        stale = not self._last_live_at or time.time() - self._last_live_at > 6
        if d.state == "reconnecting":
            self.pill_dot.set_state("reconnecting")
        elif d.state == "connecting":
            self.pill_dot.set_state("connecting")
        else:
            self.pill_dot.set_state("stale" if stale else "live")
        self.pill_name.setText(hello.get("name") or ("Simulator" if d.kind == "sim" else "MachineMedic"))
        self.pill_link.setText({"ble": "BLE", "serial": "USB", "sim": "Demo"}.get(d.kind, d.kind))
        flags = live.get("flags") or {}
        if flags.get("usbPower") and not (is_num(live.get("battV")) and live["battV"] > 2.5):
            self.pill_batt.setText("USB power")
        elif is_num(live.get("battPct")) and live.get("battV"):
            self.pill_batt.setText(f"{live['battPct']} %")
        else:
            self.pill_batt.setText(DASH)
        if d.state == "reconnecting":
            m = "Reconnecting ..."
        elif d.state == "connecting":
            m = "Connecting ..."
        elif stale:
            m = (f"No data {time.time() - self._last_live_at:.0f} s" if self._last_live_at else "Waiting for data ...")
        else:
            m = MODE_NAME.get(live.get("modeName"), live.get("modeName") or "")
            if flags.get("hold"):
                m += " · Hold"
            if d.streaming:
                m = "Streaming " + "+".join(s.upper() for s in d.streaming.names)
            elif d.autodiag.get("supported"):
                # manual analysis is the normal state; say so when the device diagnoses by itself
                m = (m + " · Auto Diagnostic") if d.autodiag.get("on") else (m + " · Manual")
        self.pill_mode.setText(m or DASH)
        self.pill.setToolTip(f"{hello.get('name', '')} · firmware {hello.get('fw', '?')}")

    # ------------------------------------------------------------- banner ---
    def _on_live(self, live: dict) -> None:
        self._last_live_at = time.time()
        lvl = live.get("alarmLevel") if is_num(live.get("alarmLevel")) else 0
        lvl = max(0, min(3, int(lvl or 0)))
        d = self.store.device
        if d is not None and not d.diagnosing:
            lvl = 0                       # manual analysis: alarms belong to Automatic Diagnostic only
        self._update_title(lvl)
        if not lvl:
            self.banner.hide()
            self._banner_dismissed = None
            return
        fault = live.get("topFaultKey") if live.get("topFaultKey") not in (None, "none") else None
        if self._banner_dismissed and self._banner_dismissed[0] >= lvl and self._banner_dismissed[1] == fault:
            self.banner.hide()
            return
        name = _fault_name(fault) if fault else "Limit exceeded"
        parts = []
        if fault and is_num(live.get("topConf")):
            parts.append(f"{live['topConf']} % confidence")
        if live.get("isoZoneName"):
            parts.append(f"ISO zone {live['isoZoneName']}" +
                         (f" · {fmt_vel(live.get('velRms'), self.prefs.get('units.vel'))}" if is_num(live.get('velRms')) else ""))
        sep = " · "
        html = f"<b>{name}</b>" + (f"&nbsp;&nbsp;<span>{sep.join(parts)}</span>" if parts else "")
        actions = []
        cur = self._current
        if not (cur is not None and getattr(type(cur), "view_id", "") == "autodiag") and "autodiag" in self._view_by_id:
            actions.append(("View diagnosis", lambda: self.navigate("autodiag")))
        if (live.get("flags") or {}).get("alarmLatched"):
            actions.append(("Acknowledge", self._ack))
        self._banner_level = (lvl, fault)
        self.banner.show_message(html, LEVEL_VARIANT[lvl], LEVEL_TEXT[lvl], actions)

    def _on_autodiag(self, state: dict) -> None:
        if not state.get("on"):
            self.banner.hide()
            self._banner_dismissed = None
            self._update_title(0)
        self._render_pill()

    def _dismiss_banner(self) -> None:
        self._banner_dismissed = getattr(self, "_banner_level", None)

    def _ack(self) -> None:
        d = self.store.connected_device
        if d is not None:
            self.ctx.run(d.ack(), "Acknowledge failed", lambda _r: self.ctx.toast("Alarm acknowledged", "ok"))

    def _update_title(self, level: int | None = None) -> None:
        if level is not None:
            self._title_level = level
        lvl = getattr(self, "_title_level", 0)
        cur = self._current
        base = (f"{type(cur).title} · " if cur is not None and not isinstance(cur, _ErrorView) else "") + APP_NAME
        self.setWindowTitle((f"● {LEVEL_TEXT[lvl]} · " if lvl >= 2 else "") + base)

    # -------------------------------------------------------------- theme ---
    def toggle_theme(self) -> None:
        new = "light" if THEME.dark else "dark"
        self.prefs.set("theme", new)
        THEME.apply(new)

    def _on_theme(self, *_args) -> None:
        self.brand.setText(f"Machine<span style='color:{theme.hex_color('accent')}'>Medic</span>")
        self.btn_theme.setIcon(icons.icon("sun" if THEME.dark else "moon", theme.hex_color("text2"), 18))
        self._refresh_nav_icons()
        for v in self.views:
            try:
                v.on_theme()
            except Exception:
                traceback.print_exc()
        for b, name, var in ((self.btn_usb, "usb", "primary"), (self.btn_ble, "bluetooth", None), (self.btn_demo, "play", "ghost")):
            b.setIcon(icons.icon(name, theme.hex_color("accentInk" if var == "primary" else "text"), 16))

    # ---------------------------------------------------------- shortcuts ---
    def _install_shortcuts(self) -> None:
        for i in range(9):
            for seq in (str(i + 1), f"Ctrl+{i + 1}"):
                sc = QtGui.QShortcut(QtGui.QKeySequence(seq), self)
                sc.activated.connect(lambda k=i: self._goto_index(k))
        QtGui.QShortcut(QtGui.QKeySequence("T"), self).activated.connect(self.toggle_theme)
        QtGui.QShortcut(QtGui.QKeySequence("M"), self).activated.connect(self._measure_key)
        QtGui.QShortcut(QtGui.QKeySequence("F1"), self).activated.connect(lambda: self.navigate("help"))
        QtGui.QShortcut(QtGui.QKeySequence("?"), self).activated.connect(lambda: self.navigate("help"))

    def _goto_index(self, i: int) -> None:
        if 0 <= i < len(self.views):
            self.nav.setCurrentRow(i)

    def _measure_key(self) -> None:
        cur = self._current
        if cur is not None and hasattr(cur, "measure_shortcut"):     # e.g. the Test Bench records N seconds
            cur.measure_shortcut()
            return
        d = self.store.connected_device
        if d is not None:
            self.ctx.run(d.measure(), "Measure failed", lambda _r: self.ctx.toast("Measurement started", "info"))

    # ------------------------------------------------------------- close ---
    def closeEvent(self, e: QtGui.QCloseEvent) -> None:
        d = self.store.device
        if self._closing_done or d is None or not d.is_connected:
            self._closing_done = True
            for v in self.views:
                try:
                    v.on_hide()
                except Exception:
                    pass
            self.prefs.sync()
            e.accept()
            QtCore.QTimer.singleShot(0, QtWidgets.QApplication.quit)
            return
        e.ignore()

        async def _shutdown():
            try:
                await asyncio.wait_for(d.close("app closed"), 2.0)
            except Exception:
                pass
            self._closing_done = True
            self.close()

        asyncio.ensure_future(_shutdown())


def _fault_name(key: str) -> str:
    try:
        from .. import kb
        return kb.get(key)["name"]
    except Exception:
        return key.replace("_", " ").capitalize()


def _friendly_connect_error(kind: str, e: Exception) -> str:
    msg = str(e) or e.__class__.__name__
    if isinstance(e, LinkError):
        return msg
    if "No reply" in msg or "HELLO" in msg:
        return ("The board answered but not with the MachineMedic protocol. Is the MachineMedic firmware flashed? "
                "(" + msg + ")") if kind == "serial" else msg
    return f"Could not connect: {msg}"


_ICON: QtGui.QIcon | None = None


def _app_icon() -> QtGui.QIcon:
    """The MachineMedic logo (assets/logo.svg rendered), falling back to a drawn icon."""
    global _ICON
    if _ICON is not None:
        return _ICON
    from . import assets_path
    ic = QtGui.QIcon()
    for p in (assets_path("icon.ico"), assets_path("logo.svg")):
        if p and os.path.exists(p):
            ic = QtGui.QIcon(p)
            if not ic.isNull():
                break
    if ic.isNull():
        ic = icons.icon("vibration", "#4ba3ff", 64)
    _ICON = ic
    return ic
