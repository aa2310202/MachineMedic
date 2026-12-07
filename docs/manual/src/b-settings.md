# Settings reference {#app-settings}

::: lead
All 134 settings of firmware 1.4.0, generated from the registry the firmware itself sends to the dashboard. The key is the name used by the console (`get`, `set`), the command line tool and the dashboard; the label is what the device menu shows.
:::

A setting marked *profile* is stored separately in each of the four machine profiles. *Advanced* means the device shows it behind the menu's Advanced row. *Restart* means the change takes effect after a reboot. Settings are saved to flash three seconds after the last change; `save` writes at once.

## Record and data log

Menus **Record** and **Data log**: what a recording does while it runs.

::: table tab-set-1 class=small widths=15,17,27,12,29
Settings of Record and data log.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `mon.auto` | Auto record | On, Off | Off | Start recording by itself at power-up (off: wait for Record) |
| `mon.gap` | Capture gap | 0 to 3600 s | 0 s | Pause between captures while recording (0 = back to back) |
| `log.en` | Trend log | On, Off | On | Store trend records in flash while recording |
| `log.int` | Log interval | 1 to 1440 min | 10 min | Time between trend records |
| `log.alarm` | Log on alarm | On, Off | On | Also store a record whenever an alarm is raised |
:::

## Automatic Diagnostic

Menu **Automatic Diagnostic**.

::: table tab-set-2 class=small widths=15,17,27,12,29
Settings of Automatic Diagnostic.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `diag.setup` | Setup | Auto, Machine details | Auto | Auto: no machine data needed. Machine details: the active profile as entered |
| `diag.auto` | Start at boot | On, Off | Off | Start Automatic Diagnostic at power-up (it records and diagnoses continuously) |
| `diag.minconf` | Min confid. | 0 to 100 % | 40 % | Findings below this confidence are not reported |
:::

## Alarms

Menu **Automatic Diagnostic ▸ Alarms**. Alarms are raised only while Automatic Diagnostic runs.

::: table tab-set-3 class=small widths=15,17,27,12,29
Settings of Alarms.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `al.en` | Alarms | On, Off | On | Check the alarm thresholds after every capture |
| `al.led` | Alarm LED | On, Off | On | Show warnings and alarms on the RGB LED |
| `al.latch` | Latch | On, Off | Off | Keep an alarm active until it is acknowledged |
| `al.buzzer` | Buzzer | On, Off | Off | Sound the optional buzzer on D5 on alarm |
:::

## Machine

Menu **Machine**. Stored per machine profile.

::: table tab-set-4 class=small widths=15,17,27,12,29
Settings of Machine.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `profile` | Profile | 1 to 4 | 1 | Active machine profile (own settings, baseline, bump test) |
| `m.name` | Name | text, up to 15 characters | empty | Profile name shown on screen and in logs (empty = Machine N) *(profile)* |
| `m.type` | Type | Generic, Motor, Pump, Fan, Compressor, Gearbox, Spindle | Motor | Machine type; enables the type-specific fault rules *(profile)* |
| `m.iso` | ISO class | ISO I <15kW, ISO II 15-75kW, ISO III large rigid, ISO IV large soft, G2 rigid, G2 flexible, G1 rigid, G1 flexible | ISO I <15kW | ISO 10816 machine class for the severity zones A-D *(profile)* |
| `m.speed` | Speed mode | Auto, Manual | Auto | Auto: find 1X near the nominal RPM; Manual: use it exactly *(profile)* |
| `m.rpm` | Shaft speed | 30 to 60 000 RPM | 1480 RPM | Nominal shaft speed (search hint in Auto, exact in Manual) *(profile)* |
| `m.rpmtol` | RPM tolerance | 1 to 50 % | 20 % | Auto speed search window around the nominal RPM *(profile, advanced)* |
| `m.line` | Line freq | 50, 60 Hz | 50 Hz | Mains frequency (electrical faults appear at 2x line) *(profile)* |
| `m.poles` | Motor poles | Unknown, 2, 4, 6, 8, 10, 12 | Unknown | Motor pole count, for rotor bar and slip checks *(profile)* |
| `m.teeth` | Gear teeth | 0 to 500 | 0 | Teeth of the gear on this shaft, for gear mesh (0 = none) *(profile)* |
| `m.blades` | Blades/vanes | 0 to 64 | 0 | Fan blades or pump vanes, for blade pass (0 = none) *(profile)* |
| `m.axial` | Axial axis | X, Y, Z, Unknown | X | Sensor axis along the shaft (X when mounted as marked) *(profile)* |
| `m.point` | Meas. point | Motor NDE, Motor DE, Driven DE, Driven NDE, Gearbox, Other | Motor NDE | Where the sensor is mounted (stored with each trend record) *(profile)* |
:::

## Machine ▸ Bearing

Bearing geometry for the defect frequencies. Stored per profile.

::: table tab-set-5 class=small widths=15,17,27,12,29
Settings of Machine ▸ Bearing.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `m.brg` | Bearing | None, Custom, 6205-2RS SKF, 6203-2RS SKF, 6000 NSK, 6001 NSK, 6002 NSK, 6200 NSK, 6201 NSK, 6202 NSK, 6204 NSK, 6206 NSK, 6207 NSK, 6208 NSK, 6300 NSK, 6302 NSK, 6303 NSK, 6304 NSK, 6305 NSK, 6306 NSK | None | Bearing model from the library, Custom geometry, or None *(profile)* |
| `m.brg.n` | Balls | 3 to 40 | 9 | Custom bearing: number of rolling elements *(profile)* |
| `m.brg.d` | Ball dia. | 0.50 to 100.00 mm | 7.94 mm | Custom bearing: rolling element diameter *(profile)* |
| `m.brg.pd` | Pitch dia. | 5.00 to 500.00 mm | 39.04 mm | Custom bearing: pitch diameter (about (bore + OD) / 2) *(profile)* |
| `m.brg.ang` | Contact angle | 0.0 to 45.0 deg | 0.0 deg | Custom bearing: contact angle (0 for deep groove ball) *(profile)* |
:::

## Machine ▸ Thresholds

Alarm limits of the profile.

::: table tab-set-6 class=small widths=15,17,27,12,29
Settings of Machine ▸ Thresholds.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `m.alarm` | Alarm mode | ISO zones, Custom | ISO zones | Velocity alarm from the ISO zones (C/D) or the custom levels *(profile)* |
| `m.velw` | Vel warning | 0.10 to 50.00 mm/s | 2.80 mm/s | Custom mode: velocity RMS warning level *(profile)* |
| `m.vela` | Vel alarm | 0.10 to 100.00 mm/s | 7.10 mm/s | Custom mode: velocity RMS alarm level *(profile)* |
| `m.accw` | Acc warning | 0.05 to 16.00 g | 1.00 g | Acceleration RMS warning level *(profile)* |
| `m.acca` | Acc alarm | 0.05 to 16.00 g | 3.00 g | Acceleration RMS alarm level *(profile)* |
| `m.kurtw` | Kurtosis warn | 3.0 to 20.0 | 4.0 | Kurtosis warning (3 = random vibration, more = impacts) *(profile, advanced)* |
| `m.crestw` | Crest warn | 2.0 to 20.0 | 6.0 | Crest factor (peak / RMS) warning level *(profile, advanced)* |
| `m.dbw` | Sound warn | 40 to 130 dB(A) | 85 dB(A) | A-weighted sound level warning *(profile)* |
| `m.tempw` | Temp warn | 0 to 125 C | 55 C | Temperature warning (onboard sensor) *(profile)* |
| `m.anomw` | Anomaly warn | 1.0 to 20.0 | 3.0 | Anomaly score warning (RMS z-score vs the learned baseline) *(profile, advanced)* |
:::

## Sensors ▸ ADXL345

The accelerometer on the mounting nut.

::: table tab-set-7 class=small widths=15,17,27,12,29
Settings of Sensors ▸ ADXL345.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `adxl.en` | Enabled | On, Off | On | Use the ADXL345 accelerometer on the mounting nut |
| `adxl.range` | Range | 2g, 4g, 8g, 16g | 16g | Full-scale range; 16g keeps impacts from clipping |
| `adxl.odr` | Sample rate | 100, 200, 400, 800, 1600, 3200 Hz | 800 Hz | I2C: 800 Hz recommended, 1600 experimental; 3200 needs an SPI board |
| `adxl.n` | Samples | 1024, 2048, 4096 | 2048 | Samples per axis per capture; resolution = rate / N (0.39 Hz at 800/2048) |
| `adxl.bus` | Bus | Auto, I2C, SPI | Auto | Auto tries I2C (0x53, 0x1D) and then SPI; SPI needs an 8-pin board *(restart, advanced)* |
:::

## Sensors ▸ Onboard IMU

The accelerometer on the Nano.

::: table tab-set-8 class=small widths=15,17,27,12,29
Settings of Sensors ▸ Onboard IMU.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `imu.en` | Enabled | On, Off | On | Use the Nano's onboard IMU as a second vibration sensor |
| `imu.odr` | Sample rate | ~100 Hz, ~200 Hz, ~400 Hz, ~800 Hz | ~800 Hz | Nominal IMU rate (the true rate is measured on every capture) |
| `imu.range` | Range | 2g, 4g, 8g, 16g | 4g | IMU accelerometer full-scale range |
| `imu.n` | Samples | 256, 512, 1024 | 1024 | IMU samples per axis per capture *(advanced)* |
| `imu.gyro` | Gyroscope | On, Off | Off | Also read the gyroscope (raw values and streaming) *(advanced)* |
| `imu.mag` | Magnetometer | On, Off | Off | Also read the magnetometer (raw values and streaming) *(advanced)* |
:::

## Sensors ▸ External mic

The KY-037 microphone module.

::: table tab-set-9 class=small widths=15,17,27,12,29
Settings of Sensors ▸ External mic.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `xmic.en` | Enabled | On, Off | On | Use the external microphone module (KY-037 type) |
| `xmic.input` | Input | Direct, Circuit | Direct | Direct: module AO straight to A0, range set automatically. Circuit: via the mic circuit |
| `xmic.rate` | Sample rate | 8000, 16000, 20000, 32000, 40000 Hz | 32000 Hz | ADC sample rate (the mic circuit filters above ~14 kHz) |
| `xmic.gain` | Gain | x1 600mV, x2 300mV, x4 150mV | x4 150mV | Circuit input only: x4 for quiet machines, x1 if loud sounds clip |
| `xmic.n` | Samples | 2048, 4096, 8192, 12288 | 8192 | Samples per capture (at most 8192 while the onboard mic is also on) *(advanced)* |
| `xmic.detect` | Mic detect | On, Off | On | Skip the external mic when its module is not detected (AO level on A0, or A2 with the circuit) *(advanced)* |
:::

## Sensors ▸ Onboard mic

The PDM microphone on the Nano.

::: table tab-set-10 class=small widths=15,17,27,12,29
Settings of Sensors ▸ Onboard mic.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `pdm.en` | Enabled | On, Off | On | Use the Nano's onboard PDM microphone |
| `pdm.rate` | Sample rate | 16000, 41667 Hz | 16000 Hz | PDM sample rate; 41667 Hz extends the audio band to ~20 kHz *(advanced)* |
| `pdm.gain` | Gain | 0 to 80 | 20 | PDM gain register: 0 = -20 dB, 40 = 0 dB, 80 = +20 dB (0.5 dB steps) |
| `pdm.n` | Samples | 2048, 4096, 8192, 12288 | 4096 | Samples per capture; with the ext mic on it gets what that leaves of 12288 *(advanced)* |
:::

## Sensors ▸ Environment

Temperature, humidity, pressure.

::: table tab-set-11 class=small widths=15,17,27,12,29
Settings of Sensors ▸ Environment.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `env.en` | Enabled | On, Off | On | Read the onboard temperature, humidity and pressure sensors |
| `env.period` | Interval | 1 to 600 s | 5 s | Time between environmental readings |
:::

## Analysis

Menu **Analysis**: how every spectrum and band value is computed.

::: table tab-set-12 class=small widths=15,17,27,12,29
Settings of Analysis.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `fft.win` | Window | Hann, Hamming, Blackman, Flat-top, Rect | Hann | Hann for general use, Flat-top for accurate peak amplitudes |
| `fft.avg` | Averages | 1 to 16 | 1 | Spectra averaged into each result (1 = no averaging) |
| `fft.avgmode` | Avg mode | Linear, Peak hold, Exponential | Linear | How successive spectra are combined *(advanced)* |
| `vib.lo` | Vel band lo | 1.0 to 100.0 Hz | 10.0 Hz | Velocity band low edge (ISO 10816: 10 Hz; 2 Hz below 600 RPM) |
| `vib.hi` | Vel band hi | 50 to 1600 Hz | 1000 Hz | Velocity band high edge (ISO: 1000 Hz; capped at 0.45 x rate) |
| `vib.hf` | HF band from | 50 to 1500 Hz | 200 Hz | Start of the high-frequency band (bearing and gear energy) *(advanced)* |
| `enva.lo` | Env band lo | 20 to 1500 Hz | 150 Hz | Accelerometer envelope (demodulation) band, low edge *(advanced)* |
| `enva.hi` | Env band hi | 50 to 1600 Hz | 380 Hz | Accelerometer envelope band, high edge (capped at 0.45 x rate) *(advanced)* |
| `envm.lo` | Mic env lo | 200 to 15 000 Hz | 2000 Hz | Microphone envelope band, low edge *(advanced)* |
| `envm.hi` | Mic env hi | 500 to 20 000 Hz | 8000 Hz | Microphone envelope band, high edge *(advanced)* |
| `audio.fft` | Audio FFT | 1024, 2048, 4096 | 4096 | Audio FFT segment length (Welch averaging over the capture) *(advanced)* |
:::

## Analysis ▸ Six bands

The lower edge of each band, in orders of the running speed.

::: table tab-set-13 class=small widths=15,17,27,12,29
Settings of Analysis ▸ Six bands.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `band.e0` | Band 1 from | 0.05 to 1.00 X | 0.20 X | Six-band method: start of band 1 (sub-synchronous), orders of 1X |
| `band.e1` | Band 2 from | 0.30 to 1.50 X | 0.80 X | Six-band method: start of band 2 (1X), orders of 1X |
| `band.e2` | Band 3 from | 0.80 to 2.50 X | 1.20 X | Six-band method: start of band 3 (2X), orders of 1X |
| `band.e3` | Band 4 from | 1.50 to 5.00 X | 2.20 X | Six-band method: start of band 4 (3X), orders of 1X |
| `band.e4` | Band 5 from | 2.50 to 15.00 X | 3.80 X | Six-band method: start of band 5 (4-10X), orders of 1X |
| `band.e5` | Band 6 from | 5.00 to 50.00 X | 10.20 X | Six-band method: start of band 6 (>10X, up to the velocity band top) |
:::

## Display

Menu **Display**.

::: table tab-set-14 class=small widths=15,17,27,12,29
Settings of Display.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `disp.driver` | Driver | SH1106, SSD1306, TFT 1.44 A, TFT 1.44 B, TFT 1.44 C, TFT 1.44 D | SH1106 | OLED SH1106 / SSD1306, or a 1.44" TFT variant (TFT A is used when no OLED answers) *(restart)* |
| `disp.contrast` | Contrast | 0 to 255 | 200 | Brightness: OLED contrast or TFT backlight |
| `disp.flip` | Rotate 180 | On, Off | Off | Turn the picture upside down |
| `disp.invert` | Invert | On, Off | Off | Dark text on a bright background |
| `disp.dim` | Dim after | 0 to 600 s | 30 s | Dim the screen after this idle time (0 = never) |
| `disp.off` | Off after | 0 to 3600 s | 180 s | Switch the screen off after this idle time (0 = never) |
| `disp.refresh` | Refresh | 50 to 1000 ms | 150 ms | Redraw interval of the live screens *(advanced)* |
| `disp.splash` | Splash screen | On, Off | On | Show the logo at power-up |
| `disp.home` | Home screen | Dashboard, Overview, Spectrum, Diagnosis, Acoustic | Dashboard | First live screen shown after power-up |
:::

## Display ▸ Live views

One switch per live screen after the Dashboard.

::: table tab-set-15 class=small widths=15,17,27,12,29
Settings of Display ▸ Live views.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `view.overview` | Overview | On, Off | On | Live screen: velocity, ISO zone, acceleration, RPM |
| `view.wave` | Waveform | On, Off | On | Live screen: time signal of the selected sensor |
| `view.spectrum` | Spectrum | On, Off | On | Live screen: vibration spectrum with 1X markers |
| `view.envelope` | Envelope | On, Off | On | Live screen: envelope spectrum with bearing markers |
| `view.orders` | Orders | On, Off | On | Live screen: bar chart of 0.5X to 10X |
| `view.axes` | Axes | On, Off | On | Live screen: velocity per axis, radial and axial |
| `view.iso` | ISO severity | On, Off | On | Live screen: ISO 10816 severity gauge |
| `view.diag` | Diagnosis | On, Off | On | Live screen: fault findings (while Automatic Diagnostic runs) |
| `view.acoustic` | Acoustic | On, Off | On | Live screen: sound level and octave bands |
| `view.micspec` | Mic spectrum | On, Off | On | Live screen: audio spectrum with peak markers |
| `view.waterfall` | Waterfall | On, Off | On | Live screen: scrolling spectrogram |
| `view.trend` | Trend | On, Off | On | Live screen: session history of velocity and dB(A) |
| `view.environ` | Environment | On, Off | On | Live screen: temperature, humidity, pressure |
| `view.level` | Level | On, Off | On | Live screen: bubble level for mounting the sensor |
| `view.system` | System | On, Off | On | Live screen: battery, Bluetooth, uptime, firmware |
| `view.bands` | Bands | On, Off | On | Live screen: six-band method, velocity per band of orders |
| `view.peaks` | Peaks | On, Off | On | Live screen: strongest spectral peaks (Hz, order, mm/s) |
:::

## Units

Menu **Units**. The dashboard has unit settings of its own.

::: table tab-set-16 class=small widths=15,17,27,12,29
Settings of Units.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `units.vel` | Velocity | mm/s, in/s | mm/s | Unit for vibration velocity |
| `units.acc` | Acceleration | g, m/s2 | g | Unit for acceleration |
| `units.freq` | Frequency | Hz, CPM, Orders | Hz | Frequency axis: Hz, cycles per minute or orders of shaft speed |
| `units.temp` | Temperature | C, F | C | Unit for temperature |
:::

## Input

Menu **Input**: the knob.

::: table tab-set-17 class=small widths=15,17,27,12,29
Settings of Input.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `enc.rev` | Reverse | On, Off | Off | Swap the knob's turning direction |
| `enc.steps` | Steps/detent | 1, 2, 4 | 4 | Quadrature edges per click (KY-040: 4) *(advanced)* |
| `enc.accel` | Acceleration | On, Off | On | Bigger steps when the knob is turned quickly |
| `enc.long` | Long press | 300 to 2000 ms | 600 ms | Hold time that counts as a long press *(advanced)* |
:::

## Connectivity

Menu **Connectivity**.

::: table tab-set-18 class=small widths=15,17,27,12,29
Settings of Connectivity.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `ble.en` | Bluetooth | On, Off | On | Bluetooth LE link to the dashboard *(restart)* |
| `ble.name` | BLE name | text, up to 15 characters | empty | Advertised name (empty = MachineMedic-XXXX from the chip ID) *(restart)* |
| `ble.live` | Live rate | 200 to 5000 ms | 1000 ms | Interval of live status updates to the dashboard *(advanced)* |
:::

## Power

Menu **Power**.

::: table tab-set-19 class=small widths=15,17,27,12,29
Settings of Power.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `pwr.sleep` | Auto sleep | 0 to 240 min | 10 min | Deep sleep after this long without input (0 = never) |
| `pwr.led` | Power LED | On, Off | On | Green power LED on the Nano (off saves battery) |
| `pwr.cutoff` | Cut-off | 3.00 to 3.70 V | 3.40 V | Battery voltage at which settings are saved and it sleeps *(advanced)* |
| `pwr.chgdet` | Charge pins | On, Off | Off | TP4056 CHRG/STDBY wired to D6/D7: show the charging state *(advanced)* |
| `led.status` | Status LED | On, Off | On | RGB LED shows health, alarms and activity |
:::

## Calibration

The constants the calibration wizards store (Calibration ▸ Advanced).

::: table tab-set-20 class=small widths=15,17,27,12,29
Settings of Calibration.

| Key | Label | Range or options | Default | What it does |
|---|---|---|---|---|
| `cal.ax.ox` | ADXL offs X | -2.0000 to 2.0000 g | 0.0000 g | ADXL345 X offset, subtracted from the readings *(advanced)* |
| `cal.ax.oy` | ADXL offs Y | -2.0000 to 2.0000 g | 0.0000 g | ADXL345 Y offset, subtracted from the readings *(advanced)* |
| `cal.ax.oz` | ADXL offs Z | -2.0000 to 2.0000 g | 0.0000 g | ADXL345 Z offset, subtracted from the readings *(advanced)* |
| `cal.ax.gx` | ADXL gain X | 0.5000 to 2.0000 | 1.0000 | ADXL345 X gain, applied after the offset *(advanced)* |
| `cal.ax.gy` | ADXL gain Y | 0.5000 to 2.0000 | 1.0000 | ADXL345 Y gain, applied after the offset *(advanced)* |
| `cal.ax.gz` | ADXL gain Z | 0.5000 to 2.0000 | 1.0000 | ADXL345 Z gain, applied after the offset *(advanced)* |
| `cal.imu.ox` | IMU offs X | -2.0000 to 2.0000 g | 0.0000 g | Onboard IMU X offset, subtracted from the readings *(advanced)* |
| `cal.imu.oy` | IMU offs Y | -2.0000 to 2.0000 g | 0.0000 g | Onboard IMU Y offset, subtracted from the readings *(advanced)* |
| `cal.imu.oz` | IMU offs Z | -2.0000 to 2.0000 g | 0.0000 g | Onboard IMU Z offset, subtracted from the readings *(advanced)* |
| `cal.xmic.db` | Ext mic cal | 60.0 to 160.0 dB | 118.5 dB | dB SPL = dBFS + this at gain x4 (set by the SPL wizard) *(advanced)* |
| `cal.pdm.db` | PDM mic cal | 60.0 to 180.0 dB | 130.0 dB | dB SPL = dBFS + this at the calibration gain *(advanced)* |
| `cal.batt` | Batt divider | 1.500 to 3.000 | 2.000 | Battery divider ratio; trim to match a voltmeter *(advanced)* |
:::
