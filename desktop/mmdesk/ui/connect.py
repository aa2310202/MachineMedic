# SPDX-License-Identifier: MIT
"""Connection dialogs: pick a USB serial port, scan for MachineMedic devices over Bluetooth.

Both dialogs are shown with ``open()`` (non-blocking) and report the choice through ``chosen`` signals,
so nothing here nests an event loop inside a coroutine (see :mod:`mmdesk.ui.base`).
"""
from __future__ import annotations

import asyncio

from ..links import BleDeviceInfo, LinkError, PortInfo, ble_available, ble_scan, list_serial_ports
from ..qt import Qt, QtCore, QtWidgets, Signal
from . import theme
from .widgets import button, label


class PortDialog(QtWidgets.QDialog):
    """List of serial ports (Arduino boards first). ``chosen(PortInfo)``."""

    chosen = Signal(object)

    def __init__(self, parent=None, last_port: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Connect over USB")
        self.setMinimumSize(520, 320)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(label("Choose the MachineMedic's serial port. Arduino boards are listed first.", "muted", wrap=True))
        self.list = QtWidgets.QListWidget()
        self.list.itemDoubleClicked.connect(lambda *_: self._accept())
        lay.addWidget(self.list, 1)
        self.hint = label("Close the Arduino Serial Monitor first: a COM port can only be open "
                          "in one program at a time.", "small", wrap=True)
        lay.addWidget(self.hint)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(button("Rescan", None, "refresh", on_click=self.refresh))
        row.addStretch(1)
        row.addWidget(button("Cancel", "ghost", on_click=self.reject))
        self.ok = button("Connect", "primary", on_click=self._accept)
        row.addWidget(self.ok)
        lay.addLayout(row)
        self.last_port = last_port
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        ports = list_serial_ports()
        sel = 0
        for i, p in enumerate(ports):
            it = QtWidgets.QListWidgetItem(p.label())
            it.setData(Qt.ItemDataRole.UserRole, p)
            if p.is_arduino:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            self.list.addItem(it)
            if p.device == self.last_port:
                sel = i
        if not ports:
            it = QtWidgets.QListWidgetItem("No serial ports found. Plug in the board (a data USB cable, not a charge-only one).")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(it)
        else:
            self.list.setCurrentRow(sel)
        self.ok.setEnabled(bool(ports))

    def _accept(self) -> None:
        it = self.list.currentItem()
        p = it.data(Qt.ItemDataRole.UserRole) if it else None
        if isinstance(p, PortInfo):
            self.chosen.emit(p)
            self.accept()


class BleDialog(QtWidgets.QDialog):
    """Scans for MachineMedic devices (name prefix or NUS service). ``chosen(BleDeviceInfo)``."""

    chosen = Signal(object)

    def __init__(self, parent=None, last_address: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Connect over Bluetooth")
        self.setMinimumSize(520, 340)
        self.last_address = last_address
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(label("Devices advertising as MachineMedic-XXXX. Do not pair the board in Windows settings: "
                            "this app connects directly.", "muted", wrap=True))
        self.list = QtWidgets.QListWidget()
        self.list.itemDoubleClicked.connect(lambda *_: self._accept())
        lay.addWidget(self.list, 1)
        self.status = label("", "small", wrap=True)
        lay.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        self.scan_btn = button("Scan again", None, "refresh", on_click=self.start_scan)
        row.addWidget(self.scan_btn)
        row.addStretch(1)
        row.addWidget(button("Cancel", "ghost", on_click=self.reject))
        self.ok = button("Connect", "primary", on_click=self._accept)
        self.ok.setEnabled(False)
        row.addWidget(self.ok)
        lay.addLayout(row)
        self._task: asyncio.Future | None = None
        if last_address:
            it = QtWidgets.QListWidgetItem(f"Last used: {last_address}")
            it.setData(Qt.ItemDataRole.UserRole, BleDeviceInfo("", last_address, None))
            self.list.addItem(it)
            self.list.setCurrentRow(0)
            self.ok.setEnabled(True)
        QtCore.QTimer.singleShot(50, self.start_scan)

    def start_scan(self) -> None:
        if not ble_available():
            self.status.setText("Bluetooth support is not installed in this build.")
            return
        if self._task is not None and not self._task.done():
            return
        self.scan_btn.setEnabled(False)
        self.status.setText("Scanning for 5 s ...")
        self._task = asyncio.ensure_future(self._scan())

    async def _scan(self) -> None:
        try:
            found = await ble_scan(5.0)
        except LinkError as e:
            self.status.setText(str(e))
            self.scan_btn.setEnabled(True)
            return
        except Exception as e:  # pragma: no cover
            self.status.setText(f"Scan failed: {e}")
            self.scan_btn.setEnabled(True)
            return
        if not self.isVisible():
            return
        self.list.clear()
        sel = 0
        for i, d in enumerate(found):
            it = QtWidgets.QListWidgetItem(d.label())
            it.setData(Qt.ItemDataRole.UserRole, d)
            self.list.addItem(it)
            if d.address.lower() == (self.last_address or "").lower():
                sel = i
        if found:
            self.list.setCurrentRow(sel)
            self.status.setText(f"{len(found)} device(s) found.")
        else:
            self.status.setText("No MachineMedic found. Is it switched on, in range and not connected to a phone or "
                                "another program?")
        self.ok.setEnabled(bool(found))
        self.scan_btn.setEnabled(True)

    def _accept(self) -> None:
        it = self.list.currentItem()
        d = it.data(Qt.ItemDataRole.UserRole) if it else None
        if isinstance(d, BleDeviceInfo):
            self.chosen.emit(d)
            self.accept()

    def done(self, r: int) -> None:  # noqa: D401 - Qt override
        if self._task is not None and not self._task.done():
            self._task.cancel()
        super().done(r)
