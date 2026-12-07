# -*- mode: python ; coding: utf-8 -*-
# SPDX-License-Identifier: MIT
#
# PyInstaller spec for MachineMedic.exe (one file, no console window).
# Build with desktop\build.bat (or: pyinstaller desktop\MachineMedic.spec --noconfirm).
import os
import re

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

HERE = os.path.dirname(os.path.abspath(SPEC))          # noqa: F821  (SPEC is defined by PyInstaller)
ROOT = os.path.dirname(HERE)
TOOLS = os.path.join(ROOT, "tools")

with open(os.path.join(HERE, "mmdesk", "__init__.py"), encoding="utf-8") as fh:
    VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', fh.read()).group(1)
_v = tuple(int(x) for x in (VERSION.split(".") + ["0", "0", "0"])[:4])

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_v, prodvers=_v, mask=0x3F, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "MachineMedic (open source, MIT)"),
            StringStruct("FileDescription", "MachineMedic Desktop - vibration and acoustic condition monitor"),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", "MachineMedic"),
            StringStruct("LegalCopyright", "MIT License"),
            StringStruct("OriginalFilename", "MachineMedic.exe"),
            StringStruct("ProductName", "MachineMedic Desktop"),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

def _package_modules(pkg_dir: str, pkg: str) -> list[str]:
    """Every module of a source package, found on the FILE SYSTEM.  (collect_submodules() imports the package
    while this spec is evaluated, before `pathex` applies, so its result would depend on the current directory;
    the pages are imported by name at run time and are invisible to PyInstaller's import analysis.)"""
    out = []
    for root, dirs, files in os.walk(pkg_dir):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        rel = os.path.relpath(root, pkg_dir)
        base = pkg if rel == "." else pkg + "." + rel.replace(os.sep, ".")
        for f in files:
            if f.endswith(".py"):
                out.append(base if f == "__init__.py" else f"{base}.{f[:-3]}")
    return sorted(out)


MMDESK_MODULES = _package_modules(os.path.join(HERE, "mmdesk"), "mmdesk")
assert any(m.endswith(".views.testbench") for m in MMDESK_MODULES), MMDESK_MODULES

hidden = (["mmproto", "qasync", "winsound", "serial.tools.list_ports", "serial.tools.list_ports_windows"]
          + MMDESK_MODULES
          + collect_submodules("bleak.backends.winrt")
          + collect_submodules("winrt"))

datas = [
    (os.path.join(HERE, "assets"), "assets"),
    (os.path.join(HERE, "mmdesk", "data"), os.path.join("mmdesk", "data")),
]

excludes = ["tkinter", "matplotlib", "scipy", "pandas", "IPython", "jupyter", "notebook", "PyQt5", "PyQt6",
            "PySide2", "pytest", "setuptools", "pip", "pyqtgraph.opengl", "OpenGL", "numba", "cupy"]

a = Analysis(  # noqa: F821
    [os.path.join(HERE, "run.py")],
    pathex=[HERE, TOOLS],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MachineMedic",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                    # UPX-packed executables trigger more antivirus false positives
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(HERE, "assets", "icon.ico"),
    version=version_info,
)
