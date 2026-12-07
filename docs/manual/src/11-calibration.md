# Calibration {#ch-calibration}

::: lead
The device works out of the box with typical constants. Calibration fits the numbers to your sensors: each
accelerometer chip and each microphone capsule differs a little from the typical one. Seven guided wizards do
the work; none needs more than five minutes.
:::

## What can be calibrated {#sec-cal-what}

::: table tab-cal-wizards widths=22,30,34,14
The seven calibration wizards ([[Calibration]] in the main menu).

| Wizard | Corrects | You need | Time |
|---|---|---|---|
| **Accel flat** | The zero offsets of the ADXL345 | A level, still surface | 1 min |
| **Accel 6-point** | Offsets and gains of all three axes | A flat table and six stable positions | 5 min |
| **Accel reference** | The gain of one axis against a known vibration | A shaker or vibration calibrator | 5 min |
| **IMU flat** | The zero offsets of the onboard accelerometer | A level, still surface | 1 min |
| **Ext mic SPL** | The level of the external microphone | A sound calibrator (94 dB, 1 kHz) or a reference meter | 5 min |
| **Onboard mic SPL** | The level of the onboard microphone | The same | 5 min |
| **Battery** | The battery voltage reading | A multimeter | 2 min |
:::

For a new device, the recommended order is **Accel 6-point**, **IMU flat**, the two microphones, then the
battery. *Accel reference* is worth doing only if you have a reference source.

::: note What needs calibration for which purpose
For trending one machine against itself, an uncalibrated device is adequate: its errors are the same at every
visit. For comparing readings with ISO limits, with another instrument or with another MachineMedic, calibrate
the accelerometer. For absolute sound levels in dB, calibrate the microphone; an uncalibrated microphone can
be several decibels off.
:::

## How a wizard works {#sec-cal-how}

All wizards follow the same pattern ({@fig-cal-wizard}). The screen shows the title, the step counter, an
instruction and, at the bottom, what the knob does. While a wizard runs, recording pauses, the status LED
blinks cyan and the display stays on.

::: screens fig-cal-wizard cols=3
wiz_cal_value | A step that asks for a value
wiz_cal_busy | Measuring
wiz_cal_done | The result
---
The three states of a calibration wizard, here for the external microphone.
:::

::: table tab-cal-controls widths=22,78
The knob during a wizard.

| Gesture | Effect |
|---|---|
| **Rotate** | Changes the value, on steps that ask for one. |
| **Click** | Confirms: starts the measurement of this step, or accepts the value. |
| **Long press** | Cancels the wizard. Nothing is stored. |
:::

If a step cannot be used, the wizard stays on it and says why, for example ((Moving (0.035 g). Keep it still,
then confirm)). Correct the cause and click again. When a wizard succeeds, it stores the new constants in
flash at once and shows them. When it fails, the old constants stay in force.

## The accelerometer {#sec-cal-accel}

### Accel flat

The quick calibration. It measures the device at rest and uses gravity, exactly 1 g, as the reference to find
the zero offset of each axis. It assumes that the gains are correct.

::: steps
1. Open [[Calibration ▸ Accel flat]].
2. Put the device on a level, rigid surface, on any of its faces. A stone or metal table is better than a
   desk that springs.
3. Let it settle, take your hands off, and click. The measurement takes about 1.3 seconds.
4. The result shows the three offsets, for example ((Offsets X+0.012 Y-0.006 Z+0.003 g)).
:::

The wizard accepts the measurement only if every axis is still to within 0.02 g, one axis reads between 0.8
and 1.2 g, and the other two read less than 0.3 g. Otherwise it tells you whether the device was moving or
tilted.

### Accel 6-point

The main calibration. It measures gravity in both directions on each axis, which gives the offset and the
gain of all three axes ({@fig-six-faces}).

::: fig fig-six-faces fig/six-faces.svg
The six positions of the 6-point calibration. The wizard recognises which face you present, so the order is
free.
:::

::: steps
1. Open [[Calibration ▸ Accel 6-point]]. The screen asks for the first face.
2. Place the device with the requested axis pointing up, hold it still or let it rest, and click.
3. Repeat for the other five faces. If the case does not stand on a face by itself, hold it against a square
   block.
4. After the sixth face the wizard computes, for each axis, the offset as the mean of the two readings and
   the gain as 2 g divided by their difference, and shows the gains, for example
   ((Gain X1.002 Y0.997 Z1.011)).
:::

A face is accepted when one axis carries more than 0.7 g and the others less than 0.35 g, so the faces need
not be perfectly square. If the wizard reports that an axis is out of range, repeat the calibration; a
cancel at any step discards all faces measured so far.

### Accel reference

This wizard trims the gain of one axis against a vibration of known size. Use it when you have a shaker or a
handheld vibration calibrator that produces a certified RMS acceleration at a frequency between 5 Hz and
360 Hz. A common reference is 1 g RMS at 80 Hz or 159.2 Hz. Do the 6-point calibration first.

::: steps
1. Mount the device rigidly on the reference source, with the axis you want to trim along the direction of
   the vibration.
2. Open [[Calibration ▸ Accel reference]] and turn the knob to the level of the source **in g RMS**. Divide a
   value in m/s² by 9.80665.
3. Start the source, let it settle, and click. The measurement takes about 2.6 seconds and uses the flat-top
   window for an accurate amplitude.
4. The result names the axis, the old and the new gain and the frequency found, for example
   ((Z gain 1.011 -> 1.034 (80.1 Hz))).
:::

## The onboard accelerometer {#sec-cal-imu}

[[Calibration ▸ IMU flat]] is the same procedure as *Accel flat*, for the accelerometer on the Nano. It
corrects the offsets; the gains stay at 1.

## The microphones {#sec-cal-mics}

A microphone calibration ties the device's level to a known sound pressure. You need a **sound calibrator**,
a small device that fits over the capsule and produces 94 dB at 1 kHz, or a reference sound level meter next
to a steady sound source.

::: steps
1. Make sure the microphone is detected (the microphone symbol in the status bar) and that its settings are
   the ones you will use.
2. Open [[Calibration ▸ Ext mic SPL]]. The value starts at 94.0 dB.
3. Fit the calibrator over the capsule, switch it on and let its level settle.
4. Turn the knob to the calibrator's level and click. The capture takes less than half a second.
5. The result shows the new constant, for example ((Ext mic 118.5 dB (x4 ref), -24.5 dBFS)).
:::

The wizard refuses a measurement that clipped or was too weak, and says which. [[Calibration ▸ Onboard mic SPL]]
works the same way; hold the calibrator at the small sound port of the Nano.

::: caution The onboard microphone's calibration belongs to its gain
The constant of the onboard microphone is valid only at the gain at which it was measured. If you change
[[Sensors ▸ Onboard mic ▸ Gain]], repeat the calibration. The external microphone has no such restriction.
:::

## The battery {#sec-cal-battery}

The battery reading depends on two resistors whose values vary by a per cent or so.

::: steps
1. Switch the device on, unplug the charger, and let the cell rest for a minute.
2. Measure the cell voltage with a multimeter at the battery side of the switch.
3. Open [[Calibration ▸ Battery]]. The value starts at the device's own reading.
4. Turn the knob to the multimeter's value and click.
:::

## Where the constants live {#sec-cal-constants}

The constants are settings like any other. They are stored in flash, survive a power-off and normally a
firmware update, and can be viewed under [[Calibration ▸ View values]] together with the type of the last
accelerometer calibration and its date.

::: screens fig-cal-values cols=1 cw=62
info_calibration |
---
[[Calibration ▸ View values]] on a device that has not been calibrated: offsets 0, gains 1.
:::

::: table tab-cal-constants class=small widths=24,30,26,20
The calibration constants ([[Calibration ▸ Advanced]]).

| Constant | Keys | Meaning | Default |
|---|---|---|---|
| ADXL offsets X, Y, Z | `cal.ax.ox`, `cal.ax.oy`, `cal.ax.oz` | Subtracted from the reading | 0 g |
| ADXL gains X, Y, Z | `cal.ax.gx`, `cal.ax.gy`, `cal.ax.gz` | Multiplied after the offset | 1 |
| IMU offsets X, Y, Z | `cal.imu.ox`, `cal.imu.oy`, `cal.imu.oz` | Subtracted from the reading | 0 g |
| External mic | `cal.xmic.db` | dB SPL of a full-scale signal, at gain x4 | 118.5 dB |
| Onboard mic | `cal.pdm.db` | dB SPL of a full-scale signal | 130.0 dB |
| Battery divider | `cal.batt` | Ratio of the voltage divider | 2.000 |
:::

The accelerometer reading is (raw − offset) × gain. Three actions affect the constants:
[[Calibration ▸ Reset calib.]] returns them to the defaults; [[System ▸ Defaults]] resets all other settings
and **keeps** the calibration; [[System ▸ Factory reset]] erases everything.

## Checking a calibration {#sec-cal-check}

::: table tab-cal-check widths=22,78
Quick checks after calibrating.

| What | How to check |
|---|---|
| **Accelerometer** | Open [[Sensors ▸ ADXL345 ▸ Live values]] with the device lying still. The axis that points up reads +1.000 g, the others 0.000 g, each within about 0.01 g. Turn the device over: the same axis reads −1.000 g. |
| **Gain against a reference** | Run the shaker again and read the peak on the Spectrum screen. It should match the reference within about 2 %. |
| **Microphone** | With the calibrator on, the Acoustic screen reads its level within about 0.5 dB. For a 1 kHz tone, dB(A) and dB SPL are the same. |
| **Battery** | [[Power ▸ Battery info]] agrees with the multimeter within about 0.02 V. |
:::

Recalibrate after a sensor has been replaced or re-mounted in the case, after a hard knock, when the Level
screen no longer reads zero on a level surface, and once a year if the absolute numbers matter to you. Write
down the constants before a firmware update, so that you can enter them by hand if an update ever resets the
settings.
