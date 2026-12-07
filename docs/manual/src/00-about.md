# About this manual {#about}

::: lead
This book describes the whole MachineMedic system: the handheld instrument, the dashboard on your computer, and
the protocol that joins them. It is written to be read from the front if you are new to the instrument, and to
be dipped into afterwards when you need one screen, one setting or one command.
:::

## Who it is for

MachineMedic is used by three kinds of reader, and the book is organised so that each can stop where their
interest ends.

* **The operator** wants to mount the device, press Record and understand the numbers. Part II is written for
  this reader, and Chapters 4 and 5 are enough for a first measurement.
* **The analyst** wants to read spectra, compare bands and decide what a machine needs. Chapter 3 explains what
  every number means and how it is computed; Chapter 9 turns that into a working method; Part III shows the
  same analysis on the larger canvas of the dashboard.
* **The builder and developer** wants to know what is inside the case and what travels over the cable.
  Chapter 2, Part IV and the appendices are the reference for that reader.

## How the book is organised

::: table tab-about-parts widths=22,78
The four parts and the appendices.

| Part | What it answers |
|---|---|
| **I · The System** | What is MachineMedic, what hardware is inside it, and how does a vibration become a spectrum, a band value and an ISO zone? |
| **II · Using the Device** | What does the knob do, what does each screen show, where is each setting, and how do I mount, measure, analyse, calibrate and maintain the instrument? |
| **III · The Dashboard** | How do I connect MachineMedic Desktop, what does each page show, and how do I use the Test Bench, the console and the command line tool? |
| **IV · How Everything Interacts** | Which messages pass between the device and the dashboard during a connection, a measurement, a settings change and a raw stream? |
| **Appendices** | Specifications, every setting, every command, the fault rules, troubleshooting, the build and a glossary. |
:::

## Conventions

**Menu paths** are printed like this: [[Machine ▸ Shaft speed]]. On the device they start from the main menu,
which opens with a long press of the knob. In the desktop application they name a page and then a control.

**Text shown on the device screen** is printed like this: ((Click to record)).

**Setting keys** such as `adxl.odr` or `m.rpm` are the names used by the console, the command line tool and the
dashboard for the same settings that the device menus show by label. Appendix B lists them all.

**Orders** are multiples of the shaft's running speed. 1X is the running speed itself, 2X twice the running
speed, and 3.59X a frequency 3.59 times the running speed. A machine at 1,480 RPM has its 1X at 24.67 Hz.

**Amplitudes** are RMS values unless the text says peak or peak-to-peak. Vibration velocity is in mm/s,
acceleration in g (1 g = 9.80665 m/s²), displacement in µm, sound pressure level in dB re 20 µPa.

**Numbered call-outs** on a picture are explained in the list under it:

::: shot - img/device/live_00c_dashboard_manual.png w=62
1@l 8,128,476,146 The measured value the paragraph is about.
2@r 520,202,496,80 A second element.
---
:::

Four kinds of note appear in the margins of the text:

::: note
Background that helps you understand why the instrument behaves as it does.
:::

::: tip
A faster or more reliable way of doing something.
:::

::: caution
Something that gives wrong numbers, loses data or wastes your time if you overlook it.
:::

::: warning
Something that can hurt you, the device or the machine.
:::

## The demo machine

Most device screens in this book show the same simulated machine: a cooling pump running at 1,482 RPM with
unbalance and an early outer-race defect in a 6205 bearing. Its running speed is 24.7 Hz, its overall velocity
4.12 mm/s (ISO zone C for its class), and the bearing tone sits at 88.6 Hz, which is 3.59 times the running
speed. The dashboard pictures use the application's built-in simulator with the scenario *bearing outer race*,
a machine with much lower vibration at 1,480 RPM and the same kind of bearing tone. Seeing one machine throughout makes it
easier to recognise the same fact on different screens.
