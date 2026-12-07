# SPDX-License-Identifier: MIT
"""Application state shared by every view: the current device, an event bus that survives reconnects,
session history and persisted preferences.

Views connect to the :class:`Store` signals once; when the user connects another device the store re-wires
the forwarding, so views never hold a reference to a stale :class:`~mmdesk.device.Device`.
"""
from __future__ import annotations

import json
import time
from collections import deque
from typing import Any

from .qt import QtCore, Signal

LIVE_HISTORY = 3600          # LIVE objects kept for the session charts (~1 h at 1 Hz)
WATERFALL_HISTORY = 120      # spectra kept per waterfall slot
WATERFALL_SLOTS = ("adxl_z", "imu_z", "xmic", "pdm")


class Prefs(QtCore.QObject):
    """Persistent preferences (``QSettings``, values stored as JSON). ``changed(key, value)`` on every set."""

    changed = Signal(str, object)

    DEFAULTS: dict[str, Any] = {
        "theme": "dark",
        "units.vel": "mm/s",
        "units.acc": "g",
        "units.temp": "°C",
        "units.freq": "Hz",
        "connect.last_port": "",
        "connect.last_ble": "",
        "connect.last_ble_name": "",
        "demo.scenario": "bearing_outer",
        "nav.view": "overview",
    }

    def __init__(self, settings: QtCore.QSettings | None = None) -> None:
        super().__init__()
        self._qs = settings
        self._mem: dict[str, Any] = {}

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._mem:
            return self._mem[key]
        if default is None:
            default = self.DEFAULTS.get(key)
        if self._qs is None:
            return default
        raw = self._qs.value(key, None)
        if raw is None:
            return default
        try:
            v = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            v = raw
        self._mem[key] = v
        return v

    def set(self, key: str, value: Any) -> None:
        if self._mem.get(key, object()) == value:
            return
        self._mem[key] = value
        if self._qs is not None:
            self._qs.setValue(key, json.dumps(value))
        self.changed.emit(key, value)

    def units(self) -> dict[str, str]:
        return {k: self.get("units." + k) for k in ("vel", "acc", "temp", "freq")}

    def sync(self) -> None:
        if self._qs is not None:
            self._qs.sync()


class Store(QtCore.QObject):
    """Current device + forwarded device signals + history + prefs."""

    deviceChanged = Signal(object)        # Device | None
    stateChanged = Signal(str)
    connected = Signal(dict)
    disconnected = Signal(str)
    reconnecting = Signal(dict)
    hello = Signal(dict)
    live = Signal(dict)
    diag = Signal(dict)
    features = Signal(dict)
    spectrum = Signal(object)
    waveform = Signal(object)
    raw = Signal(object)
    trend = Signal(dict)
    deviceEvent = Signal(dict)            # protocol EVENT documents (not named "event": QObject.event exists)
    json = Signal(dict)
    text = Signal(str)
    settings = Signal(dict)
    schema = Signal(list)
    stream = Signal(object)
    autodiag = Signal(dict)               # {"supported", "on", "setup"}: Automatic Diagnostic state
    error = Signal(str)

    _FORWARD = [
        ("stateChanged", "stateChanged"), ("connected", "connected"), ("disconnected", "disconnected"),
        ("reconnecting", "reconnecting"), ("helloReceived", "hello"), ("liveReceived", "live"),
        ("diagReceived", "diag"), ("featuresReceived", "features"), ("spectrumReceived", "spectrum"),
        ("waveformReceived", "waveform"), ("rawReceived", "raw"), ("trendReceived", "trend"),
        ("eventReceived", "deviceEvent"), ("jsonReceived", "json"), ("textReceived", "text"),
        ("settingsChanged", "settings"), ("schemaChanged", "schema"), ("streamChanged", "stream"),
        ("autodiagChanged", "autodiag"), ("errorOccurred", "error"),
    ]

    def __init__(self, prefs: Prefs | None = None) -> None:
        super().__init__()
        self.prefs = prefs or Prefs()
        self.device = None
        self.live_history: deque = deque(maxlen=LIVE_HISTORY)
        self.waterfall: dict[str, deque] = {k: deque(maxlen=WATERFALL_HISTORY) for k in WATERFALL_SLOTS}
        self.session_started = time.time()
        self._conns: list[tuple[Any, Any]] = []
        self.live.connect(self._on_live)
        self.spectrum.connect(self._on_spectrum)

    def set_device(self, dev) -> None:
        if dev is self.device:
            return
        for sig, slot in self._conns:
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._conns.clear()
        self.device = dev
        if dev is not None:
            for src, dst in self._FORWARD:
                sig = getattr(dev, src)
                slot = getattr(self, dst).emit
                sig.connect(slot)
                self._conns.append((sig, slot))
            self.live_history.clear()
            for q in self.waterfall.values():
                q.clear()
            self.session_started = time.time()
        self.deviceChanged.emit(dev)

    def _on_live(self, obj: dict) -> None:
        self.live_history.append(obj)

    def _on_spectrum(self, spec) -> None:
        q = self.waterfall.get(spec.slot_name)
        if q is not None:
            q.append(spec)

    # conveniences for views ----------------------------------------------
    @property
    def connected_device(self):
        d = self.device
        return d if d is not None and d.is_connected else None

    def setting(self, key: str) -> Any:
        d = self.device
        return d.get_value(key) if d is not None else None

    def units(self) -> dict[str, str]:
        return self.prefs.units()
