#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Copy the firmware's settings registry into the desktop simulator.

Decodes the real ``schema`` pages in ``firmware/tests/comms_golden/frames/schema.bin`` (written by
``firmware/tests/comms_golden`` from ``core/Settings.cpp``) with ``tools/mmproto.py`` and writes the
entries, in id order, to ``desktop/mmdesk/data/fw_schema.json`` - the registry ``mmdesk.sim`` serves.
``desktop/tests/test_sim.py`` fails while
the JSON and the golden pages differ, so the demo device can never drift from the firmware.

    python desktop/tools/sync_schema.py           rewrite the JSON (after regenerating the golden frames)
    python desktop/tools/sync_schema.py --check   exit status 1 if the JSON is out of date
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
GOLDEN = os.path.join(ROOT, "firmware", "tests", "comms_golden", "frames", "schema.bin")
OUTPUT = os.path.join(ROOT, "desktop", "mmdesk", "data", "fw_schema.json")

_TOOLS = os.path.join(ROOT, "tools")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
import mmproto as mp  # noqa: E402


def read_schema(path: str = GOLDEN) -> list[dict]:
    """Every setting of the firmware's ``schema`` pages in ``path`` (raw wire bytes), in id order."""
    pages: list[dict] = []

    def on_frame(f: mp.Frame) -> None:
        if f.type == mp.FT_JSON:
            doc = mp.decode_json(f.payload)
            if doc.get("re") == "schema":
                pages.append(doc)

    with open(path, "rb") as fh:
        parser = mp.FrameParser(on_frame)
        parser.push(fh.read())
    if parser.crc_errors:
        raise ValueError(f"{path}: {parser.crc_errors} CRC errors")
    schema = [d for p in pages for d in p.get("settings", [])]
    if not schema or pages[-1].get("next") is not None:
        raise ValueError(f"{path} does not hold every schema page")
    for i, d in enumerate(schema):
        if d.get("id") != i:
            raise ValueError(f"schema ids not consecutive at {d.get('key')!r} (id {d.get('id')}, expected {i})")
    count = pages[0].get("count")
    if count is not None and count != len(schema):
        raise ValueError(f"schema pages hold {len(schema)} settings, the firmware announced {count}")
    return schema


def render(schema: list[dict]) -> str:
    """The JSON file: one compact entry per line (readable diffs), LF line ends."""
    return "[\n" + ",\n".join("  " + json.dumps(d, ensure_ascii=False, separators=(",", ":")) for d in schema) + "\n]\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="only check that the JSON is up to date")
    ap.add_argument("--golden", default=GOLDEN, help="schema.bin to read (default: the golden frames)")
    ap.add_argument("--output", default=OUTPUT, help="JSON file to write")
    a = ap.parse_args(argv)
    text = render(read_schema(a.golden))
    try:
        with open(a.output, encoding="utf-8", newline="") as fh:
            old = fh.read().replace("\r\n", "\n")
    except FileNotFoundError:
        old = None
    n = text.count("\n  {")
    if old == text:
        print(f"{os.path.relpath(a.output, ROOT)}: firmware schema already up to date ({n} settings)")
        return 0
    if a.check:
        print(f"{os.path.relpath(a.output, ROOT)} is out of date: run python desktop/tools/sync_schema.py")
        return 1
    os.makedirs(os.path.dirname(a.output), exist_ok=True)
    with open(a.output, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"{os.path.relpath(a.output, ROOT)}: firmware schema updated ({n} settings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
