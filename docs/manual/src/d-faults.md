# Fault rules of Automatic Diagnostic {#app-faults}

::: lead
This appendix states, for each fault, what evidence Automatic Diagnostic looks for and how it grades it.
Chapter 10 explains the common ideas; the file `docs/diagnostics.md` in the repository gives every formula.
:::

## How to read the rules {#sec-rules-read}

Three terms recur. **ramp(x, lo, hi)** is the soft limit of Chapter 10: 0 at and below *lo*, 1 at and above
*hi*, linear between. The **gate** is the significance gate, which removes amplitude-based findings on
machines whose overall velocity is far inside zone A. The **speed factor** multiplies rules that depend on
orders by the confidence of the running speed, which is 1 when you entered the speed by hand.

*R* is the main radial axis, the one through the nut, and *A* the axial axis. 1X, 2X and so on are the
velocities of the lines at those orders. Percentages are ratios of amplitudes.

## Shaft and structure {#sec-rules-shaft}

::: table tab-rules-shaft class=small widths=18,52,30
Rules for faults at the running speed and its harmonics.

| Fault | Evidence | Severity from |
|---|---|---|
| **Unbalance** | Key: 1X is a large share of the radial velocity, ramp(1X / velocity, 50 %, 80 %). Lowered by harmonics, half orders or sub-synchronous lines above 15 % of 1X, and by axial 1X above about a third of the radial. Supported by similar 1X in both radial directions and a low crest factor. Gated. | The 1X velocity |
| **Misalignment** | Parallel type: ramp(2X / 1X, 40 %, 100 %), supported by 3X. Angular type: axial vibration above a quarter to 60 % of the radial, supported by a raised radial 2X. The larger of the two patterns counts and names the type. Gated. | 2X and 3X, or the axial lines |
| **Bent shaft** | Axial 1X about as large as radial 1X, with a small axial 2X, and 1X dominant overall. The confidence is capped at 75 %, because only phase can confirm a bent shaft. Needs the axial axis. | The 1X velocity |
| **Looseness** | Counts the harmonics 2X to 10X that exceed 20 % of 1X and three times the noise floor, and the half orders that exceed 15 %. Three harmonics give 0.75, four or more 1. Supported by impacting (crest factor, kurtosis) and a raised floor; a rattle heard by a microphone adds a little. | All order lines together |
| **Sub-synchronous** | The strongest discrete line between 0.2X and 0.8X, searched in a spectrum whitened against the sensor's low-frequency noise. A line at exactly 0.5X counts half, since it belongs to looseness or rub. The evidence names the likely source: cage, oil whirl, or belt. | That line |
| **Resonance** | A forcing frequency (1X, 2X, blade pass or gear mesh) lies within 15 % of a natural frequency from the bump test; full weight within 6 %. Weighted by how much of the vibration that line carries. Needs a bump test. | That line |
:::

## Bearings {#sec-rules-bearings}

::: table tab-rules-bearings class=small widths=18,52,30
Rules for rolling bearings.

| Fault | Evidence | Severity from |
|---|---|---|
| **Outer race, inner race, rolling element, cage** | For each sensor's envelope: the line at the defect frequency, ramp(SNR, 8 dB, 14 dB), raised by harmonics at exact multiples; or a full series of harmonics with a weak fundamental. Inner-race evidence is raised by sidebands at ±1X. A rolling-element defect is searched at twice the ball-spin frequency. A cage line without harmonics counts little. The accelerometer and the microphone are fused. Not gated: the overall velocity says little about early bearing damage. Needs the bearing and the running speed. | A stage estimate: envelope only = WATCH; also in the velocity spectrum, or three harmonics, or inner-race sidebands = WARNING; with a raised floor or high-frequency level = ALARM |
| **Bearing wear or lubrication** | Needs no geometry. Accelerometer: kurtosis, crest factor, high-frequency RMS, non-synchronous energy, kurtosis of the envelope band. Microphone: kurtosis, envelope kurtosis, high-frequency share. Plus the strongest envelope line that is not a shaft order or a mains multiple, if it has a harmonic or sidebands on both sides. Suppressed when a specific bearing defect already explains the impacts. | Kurtosis or crest above their limits = WATCH; high-frequency RMS above the acceleration limits = WARNING or ALARM |
:::

The threshold of 8 dB is not arbitrary. A line of pure noise in an envelope spectrum exceeds 6 dB above the
floor about once in sixteen tries, and each capture tests four defect frequencies on two sensors. Starting at
6 dB produced false findings on healthy simulated machines; starting at 8 dB, with harmonics counted only at
exact multiples of a line that was actually found, removed them.

## Driven components and electrical faults {#sec-rules-other}

::: table tab-rules-other class=small widths=18,52,30
Rules for gears, blades, electrical and fluid faults.

| Fault | Evidence | Severity from |
|---|---|---|
| **Gear mesh** | The line at teeth × 1X, in the accelerometer's peak list if it lies below the bandwidth, otherwise in the microphone's tones. The key is sidebands at ±1X and ±2X: a healthy gear whines too, and the sidebands show wear or eccentricity. Sidebands found exactly where the speed predicts them also confirm the speed. Needs the tooth count. | The mesh line's velocity; microphone-only detections are WATCH, or WARNING with two sidebands |
| **Blade or vane pass** | The line at blades × 1X as a share of the velocity or relative to 1X. The matching tone in the sound supports it but, being normal fan noise, never decides alone. Needs the blade count. Gated. | That line |
| **Electrical** | The line at twice the mains frequency as a share of the velocity, where it can be told apart from a shaft harmonic; hum in the sound supports it. Weighted by machine type, highest for motors. The evidence recommends the power-off test. | That line |
| **Rotor bar** | Sidebands around 1X at the pole-pass frequency, which follows from the motor poles and the slip. Needs a resolution fine enough to separate them, so long captures; otherwise not assessable. A heuristic: confirm with a current analysis. | WATCH, or WARNING for strong sidebands |
| **Cavitation or flow noise** | From the microphone: broadband high-frequency sound that is noise-like and has no dominant tone. A raised high-frequency floor of the accelerometer supports it. Weighted by machine type, highest for pumps; for other machines it is reported as flow noise. | WATCH, or WARNING for pumps at high confidence |
| **Rub or squeal** | Accelerometer: a 0.5X line relative to 1X, or several half orders. Microphone: a prominent tone above 1 kHz that is not a harmonic of the shaft, the gear or the blades. Capped at 85 %: a rub is hard to confirm without an orbit. | WATCH, or WARNING when both sensors agree |
:::

## Baseline and measurement quality {#sec-rules-meta}

::: table tab-rules-meta class=small widths=18,52,30
Rules that do not describe a mechanical fault.

| Finding | Evidence | Severity from |
|---|---|---|
| **Deviation from baseline** | The anomaly score: the RMS of the deviations of 24 features from their learned means, each in units of its learned scatter. Amplitudes are compared on a logarithmic scale, and a minimum scatter of 5 % keeps a very steady learning session from making every later re-mount look abnormal. | 75 % of the anomaly limit = WATCH, the limit = WARNING, three times the limit = ALARM |
| **Measurement quality** | A clipped accelerometer, a buffer overrun or a clipped microphone. Does not lower the health score. | WATCH |
:::

## Severity, level and health {#sec-rules-severity}

**Severity of a finding.** The amplitude named in the last column is compared with the zone limits of the
machine class: below A/B is INFO, up to B/C is WATCH, up to C/D is WARNING, above is ALARM. In custom alarm
mode the two velocity limits of the profile take the place of the zones. A gated finding with no
significance is INFO, and a confidence below 60 % demotes a finding by one level.

**Overall level.** The worst of the finding severities, the zone of the overall velocity (C is WARNING, D is
ALARM), and the profile's indicator limits (acceleration as WARNING or ALARM; kurtosis, crest factor, sound
level and temperature as WATCH).

**Health score.** 100 minus the largest penalty and 30 % of the sum of the others. A finding costs 2, 10, 25
or 45 points by severity, scaled between half and full weight by its confidence. The overall velocity costs
0 to 5 points in zone A, 5 to 20 in B, 20 to 45 in C and 45 to 70 in D. An exceeded threshold costs 5, 20 or
40 points.

## How the rules were tested {#sec-rules-validation}

The rules run on a PC in the same code that runs on the device. A test campaign generates synthetic machines,
each with random speed, fault strength, background and sensor noise, passes them through the complete
analysis and counts how often the right fault comes out on top.

::: table tab-validation class=center widths=46,27,27
Detection rates on simulated machines, 100 machines per scenario, accelerometer and external microphone.

| Scenario | At 800 Hz | At 3,200 Hz |
|---|---|---|
| Unbalance | 100 % | 100 % |
| Parallel misalignment | 100 % | 100 % |
| Angular misalignment | 100 % | 100 % |
| Bent shaft | 99 % | 97 % |
| Looseness | 94 % | 96 % |
| Outer race, bearing configured | 100 % | 100 % |
| Inner race, bearing configured | 100 % | 98 % |
| Bearing without geometry, found as bearing wear | 99 % | 99 % |
| Cavitation (pump) | 100 % | 100 % |
| Electrical, twice the line frequency | 100 % | 100 % |
| Gear mesh, 23 teeth | 72 % | 100 % |
| Blade pass (fan) | 100 % | 100 % |
| Rub | 99 % | 96 % |
| Sub-synchronous | 100 % | 98 % |
| Resonance, after a bump test | 100 % | 100 % |
| Anomaly against a baseline | 99 % | 96 % |
| Healthy machines reaching WATCH or more | 0 % | 0 % |
:::

::: caution Read these numbers for what they are
The machines are simulated, with clearly developed faults, one fault at a time, and the rules were tuned on
the same kind of simulation. The table shows that the rules are consistent with the textbook signatures. It
does not show how they perform in the field. No recordings of real faulty machines have been evaluated yet.
:::
