# Contributing to MachineMedic

Thanks for helping make machine diagnostics accessible! Bug reports, field data,
new fault rules, bearing geometries, translations and hardware variants are all welcome.

## Ground rules

* Be kind and constructive (see [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)).
* One topic per pull request; keep PRs small enough to review.
* Anything that touches the wire protocol must update **both** `docs/protocol.md`
  and the decoders (`tools/mmproto.py`) in the same PR, and regenerate the golden frames
  (`firmware/tests/comms_golden/README.md`); CI decodes them in the tools and desktop tests.
  The desktop app and the CLI share `tools/mmproto.py`; the desktop simulator (`desktop/mmdesk/sim.py`)
  mirrors the firmware's replies.
* Never commit secrets, personal recordings, or large binary captures (> 5 MB).

## Repository map

| Folder | What lives there |
|--------|------------------|
| `firmware/MachineMedic/` | Arduino sketch (Nano 33 BLE Sense) |
| `firmware/tests/` | host unit tests for the DSP + diagnosis engine |
| `firmware/hardware-tests/` | bring-up sketches, one per component |
| `desktop/` | Windows desktop app `MachineMedic.exe` (PySide6 + pyqtgraph): the analysis pages + the Test Bench |
| `hardware/` | wiring diagram, schematic, BOM, enclosure |
| `docs/` | user manual, diagnostics theory, protocol, architecture |
| `tools/` | Python CLI + protocol library |

Read `docs/architecture.md` before changing firmware structure.

## Development setup

CI (`.github/workflows/firmware.yml`) runs exactly the commands below; if they pass
locally, the PR checks should too.

### Firmware

Pinned versions (ArduinoBLE is load-bearing: `src/comms/Links.cpp` uses its internal ATT/HCI headers):

```bash
arduino-cli core install arduino:mbed_nano@4.5.0
arduino-cli lib install ArduinoBLE@2.1.1 U8g2@2.36.19 Arduino_BMI270_BMM150@1.2.4
arduino-cli compile --fqbn arduino:mbed_nano:nano33ble --warnings default firmware/MachineMedic
# bring-up sketches (CI compiles all of them)
for d in firmware/hardware-tests/*/; do arduino-cli compile --fqbn arduino:mbed_nano:nano33ble "$d"; done
```

or open `firmware/MachineMedic/MachineMedic.ino` in Arduino IDE 2, or use
`firmware/platformio.ini` (`cd firmware && pio run`).

### Host tests (no hardware needed)

```bash
cd firmware/tests && bash run_tests.sh        # Linux/macOS/MSYS2 (g++ or clang++; CXX=... to choose)
firmware\tests\run_tests.bat                  # Windows (MSVC Build Tools)
bash run_tests.sh -q vib_                     # runner args: -l list, -q quiet, substrings select tests
CXXFLAGS="-fsanitize=address,undefined -g" bash run_tests.sh   # optional sanitizer run
```

Add a test for every new diagnosis rule: synthesise the fault signature and
assert the expected top finding (see existing tests for helpers).

### Display UI snapshots (OLED and TFT)

Needs the U8g2 library source, a C compiler and Python 3 with Pillow:

```bash
pip install Pillow
U8G2_SRC=~/Arduino/libraries/U8g2/src sh firmware/tests/ui_snapshots/build.sh          # scene checks + PNGs
U8G2_SRC=... sh firmware/tests/ui_snapshots/build.sh --docs                              # also refresh docs/images/oled and docs/images/tft
```

`build.bat` is the Windows equivalent. `CC`, `CXX`, `AR` and `PYTHON` can be overridden.

### Python tools

```bash
# stdlib only for the tests; pip install -r tools/requirements.txt for the CLI
python tools/test_mmproto.py
```

### Desktop app

```bash
pip install -r desktop/requirements.txt          # PySide6, pyqtgraph, numpy, qasync, pyserial, bleak
python desktop/run.py --demo bearing_outer       # run from source (simulator)
python -I desktop/tests/run_all.py               # all desktop tests (offscreen) + tools/test_mmproto.py
desktop\build.bat                                # Windows: tests + desktop\dist\MachineMedic.exe + self-check
```

Read `desktop/ARCHITECTURE.md` first: one asyncio loop on the Qt thread (qasync), so never call a modal
`exec()` / `QFileDialog.get*` / `QMessageBox.*` inside an `async def`.

## Coding style

* C++14, namespace `mm`, no Arduino `String`, no heap allocation after boot.
* `src/dsp/` and `src/analysis/` stay Arduino-free (they are compiled on a PC by the tests).
* Float math (`sinf`, `sqrtf`, `f` suffixes) — the Cortex-M4F has no double FPU.
* Comments explain *why*, not *what*. Each source file starts with the standard header block and
  `// SPDX-License-Identifier: MIT`.
* Python (desktop, tools): 3.10+, type hints, Qt only through `mmdesk/qt.py`, fully qualified Qt enums.

## Adding a setting

1. Add the field to `Settings` (and bump `MM_SETTINGS_VERSION` if the layout changes).
2. Add a `SettingId` (keep the enum order) and its row in `src/core/Settings.cpp`.
3. If it is user-facing, add it to the menu tree in `src/ui/`.
4. Regenerate the golden frames and copy the new schema into the simulator
   (`firmware/tests/comms_golden/build.bat` or `build.sh`, then
   `python desktop/tools/sync_schema.py`); `desktop/tests/test_sim.py` fails until the simulator
   schema equals the firmware registry.
5. Document it in `docs/user-manual.md` (section 5), with the same label, range and default.

The desktop app's settings editor picks it up automatically from the `schema` command.

## Adding a bearing to the library

Only add geometries from a verifiable source (manufacturer data, published dataset). Put the
source in the `source` field of the `BearingGeometry` entry and in `docs/diagnostics.md`.

## Reporting bugs

Use the issue templates. Please include: firmware version (`version` command), board revision
(shown in *System ▸ About*), a `selftest` output, and — for diagnosis issues — a snapshot export
from the desktop app (*Device ▸ Export snapshot*).

## Code of Conduct

We follow the [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/); see
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Harassment or discrimination of any kind is not tolerated. Report
problems to the maintainers privately. Security problems: [SECURITY.md](SECURITY.md).

## License

By contributing you agree that your contributions are licensed under the MIT License (see `LICENSE`).
