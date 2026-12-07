# The analysis pages {#ch-pages}

::: lead
Four pages of the dashboard are the working surface of manual analysis: Overview, Vibration, Six Bands and
Acoustic. This chapter explains each one and the Measurement setup that they share. One rule holds on all of
them: every marked line, every cursor and every band shows its numbers.
:::

## Overview {#sec-pg-overview}

The Overview answers the first question of Chapter 9, *how bad?*, and gives a first answer to the second and
third. It refreshes after every analysis.

::: shot fig-pg-overview-top img/desktop/overview-full.png crop=0,190,2306,672 pad=14
1@t! 0,190,646,672 **Overall velocity** on the scale of the ISO zones, with the zone in words. Below: the zone limits, the velocity of each axis, and the machine class, which you can change here.
2@t! 670,190,806,672 **The six bands** of the main axis, with the running speed, the total and the share of the largest band. The link opens the Six Bands page.
3@t! 1500,190,806,672 **The largest peaks** from the device's peak list: frequency, order, amplitude, and what the line is near (a harmonic, a bearing frequency, twice the line frequency).
---
The top row of the Overview.
:::

The gauge is a reference, not a verdict: it shows where the measured velocity lies among the zone limits of
the class you chose. In manual analysis nothing on this page judges the machine.

::: shot fig-pg-overview-kpi img/desktop/overview-full.png crop=0,886,2306,446 pad=14
---
The single values. Each tile gives the value, its unit and one line of context: which axis, a second related
value, or a plain-language reading such as *normal* or *strong impacting*.
:::

::: table tab-pg-kpi widths=26,74
The tiles of the Overview.

| Tile | Shows |
|---|---|
| **Acceleration RMS**, **Acceleration peak** | Of the main axis; the peak tile adds the peak-to-peak value. |
| **Crest factor**, **Kurtosis** | With a reading in words. |
| **Running speed** | In RPM, with the 1X frequency, whether it was found automatically or entered, and the confidence. |
| **Sound level** | dB(A) of the external microphone, with its SPL and peak and the level of the onboard microphone. |
| **Environment**, **Battery** | Temperature, humidity and pressure; charge and voltage. |
| **HF acceleration** | The RMS acceleration above the HF band edge (200 Hz by default). |
| **Displacement p-p** | Peak-to-peak displacement of the main axis. |
:::

The lower part of the page documents the measurement itself ({@fig-pg-overview-params}). When a number looks
wrong, look here first: a spectrum can only be as fine as its resolution and reach only as far as its
bandwidth.

::: shot fig-pg-overview-params img/desktop/overview-full.png crop=0,1356,2306,648 pad=14
---
The measurement parameters in use, per sensor, and the state of each sensor. A red dot marks a sensor that is
being recorded.
:::

The page ends with the velocity spectrum of the main axis and the history of the overall velocity in this
session. The buttons at the top right start a single measurement (**Measure once**), start and stop a
recording, hold the results and open the Measurement setup.

## Vibration {#sec-pg-vibration}

The Vibration page is the spectrum analyser of the dashboard. Its upper half is one large spectrum with its
controls ({@fig-pg-vib-top}); below it are the supporting views.

::: shot fig-pg-vib-top img/desktop/vibration-harmonic-full.png crop=0,100,2306,1164 pad=14
1@t 22,112,1106,100 **What to show:** the sensor, the axis, the quantity (acceleration, velocity or displacement) and the detection (RMS, peak or peak-to-peak).
2@t 1132,112,392,100 **Scales:** linear or logarithmic amplitude; frequency in Hz, CPM or orders.
3@l 22,222,420,100 **Range** of the frequency axis and the number of **peak labels**.
4@t1700 446,264,1046,60 **Marker families:** harmonics 1X to 10X, bearing frequencies, twice the line frequency, gear and blade frequencies, and the six bands as shading.
5@r 1640,250,644,74 **Measure**, refresh, reset the zoom, export the spectrum as CSV.
6@l! 618,541,59,45 A **marker**: where a known frequency of this machine lies. Here twice the line frequency, 100 Hz.
7@b1000 1134,930 A **labelled peak** with frequency and amplitude.
8@l! 195,1062,89,42 The **cursor**, placed with a click.
9@b 24,1212,926,46 The **read-out** of the cursor: frequency, CPM, order, amplitude and the nearest marker.
---
The spectrum of the Vibration page, with the harmonic cursor on the running speed.
:::

The **markers** are computed from the machine profile: the harmonics from the running speed, the bearing
frequencies from the selected bearing, the electrical line from the mains frequency, gear mesh and blade pass
from the tooth and blade counts. A peak that stands under a marker is explained; a peak that stands alone
deserves a question.

### Cursors

A click on the spectrum places a cursor on the nearest line. The selector under the plot chooses what the
cursor reads.

::: table tab-pg-cursors widths=18,82
The four cursor modes.

| Mode | What it reads |
|---|---|
| **Single** | One line: frequency, cycles per minute, order, amplitude and the nearest marker. |
| **Harmonic** | The clicked line and its multiples up to ten times, each with its amplitude and its size relative to the first, in per cent and in decibels. For checking a family of harmonics. |
| **Sideband** | A carrier and the lines at a fixed spacing on either side, up to five each way. Click the carrier, then a sideband, or type the spacing, or take it from 1X or twice the line frequency. For gear mesh and for bearing tones modulated by the running speed. |
| **Delta** | Two cursors and the difference between them in Hz, CPM, orders and decibels. |
:::

::: shot fig-pg-vib-harm img/desktop/vibration-harmonic-full.png crop=0,1264,2306,1034 pad=14
---
The harmonic read-out for the running speed of the demo: the second harmonic is 15.0 % of the first, the
third 6.6 %. The table can be copied to the clipboard.
:::

::: shot fig-pg-vib-sideband img/desktop/vibration-sideband-full.png crop=0,366,2306,1700 pad=14
1@l 24,1214,960,46 The read-out names the **carrier**: here the bearing tone at 88.28 Hz, beside the outer-race marker.
2@r 698,1064,584,38 Ticks mark where the **sidebands** should be, at multiples of the spacing.
3@r1236 426,1266,678,76 The **spacing**: typed, taken from 1X or 2 × line frequency, or picked with a click.
4@l! 30,1406,2246,650 The table lists each sideband with its level relative to the carrier.
---
The sideband cursor on the bearing tone, with a spacing of one running speed. The nearest sidebands are
more than 30 dB below the carrier: this tone is not modulated by the shaft.
:::

::: note Which amplitude is which
The peak table and the labels of the device's peak list give the amplitude of the *whole line*, which does
not depend on where the tone falls between two spectrum lines. A cursor reads the *single spectrum line*
under it, which with the Hann window can be up to 15 % low. The caption under each table says which
convention it uses. For exact cursor amplitudes, measure with the flat-top window.
:::

### The supporting views

::: shot fig-pg-vib-lower img/desktop/vibration-harmonic-full.png crop=0,2322,2306,1488 pad=14
1@l! 0,2322,952,664 **Peaks:** the peak list with order, amplitude, prominence above the floor and the matching marker. A click on a row moves the cursor there.
2@r! 976,2322,1330,664 **Waveform:** the time signal of the capture. A selector sets how many points are fetched: 1,024, 2,048 (the default), 4,096 or the full capture.
3@l! 0,3010,1142,800 **Envelope spectrum** with the bearing markers and, below it, the strength of each defect line in decibels with the number of harmonics found.
4@r! 1166,3010,1140,800 **Order amplitudes** from 0.5X to 10X.
---
The lower part of the Vibration page.
:::

The page ends with the velocity of each axis, labelled axial or radial, and a waterfall of the last spectra.
A collapsible section holds the machine data that the markers need, so that you can correct a bearing or a
tooth count without leaving the page.

## Six Bands {#sec-pg-bands}

The Six Bands page is the six-band method of Chapters 3 and 9 with everything it needs on one page: the
measurement, the running speed, the bands and their history.

::: shot fig-pg-bands-top img/desktop/bands-full.png crop=0,0,2306,584 pad=14
1@t 1468,-6,844,70 **Measure** once, **record**, export the band table, jump to all settings.
2@l 22,112,1070,100 **Sensor and axis**, the velocity unit and a linear or logarithmic frequency axis. *Both accelerometers* shows the ADXL345 and the onboard sensor side by side.
3@t! 1101,163,565,42 Where the band values come from: the device's own band analysis, or computed here from the spectrum.
4@l 22,226,1046,106 **Measurement time:** the device takes that many captures and averages their spectra. **Record interval:** the pause between captures of a recording.
5@l 22,346,884,106 **Running speed:** Auto with its search window, or Manual with the exact speed.
6@r 916,380,718,74 One-click fixes when the speed is wrong: take the strongest line, or the line under the cursor, as 1X.
7@l 24,462,810,46 The running speed in use, how it was obtained and its confidence.
---
The controls of the Six Bands page.
:::

::: shot fig-pg-bands-plots img/desktop/bands-full.png crop=0,604,2306,790 pad=14
---
The band values as bars (left) and the velocity spectrum with the six bands shaded (right). Each band is
labelled with its value, and its largest line with frequency and amplitude.
:::

::: shot fig-pg-bands-table img/desktop/bands-full.png crop=0,1418,2306,696 pad=14
---
The band table: range in orders and in hertz, RMS value, share of the total energy, and the largest line of
each band with its frequency, order and amplitude. The last column is a reminder of what usually collects in
the band; it is a reference for the analyst, not a diagnosis.
:::

In the demo, band 2 (1X) holds 48 % of the energy and band 4 (3X) 35 %. The table shows why band 4 is so
large: its largest line is at 88.4 Hz, order 3.58X, the bearing tone. This is the two-step reading of
Chapter 9, *where is the energy* and then *which line*, on one screen.

Below the table, the **session history** plots the six band values of every capture since you connected, and
the page ends with all measurement settings.

::: caution When the page shows no bands
The bands need the running speed. In speed mode Auto the device looks for it only inside the search window
around the shaft speed of the profile. If your machine runs outside that window, the device finds no 1X, or
settles on a wrong line with a low confidence. The page says where the device looked and names the strongest
line of the measurement. Press **Use the strongest
line as 1X**, or click the true running-speed line in the spectrum and press **Use the cursor as 1X**, or
set **Running speed (1X)** to Manual and type the shaft speed. The two buttons switch the speed mode to
Manual by themselves.
:::

## Acoustic {#sec-pg-acoustic}

The Acoustic page shows what the microphones hear ({@fig-pg-acoustic-top}).

::: shot fig-pg-acoustic-top img/desktop/acoustic-full.png crop=0,0,2306,1002 pad=14
1@l 22,112,1304,100 **Microphone**, frequency axis, range, number of peak labels, and A-weighting of the spectrum.
2@t! 1335,163,371,43 The state of the selected microphone.
3@l! 0,256,564,746 **Sound level** in dB(A), with the unweighted level, the peak level and the crest factor.
4@b! 588,256,1130,746 **Octave bands** from 63 Hz to 16 kHz, as bars and as a table in dB SPL and dB(A).
5@r! 1742,256,564,746 **Character:** the shape of the sound in eight numbers, including the hum, tonality, cavitation and squeal indicators.
---
The upper part of the Acoustic page.
:::

Under these cards lies the sound spectrum in dB SPL with labelled peaks and the harmonics of the running
speed marked. Tones that follow the running speed are mechanical, a steady hum at 100 or 120 Hz is
electrical, and a broad rise above 2 kHz without tones suggests cavitation or a leak.

::: shot fig-pg-acoustic-lower img/desktop/acoustic-full.png crop=0,1976,2306,1214 pad=14
1@l! 0,1976,1142,666 **Envelope spectrum** of the sound: periodic impacts show as lines, random impacts as a raised floor.
2@r! 1166,1976,1140,666 **Waterfall** of the last sound spectra.
3@l! 0,2666,2306,524 **Listen:** capture a short clip, play it through the PC's speakers and save it as a WAV file.
---
The lower part of the Acoustic page.
:::

## Measurement setup {#sec-pg-setup}

A measurement is defined by a few dozen settings spread over several menus of the device. The dashboard
gathers them in one panel, reached with the **Measurement setup** button on the Overview, Vibration and
Acoustic pages and built into the foot of the Six Bands page ({@fig-pg-setup}).

::: shot fig-pg-setup img/desktop/setup.png w=82
---
The Measurement setup. Each sensor card ends with a line of derived values: resolution, record time and usable
bandwidth.
:::

::: table tab-pg-setup widths=26,74
The sections of the Measurement setup.

| Section | Settings |
|---|---|
| **ADXL345**, **Onboard IMU** | Enabled, sample rate, range, samples (and the bus of the ADXL345) |
| **External mic**, **Onboard mic** | Enabled, input, sample rate, gain, samples, microphone detection |
| **Spectrum analysis** | Window, averages and their mode, the velocity, HF and envelope bands, the audio FFT length |
| **Six bands** | The six band edges, each with its frequency at the present running speed |
| **Running speed** | Speed mode, shaft speed, tolerance of the search, line frequency |
| **Record** | The capture gap (only in the panel at the foot of the Six Bands page) |
:::

A change goes to the device at once and applies from the next capture. The line under each sensor card
recomputes as you change a value, so you see the consequence before you measure: doubling the samples halves
the line spacing and doubles the record time.
