# MachineMedic firmware

Firmware for the MachineMedic handheld condition monitor, running on an
**Arduino Nano 33 BLE Sense** (Rev1 or Rev2, nRF52840). It captures vibration
(ADXL345 on the measuring nut plus the onboard IMU) and sound (external electret
mic module plus the onboard PDM mic), analyses it (ISO zone, spectra, peaks with
orders, the six bands of the velocity spectrum, envelope, acoustics), shows the results
on its display (1.44" colour TFT or 1.3" OLED) and sends them to the desktop app over
Bluetooth LE or USB. The fault diagnosis with health score and alarms is optional
(**Automatic Diagnostic**, off by default since 1.4.0).

| Folder | What it holds |
|--------|---------------|
| `MachineMedic/` | the Arduino sketch: `MachineMedic.ino` plus everything in `src/` |
| `tests/` | host unit tests for the DSP and diagnosis code (no board needed) |
| `hardware-tests/` | small bring-up sketches, one per component |
| `platformio.ini` | the same sketch as a PlatformIO project |

Wiring is described in `hardware/README.md`. The pin map in
`MachineMedic/src/config/BoardConfig.h` is the single source of truth for it.

## What you need

| Item | Version tested |
|------|----------------|
| Board package **Arduino Mbed OS Nano Boards** (`arduino:mbed_nano`) | 4.5.0 |
| Library **ArduinoBLE** | 2.1.1 |
| Library **U8g2** | 2.36.19 |
| Library **Arduino_BMI270_BMM150** (only used on Rev2 boards, always needed to compile) | 1.2.4 |

`Wire`, `SPI` and `PDM` come with the board package. **ArduinoBLE must be
exactly 2.1.1**: the BLE link reads the negotiated MTU and requests long LL
packets through ArduinoBLE's internal `utility/ATT.h` / `utility/HCI.h`
(`src/comms/Links.cpp`), which are not a stable API. Newer U8g2 and
Arduino_BMI270_BMM150 versions will most likely work, but they have not been
tested.

FQBN: `arduino:mbed_nano:nano33ble`. Both the "Nano 33 BLE" and the
"Nano 33 BLE Sense" use this board entry, for Rev1 and Rev2 alike. The
firmware detects the board revision at runtime from the IMU chip.

## Build and flash

### Arduino IDE 2

1. **Tools ▸ Board ▸ Boards Manager**: install *Arduino Mbed OS Nano Boards*
   (choose version 4.5.0 in the drop-down).
2. **Tools ▸ Manage Libraries**: install *ArduinoBLE* (choose **2.1.1** in the
   version drop-down, see above), *U8g2* and *Arduino_BMI270_BMM150*.
3. Open `firmware/MachineMedic/MachineMedic.ino`. Keep the folder name
   `MachineMedic`: the IDE requires the folder to match the `.ino` file.
4. **Tools ▸ Board**: *Arduino Mbed OS Nano Boards ▸ Arduino Nano 33 BLE*,
   then pick the port.
5. Click **Upload**. The first build takes a few minutes because the mbed core
   is large. Later builds are incremental.

### arduino-cli

```sh
arduino-cli core update-index
arduino-cli core install arduino:mbed_nano@4.5.0
arduino-cli lib install ArduinoBLE@2.1.1 U8g2@2.36.19 Arduino_BMI270_BMM150@1.2.4

arduino-cli compile --fqbn arduino:mbed_nano:nano33ble firmware/MachineMedic
arduino-cli upload  --fqbn arduino:mbed_nano:nano33ble -p COM5 firmware/MachineMedic   # Linux: /dev/ttyACM0
arduino-cli monitor -p COM5 -c baudrate=115200
```

GitHub Actions runs the same compile on every push (`.github/workflows/firmware.yml`).

A v1.4.0 build reports **635 944 bytes of flash** (the image ends at 0xAB430; it
must end below 0xF0000, where the settings/log storage starts) and **218 664
bytes of "Global variables"** (arduino-cli, core 4.5.0; v1.3.1: 626 496 and
217 656). Keep the RAM figure at or below ~219 000 bytes: the remaining
~43-45 KB are the heap that ArduinoBLE, mbed and U8g2 need at run time plus the
1 KB interrupt stack. `docs/architecture.md` ("Memory budget") lists what uses
it and `src/config/Limits.h` holds the buffer sizes.

### PlatformIO

```sh
cd firmware
pio run                 # build
pio run -t upload       # flash
pio device monitor      # serial console, 115200
```

`platformio.ini` points `src_dir` at `MachineMedic/`, so PlatformIO builds the
same files as the IDE.

### If an upload fails

* Double-tap the Nano's reset button. The orange LED starts to pulse, which
  means the bootloader is waiting. Then upload again: the port number may
  change while the bootloader is active.
* The firmware runs a **30 s hardware watchdog**. Once started, the nRF52
  watchdog cannot be stopped, and it keeps running through the reset into
  the bootloader. 30 s gives a full upload enough time. A shorter timeout
  makes uploads fail half-way, so keep it at least this long if you change
  `WDT_TIMEOUT_MS` in `src/app/App.cpp`.
* On Linux, add yourself to the `dialout` group (or install the Arduino udev
  rules) if the port cannot be opened.

## First boot

1. The splash screen shows each step while the device probes its hardware:
   accelerometer, onboard IMU, environmental sensors, microphones, battery and
   Bluetooth. A Rev2 IMU takes about 1 s to initialise.
2. On the first start there are no settings in flash yet, so the defaults are
   written. Settings, baselines, bump results and the trend log live in the top
   64 KB of the internal flash. A normal upload only rewrites the pages of the
   new sketch, so this data usually survives firmware updates.
   **System ▸ Factory reset** or the `defaults` command start from scratch.
3. The device starts **idle** and records nothing until you start it: click the
   knob on the Dashboard and choose **Start recording** (capture, analyse, show
   and repeat), or **Measure once**. With **Auto record** (`mon.auto`) on, it
   starts recording at power-up. With the default 800 Hz × 2048 samples, one
   capture takes about 2.6 s.
4. The device advertises over Bluetooth as **`MachineMedic-XXXX`**, where XXXX
   is taken from the chip ID. Set `ble.name` to rename it (reboot needed).
   Open the desktop app (`desktop/README.md`) and click *Bluetooth* or *USB*.
5. Run **Tools ▸ Self-test** once. It checks the display, the ADXL345 (including
   its built-in self-test), the IMU, the environmental sensors, both
   microphones, the battery, the encoder (it asks you to turn and press the
   knob - during that step a long press counts as the press and does not
   cancel the test), Bluetooth and flash.
6. Calibrate under **Calibration ▸** before you rely on absolute levels. At a
   minimum run *Accel flat* (sensor lying still) and *Battery* (enter the
   voltage your multimeter reads). The microphone wizards need a known sound
   level, for example a 94 dB calibrator.

**Sleep and wake.** The device enters System OFF deep sleep in three cases:
* after `pwr.sleep` minutes of idling (10 min by default). This never happens
  while monitoring, or while BLE or USB is connected.
* when the battery stays below `pwr.cutoff` (3.40 V by default) for 10 s.
* when you choose **Power ▸ Sleep now**.

**Press the encoder button to wake it.** Waking is a normal reboot.

### Boot rescue: display shows garbage or nothing

The firmware drives a **1.44" ST7735S colour TFT** (SPI) or a **1.3" OLED**
(I2C). It uses an OLED that answers at power-up, otherwise the TFT. Both come in
look-alike variants: TFT **A** (most modules), **B**, **C**, **D** (glass
offset, red/blue order, inversion), OLED **SH1106** (the default) or
**SSD1306**. If the screen shows noise at an edge, a shifted picture, swapped
colours, a white background or stays dark, **hold the encoder button while you
switch the device on, for about 1 second**. The firmware picks the next variant
(TFT A → B → C → D → A, OLED SH1106 ↔ SSD1306), saves the choice and shows it on
the splash, e.g. `Display: TFT 1.44 B`. Then release the button. Repeat until
the picture is right; `firmware/hardware-tests/02b_TFT_Test` shows the TFT
variants without the firmware, and `02c_TFT_Hello` writes "MachineMedic" on it.

You can also change the driver under **Display ▸ Driver**, or with
`set disp.driver 1`, then reboot. The rescue is skipped when the device wakes
from deep sleep, because that wake-up is itself a button press.

## Serial console (quick reference)

Connect with any serial terminal: the Arduino Serial Monitor, PuTTY or
`pio device monitor`. Any baud rate works. Set the line ending to *Newline*.
The terminal must assert DTR, which all of these do by default. Bluetooth
terminals that speak the Nordic UART Service (nRF Connect, "Serial Bluetooth
Terminal") accept the same commands.

| Command | What it does |
|---------|--------------|
| `help` | list all commands |
| `info` / `version` / `status` | device summary / firmware version / one-line live status |
| `measure` | one measurement (`fft.avg` captures) with the six bands; the findings too while Automatic Diagnostic runs |
| `monitor on` \| `monitor off` | continuous monitoring |
| `autodiag` / `autodiag start [auto\|profile]` / `autodiag stop` | Automatic Diagnostic: state / start (records too) / stop |
| `get <key>` / `get all` / `set <key> <value>` | read or change a setting, e.g. `set m.rpm 2950` (saved after 3 s) |
| `profile [1-4]` | show or select the machine profile |
| `plot adxl` | stream data for the Arduino Serial Plotter (`plot off` stops it) |
| `stream adxl csv` / `stream off` | raw samples as CSV text (one sensor; apps stream several at once in binary mode, e.g. `stream adxl imu`) |
| `log count` / `log now` / `log get 0 20` / `log clear` | trend log |
| `baseline learn 10` / `bump 5` / `selftest` / `cal start adxl_flat` | tasks (`cancel` aborts) |
| `ack` | acknowledge a latched alarm |
| `sleep` / `reboot` / `dfu` | deep sleep / restart / bootloader |

The complete command set, the binary framing used by the dashboard, the event
messages and the trend-log record format are in
**[`docs/protocol.md`](../docs/protocol.md)**.

## Source layout

```
MachineMedic/
  MachineMedic.ino        setup() -> g_app.begin(), loop() -> g_app.loop()
  src/config/             BoardConfig.h (pin map), Limits.h (buffers, flash map), Version.h
  src/core/               shared types, settings registry + record migration, flash storage, log
  src/drivers/            ADXL345, onboard IMU, env sensors, PDM mic, external mic + battery,
                          encoder, display (ST7735S TFT / OLED), RGB LED, power/sleep/watchdog
  src/dsp/                FFT, windows, statistics, filters, envelope (Arduino-free)
  src/analysis/           features, speed, ISO zones, bearings, diagnosis, baseline, bump test
  src/app/                App (boot, modes, alarms, logging, calibration, self-test, sleep)
                          Acquisition (synchronised captures, bump trigger, raw streaming)
  src/comms/              USB + BLE links, protocol, commands, JSON
  src/ui/                 display screens, menus, editors, wizards
```

Read **[`docs/architecture.md`](../docs/architecture.md)** before you change
anything structural. It covers the execution model (a single loop that must
service the ADXL FIFO every few milliseconds), the RAM budget, the data flow
of an analysis and the coding conventions. The fault rules are explained in
`docs/diagnostics.md`.

## Tests

```sh
cd firmware/tests && bash run_tests.sh       # Linux / macOS (g++ or clang++)
firmware\tests\run_tests.bat                 # Windows (MSVC Build Tools)
```

The tests compile `src/dsp` and `src/analysis` on the PC and feed them
synthetic fault signals. No board is needed.
