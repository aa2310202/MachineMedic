# MachineMedic user manual

MachineMedic is a handheld vibration and sound monitor for rotating machines
(motors, pumps, fans, compressors, gearboxes, spindles). You screw it onto a
machine, turn the knob, and it measures how hard the machine shakes and how
that compares with the ISO 10816 severity zones, and shows you the numbers
behind it: spectra, the strongest lines with their orders, the **six bands**
of the velocity spectrum, envelope, sound. You read them yourself (manual
analysis, [6.6](#66-manual-analysis-iso-zone-peaks-and-the-six-bands)).
If you want, **Automatic Diagnostic** also names the fault the machine most
likely has (unbalance, misalignment, looseness, bearing defects, ...), with a
health score from 0 to 100 and alarms ([6.7](#67-automatic-diagnostic)). It is
off until you start it.

This manual describes firmware **1.4.0**. Every screen picture was rendered by
the real firmware UI code. The pictures show the 1.3" OLED; the 1.44" colour
TFT shows the same screens in colour, with a second live screen below them
([4.0](#40-the-144-colour-tft)).

| If you want to ... | Go to |
|---|---|
| Switch on and take a first measurement | [1. Getting started](#1-getting-started) |
| Know what the knob does in each screen | [2. Controls](#2-controls) |
| Mount the sensor and the microphone | [3. Mounting](#3-mounting) |
| Understand each number on the screen | [4. The live screens](#4-the-live-screens) |
| Find a setting | [5. Menu tree and settings](#5-menu-tree-and-settings) |
| Do a measuring job properly | [6. Measuring workflows](#6-measuring-workflows) |
| Read the spectrum yourself (six-band method) | [6.6 Manual analysis](#66-manual-analysis-iso-zone-peaks-and-the-six-bands) |
| Let the device diagnose faults and raise alarms | [6.7 Automatic Diagnostic](#67-automatic-diagnostic) |
| Use the desktop app, its Test Bench or the USB console | [10. Desktop app and USB console](#10-desktop-app-and-usb-console) |
| Calibrate | [calibration.md](calibration.md) |
| Fix a problem | [troubleshooting.md](troubleshooting.md) |
| Build or wire the device | [bring-up.md](bring-up.md) and [../hardware/README.md](../hardware/README.md) |
| Know how the diagnosis works | [diagnostics.md](diagnostics.md) |

---

## 1. Getting started

### 1.1 Power on

1. Charge the battery first if you can: connect a 5 V adapter to the TP4056
   USB-C socket. (The Nano's own micro-USB port is for programming and data.)
2. Flip the slide switch (S1) to ON. With S1 off the device draws almost
   nothing from the cell.
3. The logo appears while the sensors are detected (about 1 to 3 s; a Rev2
   Nano needs about a second to load the BMI270 firmware). The splash lists the
   step it is on: "Accelerometer...", "Onboard IMU...", "Sensors...",
   "Bluetooth...".
4. The **Dashboard** (home screen) appears and the device is **idle**: it
   records nothing until you press **Record** (the bottom line says **IDLE**
   and "Click to record"). Click the knob to open the **Record** page, check
   which sensors are on, and choose **Start recording**. The first results
   arrive after one capture, about 3 seconds. To record by itself at every
   power-up, switch on **Record ▸ Auto record**.
5. The device analyses what it records and shows the numbers (**manual
   analysis**). It names faults, scores the health and raises alarms only
   while **Automatic Diagnostic** runs (main menu ▸ Automatic Diagnostic ▸
   Start, [6.7](#67-automatic-diagnostic)); it is off after power-up unless
   **Start at boot** is on.

![Boot splash](images/oled/boot_splash.png)

If the ADXL345 is enabled but not found, its **ACC** tag on the Dashboard is
struck through and the Record page lists it as "Missing"; the device then works
with the onboard IMU. See [troubleshooting.md](troubleshooting.md).

### 1.2 Boot rescue: the display shows garbage or nothing

The device works with two displays: the **1.44" colour TFT** (ST7735S, on SPI)
and the **1.3" OLED** (on I²C). It uses an OLED that answers at power-up, and
otherwise the TFT. Both come in variants that look alike:

* 1.44" TFT modules differ in where the glass sits in the controller's memory,
  in the order of red and blue, and in inversion: variants **A** (most
  modules), **B**, **C** and **D**. A wrong variant shows a line of noise at an
  edge, swapped red and blue, or a white background.
* 1.3" OLED modules use an **SH1106** or an **SSD1306** controller. A wrong one
  shifts the picture by two pixels or shows noise at the right edge.

To pick the next variant:

1. Switch the device off.
2. **Hold the knob pressed** and switch it on.
3. Keep holding for about **1 second**. The device picks the next variant
   (TFT: A → B → C → D → A; OLED: SH1106 ↔ SSD1306), stores it, and shows it
   on the splash, e.g. "Display: TFT 1.44 B". Release the knob once you see the
   text (it also continues after 8 s).
4. If the picture is still wrong, repeat. The bring-up test sketch
   `02b_TFT_Test` shows the TFT variants side by side.

You can also set it in the menu (Display ▸ Driver) once you can read the
screen. Boot rescue is skipped when the device wakes from deep sleep, because
that wake-up is itself a knob press.

### 1.3 Your first measurement in two minutes

1. Screw the device onto the machine (see [Mounting](#3-mounting)).
2. Open the menu (long press) ▸ **Machine** and set at least **Shaft speed**
   (RPM on the nameplate) and **ISO class**. See [6.1](#61-set-up-a-machine-profile).
3. Return to the live screens (long press until the menu closes).
4. On the **Dashboard**, click the knob: the **Record** page opens. Check the
   sensor rows (**On** = will be recorded; click a row to switch that sensor on
   or off), then click **Start recording**.
5. Read the **Dashboard**: velocity RMS with its ISO zone, acceleration,
   crest factor and kurtosis, the strongest line of the spectrum, and on the
   bottom line **REC** with the sensors being recorded. Turn the knob to look
   at the Spectrum, the **Peaks** and the **Bands** and the other screens
   ([6.6](#66-manual-analysis-iso-zone-peaks-and-the-six-bands)). To stop,
   click the Dashboard again and choose **Stop recording**.
6. For a fault diagnosis with health score and alarms: Menu ▸ **Automatic
   Diagnostic** ▸ **Start** ([6.7](#67-automatic-diagnostic)).

---

## 2. Controls

One rotary encoder with push button (KY-040) controls everything.

| Gesture | What it is |
|---|---|
| **Rotate** | Turn the knob one click (detent). Turning fast gives bigger steps in number editors (Input ▸ Acceleration). |
| **Click** | Press and release. |
| **Double-click** | Two clicks within 0.3 s. Only used on the live screens. |
| **Long press** | Hold for 0.6 s (adjustable: Input ▸ Long press, 300 to 2000 ms). |

### 2.1 What each gesture does where

| Where | Rotate | Click | Double-click | Long press |
|---|---|---|---|---|
| **Live screens** | Next / previous live screen | Screen specific: cycle axis, source or option; open a detail page (see section 4). On a spectrum screen the first click starts the **cursor** | Idle: take one **measurement**. While recording or in any other mode: **hold** or release the results (pause icon in the status bar) | Open the **main menu** (ends the cursor first if it is on) |
| **Live screen, cursor on** | Spectrum: jump to the next / previous **peak**. Envelope, Mic spectrum: move the cursor column by column | Next option (axis or source), keeps the cursor | - | End the cursor mode (also ends after 12 s without input) |
| **Alarm banner** (only while Automatic Diagnostic runs) | Dismisses the banner | **Acknowledges** the alarm and dismisses the banner | Dismisses | Dismisses |
| **Menu** | Move the selection | Open the item (submenu, editor, page, or run the action) | - | **Back** one level |
| **Option picker** | Move through the options | Select the option and go back | - | Cancel |
| **Number editor** | Change the value (fast turning = larger steps, always within the allowed range) | Apply the value | - | Cancel |
| **Text editor** (names) | Scroll the character wheel | Insert the character; or run the wheel command **OK** (apply), **DEL** (delete before the cursor), **<** and **>** (move the cursor) | - | Cancel |
| **Confirm box** | Choose Cancel (left) or OK (right); Cancel is the default | Execute the choice | - | Cancel |
| **Info and result pages** | Scroll | Close (some pages: next item) | - | Close |
| **Diagnosis list** | Move through findings | Open the detail of the selected finding | - | Back |
| **Finding detail** | Scroll the text | Next finding | - | Back |
| **Wizard running** (bump test, baseline, calibration, measure) | Calibration: adjust the value to enter | Calibration: continue / confirm | - | **Cancel** the task |
| **Wizard result** | Scroll (self-test list) | Close | - | Close |

Good to know:

* **The first input after the screen dimmed or went off only wakes it.** It is
  not executed, so you never trigger something blindly.
* While **Automatic Diagnostic** runs, a latched or new **warning** shows a
  banner (8 s), an **alarm** shows it for 60 s. While you are in a menu a short
  toast ("WARNING: Unbalance") appears instead. In manual analysis there are
  no alarms and no banners.
* While a wizard is running the screen never dims or goes off.
* A **toast** is the short message in the middle of the screen
  ("Settings saved", "Cannot measure now").

![Menu](images/oled/menu_main.png) ![Option picker](images/oled/edit_enum_iso.png)
![Number editor](images/oled/edit_number_rpm.png) ![Name editor](images/oled/edit_text_name.png)
![Confirm](images/oled/edit_confirm_factory.png)

### 2.2 Menu conventions

* The title bar shows the menu name and, in long menus, the position ("3/17").
* Rows show the label on the left and the current value on the right. A
  footer line explains the selected item.
* Menus that have **expert** settings end with an **Advanced** row. It opens a
  second list with the rarely needed settings (the title says "...: advanced").
  Everything marked *Advanced* in section 5 is behind that row.
* Changes are **saved to flash 3 s after the last edit** (and never in the
  middle of a capture). Menu ▸ System ▸ **Save now** writes immediately.
* Settings that need a restart show "Saved - reboot to apply".

---

## 3. Mounting

Good data starts with a rigid mount. A loose sensor measures itself.

The case, the nut and the sensor position are described in
[../hardware/enclosure/README.md](../hardware/enclosure/README.md) and
[../hardware/README.md](../hardware/README.md) (section 7).

### 3.1 The accelerometer (ADXL345, in the case on the nut)

1. **Use the captive nut.** The case has a pocket for an **M5 hex nut** (or a
   nut that suits your machine's stud). Screw the device onto a stud or a
   threaded hole in the machine; the path **machine, stud, nut, plastic,
   ADXL345** is the one the sensor is built around. A magnet or double-sided
   tape is fine for a quick look, but they lose the higher frequencies and
   shift resonances, so compare only like with like.
2. **Z perpendicular to the mounting face.** The ADXL345 sits above the nut, so
   its **Z axis points through the nut into the machine**. Z and one other axis
   are *radial*.
3. **X arrow along the shaft.** A printed **X** arrow is drawn on the case. Turn
   the device so that **X points along the shaft** if the geometry allows. X
   is then the **axial** direction. If you cannot, set **Machine ▸ Axial
   axis** (X/Y/Z/Unknown) to the axis that is really along the shaft.
4. **Where.** Mount on the **bearing housing**, as close to the bearing as you
   can, on bare metal (remove paint flakes and rust, avoid thin sheet-metal
   covers and fan shrouds). Measure the same points every time; give them a
   name with **Machine ▸ Meas. point** (Motor NDE, Motor DE, Driven DE, Driven
   NDE, Gearbox, Other) and use one machine profile per machine.
5. **Check the tilt.** *Tools ▸ Level* is a bubble level for lining up the
   sensor on a flat surface (click zeroes it).

### 3.2 The microphone (external KY-037 module)

* The external microphone is a **KY-037-type sound sensor module** on short
  leads. The small mic symbol appears in the status bar when the firmware
  detects it.
* **Keep it off the case** (the case vibrates with the machine, and a board
  mounted there hears that as sound). Hold or clamp it so the capsule faces the
  bearing housing or casing, **3 to 10 cm** away, **not in a draught** (fan
  outlet, compressed air). Use a foam windscreen outdoors.
* Its blue trimmer was set during the build (AO at about 1–1.5 V when it is
  wired straight to A0, with the module's second LED off); leave it there.
* A steady loud hiss in the Acoustic spectrum, far above the onboard mic,
  is electrical noise: see [troubleshooting](troubleshooting.md#6-microphones)
  (the noise filter of the direct hookup).
* Keep it away from cables and the antenna end of the Nano.
* The onboard PDM microphone (inside the case) is a fallback. Keep its port
  open.

---

## 4. The live screens

Rotate the knob to move through the live screens; the order is fixed and you
can hide screens (Display ▸ Live views). **Tools ▸ Level** and the main menu's
**Live views** list jump to any screen directly. The **Diagnosis** screen is in
the rotation only while Automatic Diagnostic runs.

The order: Dashboard, Overview, Waveform, Spectrum, **Peaks**, Envelope,
Orders, **Bands**, Axes, ISO 10816, Diagnosis, Acoustic, Mic spectrum,
Waterfall, Trend, Environment, Level, System (18 screens).

### 4.0 The 1.44" colour TFT

The TFT has 128 × 128 pixels, twice the OLED's height. The top half shows
exactly what the OLED shows: every live screen, menu, page and wizard in this
manual, at the same size. The bottom half is a **second live screen** with a
grey header:

* the **Dashboard**, under every other screen and under menus and wizards, so
  the overall values (and, while Automatic Diagnostic runs, health and the top
  finding) and the record state stay in view while you work;
* the **Spectrum** while the top half shows the Dashboard (the Overview, the
  Acoustic screen or, while Automatic Diagnostic runs, the Diagnosis if you
  hid the Spectrum).

Colours carry meaning: **severity** grey INFO, yellow WATCH, orange WARN, red
ALARM; **ISO zones** green A, lime B, orange C, red D; **health** green ≥ 80,
yellow ≥ 60, orange ≥ 40, red below; the **REC** tag and the chips of the
sensors being recorded are red; spectra and band bars are cyan, the largest
band and the strongest peak amber; menu titles blue and the selected row amber;
the battery gauge green, yellow while charging and red when low. The knob
controls the top half only.

![TFT: Dashboard above, Spectrum below](images/tft/tft_00_dashboard.png) ![TFT: Spectrum above, Dashboard below](images/tft/tft_01_spectrum.png) ![TFT: Record page](images/tft/tft_06_record.png) ![TFT: Bands above, Dashboard below](images/tft/tft_10_bands.png)

### 4.1 The status bar (top line of every live screen)

Left to right:

| Element | Meaning |
|---|---|
| Triangle | **Recording** is on (continuous captures), waiting for the next capture |
| Filled square | **Idle** (no capture running) |
| Blinking disc | A capture is running right now |
| Hourglass | A task such as a wizard is busy |
| Stream symbol | Raw streaming |
| Small inverted digit | The active **profile** 1 to 4 |
| Title | The screen name, or on the Dashboard the profile name |
| Pause bars | **Hold** is active, results are frozen |
| Bell | A warning (steady) or an alarm (blinking) is active (only while Automatic Diagnostic runs) |
| Microphone | The external mic module is detected and enabled |
| Bluetooth rune | Bluetooth is ready (outline) or the desktop app is connected (filled) |
| Plug | A USB host is connected |
| Bolt | The battery is charging |
| Number and battery gauge | Charge in percent; blinks when low. Shows **USB** instead if no battery is detected (the device runs from USB) |

### 4.2 Screen by screen

Numbers are shown in your units (Units menu): mm/s or in/s, g or m/s2,
Hz, CPM or orders, C or F. The captures below were made on a demo pump at
1482 RPM with unbalance and an early outer-race bearing defect.

#### Dashboard (home)

![Dashboard, manual analysis](images/oled/live_00c_dashboard_manual.png) ![Dashboard while Automatic Diagnostic runs](images/oled/live_00_dashboard.png)

* **VELOCITY RMS**: the overall vibration velocity (broadband, default 10 to
  1000 Hz, the quantity ISO 10816 judges) in large digits, with the **ISO
  zone** badge (A Good, B Acceptable, C Unsatisfactory, D Unacceptable) for
  the profile's ISO class and the zone's meaning.
* **acc / pk**: acceleration RMS and peak of the primary axis.
* **crest / kurt**: crest factor (peak / RMS, about 3 for a smooth machine,
  above 6 for impacts) and kurtosis (3 = random; above 4 = impacting).
* **peak**: the strongest line of the velocity spectrum (primary axis), its
  frequency (Hz, CPM or orders, Units ▸ Frequency) and amplitude, e.g.
  `peak 24.7 Hz 3.90 mm/s`. If the capture clipped or lost samples the line
  warns instead (`CLIPPED: raise range`, `FIFO overrun: data lost`): the
  numbers above are then not to be trusted.
  Before the first result the line says "Click to record" (idle) or "Waiting
  for results" (recording).
* While **Automatic Diagnostic** runs (right picture): **HEALTH** 0 to 100 at
  the top right (95 and above is a healthy machine, 50 to 75 a clear single
  fault in zone C; `--` until the first diagnosis), and the **top finding**
  with its confidence and severity (INFO, WATCH, WARN, ALARM), or "No faults
  found", replaces the peak line.
* **Bottom line**: the record state, one chip per sensor, then the shaft speed
  in rpm and the sound level in dBA (dropped when they do not fit).
  * **REC** (inverted, with a blinking dot) while recording, measuring or
    streaming; **IDLE** when nothing is recorded; **BUSY** during other tasks.
  * Chips: **ACC** = ADXL345 accelerometer, **IMU** = onboard IMU, **MIC** =
    external mic module, **PDM** = onboard mic.
    **Filled** = being recorded now. **Outlined** = on, recorded when you press
    Record. **Struck through** = not recorded: switched off, not detected, or
    (MIC) the module not detected. The Record page says which.
* **Click** opens the **Record** page (start / stop, sensors). The diagnosis
  list is on the Diagnosis screen (click) and in the main menu.

![Dashboard while idle, IMU off, mic module not detected](images/oled/live_00b_dashboard_idle.png)

#### Overview

![Overview](images/oled/live_01_overview.png)

Big velocity RMS and ISO zone, a bar with the zone limits (A/B, B/C, C/D),
then acceleration RMS and peak, **crest factor** (peak / RMS, about 3 for a
smooth machine, above 6 for impacts) and **kurtosis** (3 = random vibration;
above 4 = impacting, typical for bearing damage), and the shaft speed.
**Click** cycles: all axes (overall) -> X -> Y -> Z.

#### Waveform

![Waveform](images/oled/live_02_waveform.png)

The time signal of 0.32 s with its peak value, auto-scaled to the screen.
**Click** cycles the source: the three ADXL axes (the primary axis first), the
IMU, the external mic, the onboard mic (only sources that have data).

#### Spectrum

![Spectrum](images/oled/live_03_spectrum.png) ![Spectrum with cursor](images/oled/live_03b_spectrum_cursor.png)

The vibration spectrum of the primary axis, 0 Hz to the analysis limit (360 Hz
at the default 800 Hz sample rate). The title shows the axis and the quantity
(`Z acc g` or `Z vel`).

* **Acceleration** (shown first): linear scale with a labelled amplitude axis
  on the left (0, middle and top value in g, or m/s2 under Units). The scale
  fits the highest peak, which is marked with a triangle and its frequency.
  The bottom line shows that peak: `pk 24.6 Hz 0.062 g rms`. Values are RMS
  per FFT bin (a sine of 1 g peak reads 0.707 g).
* **Velocity**: log scale with 10 dB ticks on the left; short ticks at the
  top mark the shaft speed harmonics, **1X** is labelled. The bottom line
  shows the span and the highest peak.

* **Click** starts the **cursor** on the highest peak. **Rotate** jumps to
  the next / previous **peak** (a line at least 6 dB above its surroundings;
  at the last one it stays). The inverted line shows the frequency, the order
  and the amplitude under the cursor: `74.2 Hz 3.00X 0.022 g` (the order only
  when the shaft speed is known).
* **Click again** (cursor on) switches to the next axis / unit
  (acc X, Y, Z then vel X, Y, Z) and keeps the cursor. **Long press** ends
  the cursor (it also ends after 12 s without input).

#### Peaks

![Peaks](images/oled/live_03c_peaks.png)

The strongest lines of the velocity spectrum of one axis (the analysis' peak
list: lines at least 10 dB above the local floor), strongest first, up to six:
frequency (Hz or CPM), **order** of the shaft speed (`3.00X`; `-` when the
speed is unknown) and amplitude in mm/s RMS (in/s under Units). The strongest
one is amber on the TFT. Whole-number orders are shaft harmonics, a non-integer
order that stays put is worth a look (bearing, belt, electrical). **Click**
cycles the axis (the title shows it, `Peaks Z`).

#### Envelope

![Envelope](images/oled/live_04_envelope.png)

The **envelope spectrum** (demodulation) of the ADXL band (150 to 380 Hz by
default, capped at the usable bandwidth: 150 to 360 Hz at 800 Hz sampling) shows repetition rates of impacts, which is how bearing defects reveal
themselves. Markers show the expected **BPFO, BPFI, BSF and FTF** of the
selected bearing; the bottom line shows the defect SNR per frequency, or
"No bearing set: Machine>Bearing". **Click** switches to the microphone
envelope ("Envelope mic").

#### Orders

![Orders](images/oled/live_05_orders.png)

Bar chart of the vibration at 0.5X, 1X, 2X ... 10X shaft speed. A high 1X
points to unbalance, high 2X to misalignment, many harmonics to looseness.
**Click** cycles the axis. Needs a known shaft speed ("Shaft speed unknown:
set RPM or use Auto speed").

#### Bands

![Bands](images/oled/live_05b_bands.png) ![Bands, peak of each band](images/oled/live_05c_bands_peaks.png)

The **six-band method** ([6.6](#66-manual-analysis-iso-zone-peaks-and-the-six-bands)):
the velocity spectrum of one axis cut into six bands at multiples of the
shaft speed, each with a bar and its velocity RMS. The heading line shows the
1X the bands were cut with (`1X = 24.70 Hz`), each row the band in orders
(`0.8-1.2X`; the last one, `10.2X+`, runs up to the top of the velocity band).
The largest band is amber on the TFT; a dotted bar means the band lies outside
the velocity band. **Click** cycles the axis X, Y, Z, then the same three axes
with each band's **strongest line** (its frequency and amplitude) instead of
the bars. The band edges are in Analysis ▸ **Six bands**. Needs a known shaft
speed ("Shaft speed unknown: set RPM or use Auto speed").

#### Axes

![Axes](images/oled/live_06_axes.png)

Velocity (or, after a click, acceleration) per axis, labelled **radial** or
**axial**. A large axial share (above about 50 % of the radial) suggests
misalignment.

#### ISO 10816

![ISO gauge](images/oled/live_07_iso.png)

A half-circle gauge with the zones A to D for the profile's ISO class, the
needle at the measured velocity, the meaning of the zone ("Acceptable") at the
top and the class at the right. **Click** cycles: overall -> X -> Y -> Z.

#### Diagnosis

![Diagnosis](images/oled/live_08_diagnosis.png) ![List](images/oled/diag_list.png) ![Detail](images/oled/diag_detail.png)

Only while **Automatic Diagnostic** runs ([6.7](#67-automatic-diagnostic)):
then it is in the rotation, otherwise it is skipped (reached through the Live
views list it says "Auto Diagnostic off" and where to start it).

![Diagnosis while Automatic Diagnostic is off](images/oled/live_08b_diagnosis_off.png)

The overall severity and the findings, each with a **confidence** in percent
and a severity. **Click** opens the **list**, the selected finding's evidence is
shown in the footer; click a finding for the **detail** (fault, evidence,
what to check, advice). Rotate to scroll, click for the next finding, long
press to go back. Faults that cannot be assessed (a needed sensor or setting
is missing) are listed at the end ("Not assessed"). The same list opens from
Automatic Diagnostic ▸ **Results**.

#### Acoustic

![Acoustic](images/oled/live_09_acoustic.png)

A-weighted **sound level dB(A)**, the calibrated **SPL** and the kurtosis of the
sound, and an **octave-band** bar chart from 63 Hz to 16 kHz. The bottom line
names the microphone used ("ext mic" or "PDM"). **Click** switches mic.
Calibrate the mics ([calibration.md](calibration.md)) before you trust the
absolute dB numbers.

#### Mic spectrum

![Mic spectrum](images/oled/live_10_micspec.png)

Audio spectrum (50 Hz to 16 kHz, logarithmic) with peak markers. **Click** =
cursor (here it moves column by column); a click with the cursor on switches
the microphone.

#### Waterfall

![Waterfall](images/oled/live_11_waterfall.png)

A scrolling spectrogram: each captured spectrum becomes a new row; time runs
from top to bottom, frequency to the right, darker dithering means louder.
Useful for **run-ups and coast-downs** (a line that moves is a speed-related
frequency, a line that stays is a resonance). It builds up while recording.
**Click** switches between accelerometer and microphone.

#### Trend

![Trend](images/oled/live_12_trend.png)

The history of this session: velocity (or dB(A) after a click) over the last
captures. For long-term records use the trend log ([section 8](#8-data-log-and-trends)).

#### Environment

![Environment](images/oled/live_13_environment.png)

Temperature, humidity and pressure of the Nano's own sensors (warm air inside
the case; this is not the surface temperature of the machine). **Click** opens
the details.

#### Level

![Level](images/oled/live_14_level.png)

Bubble level from the ADXL345: pitch and roll. **Click** zeroes it on the
current surface (the title then reads "Level (zeroed)").

#### System

![System](images/oled/live_15_system.png)

Battery voltage and percent, Bluetooth state and name, USB host, uptime,
number of captures and the firmware version. **Click** opens the About page.

### 4.3 Alarm banner and toast

![Alarm banner](images/oled/ovl_alarm_banner.png) ![Toast](images/oled/ovl_toast.png)

The alarm banner appears only while Automatic Diagnostic runs ([section 7](#7-alarms-and-led-colours)).

---

## 5. Menu tree and settings

Open the menu with a **long press** on any live screen. Long press goes back
one level.

```
Main menu
 Record                 start / stop recording, the sensors it records, measure once
 Live views             jump to any live screen
 Automatic Diagnostic   optional: status, setup, start / stop, results, baseline, alarms
 Machine                profile, speed, bearing, thresholds
 Sensors                ADXL345 | Onboard IMU | External mic | Onboard mic | Environment
 Analysis               FFT window, averaging, frequency bands, six bands
 Tools                  bump test, baseline, self-test, level, raw stream, hold
 Calibration            wizards and calibration constants
 Data log               trend records
 Display                driver, brightness, timeouts, which live screens
 Units                  velocity, acceleration, frequency, temperature
 Input                  encoder
 Connectivity           Bluetooth
 Power                  auto-sleep, LEDs, battery cut-off
 System                 about, storage, save, defaults, factory reset, reboot, bootloader
```

Firmware 1.4.0 moved **Diagnosis** (now Automatic Diagnostic ▸ Results) and
**Alarms** into the **Automatic Diagnostic** menu.

![Main menu](images/oled/menu_main.png)

In the tables **Adv** means the setting is behind the menu's *Advanced* row.
Defaults are the values of a new or factory-reset device. The same keys
(`adxl.odr`, `m.rpm`, ...) are what the desktop app and the console use.

### 5.1 Record, Live views, Automatic Diagnostic

**Record** is the first row of the main menu and also opens with a **click on
the Dashboard**. The device starts idle after power-up and records nothing
until you start it here.

![Record page while idle](images/oled/menu_record.png) ![Record page while recording](images/oled/menu_record_rec.png)

| Row | What it does | Range / default |
|---|---|---|
| **Start recording** / **Stop recording** | Starts or stops continuous captures (internally the *monitor* mode). While recording the results refresh after every capture and the trend log is written (manual analysis: the values, no diagnosis; with Automatic Diagnostic also the findings and alarms). The page closes and a toast lists the sensors, e.g. "Recording: ACC MIC PDM". If no sensor can record, it says so and does not start. Stopping the recording also stops Automatic Diagnostic. | action |
| **Accelerometer**, **Onboard IMU**, **External mic**, **Onboard mic** | One row per sensor. The value says what Record does with it: **On** = will be recorded, **REC** = being recorded now, **Off** = switched off, **Missing** = switched on but not detected at power-up (check the wiring), **No mic** = the mic module is not detected, **Wait** = module just connected (about 1 s). **Click** switches the sensor on or off; it is the same setting as Sensors ▸ ... ▸ **Enabled**. | On (all four) |
| **Measure once** | One measurement of the sensors above: **Averages** (Analysis ▸ `fft.avg`) captures in a row. Their spectra are combined as set in **Avg mode** into a fresh average (what the spectrum screens and the apps show); the values (velocity, peaks, bands and, while Automatic Diagnostic runs, the diagnosis) are the analysis of the last capture, as while recording. A progress bar is shown, with more than one capture as "Measuring 2/4"; long press cancels. Works while idle or recording (recording resumes afterwards). Double-click on a live screen does the same while idle. | action |
| **Capture gap** (`mon.gap`) | Pause between captures while recording (0 = back to back) | 0 to 3600 s / 0 |
| **Auto record** (`mon.auto`) | Start recording by itself at power-up. Firmware 1.0.0 did this by default; since 1.1.0 it is off, and an update switches it off once | Off |

**Live views** lists all 18 live screens; click one to jump to it (also to a
hidden one, and to the Diagnosis while Automatic Diagnostic is off).

**Automatic Diagnostic** ([6.7](#67-automatic-diagnostic)) holds everything
the fault diagnosis needs. Manual analysis needs none of it.

![Automatic Diagnostic, off](images/oled/menu_autodiag.png) ![Automatic Diagnostic, running](images/oled/menu_autodiag_running.png) ![Automatic Diagnostic ▸ Alarms](images/oled/menu_autodiag_alarms.png)

| Row (key) | What it does | Range / default |
|---|---|---|
| **Status** | **Running** (green on the TFT) or **Off**; a click explains it in a toast ("Off: manual analysis, no alarms") | |
| **Setup** (`diag.setup`) | **Auto**: assumes nothing about the machine: the speed is found in the spectrum, no bearing, gear, blade or motor data, generic machine type; the faults that need that data are listed as not assessed. **Machine details**: uses the active profile (Machine menu) as entered: speed mode and RPM, type, bearing, gear teeth, blades, motor poles | Auto, Machine details / Auto |
| **Machine details** | The Machine menu of the active profile ([5.2](#52-machine-per-profile)) | submenu |
| **Start** / **Stop** | Start: diagnose every capture; the menu closes and a toast names the setup. From idle it starts the recording too (with no sensor to record it says so and does not start); while recording it joins the running recording. Stop: back to manual analysis; the recording it started stops with it, a recording you started yourself goes on | action |
| **Results** | The findings list ([4.2](#diagnosis)); the row shows how many there are | page |
| **Learn baseline**, **Clear baseline** | As in Tools ([6.5](#65-learn-a-baseline)) | action |
| **Alarms** | Submenu, below | |
| **Start at boot** (`diag.auto`) | Start Automatic Diagnostic (and the recording) at every power-up. Up to firmware 1.3 this key was **Auto diagnose** (diagnose every capture, on by default); the update to 1.4.0 switches it off once | Off |
| **Min confid.** (`diag.minconf`) | Findings below this confidence are not reported | 0 to 100 % / 40 |

**Automatic Diagnostic ▸ Alarms** (they are raised only while Automatic
Diagnostic runs):

| Setting (key) | What it does | Default |
|---|---|---|
| **Alarms** (`al.en`) | Check the thresholds after every diagnosed capture | On |
| **Alarm LED** (`al.led`) | Show warnings and alarms on the RGB LED | On |
| **Latch** (`al.latch`) | Keep an alarm active until it is acknowledged | Off |
| **Buzzer** (`al.buzzer`) | Sound the optional buzzer on D5 (1 beep warning, 3 beeps alarm) | Off |
| **Thresholds** | The alarm limits of the active profile (the same page as Machine ▸ Thresholds) | submenu |
| **Acknowledge** | Clears a latched alarm | action |

### 5.2 Machine (per profile)

The title shows the active profile, `P1 Cooling pump`. The first row,
**Profile**, picks one of four machine profiles. **Everything on this page,
the bearing, the thresholds, the baseline and the bump-test result belong to the
profile.**

Manual analysis uses the **ISO class** (zone), **Speed mode** and **Shaft
speed** (the 1X of the orders, peaks and bands), **Line freq**, **Axial axis**
and the **Bearing** (markers on the Envelope screen). Type, motor poles, gear
teeth, blades and the thresholds only matter to **Automatic Diagnostic**. Its
setup **Machine details** uses this page as entered; the setup **Auto**
ignores speed mode, shaft speed, type, poles, teeth, blades and bearing
(it searches the speed over the whole velocity band) and keeps the ISO
class, the line frequency, the axial axis and the thresholds. The same page
opens from Automatic Diagnostic ▸ **Machine details**.

| Setting (key) | What it does | Range / default | When to change |
|---|---|---|---|
| **Profile** | Switch between 4 profiles (a click opens the list) | 1 to 4 / 1 | One profile per machine or per measuring point you compare often |
| **Name** (`m.name`) | Name shown on screen and in logs. Text editor, up to 15 characters | empty (shows "Machine N") | Always |
| **Type** (`m.type`) | Enables the type-specific fault rules | Generic, Motor, Pump, Fan, Compressor, Gearbox, Spindle / Motor | Always |
| **Meas. point** (`m.point`) | Where the sensor sits; stored with every trend record | Motor NDE, Motor DE, Driven DE, Driven NDE, Gearbox, Other / Motor NDE | Whenever you move the sensor |
| **ISO class** (`m.iso`) | Sets the ISO zone limits A/B, B/C, C/D (below) | see table / ISO I | Always, from the machine's power and foundation |
| **Speed mode** (`m.speed`) | **Auto**: the device finds 1X near the nominal RPM; **Manual**: uses the RPM exactly | Auto, Manual / Auto | Manual for variable-speed drives, or when Auto locks onto the wrong peak |
| **Shaft speed** (`m.rpm`) | Nominal shaft speed (search hint in Auto, exact in Manual) | 30 to 60000 RPM / 1480 | Always |
| **RPM tolerance** (`m.rpmtol`, Adv) | Window of the automatic speed search around the nominal RPM | 1 to 50 % / 20 | Widen if the speed drifts or the nameplate is far off |
| **Line freq** (`m.line`) | Mains frequency, for electrical faults at 2x line | 50, 60 Hz / 50 | In 60 Hz countries |
| **Motor poles** (`m.poles`) | For rotor-bar and slip checks | Unknown, 2, 4, 6, 8, 10, 12 / Unknown | Induction motors |
| **Gear teeth** (`m.teeth`) | Teeth of the gear on this shaft for gear-mesh detection (0 = none) | 0 to 500 / 0 | Gearboxes |
| **Blades/vanes** (`m.blades`) | Fan blades or pump vanes for blade-pass detection (0 = none) | 0 to 64 / 0 | Fans, pumps |
| **Axial axis** (`m.axial`) | Sensor axis along the shaft | X, Y, Z, Unknown / X | If you could not mount X along the shaft |
| **Bearing** | Submenu, below | | |
| **Thresholds** | Submenu, below | | |

**ISO class** options and zone limits (velocity RMS, mm/s; A is up to the first value):

| Option | A/B | B/C | C/D | Use for |
|---|---|---|---|---|
| ISO I <15kW | 0.71 | 1.8 | 4.5 | small machines and motors up to 15 kW |
| ISO II 15-75kW | 1.12 | 2.8 | 7.1 | medium machines |
| ISO III large rigid | 1.8 | 4.5 | 11.2 | large machines on rigid foundations |
| ISO IV large soft | 2.8 | 7.1 | 18 | large machines on soft foundations |
| G2 rigid / flexible | 1.4 / 2.3 | 2.8 / 4.5 | 4.5 / 7.1 | ISO 10816-3 group 2 (15 to 300 kW) |
| G1 rigid / flexible | 2.3 / 3.5 | 4.5 / 7.1 | 7.1 / 11.0 | ISO 10816-3 group 1 (300 kW to 50 MW) |

**Machine ▸ Bearing** (defect frequencies for the envelope analysis):

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Bearing** (`m.brg`) | None, Custom, or one of 18 library bearings (6205-2RS SKF, 6203-2RS SKF, 6000 to 6208 NSK, 6300 to 6306 NSK) | None |
| **Balls** (`m.brg.n`), only with Custom | Number of rolling elements | 3 to 40 / 9 |
| **Ball dia.** (`m.brg.d`), Custom | Rolling element diameter | 0.5 to 100 mm / 7.94 |
| **Pitch dia.** (`m.brg.pd`), Custom | Pitch diameter, about (bore + outer diameter) / 2 | 5 to 500 mm / 39.04 |
| **Contact angle** (`m.brg.ang`), Custom | 0 for a deep-groove ball bearing | 0 to 45 deg / 0 |
| **Defect orders** | Shows BPFO, BPFI, BSF and FTF as multiples of shaft speed and in Hz | page |

Without a bearing the bearing-defect rules are not assessed (the diagnosis
says so). Bearing numbers are printed on the housing (for example "6205").

**Machine ▸ Thresholds** (alarm limits of this profile, checked only while
Automatic Diagnostic runs; also under Automatic Diagnostic ▸ Alarms):

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Alarm mode** (`m.alarm`) | **ISO zones**: velocity warning in zone C, alarm in zone D. **Custom**: use the two velocity levels below | ISO zones, Custom / ISO zones |
| **Vel warning** (`m.velw`), Custom only | Velocity RMS warning level | 0.1 to 50 mm/s / 2.8 |
| **Vel alarm** (`m.vela`), Custom only | Velocity RMS alarm level | 0.1 to 100 mm/s / 7.1 |
| **Acc warning** (`m.accw`) | Acceleration RMS warning level | 0.05 to 16 g / 1.0 |
| **Acc alarm** (`m.acca`) | Acceleration RMS alarm level | 0.05 to 16 g / 3.0 |
| **Kurtosis warn** (`m.kurtw`, Adv) | Kurtosis at which a WATCH is raised (3 = random, more = impacts) | 3 to 20 / 4.0 |
| **Crest warn** (`m.crestw`, Adv) | Crest factor at which a WATCH is raised | 2 to 20 / 6.0 |
| **Sound warn** (`m.dbw`) | A-weighted sound level warning | 40 to 130 dB(A) / 85 |
| **Temp warn** (`m.tempw`) | Temperature warning (onboard sensor) | 0 to 125 C / 55 |
| **Anomaly warn** (`m.anomw`, Adv) | Warning for the deviation from the learned baseline (RMS z-score) | 1 to 20 / 3.0 |

Unit-aware editors: if Units is set to in/s or m/s2, these fields are shown
and entered in that unit.

### 5.3 Sensors

Every sensor submenu has **Enabled**, its capture settings, **Live values** (a
page that shows what the sensor delivers right now) and, for the first four,
**Self-test**.

**Sensors ▸ ADXL345** (the main accelerometer)

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Enabled** (`adxl.en`) | Use the ADXL345 | On |
| **Range** (`adxl.range`) | Full scale: 2g, 4g, 8g, 16g. 16g keeps impacts from clipping | 16g |
| **Sample rate** (`adxl.odr`) | 100, 200, 400, 800, 1600, 3200 Hz. On I2C use **800**; 1600 is experimental; 3200 needs an SPI board. The usable bandwidth is 0.45 x rate (360 Hz at 800) | 800 Hz |
| **Samples** (`adxl.n`) | Samples per axis per capture: 1024, 2048, 4096. Resolution = rate / N (0.39 Hz at 800 Hz and 2048) | 2048 |
| **Bus** (`adxl.bus`, Adv, reboot) | Auto tries I2C (0x53, 0x1D) and then SPI. SPI needs an 8-pin board | Auto |
| Live values | X/Y/Z acceleration, tilt and bus | page |

**Sensors ▸ Onboard IMU** (second vibration sensor: LSM9DS1 on Rev1, BMI270 on Rev2)

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Enabled** (`imu.en`) | Use the onboard IMU | On |
| **Sample rate** (`imu.odr`) | ~100, ~200, ~400, ~800 Hz (nominal; the true rate is measured on every capture) | ~800 Hz |
| **Range** (`imu.range`) | 2g, 4g, 8g, 16g | 4g |
| **Samples** (`imu.n`, Adv) | 256, 512, 1024 | 1024 |
| **Gyroscope** (`imu.gyro`, Adv) | Also read the gyroscope (raw values, streaming) | Off |
| **Magnetometer** (`imu.mag`, Adv) | Also read the magnetometer | Off |

The IMU is used for the analysis when the ADXL345 is missing or disabled.

**Sensors ▸ External mic** (the KY-037 mic module)

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Enabled** (`xmic.en`) | Use the external microphone | On |
| **Input** (`xmic.input`) | **Direct**: the module's AO straight on A0, the range follows AO's level automatically. **Circuit**: through the optional mic circuit on A0/A1/A2 (`hardware/README.md` §5.2) | Direct |
| **Sample rate** (`xmic.rate`) | 8000, 16000, 20000, 32000, 40000 Hz (the mic circuit filters above about 14 kHz) | 32000 Hz |
| **Gain** (`xmic.gain`) | Circuit only: input range **x1 600mV**, **x2 300mV**, **x4 150mV**. x4 for quiet machines, x1 if loud sounds clip. Direct shows "auto" | x4 150mV |
| **Samples** (`xmic.n`, Adv) | 2048, 4096, 8192, 12288 (8192 at most while the onboard mic is also on) | 8192 |
| **Mic detect** (`xmic.detect`, Adv) | Skip the capture when the module is not detected (its AO level on A0, or A2 with the circuit, outside 0.3–3.25 V) | On |

**Sensors ▸ Onboard mic** (PDM microphone on the Nano)

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Enabled** (`pdm.en`) | Use the onboard microphone | On |
| **Sample rate** (`pdm.rate`, Adv) | 16000 or 41667 Hz (41667 extends the band to about 20 kHz) | 16000 |
| **Gain** (`pdm.gain`) | 0 to 80; 0 = -20 dB, 40 = 0 dB, 80 = +20 dB (0.5 dB per step) | 20 |
| **Samples** (`pdm.n`, Adv) | 2048, 4096, 8192, 12288 (it gets what the external mic leaves of 12288) | 4096 |

Changing the PDM gain changes the sound calibration: repeat the Onboard mic SPL
calibration after changing it.

**Sensors ▸ Environment**: **Enabled** (`env.en`, on) and **Interval**
(`env.period`, 1 to 600 s, default 5).

### 5.4 Analysis

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Window** (`fft.win`) | Hann, Hamming, Blackman, Flat-top, Rect. Hann for general use, Flat-top for accurate peak amplitudes | Hann |
| **Averages** (`fft.avg`) | Spectra averaged into each result (1 = none). More averages = a calmer, more reliable spectrum, but a longer wait. **Measure once** takes this many captures | 1 to 16 / 1 |
| **Avg mode** (`fft.avgmode`, Adv) | Linear, Peak hold, Exponential | Linear |
| **Vel band lo** (`vib.lo`) | Low edge of the velocity band. ISO 10816 says 10 Hz; use 2 Hz below 600 RPM | 1 to 100 Hz / 10 |
| **Vel band hi** (`vib.hi`) | High edge (ISO: 1000 Hz; capped at 0.45 x sample rate) | 50 to 1600 Hz / 1000 |
| **HF band from** (`vib.hf`, Adv) | Start of the high-frequency band (bearing and gear energy) | 50 to 1500 Hz / 200 |
| **Env band lo / hi** (`enva.lo` / `enva.hi`, Adv) | Accelerometer envelope band. The upper edge is capped at 0.45 x the sample rate, so the default 150 to 380 Hz gives 150 to 360 Hz at 800 Hz sampling; with the SPI board at 3200 Hz use about 500 to 1400 | 20 to 1500 / 50 to 1600 Hz; 150 / 380 |
| **Mic env lo / hi** (`envm.lo` / `envm.hi`, Adv) | Microphone envelope band | 200 to 15000 / 500 to 20000 Hz; 2000 / 8000 |
| **Audio FFT** (`audio.fft`, Adv) | Audio FFT segment length (Welch averaging): 1024, 2048, 4096 | 4096 |
| **Six bands** | Submenu, below | |

The diagnosis settings (**Start at boot**, formerly *Auto diagnose*, and **Min
confid.**) moved to the Automatic Diagnostic menu ([5.1](#51-record-live-views-automatic-diagnostic)).

**Analysis ▸ Six bands**: where the six bands of the velocity spectrum start,
in orders of 1X ([6.6](#66-manual-analysis-iso-zone-peaks-and-the-six-bands)).
Band 6 runs from its edge to **Vel band hi**. Edges that are not in rising
order are used sorted. Changing them changes the next result; the spectrum
averages do not restart.

![Analysis ▸ Six bands](images/oled/menu_analysis_bands.png)

| Setting (key) | Band | Range / default |
|---|---|---|
| **Band 1 from** (`band.e0`) | 1, sub-synchronous: oil whirl, rub, belts | 0.05 to 1 X / 0.20 |
| **Band 2 from** (`band.e1`) | 2, 1X: unbalance, bent shaft, eccentricity | 0.3 to 1.5 X / 0.80 |
| **Band 3 from** (`band.e2`) | 3, 2X: misalignment, looseness | 0.8 to 2.5 X / 1.20 |
| **Band 4 from** (`band.e3`) | 4, 3X: misalignment, looseness, bearing outer-race tones | 1.5 to 5 X / 2.20 |
| **Band 5 from** (`band.e4`) | 5, 4X to 10X: looseness, blade / vane pass, bearing inner-race tones | 2.5 to 15 X / 3.80 |
| **Band 6 from** (`band.e5`) | 6, above 10X: gear mesh, rotor bars, bearing harmonics, flow | 5 to 50 X / 10.20 |
| **Show bands** | Jumps to the Bands live screen | |

### 5.5 Tools

| Item | What it does |
|---|---|
| **Bump test** | Finds the structure's **natural frequencies** ([6.4](#64-bump-test)). Asks for the number of taps (1 to 10, default 5). |
| **Bump results** | The natural frequencies found by the last bump test of this profile |
| **Learn baseline** | Records the healthy fingerprint ([6.5](#65-learn-a-baseline)); Automatic Diagnostic compares with it. Asks for the number of captures (3 to 50, default 10). |
| **Clear baseline** | Deletes the learned baseline of this profile (confirmation) |
| **Baseline info** | State of the baseline |
| **Self-test** | Checks every sensor, the display, the knob and storage ([troubleshooting.md](troubleshooting.md#self-test-results)) |
| **Test results** | The results of the last self-test |
| **Level** | The bubble level screen |
| **Raw stream** | Sends raw samples to the connected app: ADXL345, Onboard IMU, External mic, Onboard mic; **Stop stream** appears while it runs (it shows the sensor, or how many sensors stream when an app started several). Needs the desktop app or the console on the other end ([10.4](#104-raw-streaming)). |
| **Hold** | Freeze or release the results on screen (same as double-click while recording) |

### 5.6 Calibration

Wizards for the sensors and the battery: see [calibration.md](calibration.md).

| Item | What it does |
|---|---|
| **Accel flat**, **Accel 6-point**, **Accel reference** | ADXL345 offset, gain, gain trim |
| **IMU flat** | Onboard IMU offsets |
| **Ext mic SPL**, **Onboard mic SPL** | Microphone sound level |
| **Battery** | Battery voltage divider |
| **View values** | Current offsets, gains, mic levels and when they were calibrated |
| **Reset calib.** | Back to the default calibration (confirmation) |
| *Advanced*: **ADXL offs X/Y/Z**, **ADXL gain X/Y/Z**, **IMU offs X/Y/Z**, **Ext mic cal**, **PDM mic cal**, **Batt divider** | The stored constants, editable by hand |

### 5.7 Data log

| Setting / item | What it does | Range / default |
|---|---|---|
| **Trend log** (`log.en`) | Store trend records in flash while recording | On |
| **Log interval** (`log.int`) | Time between records | 1 to 1440 min / 10 |
| **Log on alarm** (`log.alarm`) | Also store a record whenever an alarm is raised (alarms exist only while Automatic Diagnostic runs) | On |
| **Log now** | Write a record with the latest results | action |
| **View log** | The stored records, newest first | page |
| **Log status** | Record count, capacity, storage state | page |
| **Clear log** | Erase all records (confirmation) | action |

**Auto record** and **Capture gap** are on the Record page ([5.1](#51-record-live-views-automatic-diagnostic)).

### 5.8 Display

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Driver** (`disp.driver`, reboot) | OLED: SH1106 (most 1.3" modules) or SSD1306. TFT: **TFT 1.44 A** to **D** (see [1.2](#12-boot-rescue-the-display-shows-garbage-or-nothing)). When no OLED answers at power-up the TFT is used, as variant A unless a TFT variant is selected | SH1106 |
| **Contrast** (`disp.contrast`) | Brightness: OLED contrast, or the TFT backlight; previewed live while you edit | 0 to 255 / 200 |
| **Rotate 180** (`disp.flip`) | Turn the picture upside down | Off |
| **Invert** (`disp.invert`) | Dark text on a bright background | Off |
| **Dim after** (`disp.dim`) | Dim the screen after this idle time (0 = never) | 0 to 600 s / 30 |
| **Off after** (`disp.off`) | Switch the screen off after this idle time (0 = never) | 0 to 3600 s / 180 |
| **Refresh** (`disp.refresh`, Adv) | Redraw interval of the live screens | 50 to 1000 ms / 150 |
| **Splash screen** (`disp.splash`) | Show the logo at power-up | On |
| **Home screen** (`disp.home`) | First live screen after power-up (Diagnosis only if Automatic Diagnostic starts at boot, otherwise the Dashboard) | Dashboard, Overview, Spectrum, Diagnosis, Acoustic / Dashboard |
| **Live views** | Submenu: one on/off switch for each of the 17 screens after the Dashboard (Overview, Waveform, Spectrum, Peaks, Envelope, Orders, Bands, Axes, ISO severity, Diagnosis, Acoustic, Mic spectrum, Waterfall, Trend, Environment, Level, System; all on; keys `view.*`, e.g. `view.peaks`, `view.bands`). The Dashboard is always on; the Diagnosis is shown only while Automatic Diagnostic runs | |

Dimming and switching the screen off saves battery. The display is the biggest
consumer after the Nano itself, the TFT backlight even more than the OLED:
Dim lowers it to 1/16 and Off switches it off.

### 5.9 Units, Input, Connectivity, Power, System

**Units**

| Setting (key) | Options / default |
|---|---|
| **Velocity** (`units.vel`) | mm/s (default), in/s |
| **Acceleration** (`units.acc`) | g (default), m/s2 |
| **Frequency** (`units.freq`) | Hz (default), CPM (cycles per minute), Orders (multiples of shaft speed) |
| **Temperature** (`units.temp`) | C (default), F |

Examples of the other units: ![in/s](images/oled/var_dashboard_imperial.png)
![CPM](images/oled/var_spectrum_cpm.png) ![Orders](images/oled/var_spectrum_orders.png)

**Input**

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Reverse** (`enc.rev`) | Swap the turning direction | Off |
| **Steps/detent** (`enc.steps`, Adv) | Quadrature edges per click: 1, 2, 4. The KY-040 has 4 | 4 |
| **Acceleration** (`enc.accel`) | Bigger steps when the knob turns quickly | On |
| **Long press** (`enc.long`, Adv) | Hold time that counts as a long press | 300 to 2000 ms / 600 |
| **Encoder test** | Shows raw turns, clicks and double-clicks. Long press leaves | page |

**Alarms** are in the Automatic Diagnostic menu since firmware 1.4.0
([5.1](#51-record-live-views-automatic-diagnostic)).

**Connectivity**: **Bluetooth** (`ble.en`, on, reboot), **BLE name**
(`ble.name`, up to 15 characters, empty = `MachineMedic-XXXX` from the chip ID,
reboot), **Live rate** (`ble.live`, Adv, 200 to 5000 ms, default 1000: how often
the desktop app receives live values), **Status** (Bluetooth/USB state, name,
address).

**Power**

| Setting (key) | What it does | Range / default |
|---|---|---|
| **Auto sleep** (`pwr.sleep`) | Deep sleep after this long without input while idle (0 = never) | 0 to 240 min / 10 |
| **Power LED** (`pwr.led`) | Green power LED on the Nano (off saves battery) | On |
| **Status LED** (`led.status`) | RGB LED shows activity and, while Automatic Diagnostic runs, warnings and alarms ([7](#7-alarms-and-led-colours)) | On |
| **Cut-off** (`pwr.cutoff`, Adv) | Battery voltage at which settings are saved and the device sleeps | 3.0 to 3.7 V / 3.40 |
| **Charge pins** (`pwr.chgdet`, Adv) | Turn on if the TP4056 CHRG/STDBY pins are wired to D6/D7 to show charging state | Off |
| **Battery info** | Voltage, percent, source, charging, cut-off, divider | page |
| **Sleep now** | Deep sleep; press the knob to wake up | action |

**System**: **About** (firmware, board revision, sensors, uptime, last reset
reason, captures), **Storage**, **Save now**, **Defaults**, **Factory reset**,
**Reboot**, **Bootloader**.

| System action | Effect |
|---|---|
| **Save now** | Write the settings to flash immediately |
| **Defaults** | All settings and profiles back to factory values; **calibration is kept** |
| **Factory reset** | Erases **everything** (settings, calibration, baselines, trend log) and reboots |
| **Reboot** | Unsaved settings are written first, then restart |
| **Bootloader** | Enter the USB bootloader for firmware updates ([section 12](#12-firmware-update)) |

---

## 6. Measuring workflows

### 6.1 Set up a machine profile

1. Menu ▸ Machine ▸ **Profile**: pick a free profile (1 to 4).
2. **Name** it (for example "Cooling pump 2"), set **Type**, **Meas. point**.
3. Set the **ISO class** from the table in [5.2](#52-machine-per-profile).
4. Enter the **Shaft speed** from the nameplate. Keep **Speed mode** at Auto
   unless the speed varies a lot; then use Manual with the actual RPM.
5. If you know them: **Motor poles**, **Gear teeth**, **Blades/vanes**, and the
   **Bearing** (a library bearing or Custom geometry). Automatic Diagnostic
   uses them with the setup **Machine details**.
6. Check the **Thresholds** (ISO zones by default; alarms are raised only
   while Automatic Diagnostic runs).

Switching profiles reloads the profile's settings, baseline and bump test and
clears a running alarm. Four profiles are four machines, or one machine with
several measuring points.

![Machine menu](images/oled/menu_machine.png)

### 6.2 Quick measure (a walk-around)

1. Mount at the measuring point, pick the profile.
2. Either **record**: click the Dashboard ▸ **Start recording** and wait for
   the Dashboard to settle (2 to 3 captures, about 10 s; set **Averages** to 3
   or more for a calmer result). Or take a **single shot**: while idle,
   **double-click** a live screen (or Record ▸ **Measure once**). A capture of
   about 3 s plus analysis takes under 5 s; with **Averages** at 4 the
   single shot takes four captures ("Measuring 2/4").
3. Read the Dashboard, then the Spectrum, Peaks and Bands screens
   ([6.6](#66-manual-analysis-iso-zone-peaks-and-the-six-bands)). **Double-click
   while recording freezes the screen (Hold)** so you can read it at leisure.
4. Write down the point, velocity RMS, ISO zone and the largest band, or use
   **Log now** to store a record. Want a verdict? Start Automatic Diagnostic
   ([6.7](#67-automatic-diagnostic)) and read the Diagnosis screen.

![Measure](images/oled/wiz_measure.png)

### 6.3 Continuous recording (monitoring)

1. Click the Dashboard (or Menu ▸ **Record**), check the sensor rows, then
   **Start recording**. The Dashboard shows **REC** and fills the chips of the
   sensors being recorded. For unattended use, **Record ▸ Auto record** starts
   recording at every power-up.
2. The device captures back to back (Record ▸ **Capture gap** adds a pause
   to save battery), analyses and writes a trend record every **Log
   interval** (default 10 min). While Automatic Diagnostic runs it also
   diagnoses every capture, checks the alarm limits and writes a record on
   every alarm; for unattended monitoring with alarms use Automatic
   Diagnostic ▸ **Start at boot** instead of Auto record.
3. Leave it attached overnight for a duty-cycle picture. Let the screen dim
   (default 30 s) and switch off (180 s); any knob movement wakes it.
4. **Auto sleep never sleeps the device while it records**: it only applies to
   the idle mode. Stop recording (Record ▸ **Stop recording**) to let it sleep.
5. Watch from your PC with the desktop app ([section 10](#10-desktop-app-and-usb-console)).

### 6.4 Bump test

Finds the natural (resonance) frequencies of the structure, so the diagnosis
can tell a resonance from a machine fault.

1. **Stop the machine.** Let the structure come to rest.
2. Menu ▸ Tools ▸ **Bump test**; choose the number of taps (default 5).
3. The device first measures the noise (about 0.6 s, "Measuring noise"): do
   not touch the machine.
4. When the counter shows `0/5` and "Tap 1/5", **tap the structure near the
   sensor** with a soft mallet or a rubber hammer, one tap at a time. Leave
   at least 0.7 s between taps to let it ring down.
5. "Clipped - tap softer" means the tap was too hard for the accelerometer,
   "No data - tap again" means it missed it.
6. After the last tap the **natural frequencies** are shown (up to five) and
   kept; **Tools ▸ Bump results** shows them again. They are used by the
   resonance rule of Automatic Diagnostic; in manual analysis compare them
   with the Peaks: a strong line at a natural frequency points to resonance.

![Bump test](images/oled/wiz_bump.png) ![Bump result](images/oled/wiz_bump_done.png)

### 6.5 Learn a baseline

The baseline is the fingerprint of the **healthy** machine. After it exists,
Automatic Diagnostic reports a deviation ("Anomaly") from it, which is often
the first sign of a developing fault. Learning works with Automatic
Diagnostic on or off.

1. Mount at the measuring point, select the machine's profile and make sure the
   **machine is healthy and running at its normal load and speed**.
2. Menu ▸ Tools (or Automatic Diagnostic) ▸ **Learn baseline**; choose the
   number of captures (3 to 50, default 10).
3. The device takes the captures by itself ("Baseline 4/10"). Do not move the
   device or change the load. A long press cancels.
4. "Baseline learned: 10 captures. Anomaly detection is active." (with
   Automatic Diagnostic off: "... Automatic Diagnostic compares with it.")
5. Check with **Tools ▸ Baseline info**. A baseline belongs to its profile;
   **Clear baseline** removes it. Re-learn after a repair or an overhaul.

![Baseline](images/oled/wiz_baseline.png) ![Baseline done](images/oled/wiz_baseline_done.png)

### 6.6 Manual analysis: ISO zone, peaks and the six bands

This is what the device does out of the box: it measures, and you judge.

1. **How bad?** The **ISO zone** of the overall velocity RMS (Dashboard,
   Overview, ISO screen): **A** newly commissioned machines, **B** acceptable
   for unrestricted long-term operation, **C** unsatisfactory: acceptable only
   for a limited period, plan maintenance, **D** unacceptable, damage
   possible.
2. **Where is the energy?** The **Bands** screen splits the velocity spectrum
   of one axis into six bands at multiples of the shaft speed (1X). The
   largest band points to the family of faults (the defaults; edges in
   Analysis ▸ Six bands):

   | Band | Orders | Typical sources |
   |---|---|---|
   | 1 | 0.2 to 0.8X | sub-synchronous: oil whirl, rub, belts (a belt turns slower than the shaft) |
   | 2 | 0.8 to 1.2X | 1X: unbalance, bent shaft, eccentricity, resonance near running speed |
   | 3 | 1.2 to 2.2X | 2X: misalignment, looseness, bent shaft (2-pole motors: also 2× line frequency) |
   | 4 | 2.2 to 3.8X | 3X: misalignment, looseness; ball-bearing outer-race tones (about 0.4 × balls) |
   | 5 | 3.8 to 10.2X | 4X to 10X: looseness, blade / vane pass, inner-race tones (about 0.6 × balls), 2× line frequency of 4- to 8-pole motors |
   | 6 | 10.2X up to Vel band hi | gear mesh, rotor bars, bearing harmonics, flow and cavitation |

3. **Which line?** The **Peaks** screen lists the strongest lines with their
   order. Whole-number orders (1.00X, 2.00X, 3.00X) are shaft harmonics;
   a non-integer order that stays put (3.59X) is a bearing, a belt or an
   electrical line; the **Spectrum** cursor jumps between the peaks and shows
   frequency, order and amplitude. Compare the axes: a large **axial** share
   (Axes screen) points to misalignment.
4. **Impacts?** Crest factor above about 6 and kurtosis above about 4
   (Dashboard, Overview) mean impacting; the **Envelope** screen with the
   bearing set shows whether the impacts repeat at a bearing defect frequency.
5. **Trend it**: the same point, the same axis, the same speed and load, and
   the trend log ([section 8](#8-data-log-and-trends)). A band that doubles
   matters more than its absolute value.

The bands need the shaft speed (Auto finds it near the nominal RPM, or set it
in Manual). How the bands are computed, and what the device does with them,
is in [diagnostics.md](diagnostics.md#manual-analysis-the-six-band-method).

### 6.7 Automatic Diagnostic

Automatic Diagnostic adds the device's own verdict: findings with confidence
and severity, a health score, the deviation from a learned baseline, and
alarms (LED, banner, buzzer, log on alarm). It is optional and **off after
power-up** unless Automatic Diagnostic ▸ **Start at boot** is on.

1. Menu ▸ **Automatic Diagnostic** ▸ **Setup**: **Auto** if you know nothing
   about the machine (no data needed; the speed is found in the spectrum, and
   faults that need machine data are listed as not assessed), or **Machine
   details** to use the active profile as entered (shaft speed, type, bearing,
   gear teeth, blades, motor poles: Machine menu or Automatic Diagnostic ▸
   Machine details). With Auto the whole analysis of that recording follows
   the same assumptions, for example no bearing markers on the Envelope.
2. **Start**. From idle it starts the recording as well; if a recording runs
   it joins it. The menu closes and the Diagnosis screen appears in the live
   rotation; the Dashboard adds **HEALTH** and the top finding.
3. Read the **Diagnosis** screen ([6.8](#68-reading-the-diagnosis-health-and-alarms)).
   A **Measure once** while it runs is diagnosed too.
4. **Stop** (same row) returns to manual analysis: the findings, the health
   and any alarm disappear, the LED returns to green. If Start began the
   recording, Stop ends it; a recording you started yourself goes on.
   Stopping the recording (Record ▸ Stop recording, or `monitor off`) also
   stops Automatic Diagnostic.

The desktop app can start and stop it as well (its **Automatic Diagnostic**
page; console: `autodiag start [auto|profile]`, `autodiag stop`).

![Automatic Diagnostic menu](images/oled/menu_autodiag.png) ![Dashboard while it runs](images/oled/live_00_dashboard.png)

### 6.8 Reading the diagnosis, health and alarms

* **ISO zone**: see [6.6](#66-manual-analysis-iso-zone-peaks-and-the-six-bands).
  While Automatic Diagnostic runs, zone C raises a warning and zone D an
  alarm (Alarm mode ISO zones).
* **Health** (0 to 100): combines the findings, the overall velocity and the
  thresholds. About 95 for a good machine, 50 to 75 for a single clear fault.
  A **trend** matters more than a single value.
* **Findings**: each has a **confidence** and a **severity** (INFO, WATCH,
  WARNING, ALARM). Weak evidence (confidence under 60 %) is demoted one level;
  findings under 40 % are not shown (Min confid.). Open one to read the
  evidence (for example "1X 4.1 mm/s = 86 % of overall") and the advice.
* **Not assessed** lists faults that cannot be judged because a sensor, the
  RPM, a bearing, gear teeth or blades are missing (with the setup **Auto**
  always the ones that need machine data).
* The accelerometer sees structure-borne vibration up to about 360 Hz at the
  default rate. **Bearings, gears and cavitation lean on the microphone**
  and need it close to the source. The method and its limits are described in
  [diagnostics.md](diagnostics.md).

---

## 7. Alarms and LED colours

Alarms exist only while **Automatic Diagnostic** runs ([6.7](#67-automatic-diagnostic)).
In manual analysis the LED pulses green while the device runs and flashes
blue at every capture; it never shows a warning or alarm colour, and there is
no banner, no beep and no log-on-alarm record. Stopping Automatic Diagnostic
clears a running alarm.

While it runs, an alarm level (INFO, WATCH, WARNING, ALARM) is the worst of: the diagnosis
level, the velocity vs the ISO zones or the custom limits, the acceleration
limits, kurtosis and crest factor (WATCH), and the sound level, the
temperature and the baseline anomaly (WARNING, at **Sound warn**, **Temp
warn** and **Anomaly warn**).

The diagnosis itself counts a loud machine or a high temperature only as a
WATCH indicator, because neither proves a fault. So a loud but healthy
machine can show a WARNING alarm while the Diagnosis screen says WATCH. The
alarm is your limit, and 85 dB(A) is also the usual hearing-protection
level.

| LED | Meaning |
|---|---|
| Green, slow pulse | Running, no warning (in manual analysis always: the LED does not judge the machine) |
| Yellow, slow pulse | WATCH (an indicator is above its limit) |
| Yellow, slow blink | WARNING |
| Red, fast blink | ALARM |
| Cyan, slow blink | A calibration is running |
| Short blue flash | A capture just started |

The LED shows nothing for alarms if Alarm LED is off, and nothing at all if
Status LED is off. A new warning or alarm shows a **banner** on the screen
and (if enabled) beeps the buzzer. Click acknowledges. With **Latch** on, an
alarm stays until acknowledged even if the values return to normal.

![Alarm banner](images/oled/ovl_alarm_banner.png)

---

## 8. Data log and trends

* While recording, a record is written every **Log interval** and on every
  alarm: time, profile, measuring point, velocity, acceleration, kurtosis,
  crest factor, RPM, the 1X and 2X amplitudes, sound level, temperature,
  health, anomaly and the top fault. Up to **1536 records** fit in flash; when full the
  oldest 128 are overwritten. At 10 minutes that is about 10 days.
* Health, anomaly and the top fault exist only while Automatic Diagnostic
  runs. A record written in manual analysis leaves them empty (n/a), and
  alarms (and so records on alarm) do not happen.
* **View log** shows the records newest first (velocity with the health and
  top fault, or with the RPM for a record without diagnosis); **Log status**
  the count and the capacity; **Log now** writes one at once; **Clear log**
  erases them.
* **The clock.** The device has no battery-backed clock. The desktop app (or
  `time <unix>` in the console) sets it when it connects. Records written
  before that show the time since boot ("boot+2h15m"); records written after it
  show the real time.
* **Download** the log with the desktop app (Trends page, CSV export) or
  `python tools/mm_cli.py log -o trend.csv` ([tools/README.md](../tools/README.md)).
* Settings changes and calibration survive power loss (they are stored in the
  same flash region).

![Log view](images/oled/info_logview.png)

---

## 9. Battery and sleep

* **Battery**: one 1200 mAh Li-ion cell, charged by a TP4056 module from a 5 V
  USB-C adapter. The slide switch is in the positive line, so the cell charges
  with the switch in either position.
* **Battery life**: plan for about **35 mA** with the TFT and therefore
  roughly **29 hours** of continuous recording (about **25 mA** and 40 hours
  with the OLED; estimates, measure yours). The display is the largest
  variable: use Dim and Off after, a lower Contrast, a Capture gap, and turn
  off the power LED to extend it.
* **Low battery**: 0.1 V above the cut-off (3.50 V) a toast "Battery low"
  appears and the gauge blinks. When the voltage stays below the **cut-off**
  (default 3.40 V) for 10 s, the device saves its settings and goes into deep
  sleep.
* **Sleep**: Menu ▸ Power ▸ **Sleep now**, or automatically after **Auto sleep**
  (default 10 min) of idleness (no knob action, no USB or Bluetooth link, and
  not recording). Before it sleeps the screen shows "Sleeping - turn knob"
  for 2 s: touch the knob to cancel.
* **Wake** from deep sleep with a **press of the knob**. It restarts like a
  power-up. In deep sleep the sensors, the display and the LEDs are off and the
  processor does not run; the charger keeps charging.
* The battery gauge shows `USB` and the percent is hidden when no battery is
  seen. **Battery info** shows voltage, source, charge state and cut-off.
  Calibrate the battery reading with the **Battery** wizard.

![Battery info](images/oled/info_battery.png)

---

## 10. Desktop app and USB console

### 10.1 The desktop app (Windows) and the Test Bench

`MachineMedic.exe` is the dashboard, a Windows program: no install, copy it anywhere and
double-click it. It is built for **manual vibration analysis** (every page shows the measurements as numbers),
has the optional **Automatic Diagnostic** as a page of its own, and the **Test Bench**. Build it with a
double-click on `desktop\build.bat` (see [../desktop/README.md](../desktop/README.md)); Windows SmartScreen may
ask once because the file is not code-signed (**More info > Run anyway**).

![Test Bench](images/desktop/testbench-dark.png)

* **Connect**: **USB** (connects at once when one Arduino board is plugged in), **Bluetooth** (scans and lists
  `MachineMedic-XXXX`; do not pair it in Windows) or **Demo** (the simulator, with a fault scenario to choose).
  A dropped link reconnects by itself.
* **Pages**: Overview, Vibration, Six Bands, Acoustic, Test Bench, Trends, Machine, Automatic Diagnostic,
  Calibration, Settings, Device, Help. `1`..`9` switch to the first nine, `T` toggles dark/light, `M` measures
  once, `F1` opens Help.

**Manual analysis in the app**

* **Overview**: the measurement summary: overall velocity with its ISO zone (a reference, not a verdict), the six
  bands of the main axis, the largest peaks (frequency, order, amplitude), acceleration RMS / peak, crest factor,
  kurtosis, speed (with its source and confidence), sound level, environment, battery and the measurement
  parameters in use (sample rate, samples, resolution, bandwidth, window, averages). **Measure once** and
  **Record** start measurements.
* **Vibration**: spectra as acceleration, velocity or displacement with markers (1X-10X, bearing tones, 2xLF,
  gear mesh, blade pass). Every labelled peak shows frequency and amplitude. Click the spectrum for a **cursor**:
  *Single* (frequency, CPM, order, amplitude, nearest marker), *Harmonic* (1X-10X of the cursor with % and dB of
  the fundamental), *Sideband* (carrier +-1..+-5 x a spacing you click, type, or take from 1X / 2xLF), *Delta* (two
  cursors, the difference in Hz, CPM, orders and dB). The read-out table can be copied.
* **Six Bands** (the six-band method): the velocity in six bands of the running speed (sub-sync 0.2-0.8X,
  1X 0.8-1.2X, 2X 1.2-2.2X, 3X 2.2-3.8X, 4-10X 3.8-10.2X, >10X), as bars next to the spectrum with the bands
  shaded, for the ADXL345, the onboard IMU or both accelerometers at once; a table with each band's RMS, share,
  range in orders and Hz and its largest line; the band history. Where the energy sits points to the family of
  causes (the table's "typical content" column is a reference, not a diagnosis). On the page: **Measure** with a
  **measurement time** (the device takes that many captures and averages their spectra; 2,048 samples at 800 Hz =
  2.56 s per capture, up to 16), **Record** with its **interval** (the pause between captures), and every
  measurement setting at the bottom.
  The bands need the running speed (1X). In Speed mode **Auto** the device looks for 1X within the RPM tolerance
  (default ±20 %) of the profile's shaft speed; a machine that runs elsewhere (for example 2,930 RPM with the default
  1,480 RPM) gives no 1X and no bands. The page then says where the device looked, names the strongest line of the
  measurement and sets it as 1X with one click (Speed mode Manual + that RPM); you can also click the 1X line in
  the spectrum and press **Use the cursor as 1X**, or type the speed.
* **Measurement setup** (Overview, Vibration, Six Bands, Acoustic) changes everything a measurement depends on:
  each sensor's **sample rate**, range, samples, gain and input, the FFT window, averages and their mode, the
  velocity / HF / envelope bands, the six-band edges and the running speed, and shows the resolution, record time
  and usable bandwidth that follow. The Settings page has every other device setting.
* **Automatic Diagnostic** (optional): choose **Auto** or **Machine details**, press **Start**; findings, health,
  alarms and the baseline are on this page (section 6.7). **Stop** returns to manual analysis.

**The Test Bench** shows only the graphs and values you choose. Each card is one sensor in one view:

| Sensor | Views |
|---|---|
| ADXL345 (the external accelerometer on the nut), Onboard IMU (the internal accelerometer) | Time waveform, Spectrum (FFT), Spectrogram, Envelope spectrum, Statistics, Six bands |
| External mic, Onboard mic | Time waveform, Spectrum (FFT), Spectrogram, Envelope spectrum, Statistics |
| Device readings | temperature, humidity, pressure, battery, tilt, last analysis |

1. Connect over **USB** (Bluetooth works too but averages fast streams to fit its ~6 kB/s).
2. Open **Test Bench** and pick **Presets ▸ Accelerometers: time + spectrum**: the ADXL345 and the onboard IMU,
   each as a live waveform and a live spectrum, side by side (or *Six-band method: ADXL345 and onboard IMU*).
   **Add plot** adds more (for example **External mic ▸ Spectrum (FFT)**); the selectors on each card change
   sensor, axis (X, Y, Z, all three, or |a|) and view; the gear opens its settings (window, units, FFT size,
   window function, averages and overlap, amplitude peak / RMS / peak-to-peak, band-pass filter, fixed scale, log
   scale, A-weighting ...). **Acquisition** sets each sensor's sample rate, range and samples and the running
   speed; the stream restarts with the new values.
3. **Live** streams every sensor a card uses and redraws continuously. Every labelled line shows its frequency
   and amplitude; the table under a spectrum lists them, the 0 Hz value (gravity: about 1 g on the vertical axis)
   and, after a click on the spectrum, the cursor with its 2X and 3X. **Freeze** holds the picture to zoom
   (wheel), pan (drag) and read values (hover).
4. **Measure**: set the seconds (0.2 to 300) and press **Measure**. All the card sensors are recorded together;
   then every card shows the whole record: zoomable waveforms, spectra averaged over the record, statistics of
   the record. **Export** saves it as CSV (one file per sensor), WAV (microphones), NumPy `.npz` or one PNG of
   all cards. **Pin this measurement as reference** keeps it as a grey trace in the spectra, for before/after
   checks. **Back to live** streams again.

Notes: the device pauses its own captures (and Automatic Diagnostic, if it runs) while it streams, so the stream
stops when you leave the Test Bench and after a measurement. Firmware **1.3.0** or newer streams up to four
sensors at once; with 1.2.0 the Test Bench streams the sensor of the card you clicked last. The layout is saved
and restored. Amplitudes in the spectrum tables are the plotted spectrum's values at the line: with the Hann
window a line half-way between two bins reads up to 15 % low, the flat-top window reads within 0.1 %.

### 10.2 USB serial console

Open any terminal at **115200 baud, newline** (Arduino Serial Monitor, PuTTY,
`screen`). The device talks text in a terminal and binary frames to the
desktop app; type `help` for the list. Common commands:

| Command | What it does |
|---|---|
| `help`, `info`, `version`, `status` | List commands, device summary, firmware version, live values |
| `get <key>` / `get all` | Read a setting (for example `get adxl.odr`) |
| `set <key> <value>` | Write a setting, validated (`set m.rpm 2950`); saved after 3 s |
| `save` | Save the settings now |
| `defaults [keepcal]` | Restore the defaults (optionally keeping calibration) |
| `profile [1-4]` | Show or select the machine profile |
| `measure` | One measurement (Averages captures), printed as text with the six bands; with the findings while Automatic Diagnostic runs |
| `monitor [on\|off]`, `hold [on\|off]`, `ack` | Recording (Record on the device), hold, acknowledge an alarm |
| `autodiag`, `autodiag start [auto\|profile]`, `autodiag stop` | Automatic Diagnostic: state, start (optionally choosing the setup: `profile` = Machine details), stop |
| `baseline learn [n]`, `baseline clear`, `baseline status` | Baseline |
| `bump [hits]` | Bump test |
| `cal list`, `cal start <type>`, `cal confirm [value]`, `cal cancel` | Calibration wizards |
| `selftest` | Self-test |
| `log count`, `log get <from> <n>`, `log now`, `log clear` | Trend log |
| `time [unix]` | Read or set the clock |
| `stream <adxl\|imu\|pdm\|xmic\|all> ... [csv]`, `stream off` | Raw streaming of one or several sensors |
| `plot <adxl\|imu\|xmic\|pdm\|off>` | Arduino Serial Plotter output |
| `name [text]` | Bluetooth name (reboot) |
| `stats` | Link statistics |
| `reboot`, `dfu`, `sleep` | Restart, bootloader, deep sleep |

Example (event lines such as `mode single` left out):

```
> get adxl.odr
adxl.odr = 800 Hz
> set m.rpm 2950
OK m.rpm = 2950 RPM
> measure
Measuring... done (1.3 s)  vel 2.31 mm/s [B]  1X 24.6 Hz (1478 RPM)
  bands mm/s: 0.04 2.12 0.41 0.23 0.13 0.10  (from 0.2 0.8 1.2 2.2 3.8 10.2 X)
> autodiag start
Automatic Diagnostic running (setup auto)
> measure
Measuring... done (1.3 s)  vel 2.31 mm/s [B]  1X 24.6 Hz (1478 RPM)
  bands mm/s: 0.04 2.12 0.41 0.23 0.13 0.10  (from 0.2 0.8 1.2 2.2 3.8 10.2 X)
  1. Unbalance            78%  WARNING  1X 4.1mm/s=86% of overall, 2X 9%
```

The complete command list and the binary frame format are in
[protocol.md](protocol.md).

### 10.3 Serial Plotter

1. Open the Arduino IDE **Serial Monitor** (115200 baud, newline) and send
   `plot adxl`. The monitor now fills with numbers.
2. Open **Tools ▸ Serial Plotter** (close the Serial Monitor first if your IDE
   version does not allow both). You see X, Y, Z acceleration live; send
   `plot xmic` or `plot pdm` for the microphone waveform, `plot off` to stop.
3. Plotting works on a USB link in text mode only (not from the desktop app).

### 10.4 Raw streaming

Raw streaming sends the unprocessed samples of a sensor to the app, for
your own analysis. Start it on the device (Tools ▸ Raw stream ▸ sensor) or with
`stream adxl` (add `csv` for a CSV text stream). From firmware 1.3.0 an app can
stream several sensors at once, for example `stream adxl imu` (both
accelerometers), `stream pdm xmic` (both microphones) or `stream all`; the
device menu starts one sensor. The analysis is paused while a stream runs
(status bar shows the stream symbol, the task line e.g. *Streaming ADXL+IMU*).
Use **USB** for high rates: Bluetooth is decimated to what it can carry, and
several sensors share that (the reply of `stream` shows the rate of each sensor
on that link). Two microphones at 32 + 16 kHz need about 100 kB/s, which USB
carries; at their highest rates (40 + 41.7 kHz) chunks may be dropped. Stop
with `stream off`, **Tools ▸ Raw stream ▸ Stop stream**,
or by leaving the desktop app's Test Bench (10.1), which plots and records
several streams for you.

```
python tools/mm_cli.py stream adxl -s 10 -o raw.csv
python tools/mm_cli.py stream adxl imu -s 10 -o raw.csv   # raw_adxl.csv + raw_imu.csv
```

---

## 11. Self-test

Menu ▸ Tools ▸ **Self-test** checks, in this order: **Display** (the OLED
must answer; the TFT cannot answer back, so its row names the variant and the
picture itself is the test), **ADXL345**
(the chip's own self-test on all axes), **IMU**, **Environment**, **PDM mic**,
**External mic** (the module's AO level), **Battery**, **Encoder** (you are
asked to **rotate the knob and then press it**; a long press does not cancel
this step), **BLE**, **Flash**. Each row ends in PASS, FAIL, WARN or skip.
Rotate to scroll the result list; the summary line counts "ok / FAIL / warn /
skip". The last result stays available in **Tools ▸ Test results**.

![Self-test](images/oled/wiz_selftest_done.png)

What each result means and what to do about a failure is in
[troubleshooting.md](troubleshooting.md#self-test-results).

---

## 12. Firmware update

Firmware is built with the Arduino IDE or `arduino-cli`
([../firmware/README.md](../firmware/README.md): board package
`arduino:mbed_nano` 4.5.0, libraries ArduinoBLE 2.1.1, U8g2 2.36.19,
Arduino_BMI270_BMM150 1.2.4).

1. **Note your calibration** (Calibration ▸ View values) and, if possible, export
   the settings from the desktop app. An update that changes the settings format
   starts with factory defaults unless it upgrades them (the release notes in
   [../CHANGELOG.md](../CHANGELOG.md) say which). 1.4.0 upgrades the settings
   of 1.0 to 1.3: calibration, profiles and all other settings are kept, the
   new ones (six bands, Peaks and Bands screens, Automatic Diagnostic setup)
   get their defaults, and Start at boot (formerly Auto diagnose) is switched
   off once.
2. Connect the **Nano's micro-USB** to the computer with a **data** cable.
3. Put the Nano into its bootloader in one of three ways: the menu
   (System ▸ **Bootloader**, confirm), the console command `dfu`, or **double-tap
   the reset button** on the Nano (the orange LED pulses).
4. Upload from the IDE (Upload) or
   `arduino-cli upload --fqbn arduino:mbed_nano:nano33ble -p COM5 firmware/MachineMedic`.
   The port number can change while the bootloader is active. If a sketch
   crashes and the port disappears, double-tap reset and upload again.
5. After the update check **System ▸ About** for the new version and run the
   self-test.

Never use 1200 baud on the port from your own tools: that is the "touch" that
reboots the Nano into the bootloader.

---

## 13. Specifications

| Item | Value |
|---|---|
| Processor | nRF52840 (Arduino Nano 33 BLE Sense Rev1 or Rev2), 64 MHz, 1 MB flash, 256 KB RAM |
| Firmware | 1.4.0; flash use about 636 000 bytes, static RAM 218 664 bytes of 262 144 (arduino-cli, core 4.5.0) |
| Accelerometer | ADXL345 (KS0012 module) on I2C, full-resolution mode (3.9 mg per count in every range), ranges 2/4/8/16 g (default 16 g) |
| Accelerometer rate | 100 / 200 / 400 / **800** (default) / 1600 (experimental) / 3200 Hz (SPI board). Usable bandwidth = 0.45 x rate = **360 Hz at 800 Hz** |
| Capture length | 1024 / 2048 / 4096 samples per axis (default 2048 = 2.56 s at 800 Hz, 0.39 Hz resolution) |
| Velocity band | 10 to 1000 Hz default, capped at 0.45 x sample rate (ISO 10816-1 style RMS) |
| Onboard IMU | LSM9DS1 (Rev1) or BMI270 + BMM150 (Rev2), 2 to 16 g, nominal 100 to 800 Hz, 256 to 1024 samples; used as a second sensor or when the ADXL345 is absent |
| External microphone | KY-037-type module (electret capsule biased on the module). **Direct** (default): AO on A0, single-ended, 12-bit, range 0–0.15 V … 0–3.6 V picked from AO's DC level. Optional **circuit**: differential A0 − A1, gain x1 / x2 / **x4**, filter about 14 kHz. 8 / 16 / 20 / **32** / 40 kHz |
| Onboard microphone | MP34DT05 (Rev1) / MP34DT06 (Rev2) PDM, 16 kHz (default) or 41.667 kHz, software gain -20 to +20 dB |
| Audio capture | 2048 to 12288 samples; one shared 12288-sample arena (external mic at most 8192 while both mics record) |
| Acoustic outputs | dB(A), dB SPL (after calibration), octave bands 63 Hz to 16 kHz, spectrum, envelope, kurtosis |
| Environment | Temperature, humidity, pressure (Rev1: HTS221 + LPS22HB, Rev2: HS3003 + LPS22HB) |
| Display | 1.44" 128 x 128 colour TFT (ST7735S, SPI), main UI on top and a second live screen below; or a 1.3" 128 x 64 monochrome OLED (SH1106 or SSD1306, I²C). 18 live screens |
| Input | KY-040 rotary encoder with push button |
| Machine profiles | 4, each with its own settings, thresholds, baseline and bump test |
| Bearing library | 18 bearings (6205, 6203, 6000 to 6208, 6300 to 6306) plus Custom |
| Alarms | RGB LED, on-screen banner, optional buzzer on D5 (only while Automatic Diagnostic runs) |
| Analysis | Manual by default: ISO zone, spectra, peaks with orders, six bands of orders, envelope, acoustics. Optional Automatic Diagnostic: findings with confidence (unbalance, misalignment, looseness, bearings, gears, ...), health score, baseline anomaly, alarms |
| Trend log | up to 1536 records in flash (ring buffer) |
| Wireless | Bluetooth LE 5, Nordic UART Service (plus Battery and Device Information), name `MachineMedic-XXXX` |
| Wired | USB CDC serial, 115200 baud nominal (any rate works) |
| Power | 1200 mAh Li-ion with TP4056 charger and protection; about 25 mA typical (20 to 30 mA); about **40 h** of recording (estimate) |
| Voltage levels | Everything is 3.3 V; nothing on the device may receive 5 V |
| Operating notes | Not rated for explosive atmospheres or wet environments; not a certified measuring instrument |

### Limits to keep in mind

* The accelerometer cannot see bearing resonances (kHz range) at 800 Hz
  sampling; bearing and gear faults rely on the microphone and on the
  accelerometer's envelope in the 150 to 360 Hz band. See
  [diagnostics.md](diagnostics.md#8-limitations).
* Absolute **dB SPL** needs a microphone calibration; vibration amplitudes
  need a correct mounting and, for best accuracy, a gain calibration.
* One capture measures one point. Measure bearing housings in horizontal,
  vertical and axial directions before concluding.
* The ISO limits are guidance values, not a guarantee.
