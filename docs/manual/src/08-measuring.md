# Mounting and measuring {#ch-measuring}

::: lead
A vibration measurement is only as good as the way the sensor is fixed and as repeatable as the place where it
is taken. This chapter covers the practical side: where and how to mount the device, how to set up a machine,
and the measuring jobs you will do most often.
:::

## Where to measure {#sec-where}

Vibration reaches the outside of a machine through its bearings. The best measuring points are therefore the
**bearing housings**, as close to the bearing as you can get, on a rigid part of the casting. Thin sheet-metal
covers, fan cowls and terminal boxes vibrate on their own and tell you little about the rotor.

A machine set of a motor and a driven machine has four bearings and so four measuring points
({@fig-mounting-points}). The device has a setting for the point, [[Machine ▸ Meas. point]], and stores it
with every record in the trend log.

::: fig fig-mounting-points fig/mounting-points.svg
The four measuring points of a motor and pump, and the three directions at each point.
:::

At each point the vibration has three directions. Because the device measures three axes at once, one
mounting gives you all three. Faults show in different directions: unbalance is radial, misalignment has a
strong axial part, and a soft foot or a loose base shows most in the vertical direction.

::: tip Measure the same way every time
A trend is only meaningful if each reading is taken at the same point, in the same orientation, at the same
speed and load. Mark the measuring points on the machine. Fit a stud at each point if you measure regularly.
:::

## Mounting the device {#sec-mounting}

::: steps
1. **Stop the machine and lock it out.** Never mount the device on a running machine.
2. **Prepare the surface.** The mounting face should be flat, clean, bare metal. Remove loose paint and rust.
3. **Use the stud.** Screw the device onto a stud or bolt in the bearing housing until the case is firm
   against the surface. Hand tight is enough; the plastic case must not be forced.
4. **Align the X arrow** with the shaft if the thread allows it. If it does not, leave the device as it sits
   and set [[Machine ▸ Axial axis]] to the axis that does lie along the shaft, or to *Unknown*.
5. **Place the microphone.** Hold or clamp the microphone module so that the capsule faces the bearing housing
   from 3 to 10 cm, away from the fan's air stream and away from the device's own case.
6. **Check the cables.** Nothing may reach a rotating part. Then start the machine.
:::

::: table tab-mounts widths=24,38,38
Ways of fixing the device, from best to quickest.

| Mounting | Good for | Limits |
|---|---|---|
| **Stud in a threaded hole** | Everything; the method the case is designed for | Needs a threaded hole or a bonded stud at each point |
| **Magnet with a threaded stud** | Walk-around checks on steel housings | Loses some of the higher frequencies; the magnet has a resonance of its own |
| **Double-sided tape or wax** | A quick look | Only the low frequencies are reliable; do not compare with stud readings |
| **Held by hand** | Not recommended | The hand damps and adds its own movement; unsafe near rotating parts |
:::

Compare only like with like. A reading taken on a magnet and a reading taken on a stud at the same point can
differ noticeably at higher frequencies, and that difference is not the machine.

::: note The Level screen as a mounting aid
[[Tools ▸ Level]] shows the tilt of the device. It is a quick check that the case sits square on a horizontal
or vertical face.
:::

## Setting up a machine profile {#sec-profile}

A profile is the device's description of one machine. Setting it up once saves time at every later visit.

::: steps
1. Open [[Machine ▸ Profile]] and choose a free profile, 1 to 4.
2. Give it a **Name** and set the **Type** and the **Meas. point**.
3. Set the **ISO class** from the size of the machine ({@fig-iso-zones}).
4. Enter the **Shaft speed** from the nameplate. Leave **Speed mode** on Auto for machines that run at a
   nearly fixed speed. Choose Manual and enter the true speed for variable-speed drives.
5. If you know it, select the **Bearing**. The number is on the bearing or in the machine's documents.
6. For Automatic Diagnostic, add **Motor poles**, **Gear teeth** and **Blades/vanes** where they apply, and
   look at the **Thresholds**.
:::

Switching to another profile loads that profile's settings, baseline and bump-test result, and clears any
alarm that is active.

## A quick measurement {#sec-quick}

For a walk-around, when you want one reading per point:

::: steps
1. Mount the device and select the profile.
2. With the device idle, **double-click** on any live screen. A progress bar appears; the capture and its
   analysis take under five seconds.
3. Read the Dashboard, then turn to Spectrum, Peaks and Bands.
4. Note the point, the velocity, the zone and the largest band, or store a record with
   [[Data log ▸ Log now]].
:::

A single capture is one sample of a fluctuating signal. For a steadier reading set [[Analysis ▸ Averages]]
to 4: the single measurement then takes four captures in a row, shows ((Measuring 2/4)) while it works, and
averages their spectra.

## Continuous recording {#sec-recording}

For watching a machine over minutes, hours or days:

::: steps
1. Click on the Dashboard, check the sensor rows, and choose **Start recording**.
2. The device now takes capture after capture. The live screens refresh after each one, and a record is
   written to the trend log at every *Log interval*, ten minutes by default.
3. Let the display dim and switch off; any movement of the knob wakes it.
4. To stop, click on the Dashboard and choose **Stop recording**.
:::

Three settings adapt a long recording. **Capture gap** inserts a pause between captures and so stretches the
battery. **Auto record** starts the recording at power-up, so that a device left on a machine resumes by
itself after a power cut. **Auto sleep** never interrupts a recording: it applies only to an idle device.

While the device records, a **double-click** freezes the screens (*Hold*) without interrupting the captures.
The pause symbol in the status bar reminds you. Double-click again to return to live results.

## The bump test {#sec-bump}

Every structure has natural frequencies at which it likes to vibrate. If a machine frequency, most often the
running speed, falls on one of them, a small force produces a large vibration: a **resonance**. A resonance
looks like a fault but is cured differently, by changing the stiffness or the speed, not by balancing or
aligning. The bump test finds the natural frequencies, so that you can tell the two apart.

::: steps
1. **Stop the machine** and let the structure come to rest. Leave the device mounted where you measure.
2. Open [[Tools ▸ Bump test]] and choose the number of taps, five by default.
3. The device first measures the background for about half a second (((Measuring noise))). Do not touch
   anything.
4. When the screen asks for the first tap, **strike the structure near the sensor** with a rubber mallet or
   the handle of a screwdriver: one firm tap, then wait for the next request. Leave at least 0.7 s between
   taps so that the ringing dies away.
5. After the last tap the device averages the responses and lists the **natural frequencies** it found, up to
   five.
:::

::: screens fig-bump cols=3
wiz_bump | Waiting for the third tap
wiz_bump_done | The natural frequencies
info_bump | Bump results, with damping
---
The bump test.
:::

If the screen says ((Clipped - tap softer)), the tap exceeded the range of the sensor. ((No data - tap
again)) means that the capture after the tap delivered no data. A tap that is too soft is not counted at all:
the screen keeps waiting. The result is stored with the profile and shown again under
[[Tools ▸ Bump results]].

**Using the result.** Compare the natural frequencies with the peak list of the running machine. A strong
line within a few per cent of a natural frequency is amplified by resonance. In the example, 31.5 Hz is far
enough from the running speed of 24.7 Hz, but the third natural frequency at 246 Hz sits almost on the tenth
harmonic. Automatic Diagnostic makes this comparison by itself.

## Learning a baseline {#sec-baseline}

A baseline is a fingerprint of the machine in good condition: the typical value and the natural scatter of
24 features of its vibration and sound. Once a baseline exists, Automatic Diagnostic compares every capture
with it and reports a deviation as an **anomaly**, often before any single value has crossed a limit.

::: steps
1. Make sure the machine is **healthy and running at its normal speed and load**. A baseline learned on a
   faulty machine teaches the device that the fault is normal.
2. Mount the device at the usual point with the microphone in its usual place, and select the profile.
3. Open [[Tools ▸ Learn baseline]] (or [[Automatic Diagnostic ▸ Learn baseline]]) and choose the number of
   captures, ten by default.
4. The device takes the captures by itself and counts them. Do not move the device or change the load.
5. The screen confirms ((Baseline learned)). [[Tools ▸ Baseline info]] shows its state.
:::

::: screens fig-baseline cols=2
wiz_baseline | Learning: capture six of ten
wiz_baseline_done | Done
---
Learning a baseline.
:::

A baseline belongs to its profile and to the conditions in which it was learned. Learn it again after a
repair, an overhaul, or a change of the mounting point or the microphone position.
