# Trends, machine, diagnosis and service pages {#ch-other}

::: lead
The remaining pages of the dashboard look after everything around the measurement: the history of a machine,
its profile, the automatic diagnosis, calibration, the settings of the device and the device itself.
:::

## Trends {#sec-pg-trends}

The Trends page shows how a machine changes over time, from two sources ({@fig-pg-trends}).

**Device log** is the trend log stored in the device's memory (Chapter 12). *Download log* reads it over the
link; the records then appear as charts, can be filtered by profile and measuring point, and can be exported
as a CSV file. The log can also be erased from here, after a confirmation.

**This session** is the history of the live values since you connected, up to the last hour. It needs no
download and shows changes while you watch.

::: shot fig-pg-trends img/desktop/trends-full.png crop=0,88,2298,1554 pad=14
---
The Trends page with the history of the session: velocity, acceleration, kurtosis, crest factor and the
amplitudes at 1X and 2X. Each chart states its last and its largest value.
:::

Dashed lines show the limits of the active profile. While Automatic Diagnostic runs, dots on the charts mark
where a warning or an alarm began.

## Machine {#sec-pg-machine}

The Machine page is the profile editor, with two calculators beside it ({@fig-pg-machine}).

::: shot fig-pg-machine img/desktop/machine.png crop=498,214,2326,1330 cut=b
1@l! 512,228,2298,250 **The four profiles.** A click makes a profile the active one on the device.
2@l! 512,502,1138,1030 **Profile settings.** Every setting of the profile with its explanation, its key and its default. Small tags show which values differ from the default.
3@r710! 1674,502,1136,1030 **Bearing and defect frequencies.** The selected bearing, its geometry, and the defect frequencies as orders, in hertz and in cycles per minute, at the present speed.
4@r 2400,1050,392,340 The strength of each defect line **right now**, in the accelerometer envelope and in the microphone envelope.
---
The Machine page.
:::

The bearing table is a working tool. For the present running speed it lists where each defect line should
appear, and beside it how strongly that line stands out of the envelope at this moment, for both sensors. In
the demo, the outer-race line stands 25.8 dB above the floor in the accelerometer envelope and 37.7 dB in the
microphone envelope, with harmonics: an outer-race defect, read directly from the table.

Below it, **Forcing frequencies** lists everything this machine can excite at its present speed, the running
speed and its harmonics, blade pass, gear mesh, the electrical line and the bearing frequencies, and says
which sensor can see each one. A frequency above the bandwidth of the accelerometer is marked as visible to
the microphone only. If a bump test has been done, the list also flags the frequencies that fall near a
natural frequency. The bump test itself can be started from this page.

## Automatic Diagnostic {#sec-pg-autodiag}

This page is the dashboard's counterpart of the device's Automatic Diagnostic menu: the place where the
diagnosis is started and stopped, and the only page on which findings, health and alarms appear
({@fig-pg-autodiag}).

::: shot fig-pg-autodiag img/desktop/autodiag.png crop=498,214,2326,1546 cut=b
1@l! 512,231,2295,366 **Status.** Whether the diagnosis runs, since when and with which setup, and a reminder of what each way of working does.
2@r! 2633,316,145,57 **Start** or **Stop**.
3@l! 541,773,1108,222 Setup **Auto**: assume nothing about the machine.
4@r! 1675,773,1103,222 Setup **Machine details**: use the active profile.
5@r 767,1017,942,70 The **profile** to diagnose against.
6@l 506,1236,800,46 The **results** line: live or from the last run, and the capture they belong to.
7@l! 512,1304,755,452 **Machine health**, 0 to 100.
8@r! 1298,1304,1509,452 **Top findings**, with confidence and severity. Further down the page, a card for each finding gives the evidence and the advice.
---
The Automatic Diagnostic page while the diagnosis runs with the setup *Machine details*.
:::

In the demo, the simulated machine has a pronounced outer-race defect. The page reports *Bearing outer race*
at 81 % confidence with severity ALARM and *Bearing wear / lubrication* at 51 % as a second, more general
finding, and a health score of 40. A red banner across the top of the window announces the alarm on every
page until you acknowledge or close it, and the navigation shows the number of findings beside the page's name.

Further down, the page holds the rest of the diagnosis:

* the **finding details**: evidence, the sensors that contributed, and what to check;
* the list of faults that could **not be assessed**, each with what is missing;
* the **alarm** state with an *Acknowledge* button, and the **thresholds** of the profile;
* the **healthy baseline**: its state, *Learn baseline* and *Clear*;
* the history of the health score and the baseline anomaly in this session.

Stopping the diagnosis clears the alarm, on the page and on the device. The page keeps the results of the
last run, greyed and marked *Last run*, until the next start.

## Calibration {#sec-pg-calibration}

The Calibration page runs the same seven wizards as the device (Chapter 11), with more room for the
instructions ({@fig-pg-calibration}). Each card says what the wizard corrects, what you need and how long it
takes. *Start* begins the wizard on the device; the page then shows the same prompts as the device's screen
and offers the buttons to confirm a step or enter a value. You can follow a wizard on either.

::: shot fig-pg-calibration img/desktop/calibration.png crop=498,214,2326,1546 cut=b
---
The Calibration page: the seven wizards, and below them the table of stored calibration values with their
defaults.
:::

The table of **calibration values** shows each constant with its key, its present value, its default and
whether it has been changed. It is the quickest way to write down a calibration before a firmware update.

## Settings {#sec-pg-settings}

The Settings page lists every setting of the device, grouped as in the device's menus
({@fig-pg-settings}). It is built from the registry that the device sends when it connects, so it always
matches the firmware it is talking to.

::: shot fig-pg-settings img/desktop/settings.png crop=498,118,2356,1642 cut=b
1@l! 538,248,616,58 **Search** by name or key.
2@t 1176,244,486,64 Show the **advanced** settings; show only those that differ from the **default**.
3@r! 2394,248,420,58 The **profile** whose settings are shown.
4@l 532,318,730,74 **Apply** staged changes, revert them, save to flash at once, restore defaults.
5@r 2280,132,566,74 **Export** the settings to a file, **import** them from one, reload from the device.
---
The Settings page. Each row shows the label, the firmware's own help text, the key and the default.
:::

**Export** and **Import** make the page a backup tool: export the settings of a device to a file, and import
them into the same device after a factory reset, or into another device. The calibration constants are part
of the export; import them only into the device they were measured on.

## Device {#sec-pg-device}

The Device page is about the instrument itself ({@fig-pg-device}).

::: shot fig-pg-device img/desktop/device.png crop=498,216,2334,1546
1@l600! 512,230,1142,1530 **Device:** name, board revision, firmware, link, storage, mode, uptime, captures, battery.
2@r! 1678,230,1140,666 **Sensors:** each sensor with its state and a switch.
3@r! 1678,920,1140,840 **Link and clock:** transport, data rates, the device's clock, and statistics of the link.
4@l 536,1062,1094,216 **Bluetooth name** of the device.
---
The upper part of the Device page.
:::

Further down the page:

* **Self-test** runs the device's self-test and shows each item as it completes; the report can be copied.
* **Wiring diagram** shows the complete wiring of the device as a colour drawing of the breadboard; Appendix F
  has the same connections as a schematic.
* **Console** is a terminal inside the application: type any command of Chapter 17 and see the reply.
* A last section holds the actions that interrupt the device: reboot, bootloader for a firmware update, deep
  sleep and factory reset. Each asks before it acts.

**Export snapshot** at the top of the page saves a snapshot of the device's information and state to a file. Attach it when you report a
problem.

## Help {#sec-pg-help}

The Help page is a short guide inside the application: how to connect, what each page does, how to read the
main values, and the keyboard shortcuts. **F1** opens it from anywhere.
