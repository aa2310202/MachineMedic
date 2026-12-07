# Menus and settings {#ch-menus}

::: lead
Everything that can be configured is in the main menu: fifteen entries, with at most three levels below them. This chapter
goes through the menus in order and explains the settings you are likely to change. Appendix B lists every
setting with its range and default.
:::

## The menu tree {#sec-tree}

A long press on any live screen opens the main menu ({@fig-menu-tree}). The first three entries are things you
*do*: record, jump to a screen, run the automatic diagnosis. The next three describe *what is measured*: the
machine, the sensors, the analysis. Then come the tools and service functions, and last the settings of the
device itself.

::: fig fig-menu-tree fig/menu-tree.svg
The main menu and what each entry contains.
:::

In the tables of this chapter, the name in code type is the **key** of a setting, the name by which the
console, the command line tool and the dashboard know it. *Adv.* marks settings behind the menu's Advanced
row.

## Record {#sec-menu-record}

The Record page is the first entry of the main menu, and a click on the Dashboard opens it directly. It
combines the start button with the switches of the four sensors ({@fig-record}).

::: screens fig-record cols=3
menu_record | Idle
menu_record_rec | Recording
tft_06_record | On the colour display
---
The Record page. The value of a sensor row tells you what will happen to that sensor.
:::

::: table tab-record widths=28,72
The rows of the Record page.

| Row | What it does |
|---|---|
| **Start recording** / **Stop recording** | Starts or stops the sequence of captures. If no sensor can be recorded, the device says so and does not start. Stopping a recording also stops Automatic Diagnostic. |
| **Accelerometer**, **Onboard IMU**, **External mic**, **Onboard mic** | One row per sensor. A click switches the sensor on or off; this is the same setting as *Enabled* in the sensor's own menu. |
| **Measure once** | One measurement and stop. It takes as many captures as [[Analysis ▸ Averages]] says and averages their spectra. Works while idle and during a recording, which resumes afterwards. |
| **Capture gap** (`mon.gap`) | A pause between captures, 0 to 3,600 s. Zero means back to back. A gap saves battery in long recordings. |
| **Auto record** (`mon.auto`) | Start recording at every power-up, for unattended use. Off by default. |
:::

::: table tab-record-states widths=18,82
What the value of a sensor row means.

| Value | Meaning |
|---|---|
| **On** | Switched on and found. It will be recorded when you start. |
| **REC** | Being recorded now. |
| **Off** | Switched off by you. |
| **Missing** | Switched on but not found at power-up. Check the wiring. |
| **No mic** | The microphone module is not detected. |
| **Wait** | The module was connected a moment ago; the device waits about a second for its signal to settle. |
:::

## Live views {#sec-menu-views}

A list of the eighteen live screens. A click jumps to the screen, including screens you have hidden from the
ring and the Diagnosis screen while Automatic Diagnostic is off.

## Automatic Diagnostic {#sec-menu-autodiag}

This menu holds everything that belongs to the automatic fault diagnosis. Manual analysis needs none of it.
Chapter 10 explains the diagnosis itself; here are the entries.

::: screens fig-autodiag-menu cols=3
menu_autodiag | Off
menu_autodiag_running | Running
menu_autodiag_alarms | The Alarms submenu
---
The Automatic Diagnostic menu.
:::

::: table tab-autodiag-menu widths=28,72
The rows of the Automatic Diagnostic menu.

| Row | What it does |
|---|---|
| **Status** | *Running* or *Off*. |
| **Setup** (`diag.setup`) | *Auto*: assume nothing about the machine. *Machine details*: use the active profile as entered. |
| **Machine details** | Opens the Machine menu of the active profile. |
| **Start** / **Stop** | Starts or stops the diagnosis. From idle, Start begins a recording as well. |
| **Results** | The list of findings; the row shows how many there are. |
| **Learn baseline**, **Clear baseline** | Record or delete the healthy fingerprint of this profile (Chapter 8). |
| **Alarms** | A submenu: enable alarms, the alarm LED, latching, the buzzer, the thresholds, and *Acknowledge*. |
| **Start at boot** (`diag.auto`) | Start Automatic Diagnostic, and the recording, at every power-up. Off by default. |
| **Min confid.** (`diag.minconf`) | Findings below this confidence are not reported. 40 % by default. |
:::

## Machine {#sec-menu-machine}

The Machine menu describes the machine you are measuring. Its title shows the active profile, for example
((P1 Cooling pump 2)). The device keeps **four profiles**. Everything in this menu, the bearing, the
thresholds, the baseline and the result of the bump test belong to the profile, so switching the profile
switches all of them together. Use one profile per machine, or per measuring point that you visit often.

::: table tab-machine class=small widths=24,50,26
The settings of the Machine menu.

| Setting | What it does | Range and default |
|---|---|---|
| **Profile** | Selects one of the four profiles | 1 to 4 |
| **Name** (`m.name`) | Shown on the Dashboard and stored with log records | Up to 15 characters |
| **Type** (`m.type`) | Used by Automatic Diagnostic to weigh type-specific faults | Generic, Motor, Pump, Fan, Compressor, Gearbox, Spindle; Motor |
| **Meas. point** (`m.point`) | Where the sensor sits; stored with every log record | Motor NDE, Motor DE, Driven DE, Driven NDE, Gearbox, Other |
| **ISO class** (`m.iso`) | Selects the zone limits ({@fig-iso-zones}) | Eight classes; ISO I |
| **Speed mode** (`m.speed`) | *Auto*: find the running speed near the nominal value. *Manual*: take the value as exact | Auto |
| **Shaft speed** (`m.rpm`) | The nominal speed: a hint in Auto, exact in Manual | 30 to 60,000 RPM; 1,480 |
| **RPM tolerance** (`m.rpmtol`, Adv.) | The width of the automatic search window | 1 to 50 %; 20 |
| **Line freq** (`m.line`) | The mains frequency, for electrical lines | 50 or 60 Hz; 50 |
| **Motor poles** (`m.poles`) | For the rotor-bar rule of Automatic Diagnostic | Unknown, 2 to 12 |
| **Gear teeth** (`m.teeth`) | Teeth of the gear on this shaft, for gear mesh | 0 to 500; 0 = none |
| **Blades/vanes** (`m.blades`) | Fan blades or pump vanes, for blade pass | 0 to 64; 0 = none |
| **Axial axis** (`m.axial`) | Which sensor axis lies along the shaft | X, Y, Z, Unknown; X |
| **Bearing** | Submenu: the bearing and its defect frequencies | |
| **Thresholds** | Submenu: the alarm limits of this profile | |
:::

Manual analysis uses only part of this menu: the ISO class for the zone, the speed mode and shaft speed for
orders, peaks and bands, the line frequency, the axial axis, and the bearing for the markers on the Envelope
screen. Type, poles, teeth, blades and thresholds matter to Automatic Diagnostic only.

### Bearing

Select **None**, one of 18 library bearings, or **Custom**. With Custom, four more rows appear for the number
of rolling elements, their diameter, the pitch diameter and the contact angle. **Defect orders** shows the
resulting four defect frequencies as orders and in hertz ({@fig-envelope}). The number of a bearing is usually
stamped on its outer ring and listed in the machine's documentation.

### Thresholds

The limits at which Automatic Diagnostic raises warnings and alarms. They are checked only while it runs.

::: table tab-thresholds class=small widths=26,50,24
The thresholds of a profile.

| Setting | What it does | Default |
|---|---|---|
| **Alarm mode** (`m.alarm`) | *ISO zones*: warning in zone C, alarm in zone D. *Custom*: use the two velocity levels below | ISO zones |
| **Vel warning**, **Vel alarm** (`m.velw`, `m.vela`) | Velocity limits in Custom mode | 2.8 and 7.1 mm/s |
| **Acc warning**, **Acc alarm** (`m.accw`, `m.acca`) | Limits for the acceleration RMS | 1.0 and 3.0 g |
| **Kurtosis warn**, **Crest warn** (`m.kurtw`, `m.crestw`, Adv.) | Levels at which impacting is flagged | 4.0 and 6.0 |
| **Sound warn** (`m.dbw`) | A-weighted sound level | 85 dB(A) |
| **Temp warn** (`m.tempw`) | Temperature of the onboard sensor | 55 °C |
| **Anomaly warn** (`m.anomw`, Adv.) | Deviation from the learned baseline | 3.0 |
:::

## Sensors {#sec-menu-sensors}

One submenu per sensor. Each has an **Enabled** switch, the capture settings, a **Live values** page that
shows what the sensor delivers at this moment, and, except for the environment sensors, a **Self-test**.

::: screens fig-sensors-menu cols=3
menu_sensors_adxl | Sensors ▸ ADXL345
menu_sensors_adxl_end | The end of the list, with Advanced
menu_sensors_xmic_adv | External mic: advanced
---
A sensor menu and its Advanced list.
:::

::: table tab-sensors class=small widths=22,24,54
The capture settings of the four sensors.

| Sensor | Setting | Notes |
|---|---|---|
| **ADXL345** | **Range** (`adxl.range`): 2, 4, 8, 16 g | 16 g by default, so that impacts do not clip. |
| | **Sample rate** (`adxl.odr`): 100 to 3,200 Hz | 800 Hz on the standard module. The bandwidth is 0.45 times the rate. |
| | **Samples** (`adxl.n`): 1,024, 2,048, 4,096 | More samples give a finer resolution and a longer capture. |
| **Onboard IMU** | **Sample rate** (`imu.odr`): about 100 to 800 Hz (Rev1: 119 to 952 Hz) | Nominal; the true rate is measured. |
| | **Range** (`imu.range`): 2 to 16 g | 4 g by default. |
| | **Samples** (`imu.n`, Adv.): 256 to 1,024 | |
| **External mic** | **Input** (`xmic.input`): Direct, Circuit | *Direct*: the module's output straight on A0. *Circuit*: through the optional microphone circuit. |
| | **Sample rate** (`xmic.rate`): 8 to 40 kHz | 32 kHz by default. |
| | **Gain** (`xmic.gain`): x1, x2, x4 | Circuit only. With Direct the range adjusts itself. |
| | **Mic detect** (`xmic.detect`, Adv.) | Skip the microphone when the module is not detected. |
| **Onboard mic** | **Gain** (`pdm.gain`): 0 to 80 | 0.5 dB per step; 20 by default. Changing it invalidates the sound calibration. |
| | **Sample rate** (`pdm.rate`, Adv.): 16 or 41.667 kHz | The higher rate extends the band to about 20 kHz. |
:::

::: tip Check a sensor with Live values
[[Sensors ▸ ADXL345 ▸ Live values]] shows the three axes in g. With the device lying still, the axis that
points up reads 1 g and the others 0. This is the quickest test that the sensor is alive and calibrated.
:::

## Analysis {#sec-menu-analysis}

The Analysis menu controls how the spectra and the values derived from them are computed. Chapter 3 explains
each term.

::: table tab-analysis class=small widths=28,50,22
The settings of the Analysis menu.

| Setting | What it does | Default |
|---|---|---|
| **Window** (`fft.win`) | Hann, Hamming, Blackman, Flat-top or Rect ({@fig-windows}) | Hann |
| **Averages** (`fft.avg`) | Spectra combined into each result, 1 to 16. *Measure once* takes this many captures | 1 |
| **Avg mode** (`fft.avgmode`, Adv.) | Linear, Peak hold or Exponential | Linear |
| **Vel band lo**, **Vel band hi** (`vib.lo`, `vib.hi`) | The band of the overall velocity | 10 and 1,000 Hz |
| **HF band from** (`vib.hf`, Adv.) | Where the high-frequency acceleration band starts | 200 Hz |
| **Env band lo / hi** (`enva.lo`, `enva.hi`, Adv.) | The band of the accelerometer envelope | 150 and 380 Hz |
| **Mic env lo / hi** (`envm.lo`, `envm.hi`, Adv.) | The band of the microphone envelope | 2 and 8 kHz |
| **Audio FFT** (`audio.fft`, Adv.) | Segment length of the sound spectrum | 4,096 |
| **Six bands** | Submenu: the lower edge of each of the six bands, in orders | 0.2, 0.8, 1.2, 2.2, 3.8, 10.2 |
:::

::: screens fig-bands-menu cols=1 cw=62
menu_analysis_bands |
---
[[Analysis ▸ Six bands]]. The last row, *Show bands*, jumps to the Bands screen.
:::

## Tools {#sec-menu-tools}

::: table tab-tools widths=26,74
The entries of the Tools menu.

| Entry | What it does |
|---|---|
| **Bump test**, **Bump results** | Finds the natural frequencies of the structure and shows them again (Chapter 8). |
| **Learn baseline**, **Clear baseline**, **Baseline info** | Records, deletes and describes the healthy fingerprint of the profile (Chapter 8). |
| **Self-test**, **Test results** | Checks every part of the device and shows the last result (Chapter 12). |
| **Level** | Jumps to the Level screen. |
| **Raw stream** | Sends raw samples of one sensor to a connected application (Chapter 17). |
| **Hold** | Freezes or releases the results on screen, like a double-click during a recording. |
:::

## Calibration and Data log {#sec-menu-cal}

**Calibration** contains seven wizards, a page that shows the stored constants, a reset, and, behind
*Advanced*, the constants themselves for editing by hand. Chapter 11 is devoted to it.

**Data log** controls the trend log: whether it is written, how often, whether an alarm adds a record, and the
actions *Log now*, *View log*, *Log status* and *Clear log*. Chapter 12 describes the log.

## Display {#sec-menu-display}

::: table tab-display class=small widths=28,50,22
The settings of the Display menu.

| Setting | What it does | Default |
|---|---|---|
| **Driver** (`disp.driver`) | The display type and variant: SH1106 or SSD1306 for an OLED, TFT 1.44 A to D for the TFT. Needs a restart | SH1106 |
| **Contrast** (`disp.contrast`) | Brightness: the contrast of the OLED or the backlight of the TFT | 200 of 255 |
| **Rotate 180**, **Invert** (`disp.flip`, `disp.invert`) | Turn the picture upside down; dark on light | Off |
| **Dim after** (`disp.dim`) | Dim the display after this idle time; 0 = never | 30 s |
| **Off after** (`disp.off`) | Switch the display off after this idle time; 0 = never | 180 s |
| **Refresh** (`disp.refresh`, Adv.) | How often the live screens are redrawn | 150 ms |
| **Splash screen** (`disp.splash`) | Show the logo at power-up | On |
| **Home screen** (`disp.home`) | The first live screen after power-up | Dashboard |
| **Live views** | Submenu: one switch for each screen after the Dashboard (`view.*`) | All on |
:::

With no OLED connected, the firmware uses the TFT even when the driver setting names an OLED, as variant A
unless you select another.

## Units, Input, Connectivity, Power, System {#sec-menu-rest}

**Units** sets the units of the device's own screens: velocity in mm/s or in/s, acceleration in g or m/s²,
frequency in Hz, CPM (cycles per minute) or orders, temperature in °C or °F. Editors follow: with in/s
selected, a velocity threshold is shown and entered in in/s.

::: screens fig-units cols=3
var_dashboard_imperial | Velocity in in/s, acceleration in m/s²
var_spectrum_cpm | Frequency in CPM
var_environment_f | Temperature in °F
---
The same screens in other units.
:::

**Input** adapts the knob: *Reverse* swaps the direction, *Acceleration* gives larger steps for fast turning,
*Long press* sets the hold time, and *Encoder test* shows the raw turns and clicks.

**Connectivity** switches Bluetooth on or off, sets the Bluetooth name (empty means `MachineMedic-XXXX`, with
four characters from the chip's serial number) and the rate at which live values are sent, and shows the
state of both links.

**Power** sets the time after which the idle device goes to deep sleep (*Auto sleep*, 10 minutes by default),
switches the two LEDs, sets the battery cut-off voltage, and offers *Battery info* and *Sleep now*.

**System** holds the service actions.

::: table tab-system widths=24,76
The actions of the System menu.

| Action | Effect |
|---|---|
| **About**, **Storage** | Firmware version, board revision, sensors found, uptime, the reason for the last restart; the state of the flash storage. |
| **Save now** | Write the settings to flash immediately. |
| **Defaults** | All settings and profiles back to their defaults. **The calibration is kept.** |
| **Factory reset** | Erase everything: settings, calibration, baselines and the trend log. The device restarts. |
| **Reboot** | Save and restart. |
| **Bootloader** | Restart into the USB bootloader for a firmware update (Chapter 12). |
:::
