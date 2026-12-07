# SPDX-License-Identifier: MIT
"""The view contract and the context every view receives.

A view is a ``QWidget`` subclass registered in :mod:`mmdesk.ui.views` with class attributes ``view_id``,
``title``, ``subtitle``, ``icon`` (a name from :mod:`mmdesk.ui.icons`) and ``order``.  It is built once
(``__init__(ctx)``) and gets :meth:`View.on_show` / :meth:`View.on_hide` when its page becomes visible or
hidden (pause heavy drawing while hidden).

Async rules (qasync: Qt and asyncio share the GUI thread)
--------------------------------------------------------
* Device calls are coroutines: start them from a slot with ``self.run(coro)`` (errors become toasts).
* **Never call a modal ``exec()`` inside an ``async def``** (``QDialog.exec``, ``QMessageBox.question``,
  ``QFileDialog.getSaveFileName``, ``QInputDialog.get*``, ``QMenu.exec``, ``processEvents``): it re-enters
  the loop and breaks other tasks.  In a plain (synchronous) slot they are fine: ask first, then
  ``self.run(...)``.  Inside a coroutine use the awaitable helpers :meth:`AppContext.ask` and
  :meth:`AppContext.ask_save_path`.
"""
from __future__ import annotations

import asyncio
import os
import traceback
from typing import Any, Awaitable, Callable

from ..qt import QtCore, QtWidgets, Signal
from . import theme


class AppContext(QtCore.QObject):
    """Services the main window gives to every view."""

    navigateRequested = Signal(str)
    badgeChanged = Signal(str, str, str)       # view_id, text, kind

    def __init__(self, store, window: QtWidgets.QWidget | None = None) -> None:
        super().__init__()
        self.store = store
        self.prefs = store.prefs
        self.window = window
        self._toast: Callable[[str, str], None] = lambda msg, kind="info": print(f"[{kind}] {msg}")
        self.export_dir = ""

    # -- device ------------------------------------------------------------
    @property
    def device(self):
        """The current Device (may be None or not connected)."""
        return self.store.device

    @property
    def connected_device(self):
        d = self.store.device
        return d if d is not None and d.is_connected else None

    def setting(self, key: str) -> Any:
        return self.store.setting(key)

    def units(self) -> dict[str, str]:
        return self.prefs.units()

    # -- UI services -------------------------------------------------------
    def toast(self, msg: str, kind: str = "info") -> None:
        """kind: ``info`` | ``ok`` | ``warn`` | ``error``."""
        self._toast(msg, kind)

    def navigate(self, view_id: str) -> None:
        self.navigateRequested.emit(view_id)

    def set_badge(self, view_id: str, text: str = "", kind: str = "alarm") -> None:
        self.badgeChanged.emit(view_id, text or "", kind or "")

    def run(self, coro: Awaitable, error_prefix: str | None = None, on_done: Callable[[Any], None] | None = None
            ) -> asyncio.Future:
        """Start a coroutine from a slot; an exception becomes an error toast (``error_prefix: message``)."""
        fut = asyncio.ensure_future(coro)

        def _done(f: asyncio.Future) -> None:
            if f.cancelled():
                return
            e = f.exception()
            if e is not None:
                msg = str(e) or e.__class__.__name__
                self.toast(f"{error_prefix}: {msg}" if error_prefix else msg, "error")
                from ..device import DeviceError
                from ..links import LinkError
                if not isinstance(e, (DeviceError, LinkError, asyncio.TimeoutError, ValueError)):
                    traceback.print_exception(type(e), e, e.__traceback__)
            elif on_done is not None:
                try:
                    on_done(f.result())
                except Exception as x:  # pragma: no cover
                    traceback.print_exception(type(x), x, x.__traceback__)

        fut.add_done_callback(_done)
        return fut

    # -- synchronous dialogs (plain slots only!) ---------------------------
    def confirm(self, text: str, title: str = "Please confirm", ok: str = "OK", danger: bool = False) -> bool:
        """Modal yes/no.  Do NOT call inside a coroutine (use :meth:`ask`)."""
        box = self._make_box(text, title, ok, danger)
        box.exec()
        result = box.clickedButton() is box.property("okButton")
        box.deleteLater()
        return result

    def save_path(self, caption: str, filename: str, filters: str = "All files (*.*)") -> str | None:
        """Modal save dialog -> path or None.  Do NOT call inside a coroutine (use :meth:`ask_save_path`)."""
        start = os.path.join(self.export_dir or os.path.expanduser("~"), filename)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self.window, caption, start, filters)
        if path:
            self.export_dir = os.path.dirname(path)
            return path
        return None

    def open_path(self, caption: str, filters: str = "All files (*.*)") -> str | None:
        """Modal open dialog -> path or None.  Do NOT call inside a coroutine."""
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self.window, caption, self.export_dir or os.path.expanduser("~"),
                                                        filters)
        if path:
            self.export_dir = os.path.dirname(path)
            return path
        return None

    # -- awaitable dialogs (safe inside coroutines) ------------------------
    async def ask(self, text: str, title: str = "Please confirm", ok: str = "OK", danger: bool = False) -> bool:
        box = self._make_box(text, title, ok, danger)
        fut = asyncio.get_event_loop().create_future()

        def _finished(_result: int) -> None:
            if not fut.done():
                fut.set_result(box.clickedButton() is box.property("okButton"))

        box.finished.connect(_finished)
        box.open()
        try:
            return await fut
        finally:
            box.deleteLater()

    async def ask_save_path(self, caption: str, filename: str, filters: str = "All files (*.*)") -> str | None:
        dlg = QtWidgets.QFileDialog(self.window, caption, os.path.join(self.export_dir or os.path.expanduser("~"), filename),
                                    filters)
        dlg.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptSave)
        fut = asyncio.get_event_loop().create_future()

        def _finished(result: int) -> None:
            if not fut.done():
                files = dlg.selectedFiles()
                fut.set_result(files[0] if result and files else None)

        dlg.finished.connect(_finished)
        dlg.open()
        try:
            path = await fut
        finally:
            dlg.deleteLater()
        if path:
            self.export_dir = os.path.dirname(path)
        return path

    def _make_box(self, text: str, title: str, ok: str, danger: bool) -> QtWidgets.QMessageBox:
        box = QtWidgets.QMessageBox(self.window)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(QtWidgets.QMessageBox.Icon.Warning if danger else QtWidgets.QMessageBox.Icon.Question)
        okb = box.addButton(ok, QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        if danger:
            theme.set_variant(okb, "danger")
        else:
            theme.set_variant(okb, "primary")
        box.setDefaultButton(okb)
        box.setProperty("okButton", okb)
        return box


class View(QtWidgets.QWidget):
    """Base class of every page.  Subclasses set the class attributes and build their UI in ``__init__``."""

    view_id = "view"
    title = "View"
    subtitle = ""
    icon = "dot"
    order = 100
    scrollable = True         # wrap the page in a QScrollArea (False for views that fill the window)

    def __init__(self, ctx: AppContext, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.store = ctx.store
        self.is_shown = False

    # lifecycle (called by the main window) --------------------------------
    def on_show(self) -> None:
        """The page became visible."""

    def on_hide(self) -> None:
        """The page was hidden: pause expensive redraws."""

    def on_theme(self) -> None:
        """The theme changed (plots restyle themselves; override for custom painting)."""

    # helpers ---------------------------------------------------------------
    def run(self, coro: Awaitable, error_prefix: str | None = None, on_done: Callable[[Any], None] | None = None):
        return self.ctx.run(coro, error_prefix, on_done)

    def toast(self, msg: str, kind: str = "info") -> None:
        self.ctx.toast(msg, kind)

    @property
    def device(self):
        return self.ctx.device

    @property
    def connected_device(self):
        return self.ctx.connected_device
