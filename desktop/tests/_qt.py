# SPDX-License-Identifier: MIT
"""Shared test setup: paths, an offscreen QApplication and one qasync loop for the whole process."""
from __future__ import annotations

import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DESKTOP = os.path.dirname(HERE)
ROOT = os.path.dirname(DESKTOP)
for p in (DESKTOP, os.path.join(ROOT, "tools"), HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

_APP = None
_LOOP = None


def qt_app():
    """The QApplication + qasync loop (created once)."""
    global _APP, _LOOP
    if _APP is None:
        from mmdesk.qt import QtWidgets
        import qasync
        _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["mmdesk-tests"])
        _APP.setQuitOnLastWindowClosed(False)
        _LOOP = qasync.QEventLoop(_APP)
        asyncio.set_event_loop(_LOOP)
        from mmdesk.ui.theme import THEME
        THEME.apply("dark", _APP)
    return _APP


def run(coro, timeout: float = 30.0):
    """Run a coroutine on the shared loop (with a timeout)."""
    qt_app()
    return _LOOP.run_until_complete(asyncio.wait_for(coro, timeout))


async def wait_until(pred, timeout: float = 5.0, step: float = 0.02) -> bool:
    loop = asyncio.get_event_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if pred():
            return True
        await asyncio.sleep(step)
    return bool(pred())


def make_context():
    """Store + Prefs (in memory) + AppContext with toasts collected in ctx.toasts."""
    qt_app()
    from mmdesk.store import Prefs, Store
    from mmdesk.ui.base import AppContext
    store = Store(Prefs(None))
    ctx = AppContext(store, None)
    ctx.toasts = []
    ctx._toast = lambda msg, kind="info": ctx.toasts.append((kind, msg))
    return store, ctx
