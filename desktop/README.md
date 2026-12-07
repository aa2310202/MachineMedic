<!-- SPDX-License-Identifier: MIT -->
# MachineMedic Desktop

The MachineMedic dashboard, a native Windows program: **`MachineMedic.exe`**. No install, no
Python needed: copy the file anywhere and double-click it. It connects over **USB** or **Bluetooth LE**, or runs
the built-in **simulator** (Demo) without hardware.

It is built for **manual vibration analysis**: every page shows the measurements as numbers (overall levels,
spectra with labelled peaks and cursors, the **six-band method**, waveforms, sound levels) and leaves the
conclusions to you. The device's automatic fault detection is optional and has its own page, **Automatic
Diagnostic**. The **Test Bench** is a page where you build exactly the plots you need from the raw sensor
streams, watch them live and take timed measurements.

## Get the program

| Option | How |
|--------|-----|
| Build it yourself (2 minutes) | Double-click `desktop\build.bat`. It creates a private Python environment in `%LOCALAPPDATA%\MachineMedic-build`, runs the tests, builds `desktop\dist\MachineMedic.exe` and self-checks it. Needs Python 3.10+ from python.org on the build PC only. |
| From source | `pip install -r desktop/requirements.txt`, then `python desktop/run.py` |

Windows SmartScreen may say "Windows protected your PC" the first time, because the program is not code-signed:
click **More info > Run anyway**. Some antivirus tools are suspicious of PyInstaller one-file programs; build it
yourself from this source if in doubt.

Requirements: Windows 10 or 11 (64-bit). Bluetooth needs a Bluetooth 4.0+ adapter.

## Connect

* **USB**: plug in the board and click **USB**. With one Arduino board it connects right away, otherwise pick the
  port. Close the Arduino Serial Monitor first: a COM port can be open in one program at a time.
* **Bluetooth**: click **Bluetooth**, wait for the scan, pick `MachineMedic-XXXX`. Do not pair the board in the
  Windows settings; the program connects directly.
* **Demo**: no hardware. Pick a fault scenario in the box next to the Demo button (also while connected).

When the link drops (cable, reboot, out of range) the program reconnects by itself and restores what it was doing.

## The Test Bench

![Test Bench](../docs/images/desktop/testbench-dark.png)

A grid of **cards**. Each card shows one sensor in one view:

| Sensor | | Views |
|--------|-|-------|
| ADXL345 | the external accelerometer on the mounting nut | time waveform, spectrum (FFT), spectrogram, envelope spectrum, statistics |
| Onboard IMU | the internal accelerometer of the Nano | same |
| External mic | the KY-037 module | same |
| Onboard mic | the Nano's PDM microphone | same |
| Device readings | temperature, humidity, pressure, battery, tilt, last analysis | read-outs |

* **Add plot** adds a card (sensor > view); every card has quick selectors for sensor, axis (X, Y, Z, all three,
  or the magnitude |a|) and view, a settings panel (gear) and a menu (duplicate, move, reset zoom, rename, save
  PNG, export the shown data as CSV, remove). **Presets** set up common layouts, for example *Accelerometers:
  time + spectrum (external and internal)* or *Microphones: time + spectrum*. **Columns** sets 1-4 per row. The
  layout is saved and comes back next time.
* **Live** streams every sensor that a card uses and redraws continuously (~30 frames/s for waveforms). The chips
  at the top right show each stream's rate and any chunks the link dropped. **Freeze** stops the drawing (the
  stream keeps running) so you can zoom and read values.
* **Measure** records the number of seconds you set from all those sensors at once, then every card shows the whole
  record: waveforms you can zoom through, spectra averaged over the full record (Welch), statistics of the
  record. **Back to live** returns to streaming.
* **Export** saves all plots as one PNG, the measurement as CSV (one file per sensor, with a metadata header),
  the microphones as WAV, or everything as a NumPy `.npz`. **Pin as reference** keeps a measurement as a grey
  trace in every spectrum card, for before/after comparisons (balancing, a new bearing, a tightened bolt).

* **Numbers, not estimates.** Every labelled line shows its frequency **and** amplitude. Under each spectrum a
  table lists the lines, the 0 Hz value (gravity: about 1 g on the vertical axis) and, after you click a line to
  pin the cursor, the cursor with its 2X and 3X, all as exact values. Its rows are fixed (a peak that is not
  found at the moment reads "—"), so the plots stay put while the data updates; the gear's **Table** switch
  hides it. Spectra read in plain g by default (a
  vibration swinging ±0.05 g reads 0.05 g); the card's **Amplitude** setting switches to RMS (the convention of
  the device's own spectra and the ISO zones) or peak-to-peak.
* **Six bands** (a card view for the accelerometers): the velocity in six bands of the running speed (sub-sync,
  1X, 2X, 3X, 4-10X, >10X) as bars and a table with each band's RMS, share, range and largest line. Preset
  *Six-band method: ADXL345 and onboard IMU*.
* **Acquisition** (toolbar): each sensor's sample rate, range and samples, and the running speed the orders and
  bands use, with the resolution, record time and usable bandwidth that follow. The stream restarts with the new
  values.

Card settings: window length; acceleration in g or m/s² (the app's unit setting), velocity (band-limited
integration between the device's `vib.lo` and `vib.hi`), displacement; a band-pass filter and a fixed scale for
waveforms; FFT size, window function (Hann, Hamming, Blackman, flat-top for accurate amplitudes, rectangular),
number of averages and their overlap, RMS or peak-hold averaging, amplitude convention (peak / RMS /
peak-to-peak), the 0 Hz line, log scale, minimum and maximum frequency, number and range of peak labels, the
table; microphones in Pa or dB SPL, optionally A-weighted; the envelope band.

Plots: wheel = zoom, drag = pan, double-click = reset; hover shows the nearest value; on spectra a click pins a
cursor and ticks its harmonics.

| A finished 5 s measurement (ADXL345, three axes) | Both microphones live |
|---|---|
| ![Measured](../docs/images/desktop/testbench-measured-dark.png) | ![Microphones](../docs/images/desktop/testbench-mics-dark.png) |

All page screenshots: [docs/images/desktop](../docs/images/desktop/) (regenerate with
`python desktop/tools/make_screenshots.py`).

Good to know:

* **Firmware 1.3.0 or newer** streams up to four sensors at the same time. Older firmware streams one at a time:
  the Test Bench then streams the sensor of the card you clicked last and says so.
* **USB carries everything at full rate. Bluetooth** (~6 kB/s) averages fast streams down (the chip shows e.g.
  `Ext mic 2,909 Hz (1/11)`), fine for the accelerometers, coarse for audio.
* While the device streams it pauses its own captures (and Automatic Diagnostic, if it runs), so the stream stops
  when you leave the Test Bench or after a measurement.
* Spectra use the firmware's conventions: RMS amplitude per bin, band RMS = power sum / window ENBW, so the
  numbers agree with the device's own analysis.
* Raw streams arrive with the sensor's LSB scale only; the Test Bench applies the accelerometer calibration stored
  on the device (ADXL345 `(raw - offset) x gain`, IMU offset), as the firmware does for its own captures. The
  microphones' dB calibration is already in their stream scale. Exports record what was applied.

## Other pages

| Six Bands | Automatic Diagnostic |
|---|---|
| ![Six Bands](../docs/images/desktop/bands-dark.png) | ![Automatic Diagnostic](../docs/images/desktop/autodiag-dark.png) |

* **Overview**: the measurement summary: overall velocity on the ISO 10816 zone scale of the machine class (a
  reference, not a verdict), the six bands of the main axis, the largest peaks with frequency and amplitude,
  acceleration RMS / peak, crest factor, kurtosis, running speed, sound level, environment, battery, the
  measurement parameters in use (sample rate, samples, resolution, bandwidth, window, averages), **Measure once**
  and **Record**.
* **Vibration**: spectra as acceleration, velocity or displacement (RMS, peak or peak-to-peak; Hz, CPM or orders)
  with harmonic, bearing, 2xLF, gear-mesh and blade-pass markers; **cursors** with exact read-outs (single,
  harmonic, sideband, delta); a six-band overlay; peak table, waveform, envelope spectrum, orders, waterfall.
* **Six Bands**: the six-band method. The velocity spectrum is split into bands of the running speed (sub-sync,
  1X, 2X, 3X, 4-10X, >10X). The band bars and the spectrum (bands shaded, each band's largest line labelled) sit
  side by side, for the ADXL345, the onboard IMU or **both accelerometers** at once; a table with each band's RMS,
  share, range in orders and Hz and largest line; the band history; CSV export. On the page: **Measure** with a
  **measurement time** (that many captures, spectra averaged), **Record** with its **interval** (pause between
  captures), the **running speed** (Auto search window or Manual RPM) and every other measurement setting. When the
  device finds no 1X the page says where it searched and sets the strongest line, or a line you click, as 1X in one
  click.
* **Acoustic**: dB(A), octave bands with their levels, audio spectrum with labelled levels, acoustic envelope,
  waterfall, play/save a clip.
* **Trends**: on-device log download, charts, CSV. **Machine**: profiles, bearing calculator, forcing
  frequencies, ISO class helper, bump test.
* **Automatic Diagnostic** (optional): pick **Auto** (no machine details needed: the device estimates the speed
  and skips the rules that need bearing, gear, blade or pole data) or **Machine details** (the active profile),
  then **Start**. While it runs the device diagnoses every capture: findings with evidence and advice, health,
  alarms and their thresholds, and the healthy baseline are on this page. **Stop** returns to manual analysis.
  Firmware older than 1.4.0 always diagnoses; the page then shows its results and says so.
* **Calibration** (guided wizards), **Settings** (every device setting, generated from the firmware's schema),
  **Device** (info, self-test, wiring diagram, console, reboot/DFU), **Help**.

**Everything a measurement depends on can be set from the app**: the **Measurement setup** button (Overview,
Vibration, Acoustic) and **Acquisition** (Test Bench) open each sensor's sample rate, range, gain and samples,
the FFT window and averaging, the velocity, HF and envelope bands, the six-band edges and the running speed, with
the frequency resolution, record time and usable bandwidth that follow. The Settings page has every other device
setting.

Keyboard: `1`..`9` (or `Ctrl+1`..`9`) switch to the first nine pages, `T` toggles dark/light, `M` measures once,
`F1` opens Help.

## Where things are stored

Preferences (theme, units, last port, the Test Bench layout) are in the Windows registry under
`HKEY_CURRENT_USER\Software\MachineMedic\Desktop`. `MachineMedic.exe --reset-prefs` forgets them. Nothing is
sent anywhere; exports go where you save them.

## Command line

```
MachineMedic.exe [--demo [SCENARIO]] [--usb COM5] [--view testbench] [--theme dark|light] [--reset-prefs]
MachineMedic.exe --selfcheck report.json      # checks imports, pages, demo and streaming; exit code 0 = ok
```

## Developers

Architecture, threading rules and the internal API: [ARCHITECTURE.md](ARCHITECTURE.md). Tests:
`python -I desktop/tests/run_all.py` (offscreen, no hardware). The protocol code is shared with the command line
tool: [`tools/mmproto.py`](../tools/mmproto.py).

License: MIT (the program bundles Qt for Python / PySide6 under the LGPL v3, pyqtgraph (MIT), numpy (BSD),
pyserial (BSD), bleak (MIT) and qasync (BSD)).
