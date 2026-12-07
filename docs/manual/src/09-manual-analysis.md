# Manual analysis {#ch-analysis}

::: lead
Manual analysis is what MachineMedic does out of the box: it measures, and you judge. This chapter gives you
a method for judging, built on five questions, and shows which screen answers each.
:::

## Five questions {#sec-five}

An experienced analyst looks at a machine in a fixed order, from the general to the particular. The order
keeps you from chasing a small line in the spectrum of a machine that is perfectly healthy, and from missing
the obvious on one that is not ({@fig-analysis-flow}).

::: fig fig-analysis-flow fig/analysis-flow.svg
The five questions of manual analysis and the screens that answer them.
:::

## How bad? {#sec-q1}

Start with the **overall velocity** and its **ISO zone** on the Dashboard, the Overview or the ISO 10816
screen. The zone answers the first question in one letter ({@tab-zones}).

* **Zone A or B:** the machine is in acceptable condition as a whole. Look further only to learn its normal
  pattern or because something else, a noise or a hot bearing, made you measure.
* **Zone C:** something is wrong enough to plan maintenance. The next questions tell you what.
* **Zone D:** the vibration can damage the machine. Find the cause before the machine runs on for long.

Two cautions belong here. The zone depends on the machine class, so set the class first. And the zone judges
the machine as a whole: a machine in zone A can still have a bearing in the first stage of failure, because
early bearing damage adds almost nothing to the overall velocity. The fourth question looks for that.

## Where is the energy? {#sec-q2}

Turn to the **Bands** screen. The six bands split the overall velocity by order, and the largest band names
the family of faults ({@tab-band-meaning}).

::: table tab-band-meaning widths=8,16,38,38
Reading the six bands.

| Band | Orders | A large value points to | Then check |
|---|---|---|---|
| 1 | 0.2 to 0.8X | A belt, oil whirl in a sleeve bearing, a rub | The exact order on the Peaks screen; whether the machine has belts or sleeve bearings |
| 2 | 0.8 to 1.2X | **Unbalance**; also a bent shaft, eccentricity, a resonance at the running speed | The Axes screen: unbalance is radial. The bump test: is a natural frequency near 1X? |
| 3 | 1.2 to 2.2X | **Misalignment**, looseness | The Axes screen for a strong axial share; the Orders screen for 3X |
| 4 | 2.2 to 3.8X | Misalignment, looseness, an outer-race bearing tone | Whether the line is exactly 3.00X or a non-integer order |
| 5 | 3.8 to 10.2X | **Looseness** (many harmonics), blade or vane pass, an inner-race tone | The Orders screen for the pattern; blades × 1X |
| 6 | above 10.2X | Gear mesh, bearing harmonics, flow noise | The Envelope and the sound screens |
:::

Each band value also has a share of the whole. In the demo machine, band 2 holds 3.92 mm/s of an overall
4.12 mm/s. Because band values add as squares, that is 91 % of the vibration energy: this machine has, above
all, a problem at the running speed.

::: example Reading the demo machine's bands
The Bands screen ({@fig-bands}) reads 0.07, 3.92, 1.13, 0.52, 0.41 and 0.12 mm/s. Band 2 dominates, so the
first suspect is unbalance. Band 3 at 1.13 mm/s is the second harmonic, common with unbalance and a little
misalignment. Band 4 at 0.52 mm/s deserves a second look: is it the third harmonic, or something else? The
second form of the screen names its strongest line: 74.13 Hz with 0.45 mm/s, the third harmonic. But the band
holds 0.52 mm/s, more than that line alone, so something else lies in it. The Peaks screen shows what: a line
at 88.62 Hz, 3.59X. A line in band 4 that is not the third harmonic is a candidate for a bearing tone.
:::

## Which line? {#sec-q3}

The **Peaks** screen and the cursor of the **Spectrum** screen name the individual lines. Every fault has a
characteristic pattern of lines; {@fig-fault-atlas} shows the eight you will meet most often.

::: fig fig-fault-atlas fig/fault-atlas.svg
The signatures of eight common faults as schematic order spectra. Real machines show mixtures, but one
pattern usually dominates.
:::

::: table tab-signatures class=small widths=20,42,38
The patterns behind {@fig-fault-atlas}.

| Fault | Pattern | Tell it apart by |
|---|---|---|
| **Unbalance** | 1X dominates; harmonics below about 15 % of 1X | Radial, much less axial. Amplitude grows with the square of the speed |
| **Misalignment** | High 2X, often 3X; strong axial vibration | Axial above about half of the radial. Often hot couplings or bearings |
| **Bent shaft** | Axial 1X about as large as radial 1X | Cannot be told from angular misalignment without phase |
| **Looseness** | Many harmonics; half orders (0.5X, 1.5X); raised floor | Impacting: high crest factor. Changes with the tightness of the bolts |
| **Rolling bearing** | A line at a non-integer order with harmonics; lines in the envelope | The order matches a defect frequency of the bearing |
| **Blade or vane pass** | A line at the number of blades × 1X | Normal at a low level; grows with flow problems or a damaged impeller |
| **Electrical** | A line at twice the mains frequency (100 or 120 Hz) | It vanishes the instant the power is cut, while the machine still turns |
| **Sub-synchronous** | A line between 0.2X and 0.8X | Belts turn slower than the shaft; oil whirl sits at 0.42 to 0.48X |
| **Gear mesh** | A line at teeth × 1X with sidebands spaced 1X apart | Usually above the range of the accelerometer: listen with the microphone |
| **Resonance** | A machine line coincides with a natural frequency | The bump test; the amplitude changes sharply with a small change of speed |
:::

Three habits make the peak list quick to read.

**Look at the order, not the frequency.** 24.71 Hz means little by itself. 1.00X means the shaft.

**Sort the lines into whole and broken orders.** Whole-number orders belong to the shaft. A broken order that
stays in place from capture to capture belongs to a bearing, a belt or the mains supply.

**Watch which lines move.** If the speed of the machine changes a little, shaft lines move with it and keep
their order. A mains line stays at exactly 100 or 120 Hz, and a resonance stays at its natural frequency. The
Waterfall screen shows this at a glance during a run-up or a coast-down.

## Which direction? {#sec-q3b}

The **Axes** screen compares the three directions. It adds evidence that no single spectrum can give.

* A large **axial** value, more than about half of the radial values, points to misalignment or a bent shaft.
* Two **radial** values of similar size are typical of unbalance. A radial value much larger in one direction
  suggests that the machine is softer in that direction: a weak foundation, a loose foot, or a resonance.

## Impacts? {#sec-q4}

Now look for what the velocity hides. **Crest factor** and **kurtosis** on the Dashboard describe the shape of
the time signal.

::: table tab-impacts widths=22,26,52
Reading crest factor and kurtosis.

| Crest factor | Kurtosis | Meaning |
|---|---|---|
| about 1.5 to 3.5 | about 2 to 3.5 | A smooth signal: shaft vibration and noise. Normal. |
| 4 to 6 | 4 to 5 | Some impacting. Look at the Waveform and the Envelope. |
| above 6 | above 5 | Clear impacts: bearing damage, looseness, a rub, cavitation. |
:::

When there are impacts, the **Envelope** screen tells you whether they repeat at a regular rate, and at which.
With the machine's bearing selected, compare the lines with the four markers:

* a line at **BPFO** with harmonics: a defect on the outer race, the most common bearing fault;
* a line at **BPFI**, often with companions one running speed to either side: a defect on the inner race;
* a line at twice **BSF**: a damaged rolling element;
* a line at **FTF**, below half the running speed: the cage.

Impacts that do not repeat at any regular rate are not a bearing defect. Random impacts with broadband
high-frequency noise are typical of cavitation in a pump.

::: note The microphone is the better bearing sensor here
Switch the Envelope screen to the microphone with a click and compare. At the default settings the
accelerometer covers only the lowest part of the range in which bearings ring, while the microphone's
envelope band is 2 to 8 kHz. Hold the microphone close to the bearing housing.
:::

## What does it sound like? {#sec-q4b}

The **Acoustic** screen adds what your ear would notice, as numbers that can be compared from visit to visit.
A rise of a few dB(A) at the same point and distance is a real change. In the octave bands, a machine that
gets brighter, with more level in the bands from 2 kHz upwards, is typical of bearing wear, lack of
lubrication or cavitation. A hum that grows in the 125 Hz band on a 50 Hz supply is electrical.

## Is it changing? {#sec-q5}

A single measurement compares a machine with a standard. A **trend** compares it with itself, which is far
more sensitive. A band that has doubled since last month matters more than its absolute value, and a machine
that sits steadily in zone B is in better shape than one that has climbed from A to the top of B in a few
weeks.

For a trend to mean anything, keep everything else the same: the measuring point, the mounting, the speed and
the load. Then use the trend log of the device (Chapter 12) or the Trends page of the dashboard, and note the
six band values at each visit. The dashboard's Six Bands page keeps a history of the bands for you.

## A worked example {#sec-example}

The demo machine of this book, read with the five questions:

::: steps
1. **How bad?** 4.12 mm/s on a machine of ISO class II: zone C, unsatisfactory. Something needs attention.
2. **Where?** Band 2, the running speed, holds 91 % of the energy.
3. **Which line?** The Peaks screen shows 1.00X at 3.90 mm/s, then 2.00X at 1.10 and 3.00X at 0.45. Harmonics
   well below the 1X line. The Axes screen shows radial values of 2.41 and 4.12 mm/s against 1.86 mm/s axial.
   Strong 1X, mostly radial: **unbalance**.
4. **Impacts?** Crest factor 3.4 and kurtosis 3.3: no heavy impacting. But the Peaks screen has a fifth line
   at 3.59X, a broken order, and the Envelope screen shows 12 dB at the outer-race marker. A **bearing defect
   at an early stage**, far too small to show in the overall value.
5. **Changing?** Not known from one visit. Log the reading, balance the rotor, and watch the line at 3.59X
   and the envelope over the coming weeks.
:::

The verdict from manual analysis: balance the machine, and put the bearing on the watch list. Chapter 10 shows
that Automatic Diagnostic reaches the same two findings.

## Pitfalls {#sec-pitfalls}

::: caution Six ways to fool yourself
* **A loose sensor.** A sensor that is not firmly mounted measures its own rattle. If a reading looks
  strange, check the mounting first.
* **The wrong running speed.** Every order on every screen follows from the running speed. If the 1X in the
  heading of the Bands screen is not the speed of your machine, nothing after it is right. Enter the speed and
  use Manual mode when in doubt.
* **The wrong machine class.** The zone is only as good as the class.
* **A clipped capture.** A signal beyond the range of the sensor produces false harmonics. The Dashboard says
  ((CLIPPED: raise range)).
* **A line above the range.** The accelerometer sees up to 360 Hz at the default rate. A strong vibration
  above that can fold back into the spectrum and appear at a frequency where nothing really is.
* **One point, one conclusion.** A machine is judged by its worst point and direction. Measure all bearings
  before you conclude.
:::
