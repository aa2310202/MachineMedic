# SPDX-License-Identifier: MIT
"""The wire protocol for the desktop app.

The single source of truth is ``tools/mmproto.py`` (shared with the command line tool and checked
against the firmware's golden frames).  This module imports it (from the repository when run from
source, bundled when frozen by PyInstaller) and adds numpy fast paths the GUI needs for raw streams.
"""
from __future__ import annotations

import os
import struct
import sys
from dataclasses import dataclass

import numpy as np

try:  # frozen build: mmproto is bundled as a top-level module
    import mmproto as mp  # type: ignore
except ImportError:  # running from source: <repo>/tools/mmproto.py
    _TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
    if _TOOLS not in sys.path:
        sys.path.insert(0, _TOOLS)
    import mmproto as mp  # type: ignore  # noqa: E402

SENSOR_IDS = {name: i for i, name in enumerate(mp.SENSORS)}
STREAM_SENSORS = ("adxl", "imu", "pdm", "xmic")            # sensors that can be raw-streamed
SENSOR_LABEL = {
    "adxl": "ADXL345 (external)",
    "imu": "Onboard IMU (internal)",
    "pdm": "Onboard mic (PDM)",
    "xmic": "External mic",
}
SENSOR_SHORT = {"adxl": "ADXL", "imu": "IMU", "pdm": "PDM mic", "xmic": "Ext mic", "env": "Env", "batt": "Batt"}
G_MMS2 = 9806.65                                            # mm/s^2 per g
P_REF = 20e-6                                               # Pa, 0 dB SPL


@dataclass
class RawBlock:
    """One RAW frame decoded into numpy: ``data`` is float64 in physical units, shape (frames, channels)."""

    sensor: int
    sensor_name: str
    channels: int
    frames: int
    seq: int
    fs: float
    scale: float
    data: np.ndarray


def decode_raw_np(payload: bytes) -> RawBlock:
    """RAW payload (``RawHeader`` 16 B + interleaved int16) -> :class:`RawBlock` (scaled to g or Pa)."""
    if len(payload) < 16:
        raise mp.ProtocolError("RAW header too short")
    sensor, ch, frames, seq, fs, scale = struct.unpack_from("<BBHIff", payload, 0)
    ch = ch or 1
    n = frames * ch
    if len(payload) < 16 + 2 * n:
        raise mp.ProtocolError("RAW payload shorter than frames*channels")
    counts = np.frombuffer(payload, dtype="<i2", count=n, offset=16).reshape(frames, ch)
    name = mp.SENSORS[sensor] if sensor < len(mp.SENSORS) else f"sensor{sensor}"
    return RawBlock(sensor, name, ch, frames, seq, float(fs), float(scale), counts.astype(np.float64) * float(scale))


__all__ = ["mp", "RawBlock", "decode_raw_np", "SENSOR_IDS", "STREAM_SENSORS", "SENSOR_LABEL", "SENSOR_SHORT",
           "G_MMS2", "P_REF"]
