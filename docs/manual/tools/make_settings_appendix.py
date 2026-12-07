#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Write Appendix B (docs/manual/src/b-settings.md) from the firmware's settings schema.

    python docs/manual/tools/make_settings_appendix.py

The schema (desktop/mmdesk/data/fw_schema.json) is a copy of what the firmware answers to the ``schema`` command,
so the appendix lists exactly the settings the device has: key, label, range or options, default and help text.
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MANUAL = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(MANUAL))

GROUPS = [
    ("Monitor", "Record and data log", "Menus **Record** and **Data log**: what a recording does while it runs."),
    ("Automatic diagnostic", "Automatic Diagnostic", "Menu **Automatic Diagnostic**."),
    ("Alarms", "Alarms", "Menu **Automatic Diagnostic ▸ Alarms**. Alarms are raised only while Automatic Diagnostic runs."),
    ("Machine", "Machine", "Menu **Machine**. Stored per machine profile."),
    ("Machine/Bearing", "Machine ▸ Bearing", "Bearing geometry for the defect frequencies. Stored per profile."),
    ("Machine/Thresholds", "Machine ▸ Thresholds", "Alarm limits of the profile."),
    ("Sensors/ADXL345", "Sensors ▸ ADXL345", "The accelerometer on the mounting nut."),
    ("Sensors/Onboard IMU", "Sensors ▸ Onboard IMU", "The accelerometer on the Nano."),
    ("Sensors/External mic", "Sensors ▸ External mic", "The KY-037 microphone module."),
    ("Sensors/Onboard mic", "Sensors ▸ Onboard mic", "The PDM microphone on the Nano."),
    ("Sensors/Environment", "Sensors ▸ Environment", "Temperature, humidity, pressure."),
    ("Analysis", "Analysis", "Menu **Analysis**: how every spectrum and band value is computed."),
    ("Analysis/Six bands", "Analysis ▸ Six bands", "The lower edge of each band, in orders of the running speed."),
    ("Display", "Display", "Menu **Display**."),
    ("Display/Live views", "Display ▸ Live views", "One switch per live screen after the Dashboard."),
    ("Units", "Units", "Menu **Units**. The dashboard has unit settings of its own."),
    ("Input", "Input", "Menu **Input**: the knob."),
    ("Comms", "Connectivity", "Menu **Connectivity**."),
    ("Power", "Power", "Menu **Power**."),
    ("Calibration", "Calibration", "The constants the calibration wizards store (Calibration ▸ Advanced)."),
]


def fmt_num(v, dec: int) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if dec <= 0 and abs(f - round(f)) < 1e-9:
        return f"{int(round(f)):,}".replace(",", " ") if abs(f) >= 10000 else str(int(round(f)))
    return f"{f:.{max(dec, 0)}f}"


def cell(s: str) -> str:
    return str(s).replace("|", "/").replace("\n", " ")


def describe(d: dict) -> tuple[str, str]:
    t, unit, dec = d["type"], d.get("unit", ""), int(d.get("dec", 0))
    u = f" {unit}" if unit else ""
    if t == "bool":
        return "On, Off", "On" if d["def"] else "Off"
    if t in ("enum", "enum16"):
        opts = d.get("options", [])
        vals = d.get("values", list(range(len(opts))))
        default = str(d["def"])
        for o, v in zip(opts, vals):
            if v == d["def"]:
                default = o
        if t == "enum16" and unit and default.replace(".", "").isdigit():
            default += u
        rng = ", ".join(opts)
        if t == "enum16" and unit:
            rng += u
        return rng, default
    if t == "string":
        return f"text, up to {d['max']} characters", f"“{d['def']}”" if d["def"] else "empty"
    return f"{fmt_num(d['min'], dec)} to {fmt_num(d['max'], dec)}{u}", f"{fmt_num(d['def'], dec)}{u}"


def main() -> int:
    with open(os.path.join(ROOT, "desktop", "mmdesk", "data", "fw_schema.json"), encoding="utf-8") as f:
        schema = json.load(f)
    by_group: dict[str, list[dict]] = {}
    for d in schema:
        by_group.setdefault(d["group"], []).append(d)
    unknown = [g for g in by_group if g not in {x[0] for x in GROUPS}]
    out = ["# Settings reference {#app-settings}", "",
           "::: lead",
           f"All {len(schema)} settings of firmware 1.4.0, generated from the registry the firmware itself sends to the "
           "dashboard. The key is the name used by the console (`get`, `set`), the command line tool and the "
           "dashboard; the label is what the device menu shows.",
           ":::", "",
           "A setting marked *profile* is stored separately in each of the four machine profiles. *Advanced* means "
           "the device shows it behind the menu's Advanced row. *Restart* means the change takes effect after a "
           "reboot. Settings are saved to flash three seconds after the last change; `save` writes at once.", ""]
    n = 0
    for key, title, intro in GROUPS + [(g, g, "") for g in unknown]:
        rows = by_group.get(key)
        if not rows:
            continue
        n += 1
        out += [f"## {title}", "", intro, "",
                f"::: table tab-set-{n} class=small widths=15,17,27,12,29",
                f"Settings of {title}.", "",
                "| Key | Label | Range or options | Default | What it does |", "|---|---|---|---|---|"]
        for d in rows:
            rng, default = describe(d)
            flags = [{"profile": "profile", "advanced": "advanced", "reboot": "restart", "readonly": "read-only",
                      "cal": "calibration"}.get(x, x) for x in d.get("flags", [])]
            flags = [x for x in flags if x != "calibration"]
            help_ = cell(d.get("help", ""))
            if flags:
                help_ += f" *({', '.join(flags)})*"
            out.append(f"| `{d['key']}` | {cell(d['label'])} | {cell(rng)} | {cell(default)} | {help_} |")
        out += [":::", ""]
    path = os.path.join(MANUAL, "src", "b-settings.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    print(f"{len(schema)} settings in {n} groups -> {os.path.relpath(path, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
