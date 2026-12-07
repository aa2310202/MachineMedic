# SPDX-License-Identifier: MIT
"""View registry.  Each module defines one :class:`~mmdesk.ui.base.View` subclass and exports it as ``VIEW``.

A module that is missing or fails to import is skipped (the other pages keep working); a view that raises
while it is built is replaced by an error card by the main window.
"""
from __future__ import annotations

import importlib
import sys
import traceback

VIEW_MODULES = [
    # manual analysis first (1.4.0); the automatic diagnosis is one optional page
    "overview", "vibration", "bands", "acoustic", "testbench", "trends", "machine", "autodiag", "calibration",
    "settings", "device_view", "help",
]


def load_views() -> list[type]:
    out = []
    for name in VIEW_MODULES:
        try:
            mod = importlib.import_module(f"{__name__}.{name}")
        except ModuleNotFoundError as e:
            if e.name and e.name.endswith(name):
                continue
            traceback.print_exc(file=sys.stderr)
            continue
        except Exception:
            traceback.print_exc(file=sys.stderr)
            continue
        cls = getattr(mod, "VIEW", None)
        if cls is not None:
            out.append(cls)
    return sorted(out, key=lambda c: c.order)
