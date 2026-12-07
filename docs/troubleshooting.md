# MachineMedic troubleshooting

Start with the **self-test** (Menu ▸ Tools ▸ Self-test): it checks the display,
every sensor, the knob, Bluetooth and flash in about 20 seconds and names the
part that is wrong. Its results are explained [at the end of this page](#self-test-results).

Hardware problems during the build are covered step by step in
[bring-up.md](bring-up.md) (each step has its own "Problem / Likely cause" table)
and the wiring rationale and measurements are in
[../hardware/README.md](../hardware/README.md). The stand-alone test sketches
in `firmware/hardware-tests/` (I2C scanner, TFT, OLED, encoder, ADXL345, external
mic, PDM mic, IMU, battery, BLE) isolate a module without the main firmware.

Contents: [Display](#1-display) · [Knob](#2-the-knob-encoder) ·
[ADXL345](#3-accelerometer-adxl345) · [Recording and sensors](#4-recording-and-sensors) ·
[Measurement quality](#5-measurement-quality-overrun-clipping)
· [Microphones](#6-microphones) · [Diagnosis](#7-the-diagnosis-looks-wrong) ·
[Bluetooth and the desktop app](#8-bluetooth-and-the-desktop-app) · [USB](#9-usb-serial) ·
[Battery and sleep](#10-battery-sleep-and-power) · [Flash and settings](#11-flash-settings-and-log) ·
[Self-test results](#self-test-results)

---

## 1. Display

| Symptom | Likely cause | Fix |
|---|---|---|
| **Blank screen**, the green power LED is on, the LED pulses green | The screen has gone **off** after the idle time (default 180 s) or dimmed (30 s) | Turn or press the knob once (that first input only wakes the screen). Change Display ▸ **Dim after / Off after**. |
| Blank screen, no LED | Switch S1 off, cell empty or the protection tripped | Switch on; charge the cell for an hour; see [10](#10-battery-sleep-and-power) |
| **TFT: backlight on, but the screen is white or empty** | A data line is wrong: CLK, DIN, CE, DC or RST | Check them by the labels (CS = CE, A0 or RS = DC, SDA = DIN, SCK = CLK): CLK → D13, DIN → D11, CE → D10, DC → D9, RST → D8. Is the screen's header soldered? Run `02c_TFT_Hello`: its start-up pin self-test in the Serial Monitor says per data pin whether the Nano drives it, whether it is damaged, or held by something outside (**p** repeats it). Then type **w**: each data pin switches 0 V / 3.3 V in turn, measure it at the screen. All arrive: try **s** (1 MHz, then software SPI) and **m** (minimal start-up, for other controllers) |
| **TFT: a line of noise at one edge, red and blue swapped, or a white background** | The module is another variant than the one selected | **Boot rescue**: hold the knob while switching on, keep it down for 1 s; each time the next variant is used and shown (TFT 1.44 A → B → C → D). Or Display ▸ **Driver**, then reboot. `02b_TFT_Test` shows the variants |
| **TFT: completely dark** | No VCC / GND, the backlight is not driven, or Contrast is 0 | Check VCC (3.3 V) and GND, and BL → R11 100 Ω → A3. Contrast 0 switches the backlight off: `set disp.contrast 200` in the console. To test, connect BL to 3V3 |
| TFT backlight dim at full Contrast | The module's BL pin feeds the LEDs directly, so R11 limits them | Connect BL straight to 3V3 (always on, no dimming); see bring-up Step 4 |
| A TFT is wired, but the screen stays blank and the start-up line on the USB console says `display missing` | The TFT is used when no OLED answers, unless the ADXL345 is set to SPI (Sensors ▸ ADXL345 ▸ **Bus** = SPI), because the TFT needs those pins | Set the bus to Auto or I²C (`set adxl.bus 0`), or select a TFT variant under Display ▸ **Driver** |
| The Nano's yellow LED flickers | D13 is the SPI clock of the TFT and also drives that LED | Harmless |
| OLED: blank, but the LED pulses green and the start-up line on the USB console says `display missing` | The OLED does not answer on I2C address **0x3C** | Check VCC (3.3 V, never 5 V), GND, SDA to **A4**, SCL to **A5**; the pin order of the OLED module differs between vendors, wire by the printed labels. Run `01_I2C_Scanner` (expect 0x3C) and `02_OLED_Test`. |
| OLED: image **shifted by 2 pixels**, one edge missing, noise in a column at the right edge | The module has an **SSD1306** controller, the firmware drives an SH1106 (or the opposite) | **Boot rescue**: hold the knob pressed while switching on, keep it down for 1 s until "Display: SSD1306" (or SH1106) shows; or Display ▸ **Driver**, then reboot (Menu ▸ System ▸ Reboot) |
| Screen is black, but self-test says "SH1106 at 0x3C" | Contrast set to 0, or a wrong driver | Boot rescue (above). Contrast 200 is the default. If the screen is dark after editing Contrast, hold the knob at boot to flip the driver and then fix Contrast; or `set disp.contrast 200` in the console (USB, 115200 baud) |
| Picture **upside down** | Display ▸ **Rotate 180** is on | Change it back (the same option) |
| Dark text on bright background | Display ▸ **Invert** is on | Switch it off |
| OLED: display freezes while the ADXL345 captures, or garbage occasionally | Slow or long I2C wires, or the bus was left stuck by a crashed sketch | Keep the OLED and ADXL345 wires under 20 cm. At boot the firmware clocks out a stuck bus, so power-cycling often cures a stuck SDA line. Check the pull-ups (the KS0012 module has some, see bring-up Step 3). |
| OLED: screen redraws slowly (about 100 ms per frame) | I2C at 100 kHz instead of 400 kHz | Short wires; look for a broken connection; run `02_OLED_Test` (expect 25 to 30 ms per frame) |
| Text is cut off or misses characters | Normal: long names are shortened to fit the 128-pixel width | Shorten the profile name |

---

## 2. The knob (encoder)

| Symptom | Likely cause | Fix |
|---|---|---|
| Clockwise moves **backwards** | The phases of your module are swapped | Input ▸ **Reverse** on (or swap the CLK and DT wires) |
| One click skips two or four items, or needs two clicks to move one | The encoder produces 2 (or 1) edges per click, not 4 | Input ▸ Advanced ▸ **Steps/detent**: 4 for a standard KY-040, 2 for the 30-detent type. Use Input ▸ **Encoder test** to count the "turn" events per click |
| Lost steps when turning fast | Contact bounce, or a loose breadboard contact | Fix the contact; optionally add 10 nF from CLK and DT to GND. Turn off Input ▸ **Acceleration** if the bigger steps annoy you |
| Nothing at all happens | "+" of the module is not connected (the pull-ups need it), or CLK/DT/SW are on the wrong pins | Wire: + to 3V3, GND, CLK to **D2**, DT to **D3**, SW to **D4**. Run `03_Encoder_Test` |
| Click always acts as long press (or never) | **Long press** threshold | Input ▸ Advanced ▸ **Long press** (default 600 ms, range 300 to 2000 ms) |
| Double-click does not work | The two clicks are further apart than 0.3 s, or you are not on a live screen | Click twice quickly. The double-click only works on live screens ([user-manual.md](user-manual.md#2-controls)) |
| Double-click holds the results instead of measuring | The device is **recording**; there the double-click freezes the results | Stop recording first (click the Dashboard ▸ **Stop recording**) or use Record ▸ **Measure once** |
| A press at power-up flips the display type | **Boot rescue** (button held for 1 s at start) | Release the knob before switching on |
| The first press or turn does nothing | The screen was dimmed or off; that input wakes it | Expected behaviour |
| Self-test: "no rotation (timeout)" / "no press (timeout)" | The knob was not used within 15 s, or it is not wired | Repeat and use the knob when asked |

---

## 3. Accelerometer (ADXL345)

| Symptom | Likely cause | Fix |
|---|---|---|
| The **ACC** tag on the Dashboard is struck through and the Record page says "Missing"; self-test ADXL345 "not found" (FAIL) | No ACK on I2C 0x53 (or 0x1D), wiring, or power | Check the KS0012 wiring: VCC to **3V3** (never the 5 V pin), GND, SDA **A4**, SCL **A5**; the "+5V" pin stays empty. Run `01_I2C_Scanner` (expect 0x53 or 0x1D) and `04_ADXL345_Test`. If SDA is held low, power-cycle fully (switch off, wait). |
| Found on I2C by the scanner, firmware says not found | Sensors ▸ ADXL345 ▸ Advanced ▸ **Bus** is set to SPI | Set **Bus** to Auto (or I2C) and reboot |
| You use an **8-pin GY-291** SPI board and it is not found | Bus is Auto: it only falls back to SPI after both I2C addresses fail; wiring | Wire the SPI pins (CS **D10**, SDA/MOSI **D11**, SDO/MISO **D12**, SCL **D13**) and set **Bus** to SPI. Only SPI boards can use 3200 Hz |
| Self-test: ADXL345 "ST too small" | The chip's own self-test change is below the limits (moved during the test, or under-powered) | Repeat on a still table; measure 3.3 V at the module; replace the module if it fails again |
| Z reads about -1 g flat on the table | The module is upside down | Fine for tests; in the case it sits components up |
| Values drift or are offset (an axis reads 0.05 g at rest) | Not calibrated | Run [Accel 6-point](calibration.md#3-accel-6-point) |
| Sample rate 1600 Hz gives overrun warnings | 1600 Hz on I2C is experimental | Use **800 Hz**, or an SPI board for 1600 / 3200 Hz |
| Spectrum stops at 360 Hz | Normal: the usable bandwidth is 0.45 x the sample rate (800 Hz) | Higher rates need an SPI board; use the microphone for bearing and gear noise |
| Everything reads zero or "No live samples" | ADXL345 disabled | Sensors ▸ ADXL345 ▸ **Enabled** on |

---

## 4. Recording and sensors

The device starts **idle** after power-up. Click the Dashboard to open the
**Record** page: it lists the four sensors and what Record does with each.

| Symptom | Likely cause | Fix |
|---|---|---|
| The device **starts measuring by itself** at power-up | **Record ▸ Auto record** is on (firmware 1.0.0 had it on by default; 1.1.0 switches it off once) | Click the Dashboard ▸ **Auto record** off. The Dashboard then says **IDLE** until you choose **Start recording** |
| A sensor is not recorded (its Dashboard chip is struck through) | It is switched off, was not detected at power-up, or (MIC) the mic module is not detected | Click the Dashboard: the Record page says **Off**, **Missing** or **No mic** for each sensor. Click an **Off** row to switch it on; **Missing** means wiring (see the self-test) |
| **Start recording** says "Nothing to record" | Every sensor is off, missing or unplugged | Switch at least one sensor on in the Record page, or plug in the mic |

---

## 5. Measurement quality (overrun, clipping)

The diagnosis reports a **"Measurement quality"** finding when a capture was
clipped or lost samples, and halves its trust in the affected sensor.

| Symptom | Likely cause | Fix |
|---|---|---|
| Finding "ADXL345 FIFO overrun" or "clipped: raise range" (in manual analysis the Dashboard line "FIFO overrun: data lost" or "CLIPPED: raise range") | I2C was too slow (long wires; with the OLED, the display shares the bus) so the FIFO overflowed; or the vibration exceeded the range | Use 800 Hz; shorten the wires; set **Range** to 16g; move the sensor to where the shock is lower |
| Overrun appears only while the OLED redraws (OLED builds) | Marginal I2C | Wires under 20 cm, good contacts; `Display ▸ Refresh` can be set to a longer interval (Advanced) |
| IMU overrun | The IMU rate was set higher than it can deliver | Sensors ▸ Onboard IMU ▸ Sample rate lower |
| Finding "xmic clipped: lower gain" | Sound too loud for the input range | Sensors ▸ External mic ▸ **Gain** to x2 or x1; move the capsule further away. In a calibration: lower the level |
| "Clipped - tap softer" in the bump test | The tap was too hard | Use a softer mallet |

---

## 6. Microphones

### External microphone (KY-037 module)

| Symptom | Likely cause | Fix |
|---|---|---|
| No microphone symbol in the status bar; Acoustic screen says "Connect the mic module or enable the onboard mic" | The module is not detected: its AO level (on A0 when Direct, on A2 with the circuit) is below 0.3 V | Direct: check "+" → 3V3, "G" → GND and "AO" → A0 by the module's labels. With the circuit: "+" → MICVCC and "AO" → the TIP net. Self-test "External mic" should say "connected, AO 1 to 3 V" |
| Self-test: "**not connected** (AO 0.0 V)" | AO isn't reaching A0 (or TIP), or the module has no power | Check the three wires. With the circuit, R1 must be 100 Ω (with 1 kΩ the module starves). Check **Sensors ▸ External mic ▸ Input** matches your wiring |
| Level far too low or too high since the rewiring | **Input** doesn't match the wiring | Direct = AO straight on A0; Circuit = through the mic circuit |
| Direct: clipping on loud sound | AO's DC level leaves too little headroom | Lower AO with the trimmer (about 1–1.5 V); the range follows it |
| Self-test: "**AO 3.3 V: no capsule current?**" | AO sits at its supply: the trimmer is at an extreme, or the capsule is faulty | Turn the trimmer until AO reads about 1–3 V (`05_ExternalMic_Test` shows it) |
| The module is wired but not noticed | Sensors ▸ External mic ▸ Advanced ▸ **Mic detect** | Leave it on. Switched off, the mic is recorded whatever A2 says |
| External mic is not offered at all ("SAADC not available") | The analog front-end failed to initialise | Reboot; reflash the firmware; check that no other sketch is holding the ADC |
| **Loud steady hiss**: a high noise floor at every frequency, far above the onboard mic in the same room | Direct without the noise filter: fast noise on 3V3 and on AO folds into the band. Or the module's comparator chatters (DO LED dim or flickering) | Turn the trimmer until the DO LED is fully off. Fit R1 100 Ω + C1 10 µF at the module and R3 1 kΩ + C3 1 nF at A0 ([hardware README §5.1](../hardware/README.md#51-direct-the-default-ao-straight-to-a0)). `05_ExternalMic_Test`: a quiet room must read a few counts RMS, and it names this case |
| **Noisy**, hum, buzz | Mains pickup or a poor connection | Short leads with AO twisted around G, away from power cables and the motor; try **Gain x2**; avoid USB charging nearby (switching noise) |
| A thump in the sound whenever it gets loud | The module's DO LED switches on and pulls its supply down | Turn the trimmer so the DO LED stays off; that comes before the ideal AO level |
| Constant low level, no reaction to sound | The trimmer is at an extreme, or (circuit) R1 is too large | Set AO to about 1–1.5 V (Direct) or 1.5–2.5 V (circuit); R1 must be 100 Ω. See [bring-up.md](bring-up.md) Step 7 and `05_ExternalMic_Test` |
| Levels jump when the machine runs, even without sound | The module sits on the case or on something that vibrates | Hold it on its leads off the case; use a foam sleeve |
| Wind noise and "popping" | Air flow on the capsule | Use a windscreen; keep it out of the fan outlet |
| dB values look wrong | The microphone is not calibrated | [Ext mic SPL](calibration.md#6-external-microphone-spl) |

### Onboard microphone

| Symptom | Likely cause | Fix |
|---|---|---|
| Self-test "PDM mic: not available" or "did not start" | The PDM peripheral did not start | Reboot; reflash; run `06_PDM_Mic_Test` |
| Acoustic screen says "PDM" and the level is very low | **Gain** is low | Sensors ▸ Onboard mic ▸ **Gain** (default 20) and recalibrate |
| Level changes after setting changes | The calibration belongs to one gain | Repeat [Onboard mic SPL](calibration.md#7-onboard-microphone-spl) |
| Both mics enabled but one capture is shorter | They share one 12288-sample audio buffer; the external mic gets at most 8192 | Expected |

---

## 7. The diagnosis looks wrong

Work through this list in order. Most wrong diagnoses are set-up problems.
Since firmware 1.4.0 there is a diagnosis only while **Automatic Diagnostic**
runs (main menu ▸ Automatic Diagnostic ▸ Start); without it the Diagnosis
screen is not shown and there are no alarms.

| Check | Why it matters | Fix |
|---|---|---|
| **Setup**: Automatic Diagnostic ▸ **Setup** | **Auto** assumes nothing about the machine: the speed is searched over the whole velocity band and the bearing, gear, blade and rotor-bar rules are not assessed; the Machine menu below is ignored | Choose **Machine details** once the Machine menu of the profile is filled in |
| **Speed**: Machine ▸ **Shaft speed** | All order-based rules (unbalance, misalignment, looseness, bearings) use 1X | Enter the nameplate RPM. If the speed varies, use **Speed mode = Manual** with the real RPM. In Auto the device searches +-**RPM tolerance** around the nominal value and may lock on a wrong peak |
| **Mounting** | A loose or wrongly placed sensor reports its own movement | Rigid on the bearing housing, **Z perpendicular** to the surface, **X along the shaft** ([user-manual.md](user-manual.md#3-mounting)). Tape and magnets lose high frequencies |
| **Axial axis** | Misalignment compares axial against radial | Machine ▸ **Axial axis** must be the axis that really lies along the shaft |
| **Sensor enable** | Fault rules need specific sensors | Sensors ▸ ADXL345 on; microphones on and plugged for bearings, gears and cavitation. The diagnosis lists the faults it could not assess ("Not assessed") |
| **Machine type, ISO class** | They select the rules and the zone limits | Set them for **this** machine |
| **Bearing** not set | Without a bearing the bearing rules cannot run | Machine ▸ Bearing: library or Custom geometry |
| **Gear teeth, blades, poles, line frequency** | Gear-mesh, blade-pass, rotor-bar and electrical rules need them | Enter them in the Machine menu (0 = unknown / not used) |
| **Bump test / resonance** | A structure resonance near 1X looks like a fault | Run a [bump test](user-manual.md#64-bump-test) with the machine off |
| **Baseline learned on a faulty machine** | Anomaly detection then reports "normal" for the fault | Tools ▸ **Clear baseline**; learn it again on a healthy machine at normal load |
| **Averages** at 1 | A single spectrum is noisy | Analysis ▸ **Averages** 3 to 8 for steadier results |
| **Calibration** | Gain errors shift the velocity and ISO zone | Calibrate ([calibration.md](calibration.md)) |
| **Different loads / temperatures** | Vibration depends on load and speed | Measure at the same operating point every time |
| **Alarm mode** | ISO zones need the correct class; "Custom" uses your numbers | Machine ▸ Thresholds ▸ **Alarm mode** |
| **Findings below 40 %** are hidden | Weak evidence is not shown | Automatic Diagnostic ▸ **Min confid.** lower to see weak findings; remember that they are weak |
| The result flickers between faults | Measurement noise | Averages, steady operation, Hold, a baseline |

Limits worth knowing: the accelerometer sees only up to about 360 Hz; early
bearing damage and gear faults depend on the microphone being close and the
room being quiet; with no phase information some faults (bent shaft vs
misalignment) cannot be told apart with certainty. See
[diagnostics.md](diagnostics.md#8-limitations).

| Symptom | Likely cause | Fix |
|---|---|---|
| Velocity RMS looks far too high (zone D) on a quiet machine | Poor mounting, or a calibration far off, or the sensor is touching a vibrating cable | Re-mount, 6-point calibration, strain-relieve the cable |
| Velocity RMS reads near 0 | ADXL345 disabled or not found, device on hold, no capture yet | Check the status bar (pause symbol = Hold), Sensors ▸ ADXL345 |
| "Shaft speed unknown: set RPM or use Auto speed" on the Orders screen | No speed available | Set **Shaft speed** |
| The desktop app and the device's screen differ | The app shows another unit, or a different profile, or a held result | Check the units and the active profile in both |
| Trend log times show "boot+..." | The clock was not set when the record was written | Connect the desktop app once after each power-up; it sets the time |

---

## 8. Bluetooth and the desktop app

| Symptom | Likely cause | Fix |
|---|---|---|
| Device is **not listed** after the desktop app's Bluetooth scan | Bluetooth disabled (Connectivity ▸ Bluetooth off), the device is asleep, someone else is connected, or the radio failed | Menu ▸ Connectivity ▸ **Status** should say "advertising"; the status bar shows the Bluetooth symbol (outline). Press the knob to wake a sleeping device. Only **one** app can be connected at a time (a phone app, the desktop app or `mm_cli`). If the symbol is missing, reboot; self-test "BLE" says "radio init failed" if the radio did not start |
| Device appears but "cannot connect" | Windows paired the device | **Remove** the MachineMedic in the Windows Bluetooth settings. Do not pair it there; the desktop app connects directly. |
| The scan finds nothing at all | The PC has no Bluetooth 4.0+ adapter, or Bluetooth is switched off in Windows | Switch Bluetooth on in the Windows settings; use USB instead |
| Connects, then drops | Weak signal, interference, or the device went to sleep | Stay within a few metres; keep the Nano's antenna end clear of metal and the battery; avoid low battery |
| Wrong device name | Name changed, or default `MachineMedic-XXXX` (XXXX = chip ID) | Connectivity ▸ **BLE name** (reboot to apply) |
| Slow updates | BLE has limited bandwidth | Connectivity ▸ Advanced ▸ **Live rate** (default 1 s); use USB for streaming |
| On Windows 10 `mm_cli` Bluetooth does not work | `bleak` 3.1 needs Windows 11 | `pip install bleak==3.0.2` ([tools/README.md](../tools/README.md)) |

---

## 9. USB serial

| Symptom | Likely cause | Fix |
|---|---|---|
| **Port busy** / "access denied" / "Failed to open serial port" | Another program (Arduino Serial Monitor, a terminal, the desktop app, `mm_cli`) has the port | Close the other program: a COM port opens in only one program |
| The port is missing | Charge-only cable, or the device is in deep sleep or crashed | Use a **data** cable; press the knob to wake the device; **double-tap reset** to enter the bootloader (the orange LED pulses) |
| The terminal is silent | Wrong baud, or no newline | 115200 baud (the Nano's USB ignores it, but some tools need one), line ending "Newline"; type `help` |
| The device resets when a tool opens the port at 1200 baud | That is the Arduino bootloader touch | Never use 1200 baud (the MachineMedic tools refuse it) |
| Garbage characters in the terminal | The link is in binary mode (the desktop app set it) | Send `@text` (or reconnect after the desktop app disconnects) |
| Serial Plotter shows nothing | The plotter mode is not on | Send `plot adxl` in the Serial Monitor first, then open the Plotter (text mode only) |
| Upload fails | The bootloader is not active | Double-press reset; use the port that appears now; see bring-up Step 0 |

---

## 10. Battery, sleep and power

| Symptom | Likely cause | Fix |
|---|---|---|
| "**Battery low**" toast and a blinking gauge | The cell is within 0.1 V of the cut-off (3.50 V with the default 3.40 V cut-off) | Charge it. The firmware saves the settings and sleeps after 10 s below the cut-off |
| The device **went to sleep by itself** | **Auto sleep** (default 10 min idle, with no knob action, no link and not recording) or the low-battery cut-off | Menu ▸ Power ▸ **Auto sleep** (0 = never). Press the knob to wake it. Recording does not auto-sleep |
| The device **wakes with the knob** but nothing else works | It restarted, like a power-up | Normal: it is idle again. Recording starts by itself only if **Record ▸ Auto record** is on |
| Percent value jumps or is wrong | The battery divider is not calibrated, or you read it while charging | [Battery wizard](calibration.md#8-battery); read it with the charger unplugged |
| The gauge shows "USB" instead of a percent | No battery voltage detected (S1 off, cell not connected, or only USB powering) | Switch S1 on; check the cell and the divider R8/R9 (hardware README section 4) |
| Does not charge | Cable or adapter, TP4056 faulty | Use a 5 V 1 A adapter; check the TP4056's LEDs; see bring-up Step 2 and 10 |
| Charging symbol (bolt) never shows | The TP4056 CHRG/STDBY pins are not wired to D6/D7 | Optional: wire them and enable Power ▸ Advanced ▸ **Charge pins** |
| Short battery life | The display (the TFT backlight above all) is bright all the time; recording back to back | Dim and Off after (Display), a **Capture gap** (Record page), Power LED off, Bluetooth off if unused. About 40 h at 25 mA is the planning figure |
| The device behaves oddly after the battery ran down | Brown-out | Charge, then check **System ▸ About ▸ Reset** (last reset reason) |

---

## 11. Flash, settings and log

| Symptom | Likely cause | Fix |
|---|---|---|
| Settings are lost after power-off | The power was cut within 3 s of the last change (saved 3 s after the last edit, never during a capture); or flash storage is unavailable ("RAM only" in System ▸ About) | Menu ▸ System ▸ **Save now**. For "RAM only", reflash; self-test "Flash" shows "not available" |
| **All settings are back to defaults** after power-up or after an update | The stored copy failed its check (CRC), or its version is not the one of the new firmware | The device restores factory defaults and saves them. Re-enter your settings (the desktop app can set them all); note the calibration beforehand (Calibration ▸ View values) |
| A profile name or machine settings are gone | The profile was reset by Defaults / Factory reset | Defaults keeps calibration only; Factory reset erases everything |
| **Self-test "Flash: settings unreadable"** | The settings page cannot be read | System ▸ Save now, then repeat; if it persists, Factory reset |
| Trend log empty | Log is off, nothing recorded yet, or it was cleared | Data log ▸ **Trend log** on, **Start recording**, check **Log status** |
| Trend log full | A ring of 1536 records | The oldest 128 are overwritten automatically; export with the desktop app first |
| "Flash storage unavailable" when writing a record | Flash region cannot be used | Reflash the firmware |
| Hold or screen shows old values | **Hold** is active (pause symbol in the status bar) | Double-click or Tools ▸ Hold |

**Factory reset** (Menu ▸ System ▸ Factory reset) erases settings,
calibration, baselines and the log. If you cannot read the screen because of the
wrong display driver, use the boot rescue (hold the knob while switching on)
or the console: `set disp.driver SSD1306` (or `SH1106`), then `reboot`.

---

## Self-test results

Menu ▸ Tools ▸ Self-test; the last result list is in **Tools ▸ Test results**.
Rotate to scroll. The summary shows "ok / FAIL / warn / skip".

![Self-test result](images/oled/info_selftest.png)

| Item | PASS looks like | WARN / FAIL / skip means | Do this |
|---|---|---|---|
| **Display** | "SH1106 at 0x3C", or "TFT 1.44 A on SPI" (a TFT cannot answer, the picture is the test) | FAIL "no reply at 0x3C": the OLED did not answer | [Display](#1-display) |
| **ADXL345** | "I2C 0x53 0xE5, ST ok (z 1.27 g)" | FAIL "not found": no chip; FAIL "self-test error" or "ST too small"; skip = disabled | [ADXL345](#3-accelerometer-adxl345) |
| **IMU** | the chip name (BMI270 or LSM9DS1) and data | FAIL "not found" or "FIFO did not start"; skip = disabled | Reboot; run `07_Onboard_IMU_Test`; the IMU is a part of the Nano, a failure means a damaged board or a library problem |
| **Environment** | "23.4C 45% 1013hPa" | WARN if the temperature is implausible; FAIL "not found" or "read error" | The sensors are on the Nano (Wire1); reboot; check `01_I2C_Scanner` internal bus |
| **PDM mic** | a level reading | FAIL "not available" or "did not start" | [Onboard microphone](#onboard-microphone) |
| **External mic** | "connected, AO 2.2 V" | WARN "not connected (AO 0.0 V)"; FAIL "AO 3.3 V: no capsule current?" or "SAADC not available" | [External microphone](#external-microphone-ky-037-module) |
| **Battery** | "3.92 V 78 %" (adds "charging") | WARN "no battery (USB power)" or "low" | [Battery](#10-battery-sleep-and-power) |
| **Encoder** | "rotation and button ok" | WARN "button held > 5 s (stuck?)"; skip: no rotation or no press within 15 s | [The knob](#2-the-knob-encoder). This step needs you: **rotate, then press** the knob when asked |
| **BLE** | "advertising" or "connected" plus the address | skip = disabled in settings; FAIL "radio init failed" | Connectivity ▸ Bluetooth on; reboot; reflash |
| **Flash** | "settings ok, log 12/1536" | FAIL "not available (RAM only)" or "settings unreadable" | [Flash](#11-flash-settings-and-log) |

A **skip** is not an error: it means that the item is switched off in the
settings, or the test was cancelled (a long press cancels the running test, except
in the encoder step).

---

## Still stuck?

1. Look at the device's own log: connect with a terminal (115200 baud) and
   power-cycle. The start-up line lists the firmware, board revision, ADXL345 bus, IMU,
   environment sensors, display, flash, BLE name and the reset reason.
2. Run the matching test sketch from `firmware/hardware-tests/` and read the
   corresponding step in [bring-up.md](bring-up.md).
3. Check the wiring against `hardware/wiring-diagram.svg` and the pin map in
   `firmware/MachineMedic/src/config/BoardConfig.h`.
4. Read [user-manual.md](user-manual.md) for the intended behaviour.
