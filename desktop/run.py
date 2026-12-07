#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run MachineMedic Desktop from source:  python desktop/run.py [--demo bearing_outer] [--view testbench]

Needs: pip install -r desktop/requirements.txt  (PySide6, pyqtgraph, numpy, pyserial, bleak, qasync).
This file is also the PyInstaller entry script (see MachineMedic.spec).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
_TOOLS = os.path.join(os.path.dirname(HERE), "tools")      # tools/mmproto.py (the shared protocol library)
if os.path.isdir(_TOOLS) and _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from mmdesk.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
