# The live screens {#ch-screens}

::: lead
The device shows its measurements on eighteen live screens, arranged in a ring that you travel by turning the
knob. This chapter goes through them in order: what each one shows, how to read it, and what a click does
there.
:::

## The ring at a glance {#sec-ring}

::: table tab-screens class=small widths=5,17,48,30
The eighteen live screens in the order of the ring.

| # | Screen | Shows | Click |
|---|---|---|---|
| 1 | **Dashboard** | Overall velocity, ISO zone, acceleration, crest factor, kurtosis, strongest line, recording state | Opens the Record page |
| 2 | **Overview** | Velocity against the zone limits, acceleration, crest, kurtosis, speed | All axes → X → Y → Z |
| 3 | **Waveform** | The time signal, 0.32 s | Next source |
| 4 | **Spectrum** | Acceleration or velocity spectrum of one axis | Cursor; then next axis and quantity |
| 5 | **Peaks** | The strongest lines: frequency, order, amplitude | Next axis |
| 6 | **Envelope** | Envelope spectrum with bearing markers | Accelerometer ↔ microphone |
| 7 | **Orders** | Velocity at 0.5X to 10X | Next axis |
| 8 | **Bands** | The six bands of the running speed | Next axis; then each band's strongest line |
| 9 | **Axes** | Velocity or acceleration of X, Y, Z | Velocity ↔ acceleration |
| 10 | **ISO 10816** | Severity gauge with the zones of the machine class | Overall → X → Y → Z |
| 11 | **Diagnosis** | Findings with confidence and severity (Automatic Diagnostic only) | Opens the list of findings |
| 12 | **Acoustic** | dB(A), SPL, kurtosis, octave bands | External ↔ onboard microphone |
| 13 | **Mic spectrum** | Sound spectrum, 50 Hz to 16 kHz | Cursor; then next microphone |
| 14 | **Waterfall** | Spectra over time | Accelerometer ↔ microphone |
| 15 | **Trend** | Velocity or sound level over the session | Velocity ↔ dB(A) |
| 16 | **Environment** | Temperature, humidity, pressure, battery | Opens the details |
| 17 | **Level** | Bubble level | Zeroes the level |
| 18 | **System** | Battery, links, uptime, firmware | Opens the About page |
:::

The values are shown in the units you chose under [[Units]]. Until the first capture has been analysed, a
screen says ((No data yet)) and tells you how to get some. The pictures in this chapter show the demo machine
of this book: a pump at 1,482 RPM with unbalance and an early bearing defect.

## Dashboard and Overview {#sec-dashboard}

The **Dashboard** is the home screen, described part by part in {@fig-dash-anatomy}. It condenses a capture
into six values and adds the state of the recording. Three variants are worth knowing ({@fig-dash-variants}).

::: screens fig-dash-variants cols=3
live_00b_dashboard_idle | Idle: IMU off, no microphone module
live_00d_dashboard_clipped | A capture that clipped
live_00_dashboard | Automatic Diagnostic running
---
Three states of the Dashboard.
:::

* **The sensor tags** on the bottom line have three appearances. *Filled*: the sensor is being recorded now.
  *Outlined*: the sensor is on and will be recorded when you press Record. *Struck through*: the sensor is
  switched off, was not found at power-up, or, for the microphone, the module is not detected.
* **A warning replaces the row of the strongest line**, in manual analysis, when a capture cannot be trusted: ((CLIPPED: raise range)) when the
  signal exceeded the range of the sensor, ((FIFO overrun: data lost)) when samples were lost. Correct the
  cause before you read the numbers above.
* **While Automatic Diagnostic runs**, the health score appears at the top right, and the most likely fault
  with its confidence and severity replaces the strongest line.

The **Overview** shows the overall velocity even larger, on a bar that carries the three zone limits of the
machine class, so you see how far the machine is from the next zone. A click cycles from the overall value
through the three axes.

::: screens fig-overview cols=2
live_01_overview | Overview
var_overview_imperial | The same in inches per second
---
The Overview. The marks on the bar are the limits A/B, B/C and C/D.
:::

## Waveform {#sec-waveform}

The time signal itself: 0.32 seconds of the latest capture, scaled to fill the screen, with its peak value in
the bottom line. Use it to see what crest factor and kurtosis only summarise: whether the signal is a smooth
wave or a row of spikes. A click cycles through the sources that have data: the three axes of the ADXL345
(the main axis first), the onboard accelerometer, the external microphone and the onboard microphone.

::: screens fig-waveform cols=1 cw=62
live_02_waveform |
---
The Waveform of the Z axis: a wave at the running speed, here with a single spike.
:::

## Spectrum {#sec-spectrum-screen}

The spectrum of one axis from 0 Hz to the upper limit of the analysis, 360 Hz at the default sample rate. The
title names the axis and the quantity: ((Z acc g)) or ((Z vel)).

::: screens fig-spectrum cols=3
live_03_spectrum | Acceleration, linear scale
live_03b_spectrum_cursor | With the cursor on the third peak
var_spectrum_orders | Acceleration in m/s²
---
The Spectrum screen.
:::

**Acceleration** is shown first, on a linear scale with three labels on the amplitude axis. The scale adjusts
itself to the highest peak, which carries a small triangle and its frequency. The bottom line repeats that
peak with its amplitude, for example ((pk 24.6 Hz 0.062 g rms)).

**Velocity** uses a logarithmic scale with a tick every 10 dB, so that small lines stay visible next to a
dominant running speed. Short ticks at the top mark the harmonics of the running speed; 1X is labelled.

**The cursor.** The first click places a cursor on the highest peak. Rotating then jumps from peak to peak,
and the bottom line reports the peak under the cursor with frequency, order and amplitude:
((74.2 Hz 3.00X 0.022 g)). A further click, with the cursor on, moves to the next axis and quantity (the main
axis and then the other two, in acceleration and then in velocity) and keeps the cursor. A long press removes the cursor, as do twelve
seconds without input.

## Peaks {#sec-peaks-screen}

The peak list of one axis: up to six lines of the velocity spectrum, strongest first, each with its frequency,
its order and its amplitude in mm/s RMS. This is the screen to read when you want numbers, not a picture.

::: screens fig-peaks cols=2
live_03c_peaks | The Peaks screen
tft_11_peaks | On the colour display: the strongest line in amber
---
The peak list of the demo machine. Five lines are shaft harmonics; the fifth in strength, at 3.59X, is not.
:::

Read the order column first. 1.00X, 2.00X and 3.00X are the shaft and its harmonics. A line whose order is
not a whole number, here 88.62 Hz at 3.59X, comes from something else. For the 6205 bearing of this machine
the outer-race frequency is 3.585X, so this line is the bearing. A click cycles through the axes; a dash in
the order column means that the running speed is not known.

## Envelope {#sec-envelope-screen}

The envelope spectrum shows how often impacts repeat. Small letters above the plot mark where the defect
frequencies of the selected bearing should appear: **O** for the outer race, **I** for the inner race, **B**
for the rolling elements and **C** for the cage. The bottom line gives, for each, how many decibels the line
at that frequency stands above its surroundings.

::: screens fig-envelope cols=2
live_04_envelope | Envelope with bearing markers
info_bearing | The defect frequencies of the selected bearing
---
The Envelope screen and the page [[Machine ▸ Bearing ▸ Defect orders]].
:::

A value of 8 dB or more at one of the markers, preferably with harmonics of the same frequency, is a sign of
a defect at that part of the bearing. Without a bearing selected, the screen says ((No bearing set:
Machine>Bearing)) and shows the spectrum without markers. A click switches to the envelope of the microphone
signal, which often shows bearing defects more clearly than the accelerometer does (Chapter 3 explains why).

## Orders {#sec-orders-screen}

A bar for each multiple of the running speed from 0.5X to 10X, in velocity. The pattern of the bars is the
classic first look of a vibration analyst: one tall bar at 1X suggests unbalance, a tall 2X misalignment, a
long row of harmonics looseness. The top line names the largest bar. A click cycles through the axes. The
screen needs the running speed and otherwise says ((Shaft speed unknown: set RPM or use Auto speed)).

::: screens fig-orders cols=1 cw=62
live_05_orders |
---
The Orders screen of the demo machine: 1X dominates.
:::

## Bands {#sec-bands-screen}

The six-band method on one screen. The heading shows the running speed that was used to cut the bands. Each
row is one band: its range in orders, a bar, and its velocity in mm/s RMS.

::: screens fig-bands cols=3
live_05b_bands | The six bands as bars
live_05c_bands_peaks | The strongest line of each band
tft_10_bands | On the colour display
---
The Bands screen of the demo machine. Band 2, from 0.8X to 1.2X, holds 3.92 of the 4.12 mm/s.
:::

A click cycles through the three axes and then through the same three axes in a second form, which replaces
the bars with the frequency and amplitude of each band's strongest line. On the colour display the largest
band is amber. A dotted bar means that the band lies outside the velocity band of the analysis
(from `vib.lo` to `vib.hi`, limited to the bandwidth of the sensor). The band edges are
settings ([[Analysis ▸ Six bands]]); Chapter 9 explains how to use the method.

## Axes {#sec-axes-screen}

The velocity of each axis side by side, labelled **radial** or **axial** according to
[[Machine ▸ Axial axis]]. A click switches to acceleration. Compare the axial bar with the radial ones: an
axial value above about half of the radial points to misalignment, whereas unbalance is mostly radial.

::: screens fig-axes cols=1 cw=62
live_06_axes |
---
The Axes screen: X is the axial direction here.
:::

## ISO 10816 {#sec-iso-screen}

A half-circle gauge with the four zones of the machine class and a needle at the measured velocity. The top
line states the meaning of the zone in words and the class in use. A click cycles from the overall value
through the axes.

::: screens fig-iso cols=1 cw=62
live_07_iso |
---
The ISO 10816 screen: 4.12 mm/s is zone C for a machine of class II.
:::

## Diagnosis {#sec-diagnosis-screen}

This screen belongs to Automatic Diagnostic. While that is off, the ring skips it; reached through
[[Live views]] it says ((Auto Diagnostic off)) and where to start it. While it runs, the screen lists the
findings, each with a confidence in per cent and a severity, under a line with the health score and the
anomaly score.

::: screens fig-diagnosis cols=3
live_08_diagnosis | Diagnosis
diag_list | The list of findings
diag_detail | One finding in detail
---
The Diagnosis screen and the two pages behind it.
:::

A click opens the **list**. The bottom line shows the evidence for the selected finding. A click on a finding
opens its **detail** page: the sensors that contributed, the evidence, and what to do. Rotate to scroll, click
for the next finding, long press to go back. Faults that could not be judged because a sensor or a machine
detail is missing are listed at the end as *Not assessed*.

## Acoustic and Mic spectrum {#sec-acoustic-screen}

The **Acoustic** screen is a sound level meter: the A-weighted level in large digits, the unweighted sound
pressure level and the kurtosis of the sound below it, and a bar for each octave band from 63 Hz to 16 kHz.
The bottom line names the microphone in use; a click switches between the two.

::: screens fig-acoustic cols=2
live_09_acoustic | Acoustic
live_10_micspec | Mic spectrum
---
The two sound screens.
:::

The **Mic spectrum** screen shows the sound spectrum on a logarithmic frequency axis from 50 Hz to 16 kHz,
with markers on its peaks. A click starts a cursor that moves column by column; a click with the cursor on
switches the microphone.

::: caution Absolute levels need calibration
Until a microphone has been calibrated against a known level (Chapter 11), its decibel values are based on a
typical sensitivity and can be several decibels off. Differences between two readings of the same microphone
are meaningful without calibration.
:::

## Waterfall and Trend {#sec-waterfall-screen}

The **Waterfall** stacks the spectra of successive captures: each capture adds a row at the top, time runs
downwards, frequency to the right, and denser dots mean a stronger line. It is the screen for run-ups and
coast-downs. A line that moves with the speed belongs to the shaft; a line that stays where it is while the
speed changes is a resonance of the structure.

The **Trend** screen plots the overall velocity of the captures of this session, with the present and the
largest value below. A click switches to the sound level. For records that survive a power-off, use the trend
log of Chapter 12.

::: screens fig-waterfall cols=2
live_11_waterfall | Waterfall
live_12_trend | Trend
---
The two history screens. Both fill while the device records.
:::

## Environment, Level and System {#sec-env-screen}

::: screens fig-env cols=3
live_13_environment | Environment
live_14_level | Level
live_15_system | System
---
The three service screens.
:::

**Environment** shows temperature, humidity and barometric pressure from the sensors on the Nano, and the
battery voltage. The temperature is that of the air inside the case, a few degrees above the room; it is not
the temperature of the machine.

**Level** is a bubble level driven by the accelerometer. It shows pitch and roll and helps to set the device
square on a surface. A click declares the present position to be level.

**System** collects the facts you need when something does not work: battery, the Bluetooth name and state,
whether a USB host is connected, the time since power-up, the number of captures and the firmware version. A
click opens the About page with the board revision and the sensors found.

## Messages over the screen {#sec-overlays}

Two kinds of message can appear on top of any screen ({@fig-overlays}).

::: screens fig-overlays cols=3
ovl_record_toast | A toast after Start recording
ovl_alarm_banner | An alarm banner
wiz_measure | The progress of Measure once
---
Messages and progress.
:::

A **toast** is a short note that disappears by itself. An **alarm banner** appears only while Automatic
Diagnostic runs, when a warning or an alarm is raised: a click acknowledges it, any other gesture dismisses
it. A **progress page** covers the screen while a single measurement or another task runs; a long press
cancels the task.
