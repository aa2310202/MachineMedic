# Getting started {#ch-start}

::: lead
This chapter takes you from a charged device to a first measurement on a real machine in a few minutes. It
uses the defaults wherever it can. The chapters that follow explain each step in depth.
:::

## Switch on {#sec-power-on}

::: steps
1. **Charge the cell** if you can. Connect a 5 V adapter to the USB-C socket of the charger module. The
   charger's own LED shows when the cell is full. The micro-USB socket of the Nano is for data and firmware
   only; it does not charge the cell.
2. **Slide the switch to ON.** The logo appears while the device finds its sensors. The line under the logo
   names the step it is on: ((Accelerometer...)), ((Onboard IMU...)), ((Sensors...)), ((Bluetooth...)). This
   takes one to three seconds.
3. **The Dashboard appears, and the device is idle.** The bottom line says ((IDLE)) and the line above it
   ((Click to record)). The device records nothing until you tell it to.
:::

::: screens fig-boot cols=2
boot_splash | The splash screen during start-up
empty_dashboard | The Dashboard before the first measurement
---
What you see in the first seconds after switching on.
:::

If the accelerometer is switched on in the settings but does not answer, its tag **ACC** on the Dashboard is
struck through and the Record page lists it as ((Missing)). The device then works with the onboard
accelerometer. Appendix E helps you find the
cause.

## If the display shows nothing or nonsense {#sec-rescue}

The firmware supports two displays, each in several variants that look alike from the outside. It uses an OLED
if one answers at power-up, and the TFT otherwise. A TFT of the wrong variant shows a strip of noise along one
edge, swapped red and blue, or a white background. An OLED with the wrong controller shows a picture shifted
by two pixels.

You can step through the variants without being able to read the screen:

::: steps
1. Switch the device off.
2. **Hold the knob pressed** and switch the device on.
3. Keep holding for about one second. The device selects the next variant, stores it, and names it on the
   splash screen, for example ((Display: TFT 1.44 B)). Release the knob.
4. If the picture is still wrong, repeat. The TFT has four variants, A to D; the OLED has two, SH1106 and
   SSD1306.
:::

Once you can read the screen, the same choice is under [[Display ▸ Driver]].

## The first measurement {#sec-first}

For a meaningful first reading the device needs to know two things about the machine: how fast it turns, and
how large it is.

::: steps
1. **Mount the device.** With the machine stopped and locked out, screw the device onto a stud on the bearing
   housing until it is firm. Turn it so that the X arrow on the case points along the shaft if the stud
   allows. Chapter 8 explains mounting in detail.
2. **Enter the machine.** Press and hold the knob until the main menu opens (0.6 s). Turn to **Machine** and
   click. Set **Shaft speed** to the speed on the nameplate and **ISO class** to the class that fits the
   machine: *ISO I* for small machines up to 15 kW, *ISO II* for 15 to 75 kW. Each long press takes you back
   one level; leave the menu.
3. **Start the machine** and let it reach its normal speed and load.
4. **Open the Record page.** On the Dashboard, click the knob. Four rows show the four sensors; **On** means
   the sensor will be recorded.
5. **Start recording.** The first row, **Start recording**, is already selected. Click. The page closes, and
   a message lists the sensors, for example ((Recording: ACC IMU MIC PDM)).
6. **Read the Dashboard.** The first results appear after one capture, about three seconds. The large number
   is the overall vibration velocity; the letter beside it is the ISO zone.
:::

::: screens fig-first cols=3
menu_machine | The Machine menu
menu_record_ready | The Record page: sensors and Start
live_00c_dashboard_manual | The first results
---
The three screens of a first measurement.
:::

The bottom line of the Dashboard now reads ((REC)), followed by one small tag per sensor: **ACC**, **IMU**,
**MIC** and **PDM**. A filled tag means that the sensor is being recorded.

## What to look at next {#sec-next}

Turn the knob. Each click moves to the next live screen. Four of them, in this order, answer most questions:

::: table tab-first-screens widths=18,82
The first screens to visit after the Dashboard.

| Screen | What you learn |
|---|---|
| **Spectrum** | Where in the frequency range the vibration sits. Click once for a cursor that jumps from peak to peak. |
| **Peaks** | The strongest lines with frequency, order and amplitude. Whole-number orders belong to the shaft. |
| **Bands** | The velocity in six bands of the running speed. The largest band names the family of faults. |
| **ISO 10816** | A gauge with the zones of your machine class and the needle at the measured velocity. |
:::

To stop recording, turn back to the Dashboard, click, and choose **Stop recording**. To freeze the picture
while you read it, double-click on any live screen during a recording; a pause symbol appears in the top line.
Double-click again to release it.

::: tip One shot instead of a recording
While the device is idle, a double-click on any live screen takes a single measurement and stops. This is the
quickest way to take one reading at each of several measuring points.
:::

## A verdict, if you want one {#sec-first-autodiag}

Everything so far was manual analysis: numbers, and your judgement. To let the device name faults, open the
main menu, choose **Automatic Diagnostic** and then **Start**. If you know nothing about the machine, leave
**Setup** on *Auto*. The Diagnosis screen joins the live screens, and the Dashboard shows a health score and
the most likely fault. Chapter 10 explains what the device does and how to read the result.

## Connect the dashboard {#sec-first-dashboard}

The device is complete without a computer, but larger plots make analysis easier. Connect the Nano's micro-USB
socket to a Windows PC with a data cable, start MachineMedic Desktop and click **USB**. Chapter 13 covers the
application; if you have no device yet, its **Demo** button runs a simulated one.
