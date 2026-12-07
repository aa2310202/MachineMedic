# MachineMedic Desktop {#ch-desktop}

::: lead
MachineMedic Desktop is the dashboard of the instrument: a Windows application that shows the same
measurements as the device on a large screen, with tools that a small display cannot offer. This chapter
covers getting it, connecting it, and the layout that all of its pages share.
:::

## What the dashboard is for {#sec-dash-for}

The device is complete without a computer. The dashboard adds four things that need a larger canvas:

* **Space.** A spectrum with every peak labelled, cursors with exact read-outs, and tables of numbers beside
  the plots.
* **Everything adjustable in one place.** Each measurement setting, from the sample rate to the band edges,
  with the resolution and record time that follow from it.
* **The Test Bench.** A page on which you compose your own plots from the raw sensor streams, live or from a
  timed measurement, and export the data.
* **A simulator.** A complete simulated device with a choice of fault scenarios, for learning the instrument
  without hardware.

Like the device, the dashboard is built for manual analysis. Its pages show measurements as numbers and leave
the conclusions to you. Automatic Diagnostic has a page of its own.

## Getting the program {#sec-dash-get}

The application is a single file, `MachineMedic.exe`. It needs no installation: copy it anywhere and start it
with a double-click. It runs on Windows 10 and 11 (64-bit).

::: table tab-dash-get widths=26,74
Two ways to get the program.

| Way | Steps |
|---|---|
| **Build it** (about two minutes) | Double-click `desktop\build.bat` in the repository. The script creates a private Python environment, runs the tests, builds `desktop\dist\MachineMedic.exe` and checks the result. The build PC needs Python 3.10 or newer; the finished program needs nothing. |
| **Run from source** | `pip install -r desktop/requirements.txt`, then `python desktop/run.py`. |
:::

::: note Windows SmartScreen
The program is not code-signed, so Windows may say "Windows protected your PC" at the first start. Choose
**More info**, then **Run anyway**.
:::

## Connecting {#sec-dash-connect}

Three buttons in the header connect the application ({@fig-dash-header}).

::: shot fig-dash-header img/desktop/disconnected.png crop=1480,0,1400,112
1@b! 1538,26,140,58 **USB**: connects through the Nano's micro-USB socket. With one board plugged in it connects at once; with several it asks for the port.
2@b! 1690,26,212,58 **Bluetooth**: scans and lists the devices in range by name.
3@b! 1914,26,164,58 **Demo**: starts the built-in simulator.
4@b! 2090,26,428,58 **Scenario** of the simulator: ten machines, from healthy through unbalance, misalignment, looseness and bearing defects to cavitation, electrical and gear faults.
5@b! 2538,26,220,60 **Units** of the dashboard: velocity, acceleration, frequency and temperature.
6@b! 2778,26,74,58 **Theme**: dark or light.
---
The right half of the header before a connection.
:::

**USB** is the reliable choice and the only one that carries raw streams at full rate. Close the Arduino Serial
Monitor first: a serial port can be open in one program at a time.

**Bluetooth** needs no cable. The device advertises as `MachineMedic-XXXX`. Do not pair it in the Windows
Bluetooth settings; the application connects directly. Only one application can be connected over Bluetooth
at a time.

**Demo** needs no device at all. The simulator behaves like a device with firmware 1.4.0 and sends the same
frames, so every page works. The dashboard pictures in this book were made with the scenario *bearing outer
race*.

When a link drops, because a cable was pulled, the device restarted or went out of range, the application
reconnects by itself and restores what it was doing. On every connection it sets the device's clock.

## The window {#sec-dash-window}

All pages share one frame ({@fig-dash-window}).

::: shot fig-dash-window img/desktop/overview.png
1@l 8,122,456,950 **Navigation.** The twelve pages. The keys 1 to 9 open the first nine.
2@t! 1124,26,776,60 **Connection.** Name of the device, the link, battery charge and what the device is doing.
3@t! 1916,26,428,58 **Scenario** (Demo only).
4@t! 2360,34,158,44 **Disconnect.**
5@t! 2538,26,220,60 **Units.**
6@r 1880,132,946,74 **Actions of the page.** Here: Measure once, Record, Hold, Measurement setup.
7@r! 512,236,2306,70 **Mode strip.** Says whether Automatic Diagnostic is running, with a shortcut to its page.
8@r 504,322,2322,1424 **The page.** Cards with plots, tables and values.
9@b 4,1760,2872,38 **Status bar.** Left: device, firmware and link. Right: data rate, frames received, CRC errors and gaps.
---
The window of MachineMedic Desktop with the Overview page.
:::

The **connection pill** mirrors the status bar of the device. Its last words name the mode, for example
*Recording · Manual*, *Recording · Auto Diagnostic*, *Idle* or *Streaming ADXL+IMU*.

The right end of the **status bar** is a health check of the link. *CRC err* counts frames that arrived
damaged and were discarded; *gaps* counts frames that never arrived. On USB both stay at zero. Over Bluetooth
at the edge of its range they can rise; the measurements that do arrive are still correct, because damaged
frames are never used.

## The twelve pages {#sec-dash-pages}

::: table tab-dash-pages widths=6,24,70
The pages of the application, in the order of the navigation.

| Key | Page | What it is for |
|---|---|---|
| 1 | **Overview** | The summary of the latest measurement: velocity and ISO zone, six bands, largest peaks, all single values, the settings in use. |
| 2 | **Vibration** | The spectrum with markers and cursors, the peak table, waveform, envelope, orders, per-axis values, waterfall. |
| 3 | **Six Bands** | The six-band method: band bars beside the shaded spectrum, the band table, the band history. |
| 4 | **Acoustic** | Sound level, octave bands, the sound spectrum, the acoustic envelope, listening to a clip. |
| 5 | **Test Bench** | Your own arrangement of plots from the raw sensor streams, live or measured. |
| 6 | **Trends** | The device's trend log and the history of this session, as charts and CSV. |
| 7 | **Machine** | The four profiles, the bearing calculator, forcing frequencies, the bump test. |
| 8 | **Automatic Diagnostic** | Start and stop the diagnosis; findings, health, alarms, thresholds, baseline. |
| 9 | **Calibration** | The seven wizards and the stored constants. |
| | **Settings** | Every setting of the device, searchable. |
| | **Device** | Information, sensors, self-test, link statistics, wiring diagram, console. |
| | **Help** | A short guide and the keyboard shortcuts. |
:::

Chapters 14 to 16 go through the pages.

## Units, theme and keyboard {#sec-dash-units}

The **units button** in the header sets the units of the dashboard: mm/s or in/s, g or m/s², Hz, CPM or
orders for frequency axes, and °C or °F. These are preferences of the application. They do not change the units of the
device's own screens, which are set in the device's Units menu.

::: table tab-dash-keys widths=24,76
Keyboard shortcuts.

| Key | Action |
|---|---|
| **1** to **9** (or Ctrl+1 to Ctrl+9) | Open one of the first nine pages |
| **M** | Measure once |
| **T** | Switch between the dark and the light theme |
| **F1** | Open the Help page |
:::

In every plot the mouse works the same way: the wheel zooms, dragging pans, a double-click resets the view,
and hovering shows the nearest value. On a spectrum a click places a cursor.

## What is stored, and the command line {#sec-dash-store}

The application stores only its own preferences: theme, units, the last port and the layout of the Test
Bench. They live in the Windows registry under `HKEY_CURRENT_USER\Software\MachineMedic\Desktop`. Nothing is
sent anywhere. Measurements are saved only when you export them, to the place you choose.

```
MachineMedic.exe [--demo [SCENARIO]] [--usb COM5] [--view testbench] [--theme dark|light]
MachineMedic.exe --reset-prefs            forget the saved preferences
MachineMedic.exe --selfcheck report.json  test the program itself; exit code 0 means it is sound
```

## How the application is built {#sec-dash-arch}

For the curious, and for anyone who wants to extend it, {@fig-app-arch} shows the inside of the application.

::: fig fig-app-arch fig/app-architecture.svg
The structure of MachineMedic Desktop. Three kinds of link deliver the same frames to one Device object, whose
state the pages display.
:::

A **link** moves bytes: a serial port, a Bluetooth connection or the simulator. The **Device** object speaks
the protocol of Chapter 18: it performs the opening handshake, sends commands, matches replies to requests,
and keeps the latest state of the device, which it announces to the pages as it changes. The **Store**
remembers the history of the session and the preferences. The **StreamHub** collects raw samples for the Test
Bench. The application is written in Python with the Qt toolkit; its protocol module is the same one that
the command line tool uses, and it is tested against frames recorded from the firmware itself.
