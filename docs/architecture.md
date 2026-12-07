# MachineMedic firmware architecture

This document is for contributors. Users should start with the top-level `README.md`.

```
            +------------------------------- Nano 33 BLE Sense (nRF52840) ------------------------------+
 ADXL345 -->|  drivers/ADXL345  --+                                                                    |
 (SPI/I2C)  |  drivers/OnboardIMU -+--> app/Acquisition --> CaptureData --> analysis/VibrationAnalyzer  |
 IMU ------>|  drivers/PdmMic   --+    (FIFO/DMA, sync)                    analysis/AcousticAnalyzer   |
 PDM mic -->|  drivers/ExtMic   --+                                              |        |             |
 KY-037 mic->|                                                                    v        v             |
            |  drivers/EnvSensors, Battery         analysis/SpectrumStore  <-- spectra   results        |
            |                                                       |                      |            |
            |                       (Automatic Diagnostic only) analysis/Diagnoser (rules, baseline, bump)|
            |                                                       |                      |            |
            |   app/App (modes, alarms, log, calibration, self-test) <+----------------------+            |
            |        |                 |                    |                                           |
            |   ui/Ui (display+encoder) comms/Comms (USB + BLE NUS, protocol)  core/Storage (flash)    |
            +------------------------------------------------------------------------------------------+
```

## Source tree

| Path | Responsibility |
|------|----------------|
| `MachineMedic.ino` | `setup()` → `g_app.begin()`, `loop()` → `g_app.loop()` |
| `src/config/BoardConfig.h` | **pin map** and hardware constants (single source of truth for the wiring) |
| `src/config/Limits.h` | buffer sizes, RAM budget, flash layout (Arduino-free) |
| `src/config/Version.h` | firmware / protocol / settings versions |
| `src/core/Types.h` | shared result structs (features, findings, status) |
| `src/core/Settings.*` | `Settings` struct + reflective registry (menus, commands, dashboard schema) |
| `src/core/SettingsRecord.cpp` | adopting a stored settings record of an older layout and `settingsMigrate()` (Arduino-free, host-tested) |
| `src/core/Storage.*` | FlashIAP persistence: settings A/B (current and previous record layout), baselines, bump results, trend log ring |
| `src/drivers/*` | ADXL345, onboard IMU, environmental sensors, PDM mic, external mic + battery (SAADC), encoder, display (1.44" ST7735S TFT on SPI or 1.3" OLED on I2C), RGB LED, power |
| `src/dsp/*` | FFT, windows, statistics, filters, spectrum tools, envelope demodulation (Arduino-free) |
| `src/analysis/*` | feature extraction, speed estimation, ISO zones, bearings, diagnosis, baseline, bump test (Arduino-free) |
| `src/app/Acquisition.*` | synchronised captures, triggered capture, raw streaming, capture buffers |
| `src/app/App.*` | boot, modes, analysis pipeline, alarms, logging, calibration, self-test, sleep; owns driver instances (`Hardware.h`) |
| `src/comms/*` | protocol framing, USB + BLE links, command processor, JSON writer, publishers |
| `src/ui/*` | screens, menu engine, editors, wizards, icons |
| `firmware/tests/` | host unit tests for `dsp/` + `analysis/` (synthetic fault signals) |
| `firmware/hardware-tests/` | stand-alone bring-up sketches, one per component |

## Execution model

* One Arduino `loop()` thread plus interrupt handlers. MachineMedic creates **no RTOS threads**; ArduinoBLE/Cordio runs its own internal thread for the link layer.
* `App::loop()` order: watchdog → `g_comms.poll()` → `g_acq.service()` → finished capture? `processCapture()` (analysis + diagnosis + alarms + trend log + publish) → periodic jobs (live tilt, battery; when no capture runs also env sensors, mic module detection, deferred settings save / log / baseline clear, auto-sleep) → `applySettings()` → the mode's scheduler (next capture, bump, calibration, self-test step) → `g_acq.service()` → `g_ui.loop()` → `g_acq.service()` → `g_led.update()` → buzzer.
* **Buses.** The Keyestudio KS0012 ADXL345 only exposes I2C (`Wire`, A4/A5, 400 kHz). The default 1.44" TFT is on SPI (D10–D13, 8 MHz), so the accelerometer has `Wire` to itself; with the OLED alternative the two share it. Everything is only touched from the main loop, so there is no locking — only timing discipline. The TFT takes the SPI pins, so with it the ADXL345 is only searched on I2C.
* **Capture deadline.** The ADXL345 FIFO holds 32 samples: 40 ms at the default 800 Hz, 20 ms at 1600 Hz (experimental on I2C) and 10 ms at 3200 Hz (SPI boards only). Draining it over I2C costs ~0.2 ms per sample. `g_acq.service()` must therefore run at least every `MM_LOOP_MAX_GAP_MS` (5 ms) while `g_acq.busy()`, and everything else in the loop must return within ~3–4 ms during a capture:
  * UI: a full `Display::send()` (OLED ~25 ms of I2C, TFT ~37 ms of SPI) is forbidden while `g_acq.fifoActive()` — an ADXL capture, armed bump trigger or ADXL stream, and also an onboard-IMU capture or stream (the Rev1 LSM9DS1 FIFO holds 32 slots = 34 ms at 952 Hz) or an external-mic stream (its SAADC ping-pong must be polled within one 1024-sample buffer, 32 ms at 32 kHz). Several sensors may stream at once; `g_acq.service()` then drains all of them on every call, the ADXL first, so a stream of ADXL + IMU costs the same I2C time per loop as a block capture of both. Instead the UI renders the frame into the U8g2 buffer (CPU only, ~1–3 ms) and then streams it **one tile row per loop iteration** with `Display::sendRows(row, 1)`: 8 px × 128 = 128 bytes of I2C on the OLED (~3.3 ms), 2 KB of RGB565 over SPI on the TFT (~2.3 ms); `g_acq.service()` runs between rows. A new frame is rendered only after every row of the previous one was sent (8 on the OLED, 16 on the TFT). This keeps the screen responsive during continuous recording without ever overflowing the FIFO. When no capture is running, `send()` may be used directly. The snapshot program checks both limits (`firmware/tests/ui_snapshots`).
  * Comms: bounded drain per poll (USB ≤ ~1 KB, BLE ≤ 2 notifications) while capturing; bulk publishes happen after the capture.
  * No flash writes (page erase stalls the CPU ~85 ms), no environmental sensor conversions, no SAADC single-shot reads while the external mic owns the SAADC.
* Analysis (~50–150 ms) runs between captures, when no FIFO needs service.
* PDM (ISR) and the external mic (SAADC EasyDMA) fill their buffers autonomously.

## Memory budget (static)

Measured on v1.0 (arduino-cli, `arduino:mbed_nano` 4.5.0; linker map and
`arm-none-eabi-nm -S`; KB = 1024 bytes):

| Item | Size |
|------|------|
| ADXL capture `int16[4096×3]` | 24 KB |
| IMU capture `int16[1024×3]` (also the bump test's pre-trigger ring) | 6 KB |
| Audio arena `int16[12288]`: external mic first (≤ 8192 samples while the PDM mic also records), PDM mic the rest; one mic alone up to 12288. Also holds the bump test's spectrum average | 24 KB |
| DSP workA `float[4096]` | 16 KB |
| DSP workB `float[2049]` (also the raw audio stream buffers while a mic stream runs: PDM ring in the first 4 KB, SAADC ping-pong in the second, so both mics can stream at once) | 8 KB |
| FFT/window sine table `float[1024]` | 0 (const, 4 KB flash) |
| SpectrumStore (int16 centi-dB, 11 slots) | 29 KB |
| App: `g_state` 4.9 KB, HOLD staging 2.9 KB, event JSON 1.3 KB, baseline learner + model 0.6 KB | 10 KB |
| Comms: TX rings USB 5 KB + BLE 6 KB, JSON scratch 4 KB, link state 1.8 KB, BLE RX 0.5 KB | 18 KB |
| UI (waveform snapshots, waterfall, state), settings, drivers, raw-stream chunk | 5 KB |
| mbed OS + Cordio BLE + USB + U8g2 frame buffer + **32 KB main stack** | 72 KB |
| **Total "Global variables"** | **217 328 bytes (212 KB)** |

Since then: 1.3 217 656 bytes; 1.4.0 **218 664 bytes** (+1 008 B: the six
bands, 3 axes × 6 × 12 B plus the edges, in each of the four `VibrationResult` copies (ADXL and IMU in
`g_state` and in the HOLD staging `s_res`), and +28 B of settings). That leaves 43 480 bytes.

The remaining bytes (44 816 in v1.0) are the heap (ArduinoBLE thread stack and GATT
objects, mbed driver objects such as `InterruptIn`/`DigitalInOut`, U8g2, the
PDM library's two 512-byte halves; with the TFT also ~1.8 KB for its lower
panel buffer, one RGB565 pixel row and the colour list, plus the SPI and PWM
objects) and the 1 KB interrupt stack. **Rule: keep
"Global variables" at or below ~219 000 bytes** (≥ ~43 KB left for heap + ISR
stack). Tune the limits in `src/config/Limits.h` if the linker reports an
overflow or the figure grows past that; the header documents which default
each limit protects. Three buffers are deliberately time-shared (nothing else
may touch them in those modes): workB holds the raw audio stream buffers during
`MODE_STREAM` (no analysis runs then); and during `MODE_BUMP`, which records
the ADXL only, the IMU capture buffer holds the pre-trigger ring and the audio
arena holds the spectrum average (`Acquisition::borrowAudioArena()`, which
also drops the last capture's audio from `data()`).

## Data flow of one analysis

1. `Acquisition::start()` configures sensors from `g_settings` and starts all requested captures together.
2. When `done()`: `App::processCapture()` → `runAnalysis(diagnose)` builds an `AnalysisConfig` per sensor (`makeAnalysisConfig`; with Automatic Diagnostic in the setup *Auto* also `applyAutoDiagSetup()`: no machine data) and runs
   `VibrationAnalyzer` (ADXL, IMU: features, orders, peaks, six bands) and `AcousticAnalyzer` (external mic, PDM). Speed (1X) found on the ADXL is passed to the acoustic analysis.
3. Results land in `g_state.adxl/imu/xmic/pdm`, spectra in `g_spectra` (combined over `fft.avg` captures).
4. Only while **Automatic Diagnostic** runs (`g_state.autoDiag`): `Diagnoser::diagnose()` fuses everything (+ baseline model, bump result, environment) into `g_state.diag`. Otherwise (manual analysis, the default) `g_state.diag` is cleared to "no diagnosis".
5. `App` updates alarms/LED (only while Automatic Diagnostic runs; otherwise the level stays INFO), the session history and the trend log (health 0xFF without a diagnosis), then `g_comms.publishResults()` (DIAG only with a diagnosis) and `g_ui.onResults()`.

A **Measure once** (`MODE_SINGLE`) takes `fft.avg` captures: the earlier ones run `runAnalysis(false)` only to feed the spectrum averages (and send one `capture_start`/`capture_done` pair each), the last one is analysed and published like any other.

**Automatic Diagnostic** (`App::startAutoDiag()` / `stopAutoDiag()`, `diag.setup`, `diag.auto` = start at boot) is a flag on top of the modes: allowed from IDLE or MONITOR; from IDLE it starts the recording (MONITOR) and remembers that it did, so Stop ends that recording again; entering IDLE (recording stopped) switches it off; tasks started while it runs (measure, bump, baseline, stream, ...) return to MONITOR with it still on. Every change of on/off or setup sends one `autodiag` event (`syncAutoDiagEvent()`, also polled from the main loop for changes made through `set diag.setup`).

## Conventions

* Namespace `mm`, C++14 (`-std=gnu++14`), no exceptions, no RTTI, no Arduino `String`.
* No heap allocation after boot (exceptions: the display objects created once at boot and ArduinoBLE internals).
* `dsp/` and `analysis/` must not include `Arduino.h` — only `<math.h>`, `<stdint.h>`, `<string.h>`, `<stdio.h>`, `core/Types.h`, `core/Settings.h` (types), `config/Limits.h`. They are compiled on a PC by the unit tests.
* Float math only (`sinf`, `cosf`, `sqrtf`, `log10f`, `powf`, `expf`, `fabsf`, `f` suffix on constants). The M4F has no double-precision FPU.
* `snprintf` with `%f` works (full newlib is linked) but never call printf-family functions from an ISR.
* Interrupt handlers (`attachInterrupt`, PDM `onReceive`) run in ISR context: no Serial/Wire/SPI, no mutexes, no malloc; only volatile counters/flags/memcpy.
* `Wire` (A4/A5) carries the ADXL345 (and the OLED alternative), `SPI` (D10–D13) the TFT; both are used from the main loop only. `Wire1` carries the onboard IMU and environmental sensors.
* Functions return `bool`; user-facing failures go to `g_state.lastError` (≤ 47 chars).
* Debug/log output: `mm::logf()` (declared in `comms/Comms.h` users via `core/Log.h`) prints to text-mode links only.

## Settings registry

Every setting is one `SettingDef` row (`src/core/Settings.cpp`, in `SettingId` order). Menus use `settingDef(id)` for label/limits/options and `settingSet*()` to change values; commands use `settingFind(key)`; the dashboard renders its editor from the `schema` command. Profile-scoped settings (`SF_PROFILE`) always refer to the **active** machine profile. Changes are saved to flash 3 s after the last edit, only while no capture runs.

## Protocol

See `docs/protocol.md`. Commands are plain text lines so the device can be driven from the Arduino Serial Monitor; the dashboard switches the link to binary frames.

## Display user interface

The UI draws 128 × 64 monochrome frames with U8g2. Fonts: small `u8g2_font_5x7_tr`, normal `u8g2_font_6x10_tr`, bold `u8g2_font_7x13B_tr`, numbers `u8g2_font_logisoso16_tn` / `u8g2_font_logisoso22_tn`, icons as custom XBM bitmaps.

* **1.3" OLED** (SH1106 / SSD1306, I2C): the frame is the picture.
* **1.44" colour TFT** (ST7735S, 128 × 128, SPI, the default build): the same U8g2 code draws two 128 × 64 panels into two 1 KB buffers (`Display::selectPanel()`): the main UI on top, and below it a second live screen (`Ui.cpp lowerScreen()`: the Dashboard, or the Spectrum while the main UI shows the Dashboard; its status bar becomes a header). Colour is added at transfer time: the UI marks rectangles with `tint()` (severity, ISO zone, health, REC, plots, menu bars), lit pixels inside take that colour, the rest is white on black. A row's hash includes its colours, so only changed rows are sent. U8g2 itself has no ST7735 driver: Display.cpp holds a small one (init sequence, address window, RGB565 rows). The panel is write-only and cannot be detected, so it is used when `disp.driver` selects one of its variants (A–D: RAM offset, colour order, inversion) or when no OLED answers on I2C.

Status bar (top 8 px on live screens): mode icon (recording ▶ / idle ■ / capture ●), profile number, alarm icon, ext-mic detected icon, BLE icon (connected = filled), USB icon, battery gauge (%).

The device starts **idle** after power-up (`mon.auto` "Auto record" defaults to off) and in manual analysis (`diag.auto` "Start at boot" defaults to off: no diagnosis, no alarms until Automatic Diagnostic is started), and records only after **Record ▸ Start recording**; "recording" on the display is the App's `MODE_MONITOR`. `AppState::recordMask` is the set of sensors an analysis capture uses right now (enabled, detected, ext mic plugged in and settled); the Record page rows and the Dashboard chips (`Widgets.cpp`, `sensorRecState()`) show it.

### Input

| Context | Rotate | Click | Double-click | Long press |
|---------|--------|-------|--------------|------------|
| Live screens | next / previous screen | screen action (Dashboard: Record page; cursor, axis, source, details) | HOLD toggle (or Measure once when idle) | open Main menu |
| Live screen, cursor on | Spectrum: next / previous peak (`cursorToPeak()`); Envelope, Mic spectrum: one column | next option (axis, source), cursor stays | – | end cursor |
| Menus | move selection | enter / toggle / edit | – | back |
| Editors | change value (accelerated) | confirm | – | cancel |
| Wizards | – / change value | confirm step | – | cancel |

Any input while the screen is dimmed/off only wakes it.

### Live screens (each can be disabled in *Display ▸ Live views*)

`ScreenId` order (`ui/UiInternal.h`); `view.*` flags (`ViewId`) hide screens, and `screenEnabled()` also
skips the Diagnosis while Automatic Diagnostic is off.

0. **Dashboard** (home) – velocity RMS + ISO zone, acc RMS/peak, crest, kurtosis, the strongest velocity line; while Automatic Diagnostic runs also the health score (top right) and the top finding instead of the line; bottom row: REC / IDLE, one chip per sensor (ACC, IMU, MIC, PDM: filled = recorded, outlined = ready, struck = off / missing / unplugged), RPM, dB(A); click = Record page.
1. **Overview** – big velocity RMS, ISO zone bar, acc RMS/peak, crest, kurtosis, RPM.
2. **Waveform** – time signal (click cycles ADXL X/Y/Z, IMU, ext mic, PDM), auto-scale.
3. **Spectrum** – accel/velocity spectrum with 1X-harmonic markers; click = cursor mode (rotate jumps from peak to peak: frequency, order, amplitude), click again = cycle axis.
4. **Peaks** – the strongest lines of the velocity spectrum of one axis: Hz, order, mm/s (click = axis).
5. **Envelope** – envelope spectrum with bearing defect markers (O, I, B, C) and SNRs.
6. **Orders** – bar chart 0.5X … 10X (velocity).
7. **Bands** – six-band method: velocity RMS per band of orders with bars, 1X in the heading; click = axis, then each band's strongest line.
8. **Axes** – X/Y/Z velocity RMS bars labelled radial/axial.
9. **ISO** – severity gauge with zone boundaries for the selected class.
10. **Diagnosis** – (Automatic Diagnostic only) findings with confidence bars and severity; click = details (evidence, advice, sensors).
11. **Acoustic** – dB(A) meter, octave bands, kurtosis, source (ext/onboard), plug status.
12. **Mic spectrum** – audio spectrum with peak markers.
13. **Waterfall** – dithered scrolling spectrogram (click toggles accel/mic).
14. **Trend** – session history of velocity and dB(A).
15. **Environment** – temperature, humidity, pressure, battery.
16. **Level** – bubble level (pitch/roll) for mounting.
17. **System** – battery, BLE name/state, USB, uptime, captures, firmware.

### Main menu tree

```
Main menu
├─ Record ▸             Start / Stop recording, Accelerometer, Onboard IMU, External mic, Onboard mic
│                       (record state, click = on / off), Measure once, Capture gap, Auto record
├─ Live views ▸         (jump to any live screen)
├─ Automatic Diagnostic ▸ Status, Setup (Auto / Machine details), Machine details ▸ (= Machine),
│                       Start / Stop, Results ▸ (findings → details), Learn baseline, Clear baseline,
│                       Alarms ▸ (enable, LED, latch, buzzer, Thresholds ▸, acknowledge),
│                       Start at boot, Min confidence
├─ Machine ▸            Profile 1-4, Name, Type, Point, ISO class, Speed mode, RPM, RPM tol.,
│                       Line freq, Motor poles, Gear teeth, Blades/vanes, Axial axis,
│                       Bearing ▸ (model, balls, ball Ø, pitch Ø, angle, defect orders),
│                       Thresholds ▸ (mode, vel warn/alarm, acc warn/alarm, kurtosis, crest, dB(A), temp, anomaly)
├─ Sensors ▸            ADXL345 ▸ / Onboard IMU ▸ / External mic ▸ / Onboard mic ▸ / Environment ▸
│                       (enable, range, rate, samples, gain …, live raw values, sensor self-test)
├─ Analysis ▸           window, averages, avg mode, velocity band, HF band, envelope bands,
│                       audio FFT size, Six bands ▸ (band 1-6 from, Show bands)
├─ Tools ▸              Bump test, Learn baseline, Clear baseline, Self-test, Level, Raw stream ▸, Hold
├─ Calibration ▸        Accel flat, Accel 6-point, Accel reference, IMU flat, Ext mic SPL,
│                       Onboard mic SPL, Battery, View values, Reset calibration
├─ Data log ▸           enable, interval, log on alarm, log now, view, count, clear
├─ Display ▸            driver, contrast, flip, invert, dim, off, refresh, splash, home, Live views ▸
├─ Units ▸              velocity, acceleration, frequency, temperature
├─ Input ▸              reverse, steps/detent, acceleration, long-press time
├─ Connectivity ▸       Bluetooth, name, live rate, status
├─ Power ▸              auto-sleep, power LED, status LED, cut-off, charge pins, battery info, Sleep now
└─ System ▸             About, Save now, Defaults (keep cal), Factory reset, Reboot, Bootloader
```

## Testing

* `firmware/tests/` — host unit tests of the DSP and the diagnosis engine with synthetic signals (unbalance, misalignment, bearing defects, looseness, cavitation …). Windows: `run_tests.bat` (MSVC), Linux/macOS: `run_tests.sh` (g++/clang).
* GitHub Actions compiles the sketch with `arduino-cli` and runs the host tests on every push.
* `firmware/hardware-tests/` — one sketch per component for breadboard bring-up.
