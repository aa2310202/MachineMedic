# The hardware {#ch-hardware}

::: lead
Inside the case are six modules and a handful of small parts. This chapter explains what each one does, how
they are connected, how the device is powered, and why the accelerometer sits exactly where it does.
:::

## The parts at a glance {#sec-parts}

The centre of the instrument is an **Arduino Nano 33 BLE Sense**: a thumb-sized board with an nRF52840
processor, a Bluetooth radio, a USB port, and a group of sensors of its own. Around it sit an accelerometer, a
microphone module, a display, a rotary encoder and the power parts. {@fig-hardware-blocks} shows how they are
connected.

::: fig fig-hardware-blocks fig/hardware-blocks.svg
The modules of the device and the signals between them. The pin names are those printed on the Nano.
:::

::: table tab-parts widths=24,30,46
The main parts. Appendix F lists the parts of the default build; the complete bill of materials is the file `hardware/BOM.csv`.

| Part | Type | Role |
|---|---|---|
| **Processor board** | Arduino Nano 33 BLE Sense, Rev2 (Rev1 also works) | Runs the firmware. Carries a second accelerometer, a microphone and the environment sensors. |
| **Accelerometer** | ADXL345 on a Keyestudio KS0012 module | The main vibration sensor, bonded above the mounting nut. |
| **Microphone** | KY-037-type module with an electret capsule | The main sound sensor, on short leads so it can face the machine. |
| **Display** | 1.44-inch colour TFT, ST7735S, 128 × 128 pixels | Shows the live screens and menus. A 1.3-inch OLED works as an alternative. |
| **Knob** | KY-040 rotary encoder with push button | The only control. |
| **Battery and charger** | 1,200 mAh lithium-ion cell, TP4056 USB-C module | About 29 hours of recording; charges from a 5 V adapter rated 1 A or more. |
| **Enclosure** | 3D-printed case with a captive M5 nut | Holds everything and carries the vibration to the accelerometer. |
:::

## The sensors {#sec-sensors}

### The ADXL345 accelerometer

The ADXL345 measures acceleration on three axes with a resolution of 3.9 mg per count. MachineMedic runs it in
full-resolution mode with a range of ±16 g by default, so that impacts do not clip. The module is the 5-pin
Keyestudio KS0012, which offers the I²C bus only. At the bus speed of 400 kHz the chip delivers 800 samples
per second on each axis, and that sets the frequency range of the instrument:

::: eq eq-bandwidth
usable bandwidth = 0.45 × sample rate = 0.45 × 800 Hz = 360 Hz
:::

The chip keeps the last 32 samples in a buffer of its own. At 800 Hz that buffer fills in 40 ms, so the
firmware must empty it at least that often, whatever else it is doing. Chapter 3 shows how the firmware
organises its work around this deadline.

The noise of the chip is about 6 mg RMS on X and Y and 9 mg RMS on Z over the 400 Hz band. Averaging several
spectra steadies the noise floor of the spectrum, so that small lines stand out of it.

::: note Faster sampling
Rates of 1,600 Hz and 3,200 Hz exist in the settings. 1,600 Hz is experimental on I²C. 3,200 Hz needs an
8-pin ADXL345 board on the SPI bus, and the TFT display occupies the SPI pins, so that combination works only
with the OLED display.
:::

### The onboard accelerometer

The Nano carries an inertial sensor of its own: an LSM9DS1 on Rev1 boards and a BMI270 on Rev2 boards. It
sits on the circuit board, not on the nut, so it sees the machine through the case and the wiring. MachineMedic
uses it as a second vibration channel, as the sensor for the bubble level, and as the main sensor when the
ADXL345 is missing or switched off. Its nominal rates are 100 to 800 Hz on a Rev2 board and 119 to 952 Hz on a Rev1 board; the firmware
measures the true rate on every capture.

### The external microphone

The KY-037 module is an electret capsule with a bias resistor. Its analogue output, AO, is the capsule itself:
the sound as a few tenths of a millivolt riding on a DC level. The module's comparator and its digital output
are not used. The processor's analogue-to-digital converter samples AO at 32 kHz by default.

Because the sound signal is so small, the wiring decides how good the microphone is. The recommended hookup
adds four parts: a 100 Ω resistor and a 10 µF capacitor that keep supply noise away from the capsule, and a
1 kΩ resistor with a 1 nF capacitor that stop high-frequency noise from folding into the audible band.
Without them the microphone works, but its noise floor is far above that of the onboard microphone.

::: caution Keep the microphone off the case
The case is bolted to a vibrating machine. A microphone fixed to the case measures the case. Run the module on
its leads and hold or clamp it 3 to 10 cm from the bearing housing, out of any draught.
:::

### The onboard microphone and the environment sensors

The Nano's own microphone is a digital PDM microphone sampled at 16 kHz (41.667 kHz as an option). It sits
inside the case and hears more of the room than of the machine, so it serves as a fallback and as a second
opinion. The temperature, humidity and pressure sensors also sit on the Nano. They report the air inside the
case, which is warmer than the room and is not the surface temperature of the machine.

## Display and knob {#sec-display-knob}

The **TFT** has 128 × 128 pixels in colour. The firmware draws its user interface as a picture of 128 × 64
pixels, so the TFT shows two of them: the screen you are working with in the upper half and a second live
screen in the lower half. Colour carries meaning: ISO zones, severities and recording state each have their
own colours. The alternative **OLED** has 128 × 64 pixels in one colour and shows the upper picture only.
Every screen in this book exists on both displays.

The display cannot answer back, so the firmware cannot detect which variant of the TFT you have. Modules that
look the same differ in the position of the glass, the order of red and blue, and inversion. Chapter 4
explains how to step through the four variants if the picture looks wrong.

The **knob** is a rotary encoder with detents and a push button. Four gestures, described in
Chapter 5, operate the whole instrument.

## Power {#sec-power}

A single lithium-ion cell powers the device. {@fig-power-path} follows the current from the charger to the
3.3 V rail.

::: fig fig-power-path fig/power-path.svg
The power path. The switch sits in the positive line, the diode D1 isolates the cell from the Nano's USB
supply, and a divider lets the processor measure the cell.
:::

Three design decisions are worth knowing, because they explain how the device behaves.

**The switch is in the positive line.** The cell therefore charges with the switch in either position, and the
device is truly off when the switch is off: only the protection chip draws a few microamperes.

**The diode D1 is mandatory.** When you plug the Nano's own USB port into a computer, the Nano feeds USB power
to its VIN pin. Without D1 that voltage would charge the cell with no control of current or voltage. With D1
the two supplies cannot meet.

**The battery is measured before the diode.** The processor reads half the cell voltage on pin A6 against an
internal reference, so the reading does not depend on the 3.3 V rail. With the switch off it reads zero, which
the firmware reports as "no battery", and the gauge on the screen then shows **USB**.

::: table tab-battery-life widths=62,38 class=num
Estimated current of the device on the 3.3 V rail. Measure yours: the display dominates.

| Consumer | Current |
|---|---|
| Nano running the analysis, Bluetooth connected, power LED off | 10 to 15 mA |
| TFT display with the backlight at full brightness | 15 to 30 mA |
| OLED display instead of the TFT | 6 to 12 mA |
| Onboard sensors and microphone | about 1.5 mA |
| ADXL345, encoder pull-ups, microphone bias, dividers | about 1 mA |
| **Total with the TFT (plan with 35 mA)** | **30 to 45 mA** |
:::

At 35 mA the 1,200 mAh cell lasts about **29 hours** of continuous recording; with the OLED about 40 hours.
Dimming and switching off the display after a time, a pause between captures and a dark power LED all extend
this. Chapter 12 describes what happens as the cell runs down.

## The enclosure and the measuring path {#sec-enclosure}

An accelerometer can only measure what reaches it. Between the machine and the chip, every soft or loose
element absorbs high frequencies and adds resonances of its own. The case is therefore designed around one
short, stiff path, shown in {@fig-vibration-path}.

::: fig fig-vibration-path fig/vibration-path.svg
Section through the mounted device. The vibration travels from the machine through the stud and the captive nut
into the case floor and the accelerometer board bolted and bonded to the boss above it.
:::

The nut sits in a hexagonal pocket in the underside of the floor and is bonded with epoxy. Directly above it
rises a boss that carries the accelerometer board. The chip's **Z axis** therefore points through the nut into
the machine, perpendicular to the mounting face. An **X arrow** is marked on the outside of the case. If you
turn the device so that X points along the shaft, X measures the axial vibration and Y and Z the two radial
directions.

::: gallery fig-enclosure cols=2 w=88
img/enclosure-exploded.png | Case and cover, with the window for the display
img/enclosure-underside.png | Underside: the hexagonal pocket for the captive nut
---
The printed enclosure, drawn from the STL files in `hardware/enclosure` (case V4, cover V5). The case measures
70.9 × 70.9 × 55 mm over its corner posts; the cover adds 5 mm.
:::

Plastic is not a perfect path. Above a few hundred hertz the case has resonances of its own, and they appear
in the spectrum. The **bump test** of Chapter 8 finds them, so that you can tell a resonance of the mounting
from a frequency of the machine.

::: tip Print for stiffness
Print the case in PETG or ABS with at least three perimeters and 30 to 40 % infill, and with solid infill
around the boss and the floor. PLA softens near warm machines.
:::

## Connections {#sec-pins}

{@tab-pins} lists every connection of the default build. All modules run from the Nano's 3.3 V output. The
complete schematic is in Appendix F.

::: table tab-pins widths=14,36,50
The pin map of the default build (TFT display, KS0012 accelerometer, microphone wired direct).

| Nano pin | Signal | Connects to |
|---|---|---|
| **3V3** | 3.3 V output | Display VCC, accelerometer "3.3V", encoder "+", microphone "+" through R1 100 Ω |
| **GND** | Ground | Ground of every module and the charger's OUT− |
| **VIN** | Supply input | Cathode of D1; its anode is the switched battery line |
| **A0** | Microphone signal | Microphone AO through R3 1 kΩ; C3 1 nF from A0 to ground |
| **A3** | Display backlight (PWM) | Display BL through R11 100 Ω |
| **A4**, **A5** | I²C data and clock | Accelerometer SDA and SCL (and the OLED, if used) |
| **A6** | Battery sense | Middle of the 100 kΩ / 100 kΩ divider, with C6 100 nF to ground |
| **D2**, **D3**, **D4** | Encoder A, B, button | Encoder CLK, DT, SW |
| **D8**, **D9**, **D10** | Display reset, data/command, chip select | Display RST, DC, CE |
| **D11**, **D13** | SPI data and clock | Display DIN and CLK |
| D5 | Buzzer (optional) | Passive piezo buzzer through 330 Ω |
| D6, D7 | Charge status (optional) | Charger status outputs through small Schottky diodes |
| A1, A2 | Microphone circuit (optional) | Free in the default build; used by the optional microphone circuit |
:::

::: caution 3.3 volts only
Nothing connected to the Nano may receive 5 V. The microphone module and the encoder are sold as 5 V modules;
both work at 3.3 V and must be powered from it. The accelerometer's "+5V" pin stays unconnected.
:::

## Board revisions {#sec-revisions}

Two revisions of the Nano 33 BLE Sense exist, and the firmware supports both. They differ in their onboard
sensors and, more importantly, in their voltage regulator.

::: table tab-revisions widths=24,38,38
The two board revisions.

| | Rev1 | Rev2 |
|---|---|---|
| Onboard accelerometer | LSM9DS1 | BMI270 with BMM150 |
| Environment sensors | HTS221, LPS22HB | HS3003, LPS22HB |
| Microphone | MP34DT05 | MP34DT06 |
| Regulator | MPM3610: needs at least 4.5 V at VIN | MP2322: works directly from the cell |
| Power path | A 5 V boost module replaces D1 | Schottky diode D1, as in {@fig-power-path} |
:::

The firmware identifies the revision at power-up from the sensors it finds and shows it under
[[System ▸ About]]. If you are about to build a device, the test sketch `01_I2C_Scanner` tells you which board
you have before you wire the power path.
