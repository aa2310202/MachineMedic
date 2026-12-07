# How it works {#ch-how}

::: lead
Every number on the screen is the end of a short chain of arithmetic. This chapter follows a vibration from the
sensor to the ISO zone, the peak list, the six bands and the envelope spectrum, so that you know what each
value means, what it depends on and how far you can trust it.
:::

## From motion to numbers {#sec-chain}

The device works in **captures**. A capture is one record of samples from each sensor, taken together. After
each capture the firmware analyses the records and publishes the results: to the screen, to the trend log and
to the dashboard. {@fig-signal-chain} shows the analysis as a whole; the rest of the chapter walks through it
box by box.

::: fig fig-signal-chain fig/signal-chain.svg
The analysis of one capture. The upper part runs once for every axis of an accelerometer, the lower part once
for each microphone. The speed search and the envelope use the main axis only.
:::

Two principles hold throughout. First, the firmware converts every reading to physical units as early as
possible: g for acceleration, pascal for sound pressure. Second, every spectrum uses the same conventions, on
the device and in the dashboard, so that a number read in one place can be compared with a number read in
another.

## A capture {#sec-capture}

A capture is described by two settings per sensor: the **sample rate** *f*<sub>s</sub> and the **number of
samples** *N*. Three properties of the result follow from them.

::: eq eq-resolution
record time = <span class="frac"><span>N</span><span>f<sub>s</sub></span></span> &emsp;&emsp;
resolution Δf = <span class="frac"><span>f<sub>s</sub></span><span>N</span></span> &emsp;&emsp;
bandwidth = 0.45 f<sub>s</sub>
:::

The resolution Δ*f* is the spacing of the lines in the spectrum. Two frequencies closer together than about
two lines merge into one peak. The bandwidth is the highest frequency the spectrum shows; the firmware stops
at 0.45 *f*<sub>s</sub> for the accelerometers because the sensor's own filter is not sharp enough to trust the
last few per cent below half the sample rate. The sound spectra are shown up to half the sample rate.

::: table tab-capture class=num widths=26,16,16,14,14,14
The capture of each sensor with the default settings.

| Sensor | Sample rate | Samples | Record time | Resolution | Bandwidth |
|---|---|---|---|---|---|
| ADXL345 | 800 Hz | 2,048 | 2.56 s | 0.39 Hz | 360 Hz |
| Onboard IMU | about 800 Hz | 1,024 | 1.28 s | 0.78 Hz | 360 Hz |
| External microphone | 32 kHz | 8,192 | 0.26 s | 7.8 Hz | 16 kHz |
| Onboard microphone | 16 kHz | 4,096 | 0.26 s | 3.9 Hz | 8 kHz |
:::

There is a trade in these numbers. A longer record gives a finer resolution, which separates close lines, but
it takes longer and assumes that the machine holds its speed for that long. The default of 2,048 samples is a
good general choice. Use 4,096 when you must separate close frequencies, for example twice the line frequency
from a shaft harmonic on an electric motor.

::: fig fig-capture-cycle fig/capture-cycle.svg
A recording as a sequence of captures. The accelerometer record sets the pace; the microphone records are
much shorter and finish early.
:::

While a capture runs, the accelerometer's 32-sample buffer must be emptied every few milliseconds.
Everything else the firmware does in that time is cut into slices that fit between two visits to the buffer:
the display is redrawn one strip of eight pixel rows at a time, the links send a bounded amount of data, and nothing is
written to flash. That is why the screen stays alive during a capture and why no sample is lost. If the
buffer does overflow, for example at the experimental 1,600 Hz rate, the capture is marked and the Dashboard
says ((FIFO overrun: data lost)).

## The time signal {#sec-time}

Before any spectrum is computed, four simple statistics are taken from the calibrated samples of each axis,
with the mean removed (the mean is gravity, not vibration).

::: eq eq-rms
RMS = <span class="rm">√</span>( <span class="frac"><span>1</span><span>N</span></span> Σ x<sub>i</sub><sup>2</sup> ) &emsp;&emsp;
crest factor = <span class="frac"><span>peak</span><span>RMS</span></span> &emsp;&emsp;
kurtosis = <span class="frac"><span><span class="frac"><span>1</span><span>N</span></span> Σ x<sub>i</sub><sup>4</sup></span><span>RMS<sup>4</sup></span></span>
:::

The **RMS** value is the effective size of the vibration, the one that corresponds to its energy. The **peak**
is the largest excursion. The **crest factor** compares the two: a pure sine has 1.41, ordinary machine
vibration about 3, and a signal with sharp impacts 6 or more. **Kurtosis** measures the same property more
sensitively by weighting large excursions with the fourth power: random vibration gives 3, and values above 4
mean that the signal contains impacts. {@fig-time-features} shows both cases.

::: fig fig-time-features fig/time-features.svg
Two signals with similar RMS values. The smooth one is typical of unbalance; the impacting one of a damaged
rolling bearing. Crest factor and kurtosis tell them apart without a spectrum.
:::

::: note Why impacts matter
A rolling element that passes over a pit in a bearing race produces a short shock. The shocks carry little
energy, so they hardly change the RMS value, but they raise the peak. Crest factor and kurtosis are therefore
early, cheap indicators of bearing damage. In very late damage both can fall again, because the shocks merge
into continuous noise.
:::

## The spectrum {#sec-spectrum}

A spectrum answers the question "which frequencies does this signal contain, and how strong is each?". The
firmware computes it with the fast Fourier transform (FFT) of the whole record. {@fig-time-to-spectrum} shows
a record and its spectrum side by side.

::: fig fig-time-to-spectrum fig/time-to-spectrum.svg
A time signal and its spectrum. What looks like an irregular wave on the left is, on the right, a small number
of lines: the running speed, its harmonics and a bearing tone.
:::

### Amplitude convention

Every spectrum line is the **RMS amplitude** of the vibration in that line. A sine of 1 g peak therefore reads
0.707 g. This is the convention of the ISO severity zones, and it makes band values easy to form: the RMS
value of a band is the root of the sum of the squared lines in it, divided by a constant of the window (see
below).

### Windows

The FFT treats the record as if it repeated for ever. A frequency that does not complete a whole number of
cycles in the record would then jump at the seam, and the jump would smear its energy over the whole spectrum.
To prevent this, the record is multiplied by a **window** that fades it in and out. The window has a price:
it widens each line slightly and, depending on its shape, it reads a tone that falls between two lines too
low. {@fig-windows} shows the five windows the device offers and that reading error.

::: fig fig-windows fig/windows.svg
The five windows (left) and how far each one under-reads a tone that lies between two spectrum lines (right).
With the Hann window the worst case is 15 % low; the flat-top window is exact to 0.1 %.
:::

::: table tab-windows widths=18,82
Choosing a window ([[Analysis ▸ Window]], `fft.win`).

| Window | Use it for |
|---|---|
| **Hann** | Everything, by default. The best balance between separating close lines and reading their amplitude. |
| **Flat-top** | Reading the amplitude of a single line accurately, for example during calibration against a shaker. Lines become about 2.5 times wider. |
| **Hamming**, **Blackman** | Alternatives with a slightly different balance of line width and leakage. |
| **Rect** | Signals that fit the record exactly, such as a tap in the middle of a bump test. Not for running machines. |
:::

The device avoids the reading error where it matters. The **peak list**, the **orders** and the **largest
line** of each band are not single-line readings: the firmware adds the energy of the few lines on either
side of the peak and reports the RMS amplitude of the whole line, which does not depend on where the tone
falls between two lines. A **cursor** in the dashboard, in contrast, reads the single line under it. Captions
in the dashboard say which is which.

### Averaging

One capture is one sample of a process that fluctuates. The noise between the lines jumps from capture to
capture. With [[Analysis ▸ Averages]] set above 1, the firmware combines the spectra of several captures.
The lines of the machine stay where they are, and the floor between them settles, so that small lines emerge
({@fig-averaging}). Three modes exist: **Linear** (the mean, for steady machines), **Peak hold** (the largest
value seen in each line, for run-ups and coast-downs) and **Exponential** (a moving average that favours
recent captures).

::: fig fig-averaging fig/averaging.svg
The effect of averaging on a noisy measurement. Averaging does not lower the noise; it removes its
fluctuation, which is what hides small lines.
:::

## Acceleration, velocity, displacement {#sec-avd}

The accelerometer measures acceleration, but the same vibration can be expressed as velocity or as
displacement. For a single frequency *f* the three are tied together by the factor 2π*f*:

::: eq eq-velocity
v [mm/s] = <span class="frac"><span>9806.65 · a [g]</span><span>2π f</span></span> &emsp;&emsp;&emsp;
d [µm, peak-to-peak] = <span class="frac"><span>2<span class="rm">√</span>2 · 1000 · v [mm/s]</span><span>2π f</span></span>
:::

The firmware applies this division to every line of the acceleration spectrum and so obtains the velocity
spectrum without integrating the time signal. The consequence is shown in {@fig-acc-vel-disp}: the same
machine looks different in each quantity.

::: fig fig-acc-vel-disp fig/acc-vel-disp.svg
The spectrum of one capture as acceleration, velocity and displacement. Dividing by the frequency lowers the
high-frequency lines and raises the low-frequency ones.
:::

Velocity is the general-purpose quantity because, over the range of ordinary machine speeds, equal velocity
means roughly equal severity whatever the frequency. Acceleration is the better view for impacts and
high-frequency content. Displacement matters for slow machines and where clearances are at stake.

## Overall velocity and the ISO zones {#sec-iso}

The single most useful number is the **overall velocity**: the RMS value of the velocity over a defined band.
MachineMedic follows the ISO convention of 10 Hz to 1,000 Hz, limited at the top by the bandwidth of the
sensor (360 Hz at the default rate). It forms the value from the velocity spectrum:

::: eq eq-overall
v<sub>overall</sub> = <span class="rm">√</span>( <span class="frac"><span>1</span><span>ENBW</span></span> Σ v<sub>k</sub><sup>2</sup> )
&emsp; over the lines from 10 Hz to the upper band edge
:::

ENBW is the *equivalent noise bandwidth* of the window, the constant that corrects for the widening of each
line: 1.5 for Hann. The band edges are the settings [[Analysis ▸ Vel band lo]] and [[Vel band hi]]. For
machines that run below 600 RPM, lower the bottom edge to 2 Hz so that the running speed is inside the band.

The ISO 10816 family of standards sorts this value into four **zones**, with limits that depend on the size of
the machine and the stiffness of its foundation.

::: table tab-zones widths=10,90
The meaning of the four zones.

| Zone | Meaning |
|---|---|
| <span class="zone a">A</span> | The vibration of newly commissioned machines. |
| <span class="zone b">B</span> | Acceptable for unrestricted long-term operation. |
| <span class="zone c">C</span> | Unsatisfactory for long-term operation. The machine may run for a limited time until maintenance. |
| <span class="zone d">D</span> | Severe enough to damage the machine. |
:::

::: fig fig-iso-zones fig/iso-zones.svg
The zone limits of the eight machine classes the device offers ([[Machine ▸ ISO class]]). The limits are in
mm/s RMS; the scale is logarithmic.
:::

::: caution Choose the class before you read the zone
The same 2.5 mm/s is zone C for a small motor and zone A for a large machine on a soft foundation. A zone read
with the wrong class is meaningless. The limits are guidance values from the standards, not a guarantee, and
ISO evaluates the worst of all measuring points and directions, not one reading.
:::

## Running speed and orders {#sec-speed}

Most of what a machine does, it does once, twice or several times per revolution. The frequency of the shaft's
rotation, the **running speed**, is therefore the yardstick of vibration analysis. A frequency expressed in
multiples of it is called an **order**: 1X is the running speed, 2X twice the running speed.

MachineMedic has no tachometer. It gets the running speed in one of two ways, selected with
[[Machine ▸ Speed mode]].

* **Manual.** The device takes the value you enter in [[Machine ▸ Shaft speed]] as exact. Use this for
  machines whose speed you know precisely, for variable-speed drives, and whenever Auto picks the wrong line.
* **Auto.** The device looks for the running speed in the velocity spectrum, inside a window around the
  nominal speed you entered. Within the window it scores each candidate by the strength of its own line and
  of its harmonics up to 6X, and refines the winner between two spectrum lines. Lines that sit exactly on the
  mains frequency or its double are given less weight, because they are electrical. The result comes with a
  **confidence** between 0 and 1.

::: fig fig-speed-search fig/speed-search.svg
The automatic speed search. With a nominal speed of 1,480 RPM and the default tolerance of 20 %, the device
looks between 19.7 and 29.6 Hz and finds the running speed at 24.7 Hz.
:::

::: caution The search window must contain the true speed
With the default nominal speed of 1,480 RPM, the device searches between 1,184 and 1,776 RPM. A two-pole motor
at 2,930 RPM lies outside that window. The device then searches the whole velocity band instead and halves
the confidence; it reports no running speed only if no line stands clearly above the floor. What it finds may
be the wrong line, and the orders, the six bands and the bearing markers then all sit in the wrong place.
Enter the nominal speed of your machine first.
:::

Once the running speed is known, the firmware reads the amplitudes at 0.5X, 1X, 1.5X, 2X, 2.5X, 3X and then 4X
to 10X (the **Orders** screen), and it expresses every peak as an order.

## The peak list {#sec-peaks}

A peak is a line that stands at least 10 dB, a factor of about 3, above the floor around it. The firmware
keeps the strongest peaks of each axis and reports three numbers for each: its frequency, refined between two
lines; its order, when the running speed is known; and its amplitude as the RMS value of the whole line.

The order is the key to reading a peak. A whole-number order is a harmonic of the shaft. An order that is not
a whole number and stays in place from capture to capture belongs to something that does not turn with the
shaft at a fixed ratio of one: a bearing, a belt, the mains supply. The bearing tone of the demo machine at
3.59X is such a line.

## The six bands {#sec-bands}

The six-band method condenses the velocity spectrum into six numbers. The spectrum is cut at fixed orders of
the running speed, and the RMS velocity of each piece is computed with {@eq-overall} over the lines of that
band. Each band collects the lines of one family of faults, so the largest band, and the band that grows from
one month to the next, tells you where to look ({@fig-six-bands}).

::: fig fig-six-bands fig/six-bands.svg
The velocity spectrum of the demo machine with the six bands (left) and the resulting band values (right).
Band 2, which contains the running speed, dominates: the leading suspect is unbalance.
:::

::: table tab-bands widths=8,18,74
The six bands with their default edges ([[Analysis ▸ Six bands]], `band.e0` to `band.e5`).

| Band | Orders | What collects there |
|---|---|---|
| 1 | 0.2X to 0.8X | Sub-synchronous vibration: oil whirl, rub, belts (a belt turns slower than the shaft). |
| 2 | 0.8X to 1.2X | The running speed: unbalance, bent shaft, eccentricity, a resonance near the running speed. |
| 3 | 1.2X to 2.2X | The second harmonic: misalignment, looseness; twice the line frequency on two-pole motors. |
| 4 | 2.2X to 3.8X | The third harmonic: misalignment, looseness; the outer-race tone of ball bearings. |
| 5 | 3.8X to 10.2X | 4X to 10X: looseness, blade or vane pass, the inner-race tone; twice the line frequency on four- to eight-pole motors. |
| 6 | 10.2X to the top of the velocity band | Gear mesh, rotor bars, bearing harmonics, flow noise and cavitation. |
:::

The edges lie between the harmonics, at 0.8X, 1.2X, 2.2X, 3.8X and 10.2X, so that a harmonic stays in its band
even when the speed estimate is off by a fifth of an order. Three properties are worth remembering:

* The bands tile the velocity band. When band 1 starts at or below the lower edge of the velocity band, the
  squares of the six band values add up to the square of the overall velocity.
* The bands need the running speed. Without it, all six are empty.
* A band that lies entirely above the bandwidth is empty. At 2,930 RPM and the default sample rate, band 6
  would start at 498 Hz, above the 360 Hz the sensor reaches.

For each band the firmware also reports its **largest line**, with frequency and amplitude, so that you can
see at once which line makes the band large.

## The envelope and the bearing frequencies {#sec-envelope}

A damaged rolling bearing produces a train of shocks. Each shock is short and weak, and in the ordinary
spectrum it is buried under the running-speed vibration. But each shock makes the structure ring at its
natural frequencies, like a bell struck at regular intervals. **Envelope analysis** recovers the rhythm of the
strokes from the ringing, in four steps ({@fig-envelope-steps}).

::: fig fig-envelope-steps fig/envelope-steps.svg
Envelope analysis. A band-pass filter isolates the ringing, the envelope traces its outline, and the spectrum
of the envelope shows the rate at which the impacts repeat.
:::

The rate of the impacts depends on which part of the bearing is damaged, and it follows from the geometry of
the bearing alone ({@fig-bearing-geometry}). MachineMedic knows the geometry of 18 common deep-groove ball
bearings (6000 to 6002, 6200 to 6208, 6300 and 6302 to 6306) and accepts custom dimensions. With a bearing selected,
it marks the four defect frequencies on the envelope spectrum and reports, for each, by how many decibels the
line stands above the floor around it. A damaged ball strikes both races in every turn of its own, so the
ball defect is searched and marked at twice the ball spin frequency, 2 × BSF.

::: fig fig-bearing-geometry fig/bearing-geometry.svg
The four defect frequencies of a rolling bearing, with the values of the 6205 bearing of the demo machine.
None of them is a whole-number order, which is how a bearing line gives itself away in the peak list. A ball
defect shows at 2 × BSF, here 4.71X or 116 Hz. The values are computed from the geometry; the tone of the demo
machine is measured at 88.6 Hz, within the slip of a real bearing.
:::

::: note What the accelerometer can and cannot do for bearings
At the default rate the accelerometer's envelope band is 150 to 360 Hz (the setting of 150 to 380 Hz,
limited to the usable bandwidth). It sees a bearing defect only when the
impacts excite a natural frequency of the structure inside that band. The real resonances of bearings lie at
several kilohertz. For this reason the same envelope analysis also runs on the microphone signal, in the band
from 2 to 8 kHz (to 7.2 kHz with the onboard microphone at 16 kHz), and the device treats the microphone as a full partner for bearing faults.
:::

## Sound {#sec-sound}

The microphone records are much shorter than the accelerometer records but contain many more samples. The
firmware cuts each record into overlapping segments of 4,096 samples, computes a spectrum of each and averages
them (Welch's method). The samples are scaled to pascal first, with the calibration constant of the
microphone, so the spectrum is in sound pressure and every level derived from it is in decibels relative to
20 µPa.

::: table tab-acoustic widths=26,74
What the acoustic analysis reports.

| Value | Meaning |
|---|---|
| **dB SPL** | The sound pressure level of the whole record. Absolute only after the microphone has been calibrated. |
| **dB(A)** | The same level with the A-weighting curve applied line by line. A-weighting follows the sensitivity of the ear and is the usual measure of noise. |
| **Octave bands** | The level in nine bands from 63 Hz to 16 kHz. |
| **Kurtosis, crest** | Whether the sound is steady or made of clicks and rattles. |
| **Envelope** | The repetition rate of impacts in the 2 to 8 kHz band, with the same bearing markers as the accelerometer envelope. |
| **Hum** | How far the lines at the mains frequency and its double stand above the floor. |
| **Tonality, squeal** | How strongly single tones stand out, and whether a high tone that is not a shaft harmonic is present. |
| **Cavitation index** | Broadband high-frequency noise without tones: the crackle of a cavitating pump. |
| **Centroid, flatness, roll-off** | The shape of the spectrum: where its centre of gravity lies and how noise-like it is. |
:::

::: fig fig-a-weighting fig/a-weighting.svg
A-weighting. The curve (left) attenuates low and very high frequencies; the octave bands of a measurement
(right) show how much the low bands lose.
:::

When the accelerometer has found the running speed with a confidence of at least 0.5, the firmware hands that
speed to the acoustic analysis, so that the microphone's envelope can be searched for the bearing frequencies
as well.

## Inside the firmware {#sec-firmware}

The firmware is organised in layers, each of which knows only the one below it ({@fig-firmware-layers}). The
two layers that do the mathematics, signal processing and analysis, contain no hardware code at all. They are
compiled and tested on a PC against synthetic signals with known answers, which is how the numbers in this
chapter are kept honest from one release to the next.

::: fig fig-firmware-layers fig/firmware-layers.svg
The layers of the firmware. The application layer owns the modes and the analysis pipeline; the three blocks
on top are its outlets to the user, to the dashboard and to flash memory.
:::

### One loop, strict timing

There are no background threads of the firmware's own. One loop runs for ever and visits each job in turn:
the links, the acquisition, the analysis of a finished capture, housekeeping, the mode's scheduler, the user
interface, the LED. While a capture is running, no job may hold the loop for more than a few milliseconds.
The analysis itself, which takes 50 to 150 ms, runs between captures, when no buffer needs service.

### Modes

At any moment the device is in exactly one mode ({@fig-modes}). It starts **idle**. **Recording** is the mode
in which captures follow each other. Six tasks interrupt either of them, run to their end and return to where
they came from. Automatic Diagnostic is not a mode but a flag on top of recording: with it, every analysed
capture is also diagnosed.

::: fig fig-modes fig/modes.svg
The modes of the device. A task started during a recording pauses the recording and resumes it afterwards.
:::

### What is stored

Four things live in the processor's flash memory and survive power-off: the **settings** (including the
calibration constants and the four machine profiles), one **baseline** and one **bump-test result** per
profile, and the **trend log** of up to 1,536 records. Settings are written three seconds after the last
change, and never during a capture, because erasing a flash page stalls the processor for longer than the
accelerometer's buffer lasts.
