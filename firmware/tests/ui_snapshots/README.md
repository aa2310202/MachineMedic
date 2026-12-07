# Display UI snapshots (OLED and TFT)

Renders every screen of the MachineMedic user interface on a PC and turns the
frames into PNG images. The pictures in [`docs/images/oled/`](../../../docs/images/oled/)
and [`docs/images/tft/`](../../../docs/images/tft/) come from here. The program
runs twice: `ui_snapshots <dir>` for the 1.3" OLED (PBM frames) and
`ui_snapshots <dir> --tft` for the 1.44" TFT. In the TFT pass no OLED answers,
so `Display::begin()` falls back to the TFT exactly as on the device, and every
SPI byte goes to a simulated ST7735S (`host_fakes.cpp`) that decodes the
address window and RAM writes. The colour frames (PPM) are read back from its
RAM.

The program compiles the **real** UI code (`src/ui/*`, `drivers/Display.cpp`)
together with the real U8g2 library, the settings registry (`core/Settings.cpp`)
and the analysis tables (ISO zones, bearings, fault names, `SpectrumStore`).
Only the hardware-facing modules are replaced by small stand-ins
(`host_fakes.cpp`): simulated time, a fake I2C bus that counts the bytes U8g2
would send, `App`, `Acquisition`, `Comms`, `Power`, `storage` and an encoder
that replays scripted turns and clicks. Navigation therefore goes through the
same menu engine, editors and wizards as on the device.

Besides the pictures it checks a few behaviours and exits non-zero if one fails:

* long press opens the main menu, confirm boxes default to *Cancel*,
* a click on the Dashboard opens the Record page; its sensor rows switch a
  sensor on and off, Start / Stop reach `App::setMonitoring()`, and Start
  refuses when no sensor can record,
* a settings record of firmware 1.0.0 is upgraded with Auto record and
  Automatic Diagnostic at power-up off and everything else kept
  (`settingsMigrate()`; the record layout itself is tested in
  `firmware/tests/test_settings_record.cpp`),
* Automatic Diagnostic: while it is off the Diagnosis screen is left out of the
  carousel; main menu row 3 opens it, its Start reaches `App::startAutoDiag()`
  and puts the Diagnosis back, Alarms sit in it, Stop reaches
  `App::stopAutoDiag()`; Analysis ▸ Six bands opens,
* the Spectrum cursor jumps to the next / previous peak,
* the alarm banner acknowledges on click,
* a single measurement returns to the live screen it was started from,
* a calibration value entered in the wizard reaches `App::calibrationConfirm()`,
* during the self-test's encoder step a long press does not cancel the test
  (the knob is the device under test); outside that step it does,
* **render rule**: while a sensor FIFO capture runs (`Acquisition::fifoActive()`:
  ADXL or onboard IMU), no `Ui::loop()` call sends more than one tile row
  (~140 bytes) to the shared I2C bus, and the frame still completes row by row,
* `disp.flip` (software 180-degree rotation) renders the same picture turned around,
* TFT: used when no OLED answers; REC, the alarm banner and the lower panel's
  header have their colours; the lower panel is the Dashboard under other
  screens; turned 180° the panels swap and every pixel keeps its colour; during
  a FIFO capture no `Ui::loop()` sends more than one tile row (2 KB + the
  11-byte window); off / on / deep-sleep switch the panel and the backlight.

## Build and run

Needs the U8g2 Arduino library (2.36.x; the library manager installs it into
`Documents/Arduino/libraries/U8g2`) and Python 3 with Pillow for the PNGs.

| Platform | Command |
|----------|---------|
| Windows (Visual Studio 2017+ or Build Tools, C++ workload) | `firmware\tests\ui_snapshots\build.bat` |
| Linux / macOS (gcc or clang) | `firmware/tests/ui_snapshots/build.sh` |

Add `--docs` to refresh `docs/images/oled/` and `docs/images/tft/`. Environment variables:

* `U8G2_SRC` - the library's `src` folder if it is not in the default sketchbook,
* `MM_BUILD_DIR` - output folder (default `firmware/tests/out/ui_snapshots`, git-ignored).

Output: `pbm/<scene>.pbm` (raw 128x64 frames), `png/<scene>.png` (4x, OLED look)
and `png/sheet_<n>.png` (labelled contact sheets for reviewing many screens at once);
for the TFT `ppm/tft_<scene>.ppm` (128x128 colour) and `png_tft/tft_<scene>.png` (3x).

## Adding a scene

Scenes are plain functions in `snapshots.cpp`: set up `g_state` / `g_settings`,
navigate with `input(IN_CLICK)`, `rotate(n)`, `input(IN_LONG)` (or jump with
`ui::jumpToScreen()`, `ui::infoOpen()` ...), then call `snap("name")`.
Keep names prefixed by area (`live_`, `menu_`, `edit_`, `info_`, `wiz_`, `var_`)
so the documentation folder stays sorted.

Files:

| File | Purpose |
|------|---------|
| `snapshots.cpp` | demo machine state, synthetic spectra/waveforms, scenes, checks |
| `host_fakes.cpp/.h` | stand-ins for App, Acquisition, Comms, Power, storage, encoder, time, I2C |
| `shim/` | minimal `Arduino.h`, `Print.h`, `Wire.h`, `SPI.h` for the host build |
| `make_png.py` | PBM -> PNG (4x with pixel grid) + contact sheets, `--docs` copy |
| `build.bat`, `build.sh` | build U8g2's C core once, build and run, convert |
