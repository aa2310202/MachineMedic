#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run every desktop test module plus tools/test_mmproto.py (the shared protocol library).

    python -I desktop/tests/run_all.py          (exit code 0 = all passed)

Each module runs in its own process so one Qt/asyncio state cannot leak into another.
"""
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def main() -> int:
    mods = sorted(glob.glob(os.path.join(HERE, "test_*.py"))) + [os.path.join(ROOT, "tools", "test_mmproto.py")]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    if sys.platform == "win32":
        env.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    failed = []
    t0 = time.time()
    for m in mods:
        name = os.path.relpath(m, ROOT)
        t = time.time()
        r = subprocess.run([sys.executable, "-I", m], env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        tail = (r.stderr.strip().splitlines() or [""])[-1]
        print(f"{'ok  ' if r.returncode == 0 else 'FAIL'}  {name:<45} {time.time() - t:5.1f} s  {tail}")
        if r.returncode != 0:
            failed.append(name)
            print(r.stdout[-4000:])
            print(r.stderr[-6000:])
    print(f"\n{len(mods) - len(failed)}/{len(mods)} test modules passed in {time.time() - t0:.0f} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
