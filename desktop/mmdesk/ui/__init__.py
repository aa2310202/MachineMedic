# SPDX-License-Identifier: MIT
"""Qt user interface of MachineMedic Desktop."""
from __future__ import annotations

import os
import sys


def assets_path(name: str = "") -> str:
    """Path of a file in ``desktop/assets`` (source) or the bundled ``assets`` folder (PyInstaller)."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        root = os.path.join(base, "assets")
    else:
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "assets"))
    return os.path.join(root, name) if name else root
