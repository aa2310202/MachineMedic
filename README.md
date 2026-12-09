<p align="center"><img src="desktop/assets/logo.svg" alt="MachineMedic logo" width="96"></p>

# MachineMedic

**A handheld vibration and acoustic condition monitor for manual vibration analysis: press it on a machine and read the spectra, the six bands and the levels as numbers on its colour screen or in the Windows desktop app. An optional Automatic Diagnostic names the faults for you.**

[![CI](https://github.com/aa2310202/MachineMedic/actions/workflows/firmware.yml/badge.svg)](https://github.com/aa2310202/MachineMedic/actions/workflows/firmware.yml)
[![Release](https://img.shields.io/github/v/release/aa2310202/MachineMedic)](https://github.com/aa2310202/MachineMedic/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**[The manual (PDF)](docs/manual/MachineMedic-Manual.pdf)** · **[Download MachineMedic.exe](https://github.com/aa2310202/MachineMedic/releases/latest)** · **[Installation guide](#installation-guide)**

<p align="center"><img src="docs/images/prototype/machinemedic-thumbnail.png" alt="The MachineMedic device next to the MachineMedic Desktop dashboard" width="880"></p>

MachineMedic is built around an **Arduino Nano 33 BLE Sense** (Rev1 or Rev2, nRF52840). It screws onto a machine
through a nut in its floor and measures structure-borne vibration (ADXL345 plus the onboard IMU) and airborne
sound (an external KY-037 microphone module plus the onboard PDM mic). It is built for **manual vibration
analysis**: it measures the overall velocity with its ISO zone, acceleration, crest factor and kurtosis, the running
speed, spectra with the largest lines (frequency, order and amplitude), the **six-band method** and sound levels,
and leaves the conclusions to you. **Automatic Diagnostic** is optional: started from the device or the app, with
**Auto** (no machine details needed) or the machine's details, it ranks faults with a confidence for each and
raises alarms. Results show on a 1.44" 128 x 128 colour TFT (or a 1.3" 128 x 64 OLED) and stream over Bluetooth LE
or USB to the Windows desktop app (`MachineMedic.exe`). The desktop
app's **Test Bench** plots exactly the sensors and views you choose (for example both accelerometers as live
waveforms and spectra), live or from a timed measurement.

<p align="center">
  <img src="docs/images/prototype/device-in-hand.png" alt="The MachineMedic prototype held in one hand, starting up" width="49%">
  <img src="docs/images/prototype/device-top.png" alt="The MachineMedic prototype: case, cover, display window and knob" width="44%">
</p>

*The built prototype: a 3D-printed PLA case of 70.9 x 70.9 x 60 mm with its cover, the 1.3" OLED display and the
encoder knob on the front. Left: starting up with firmware 1.4.0.*

![OLED screens](docs/images/oled/contact-sheet.png)

*Sixteen of the 18 live screens of firmware 1.4.0 (all but Axes and Level), rendered from the real firmware UI
code: the manual Dashboard, the Spectrum cursor (`74.2 Hz 3.00X 0.022 g`), Peaks and the six Bands; Diagnosis
appears only while Automatic Diagnostic runs (see [docs/images/oled](docs/images/oled/README.md) for all the
scenes).*

![TFT: Dashboard above, Spectrum below](docs/images/tft/tft_09_dashboard_manual.png) ![TFT: six bands above, Dashboard below](docs/images/tft/tft_10_bands.png) ![TFT: Diagnosis above, Dashboard below](docs/images/tft/tft_03_diagnosis.png)

*The same screens on the 1.44" colour TFT: the main UI on top, a second live screen below; manual analysis (left,
middle) and Automatic Diagnostic running (right) ([docs/images/tft](docs/images/tft/README.md)).*

## What it does

* **Measures** velocity, acceleration and displacement spectra, waveform, envelope spectrum, orders, ISO 10816 /
  20816 zone, sound level in dB SPL and dB(A), temperature, humidity and pressure.
* **Supports manual analysis** with numbers everywhere: the strongest lines with frequency, order and amplitude,
  a spectrum cursor on the device, cursors with harmonic, sideband and delta read-outs in the desktop app, and the
  **six-band method** (velocity RMS in bands of the running speed: sub-sync, 1X, 2X, 3X, 4-10X, >10X; editable
  edges). Every measurement setting (sample rate, samples, range, window, averages, bands, running speed) can be
  changed from the device, the desktop app and the CLI.
* **Diagnoses automatically, if you want it** (Automatic Diagnostic, off by default) with sensor fusion:
  unbalance, misalignment, bent shaft, looseness, rolling-bearing defects (BPFO, BPFI, BSF, FTF), bearing wear,
  gear mesh, blade pass, electrical (2 x line frequency), rotor bar, cavitation, rub, sub-synchronous vibration,
  resonance (bump test) and deviation from a learned baseline. Every finding comes with its evidence. Details:
  [docs/diagnostics.md](docs/diagnostics.md).
* **Remembers**: four machine profiles, a trend log in internal flash, per-profile baselines, alarms with an RGB LED.
* **Calibrates** the accelerometer (flat, 6-point, reference), both microphones and the battery gauge with guided wizards.
* **Connects** over BLE (Nordic UART Service) and USB with one text-and-binary protocol
  ([docs/protocol.md](docs/protocol.md)) to a Windows desktop app ([desktop](desktop/README.md)) with a built-in simulator
  and to a Python CLI ([tools](tools/README.md)).
* **Streams raw data** of up to four sensors at once (both accelerometers, both microphones) for the desktop
  app's Test Bench: live waveforms, spectra, spectrograms, envelopes and statistics, timed measurements, CSV /
  WAV / NumPy export.

### Which sensor finds which fault

P = primary evidence, S = supporting evidence, - = not used. Full matrix and rule tables:
[docs/diagnostics.md](docs/diagnostics.md#4-fault-to-sensor-matrix).

| Fault | ADXL345 | Onboard IMU | Ext. mic | PDM mic | Needs |
|-------|:---:|:---:|:---:|:---:|-------|
| Unbalance | P | S (fallback) | - | - | speed |
| Misalignment | P | S | - | - | speed (axial axis for "angular") |
| Bent shaft | P | S | - | - | speed + axial axis |
| Mechanical looseness | P | S | S (rattle) | S | speed |
| Bearing outer / inner / ball / cage | P (envelope) | S | P (envelope) | S | bearing geometry + speed |
| Bearing wear / lubrication | P | S | S | S | - |
| Gear mesh | P (GMF < f<sub>max</sub>) | S | P (GMF above accel. bandwidth) | S | gear teeth + speed |
| Blade / vane pass | P | S | S | S | blades + speed |
| Electrical (2 x LF) | P | S | S (hum) | S | line frequency |
| Rotor bar | P | S | - | - | motor poles + speed + fine resolution |
| Cavitation / flow noise | S (HF floor) | - | P | S | a microphone |
| Rub / squeal | P (half orders) | S | P (squeal) | S | speed or a microphone |
| Sub-synchronous | P | S | - | - | speed |
| Resonance | P | S | - | - | bump test + speed |
| Deviation from baseline | P | - | P | S | learned baseline |
| Measurement quality | P | S | S | S | any sensor |

## Gallery

![Desktop app: the Test Bench with both accelerometers live](docs/images/desktop/testbench-dark.png)

*The desktop app's Test Bench in the demo (scenario "bearing outer race"): ADXL345 and onboard IMU, each as a live
waveform and spectrum, streamed at the same time; every labelled line shows its frequency and amplitude.*

| Desktop: Six Bands | Desktop: Automatic Diagnostic (optional) |
|---|---|
| ![Six Bands](docs/images/desktop/bands-dark.png) | ![Automatic Diagnostic](docs/images/desktop/autodiag-dark.png) |

| Desktop: Overview | Desktop: Vibration |
|---|---|
| ![Overview](docs/images/desktop/overview-dark.png) | ![Vibration](docs/images/desktop/vibration-dark.png) |
| ![Acoustic](docs/images/desktop/acoustic-dark.png) | ![Trends](docs/images/desktop/trends-dark.png) |

More screenshots of the desktop app are in [desktop/README.md](desktop/README.md) and in the manual.

| Wiring diagram | Enclosure (case V4, cover V5) |
|---|---|
| [![Wiring diagram](hardware/wiring-diagram.svg)](hardware/wiring-diagram.svg) | ![Case V4 with cover V5](docs/manual/img/enclosure-exploded.png) |

## Hardware

| Part | Notes |
|------|-------|
| Arduino Nano 33 BLE Sense Rev2 (Rev1 also works) | nRF52840, onboard IMU, PDM mic, temperature / humidity / pressure |
| ADXL345 module (Keyestudio KS0012) | I2C. With the OLED instead of the TFT, an 8-pin GY-291 board on SPI gives a 3200 Hz output rate |
| 1.44 in 128 x 128 colour TFT (ST7735S, "Nokia 5110" footprint) | SPI; a 1.3 in 128 x 64 I2C OLED (SH1106 / SSD1306) works instead (the prototype in the photos uses the OLED) |
| KY-040 rotary encoder | rotate = change screen, press = select, long press = menu |
| KY-037-type microphone module (electret capsule) | AO straight to A0, read by the nRF52840 SAADC with an automatic range; an optional circuit gives about 10x finer resolution |
| 1200 mAh Li-ion cell + TP4056 USB-C charger, slide switch, Schottky diode | see the power section of the hardware guide |
| 3D-printed case and cover (STL files in `hardware/enclosure`) | captive M5 nut in the floor; the cover has the display window |

Full bill of materials, pin map, power design, microphone front-end and assembly order:
[hardware/README.md](hardware/README.md) and [hardware/BOM.csv](hardware/BOM.csv). The circuit as a
drawing: [hardware/schematic.svg](hardware/schematic.svg).

## Installation guide

From the download to the first saved measurement. If you are building the device yourself, assemble and test it
first with the [hardware guide](hardware/README.md) and the [bring-up guide](docs/bring-up.md).

### 1. Download

| What | Where |
|------|-------|
| The Windows app **`MachineMedic.exe`** and the **manual** (PDF) | The [latest release](https://github.com/aa2310202/MachineMedic/releases/latest): open **Assets** and click the file names |
| The **firmware** for the device | This repository: **Code > Download ZIP**, then unzip it (or `git clone https://github.com/aa2310202/MachineMedic.git`). The firmware is the folder `firmware/MachineMedic` |
| **Arduino IDE 2**, to put the firmware on the device | [arduino.cc/en/software](https://www.arduino.cc/en/software) |

### 2. Flash the firmware (once per device)

1. In the Arduino IDE, open **Tools > Board > Boards Manager** and install **Arduino Mbed OS Nano Boards**,
   version 4.5.0.
2. Open **Tools > Manage Libraries** and install **ArduinoBLE** version **2.1.1** (exactly this version), **U8g2**
   and **Arduino_BMI270_BMM150**.
3. Open `firmware/MachineMedic/MachineMedic.ino` from the unzipped folder.
4. Connect the Nano's micro-USB socket to the PC with a data cable. Choose **Tools > Board > Arduino Mbed OS Nano
   Boards > Arduino Nano 33 BLE** and the port, then click **Upload**. The first build takes a few minutes. If the
   upload fails, double-tap the Nano's reset button and upload again. Details: [firmware/README.md](firmware/README.md).

### 3. Switch the device on

Charge the cell through the USB-C socket of the charger module (the Nano's micro-USB is for data only), then slide
the switch to ON. The start screen names each sensor as it is found; then the Dashboard appears with **IDLE** at
the bottom. The device records nothing until you start it.

### 4. Start the app

`MachineMedic.exe` needs no installation: copy it anywhere on a Windows 10 or 11 PC (64-bit) and double-click it.
The file is not code-signed, so the first time Windows SmartScreen asks: click **More info > Run anyway**.

### 5. Connect the device to the app

* **By cable:** connect the Nano's micro-USB socket to the PC with a data cable and click **USB**. With one board
  plugged in, the app connects at once; otherwise it asks for the port. Close the Arduino Serial Monitor first: a
  port can be open in only one program.
* **By Bluetooth:** the PC needs Bluetooth 4.0 or newer. Click **Bluetooth**, wait for the scan and pick
  **`MachineMedic-XXXX`**. Do not pair the device in the Windows settings; the app connects directly. The device's
  status bar then shows a filled Bluetooth symbol.
* **No device yet?** Click **Demo**: a built-in simulator plays a machine with the fault you choose.

The app sets the device's clock when it connects and reconnects by itself if the link drops.

### 6. Take a measurement

With the machine stopped and locked out, screw the device onto a stud on the bearing housing, then start the
machine. Enter the machine's speed on the app's **Machine** page (or in the device menu). Click **Measure once**
on the **Overview** page for a single measurement, or **Record** to measure continuously. On the device itself,
click the knob on the Dashboard and choose **Start recording**. The **Overview**, **Vibration**, **Six Bands**,
**Acoustic** and **Test Bench** pages show the results.

### 7. How the data is saved

| Where | What is saved | How to get it out |
|-------|---------------|-------------------|
| **On the device**, in its internal flash memory | While it records: a trend record every 10 minutes (**Data log > Log interval**, 1 to 1,440 min) with the overall velocity, acceleration, crest factor, kurtosis, running speed, 1X and 2X, sound level and temperature. It holds 1,536 records (more than 10 days at the default interval); when it is full, the oldest are overwritten. Settings, calibration, machine profiles and baselines are kept too; all of this survives switching off and firmware updates | In the app: **Trends > Download log**, then **Export CSV**. From a terminal: `python tools/mm_cli.py log -o trend.csv` |
| **In the app**, while it runs | Every result of the session, shown as history on the **Trends** page. It is kept in memory only and is lost when you close the app | Export it (next row) |
| **On your PC**, when you export | **Vibration > CSV** (the spectrum), **Six Bands > Export CSV**, **Test Bench > Export** (CSV per sensor with a `_meta.json` holding the calibration, WAV sound, NumPy `.npz`, PNG pictures), sound clips as WAV on the **Acoustic** page, and the settings as a file on the **Settings** page | Saved to the folder you choose. Nothing is uploaded anywhere |

## How it works

```mermaid
flowchart LR
  A["ADXL345 (I2C or SPI)"] --> Q
  B[Onboard IMU] --> Q
  C["External mic (SAADC, 32 kHz)"] --> Q
  D[PDM mic] --> Q
  E[Env. sensors, battery] --> Q
  Q["Acquisition (FIFO / DMA, time-shared buffers)"] --> S["DSP: FFT, Welch, envelope, orders, six bands, ISO"]
  S --> O[Display UI]
  S --> L[Trend log]
  S --> P["Protocol: BLE NUS / USB"]
  S -.->|only while Automatic Diagnostic runs| G["Diagnosis: rules, sensor fusion, baseline"]
  G -.-> O
  G -.-> A[Alarms, LED, buzzer]
  G -.-> P
  P --> W["Desktop app (Test Bench), Python CLI"]
```

The firmware captures one record per sensor and runs the vibration and acoustic analysis (spectra, envelope,
orders, six bands, levels, speed estimate); the results go to the screen, the trend log and the apps. Only while
**Automatic Diagnostic** runs does the diagnoser score each fault from the spectra, the envelope, the speed
estimate and the baseline, and raise alarms. Details for contributors: [docs/architecture.md](docs/architecture.md).
The scoring rules and their validation are in [docs/diagnostics.md](docs/diagnostics.md).

## Repository map

| Path | Contents |
|------|----------|
| `firmware/MachineMedic/` | the Arduino sketch: `src/{config,core,drivers,dsp,analysis,app,ui,comms}` |
| `firmware/tests/` | host unit, end-to-end and golden-frame tests (no board needed), the golden protocol frames, display snapshot program (OLED and TFT) |
| `firmware/hardware-tests/` | nine bring-up sketches, one per component |
| `desktop/` | the Windows desktop app `MachineMedic.exe` (PySide6 + pyqtgraph): manual-analysis pages (Overview, Vibration with cursors, Six Bands, Acoustic), the Test Bench, Automatic Diagnostic, simulator, tests, build script |
| `tools/` | Python protocol library and command-line client |
| `hardware/` | wiring diagram, schematic, BOM, enclosure STL files and pictures |
| `docs/` | documentation (index: [docs/README.md](docs/README.md)); `docs/manual/` holds the manual and its sources |
| `.github/workflows/` | CI (`firmware.yml`) and releases (`release.yml`) |

## Documentation

**[The MachineMedic Manual (PDF)](docs/manual/MachineMedic-Manual.pdf)** is the complete, illustrated user and
technical manual: how the device works, how to use it and the desktop app, and how they interact.

The full index with one-line descriptions is [docs/README.md](docs/README.md). The main entries:
[user manual](docs/user-manual.md), [calibration](docs/calibration.md), [troubleshooting](docs/troubleshooting.md),
[bring-up](docs/bring-up.md), [diagnostics](docs/diagnostics.md), [protocol](docs/protocol.md),
[architecture](docs/architecture.md), [hardware](hardware/README.md), [firmware](firmware/README.md),
[desktop app](desktop/README.md), [tools](tools/README.md).

## Safety

* **Li-ion cell.** Check the JST polarity with a meter before you plug the cell into the TP4056: there is no
  reverse protection. Use a protected charger module, charge on a non-flammable surface, never leave a swollen,
  dented or hot cell in the case, and never short it.
* **Mains-powered machinery.** Measure only on machines that are safely guarded, and leave electrical work to a
  qualified person. MachineMedic is not a safety device and does not isolate you from mains voltage. Lock out the
  machine before you mount the case on it.
* **Rotating parts.** Keep hands, hair, clothing, the mic module and its leads clear of shafts, belts and
  couplings. Mount the device on a stationary part of the machine. Do not hold it by hand against a spinning
  part.
* **Not a certified instrument.** Alarm limits are guidance, not a substitute for a machinery protection system.

## Limitations

* **No phase.** There is no tachometer and no second synchronised sensor, so bent shaft vs angular misalignment
  and looseness types cannot be separated with certainty; confidences reflect that (bent shaft is capped at 75 %).
* **ADXL345 bandwidth on I2C.** The KS0012 module is I2C only, so the default 800 Hz output rate gives roughly
  360 Hz of usable bandwidth. Bearing resonances, most gear-mesh frequencies and cavitation lie above that, so
  those faults lean on the microphones. An 8-pin SPI board reaches 3200 Hz, but only with the OLED: the TFT uses
  the SPI pins.
* **Synthetic validation.** The diagnosis rules are tuned and validated on simulated signals
  ([docs/diagnostics.md](docs/diagnostics.md#10-validation)), not yet on a library of real faulty machines.
  Treat results as a screening aid.
* **Early bearing damage** (ultrasonic, stage 1) is out of reach for both microphones.
* **Not bench-tested.** Power behaviour near the 3.4 V cut-off, the relaxed ADXL345 self-test on real boards and
  some sensor details are estimates from datasheets; see the open items in [hardware/README.md](hardware/README.md).
* **Enclosure fit not verified.** The case and its cover are CAD exports; check the display window and the wall
  openings against your parts before you print (section 7.1 of the hardware guide).

## Roadmap

* Validate the diagnosis on field recordings (CWRU bearing data replay, MIMII sounds, captures from real machines).
* Verify the fit of the case and its cover on a built device.
* Automatic accelerometer envelope band for the 3200 Hz output rate.
* Share lower-confidence speed estimates with the microphone analysis.
* Bench-verify the power path and the onboard sensor drivers on a real Rev1 and Rev2 board.

## Contributing

Bug reports, field recordings and pull requests are welcome. Setup, test commands and conventions:
[CONTRIBUTING.md](CONTRIBUTING.md). Run the host tests (`firmware/tests/run_tests.sh` or `run_tests.bat`),
`python tools/test_mmproto.py` and the desktop tests (`python -I desktop/tests/run_all.py`) before you open a
pull request. If you change a protocol payload or a setting,
regenerate the golden frames as described in [firmware/tests/comms_golden/README.md](firmware/tests/comms_golden/README.md).

## License

MIT, see [LICENSE](LICENSE).

## Acknowledgements and references

* Case Western Reserve University Bearing Data Center for bearing geometry and defect factors.
* SKF CM5003 *Vibration diagnostic guide* for the fault patterns behind the unbalance, misalignment, looseness,
  bearing and electrical rules.
* ISO 10816 / ISO 20816 for velocity severity zones (used as guidance).
* Analog Devices ADXL345 datasheet (Rev. E) for the accelerometer driver and self-test.
* Nordic Semiconductor nRF52840 product specification and errata for the SAADC microphone input and the
  Nordic UART Service.
* Arduino Nano 33 BLE (Sense) documentation; the U8g2, ArduinoBLE and Arduino_BMI270_BMM150 libraries.
* The complete reference list: [docs/diagnostics.md](docs/diagnostics.md#9-references).
