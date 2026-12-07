# SPDX-License-Identifier: MIT
"""Application entry point: ``python -m mmdesk`` (from ``desktop/``) or ``MachineMedic.exe``.

Options::

    --demo [SCENARIO]   start the simulator right away (e.g. --demo bearing_outer)
    --usb PORT          connect to a serial port on start (e.g. --usb COM5)
    --view ID           open a page (overview, vibration, bands, acoustic, testbench, trends, machine, autodiag,
                        calibration, settings, device, help)
    --theme dark|light
    --reset-prefs       forget the saved preferences and the Test Bench layout
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import traceback


def _parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="MachineMedic", description="MachineMedic Desktop")
    p.add_argument("--demo", nargs="?", const="", metavar="SCENARIO", help="start the simulator")
    p.add_argument("--usb", metavar="PORT", help="connect to this serial port on start")
    p.add_argument("--view", metavar="ID", help="page to open")
    p.add_argument("--theme", choices=["dark", "light"])
    p.add_argument("--reset-prefs", action="store_true")
    p.add_argument("--screenshot", metavar="PATH", help=argparse.SUPPRESS)       # docs: render and exit
    p.add_argument("--screenshot-delay", type=float, default=4.0, help=argparse.SUPPRESS)
    p.add_argument("--selfcheck", metavar="REPORT.json",
                   help="check the installation (imports, pages, demo, Test Bench streaming), write a JSON report "
                        "and exit (0 = ok)")
    return p.parse_known_args(argv)[0]


def _selfcheck_imports() -> dict:
    import importlib
    import platform
    rep: dict = {"python": platform.python_version(), "frozen": bool(getattr(sys, "frozen", False))}
    for mod in ("numpy", "pyqtgraph", "qasync", "serial", "serial.tools.list_ports", "bleak",
                "bleak.backends.winrt.scanner", "bleak.backends.winrt.client", "mmproto", "mmdesk.sim", "mmdesk.kb"):
        try:
            m = importlib.import_module(mod)
            rep[mod] = getattr(m, "__version__", "ok")
        except Exception as e:  # noqa: BLE001 - reported
            rep[mod] = f"FAILED: {e.__class__.__name__}: {e}"
    try:
        import mmproto
        rep["crc"] = "ok" if mmproto.crc16(b"123456789") == 0x29B1 else "FAILED"
    except Exception as e:  # noqa: BLE001
        rep["crc"] = f"FAILED: {e}"
    return rep


async def _selfcheck_run(win, report: dict) -> bool:
    import time
    t0 = time.monotonic()
    from .ui.views import VIEW_MODULES
    report["views"] = [type(v).view_id if hasattr(type(v), "view_id") else str(v) for v in win.views]
    report["view_errors"] = [v.view_id for v in win.views if type(v).__name__ == "_ErrorView"]
    report["views_expected"] = len(VIEW_MODULES)
    win.connect_demo("bearing_outer")
    for _ in range(100):
        await asyncio.sleep(0.1)
        d = win.store.device
        if d is not None and d.is_connected and d.live is not None:
            break
    d = win.store.device
    report["demo_connected"] = bool(d is not None and d.is_connected)
    report["demo_live"] = bool(d is not None and d.live is not None)
    win.navigate("testbench")
    bench = next((v for v in win.views if getattr(type(v), "view_id", "") == "testbench"), None)
    ok_stream = False
    if bench is not None and d is not None:
        for _ in range(80):
            await asyncio.sleep(0.1)
            bufs = [bench.hub.buffer(s) for s in bench.needed_sensors()]
            if bufs and all(b is not None and b.seconds() > 1.0 for b in bufs):
                ok_stream = True
                break
        report["bench_sensors"] = bench.needed_sensors()
        report["bench_cards"] = len(bench.cards)
    report["bench_streaming"] = ok_stream
    report["seconds"] = round(time.monotonic() - t0, 2)
    imports_ok = all(not str(v).startswith("FAILED") for v in report.values() if isinstance(v, str))
    all_pages = len(report["views"]) == report["views_expected"]
    return bool(imports_ok and all_pages and not report["view_errors"] and report["demo_connected"]
                and report["demo_live"] and ok_stream)


def _install_excepthook() -> None:
    def hook(t, v, tb):
        traceback.print_exception(t, v, tb)
    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    args = _parse(sys.argv[1:] if argv is None else argv)
    if sys.platform == "win32":
        try:  # own taskbar icon/group instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MachineMedic.Desktop")
        except Exception:
            pass
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    if args.selfcheck:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        if sys.platform == "win32":
            os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

    from . import APP_NAME, ORG_NAME
    from .qt import QtCore, QtGui, QtWidgets

    QtWidgets.QApplication.setHighDpiScaleFactorRoundingPolicy(
        QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    app.setStyle("Fusion")             # consistent base for the style sheet on every Windows version
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationDisplayName(APP_NAME)
    f = QtGui.QFont("Segoe UI")
    f.setPointSizeF(10)
    app.setFont(f)
    _install_excepthook()

    try:  # bleak on the Qt (STA) thread is not used, but allow it in case a backend touches COM here
        from bleak.backends.winrt.util import allow_sta  # type: ignore
        allow_sta()
    except Exception:
        pass

    import qasync

    from .store import Prefs, Store
    from .ui.mainwindow import MainWindow
    from .ui.theme import THEME

    # selfcheck and screenshots use in-memory prefs: they must not change the user's saved page, theme or layout
    qs = None if (args.selfcheck or args.screenshot) else QtCore.QSettings(ORG_NAME, "Desktop")
    if args.reset_prefs and qs is not None:
        qs.clear()
    prefs = Prefs(qs)
    store = Store(prefs)
    THEME.apply(args.theme or prefs.get("theme") or "dark", app)

    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)
    win = MainWindow(store, args.view)
    win.show()

    if args.demo is not None:
        QtCore.QTimer.singleShot(150, lambda: win.connect_demo(args.demo or None))
    elif args.usb:
        from .links import SerialLink
        QtCore.QTimer.singleShot(150, lambda: win._start_connect(SerialLink(args.usb)))

    if args.screenshot:
        def _shot():
            win.grab().save(args.screenshot)
            win._closing_done = True
            win.close()
        QtCore.QTimer.singleShot(int(args.screenshot_delay * 1000), _shot)

    result = {"ok": True}
    if args.selfcheck:
        import json
        report = _selfcheck_imports()

        async def _check():
            ok = False
            try:
                ok = await _selfcheck_run(win, report)
            except Exception as e:  # noqa: BLE001 - reported
                report["error"] = f"{e.__class__.__name__}: {e}"
            report["ok"] = ok
            result["ok"] = ok
            with open(args.selfcheck, "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=2)
            d = store.device
            if d is not None:
                try:
                    await asyncio.wait_for(d.close("selfcheck"), 3)
                except Exception:
                    pass
            win._closing_done = True
            win.close()

        asyncio.ensure_future(_check())

    with loop:
        loop.run_forever()
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
