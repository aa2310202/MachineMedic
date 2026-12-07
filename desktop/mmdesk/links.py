# SPDX-License-Identifier: MIT
"""Byte links to a MachineMedic: USB serial, Bluetooth LE (Nordic UART Service) and the base class the
simulator implements.

Threading contract
------------------
The GUI runs one asyncio loop (qasync) in the Qt main thread.  ``Link.on_data`` and ``Link.on_close`` are
always called **on that loop**, never re-entrantly from inside ``write()``:

* :class:`SerialLink` reads in a daemon thread and hands chunks over with ``loop.call_soon_threadsafe``.
  Writes go through a one-thread executor, so they keep their order and never block the GUI.
* :class:`BleLink` runs bleak on its own asyncio loop in a worker thread (a plain MTA thread, which is what
  WinRT wants; the Qt thread is STA).  Notifications are forwarded with ``call_soon_threadsafe``.
* The simulator (:mod:`mmdesk.sim`) answers on the GUI loop with ``loop.call_soon``.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .proto import mp

DEFAULT_BAUD = 115200
FORBIDDEN_BAUD = 1200          # the Arduino "touch" that reboots the Nano 33 BLE into its bootloader


class LinkError(Exception):
    """A connection problem to show to the user (no traceback)."""


class Link:
    """A byte pipe to the device.

    Subclasses implement :meth:`open`, :meth:`write`, :meth:`close` and :attr:`is_open`.
    ``kind`` is ``'serial'``, ``'ble'`` or ``'sim'``; ``name`` is shown in the UI.
    """

    kind = "link"

    def __init__(self) -> None:
        self.name = "link"
        self.on_data: Callable[[bytes], None] = lambda b: None
        self.on_close: Callable[[str], None] = lambda reason: None

    async def open(self) -> None:
        raise NotImplementedError

    async def write(self, data: bytes) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError

    @property
    def is_open(self) -> bool:
        return False

    def describe(self) -> str:
        return self.name


# =================================================================== serial ===
@dataclass
class PortInfo:
    device: str
    description: str
    vid: int | None
    pid: int | None
    serial_number: str | None

    @property
    def is_arduino(self) -> bool:
        return self.vid == mp.USB_VID

    def label(self) -> str:
        tag = "  (Arduino)" if self.is_arduino else ""
        return f"{self.device}  -  {self.description}{tag}"


def list_serial_ports() -> list[PortInfo]:
    """Serial ports, Arduino boards (VID 0x2341) first."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = [PortInfo(p.device, p.description or "", p.vid, p.pid, p.serial_number) for p in list_ports.comports()]
    return sorted(out, key=lambda p: (not p.is_arduino, p.device))


class SerialLink(Link):
    kind = "serial"

    def __init__(self, port: str, baud: int = DEFAULT_BAUD) -> None:
        super().__init__()
        if int(baud) == FORBIDDEN_BAUD:
            raise LinkError("Refusing to open the port at 1200 baud: that reboots the Nano 33 BLE into its bootloader.")
        self.port = port
        self.baud = int(baud)
        self.name = f"USB {port}"
        self._ser = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._writer = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="mm-serial-tx")
        self._open = False

    @property
    def is_open(self) -> bool:
        return self._open

    async def open(self) -> None:
        try:
            import serial
        except ImportError as e:  # pragma: no cover
            raise LinkError("pyserial is missing (pip install pyserial)") from e
        self._loop = asyncio.get_running_loop()

        def _open():
            s = serial.Serial(self.port, self.baud, timeout=0.02, write_timeout=2)
            s.dtr = True       # the board only sends while DTR is asserted
            return s

        try:
            self._ser = await self._loop.run_in_executor(self._writer, _open)
        except serial.SerialException as e:
            msg = str(e)
            if "PermissionError" in msg or "Access is denied" in msg or "denied" in msg.lower():
                raise LinkError(f"{self.port} is busy. Close the Arduino Serial Monitor or any "
                                f"other program that uses it, then try again.") from e
            raise LinkError(f"Cannot open {self.port}: {msg}") from e
        self._stop.clear()
        self._open = True
        self._thread = threading.Thread(target=self._reader, name="mm-serial-rx", daemon=True)
        self._thread.start()

    def _reader(self) -> None:
        loop = self._loop
        ser = self._ser
        while not self._stop.is_set():
            try:
                data = ser.read(ser.in_waiting or 1)
            except Exception as e:  # unplugged, driver error
                if not self._stop.is_set():
                    self._open = False
                    loop.call_soon_threadsafe(self.on_close, f"USB link lost ({e.__class__.__name__})")
                return
            if data:
                loop.call_soon_threadsafe(self._deliver, data)

    def _deliver(self, data: bytes) -> None:
        if self._open:
            self.on_data(data)

    async def write(self, data: bytes) -> None:
        if not self._open or self._ser is None:
            raise LinkError("not connected")
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(self._writer, self._ser.write, data)
        except Exception as e:
            raise LinkError(f"USB write failed: {e}") from e

    async def close(self) -> None:
        self._stop.set()
        self._open = False
        if self._thread and self._thread is not threading.current_thread():
            await asyncio.get_running_loop().run_in_executor(None, self._thread.join, 1.0)
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
        self._ser = None


# ====================================================================== BLE ===
@dataclass
class BleDeviceInfo:
    name: str
    address: str
    rssi: int | None

    def label(self) -> str:
        rssi = f"{self.rssi} dBm" if self.rssi is not None else "?"
        return f"{self.name or '(no name)'}   {self.address}   {rssi}"


class _BleWorker:
    """One background thread with its own asyncio loop for every bleak call (scan, connect, I/O)."""

    _instance: "_BleWorker | None" = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="mm-ble", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    @classmethod
    def get(cls) -> "_BleWorker":
        with cls._lock:
            if cls._instance is None:
                cls._instance = _BleWorker()
            return cls._instance

    async def run(self, coro, timeout: float | None = None):
        """Run ``coro`` on the BLE loop and await it from the GUI loop."""
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return await asyncio.wait_for(asyncio.wrap_future(fut), timeout)
        except asyncio.TimeoutError:
            fut.cancel()
            raise


def ble_available() -> bool:
    try:
        import bleak  # noqa: F401
        return True
    except ImportError:
        return False


async def ble_scan(timeout: float = 5.0) -> list[BleDeviceInfo]:
    """MachineMedic devices in range (name prefix or NUS service in the advertisement), strongest first."""
    try:
        from bleak import BleakScanner
    except ImportError as e:  # pragma: no cover
        raise LinkError("Bluetooth support is missing (pip install bleak)") from e

    async def _scan():
        found = await BleakScanner.discover(timeout=timeout, return_adv=True)
        out = []
        for dev, adv in found.values():
            name = adv.local_name or dev.name or ""
            uuids = [u.lower() for u in (adv.service_uuids or [])]
            if name.startswith("MachineMedic") or mp.NUS_SERVICE in uuids:
                out.append(BleDeviceInfo(name, dev.address, adv.rssi))
        return sorted(out, key=lambda d: -(d.rssi if d.rssi is not None else -999))

    try:
        return await _BleWorker.get().run(_scan(), timeout + 10)
    except LinkError:
        raise
    except Exception as e:
        raise LinkError(_ble_hint(e)) from e


def _ble_hint(e: Exception) -> str:
    msg = str(e) or e.__class__.__name__
    low = msg.lower()
    if "radio" in low or "adapter" in low or "not turned on" in low or "powered" in low:
        return "Bluetooth is off or this PC has no Bluetooth adapter. Turn Bluetooth on in Windows settings."
    return f"Bluetooth error: {msg}"


class BleLink(Link):
    """Nordic UART Service. Writes are chunked to the negotiated MTU - 3 (20 bytes when unknown), one GATT
    operation at a time; the Windows GATT cache is bypassed (it goes stale after a firmware update)."""

    kind = "ble"

    def __init__(self, address: str, name: str = "") -> None:
        super().__init__()
        self.address = address
        self.name = f"BLE {name or address}"
        self._client = None
        self._chunk = 20
        self._no_resp = True
        self._open = False
        self._gui_loop: asyncio.AbstractEventLoop | None = None
        self._closing = False

    @property
    def is_open(self) -> bool:
        return self._open

    async def open(self) -> None:
        try:
            from bleak import BleakClient, BleakScanner
        except ImportError as e:  # pragma: no cover
            raise LinkError("Bluetooth support is missing (pip install bleak)") from e
        self._gui_loop = asyncio.get_running_loop()
        self._closing = False
        worker = _BleWorker.get()

        def _disconnected(_client) -> None:
            was = self._open
            self._open = False
            if was and not self._closing and self._gui_loop is not None:
                self._gui_loop.call_soon_threadsafe(self.on_close, "Bluetooth link lost")

        def _notify(_sender, data: bytearray) -> None:
            if self._gui_loop is not None:
                self._gui_loop.call_soon_threadsafe(self._deliver, bytes(data))

        async def _connect():
            dev = await BleakScanner.find_device_by_address(self.address, timeout=8.0)
            if dev is None:
                raise LinkError(f"{self.address} was not found. Is the MachineMedic switched on, in range and "
                                f"not connected to another app or phone?")
            try:
                client = BleakClient(dev, disconnected_callback=_disconnected, winrt={"use_cached_services": False})
            except TypeError:  # non-Windows backends
                client = BleakClient(dev, disconnected_callback=_disconnected)
            await client.connect(timeout=15.0)
            svc = client.services.get_service(mp.NUS_SERVICE)
            if svc is None:
                await client.disconnect()
                raise LinkError("The device has no Nordic UART service (is the MachineMedic firmware flashed?)")
            rx = svc.get_characteristic(mp.NUS_RX)
            size = int(getattr(rx, "max_write_without_response_size", 0) or 0)
            mtu = int(getattr(client, "mtu_size", 23) or 23)
            chunk = max(20, min(size, 244)) if size else max(20, min(mtu - 3, 244))
            no_resp = "write-without-response" in rx.properties
            await client.start_notify(mp.NUS_TX, _notify)
            return client, rx, chunk, no_resp

        try:
            self._client, self._rx, self._chunk, self._no_resp = await worker.run(_connect(), 40)
        except LinkError:
            raise
        except asyncio.TimeoutError as e:
            raise LinkError("Bluetooth connection timed out") from e
        except Exception as e:
            raise LinkError(_ble_hint(e)) from e
        self._open = True

    def _deliver(self, data: bytes) -> None:
        if self._open:
            self.on_data(data)

    async def write(self, data: bytes) -> None:
        if not self._open or self._client is None:
            raise LinkError("not connected")
        client, rx, chunk, resp = self._client, self._rx, self._chunk, not self._no_resp

        async def _write():
            for i in range(0, len(data), chunk):
                await client.write_gatt_char(rx, data[i:i + chunk], response=resp)

        try:
            await _BleWorker.get().run(_write(), 10)
        except Exception as e:
            raise LinkError(f"Bluetooth write failed: {e}") from e

    async def close(self) -> None:
        self._closing = True
        was = self._open
        self._open = False
        client = self._client
        self._client = None
        if client is not None and was:
            async def _close():
                try:
                    if client.is_connected:
                        await client.disconnect()
                except Exception:
                    pass
            try:
                await _BleWorker.get().run(_close(), 8)
            except Exception:
                pass


def monotonic_ms() -> float:
    return time.monotonic() * 1000.0


__all__ = ["Link", "LinkError", "SerialLink", "BleLink", "PortInfo", "BleDeviceInfo", "list_serial_ports",
           "ble_scan", "ble_available", "DEFAULT_BAUD", "monotonic_ms"]
