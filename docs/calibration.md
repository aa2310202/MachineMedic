# MachineMedic calibration guide

The device works out of the box with typical default constants. Calibration
makes the numbers fit **your** sensors: individual ADXL345 chips and electret
capsules differ by more than the default allows, and the battery divider
depends on the resistors you fitted. This guide covers every wizard in
Menu ▸ **Calibration**, what you need for it, where the results are stored, how
to reset them and how to check them.

| Wizard | Corrects | You need | Time |
|---|---|---|---|
| [Accel flat](#2-accel-flat) | ADXL345 offsets (zero g) | A level, still surface | 1 min |
| [Accel 6-point](#3-accel-6-point) | ADXL345 offsets **and gains** | Six stable faces; a flat table | 5 min |
| [Accel reference](#4-accel-reference) | ADXL345 gain trim of one axis | A reference vibration source with a known g RMS (shaker or calibrator) | 5 min |
| [IMU flat](#5-imu-flat) | Onboard IMU offsets | A level, still surface | 1 min |
| [Ext mic SPL](#6-external-microphone-spl) | External microphone level (dB SPL) | A sound calibrator (94 dB, 1 kHz) or a reference sound level meter | 5 min |
| [Onboard mic SPL](#7-onboard-microphone-spl) | Onboard PDM microphone level | The same | 5 min |
| [Battery](#8-battery) | Battery voltage reading | A multimeter | 2 min |

Recommended order for a new device: **6-point** (or flat), then **IMU flat**,
then the **microphones**, then the **battery**. **Accel reference** is optional
and only worth it if you own a reference source.

---

## 1. How the wizards work

* Start one from **Menu ▸ Calibration**, the desktop app (Calibration page)
  or the console (`cal start <type>`, see [section 9](#9-the-console-and-the-desktop-app)).
* A wizard takes over the device: recording pauses, the status LED blinks
  **cyan**, and the screen never dims. Normal operation resumes when it ends.
* The screen shows the title, the step counter at the right (`2/6`), the
  instruction, and the footer with what the knob does.

![Calibration prompt](images/oled/wiz_cal_value.png)

| Control | Effect |
|---|---|
| **Rotate** | Change the value you must enter (only on steps that ask for one) |
| **Click** | Confirm: starts the measurement for this step, or accepts the entered value |
| **Long press** | **Cancel** the wizard. Nothing is stored. |

* While it measures the footer says "Measuring - keep still" with a progress bar
  (about 1 to 3 s per step).

![Calibration measuring](images/oled/wiz_cal_busy.png)

* If a step cannot be used, the wizard stays on that step and tells you why
  (for example "Moving (0.035 g). Keep it still, then confirm"). Fix the cause
  and click again.
* **Success** stores the values in flash **at once** (no need to Save), shows
  "Calibration saved" with the new constants and a toast.
* **Failure** ("Calibration failed" with the reason) stores nothing. The old
  values stay in force.
* Changing a setting that affects the sensor while a step runs (range, rate,
  gain) restarts that step: "Settings changed - confirm to measure again".

![Calibration done](images/oled/wiz_cal_done.png)

### Where the values are stored

The constants are part of the settings in the device's flash. They survive a
power-off and a firmware upload (unless the release notes say the settings
format changed). You can see them under **Calibration ▸ View values** and edit
them by hand under **Calibration ▸ Advanced**:

| Menu label | Key | Meaning | Range / default |
|---|---|---|---|
| ADXL offs X, Y, Z | `cal.ax.ox` `cal.ax.oy` `cal.ax.oz` | Subtracted from the ADXL345 reading | -2 to 2 g / 0 |
| ADXL gain X, Y, Z | `cal.ax.gx` `cal.ax.gy` `cal.ax.gz` | Multiplied after the offset | 0.5 to 2 / 1 |
| IMU offs X, Y, Z | `cal.imu.ox` `cal.imu.oy` `cal.imu.oz` | Onboard IMU offsets | -2 to 2 g / 0 |
| Ext mic cal | `cal.xmic.db` | dB SPL = dBFS + this value, defined at gain **x4** | 60 to 160 dB / 118.5 |
| PDM mic cal | `cal.pdm.db` | dB SPL = dBFS + this value at the gain it was measured | 60 to 180 dB / 130.0 |
| Batt divider | `cal.batt` | Battery divider ratio | 1.5 to 3.0 / 2.000 |

Accelerometer reading = (raw - offset) x gain. The calibration type (none, flat,
6-point) and the date are kept too and shown in **View values** (the date needs
the clock: connect the desktop app once, it sets the time).

### Reset

* **Menu ▸ Calibration ▸ Reset calib.** (confirm): offsets 0, gains 1, mic
  levels and battery divider back to the defaults, IMU gains 1, PDM calibration
  gain back to the default.
* **Menu ▸ System ▸ Defaults** resets the settings but **keeps** the calibration.
* **Menu ▸ System ▸ Factory reset** erases everything, calibration included.
* Console `defaults` (without `keepcal`) also resets the calibration;
  `defaults keepcal` keeps it.

---

## 2. Accel flat

Corrects the **zero-g offsets** of the ADXL345 from one still measurement
with gravity as the reference. Quick, but it assumes the gains are right: for
the best result use the [6-point](#3-accel-6-point) wizard.

**Equipment:** a level, rigid, still surface (a stone or metal table, not a
spring-loaded desk). The sensor can lie on **any face**: the wizard recognises
which axis carries gravity.

1. Menu ▸ Calibration ▸ **Accel flat**. Prompt: "Put the sensor on a level, still
   surface, then confirm".
2. Put the device flat and let it settle for a few seconds. Do not touch the
   table or the cable.
3. **Click**. A measurement of about 1.3 s follows.
4. The wizard accepts the measurement when:
   * every axis varies less than **0.02 g** (otherwise "Moving ... Keep it still"),
   * one axis reads between **0.8 and 1.2 g** (otherwise "Gravity reads x.xx g -
     check sensor"),
   * the other two axes read less than **0.3 g** (otherwise "Tilted - put it on a
     level surface"),
   * the resulting offsets are within +-2 g.
5. Result: "Offsets X+0.012 Y-0.006 Z+0.003 g". Stored as calibration type
   *flat*.

**Verify:** see [section 10](#10-verify-your-calibration).

---

## 3. Accel 6-point

Corrects **offset and gain of every axis** by measuring +-1 g on each of the six
faces. This is the main accelerometer calibration.

**Equipment:** a flat, level, still surface and a device whose **case faces are
flat and parallel to the sensor axes** (the sensor is mounted on the nut boss,
Z through the nut; the X arrow is printed on the case). The wizard accepts a
face when one axis carries more than 0.7 g and the others less than 0.35 g
(a misalignment of about 20 degrees at most). Use a block or a right-angle
fixture if the case does not stand on all six faces by itself.

1. Menu ▸ Calibration ▸ **Accel 6-point**. The title shows `1/6`. Prompt: "Place
   +Z up (any face order), hold still, confirm".
2. Place the device with the requested axis pointing **up** and hold it still
   (or let it rest). **Click**. About 1.3 s of measurement.
3. The prompt changes to "Got +Z. Now place -Z up, hold still, confirm". The
   suggested order is **+Z, -Z, +X, -X, +Y, -Y**, but **any order** is accepted: the wizard
   detects which face you presented. Messages you may see:
   * "Moving (0.035 g). Hold +X up still, confirm": it moved; try again.
   * "Not aligned: put one face flat (+X up), confirm": the face is tilted.
   * "Already have +Z. Place -Z up, confirm": that face is already done.
4. After the sixth face, the wizard computes for every axis
   offset = (+1 g reading + -1 g reading) / 2 and gain = 2 / (+1 g reading - -1 g reading).
5. It stops with a failure if an axis span is under 1.0 g ("Y axis span 0.40 g -
   redo"), or an offset exceeds 2 g or a gain falls outside 0.5 to 2.0
   ("X axis out of range"). Check the faces and repeat.
6. Result: "Gain X1.002 Y0.997 Z1.011". Stored as calibration type *6-point*.

A cancel (long press) at any step throws away all faces measured so far.

**Verify:** see [section 10](#10-verify-your-calibration).

---

## 4. Accel reference

Trims the **gain** of the excited axis against a reference vibration of known
amplitude. Use it when you have a **shaker or a handheld vibration calibrator**
that produces a known RMS acceleration between 5 Hz and 0.45 x the sample rate
(360 Hz at the default 800 Hz). A common reference is **1 g RMS** or 10 m/s2 (1.019 g) RMS at 80 Hz or 159.2 Hz.
Do the 6-point wizard first: this one corrects a single axis gain only.

**Equipment:** a shaker/calibrator with a **certified RMS** level and a rigid
mounting adapter for the device (the M-thread nut helps). Mount it so the axis
you want to calibrate is along the shaking direction.

1. Menu ▸ Calibration ▸ **Accel reference**. Prompt: "Mount on a reference shaker,
   enter its level, confirm". The value field is **"Ref level g RMS"**, range
   0.05 to 10 g, default 1.00 g.
2. Mount the device, start the shaker, wait for the level to settle.
3. **Rotate** the knob to the shaker's stated level in **g RMS** (not peak, not
   m/s2; divide m/s2 by 9.80665). **Click** to measure (2048 samples, about 2.6 s).
4. The wizard takes the three axes, finds the one with the strongest tone (5 Hz up
   to 0.45 x rate) using a flat-top window for accurate amplitude, and computes
   new gain = old gain x reference / measured.
5. Failures: "No vibration found - check the shaker" (under 0.02 g RMS) or
   "Gain 2.40 out of range (read 0.42 g)" (new gain outside 0.5 to 2.0: the level you
   entered is wrong, the mounting is loose or the frequency is outside the range).
6. Result: "Z gain 1.011 -> 1.034 (80.1 Hz)".

Repeat for the other axes by remounting the device.

---

## 5. IMU flat

Corrects the zero-g offsets of the **onboard IMU**, which is used as a second
vibration sensor and as the main sensor when the ADXL345 is missing. The
procedure is the same as [Accel flat](#2-accel-flat):

1. Menu ▸ Calibration ▸ **IMU flat**: "Put the device flat and still, then confirm".
2. Put the device on a level, still surface (any face), **click**. A shorter
   measurement of 256 samples follows.
3. The same checks apply (still, one axis near 1 g, level). Result: offsets
   shown in g, stored as IMU offsets. The IMU gains are not changed (they stay 1.0).

This wizard needs the IMU to be found ("Onboard IMU not found" otherwise).

---

## 6. External microphone SPL

Makes **dB SPL** and **dB(A)** of the external microphone absolute.

**Equipment:** a **sound level calibrator** (the usual one produces 94 dB at
1 kHz, with an adapter for a 1/2" or the capsule's diameter) or a reference
sound level meter next to a steady, stable tone source. The capsule must be
sealed in the calibrator's coupler or at a known distance from a stable
source. Silence in the room helps.

**Before you start:** plug in the microphone (the mic symbol shows in the
status bar; the wizard refuses otherwise with "Plug in the external mic"), leave
**External mic** enabled and set **Gain** to the value you will really use.
The constant is stored for gain x4 and corrected for the gain you measure at,
so you may change the gain later without recalibrating the level.

1. Menu ▸ Calibration ▸ **Ext mic SPL**: "Expose the ext mic to a known level, enter
   dB, confirm". The value is **"Ref level dB SPL"**, range 40 to 130 dB, default **94.0** dB, step 0.5.
2. Fit the calibrator on the capsule and switch it on. Wait until its level has settled.
3. Rotate to the calibrator's level (94 dB for a standard calibrator; correct for
   altitude/pressure if the calibrator's certificate requires it).
4. **Click**. About 0.4 s (at 32 kHz) of audio is captured.
5. The wizard refuses the measurement when:
   * it clipped: "Clipped - use a lower level, confirm" (use gain x1 or x2, or
     a lower reference level),
   * the signal is too weak: "Signal too low - check the mic, confirm",
   * no audio came in: "No audio captured - confirm to retry".
6. Result: "Ext mic 118.5 dB (x4 ref), -24.5 dBFS". dB SPL = dBFS + the stored
   constant.

---

## 7. Onboard microphone SPL

The same wizard for the **PDM microphone** in the case.

1. Menu ▸ Calibration ▸ **Onboard mic SPL**: "Expose the onboard mic to a known level,
   enter dB, confirm". Range 40 to 130 dB, default 94.0.
2. Hold the calibrator at the **microphone port** of the Nano (a small hole on the
   board). If the calibrator's coupler cannot seal there, use a stable sound
   source and a reference sound level meter at the same distance instead.
3. **Click**. About 0.8 s at 16 kHz.
4. The result also stores the **PDM gain at which you calibrated**
   (`Sensors ▸ Onboard mic ▸ Gain`). The value is only valid at that gain:
   **if you change the gain, repeat this wizard.**

Result: "PDM mic 130.0 dB at gain 20, -36.0 dBFS".

---

## 8. Battery

Makes the battery voltage and percent exact.

**Equipment:** a **multimeter** on its DC volts range.

1. Switch the device **on** (the battery voltage must be present; with only USB
   and the switch off the wizard says "No battery voltage (switch it on)").
2. If you can, **unplug the charger** and let the cell rest for a minute: while
   charging the terminal voltage is higher and the percent is not meaningful.
3. Measure the battery voltage with the multimeter. Measure at the battery
   side of the slide switch (the VBAT_SW node, see
   [../hardware/README.md](../hardware/README.md) section 4), not at the 3.3 V pin.
4. Menu ▸ Calibration ▸ **Battery**: "Measure the battery with a meter, enter volts,
   confirm". The value starts at the device's current reading (range 3.00 to 4.30 V,
   step 0.01 V).
5. **Rotate** to the multimeter value and **click**. The new divider is
   old x entered voltage / displayed voltage. It must stay within 1.5 to 3.0
   (otherwise "Scale 3.40 out of range": check the resistors R8/R9).
6. Result: "Divider 2.0000 -> 2.0310 (3.92 V)".

---

## 9. The console and the desktop app

The same wizards run over USB and Bluetooth. In a terminal (115200 baud):

```
cal list                       # the wizards: adxl_flat adxl_6pt adxl_ref imu_flat xmic_spl pdm_spl battery
cal start adxl_6pt             # starts, replies with the prompt, step count and value limits
cal confirm                    # the "click" (add the value for steps that need one)
cal confirm 94                 # e.g. the reference level in dB for xmic_spl / pdm_spl
cal status                     # prompt, step, busy / done / result
cal cancel
get cal.ax.gz                  # read a constant
set cal.ax.gz 1.011            # or write one by hand
```

The desktop app's Calibration page guides you through the same steps with the
same prompts and shows the stored values.

---

## 10. Verify your calibration

**Accelerometer** (Menu ▸ Sensors ▸ ADXL345 ▸ **Live values**, device lying still on a
face):

* The axis that points up reads **+1.000 g** (within about 0.01 g), the other two
  read **0.000 g** (within about 0.01 g). Turn the device onto the opposite face:
  the same axis must read **-1.000 g**. This is a good check for each of the six
  faces after a 6-point calibration. `|a|` (magnitude) should be 1.000 g in every pose.
* The **Level** screen (Tools ▸ Level) with the device flat shows pitch and roll
  near 0.0 degrees.
* For the gain after **Accel reference**: re-run the shaker at the same level and
  read the `Z acc` spectrum peak or the Overview RMS; it should match the
  reference within about 2 percent.
* Compare with the onboard IMU: both sensors are calibrated separately but
  read the same 1 g when lying still.

**Microphone** (calibrator on, Acoustic screen):

* The calibrated **SPL** reads the calibrator's level (94.0 dB, within about
  0.5 dB). The **dB(A)** of a 1 kHz tone is about the same as the SPL.
* At a second level (a different reference or a meter next to a noise source) the
  difference to the reference should be a few dB at most: the microphones are
  not precision measurement microphones.

**Battery** (Menu ▸ Power ▸ **Battery info**): the voltage matches the multimeter
within about 0.02 V.

**See all values** in Menu ▸ Calibration ▸ **View values**: the calibration type
(none, flat, 6-point) and the dates (if the clock was set), offsets, gains, mic
levels and the battery divider.

![Calibration values](images/oled/info_calibration.png)

---

## 11. When to recalibrate

* After a firmware change that resets the settings (check **View values** after an update).
* After the sensor was replaced, dropped or re-mounted in the case.
* If the **Level** screen or the live values read off at rest.
* After changing the **PDM gain** (onboard mic) or moving the microphone
  capsule to another model.
* If the battery percent does not match reality or you changed R8/R9.
* Once a year for work whose absolute numbers matter.

For problems see [troubleshooting.md](troubleshooting.md); the full user manual
is [user-manual.md](user-manual.md).
