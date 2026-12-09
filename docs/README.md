# MachineMedic documentation

Start with the top-level [README](../README.md). This folder holds the guides that are not tied to one part of the repository.

| Document | What it covers |
|----------|----------------|
| [manual/MachineMedic-Manual.pdf](manual/MachineMedic-Manual.pdf) | **The MachineMedic Manual**: the book-style user and technical manual (PDF, about 170 pages) on the device, the dashboard and how they interact, with figures and annotated screenshots. Sources and build: [manual/README.md](manual/README.md) |
| [user-manual.md](user-manual.md) | Operating the device: screens, menus, measuring, profiles, alarms |
| [calibration.md](calibration.md) | The calibration wizards: accelerometer, microphones, battery |
| [troubleshooting.md](troubleshooting.md) | Symptoms and fixes for hardware, firmware and dashboard problems |
| [bring-up.md](bring-up.md) | Step-by-step first power-up and module tests with the bring-up sketches |
| [diagnostics.md](diagnostics.md) | Every diagnosis rule, the fault-to-sensor matrix, limitations, validation results and references |
| [protocol.md](protocol.md) | The BLE / USB protocol: commands, replies, events and binary frames |
| [architecture.md](architecture.md) | Firmware architecture for contributors: layers, memory budget, loop order |
| [images/prototype/](images/prototype/) | Photos of the built prototype |
| [images/oled/README.md](images/oled/README.md) | All OLED screenshots with captions |
| [images/tft/README.md](images/tft/README.md) | The screenshots of the 1.44" colour TFT |
| [images/desktop/](images/desktop/) | Desktop app screenshots (Test Bench and pages) |

Documentation that lives next to the code:

| Document | What it covers |
|----------|----------------|
| [../hardware/README.md](../hardware/README.md) | BOM, pin map, power, microphone front-end, assembly, tests before power-up, safety |
| [../hardware/enclosure/README.md](../hardware/enclosure/README.md) | The 3D-printed case |
| [../firmware/README.md](../firmware/README.md) | Build, flash, first boot, serial console, source layout |
| [../firmware/tests/README.md](../firmware/tests/README.md) | Host tests and the validation campaign |
| [../firmware/tests/comms_golden/README.md](../firmware/tests/comms_golden/README.md) | Golden-frame conformance test of the protocol (firmware, dashboard, tools) |
| [../firmware/tests/ui_snapshots/README.md](../firmware/tests/ui_snapshots/README.md) | OLED snapshot program: scene checks and the pictures in `images/oled` |
| [../desktop/README.md](../desktop/README.md) | The Windows desktop app (`MachineMedic.exe`): build, connect, the Test Bench |
| [../desktop/ARCHITECTURE.md](../desktop/ARCHITECTURE.md) | Desktop app internals: threads and async rules, Device/Store/View API |
| [../tools/README.md](../tools/README.md) | Python CLI and protocol library |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | Development setup and conventions |
| [../CHANGELOG.md](../CHANGELOG.md) | Release notes |
