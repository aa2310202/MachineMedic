# Introduction {#ch-intro}

::: lead
MachineMedic is a handheld instrument that listens to rotating machines. You screw it onto a motor, a pump, a
fan or a gearbox, turn its knob, and it tells you how hard the machine shakes, at which frequencies, and how
that compares with what is acceptable for a machine of that size.
:::

## What MachineMedic is {#sec-what}

Every rotating machine vibrates, and the way it vibrates changes as it wears. An unbalanced rotor shakes once
per revolution. A misaligned coupling shakes twice per revolution. A damaged bearing adds a faint ticking whose
rhythm follows the geometry of the bearing. Condition monitoring is the craft of measuring these movements and
reading them before the machine fails.

MachineMedic puts the tools of that craft into one small case. It is built around an Arduino Nano 33 BLE Sense
and measures in two ways at once:

* **structure-borne vibration**, with an ADXL345 accelerometer bonded above a nut in the floor of the case, and
  with the accelerometer that sits on the Nano itself;
* **airborne sound**, with a small microphone module on short leads that you hold near the machine, and with
  the microphone on the Nano.

From these signals the device computes the quantities a vibration analyst works with, shows them on its own
screen, keeps a trend log in its memory, and sends everything over Bluetooth or USB to a dashboard on your
computer. {@fig-system-overview} shows the whole system.

::: fig fig-system-overview fig/system-overview.svg
The MachineMedic system. Two kinds of sensor feed one analysis; the results appear on the device and travel
over either link to the dashboard. Commands and settings travel the other way.
:::

In numbers: four sensors are recorded together, two accelerometers and two microphones; the device has 18
live screens, one turn of the knob apart; it has 134 settings, every one of them reachable from the device,
from the dashboard and from the console; and it has two links, Bluetooth LE and USB, which speak one protocol.

## What it measures {#sec-measures}

::: table tab-measures widths=24,34,42
The quantities MachineMedic measures and where they come from.

| Quantity | Unit | What it tells you |
|---|---|---|
| **Overall velocity** | mm/s RMS, 10 to 1,000 Hz | How severe the vibration is. This is the quantity the ISO severity zones A to D judge. |
| **Acceleration** | g RMS and peak | The force side of the vibration; sensitive to impacts and high frequencies. |
| **Crest factor, kurtosis** | ratios | Whether the signal is smooth or made of impacts. |
| **Running speed** | Hz, RPM | The shaft speed, found in the spectrum or entered by you. Everything "per revolution" hangs on it. |
| **Spectra** | g, mm/s or µm against Hz | Which frequencies carry the vibration: acceleration, velocity, displacement. |
| **Peaks and orders** | Hz, multiples of the running speed, mm/s | The strongest lines, each with its frequency, its order and its amplitude. |
| **Six bands** | mm/s RMS per band | The velocity in six bands of the running speed: below 1X, 1X, 2X, 3X, 4 to 10X, above 10X. |
| **Envelope spectrum** | g against Hz | The repetition rate of impacts, the signature of rolling-bearing defects. |
| **Sound level** | dB SPL, dB(A), octave bands | How loud the machine is and where in the audible band. |
| **Environment** | °C, % RH, hPa | Temperature, humidity and pressure inside the case. |
:::

## Two ways of working {#sec-two-ways}

MachineMedic is built for **manual analysis**. Out of the box it measures and shows numbers, and it leaves the
conclusion to you. It does not name a fault, it does not score the machine and it never raises an alarm. This
is deliberate: a number you have read yourself, on a spectrum you understand, is worth more than a verdict you
have to take on trust.

When you want a second opinion, you start **Automatic Diagnostic**. While it runs, a rule engine examines every
capture, names the faults it finds with a confidence for each, computes a health score from 0 to 100, compares
the machine with a healthy baseline if you have recorded one, and raises alarms on the LED, the screen and an
optional buzzer. You stop it again whenever you like, and it is off after every power-up unless you ask
otherwise. {@fig-manual-vs-auto} shows what each way of working adds.

::: fig fig-manual-vs-auto fig/manual-vs-auto.svg
Manual analysis and Automatic Diagnostic. The measurements on the left are computed for every capture. The
diagnosis on the right exists only while Automatic Diagnostic runs.
:::

::: screens fig-two-dashboards cols=2
live_00c_dashboard_manual | Manual analysis: the strongest line of the spectrum
live_00_dashboard | Automatic Diagnostic running: health and the top finding
---
The home screen of the device in both ways of working. The measurements are the same; the last line and the
upper right corner change.
:::

## Three places to read the results {#sec-three-places}

**The device itself.** A 1.44-inch colour display shows eighteen live screens, from a summary to spectra,
bands, an envelope spectrum and a sound level meter. One knob controls everything. The device needs no computer
to do its job. Part II of this book describes it.

**MachineMedic Desktop.** A Windows application that connects over USB or Bluetooth. It shows the same
measurements on a large canvas, with cursors that read harmonics and sidebands, a page for the six-band
method, and a *Test Bench* on which you compose your own plots from the raw sensor streams. It also contains a
simulator, so you can explore every page without a device. Part III describes it.

**The console and the command line.** A plain text console that works in any serial terminal, and a Python
tool for scripts and long recordings. Chapter 17 describes both.

::: gallery fig-three-places cols=2 widths=27,73 frame=1
img/device/tft_09_dashboard_manual.png | The device: Dashboard above, Spectrum below
img/desktop/bands.png | MachineMedic Desktop: the Six Bands page
---
The same kind of machine on the device's display and in the desktop application.
:::

## What to expect from it {#sec-limits}

MachineMedic is honest about its reach, and so is this book. Four limits shape everything else.

**The accelerometer sees up to about 360 Hz.** The ADXL345 module talks over I²C, which limits it to 800
samples per second and therefore to a usable bandwidth of 360 Hz. That covers the running speed and its
harmonics on most machines, which is where unbalance, misalignment and looseness show. Bearing resonances,
most gear-mesh frequencies and cavitation lie higher. For those the device relies on the envelope of the band
it can see and on its microphones.

**There is no phase.** The device has no tachometer and no second synchronised sensor. Some faults that an
analyst separates by phase, such as a bent shaft and angular misalignment, look alike to it.

**The automatic rules were tuned on simulated machines.** They follow published vibration-analysis practice,
and they were tested on thousands of synthetic captures, but not yet on a library of real faulty machines.
Treat a finding as a lead to follow, not as a result.

**It is not a certified instrument.** The ISO zones and alarm limits are guidance. After calibration the
numbers are good enough to trend a machine and to compare machines; they do not replace a calibrated
analyser where a contract or a safety case depends on the value.

## Safety {#sec-safety}

::: warning Before you measure
* **Rotating parts.** Mount the device only on a machine that is stopped and locked out. Mount it on a
  stationary part, never hold it by hand against a spinning one, and keep the microphone, its leads, your
  hands, hair and clothing clear of shafts, belts and couplings.
* **Mains voltage.** MachineMedic does not isolate you from the machine. Measure only on machines that are
  properly guarded and earthed, and leave electrical work to a qualified person.
* **The lithium-ion cell.** Never short, puncture, bend or overheat the cell. Do not use a swollen or dented
  cell. Charge between 0 and 45 °C, on a surface that does not burn.
* **Not a protection system.** An alarm from this device must never be the only thing that stands between a
  machine and damage, or between a person and harm.
:::
