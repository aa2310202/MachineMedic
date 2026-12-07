# The Test Bench {#ch-bench}

::: lead
The analysis pages show what the device has computed. The Test Bench shows what the sensors deliver: raw
samples, streamed to the computer and analysed there, in the plots you choose. It is the page for looking at
a signal in your own way, for timed measurements and for exporting data.
:::

## Cards {#sec-bench-cards}

The Test Bench is a grid of **cards**. Each card shows one sensor in one view ({@fig-bench}). You decide which
cards exist; the application remembers the layout. A toolbar above the cards controls the streams and the
layout ({@fig-bench-toolbar}).

::: shot fig-bench img/desktop/testbench.png
1@r 2776,344,342,70 The card's **state** (live, frozen or measured), its **settings** (gear), a **menu** (duplicate, move, rename, reset the zoom, save the image, export the data shown) and **remove**.
2@r 1854,414,1080,70 The card's quick selectors: **sensor**, **axis**, **view**.
3@r 1862,806,582,322 The **table** under a spectrum: the lines with frequency, order and amplitude.
---
The Test Bench with the preset *Accelerometers: time + spectrum*: the ADXL345 above, the onboard
accelerometer below, each as a live waveform and a live spectrum.
:::

::: shot fig-bench-toolbar img/desktop/testbench.png crop=498,126,2676,204
1@b 528,224,336,74 **Live** and **Freeze**: stream continuously, or hold the picture while the stream goes on.
2@b 888,222,564,80 **Measure**: record the set number of seconds from all sensors on the bench.
3@b! 1462,232,226,58 **Acquisition**: sample rate, range and samples of each sensor, and the running speed.
4@b! 2308,230,236,64 **Add plot**: a new card, chosen as sensor and view.
5@b 2554,224,396,76 **Presets** for common layouts, and the number of **columns**.
6@b! 2960,232,178,60 **Export** the plots or the measurement.
7@t 2780,134,386,68 **Stream chips**: the rate of each stream, and any chunks the link dropped. The simulator runs its onboard accelerometer at 833 Hz; a real board gives about 800 Hz.
---
The toolbar of the Test Bench.
:::

::: table tab-bench-views widths=30,70
The sensors and views a card can show.

| Sensor | Views |
|---|---|
| **ADXL345**, **Onboard IMU** | Time waveform, spectrum, spectrogram, envelope spectrum, statistics, six bands |
| **External mic**, **Onboard mic** | Time waveform, spectrum, spectrogram, envelope spectrum, statistics |
| **Device readings** | Temperature, humidity, pressure, battery, tilt, the last analysis |
:::

For an accelerometer the axis selector offers X, Y, Z, all three together, or the magnitude of the three.

## Working live {#sec-bench-live}

::: steps
1. Connect over **USB**. Bluetooth works, but it carries only about 6 kB/s and averages fast streams down to
   fit ({@fig-stream-budget}).
2. Open the Test Bench and choose a preset, for example *Accelerometers: time + spectrum*, or build your own
   layout with **Add plot**.
3. Press **Live**. Every sensor that a card uses is streamed, and the cards redraw continuously.
4. Press **Freeze** to hold the picture. Then zoom with the wheel, pan by dragging, and read values by
   hovering. The stream keeps running, so **Live** continues without a gap.
:::

Every labelled line in a spectrum shows its frequency **and** its amplitude. The table under the plot lists
the same lines as exact values, together with the value at 0 Hz, which for an accelerometer is gravity: about
1 g on the vertical axis. A click on a line pins a cursor there and adds its second and third harmonic to the
table.

::: note The plots stay put
The rows of the table are fixed: a peak that is not found at the moment reads "—" and keeps its row. The
plots therefore do not jump while the data changes, which matters when you watch a live spectrum while
working on a machine. The gear's *Table* switch hides the table if you want a larger plot.
:::

::: caution The device pauses while it streams
While raw samples are streamed, the device does not capture or analyse on its own, and Automatic Diagnostic
pauses. The stream therefore stops when you leave the Test Bench and after a timed measurement, and the
device returns to what it was doing.
:::

## Card settings {#sec-bench-settings}

The gear of a card opens its settings. They belong to the card, so two cards can show the same sensor in two
different ways.

::: table tab-bench-card class=small widths=24,76
The settings of a card, by view.

| View | Settings |
|---|---|
| **Time waveform** | Length of the window; acceleration in g or m/s², or velocity by integration; a band-pass filter; a fixed or automatic scale. |
| **Spectrum** | FFT size, window function, number of averages and their overlap, RMS or peak-hold averaging; amplitude as peak, RMS or peak-to-peak; the 0 Hz line; logarithmic scale; frequency range; number and range of peak labels; the table. Microphones: pascal or dB SPL, A-weighting. |
| **Spectrogram** | Frequency against time, colour for level; the line under the card gives the resolution in frequency and in time. |
| **Envelope spectrum** | The band that is demodulated. |
| **Statistics** | Shown per axis: velocity RMS, RMS, peak, peak-to-peak, crest factor, kurtosis, mean, dominant frequency. |
| **Six bands** | The band values as bars and as a table with each band's share and largest line. |
:::

::: note Amplitudes on the Test Bench
Spectra on the Test Bench read in plain g by default: a vibration that swings ±0.05 g reads 0.05 g. The
card's *Amplitude* setting switches to RMS, the convention of the device's own spectra and of the ISO zones,
or to peak-to-peak. Raw streams arrive uncalibrated; the Test Bench applies the accelerometer calibration
stored on the device, as the firmware does for its own captures, and records what was applied in the file
`<name>_meta.json` beside a CSV export and inside an `.npz` export.
:::

## Timed measurements {#sec-bench-measure}

Live plots show the last second or two. For a result you can keep, record a fixed time.

::: steps
1. Set the duration in seconds, from 0.2 to 300.
2. Press **Measure**. All sensors on the bench are recorded together.
3. When the time is up, every card shows the whole record ({@fig-bench-measured}): waveforms you can zoom
   through, spectra averaged over the full record, statistics of the record.
4. **Back to live** returns to streaming.
:::

::: shot fig-bench-measured img/desktop/testbench-measured.png
---
A finished measurement of five seconds with the preset *ADXL345: three axes*: waveform and spectrum of all
three axes, the spectrogram of Z and the statistics of the record.
:::

A long record gives the spectrum more to work with than a single capture of the device. Five seconds at
800 Hz are 4,000 samples. With the default FFT size of 2,048 the spectrum of the record is an average of
overlapping FFTs, with a calmer floor than one capture gives; with a larger FFT size, set in the card's
settings, the same record gives a finer resolution instead.

**Pin as reference** keeps a measurement as a grey trace in every spectrum card. Measure, pin, change
something on the machine, and measure again: the before and the after lie on top of each other. This is the
quickest way to see what a balancing weight, a tightened bolt or a new bearing has done.

## Presets {#sec-bench-presets}

::: table tab-bench-presets widths=44,56
The presets of the Test Bench.

| Preset | Cards |
|---|---|
| **Accelerometers: time + spectrum** | ADXL345 and onboard IMU, each as waveform and spectrum |
| **Microphones: time + spectrum** | External and onboard microphone, each as waveform and spectrum |
| **ADXL345: three axes** | Waveform and spectrum of X, Y, Z; spectrogram and statistics |
| **ADXL345 vs onboard IMU** | The two spectra and the two sets of statistics side by side |
| **Six-band method** | Band bars and spectra of both accelerometers |
| **Bearing check** | Accelerometer and microphone envelopes, spectrum and sound spectrogram |
| **Everything** | All four sensors, each as waveform and spectrum |
:::

::: gallery fig-bench-presets cols=2 frame=1 gap=4
img/desktop/testbench-bands.png | Six-band method: both accelerometers
img/desktop/testbench-bearing.png | Bearing check: envelopes and spectrogram
---
Two more presets.
:::

## Exporting {#sec-bench-export}

::: table tab-bench-export widths=22,78
What the Export button writes.

| Format | Contents |
|---|---|
| **PNG** | All cards as one picture. |
| **CSV** | The measurement, one file per sensor, with a header that records the sensor, the start time, the sample rate, the unit and the chunks the link dropped. The calibration applied is in `<name>_meta.json` beside it. |
| **WAV** | The microphone records as sound files. |
| **NumPy .npz** | Everything in one file, for analysis in Python. |
:::

Each card's own menu also saves that card as a picture or its data as CSV.

## Limits of streaming {#sec-bench-limits}

{@fig-stream-budget} shows why USB is the link for the Test Bench.

::: fig fig-stream-budget fig/stream-budget.svg
The raw data rate of each sensor and what each link can carry.
:::

* **USB carries everything at full rate.** Two microphones at their default rates need about 100 kB/s, which
  USB handles. Only at the highest rates of both microphones together may chunks be dropped; the stream chips
  show it.
* **Bluetooth carries about 6 kB/s of raw data,** shared by all sensors that stream. Each sensor is averaged
  down by a whole-number factor to fit. That is fine for the accelerometers and coarse for sound: the chip of
  a microphone then reads, for example, *2,909 Hz (1/11)*.
* **Up to four sensors stream at once** with firmware 1.3.0 or newer. With older firmware the Test Bench
  streams the sensor of the card you clicked last, and says so.
