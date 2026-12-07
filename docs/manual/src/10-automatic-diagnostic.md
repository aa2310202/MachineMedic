# Automatic Diagnostic {#ch-autodiag}

::: lead
Automatic Diagnostic is the device's own opinion. While it runs, a rule engine examines every capture, names
the faults that the evidence supports, scores the health of the machine and raises alarms. This chapter shows
how to run it, how to read what it says, and how it reaches its conclusions.
:::

## What it adds {#sec-ad-adds}

Automatic Diagnostic changes nothing about the measurements. The velocity, the spectra, the peaks and the
bands are the same with it and without it. On top of them it adds five things:

* **findings**: the faults it considers present, each with a confidence in per cent and a severity;
* a **health score** from 0 to 100;
* an **anomaly score**, the deviation from a healthy baseline, if you have recorded one;
* a list of faults it **could not assess**, with the reason;
* **alarms**: the status LED, a banner on the screen, an optional buzzer and extra records in the trend log.

It is optional and off after every power-up, unless you switch on [[Automatic Diagnostic ▸ Start at boot]].

## Two setups {#sec-ad-setups}

Before you start, you choose how much the device should assume about the machine
([[Automatic Diagnostic ▸ Setup]]).

::: table tab-setups widths=20,40,40
The two setups of Automatic Diagnostic.

| | Auto | Machine details |
|---|---|---|
| **For** | A machine you know nothing about; a first look | A machine whose profile you have filled in |
| **Running speed** | Searched over the whole velocity band, without a hint | Speed mode and shaft speed of the profile |
| **Machine type** | Treated as generic | As set in the profile |
| **Bearing, gear teeth, blades, motor poles** | Ignored | As set in the profile |
| **Kept from the profile** | ISO class, line frequency, axial axis, thresholds | Everything |
| **Faults it cannot assess** | Bearing defects by type, gear mesh, blade pass, rotor bar | Only those whose data you left empty |
:::

With *Auto*, the whole analysis of that recording follows the same assumptions. The Envelope screen, for
example, then has no bearing markers, because the setup ignores the bearing. A bearing defect is still found,
as "bearing wear" from the pattern of its envelope lines, but the device cannot say which part of the bearing
is damaged.

## Starting and stopping {#sec-ad-start}

::: steps
1. Open the main menu and choose **Automatic Diagnostic**.
2. Set **Setup** to *Auto* or *Machine details*.
3. Choose **Start**. The menu closes, and a message names the setup.
4. The **Diagnosis** screen is now part of the ring, and the Dashboard shows the health score and the top
   finding.
5. To return to manual analysis, open the menu again and choose **Stop**. The findings, the health score and
   any alarm disappear.
:::

Automatic Diagnostic needs a recording to work on, and it manages that for you ({@fig-autodiag-control}).

::: fig fig-autodiag-control fig/autodiag-control.svg
How Automatic Diagnostic and the recording depend on each other.
:::

Three rules summarise the figure. Started from idle, it starts the recording and stops it again when you stop
the diagnosis. Started during a recording, it joins it and leaves it running afterwards. And stopping the
recording always stops the diagnosis. A single *Measure once* while it runs is diagnosed as well.

## Reading the results {#sec-ad-reading}

::: screens fig-ad-results cols=3
live_08_diagnosis | The Diagnosis screen
diag_detail | Evidence of the first finding
diag_detail_scrolled | Scrolled: what to do
---
The findings for the demo machine.
:::

The Diagnosis screen of the demo machine reads, from the top: health 64, anomaly 2.8, overall level WARNING;
then three findings.

::: table tab-ad-example widths=24,14,16,46
The findings of the demo machine.

| Finding | Confidence | Severity | What the finding rests on |
|---|---|---|---|
| **Unbalance** | 86 % | <span class="sev warning">WARNING</span> | 1X 3.9 mm/s = 95 % of the overall, radial; 2X 28 %; axial low |
| **Bearing outer race** | 54 % | <span class="sev watch">WATCH</span> | A line at the outer-race frequency in the envelope |
| **Looseness** | 41 % | <span class="sev info">INFO</span> | Several harmonics above the floor |
:::

**Confidence** says how well the evidence fits the pattern of the fault, from 0 to 100 %. It is not a
probability that the machine has the fault; it is the degree to which the rule for that fault is satisfied.
Findings below the minimum confidence, 40 % by default, are not shown.

**Severity** says how much the fault matters now, on four levels. It follows from the amplitude that the
fault produces, measured against the ISO zone limits of the machine class. A finding whose confidence is
below 60 % is demoted by one level: weak evidence never raises a full alarm.

**Not assessed** lists the faults that could not be judged, at the end of the list. The reason is always a
missing input: a sensor that is off, an unknown running speed, no bearing selected, no tooth or blade count.

::: tip Read the evidence
Open a finding and read its evidence line before you act on it. It quotes the numbers the rule used, such as
((1X 3.9mm/s = 95% of overall)), and you can check each of them on the manual screens. The page ends with a
short recommendation.
:::

## Alarms {#sec-ad-alarms}

While Automatic Diagnostic runs, the device keeps an **alarm level**, the worst of three things: the severity
of the findings, the ISO zone of the overall velocity, and the thresholds of the profile. {@fig-severity}
shows how each level announces itself.

::: fig fig-severity fig/severity-ladder.svg
The four levels and how they show on the device.
:::

A new warning or alarm puts a **banner** on the screen. A click acknowledges it. With
[[Automatic Diagnostic ▸ Alarms ▸ Latch]] switched on, an alarm stays active until you acknowledge it, even
when the values have returned to normal; this is useful for unattended monitoring, where a fault might
otherwise come and go unseen. A new warning or alarm also writes a record to the trend log,
unless *Log on alarm* is switched off.

::: note A loud machine can alarm while the diagnosis stays calm
The thresholds for sound level, temperature and baseline anomaly are *your* limits, and crossing them raises
a WARNING alarm. The diagnosis itself treats a loud or warm machine only as an indicator, a WATCH, because
neither proves a fault. So the alarm level can be higher than the level on the Diagnosis screen. The default
sound limit of 85 dB(A) is also the usual threshold for hearing protection.
:::

In manual analysis none of this exists. The LED pulses green while the device runs and flashes blue at each
capture; there is no banner and no beep.

## How it decides {#sec-ad-how}

The diagnosis is a set of rules, one per fault, taken from published vibration-analysis practice. Each rule
looks at the same features you read on the manual screens and turns them into a score between 0 and 1. Four
ideas are common to all rules ({@fig-scoring}).

::: fig fig-scoring fig/scoring.svg
Three building blocks of the rules: a soft limit (left), the significance gate (centre) and the fusion of two
sensors (right).
:::

**Soft limits.** No rule has a sharp threshold. A ratio is passed through a *ramp* that rises from 0 at a
lower value to 1 at an upper value. A 1X line that makes up 49 % of the overall and one that makes up 51 %
therefore give almost the same score, and missing data counts as no evidence.

**Key and supporting evidence.** Each rule has a key feature without which the fault is ruled out, and
supporting features that raise or lower the score. For unbalance the key is the dominance of 1X, with small harmonics
and little axial vibration; the support is a similar 1X in both radial directions and no impacting.

**The significance gate.** Every machine has some 1X. A pattern matters only when the vibration is noticeable.
Rules based on amplitude are therefore multiplied by a gate that is 0 below 30 % of the zone A/B limit and 1
at that limit. This is why a healthy machine shows "Unbalance" only as an INFO finding, if at all.

**Fusion of sensors.** When two sensors can see the same fault, each gives its own score. One sensor is enough
to report the fault; agreement between two raises the confidence. Each sensor has a trust factor that reflects
how directly it is coupled to the machine.

::: table tab-trust class=num widths=40,20,40
How much the diagnosis trusts each sensor.

| Sensor | Trust | Reason |
|---|---|---|
| ADXL345 (its envelope: 0.9) | 1.0 | Screwed to the machine |
| External microphone | 0.9 | Aimed at the machine |
| Onboard accelerometer (its envelope: 0.6) | 0.7 | Sees the machine through the case |
| Onboard microphone | 0.7 | Hears more of the room |
:::

A capture that clipped or lost samples counts half, and adds a finding of its own, *Measurement quality*,
which does not lower the health score: it is a problem of the measurement, not of the machine.

## The faults it knows {#sec-ad-faults}

::: table tab-faults class=small widths=22,40,38
The faults Automatic Diagnostic can report. Appendix D gives the rule for each.

| Fault | Key evidence | Needs |
|---|---|---|
| **Unbalance** | 1X dominates the radial velocity | Running speed |
| **Misalignment** | High 2X and 3X, or a strong axial share | Running speed; the axial axis for the angular type |
| **Bent shaft** | Axial 1X about equal to radial 1X | Running speed and the axial axis; confidence capped at 75 % |
| **Looseness** | Three or more harmonics, half orders, impacting | Running speed |
| **Bearing outer race, inner race, rolling element, cage** | A line at the defect frequency in the envelope, with harmonics | The bearing and the running speed |
| **Bearing wear or lubrication** | Impacting, raised high-frequency level, non-synchronous envelope lines | Nothing |
| **Gear mesh** | A line at teeth × 1X with sidebands | Gear teeth and the running speed |
| **Blade or vane pass** | A line at blades × 1X | Blade count and the running speed |
| **Electrical** | A line at twice the mains frequency; hum in the sound | The line frequency |
| **Rotor bar** | Sidebands around 1X at the pole-pass frequency | Motor poles, the running speed, fine resolution |
| **Cavitation or flow noise** | Broadband high-frequency sound without tones | A microphone |
| **Rub or squeal** | Half orders; a high tone that is not a harmonic | Running speed or a microphone |
| **Sub-synchronous** | A line between 0.2X and 0.8X | Running speed |
| **Resonance** | A machine line near a natural frequency | A bump test and the running speed |
| **Deviation from baseline** | The anomaly score | A learned baseline |
| **Measurement quality** | Clipping or lost samples | Any sensor |
:::

## The health score {#sec-ad-health}

The health score condenses everything into one number for trending. It starts at 100 and loses points for
three kinds of penalty:

* each finding, by its severity (2 points for INFO, 10 for WATCH, 25 for WARNING, 45 for ALARM), weighted by
  its confidence;
* the overall velocity, on a scale that follows the zones ({@fig-health});
* the thresholds of the profile: one penalty, set by the worst threshold that is exceeded.

The score is 100 minus the largest penalty and 30 % of the sum of the others. A healthy machine in zone A
scores about 95. A machine with one clear fault in zone C scores between 50 and 75. The demo machine, with
unbalance at WARNING and a bearing at WATCH in zone C, scores 64.

::: fig fig-health fig/health-score.svg
The penalty for the overall velocity, for a machine of ISO class I.
:::

::: note Trend the score, do not judge by it
A single health value is a summary of a summary. Its use is the trend: a score that falls week by week is a
signal to look at the machine, whatever its absolute value.
:::

## The baseline anomaly {#sec-ad-baseline}

With a learned baseline (Chapter 8), every capture is also compared with the machine's own healthy state. The
device compares 24 features: velocities at 1X, 2X and higher orders, acceleration, kurtosis, crest factor, the
noise floor, the axial and radial levels, and for each microphone the level, the kurtosis and the shape of the
spectrum. For each feature it computes how many standard deviations the capture lies from the learned mean,
and the **anomaly score** is the RMS of these deviations.

A score around 1 or below means "like the learning set". The default warning threshold is 3. Because the
comparison is with this machine's own normal state, it reacts to changes that no general rule would notice: a
slightly raised noise floor, a sound that has become brighter. It cannot say what changed; the detail page of
the finding lists the three features that deviate most.

## What it cannot tell you {#sec-ad-limits}

::: caution The limits of the diagnosis
* **It was validated on simulated machines.** In a test campaign of thousands of synthetic captures with one
  clear fault each, the right fault was the top finding in 94 to 100 % of the cases for every fault but one, and healthy
  machines never reached WARNING. The exception is gear mesh at the default sample rate (72 %), where the mesh
  frequency lies above the range of the accelerometer and only the microphone can judge it. That shows that the rules are consistent with the textbook patterns. It does not
  show how they perform on real machines, which are noisier and often have several faults at once.
* **Bearings, gears and cavitation depend on the microphone.** With the accelerometer alone at the default
  rate, an outer-race defect was found in fewer than half of the simulated cases.
* **There is no phase.** Bent shaft and angular misalignment, and the types of looseness, cannot be separated
  with certainty.
* **Early bearing damage is out of reach.** The first stage of bearing failure is ultrasonic.
* **Every order depends on the running speed.** Variable-speed drives and machines with several shafts can
  mislead the automatic search. Enter the speed.
:::

Use the diagnosis as an experienced colleague who looks over your shoulder: often right, always worth
hearing, never a substitute for looking yourself.
