# Logging, power and maintenance {#ch-care}

::: lead
This chapter covers what keeps the instrument useful over months: the trend log in its memory, the battery
and its behaviour as it runs down, the self-test, the meaning of the status LED, and firmware updates.
:::

## The trend log {#sec-log}

While the device records, it writes a **record** to its flash memory at regular intervals. A record is a
compact summary of the latest analysis, 32 bytes long.

::: table tab-log-record widths=30,70
What a trend record contains.

| Field | Notes |
|---|---|
| Time | Real time if the clock has been set, otherwise the time since power-up |
| Profile and measuring point | Which machine and where |
| Overall velocity | mm/s RMS |
| Acceleration RMS and peak, crest factor, kurtosis | Of the main axis |
| Running speed | RPM |
| Amplitudes at 1X and 2X | mm/s RMS |
| Sound level | dB(A), from the external microphone if present |
| Temperature | Of the onboard sensor |
| Health, anomaly, top fault and its confidence | Only while Automatic Diagnostic runs; otherwise empty |
:::

The log holds **1,536 records**. When it is full, the oldest 128 are overwritten. At the default interval of
ten minutes this is more than ten days of continuous recording.

::: table tab-log-menu widths=28,72
The Data log menu.

| Entry | What it does |
|---|---|
| **Trend log** (`log.en`) | Write records while recording. On by default. |
| **Log interval** (`log.int`) | Time between records, 1 to 1,440 minutes. Ten by default. |
| **Log on alarm** (`log.alarm`) | Also write a record whenever an alarm is raised. |
| **Log now** | Write a record with the latest results at once. |
| **View log** | The records, newest first. |
| **Log status** | How many records there are, the capacity and the state of the storage. |
| **Clear log** | Erase all records, after a confirmation. |
:::

::: screens fig-logview cols=1 cw=62
info_logview |
---
[[Data log ▸ View log]]. Each record shows date, time and profile, then velocity with the health score and
the top fault, or with the speed for a record written in manual analysis.
:::

**The clock.** The device has no battery-backed clock. The dashboard sets the time each time it connects, and
so does the console command `time`. Records written before the clock was set carry the time since power-up
and are shown as, for example, ((boot+2h15m)).

**Getting the log out.** The dashboard's Trends page downloads the log, plots it and exports it as a CSV
file. The command line tool does the same with `mm_cli.py log -o trend.csv` (Chapter 17).

## Battery and sleep {#sec-battery}

The cell is charged through the USB-C socket of the charger module, from any 5 V adapter that can deliver
1 A. It charges with the power switch in either position. The micro-USB socket of the Nano powers the device
from a computer but does not charge the cell.

As the cell discharges, the device passes through the stages of {@fig-battery}.

::: fig fig-battery fig/battery-thresholds.svg
What happens as the cell voltage falls.
:::

::: table tab-power widths=28,72
The settings and actions of the Power menu.

| Entry | What it does |
|---|---|
| **Auto sleep** (`pwr.sleep`) | Deep sleep after this time without input while idle; 0 = never. Ten minutes by default. |
| **Power LED** (`pwr.led`) | The green power LED of the Nano. Off saves a little current. |
| **Status LED** (`led.status`) | The coloured status LED. |
| **Cut-off** (`pwr.cutoff`, Adv.) | The voltage at which the device saves its settings and sleeps, 3.0 to 3.7 V. 3.40 V by default. |
| **Charge pins** (`pwr.chgdet`, Adv.) | Switch on if the charger's status outputs are wired to D6 and D7, to show the charging state. |
| **Battery info** | Voltage, charge, source, charging state, cut-off and divider. |
| **Sleep now** | Deep sleep at once. |
:::

**Deep sleep** switches off the sensors, the display and the LEDs, and stops the processor. The device then
draws almost nothing. A **press of the knob** wakes it, and it starts as after power-up. Before the device
sleeps by itself, the screen shows ((Sleeping - turn knob)) for two seconds; touching the knob cancels.

Auto sleep applies only to an idle device with no link connected. **A recording is never interrupted by auto
sleep.**

::: tip Longer on one charge
The display is the largest consumer after the processor. Let it dim and switch off, lower
[[Display ▸ Contrast]], add a *Capture gap* to long recordings, and switch off the power LED. For storage,
slide the switch to OFF and top the cell up every few months.
:::

::: screens fig-battery-info cols=2
info_battery | Battery info
var_system_usb | The System screen on USB power, without a battery
---
The battery pages.
:::

## The status LED {#sec-led}

The coloured LED on the Nano shows the state of the device from a distance.

::: table tab-led widths=30,70
The colours of the status LED.

| LED | Meaning |
|---|---|
| Green, slow pulse | Running, nothing to report. In manual analysis this is the only steady state: the LED does not judge the machine. |
| Short blue flash | A capture has just started. |
| Cyan, slow blink | A calibration wizard is running. |
| Yellow, slow pulse | WATCH: an indicator is above its limit (Automatic Diagnostic only). |
| Yellow, slow blink | WARNING (Automatic Diagnostic only). |
| Red, fast blink | ALARM (Automatic Diagnostic only). |
:::

The LED shows no alarm colours when [[Automatic Diagnostic ▸ Alarms ▸ Alarm LED]] is off, and nothing at all
when [[Power ▸ Status LED]] is off.

## The self-test {#sec-selftest}

[[Tools ▸ Self-test]] checks the device part by part and takes about 20 seconds. Run it after assembling a
device, after a firmware update, and whenever a sensor seems to misbehave.

::: screens fig-selftest cols=3
wiz_selftest | The test in progress
wiz_selftest_done | The summary
info_selftest | Test results, in detail
---
The self-test. The summary counts passes, failures, warnings and skipped items.
:::

::: table tab-selftest widths=22,78
What the self-test checks, in this order.

| Item | Check |
|---|---|
| **Display** | An OLED must answer on its bus. The TFT cannot answer, so its row names the variant; the picture itself is the test. |
| **ADXL345** | The chip's built-in self-test on all three axes. The device must be still. |
| **IMU** | The onboard accelerometer answers and reads about 1 g at rest. |
| **Environment** | The temperature, humidity and pressure sensors answer. |
| **PDM mic** | The onboard microphone delivers samples at a plausible level. |
| **External mic** | The level at the microphone input is in the range of a connected module. |
| **Battery** | The battery voltage is plausible. |
| **Encoder** | You are asked to turn the knob and then press it, within 15 seconds. A long press does not cancel this step. |
| **BLE** | The Bluetooth radio is advertising. |
| **Flash** | The storage can be read and written. |
:::

Each item ends in PASS, FAIL, WARN or skip. A warning means that the item works but is not as it should be,
for example a microphone module that is not connected, or a device that runs from USB without a battery. Appendix E explains each failure and what to do about it. The last
result stays available under [[Tools ▸ Test results]].

## Updating the firmware {#sec-update}

The firmware is an Arduino sketch in the folder `firmware/MachineMedic`. It is built with the Arduino IDE or
with `arduino-cli`, using the board package `arduino:mbed_nano` 4.5.0 and three libraries: ArduinoBLE, U8g2
and Arduino_BMI270_BMM150.

::: steps
1. **Write down your calibration** ([[Calibration ▸ View values]]). The update to 1.4.0 keeps the settings of
   earlier versions, but a note costs nothing.
2. Connect the **micro-USB socket of the Nano** to the computer with a data cable.
3. Put the Nano into its bootloader: [[System ▸ Bootloader]] on the device, the console command `dfu`, or a
   double tap on the Nano's reset button. The orange LED then pulses slowly.
4. Upload the sketch from the IDE, or with
   `arduino-cli upload --fqbn arduino:mbed_nano:nano33ble -p COM5 firmware/MachineMedic`. The port number can
   change while the bootloader is active.
5. After the restart, check the version under [[System ▸ About]] and run the self-test.
:::

::: screens fig-about cols=1 cw=62
info_about |
---
[[System ▸ About]]: firmware version, build date, board revision and the sensors found.
:::

::: note What an update does to your settings
Settings are stored with a version number. When a new firmware changes the layout of the settings, it
converts the stored record: calibration, profiles and all other settings are kept, and new settings get their
defaults. The update from earlier versions to 1.4.0 switches *Start at boot* off once (and *Auto record* too when
the update comes from version 1.0.0), so that the device starts idle and in manual analysis.
:::
