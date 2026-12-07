# Building the device {#app-building}

::: lead
MachineMedic is an open design: every part is a common module, and every file needed to build one is in the
repository. This appendix gives the parts list, the wiring and the order of work. The folder `hardware/` and
the guide `docs/bring-up.md` hold the full detail.
:::

## Parts {#sec-build-parts}

::: table tab-bom class=small widths=8,30,34,28
The parts of the default build. The complete list with every optional part is `hardware/BOM.csv`.

| Ref | Part | Value or type | Notes |
|---|---|---|---|
| U1 | Arduino Nano 33 BLE Sense | Rev2 (Rev1 also works) | A Rev1 board needs U6 in place of D1 |
| U2 | Accelerometer module | Keyestudio KS0012 (ADXL345), 5 pins | I²C address 0x53; the "+5V" pin stays empty |
| U3 | Display | 1.44-inch TFT, ST7735S, 8 pins | Or a 1.3-inch I²C OLED |
| U4 | Rotary encoder | KY-040 | "+" to 3.3 V only |
| U5 | Charger | TP4056 USB-C module with protection | Take the supply from OUT+ and OUT−, never from B− |
| U6 | 5 V boost converter | Fixed 5 V or adjustable set to 5.0 V | Rev1 boards only |
| MK1 | Microphone module | KY-037 type | Powered from 3.3 V; DO not connected |
| BT1 | Lithium-ion cell | 3.7 V, 1,200 mAh, with JST plug | Check the polarity of the plug with a meter |
| S1 | Slide switch | SPDT | In the positive line |
| D1 | Schottky diode | 1N5817 or SS14 | Mandatory; the stripe towards VIN |
| R8, R9 | Resistors | 100 kΩ, 1 % | Battery divider |
| C6 | Capacitor | 100 nF ceramic | Battery sense filter |
| R11 | Resistor | 100 Ω | Display backlight |
| R1, C1 | Resistor, capacitor | 100 Ω; 10 µF electrolytic or tantalum | Microphone supply filter (recommended) |
| R3, C3 | Resistor, capacitor | 1 kΩ; 1 nF C0G | Microphone anti-alias filter (recommended) |
| HW1 | Hex nut | M5, or to suit the machine's stud | Bonded into the case floor |
| HW5 | Enclosure | Printed in PETG or ABS | STL files in `hardware/enclosure` |
:::

::: caution Capacitors in the microphone path
The capacitors beside the microphone are chosen by type, not only by value. Common ceramic capacitors of the
X5R and X7R kind are slightly piezoelectric: on a vibrating machine they turn vibration into millivolts of
false sound. Use an electrolytic or tantalum part for the 10 µF and a C0G ceramic for the 1 nF.
:::

## Wiring {#sec-build-wiring}

{@fig-schematic} shows every connection of the default build. Each module is drawn with the labels that are
printed beside its pins; wire by those labels, not by the position of the pins, because pin orders differ
between vendors. {@tab-pins} in Chapter 2 gives the same connections as a table. The file
`firmware/MachineMedic/src/config/BoardConfig.h` is the single source of truth for the pins; if a drawing
ever disagrees with it, the file is right.

::: fig fig-schematic fig/schematic.svg
The schematic of the default build: the power path with the battery sense divider, the microphone input, the
accelerometer on the I²C bus, the display and the knob.
:::

The repository also holds a colour drawing of the same wiring as it looks on a breadboard,
`hardware/wiring-diagram.svg`, and the full schematic with every optional part, `hardware/schematic.svg`. The
Device page of the desktop application shows the breadboard drawing.

## The microphone, two ways {#sec-build-mic}

The microphone module can be connected in two ways, selected with [[Sensors ▸ External mic ▸ Input]].

::: table tab-mic-ways widths=18,41,41
The two microphone hookups.

| | Direct (default) | Circuit (optional) |
|---|---|---|
| **Wiring** | AO to A0 through 1 kΩ, with 1 nF from A0 to ground; "+" through 100 Ω, with 10 µF across the module | AO through a film capacitor to a mid-rail-biased differential input on A0 and A1; a sense line on A2 |
| **Parts** | Four | About twelve |
| **Resolution** | 0.3 to 0.9 mV per count, depending on the level of AO | 0.07 mV per count at gain ×4 |
| **Good for** | Most machines | Quiet machines, where early bearing noise is faint |
:::

Whichever you choose, set the module's trimmer so that its output rests at 1 to 1.5 V and its second LED is
fully off, and calibrate the microphone afterwards.

## Order of work {#sec-build-order}

::: steps
1. **Identify the board.** Upload the test sketch `01_I2C_Scanner`. It reports the board revision, which
   decides between the diode D1 (Rev2) and the boost converter (Rev1).
2. **Build on a breadboard first.** Nothing is soldered except headers.
3. **Check without power.** With a meter: no short between 3.3 V and ground, the diode the right way round,
   every module's supply pins on the right rail.
4. **First power without the Nano.** Cell voltage on the switched line with the switch on, half of it at the
   divider, and nothing on the 3.3 V rail.
5. **Add the Nano, then one module at a time,** each with its test sketch ({@tab-bringup}).
6. **Upload the firmware** and run the self-test.
7. **Fit the case hardware.** Bond the nut into its pocket. Bolt and bond the accelerometer module flat on
   the boss, with no foam tape and no hot glue. Mark the X arrow on the outside of the case.
8. **Move the electronics into the case** with flexible stranded wire, the sensor cable strain-relieved.
   Plug in the cell last.
9. **Calibrate**: battery, accelerometer and, if you have a calibrator, the microphones (Chapter 11).
:::

::: table tab-bringup class=small widths=8,26,22,44
The test sketches in `firmware/hardware-tests`, in the order of use.

| Step | Sketch | Module | Passes when |
|---|---|---|---|
| 1 | `01_I2C_Scanner` | Accelerometer | The ADXL345 answers at 0x53 and the board revision is reported |
| 2 | `02b_TFT_Test`, `02c_TFT_Hello` | Display | A white frame on all four edges and red, green and blue bars; note the variant that is right |
| 3 | `03_Encoder_Test` | Knob | Each detent counts exactly one, each press gives one click |
| 4 | `04_ADXL345_Test` | Accelerometer | Self-test passes on all axes; 800 Hz without overruns; Z reads +1 g lying flat |
| 5 | `05_ExternalMic_Test` | Microphone module | The module is detected; a whistle shows its pitch; a quiet room reads a few counts |
| 6 | `06_PDM_Mic_Test` | Onboard microphone | 16,000 Hz measured; the level follows your voice |
| 7 | `07_Onboard_IMU_Test` | Onboard accelerometer | The chip is found; 1.00 g at rest |
| 8 | `08_Battery_Test` | Power section | The voltage matches a meter within about 2 % |
| 9 | `09_BLE_Test` | Bluetooth | A phone finds the device and gets an answer |
:::

## The enclosure {#sec-build-case}

The folder `hardware/enclosure` holds the STL files of the case and the cover and their SolidWorks sources
({@fig-enclosure}). Print the case with its floor on the bed and the open side up; it needs no supports.

::: table tab-print widths=28,72
Print settings.

| Setting | Recommendation |
|---|---|
| Material | PETG, or ABS or ASA. PLA softens near warm machines |
| Layer height | 0.2 mm |
| Perimeters | Three or more; more around the central boss |
| Infill | 30 to 40 %, with solid infill around the boss and in the floor |
| After printing | Clean the hexagonal pocket so that the nut seats flat |
:::

Inside the case, keep the antenna end of the Nano, the end opposite its USB socket, away from the cell and
from metal, pad the cell, and leave the Nano's microphone port open.

## Safety during the build {#sec-build-safety}

::: warning Lithium-ion cells
* The charger module has **no protection against a reversed cell**. Measure the polarity of the cell's plug
  before you connect it; vendors swap red and black.
* Solder the cell's leads last, with the switch off, and never let the iron bridge the battery pads.
* Do not short, puncture, bend or overheat the cell, and do not leave it charging unattended the first time.
:::
