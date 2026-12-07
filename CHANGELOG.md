# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [1.4.0] - 2026-12-06

Manual vibration analysis first: the device and the apps measure and show the numbers, and the analyst draws the
conclusions. Automatic fault detection is optional and has its own place, **Automatic Diagnostic**.

### Added
- **Automatic Diagnostic** (firmware, desktop app). Started from the device (main menu > Automatic
  Diagnostic > Start) or the app, with one of two setups: **Auto** (no machine details needed: the device
  estimates the running speed over the whole plausible range; rules that need bearing, gear, blade or pole data
  are skipped and listed as not assessable) or **Machine details** (the active profile as entered). Start from
  idle also starts recording; Stop clears the findings and ends that recording; ending the recording also stops
  it. Protocol (additive): command `autodiag [status] | autodiag start [auto|profile] | autodiag stop`, event
  `{"t":"event","ev":"autodiag","on":..,"setup":..}`, HELLO key `autodiag`. New setting `diag.setup`; `diag.auto`
  now means "Start at boot" (default off).
- **Six-band method.** The velocity spectrum of every analysed accelerometer axis is split into six bands of the
  running speed (sub-sync, 1X, 2X, 3X, 4-10X, >10X; edges `band.e0..e5`, default 0.2 / 0.8 / 1.2 / 2.2 / 3.8 /
  10.2X, band 6 up to `vib.hi` or 0.45 x the sample rate). Each band gives its RMS and its largest line (frequency
  and amplitude). FEATURES carry `bands` (edges, `hiHz`, `f1`) and per axis `bands` `[[rms, peakHz, peakAmp] x 6]`.
  Device: Bands live screen, Analysis > Six bands. Desktop: the new **Six Bands** page: the band bars (value on
  every bar) and the spectrum with the bands shaded side by side, for the ADXL345, the onboard IMU or both
  accelerometers at once; a table with RMS, share, range in orders and Hz and the largest line; the band history
  over the session; CSV. On the page: Measure with a **measurement time** (`fft.avg` captures, evaluated from the
  averaged spectrum), Record with its **interval** (`mon.gap`), the progress, the running speed (Auto search window
  or Manual RPM) and every measurement setting. When the device finds no 1X (in Auto it searches only within
  `m.rpmtol` of `m.rpm`, default 1480 RPM ± 20 %) the page says where it looked and sets the strongest line, or the
  pinned cursor, as 1X in one click. Also a six-band card and preset in the Test Bench, an overlay on the Vibration
  page and a mini chart on the Overview.
- **Device:** Peaks live screen (strongest lines: Hz, order, mm/s); a **Spectrum cursor** (click: on the highest
  peak, rotate: next / previous peak, read-out `74.2 Hz 3.00X 0.022 g`); the Dashboard in manual analysis shows
  acceleration, crest factor, kurtosis and the strongest line, and warns `CLIPPED: raise range` / `FIFO overrun`.
- **Desktop: numbers everywhere.**
  - Vibration: cursors with exact read-out tables (single: frequency, CPM, order, amplitude, nearest marker;
    harmonic 1X-10X with % and dB of the fundamental; sidebands +-1..+-5 with dB re carrier; delta A-B), peak labels
    with frequency and amplitude, RMS / peak / peak-to-peak detection, number of peak labels, waveform length,
    axial axis, the machine data behind the markers editable on the page.
  - Overview: a manual measurement summary (velocity with the ISO zone as a reference, six bands, largest peaks,
    acceleration RMS / peak, crest factor, kurtosis, speed with its source and confidence, sound level,
    environment, battery, HF acceleration, displacement, and the measurement parameters in use per sensor).
  - Acoustic: octave-band levels as numbers (dB SPL and dB(A)), peak labels with frequency and level, clip length.
  - Test Bench: peak labels with frequency and amplitude, a table under every spectrum (lines, the 0 Hz value,
    a pinned cursor with its 2X and 3X; a fixed set of rows, "—" where nothing is found, so live updates never
    resize a card or move the plots; the y axis only grows); spectra read in plain g by default (Amplitude setting: peak (default),
    RMS or peak-to-peak; gravity shows as about 1 g at 0 Hz on the vertical axis); new card settings: band-pass
    filter for waveforms, minimum frequency, Welch overlap, peak-label range, fixed Y scale, the table.
- **Desktop: everything a measurement depends on is settable.** *Measurement setup* (Overview, Vibration, Six
  Bands, Acoustic) and *Acquisition* (Test Bench): each sensor's sample rate, range, samples, gain and input (and
  the ADXL345 bus), FFT window, averages and their mode, the velocity, HF and envelope bands, the six-band edges
  and the running speed, with the resolution, record time and usable bandwidth that follow. The Test Bench stream
  restarts with the new values. The Overview also edits the ISO class, the capture gap and the measuring point.
- Tests: firmware `test_bands`, `test_autodiag`, `test_settings_record` (105 host tests); golden frame
  `manual_usb.bin`; desktop `test_autodiag`, `test_bands_view`, `test_manual`, `test_testbench` (13 modules).

### Changed
- **The device analyses manually by default.** Without Automatic Diagnostic there is no diagnosis, health score,
  anomaly score, alarm (LED colours, buzzer, banner, log on alarm) and no DIAG frame; LIVE reports alarm level,
  health, top fault and confidence as 0 and the anomaly as NaN; trend records store "no diagnosis" (health and
  anomaly 0xFF). The Diagnosis screen is in the live rotation only while Automatic Diagnostic runs; Diagnosis
  (now "Results") and Alarms moved into the Automatic Diagnostic menu.
- **Measure once** takes `fft.avg` captures ("Measuring 2/4"): their spectra are averaged, the values come from
  the last one; each capture sends its own `capture_start` / `capture_done`.
- **Settings v3.** The record grows from 616 to 644 bytes (new fields appended before the CRC). Settings of 1.0 to
  1.3 are upgraded at the first boot with calibration, profiles, the Bluetooth name and the views kept; "Start at
  boot" (`diag.auto`) is switched off once.
- Desktop: the Diagnosis page became the **Automatic Diagnostic** page (setup, start / stop, results of the run
  or the last run, alarms and thresholds, Acknowledge, the healthy baseline, which moved here from the Machine
  page). The alarm banner and the findings badge appear only while it runs; the status pill says "Manual" or
  "Auto Diagnostic". With firmware older than 1.4.0 (which always diagnoses) the page shows its results and says
  that Start / Stop need 1.4.0.
- Desktop: band values and line amplitudes computed in the app follow the firmware (a band's largest line is the
  line's RMS from the power of its bins / window ENBW; bands end at min(`vib.hi`, 0.45 fs)).
- Desktop simulator: behaves like firmware 1.4.0, with amplitude-corrected Hann spectra (ENBW 1.5) like the
  device's, so a line reads the same in the peak list, the orders, the six bands and the spectrum.
- `tools/mm_cli.py measure` waits for FEATURES when Automatic Diagnostic is off.
- Desktop: `--screenshot` runs use in-memory preferences; the navigation column is wider.
- Desktop over Bluetooth: the device pushes only the ADXL345 Z, ADXL345 envelope and external-mic spectra after an
  analysis; the Six Bands, Vibration and Acoustic pages now fetch every other spectrum they show (IMU, X / Y axes,
  onboard mic, envelopes) after each analysis instead of once, so they no longer show the first capture forever.
  A pushed spectrum that does not arrive (lost frames) is fetched again.
- Firmware size: flash 635,944 B (+9,448), static RAM 218,664 B (+1,008).

### Upgrade notes
- Write down your calibration values before flashing. Going back to 1.3 after 1.4.0 has saved its settings a few
  times loses them (1.3 cannot read the v3 record and falls back to factory defaults).
- After the update the device no longer diagnoses or raises alarms until Automatic Diagnostic is started. For the
  old behaviour at every power-up: main menu > Automatic Diagnostic > Start at boot.
- Desktop 1.3 still connects, but gets no DIAG frames by default and shows trend health as
  missing.

### Added for the first public release (2026-12-07)
- **The MachineMedic Manual** (`docs/manual/MachineMedic-Manual.pdf`): a book-style user and technical manual
  (A4, 166 pages) on the device, the desktop app and how they interact, with textbook-style
  figures and annotated screenshots. It is generated from the Markdown sources in `docs/manual/src`
  (`docs/manual/README.md`).
- A release workflow (`.github/workflows/release.yml`): pushing a tag `v*` builds `MachineMedic.exe` and attaches
  it and the manual to a GitHub release.
- `SECURITY.md`, `CODE_OF_CONDUCT.md`.

### Changed for the first public release
- Display snapshots: the scripted states show only what firmware 1.4.0 can show (the ten self-test items with
  their real names and details, the wizard texts, no health read-out or bell in manual analysis); new scene
  `menu_record_ready`. `make_png.py --docs` now also writes the overview picture of the main README.
- Hardware documentation: the enclosure is case V4 (55 mm high) with the screw-on cover V5 (display window);
  the statements that the repository has no lid are gone.

### Fixed for the first public release
- Documentation: a missing ADXL345 is shown by the struck-through ACC tag and "Missing" on the Record page, not by
  a toast; the accelerometer envelope band is capped at 0.45 x the sample rate (150 to 360 Hz at 800 Hz); the
  self-test detail of the ADXL345 reads "I2C 0x53 0xE5, ST ok".

## 1.3.1 - 2026-12-02

### Changed
- **Device Spectrum screen: acceleration on a linear g axis.** The acceleration views now draw bars on a linear
  scale with a labelled amplitude axis (0, mid and top value in the acceleration unit, 1-2-5 steps, auto-scaled
  to the highest peak) instead of the 10 dB log ticks. The highest peak is marked with a triangle and its
  frequency; the bottom line reads `pk <freq> <amplitude> rms`. Acceleration (X/Y/Z) is now the first option of
  the Spectrum screen and velocity the second, so the TFT lower panel under the Dashboard shows the acceleration
  spectrum in g right away. The velocity views are unchanged (log scale).

## 1.3.0 - 2026-12-02

### Added
- **MachineMedic Desktop: the dashboard as a Windows program** (`desktop/`, `MachineMedic.exe`, one file, no
  install). Python 3.13 + PySide6 (Qt 6) + pyqtgraph + numpy, packaged with PyInstaller. Its pages are
  Overview, Vibration, Acoustic, Diagnosis, Trends, Machine, Calibration, Settings,
  Device and Help; it connects over USB (pyserial) and Bluetooth LE (bleak) and reconnects by itself after a dropped
  link or a reboot, and has a Demo with a firmware simulator
  (`desktop/mmdesk/sim.py`, real frames behind a link). `desktop\build.bat` builds, tests and self-checks it;
  `MachineMedic.exe --selfcheck report.json` checks an installation (imports including the Bluetooth backend,
  every page, the demo, Test Bench streaming).
- **Test Bench** (desktop app): a page of cards, each one sensor (ADXL345, onboard IMU, external mic, onboard
  mic, or the device's readings) in one view: time waveform (acceleration, integrated velocity, sound
  pressure), spectrum (Welch-averaged RMS amplitude: acceleration, velocity, displacement, Pa or dB SPL with
  optional A-weighting, peak labels), spectrogram, envelope spectrum, statistics (RMS, peak, peak-to-peak,
  crest, kurtosis, DC, dominant frequency, velocity RMS, dB SPL / dB(A)). **Live** streams every sensor used by
  a card; **Measure** records N seconds (0.2 to 300) of all of them together and shows the whole record in every
  card; export as CSV, WAV, NumPy `.npz` and PNG; a measurement can be pinned as a grey reference trace; presets
  (both accelerometers time + spectrum, both microphones, three axes, bearing check, everything); the layout is
  saved. The spectra use the firmware's amplitude conventions (single-sided RMS per bin, band RMS = power sum /
  window ENBW).
- **Firmware: raw streaming of several sensors at once**: `stream <adxl|imu|pdm|xmic|all>[,...] [csv]` (spaces
  or commas; `all` = every present sensor). Both microphones can stream together (each has its own half of the
  DSP scratch buffer). The `stream` reply gains `sensors: [{sensor, fs, fsIn, decim, channels}]`, the query
  reply gains `sensors`, HELLO gains `streamMax` (4). Static RAM +312 B (217,656 B), flash 625,384 B.
- `tools/mm_cli.py stream adxl imu -s 10 -o raw.csv` writes one CSV per sensor (`raw_adxl.csv`, `raw_imu.csv`).
- Golden frames `raw_multi_usb.bin` and `raw_multi_ble.bin`; the desktop tests decode every golden file with
  the desktop app's own receive path (`desktop/tests/test_golden.py`).
- CI: a Windows job runs the desktop tests, builds `MachineMedic.exe`, self-checks it and uploads it as an
  artifact.

### Changed
- `RawHeader.seq` counts chunks **per sensor**. The link's staging space and the Bluetooth ~6 kB/s budget are
  shared by the streamed sensors (chunk = floor(stage / sensors / channels) frames). `stream adxl` from an older
  host gets identical RAW frames and the same reply plus `sensors`.
- A second link joins a running stream only with the same set of sensors (`stream busy (adxl+imu on USB)`);
  the device shows "Streaming ADXL+IMU" (or "Streaming 4 sensors").
- `tools/mmproto.py`: `crc16()` uses `binascii.crc_hqx` (the same CRC-16/CCITT-FALSE in C), so the parser keeps
  up with raw audio streams; the table version stays as `crc16_py()` for the tests.
- `.gitignore`: the golden protocol frames (`*.bin`) were hidden by the `*.bin` rule; they
  are test data and are now kept. Desktop build output is ignored.

### Fixed
- While the external microphone streams, the screen now sends one tile row per loop (as during captures): a
  full TFT frame (~37 ms) outlasted the SAADC's 32 ms buffer and samples were lost without a `seq` gap (also
  in 1.2.0 `stream xmic`).
- The stream sink clamped the channel count to 6 while its averaging array holds 3.

### Not verified on hardware
- Multi-sensor streaming: I2C time with the ADXL345 and the IMU together, and USB throughput with both
  microphones at their highest rates (40 + 41.7 kHz, ~170 kB/s, where chunks may drop; the Test Bench shows
  dropped chunks per sensor).
- The desktop app's Bluetooth link (tested with the simulator and the golden frames only).

## 1.2.0 - 2026-11-30

### Added
- **1.44" colour TFT display** (ST7735S, 128 × 128, SPI; the "Nokia 5110" footprint module with RST CE DC DIN
  CLK VCC BL GND): CLK D13, DIN D11, CE D10, DC D9, RST D8, BL via R11 100 Ω on A3 (PWM backlight). It is the
  default display of the build; the 1.3" I2C OLED stays supported as the alternative.
  - The top half shows the same UI as the OLED; the bottom half is a second live screen: the Dashboard, or the
    Spectrum while the top shows the Dashboard. Menus and wizards keep the Dashboard in view.
  - Colour for severity, ISO zone, health, the REC tag and recording sensors, spectra, the battery gauge, menu
    bars and the alarm banner. Display ▸ Contrast is the backlight brightness; Dim and Off use it.
  - The TFT is write-only: it is used when no OLED answers at power-up, or when Display ▸ Driver selects one
    of its variants A–D (glass offset, red/blue order, inversion). Holding the knob at power-on now steps
    through the variants (TFT A → B → C → D, OLED SH1106 ↔ SSD1306).
  - Before deep sleep the controller sleeps and the backlight pin is held low.
- Bring-up sketch `02b_TFT_Test`: frame, colour bars and the variant, switched with the knob.
- Bring-up sketch `02c_TFT_Hello`: the screen on its own writes "MachineMedic" in large letters under a red
  cross (no library; `#define VARIANT` takes the variant found with `02b_TFT_Test`). For a screen that stays
  white it starts with a pin self-test (the Nano reads its five data pins back with pull-up, pull-down and
  driven HIGH / LOW, and names a damaged pin or a line held from outside; key **p** repeats it), and has
  Serial keys: **w** wire check (each data pin switches 0 V / 3.3 V in turn, measured at the
  screen), **s** 8 MHz → 1 MHz → software SPI, **m** minimal start-up (for controllers other than the ST7735S),
  **v** variant, **r** redraw.
- The snapshot program renders the TFT from a simulated ST7735S fed with the firmware's SPI bytes
  (`docs/images/tft/`) and checks the colours, the 180° rotation, the one-row-per-loop rule during captures and
  the power-down.

### Changed
- With the TFT the ADXL345 is only searched on I2C (the TFT takes the SPI pins); an 8-pin board on SPI needs
  the OLED. The wiring diagram, schematic, BOM (U3 TFT, U3B OLED alternative, R11) and the bring-up guide
  follow the TFT.
- The self-test's first row is "Display"; the I2C scanner reports a missing OLED as information.
- **External microphone: a KY-037-type sound sensor module** replaces the TRRS jack and the gooseneck electret.
  The module biases its own capsule, so R2 and the jack are gone; "+" is fed from MICVCC through R1, now 100 Ω
  (the module draws a few mA); AO goes to the TIP net; DO is not used; C3 is 1 nF (the module's bias resistor is
  part of the anti-alias filter). Detection reads AO's level on A2: below 0.3 V the module is not connected,
  above 3.25 V (was 3.00 V) AO sits at the rail. The device, `05_ExternalMic_Test`, the wiring
  diagram, the schematic, the BOM and the guides say "module" / "connected" instead of "jack" / "plugged";
  the setting is now labelled **Mic detect** (`xmic.detect`, key unchanged) and the Record page says **No mic**.
- **The KY-037 module can be wired straight to the Nano**: "+" → 3V3, "G" → GND, "AO" → A0, nothing else. New
  setting **Sensors ▸ External mic ▸ Input** (`xmic.input`): **Direct** (the default) reads A0 single-ended,
  picks the range (0.6 V / gain, 0–0.15 V … 0–3.6 V) from AO's DC level before every record and subtracts the
  record's mean; the module is detected on A0 with the SAADC pull-down. **Circuit** is the network above, now
  optional in the BOM. The setting fills a padding byte of the settings record, so stored settings keep their
  layout (they read Direct). The dB SPL calibration now follows each record's range (`xmicDbOffset()`), the
  same as before for the circuit's x1/x2/x4. `05_ExternalMic_Test` has `MIC_DIRECT` (default 1). The wiring
  diagram shows the direct hookup; the schematic keeps the circuit as the option.
- **Direct input: less noise.** A recording with four bare wires showed a white noise floor about 100 times
  the onboard mic's: AO has no filter, so wideband noise on it (3V3 ripple, the module's chattering
  comparator) folds into the band when sampled. Every sample is now the average of 4 conversions taken back to
  back (8 at 16 / 20 kHz, 16 at 8 kHz; BURST, TACQ 3 µs), which halves that noise and costs < 1.5 dB at 16 kHz.
  The direct hookup gets a recommended noise filter: R1 100 Ω in "+" with C1 10 µF at the module, R3 1 kΩ in
  AO with C3 1 nF from A0 to GND (in the BOM as "recommended"; the wiring diagram, schematic, hardware README
  §5.1, bring-up step 7a and the guides show it), and the module's DO LED must stay fully off. A direct stream
  tracks AO's DC (0.6 Hz high-pass) instead of keeping the level read before the start, which the pull-down
  had offset. `05_ExternalMic_Test` averages like the firmware (key `a` switches it off to compare), prints the
  RMS in counts and the share of white noise, and says when the noise is electrical.

## 1.1.0 - 2026-11-29

### Changed
- The device starts **idle** after power-up and records only after **Record ▸ Start recording**. `mon.auto`
  ("Auto record", was "Auto start") now defaults to off. A settings record written by 1.0.0 is upgraded once
  (settings version 2): Auto record is switched off; calibration, profiles and every other setting are kept.
- A click on the Dashboard opens the new **Record** page instead of the diagnosis list (still on the Diagnosis
  screen and in the main menu). The main menu starts with **Record**, which replaces "Measure now" and
  "Monitoring"; **Capture gap** and **Auto record** moved there from Data log.
- The OLED and the guides say "recording" instead of "monitoring". The protocol is unchanged
  (`monitor on|off`, mode `monitor`).

### Added
- Record page: Start / Stop recording; one row per sensor (accelerometer, onboard IMU, external mic, onboard mic)
  showing what Record does with it (On, REC, Off, Missing, No plug, Wait), where a click switches it on or off;
  Measure once; Capture gap; Auto record. Start refuses when no sensor can record, and a toast lists the sensors
  it records ("Recording: ACC MIC PDM").
- Dashboard bottom row: REC or IDLE, then one chip per sensor (ACC, IMU, MIC, PDM). Filled = being recorded,
  outlined = recorded when Record starts, struck through = off, not detected or not plugged in.
- OLED snapshot checks for the Record page, the Dashboard states and the settings upgrade.

## 1.0.0 - 2026-11-28

### Added
- Firmware for the Arduino Nano 33 BLE Sense (Rev1 and Rev2, auto-detected):
  - ADXL345 driver with SPI/I2C auto-detection, FIFO streaming up to 3200 Hz, datasheet self-test.
  - External electret microphone on the TRRS jack, sampled by the nRF52840 SAADC in differential
    mode with internal gain (no op-amp), plug detection via the bias voltage.
  - Onboard PDM microphone, onboard IMU (LSM9DS1 / BMI270) and environmental sensors.
  - DSP engine: FFT, windows, Welch averaging, envelope demodulation, order analysis,
    ISO 10816 severity, running-speed estimation.
  - Fault diagnosis with sensor fusion: unbalance, misalignment, bent shaft, looseness, bearing
    defects (BPFO/BPFI/BSF/FTF), gear mesh, blade pass, electrical, rotor bar, cavitation, rub,
    sub-synchronous, resonance (bump test) and baseline anomaly detection.
  - OLED user interface with 16 live screens, a complete settings menu and guided wizards.
  - Calibration wizards (accelerometer flat / 6-point / reference, microphones, battery).
  - Machine profiles, trend log in internal flash, alarms with RGB LED.
  - BLE (Nordic UART Service) and USB protocol, raw data streaming, Serial Plotter mode.
- Python CLI and protocol library.
- Wiring diagram, schematic, BOM, bring-up guide and test sketches (nine, one per component).
- Validation: a Monte-Carlo end-to-end campaign through the real analyzers and diagnoser, on synthetic signals.
  Healthy machines stay at 0 % WARNING. At the default 800 Hz rate, 15 of 16 fault scenarios reach 94 % detection or
  better; gear mesh reaches 72 %, because its tone is above the accelerometer bandwidth and only the microphone
  judges it. At 3200 Hz all 16 reach 96 % or better. Limits are in docs/diagnostics.md section 10.
- A golden-frame conformance test shared by firmware and Python tools, and OLED snapshot checks.
- CI: host tests with g++ and clang++, OLED snapshots, Python tests, a rebuild of the golden frames
  from the firmware sources, and a compile of the sketch and all bring-up sketches with a pinned core and libraries.

### Changed (final review before 1.0.0)
- The audio arena is 12288 samples shared by both microphones (external mic up to 8192 while both run, a single
  mic up to 12288); the `pdm.n` and `xmic.n` options are 2048..12288. Static RAM is 217 KB of 256 KB.
- Diagnosis rules re-tuned against the validation campaign: bearing harmonics counted at exact multiples,
  sub-synchronous search in the whitened spectrum, bearing wear from non-synchronous envelope lines, gear mesh
  from the microphone alone.
- `cal` replies report the wizard outcome as `passed`; `ok` is only the command status.
- The ADXL345 self-test passes when each axis reaches the datasheet minimum change.
- Wiring diagram: bias-sense capacitor C5 connected and the power box redrawn; the buzzer resistor is 330 ohm; the
  BOM states that the case has no lid yet.

### Fixed (final review before 1.0.0)
- A raw, CSV or plot stream faster than the link can no longer block commands, including `stream off`.
- The self-test accelerometer step no longer always fails, and a firm press in the encoder step is no longer a cancel.
- A baseline clear requested during a capture no longer erases another profile's baseline after a profile switch.
- A torn trend-log slot no longer stalls or duplicates records in the log download.
- The external-mic bring-up sketch uses the crystal clock and the SAADC errata workaround.
- The golden-frame generator replaces every compile-time build date, so `build.sh` (g++ / clang++) gives the same
  bytes as `build.bat`.
- `baseline learn n` accepts 3..60 captures, the range the device learns. It used to accept 2..100 and silently
  clamp to 3..60.

### Known limitations
- The rules are validated on synthetic signals only; nothing was bench-tested on real machines.
- No phase measurement; the ADXL345 on I2C limits accelerometer bandwidth (about 360 Hz at the default 800 Hz rate).
- The enclosure CAD is open-top; a lid has to be designed.

Version 1.4.0 is the first public release; the earlier versions were not published as GitHub releases.

[1.4.0]: https://github.com/aa2310202/MachineMedic/releases/tag/v1.4.0
