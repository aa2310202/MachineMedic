# SPDX-License-Identifier: MIT
"""Device page (order 100): everything about the unit itself.

* HELLO information: name, unit id, board and revision, firmware and build, protocol, link and MTU, Bluetooth
  address, storage, log capacity, raw streaming capability, mode, active profile, uptime, captures, power;
  the Bluetooth name (``name`` command, applies after a reboot) and a snapshot export of everything the app knows;
* sensors: present / enabled / details (ADXL345 bus, IMU chip, environment chips, external mic plugged, battery)
  with enable switches (writes ``<sensor>.en``);
* link and clock: transport, live packet rate, last packet, device clock, the app's link statistics
  (``Device.stats``) and the device's own (``stats`` command); "Sync clock now" (``time``);
* self-test: the checklist follows the ``selftest`` events; copyable report;
* console: device text and JSON answers (syntax coloured), command line with history (Up / Down, kept in the
  preferences), quick commands, events, copy, clear; risky commands ask first;
* the wiring diagram (``assets/wiring-diagram.svg``) with zoom and pan;
* danger zone: reboot, bootloader (DFU), deep sleep, factory reset (typed confirmation).

The console sends plain lines with ``Device.send_raw`` (no request id); the device answers with JSON frames without
an ``id``.  Answers to the app's own requests carry an id and are hidden unless "All JSON" is ticked.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import time
from collections import deque
from typing import Any

from ... import __version__
from ...device import DeviceError, to_json
from ...qt import QT_LIB, Qt, QtCore, QtGui, QtWidgets
from ...units import DASH, file_stamp, fmt_bytes, fmt_duration, fmt_int, is_num
from .. import theme
from ..base import View
from ..theme import color
from ..widgets import Card, Chip, ViewHeader, button, divider, label
from ._kit_c import (MONO_CSS, Dot, FlowLayout, HistoryLineEdit, IconSet, KVGrid, StatusIcon, SvgCanvas, Switch,
                     badge, copy_text, find_asset, icon_button, num, open_local, plain, pretty_json, safe_name,
                     set_enabled)

SCROLLBACK = 2000                  # console lines kept
HISTORY_MAX = 60                   # console history entries kept in the preferences
WIRING_FILE = "wiring-diagram.svg"

SENSORS = [
    {"id": "adxl", "bit": 0, "name": "ADXL345", "role": "external accelerometer on the nut", "key": "adxl.en"},
    {"id": "imu", "bit": 1, "name": "Onboard IMU", "role": "internal accelerometer, tilt", "key": "imu.en"},
    {"id": "pdm", "bit": 2, "name": "Onboard mic", "role": "PDM microphone", "key": "pdm.en"},
    {"id": "xmic", "bit": 3, "name": "External mic", "role": "KY-037 mic module", "key": "xmic.en"},
    {"id": "env", "bit": 4, "name": "Environment", "role": "temperature, humidity, pressure", "key": "env.en"},
    {"id": "batt", "bit": 5, "name": "Battery", "role": "Li-ion monitor", "key": None},
]

ST_BADGE = {"pass": "ok", "fail": "alarm", "warn": "warn", "running": "watch", "skip": "muted", "pending": "muted"}

QUICK = ["help", "info", "version", "status", "get all", "log count", "baseline status", "cal status", "measure",
         "stats"]
RISKY = [
    (re.compile(r"^(mode\s+text|@text|text)\b", re.I),
     "This switches the link to text mode: the app stops receiving data until you reconnect."),
    (re.compile(r"^plot\b(?!\s+off)", re.I), "Serial Plotter output is meant for text mode and disturbs the app's link."),
    (re.compile(r"^stream\s+\w+\s+csv\b", re.I), "CSV streaming is a text-mode feature; use the Test Bench instead."),
    (re.compile(r"^(reboot|dfu|sleep)\b", re.I), "The device will disconnect."),
    (re.compile(r"^(defaults|factory)\b", re.I), "All settings will be reset to their defaults."),
    (re.compile(r"^log\s+clear\b", re.I), "The trend log will be erased."),
]
_JSON_RE = re.compile(r'("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?')
_CONSOLE_INK = {None: "text", "cmd": "accent", "err": "alarmInk", "info": "muted", "event": "watchInk"}
_JSON_SERIES = {"key": 0, "str": 2, "num": 3, "lit": 4}
_STAT_NAMES = {"host": "host attached", "ready": "ready", "connected": "connected", "subscribed": "subscribed",
               "mtu": "MTU", "chunk": "chunk", "pending": "pending", "dropped": "dropped",
               "streamDropped": "stream dropped"}


def link_name(d) -> str:
    k = getattr(d, "kind", "") or ""
    return {"ble": "Bluetooth LE", "serial": "USB (serial)", "sim": "Simulator"}.get(k, k or DASH)


# =========================================================== small widgets ===
class _SensorTile(QtWidgets.QFrame):
    def __init__(self, spec: dict, on_toggle) -> None:
        super().__init__()
        self.setObjectName("cardSoft")
        self.spec = spec
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(10, 10, 12, 10)
        lay.setSpacing(8)
        self.dot = Dot("muted")
        lay.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignTop)
        txt = QtWidgets.QVBoxLayout()
        txt.setSpacing(3)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        self.name = plain(spec["name"], "h3")
        self.chip = Chip("unknown", "off")
        top.addWidget(self.name)
        top.addWidget(self.chip)
        top.addStretch(1)
        txt.addLayout(top)
        self.det = plain(spec["role"], "small", wrap=True)
        txt.addWidget(self.det)
        lay.addLayout(txt, 1)
        self.switch: Switch | None = None
        if spec.get("key"):
            self.switch = Switch(False, f"Enable / disable {spec['name']}")
            self.switch.clicked.connect(lambda on: on_toggle(spec, self.switch, bool(on)))
            lay.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignTop)


class _StRow(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 7, 0, 7)
        lay.setSpacing(10)
        self.icon = StatusIcon()
        self.name = plain("", None)
        self.name.setMinimumWidth(100)
        self.detail = plain("", "muted", wrap=True)
        self.badge = badge("", "muted")
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.name, 0)
        lay.addWidget(self.detail, 1)
        lay.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.top_line = False

    def set(self, status: str, name: str, detail: str, show_badge: bool = True) -> None:
        self.icon.set_status(status)
        self.name.setText(name)
        self.detail.setText(detail)
        if show_badge:
            self.badge.set(status, ST_BADGE.get(status, "muted"))
        else:
            self.badge.setVisible(False)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self.top_line:
            p = QtGui.QPainter(self)
            p.setPen(QtGui.QPen(color("border"), 1))
            p.drawLine(0, 0, self.width(), 0)
            p.end()


# ==================================================================== view ===
class DeviceView(View):
    view_id, title, subtitle, icon, order = ("device", "Device", "The unit itself: info, sensors, self-test, console",
                                             "device", 100)
    scrollable = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.prefs = ctx.prefs
        self._icons = IconSet()
        self.live_times: deque = deque(maxlen=60)
        self.last_live: dict | None = None
        self.selftest: dict = {"items": [], "done": False, "running": False, "started": 0.0}
        hist = self.prefs.get("console.history", [])
        self.history: list[str] = [str(x) for x in hist][-HISTORY_MAX:] if isinstance(hist, list) else []
        self.partial = ""
        self.entries: deque = deque(maxlen=SCROLLBACK)
        self.dev_stats: dict | None = None
        self._render_at = 0.0
        self._wiring_loaded = False
        self._wiring_path: str | None = None
        self._expect: dict[str, float] = {}           # "hello"/"live" frame the console asked for -> time
        self._fmts: dict[str, QtGui.QTextCharFormat] = {}
        self._build()

        self._partial_timer = QtCore.QTimer(self)
        self._partial_timer.setSingleShot(True)
        self._partial_timer.timeout.connect(self._flush_partial)
        self._link_timer = QtCore.QTimer(self)
        self._link_timer.setInterval(1000)
        self._link_timer.timeout.connect(self._on_link_tick)

        st = self.store
        st.deviceChanged.connect(self._on_device_changed)
        st.connected.connect(self._on_connected)
        st.disconnected.connect(self._on_disconnected)
        st.stateChanged.connect(lambda *_: self._render_controls())
        st.hello.connect(self._on_hello)
        st.settings.connect(self._on_settings)
        st.live.connect(self._on_live)
        st.deviceEvent.connect(self._on_event)
        st.text.connect(self._on_text)
        st.json.connect(self._on_json)
        st.error.connect(lambda m: self.print_line(f"error: {m}", "err"))
        self.render_all()

    # ------------------------------------------------------------- build ---
    def _build(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 16)
        root.setSpacing(12)
        self.header = ViewHeader(self.title, self.subtitle)
        self.btn_snapshot = icon_button(self._icons, "Export snapshot", "download", "ghost",
                                        "Save everything the app knows about the device (info, settings, live values, "
                                        "spectra, statistics) as a JSON file", self._snapshot_clicked)
        self.header.add(self.btn_snapshot)
        root.addWidget(self.header)

        g1 = QtWidgets.QGridLayout()
        g1.setHorizontalSpacing(12)
        g1.setVerticalSpacing(12)
        g1.setColumnStretch(0, 1)
        g1.setColumnStretch(1, 1)
        g1.addWidget(self._build_info(), 0, 0)
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(12)
        right.addWidget(self._build_sensors())
        right.addWidget(self._build_link())
        right.addStretch(1)
        g1.addLayout(right, 0, 1)
        root.addLayout(g1)

        g2 = QtWidgets.QGridLayout()
        g2.setHorizontalSpacing(12)
        g2.setColumnStretch(0, 1)
        g2.setColumnStretch(1, 1)
        g2.addWidget(self._build_selftest(), 0, 0)
        g2.addWidget(self._build_console(), 0, 1)
        root.addLayout(g2)
        root.addWidget(self._build_wiring())
        root.addWidget(self._build_danger())
        root.addStretch(1)

    # -- info ----------------------------------------------------------------
    def _build_info(self) -> QtWidgets.QWidget:
        c = Card("Device")
        self.info_empty = QtWidgets.QWidget()
        el = QtWidgets.QVBoxLayout(self.info_empty)
        el.setContentsMargins(0, 6, 0, 6)
        el.addWidget(plain("Not connected.", "h3"))
        el.addWidget(plain("Connect over USB or Bluetooth, or start the demo, to see the device details.", "muted",
                           wrap=True))
        c.add(self.info_empty)
        self.info = KVGrid()
        c.add(self.info)
        c.add(divider())
        c.add(plain("Bluetooth name", "h3"))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.setMaxLength(15)
        self.name_edit.setPlaceholderText("automatic (MachineMedic-XXXX)")
        self.name_edit.setAccessibleName("Bluetooth name")
        self.name_edit.returnPressed.connect(self._set_name_clicked)
        self.btn_name = button("Set name", None, tip="Send the 'name' command; the device advertises the new name "
                               "after a reboot", on_click=self._set_name_clicked)
        row.addWidget(self.name_edit, 1)
        row.addWidget(self.btn_name)
        c.add(row)
        c.add(plain("The name the device advertises over Bluetooth (at most 15 characters, empty = MachineMedic-XXXX "
                    "from the chip ID). It takes effect after a reboot.", "small", wrap=True))
        c.body.addStretch(1)
        return c

    # -- sensors ---------------------------------------------------------------
    def _build_sensors(self) -> QtWidgets.QWidget:
        c = Card("Sensors")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self.tiles: list[_SensorTile] = []
        for i, s in enumerate(SENSORS):
            t = _SensorTile(s, self._toggle_sensor)
            grid.addWidget(t, i // 2, i % 2)
            self.tiles.append(t)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        c.add(grid)
        c.add(plain("Switching a sensor off removes it from captures and from the diagnosis (its faults become "
                    "\"not assessable\"). The change is saved like any other setting.", "muted", wrap=True))
        return c

    # -- link & clock ----------------------------------------------------------
    def _build_link(self) -> QtWidgets.QWidget:
        c = Card("Link & clock")
        self.link_kv = KVGrid()
        c.add(self.link_kv)
        c.add(plain("Link statistics", "h3"))
        self.stats_kv = KVGrid()
        c.add(self.stats_kv)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self.btn_sync = button("Sync clock now", None, tip="Send the computer's time to the device (time)",
                               on_click=self._sync_clicked)
        self.btn_stats = button("Read device statistics", "ghost", tip="Ask the device for its side of the link "
                                "(stats: queued and dropped frames)", on_click=self._stats_clicked)
        row.addWidget(self.btn_sync)
        row.addWidget(self.btn_stats)
        row.addStretch(1)
        c.add(row)
        c.add(plain("The app sets the clock on every connect; log records then carry real dates.", "small", wrap=True))
        return c

    # -- self-test -------------------------------------------------------------
    def _build_selftest(self) -> QtWidgets.QWidget:
        c = Card("Self-test")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self.btn_st = icon_button(self._icons, "Run self-test", "play", "primary",
                                  "Check every part of the device (selftest)", self.run_selftest)
        self.btn_st_copy = icon_button(self._icons, "Copy report", "copy", "ghost",
                                       "Copy the result list as text", self._copy_selftest)
        self.st_summary = plain("", "muted", wrap=True)
        row.addWidget(self.btn_st)
        row.addWidget(self.btn_st_copy)
        row.addWidget(self.st_summary, 1)
        c.add(row)
        self.st_empty = plain("Checks the display, ADXL345 (ID + datasheet self-test), IMU, microphones, environmental "
                              "sensors, battery, encoder and storage. Takes a few seconds; follow any prompts on the "
                              "screen of the device (e.g. turn the encoder).", "muted", wrap=True)
        c.add(self.st_empty)
        self.st_list = QtWidgets.QWidget()
        self.st_layout = QtWidgets.QVBoxLayout(self.st_list)
        self.st_layout.setContentsMargins(0, 0, 0, 0)
        self.st_layout.setSpacing(0)
        self.st_rows: list[_StRow] = []
        c.add(self.st_list)
        c.body.addStretch(1)
        return c

    # -- console -----------------------------------------------------------------
    def _build_console(self) -> QtWidgets.QWidget:
        c = Card("Console")
        self.out = QtWidgets.QPlainTextEdit()
        self.out.setObjectName("console")
        self.out.setReadOnly(True)
        self.out.setMaximumBlockCount(SCROLLBACK * 4)
        self.out.setMinimumHeight(320)
        self.out.setWordWrapMode(QtGui.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.out.setAccessibleName("Console output")
        c.add(self.out, 1)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self.cmd = HistoryLineEdit(self.history)
        self.cmd.setPlaceholderText("Command, e.g.  get adxl.odr   (↑↓ history)")
        self.cmd.setMaxLength(190)
        self.cmd.setStyleSheet(MONO_CSS)
        self.cmd.setAccessibleName("Console command")
        self.cmd.submitted.connect(lambda _t: self.send_console())
        self.btn_send = button("Send", "primary", tip="Send the line to the device (Enter)", on_click=self.send_console)
        row.addWidget(self.cmd, 1)
        row.addWidget(self.btn_send)
        c.add(row)
        quick_w = QtWidgets.QWidget()
        flow = FlowLayout(quick_w, 6, 6)
        self.quick_buttons = []
        for q in QUICK:
            b = button(q, "sm", tip=f'Send "{q}"', on_click=lambda q=q: self._quick(q))
            b.setStyleSheet(MONO_CSS)
            flow.addWidget(b)
            self.quick_buttons.append(b)
        c.add(quick_w)
        opts = QtWidgets.QHBoxLayout()
        opts.setSpacing(14)
        self.opt_events = QtWidgets.QCheckBox("Show events")
        self.opt_events.setChecked(bool(self.prefs.get("console.events", False)))
        self.opt_events.toggled.connect(lambda on: self.prefs.set("console.events", bool(on)))
        self.opt_json = QtWidgets.QCheckBox("All JSON")
        self.opt_json.setToolTip("Also show the answers to the app's own requests")
        self.opt_json.setChecked(bool(self.prefs.get("console.allJson", False)))
        self.opt_json.toggled.connect(lambda on: self.prefs.set("console.allJson", bool(on)))
        opts.addWidget(self.opt_events)
        opts.addWidget(self.opt_json)
        opts.addStretch(1)
        opts.addWidget(icon_button(self._icons, "Copy", "copy", "ghost", "Copy the console text", self._copy_console))
        opts.addWidget(icon_button(self._icons, "Clear", "trash", "ghost", "Clear the console", self.clear_console))
        c.add(opts)
        return c

    # -- wiring --------------------------------------------------------------------
    def _build_wiring(self) -> QtWidgets.QWidget:
        c = Card("Wiring diagram")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self.canvas = SvgCanvas()
        self.canvas.setMinimumHeight(520)
        self.zoom_label = label("–", "chip")
        self.zoom_label.setMinimumWidth(64)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b_out = button("−", "ghost", tip="Zoom out (-)", on_click=lambda: self.canvas.zoom_by(1 / 1.25))
        b_in = button("+", "ghost", tip="Zoom in (+)", on_click=lambda: self.canvas.zoom_by(1.25))
        b_fit = button("Fit", "ghost", tip="Fit to the window (0)", on_click=self.canvas.fit_view)
        b_one = button("1:1", "ghost", tip="Actual size", on_click=lambda: self.canvas.zoom_to(1.0))
        self.btn_w_open = icon_button(self._icons, "Open full size", "expand", "ghost",
                                      "Open the SVG with the default program", self._open_wiring)
        self.btn_w_save = icon_button(self._icons, "Save SVG…", "download", "ghost", "Save a copy of the diagram",
                                      self._save_wiring)
        for w in (b_out, self.zoom_label, b_in, b_fit, b_one):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.btn_w_open)
        row.addWidget(self.btn_w_save)
        c.add(row)
        self.wiring_missing = QtWidgets.QWidget()
        ml = QtWidgets.QVBoxLayout(self.wiring_missing)
        ml.setContentsMargins(0, 20, 0, 20)
        t1 = plain("Wiring diagram not found", "h3")
        t1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t2 = plain("Expected at desktop/assets/wiring-diagram.svg (a copy of hardware/wiring-diagram.svg). See "
                   "hardware/README.md and docs/bring-up.md in the repository, or BoardConfig.h for the pin map.",
                   "muted", wrap=True)
        t2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ml.addWidget(t1)
        ml.addWidget(t2)
        self.wiring_missing.hide()
        c.add(self.wiring_missing)
        c.add(self.canvas)
        self.canvas.zoomChanged.connect(lambda s: self.zoom_label.setText(f"{round(s * 100)} %"))
        c.add(plain("Check every connection against this diagram before powering up. All Nano I/O is 3.3 V only. Pin "
                    "assignments are defined in firmware/MachineMedic/src/config/BoardConfig.h. Click the diagram, "
                    "then use the wheel (or Ctrl + wheel) to zoom, drag to pan, double-click to zoom in / fit, "
                    "+ − 0 and the arrow keys.", "muted", wrap=True))
        return c

    # -- danger zone -----------------------------------------------------------------
    def _build_danger(self) -> QtWidgets.QWidget:
        c = Card("Danger zone")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 1)
        rows = [
            ("Reboot", "Restart the firmware. Settings are saved first; the link drops (over USB the app reconnects "
             "by itself).", "Reboot…", self._reboot_clicked),
            ("Bootloader (firmware update)", "Restart into the bootloader so new firmware can be flashed with the "
             "Arduino IDE or arduino-cli. The board re-appears as a different USB device (PID 0x005A) until it is "
             "flashed or reset.", "Bootloader…", self._dfu_clicked),
            ("Deep sleep", "Power down (System OFF, a few µA). Press the encoder button to wake the device.", "Sleep…",
             self._sleep_clicked),
            ("Factory reset", "Restore every setting, all four machine profiles and the calibration to their defaults, "
             "erase the trend log and the learned baseline, then reboot. This cannot be undone - export the settings "
             "first.", "Factory reset…", self._toggle_factory),
        ]
        self.danger_buttons = []
        for i, (title, text, btn_text, fn) in enumerate(rows):
            box = QtWidgets.QVBoxLayout()
            box.setSpacing(2)
            box.addWidget(plain(title, "h3"))
            box.addWidget(plain(text, "muted", wrap=True))
            b = button(btn_text, "danger", on_click=fn)
            self.danger_buttons.append(b)
            grid.addLayout(box, i * 2, 0)
            grid.addWidget(b, i * 2, 1, Qt.AlignmentFlag.AlignVCenter)
            if i < len(rows) - 1:
                grid.addWidget(divider(), i * 2 + 1, 0, 1, 2)
        c.add(grid)
        self.fr_box = QtWidgets.QWidget()
        fl = QtWidgets.QHBoxLayout(self.fr_box)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(8)
        self.fr_input = QtWidgets.QLineEdit()
        self.fr_input.setPlaceholderText("type RESET")
        self.fr_input.setMaximumWidth(220)
        self.fr_input.setAccessibleName("Type RESET to confirm the factory reset")
        self.fr_input.textChanged.connect(lambda *_: self._render_controls())
        self.fr_go = button("Erase and reset", "danger", on_click=self._factory_go)
        fr_cancel = button("Cancel", "ghost", on_click=self._factory_cancel)
        fl.addWidget(self.fr_input)
        fl.addWidget(self.fr_go)
        fl.addWidget(fr_cancel)
        fl.addStretch(1)
        self.fr_box.hide()
        c.add(self.fr_box)
        return c

    # ---------------------------------------------------------- lifecycle ---
    def on_show(self) -> None:
        self._load_wiring()
        d = self.store.device
        if not self.selftest["items"] and d is not None and isinstance(getattr(d, "selftest_event", None), dict):
            self._apply_selftest_event(d.selftest_event, quiet=True)
        self.render_all()
        self._link_timer.start()

    def on_hide(self) -> None:
        self._link_timer.stop()

    def on_theme(self) -> None:
        self._icons.refresh()
        self._fmts.clear()
        self._rerender_console()

    def _on_link_tick(self) -> None:
        if self.is_shown:
            self._render_link()

    # ------------------------------------------------------------ helpers ---
    @property
    def online(self) -> bool:
        d = self.store.device
        return d is not None and d.is_connected

    def _setting_raw(self, key: str) -> str | None:
        d = self.store.device
        s = getattr(d, "settings", None) if d is not None else None
        v = s.get(key) if s else None
        return None if v is None else str(v)

    def render_all(self) -> None:
        self._render_info()
        self._render_sensors()
        self._render_link()
        self._render_selftest()
        self._render_controls()

    def _render_controls(self) -> None:
        on = self.online
        self.btn_send.setEnabled(on)
        self.cmd.setEnabled(on)
        for b in self.quick_buttons:
            b.setEnabled(on)
        for b in self.danger_buttons:
            set_enabled(b, on, "danger")
        set_enabled(self.fr_go, on and self.fr_input.text().strip() == "RESET", "danger")
        self.fr_input.setEnabled(on)
        self.btn_sync.setEnabled(on)
        self.btn_stats.setEnabled(on)
        self.btn_name.setEnabled(on)
        self.name_edit.setEnabled(on)
        self.btn_snapshot.setEnabled(self.store.device is not None and self.store.device.hello is not None)
        self.btn_st.setEnabled(on and not self.selftest["running"])

    # --------------------------------------------------------------- info ---
    def _render_info(self) -> None:
        d = self.store.device
        hello = (d.hello if d is not None else None) or None
        show = bool(d is not None and d.is_connected and hello)
        self.info_empty.setVisible(not show)
        self.info.setVisible(show)
        if not show:
            return
        live = d.live or self.last_live or {}
        rev = hello.get("rev")
        proto = hello.get("proto")
        proto_ok = proto is None or num(proto) == 1
        storage = hello.get("storage")
        log_cap = hello.get("logCap")
        n_set = hello.get("settings")
        smax = hello.get("streamMax")
        profiles = hello.get("profiles") if isinstance(hello.get("profiles"), list) else []
        act = live.get("activeProfile") if is_num(live.get("activeProfile")) else hello.get("active")
        act_name = self._setting_raw("m.name") or (profiles[int(act)] if is_num(act) and 0 <= int(act) < len(profiles)
                                                     else None)
        up = live.get("uptimeS") if is_num(live.get("uptimeS")) else hello.get("uptime")
        batt_v = live.get("battV")
        batt = (f"{batt_v:.2f} V" + (f" · {live['battPct']} %" if is_num(live.get("battPct")) else "")
                if is_num(batt_v) and batt_v > 0.5 else None)
        usb = (live.get("flags") or {}).get("usbPower")
        power = " · ".join(x for x in (batt, "USB powered" if usb else None) if x) or None
        mtu = hello.get("mtu")
        rows = [
            ("Name", hello.get("name")),
            ("Unit ID", hello.get("id")),
            ("Board", " · ".join(str(x) for x in (hello.get("board"), f"Rev{rev}" if rev else None) if x)),
            ("Firmware", hello.get("fw"), f"built {hello['build']}" if hello.get("build") else None),
            ("Protocol", f"v{proto}" if proto is not None else None, None,
             None if proto_ok else ("app speaks v1", "warn")),
            ("Link", link_name(d), f"MTU {mtu} B" if mtu else None),
            ("Address", hello.get("addr")),
            ("Storage", "RAM only - settings are not kept after power-off" if storage is False
             else ("internal flash" if storage else None), None,
             ("check flash layout", "warn") if storage is False else None),
            ("Log capacity", fmt_int(log_cap, "records") if is_num(log_cap) else None),
            ("Settings", f"{fmt_int(n_set)} entries in the registry" if is_num(n_set) else None),
            ("Raw streaming", (f"up to {int(smax)} sensors at once" if is_num(smax) and smax > 1
                               else "one sensor at a time")),
            ("Mode", live.get("modeName") or hello.get("mode")),
            ("Active profile", f"{int(act) + 1} · {act_name or f'Machine {int(act) + 1}'}" if is_num(act) else None),
            ("Uptime", fmt_duration(up) if is_num(up) else None),
            ("Captures", fmt_int(live.get("captureCount")) if is_num(live.get("captureCount")) else None),
            ("Power", power),
        ]
        self.info.set_rows(rows)
        if not self.name_edit.hasFocus() and not self.name_edit.isModified():
            raw = self._setting_raw("ble.name")
            self.name_edit.setText(raw if raw is not None else "")
        desc = d.schema_by_key.get("ble.name") if d is not None else None
        mx = num((desc or {}).get("max"))
        self.name_edit.setMaxLength(int(mx) if mx and mx > 0 else 15)

    # ------------------------------------------------------------ sensors ---
    def _sensor_state(self, s: dict) -> tuple[bool | None, bool | None, list[str]]:
        d = self.store.device
        hello = (d.hello if d is not None else None) or {}
        sensors = hello.get("sensors") if isinstance(hello.get("sensors"), dict) else {}
        info = sensors.get(s["id"]) if isinstance(sensors.get(s["id"]), dict) else {}
        live = (d.live if d is not None else None) or self.last_live
        present, enabled = info.get("present"), info.get("enabled")
        if live and is_num(live.get("sensorsPresent")):
            present = bool(int(live["sensorsPresent"]) & (1 << s["bit"]))
        if live and is_num(live.get("sensorsEnabled")):
            enabled = bool(int(live["sensorsEnabled"]) & (1 << s["bit"]))
        raw = self._setting_raw(s["key"]) if s.get("key") else None
        if raw is not None:
            enabled = raw in ("1", "true")
        det: list[str] = []
        if s["id"] == "adxl" and info.get("bus"):
            det.append(f"bus {info['bus']}")
        if s["id"] == "imu" and info.get("chip"):
            det.append(str(info["chip"]))
        if s["id"] == "env" and info.get("chips"):
            det.append(str(info["chips"]))
        if s["id"] == "xmic":
            plugged = (live.get("flags") or {}).get("xmicPlugged") if live else info.get("plugged")
            if plugged is not None:
                det.append("connected" if plugged else "not found")
        if s["id"] == "batt" and live and is_num(live.get("battV")):
            det.append(f"{live['battV']:.2f} V" if live["battV"] > 0.5 else "switched off / USB")
        pres = True if present else False if present is False else None
        return pres, enabled, det

    def _render_sensors(self) -> None:
        on = self.online
        for t in self.tiles:
            s = t.spec
            present, enabled, det = self._sensor_state(s) if on else (None, None, [])
            if not on:
                tok, text, chip = "muted", "unknown", "off"
            elif present is False:
                tok, text, chip = "alarm", "not found", "missing"
            elif enabled is False:
                tok, text, chip = "watch", "disabled", "off"
            else:
                tok, text, chip = "ok", "active", "on"
            t.dot.set_token(tok)
            t.chip.setText(text)
            t.chip.set_state(chip)
            t.det.setText(" · ".join([s["role"], *det]))
            if t.switch is not None:
                t.switch.blockSignals(True)
                t.switch.setChecked(bool(on and enabled is not False and present is not False))
                t.switch.blockSignals(False)
                if not t.switch.property("busy"):
                    t.switch.setEnabled(bool(on and present is not False))

    def _toggle_sensor(self, s: dict, sw: Switch, on: bool) -> None:
        d = self.connected_device
        if d is None:
            sw.setChecked(not on)
            return
        sw.setProperty("busy", True)
        sw.setEnabled(False)
        self.run(self._set_sensor(d, s, sw, on))

    async def _set_sensor(self, d, s: dict, sw: Switch, on: bool) -> None:
        try:
            r = await d.set(s["key"], "1" if on else "0")
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
            self.toast(f"{s['name']} {'enabled' if on else 'disabled'}", "ok")
        except Exception as e:  # noqa: BLE001
            sw.blockSignals(True)
            sw.setChecked(not on)
            sw.blockSignals(False)
            self.toast(f"Could not change {s['name']}: {e}", "error")
        finally:
            sw.setProperty("busy", False)
            sw.setEnabled(True)
            self._render_sensors()

    # --------------------------------------------------------- link/clock ---
    def _render_link(self) -> None:
        d = self.store.device
        on = self.online
        if not on:
            self.link_kv.set_rows([("Transport", "not connected")])
            self.stats_kv.set_rows(self._stats_rows(d) if d is not None and d.stats.get("frames") else
                                   [("Received", None)])
            return
        hello = d.hello or {}
        now = time.time()
        times = [t for t in self.live_times if now - t < 15]
        rate = (len(times) - 1) / (times[-1] - times[0]) if len(times) >= 2 and times[-1] > times[0] else None
        set_ms = num(self._setting_raw("ble.live"))
        live_txt = (f"{rate:.{2 if rate < 2 else 1}f} /s" + (f"  (ble.live {int(set_ms)} ms)" if set_ms else "")
                    if rate else "waiting…")
        last = self.live_times[-1] if self.live_times else None
        live = d.live or self.last_live
        synced = (live.get("flags") or {}).get("timeSynced") if live else None
        try:
            where = d.link.describe()
        except Exception:  # noqa: BLE001
            where = ""
        rows = [
            ("Transport", link_name(d), where if where and where != link_name(d) else None),
            ("MTU", f"{hello['mtu']} bytes" if hello.get("mtu") else None),
            ("Live updates", live_txt),
            ("Last packet", f"{now - last:.1f} s ago" if last else None),
            ("Device clock", "unknown" if synced is None else "synchronised" if synced
             else "not set (records use time since boot)"),
            ("This computer", time.strftime("%Y-%m-%d %H:%M:%S")),
        ]
        self.link_kv.set_rows(rows)
        self.stats_kv.set_rows(self._stats_rows(d))

    def _stats_rows(self, d) -> list[tuple]:
        st = d.stats
        now = time.time()
        gaps = st.get("raw_gaps") or 0
        by = st.get("raw_gaps_by_sensor") or {}
        rows = [
            ("Received", f"{fmt_bytes(st.get('rx_bytes'))} · {fmt_int(st.get('frames'))} frames"),
            ("Sent", f"{fmt_bytes(st.get('tx_bytes'))} · {fmt_int(st.get('commands'))} commands"),
            ("Errors", f"{fmt_int(st.get('crc_errors'))} CRC · {fmt_int(st.get('seq_gaps'))} frame gaps · "
                       f"{fmt_int(st.get('timeouts'))} timeouts"),
            ("Raw stream", f"{fmt_int(st.get('raw_chunks'))} chunks · {fmt_int(gaps)} lost"
             + (" (" + ", ".join(f"{k} {v}" for k, v in by.items()) + ")" if by else "")),
            ("Connected for", fmt_duration(now - st["connected_at"]) if is_num(st.get("connected_at")) else None),
            ("Last frame", f"{now - st['last_frame_at']:.1f} s ago" if is_num(st.get("last_frame_at")) else None),
        ]
        ds = self.dev_stats
        if isinstance(ds, dict):
            for side, title in (("usb", "Device · USB"), ("ble", "Device · Bluetooth")):
                v = ds.get(side)
                if isinstance(v, dict):
                    rows.append((title, self._fmt_side(v)))
        return rows

    @staticmethod
    def _fmt_side(v: dict) -> str:
        parts = []
        for k, x in v.items():
            name = _STAT_NAMES.get(k, k)
            if isinstance(x, bool):
                parts.append(name if x else f"not {name}" if k != "host" else "no host")
            else:
                parts.append(f"{name} {x}")
        return " · ".join(parts) or DASH

    def _sync_clicked(self) -> None:
        d = self.connected_device
        if d is not None:
            self.run(self._sync(d), "Time sync failed")

    async def _sync(self, d) -> None:
        r = await d.set_time()
        if isinstance(r, dict) and r.get("ok") is False:
            raise DeviceError(r.get("err") or "rejected")
        self.toast("Device clock synchronised", "ok")
        self._render_link()

    def _stats_clicked(self) -> None:
        d = self.connected_device
        if d is not None:
            self.run(self.read_device_stats(d), "Statistics failed")

    async def read_device_stats(self, d=None) -> dict | None:
        d = d or self.connected_device
        if d is None:
            return None
        r = await d.stats_cmd()
        if isinstance(r, dict) and r.get("ok") is False:
            raise DeviceError(r.get("err") or "rejected")
        self.dev_stats = r if isinstance(r, dict) else None
        self._render_link()
        return self.dev_stats

    # ------------------------------------------------------------ BLE name ---
    def _set_name_clicked(self) -> None:
        d = self.connected_device
        if d is None:
            return
        text = self.name_edit.text().strip()
        if any(not (32 <= ord(ch) < 127) for ch in text) or '"' in text:
            self.toast("Use plain ASCII letters, digits and punctuation (no quotes) for the Bluetooth name", "warn")
            return
        self.run(self._set_name(d, text), "Rename failed")

    async def _set_name(self, d, text: str) -> None:
        r = await d.set_name(text if text else '""')
        if isinstance(r, dict) and r.get("ok") is False:
            raise DeviceError(r.get("err") or "rejected")
        self.name_edit.setModified(False)
        try:
            await d.refresh_settings()            # ble.name in every view
        except Exception:  # noqa: BLE001
            pass
        name = (r or {}).get("name") or text or "automatic"
        needs_reboot = bool((r or {}).get("reboot", True))
        self.toast(f"Bluetooth name set to {name}" + (" - used after a reboot" if needs_reboot else ""), "ok")
        if needs_reboot and await self.ctx.ask("The new Bluetooth name is used after a restart. Reboot the device "
                                               "now?", "Reboot to apply", "Reboot now"):
            await d.reboot()
            self.toast("Rebooting…", "info")

    # ------------------------------------------------------------ self-test ---
    def run_selftest(self) -> None:
        d = self.connected_device
        if d is None or self.selftest["running"]:
            return
        self.selftest = {"items": [], "done": False, "running": True, "started": time.time()}
        self._render_selftest()
        self._render_controls()
        self.run(self._selftest(d))

    async def _selftest(self, d) -> None:
        try:
            r = await d.selftest()
            if isinstance(r, dict) and r.get("ok") is False:
                raise DeviceError(r.get("err") or "rejected")
        except Exception as e:  # noqa: BLE001
            self.selftest["running"] = False
            self.toast(f"Self-test could not start: {e}", "error")
            self._render_selftest()
            self._render_controls()

    def _apply_selftest_event(self, e: dict, quiet: bool = False) -> None:
        items = e.get("items")
        if isinstance(items, list):
            self.selftest["items"] = [{
                "name": str(it.get("name") if it.get("name") is not None else "?"),
                "status": str(it.get("status") if it.get("status") is not None else "pending").lower(),
                "detail": "" if it.get("detail") is None else str(it.get("detail")),
            } for it in items if isinstance(it, dict)]
        self.selftest["done"] = bool(e.get("done"))
        self.selftest["running"] = not e.get("done")
        if e.get("done") and not quiet and not self.is_shown:
            s = self._summary()
            self.toast(f"Self-test finished: {s['pass']} passed, {s['warn']} warnings, {s['fail']} failed",
                       "error" if s["fail"] else "warn" if s["warn"] else "ok")
        self._render_selftest()
        self._render_controls()

    def _summary(self) -> dict:
        c = {"pass": 0, "fail": 0, "warn": 0, "skip": 0, "other": 0}
        for it in self.selftest["items"]:
            c[it["status"] if it["status"] in c else "other"] += 1
        return c

    def _st_row(self, i: int) -> _StRow:
        while len(self.st_rows) <= i:
            r = _StRow()
            self.st_layout.addWidget(r)
            self.st_rows.append(r)
        return self.st_rows[i]

    def _render_selftest(self) -> None:
        st = self.selftest
        items = st["items"]
        self.btn_st.setText("Running…" if st["running"] else "Run self-test")
        self.btn_st_copy.setEnabled(bool(items))
        self.st_empty.setVisible(not items and not st["running"])
        n = 0
        for it in items:
            r = self._st_row(n)
            r.set(it["status"], it["name"], it["detail"])
            r.top_line = n > 0
            r.setVisible(True)
            r.update()
            n += 1
        if st["running"] and not items:
            r = self._st_row(n)
            r.set("running", "Starting…", "", show_badge=False)
            r.top_line = False
            r.setVisible(True)
            n += 1
        for r in self.st_rows[n:]:
            r.setVisible(False)
            r.icon.set_status("pending")
        s = self._summary()
        self.st_summary.setText("" if not items else
                                f"{s['pass']} passed · {s['warn']} warning{'' if s['warn'] == 1 else 's'} · "
                                f"{s['fail']} failed" + ("" if st["done"] else " · running"))

    def selftest_report(self) -> str:
        d = self.store.device
        hello = (d.hello if d is not None else None) or {}
        lines = [f"MachineMedic self-test - {time.strftime('%Y-%m-%dT%H:%M:%S%z')}",
                 f"{hello.get('name', '?')} fw {hello.get('fw', '?')} proto {hello.get('proto', '?')} "
                 f"{hello.get('board', '')} rev {hello.get('rev', '?')} link {getattr(d, 'kind', '?')}", ""]
        for it in self.selftest["items"]:
            lines.append(f"{it['status'].upper():<7} {it['name']:<14} {it['detail']}")
        return "\n".join(lines)

    def _copy_selftest(self) -> None:
        text = self.selftest_report()
        if copy_text(text):
            self.toast("Self-test report copied", "ok")
        else:
            self.print_line(text, "info")
            self.toast("Clipboard unavailable - report printed to the console", "warn")

    # -------------------------------------------------------------- console ---
    def _fmt(self, kind: str | None) -> QtGui.QTextCharFormat:
        f = self._fmts.get(kind or "")
        if f is None:
            f = QtGui.QTextCharFormat()
            if kind in ("key", "str", "num", "lit"):
                f.setForeground(theme.series(_JSON_SERIES[kind]))
            else:
                f.setForeground(color(_CONSOLE_INK.get(kind, "text")))
            if kind == "info":
                f.setFontItalic(True)
            self._fmts[kind or ""] = f
        return f

    def _at_bottom(self) -> bool:
        sb = self.out.verticalScrollBar()
        return sb.maximum() - sb.value() <= 2

    def _write(self, entry: tuple) -> None:
        kind, payload, prefix = entry
        doc = self.out.document()
        cur = QtGui.QTextCursor(doc)
        cur.movePosition(QtGui.QTextCursor.MoveOperation.End)
        if not doc.isEmpty():
            cur.insertBlock()
        if kind == "json":
            if prefix:
                cur.insertText(prefix, self._fmt("event"))
            src = pretty_json(payload)
            last = 0
            for m in _JSON_RE.finditer(src):
                if m.start() > last:
                    cur.insertText(src[last:m.start()], self._fmt(None))
                cls = ("key" if m.group(2) else "str") if m.group(1) else "lit" if m.group(3) else "num"
                cur.insertText(m.group(0), self._fmt(cls))
                last = m.end()
            if last < len(src):
                cur.insertText(src[last:], self._fmt(None))
        else:
            cur.insertText(str(payload), self._fmt(kind))

    def _push(self, entry: tuple) -> None:
        stick = self._at_bottom()
        self.entries.append(entry)
        self._write(entry)
        if stick:
            self.out.verticalScrollBar().setValue(self.out.verticalScrollBar().maximum())

    def _rerender_console(self) -> None:
        self.out.setUpdatesEnabled(False)
        try:
            self.out.clear()
            for e in self.entries:
                self._write(e)
        finally:
            self.out.setUpdatesEnabled(True)
        self.out.verticalScrollBar().setValue(self.out.verticalScrollBar().maximum())

    def print_line(self, text: str, kind: str | None = None) -> None:
        self._push((kind, str(text), None))

    def print_json(self, obj: Any, prefix: str | None = None) -> None:
        self._push(("json", obj, prefix))

    def console_text(self) -> str:
        return self.out.toPlainText()

    def clear_console(self) -> None:
        self.entries.clear()
        self.out.clear()

    def _copy_console(self) -> None:
        ok = copy_text(self.out.toPlainText())
        self.toast("Console copied" if ok else "Clipboard unavailable", "ok" if ok else "warn")

    def _quick(self, text: str) -> None:
        self.cmd.setText(text)
        self.send_console()

    def send_console(self, text: str | None = None) -> bool:
        """Send the command line (or ``text``); a risky command asks first.  Synchronous slot."""
        text = (self.cmd.text() if text is None else text).strip()
        if not text:
            return False
        d = self.store.device
        if d is None or not d.is_connected:
            self.print_line("Not connected.", "err")
            return False
        for rx, msg in RISKY:
            if rx.search(text):
                if not self.ctx.confirm(f"Send “{text}”?\n\n{msg}", "Console", "Send", danger=True):
                    return False
                break
        if not self.history or self.history[-1] != text:
            self.history.append(text)
        while len(self.history) > HISTORY_MAX:
            self.history.pop(0)
        self.prefs.set("console.history", list(self.history))
        self.cmd.reset_position()
        self.cmd.clear()
        self.print_line("> " + text, "cmd")
        word = text.split()[0].lower().lstrip("@")
        if word == "info":
            self._expect["hello"] = time.monotonic()
        elif word == "status":
            self._expect["live"] = time.monotonic()
        self.run(self._send_raw(d, text))
        return True

    async def _send_raw(self, d, text: str) -> None:
        try:
            await d.send_raw(text)
        except Exception as e:  # noqa: BLE001
            self.print_line(f"error: {e}", "err")

    def _on_text(self, t) -> None:
        if t is None:
            return
        self.partial += str(t)
        parts = re.split(r"\r?\n", self.partial)
        self.partial = parts.pop()
        for p in parts:
            self.print_line(p)
        self._partial_timer.stop()
        if self.partial:
            self._partial_timer.start(250)

    def _flush_partial(self) -> None:
        if self.partial:
            self.print_line(self.partial)
            self.partial = ""

    def _on_json(self, j) -> None:
        if not isinstance(j, dict):
            return
        if j.get("id") is None or self.opt_json.isChecked():       # answers to console lines carry no id
            self.print_json(j)

    def _take_expect(self, name: str) -> bool:
        t = self._expect.pop(name, None)
        return t is not None and time.monotonic() - t < 4.0

    # --------------------------------------------------------- store events ---
    def _on_device_changed(self, *_a) -> None:
        self.live_times.clear()
        self.last_live = None
        self.dev_stats = None
        self.selftest = {"items": [], "done": False, "running": False, "started": 0.0}
        self.name_edit.setModified(False)
        self.render_all()

    def _on_connected(self, info) -> None:
        self.render_all()
        again = isinstance(info, dict) and info.get("reconnected")
        self.print_line(("reconnected" if again else "connected") + f" ({link_name(self.store.device)})", "info")

    def _on_disconnected(self, reason) -> None:
        self.print_line("disconnected" + (f": {reason}" if reason and reason != "user" else ""), "info")
        self.selftest["running"] = False
        self.render_all()

    def _on_hello(self, h) -> None:
        if self._take_expect("hello"):
            self.print_json(h, "HELLO ")
        self.render_all()

    def _on_settings(self, *_a) -> None:
        if self.is_shown:
            self._render_sensors()
            self._render_info()

    def _on_live(self, live) -> None:
        if not isinstance(live, dict):
            return
        self.last_live = live
        self.live_times.append(live.get("receivedAt") if is_num(live.get("receivedAt")) else time.time())
        if self._take_expect("live"):
            self.print_json({k: v for k, v in live.items() if k != "receivedAt"}, "LIVE ")
        if not self.is_shown:
            return
        now = time.monotonic()
        if now - self._render_at < 0.9:           # LIVE arrives every ble.live ms: redraw at most once a second
            return
        self._render_at = now
        self._render_info()
        self._render_sensors()
        self._render_link()

    def _on_event(self, e) -> None:
        if not isinstance(e, dict):
            return
        if e.get("ev") == "selftest":
            self._apply_selftest_event(e)
        if self.opt_events.isChecked():
            self.print_json(e, "event ")
        if e.get("ev") == "error" and e.get("text"):
            self.print_line(f"device error: {e['text']}", "err")

    # -------------------------------------------------------------- wiring ---
    def _load_wiring(self) -> None:
        if self._wiring_loaded:
            return
        self._wiring_loaded = True
        self._wiring_path = find_asset(WIRING_FILE, ("hardware/wiring-diagram.svg",))
        ok = self.canvas.load(self._wiring_path)
        self.canvas.setVisible(ok)
        self.wiring_missing.setVisible(not ok)
        self.btn_w_open.setEnabled(ok)
        self.btn_w_save.setEnabled(ok)
        if ok:
            self.zoom_label.setText(f"{round(self.canvas.s * 100)} %")

    def _open_wiring(self) -> None:
        if self._wiring_path and not open_local(self._wiring_path):
            self.toast(f"No program opens SVG files here. The file is {self._wiring_path}", "warn")

    def _save_wiring(self) -> None:
        if not self._wiring_path:
            return
        path = self.ctx.save_path("Save wiring diagram", "machinemedic-wiring-diagram.svg", "SVG files (*.svg)")
        if not path:
            return
        try:
            shutil.copyfile(self._wiring_path, path)
        except OSError as e:
            self.toast(f"Could not save: {e}", "error")
            return
        self.toast(f"Saved {os.path.basename(path)}", "ok")

    # ------------------------------------------------------------- snapshot ---
    def snapshot_doc(self) -> dict | None:
        d = self.store.device
        if d is None:
            return None
        snap = d.snapshot()
        snap["app"] = {"name": "MachineMedic Desktop", "version": __version__, "qt": QT_LIB,
                       "qtVersion": QtCore.qVersion(), "python": platform.python_version(),
                       "os": platform.platform()}
        snap["link"] = {"kind": d.kind, "describe": _safe(lambda: d.link.describe()), "state": d.state}
        if d.schema:
            snap["schemaCount"] = len(d.schema)
        if self.selftest["items"]:
            snap["selftest"] = {"done": self.selftest["done"], "items": self.selftest["items"]}
        if self.dev_stats:
            snap["deviceStats"] = self.dev_stats
        return snap

    def export_snapshot(self, path: str) -> None:
        doc = self.snapshot_doc()
        if doc is None:
            raise DeviceError("No device")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(to_json(doc))
            fh.write("\n")

    def _snapshot_clicked(self) -> None:
        d = self.store.device
        if d is None:
            return
        name = f"machinemedic-snapshot_{safe_name((d.hello or {}).get('name'))}_{file_stamp()}.json"
        path = self.ctx.save_path("Export snapshot", name, "JSON files (*.json);;All files (*.*)")
        if not path:
            return
        try:
            self.export_snapshot(path)
        except (OSError, DeviceError, TypeError, ValueError) as e:
            self.toast(f"Snapshot failed: {e}", "error")
            return
        self.toast(f"Snapshot saved: {os.path.basename(path)}", "ok")

    # ---------------------------------------------------------- danger zone ---
    def _reboot_clicked(self) -> None:
        d = self.connected_device
        if d is None or not self.ctx.confirm("Reboot the device now? Over USB the app reconnects by itself; over "
                                             "Bluetooth connect again afterwards.", "Reboot", "Reboot", danger=True):
            return
        self.run(self._gone(d.reboot(), "Rebooting…"), "Reboot")

    def _dfu_clicked(self) -> None:
        d = self.connected_device
        if d is None or not self.ctx.confirm("Restart into the bootloader?\n\nThe firmware stops until a new image is "
                                             "flashed or the board is reset.", "Bootloader", "Restart into bootloader",
                                             danger=True):
            return
        self.run(self._gone(d.dfu(), "Bootloader started - flash the new firmware now"), "Bootloader")

    def _sleep_clicked(self) -> None:
        d = self.connected_device
        if d is None or not self.ctx.confirm("Put the device into deep sleep? Wake it with the encoder button.",
                                             "Deep sleep", "Sleep", danger=True):
            return
        self.run(self._gone(d.sleep_device(), "Device is going to sleep"), "Sleep")

    async def _gone(self, coro, msg: str) -> None:
        r = await coro
        if isinstance(r, dict) and r.get("ok") is False:
            raise DeviceError(r.get("err") or "rejected")
        self.toast(msg, "info")

    def _toggle_factory(self) -> None:
        self.fr_box.setVisible(self.fr_box.isHidden())
        if not self.fr_box.isHidden():
            self.fr_input.setFocus()

    def _factory_cancel(self) -> None:
        self.fr_input.clear()
        self.fr_box.hide()
        self._render_controls()

    def _factory_go(self) -> None:
        d = self.connected_device
        if d is None or self.fr_input.text().strip() != "RESET":
            return
        set_enabled(self.fr_go, False, "danger")
        self.run(self._factory_reset(d))

    async def _factory_reset(self, d) -> None:
        """The protocol has no single factory-reset command yet: try ``factory`` (App::factoryReset); if the firmware
        does not know it, compose it from documented commands."""
        def step(t: str) -> None:
            self.print_line(f"factory reset: {t}", "info")

        try:
            try:
                r = await d.command("factory", timeout=4.0)
            except Exception:  # noqa: BLE001
                r = None
            if isinstance(r, dict) and r.get("ok") is not False:
                step("device erased, rebooting")
                self.toast("Factory reset - the device reboots", "info")
                return
            step('"factory" not supported, using defaults + log clear + baseline clear')

            async def must(name: str, coro) -> None:
                res = await coro
                if isinstance(res, dict) and res.get("ok") is False:
                    raise DeviceError(f"{name}: {res.get('err') or 'rejected'}")
                step(f"{name} ok")

            await must("defaults", d.defaults(False))
            await must("log clear", d.log_clear())
            await must("baseline clear", d.baseline("clear"))
            await must("save", d.save())
            step("rebooting")
            try:
                await d.reboot()
            except Exception:  # noqa: BLE001 - the link drops while rebooting
                pass
            self.toast("Factory reset done - the device reboots", "info")
        except Exception as e:  # noqa: BLE001
            self.toast(f"Factory reset failed: {e}", "error")
        finally:
            self.fr_input.clear()
            self.fr_box.hide()
            self._render_controls()


def _safe(fn) -> Any:
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


VIEW = DeviceView
