# Troubleshooting {#app-trouble}

::: lead
Start with the self-test ([[Tools ▸ Self-test]]): in about twenty seconds it checks the display, every sensor,
the knob, Bluetooth and the storage, and it names the part that is wrong. The tables of this appendix then
lead from a symptom to its cause.
:::

## Display {#sec-tr-display}

::: table tab-tr-display class=small widths=30,32,38
Display problems.

| Symptom | Likely cause | What to do |
|---|---|---|
| Blank screen, the LED pulses green | The screen has switched off after its idle time | Turn or press the knob once. Change [[Display ▸ Dim after]] and [[Off after]] |
| Blank screen, no LED | Switch off, cell empty, or the protection has tripped | Switch on; charge for an hour |
| TFT: a strip of noise at one edge, red and blue swapped, or a white background | The module is another variant than the one selected | Hold the knob while switching on, for one second, until the next variant is named; repeat until the picture is right |
| TFT: backlight on, screen white or empty | A data line is wrong | Check CLK → D13, DIN → D11, CE → D10, DC → D9, RST → D8 by the labels on the module |
| TFT: completely dark | No supply, the backlight is not driven, or the contrast is 0 | Check 3.3 V, ground and BL → 100 Ω → A3. In the console: `set disp.contrast 200` |
| OLED: picture shifted by two pixels | The other controller type is selected | Hold the knob while switching on until the other type is named |
| Picture upside down, or dark on light | [[Display ▸ Rotate 180]] or [[Invert]] is on | Switch it off |
| Long names are cut off | The screen is 128 pixels wide | Shorten the profile name |
:::

## The knob {#sec-tr-knob}

::: table tab-tr-knob class=small widths=30,32,38
Knob problems.

| Symptom | Likely cause | What to do |
|---|---|---|
| Turning clockwise moves backwards | The two phases of the encoder are swapped | [[Input ▸ Reverse]] |
| One click skips several rows, or two clicks move one | The encoder gives a different number of pulses per detent | [[Input ▸ Advanced ▸ Steps/detent]]: 4 for a standard KY-040 |
| Nothing happens at all | The "+" of the encoder is not connected, or wrong pins | "+" to 3V3, CLK → D2, DT → D3, SW → D4 |
| The first press or turn does nothing | The screen was dimmed or off; the input only wakes it | Normal |
| Double-click holds the results instead of measuring | The device is recording | Stop the recording, or use [[Record ▸ Measure once]] |
| A press at power-up changes the display type | Boot rescue: the knob was held during start-up | Release the knob before switching on |
:::

## Sensors and recording {#sec-tr-sensors}

::: table tab-tr-sensors class=small widths=30,32,38
Sensor and recording problems.

| Symptom | Likely cause | What to do |
|---|---|---|
| The **ACC** tag is struck through; the console and the dashboard report *ADXL345 not found* at power-up | No answer on the I²C bus | Check 3V3 (never 5 V), ground, SDA → A4, SCL → A5; the "+5V" pin stays empty. Power-cycle fully |
| An axis reads 0.05 g at rest | Not calibrated | Run *Accel 6-point* (Chapter 11) |
| The spectrum stops at 360 Hz | Normal: the bandwidth is 0.45 × the sample rate | Use the microphone for higher frequencies |
| ((FIFO overrun: data lost)) | The bus was too slow, usually at 1,600 Hz | Use 800 Hz; keep the sensor wires under 20 cm |
| ((CLIPPED: raise range)) | The vibration exceeded the range | Set [[Sensors ▸ ADXL345 ▸ Range]] to 16 g |
| A sensor tag is struck through | The sensor is off, was not found, or the microphone module is not detected | Open the Record page: it says *Off*, *Missing* or *No mic* |
| *Start recording* refuses | No sensor can be recorded | Switch on at least one sensor |
| The device records by itself after power-up | [[Record ▸ Auto record]] is on | Switch it off |
:::

## Microphones {#sec-tr-mics}

::: table tab-tr-mics class=small widths=30,32,38
Microphone problems.

| Symptom | Likely cause | What to do |
|---|---|---|
| No microphone symbol in the status bar | The module is not detected: its output is below 0.3 V | Check "+" → 3V3, "G" → ground, "AO" → A0. Check that [[Sensors ▸ External mic ▸ Input]] matches the wiring |
| Self-test: *AO 3.3 V: no capsule current?* | The module's trimmer is at an extreme, or the capsule is faulty | Turn the trimmer until AO reads 1 to 1.5 V |
| A loud, steady hiss, far above the onboard microphone | The noise filter is missing, or the module's comparator chatters | Turn the trimmer until the module's second LED is fully off. Fit the 100 Ω and 10 µF at the module and the 1 kΩ and 1 nF at A0 |
| Hum or buzz | Mains pickup or a poor contact | Short leads, the signal wire twisted with ground, away from power cables |
| The level jumps when the machine runs, without sound | The module touches the case or something that vibrates | Hold it on its leads, off the case |
| Popping and rumble | Air flow on the capsule | Use a foam windscreen; keep out of the fan's air stream |
| Clipped sound | Too loud for the input range | Move the capsule away; with the microphone circuit, lower the gain |
| The dB values look wrong | Not calibrated; or the onboard microphone's gain was changed | Calibrate (Chapter 11) |
:::

## Results that look wrong {#sec-tr-results}

Most wrong results are set-up problems. Work through this list in order.

::: table tab-tr-results class=small widths=26,36,38
Checks when a measurement or a diagnosis looks wrong.

| Check | Why it matters | What to do |
|---|---|---|
| **Mounting** | A loose sensor reports its own movement | Rigid, on the bearing housing, on bare metal |
| **Running speed** | Every order, band and bearing marker follows from it | Enter the nameplate speed. Use Manual mode when the speed varies or Auto finds the wrong line |
| **No bands, no orders** | The machine runs outside the automatic search window | Enter the true speed (see the caution in {@sec-speed}) |
| **ISO class** | It selects the zone limits | Set it for this machine |
| **Axial axis** | Misalignment compares axial with radial | It must name the axis that lies along the shaft |
| **Setup of Automatic Diagnostic** | *Auto* ignores the machine details | Choose *Machine details* once the profile is filled in |
| **Bearing, teeth, blades, poles** | Their rules cannot run without them | Enter them in the Machine menu |
| **A resonance** | A natural frequency near 1X looks like a fault | Run a bump test |
| **Baseline learned on a faulty machine** | The fault then counts as normal | Clear the baseline and learn it on a healthy machine |
| **Averages at 1** | A single spectrum is noisy | Set [[Analysis ▸ Averages]] to 3 to 8 |
| **Hold is active** | The screen shows old values (pause symbol) | Double-click, or [[Tools ▸ Hold]] |
| **Device and dashboard differ** | Different units, or another profile | Compare units and the active profile |
:::

## Links {#sec-tr-links}

::: table tab-tr-links class=small widths=30,32,38
Bluetooth and USB problems.

| Symptom | Likely cause | What to do |
|---|---|---|
| The device does not appear in the Bluetooth list | Bluetooth is off, the device is asleep, or another application is connected | Check [[Connectivity ▸ Status]]; press the knob to wake the device; disconnect the other application |
| It appears but will not connect | The operating system has paired it | Remove the device from the system's Bluetooth settings; do not pair it |
| It connects, then drops | Weak signal or interference | Stay within a few metres; keep the Nano's antenna end clear of metal and the cell |
| CRC errors and gaps in the application's status bar | A marginal Bluetooth link | Move closer, or use USB |
| "Port busy" or "access denied" | Another program has the serial port | Close the Serial Monitor, a terminal or a second copy of the application |
| The port is missing | A charge-only cable, or the device is asleep | Use a data cable; press the knob |
| Unreadable characters in a terminal | The link is in binary mode | Send `@text` |
:::

## Power and storage {#sec-tr-power}

::: table tab-tr-power class=small widths=30,32,38
Power and storage problems.

| Symptom | Likely cause | What to do |
|---|---|---|
| ((Battery low)) and a blinking gauge | The cell is within 0.1 V of the cut-off | Charge |
| The device went to sleep by itself | Auto sleep after ten idle minutes, or the low-battery cut-off | [[Power ▸ Auto sleep]]; press the knob to wake |
| The gauge shows USB | No battery voltage: switch off, or no cell | Switch on; check the cell and the divider |
| The percentage is wrong | The divider is not calibrated, or you read it while charging | Run the *Battery* wizard with the charger unplugged |
| Short battery life | The display is bright all the time | Dim and off timers, a capture gap, power LED off |
| Settings are lost after power-off | Power was cut within three seconds of the last change | [[System ▸ Save now]] before switching off |
| All settings are back to defaults | The stored record failed its check | Enter them again, or import them from a file exported by the dashboard |
| The trend log is empty | Logging is off, or nothing was recorded | [[Data log ▸ Trend log]] on; start a recording |
:::

## Self-test results {#sec-tr-selftest}

::: table tab-tr-selftest class=small widths=16,30,54
What the self-test reports.

| Item | A pass looks like | A warning, failure or skip means |
|---|---|---|
| **Display** | *TFT 1.44 A on SPI*, or *SH1106 at 0x3C* | FAIL *no reply*: an OLED did not answer |
| **ADXL345** | *I2C 0x53 0xE5, ST ok (z 1.27 g)* | FAIL *not found*: wiring. FAIL *ST too small*: the device moved, or the supply is low |
| **IMU** | The chip name | FAIL: the sensor on the Nano does not answer; reboot, then suspect the board |
| **Environment** | Temperature, humidity, pressure | WARN: an implausible temperature. FAIL: no answer |
| **PDM mic** | A level | FAIL *did not start*: reboot |
| **External mic** | *connected, AO 1 to 3 V* | WARN *not connected*: wiring. FAIL *AO 3.3 V*: trimmer or capsule |
| **Battery** | Voltage and charge | WARN *no battery (USB power)* or *low* |
| **Encoder** | *rotation and button ok* | Skip: you did not turn and press within 15 seconds |
| **BLE** | *advertising* or *connected* | Skip: switched off. FAIL *radio init failed*: reboot |
| **Flash** | *settings ok*, and the log count | FAIL *not available*: flash the firmware again |
:::

A skip is not an error: the item is switched off in the settings, or the test was cancelled.

## If nothing helps {#sec-tr-last}

::: steps
1. Connect a terminal at 115,200 baud and power-cycle the device. The start-up line lists the firmware, the
   board revision, the sensors found, the display, the storage and the reason for the last reset.
2. Run the test sketch for the suspect module from `firmware/hardware-tests/`. Each sketch tests one module
   without the main firmware.
3. Check the wiring against the diagram in Appendix F, wire by wire.
4. Use **Export snapshot** on the desktop application's Device page and attach the file to your report.
:::
