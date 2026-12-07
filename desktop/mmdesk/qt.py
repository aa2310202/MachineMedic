# SPDX-License-Identifier: MIT
"""One place that picks the Qt binding.

PySide6 (LGPL) is preferred and is what the packaged ``MachineMedic.exe`` ships.  The code only uses
the API that PySide6 and PyQt6 share (fully qualified enums, ``Signal``/``Slot`` aliases from
pyqtgraph), so a developer who only has PyQt6 installed can still run it.  Every other module imports
Qt from here: ``from mmdesk.qt import QtCore, QtGui, QtWidgets, Signal, Qt``.
"""
from __future__ import annotations

try:  # pyqtgraph uses the binding that is already imported
    import PySide6  # noqa: F401
except ImportError:  # pragma: no cover - fallback for development machines
    pass

from pyqtgraph.Qt import QT_LIB, QtCore, QtGui, QtWidgets  # noqa: E402

Signal = QtCore.Signal
Slot = QtCore.Slot
Qt = QtCore.Qt

__all__ = ["QT_LIB", "QtCore", "QtGui", "QtWidgets", "Signal", "Slot", "Qt"]
