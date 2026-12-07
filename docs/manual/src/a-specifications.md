# Specifications {#app-specs}

::: lead
The technical data of the instrument with firmware 1.4.0. Values marked as estimates come from data sheets and
have not been verified on a test bench.
:::

## Measurement {#sec-spec-meas}

::: table tab-spec-meas widths=28,72
Measurement specifications.

| Item | Value |
|---|---|
| **Main accelerometer** | ADXL345 on a KS0012 module, three axes, I²C; 3.9 mg per count in every range; ranges ±2, ±4, ±8, ±16 g (default ±16 g) |
| **Accelerometer sample rate** | 100, 200, 400, **800** (default), 1,600 (experimental) Hz; 3,200 Hz with an SPI board and the OLED display |
| **Vibration bandwidth** | 0.45 × sample rate: **360 Hz** at 800 Hz |
| **Capture length** | 1,024, **2,048** or 4,096 samples per axis; 2,048 at 800 Hz = 2.56 s, resolution 0.39 Hz |
| **Accelerometer noise** | About 6 mg RMS on X and Y, 9 mg RMS on Z, over 400 Hz (data sheet) |
| **Velocity band** | 10 to 1,000 Hz by default, limited to the bandwidth; both edges adjustable |
| **Onboard accelerometer** | LSM9DS1 (Rev1) or BMI270 (Rev2); ±2 to ±16 g; nominally 119 to 952 Hz (Rev1) or 100 to 800 Hz (Rev2); 256 to 1,024 samples |
| **External microphone** | KY-037-type module, read by the 12-bit converter of the processor; 8, 16, 20, **32** or 40 kHz; 2,048 to 12,288 samples |
| **Onboard microphone** | MP34DT05 or MP34DT06 PDM microphone; **16** or 41.667 kHz; software gain −20 to +20 dB |
| **Audio memory** | 12,288 samples shared by both microphones; the external microphone gets at most 8,192 while both record |
| **Environment** | Temperature, relative humidity, barometric pressure (sensors on the Nano) |
:::

## Analysis {#sec-spec-analysis}

::: table tab-spec-analysis widths=28,72
Analysis specifications.

| Item | Value |
|---|---|
| **Windows** | Hann (default), Hamming, Blackman, flat-top, rectangular |
| **Averaging** | 1 to 16 spectra; linear, peak hold or exponential |
| **Vibration results** | Overall velocity and ISO zone; acceleration RMS, peak and peak-to-peak; crest factor, kurtosis, skewness; displacement; high-frequency RMS; orders 0.5X to 10X; peak list; six bands; envelope spectrum with bearing defect lines; running speed with confidence |
| **ISO classes** | ISO 10816-1 classes I to IV; ISO 10816-3 groups 1 and 2, rigid and flexible |
| **Bearing library** | 18 deep-groove ball bearings (6000 to 6002, 6200 to 6208, 6300, 6302 to 6306) and custom geometry |
| **Acoustic results** | dB SPL, dB(A), peak level, nine octave bands 63 Hz to 16 kHz, spectrum, envelope, kurtosis, crest factor, centroid, flatness, roll-off, hum, tonality, squeal and cavitation indices |
| **Automatic Diagnostic** | 16 fault rules with sensor fusion, confidence and severity per finding, health score, baseline anomaly, alarms |
| **Machine profiles** | 4, each with settings, thresholds, a baseline and a bump-test result |
| **Trend log** | 1,536 records of 32 bytes in flash, as a ring |
:::

## Device {#sec-spec-device}

::: table tab-spec-device widths=28,72
Device specifications.

| Item | Value |
|---|---|
| **Processor** | nRF52840 at 64 MHz on an Arduino Nano 33 BLE Sense, Rev1 or Rev2; 1 MB flash, 256 KB RAM |
| **Firmware size** | About 636,000 bytes of flash; 218,664 bytes of static RAM |
| **Display** | 1.44-inch colour TFT, ST7735S, 128 × 128 pixels, SPI; or 1.3-inch monochrome OLED, SH1106 or SSD1306, 128 × 64 pixels, I²C |
| **Control** | KY-040 rotary encoder with push button |
| **Live screens** | 18 |
| **Settings** | 134 |
| **Wireless** | Bluetooth LE with the Nordic UART Service, Battery Service and Device Information; name `MachineMedic-XXXX` |
| **Wired** | USB serial port (CDC) on the Nano's micro-USB socket |
| **Indicators** | RGB status LED; optional passive buzzer on D5 |
| **Battery** | One lithium-ion cell, 1,200 mAh; TP4056 charger with protection, USB-C, 1 A |
| **Consumption** | About 35 mA with the TFT, 25 mA with the OLED (estimates) |
| **Endurance** | About 29 hours of recording with the TFT, 40 hours with the OLED (estimates) |
| **Supply levels** | 3.3 V throughout; no part of the device may receive 5 V |
| **Enclosure** | 3D-printed, 70.9 × 70.9 mm footprint, 55 mm high plus a 5 mm cover; captive M5 nut |
:::

## Dashboard {#sec-spec-dash}

::: table tab-spec-dash widths=28,72
Software specifications.

| Item | Value |
|---|---|
| **MachineMedic Desktop** | Version 1.4.0; Windows 10 or 11, 64-bit; one file, no installation; USB, Bluetooth LE (Bluetooth 4.0 or newer adapter) and a built-in simulator |
| **Command line tool** | Python 3.10 or newer; pyserial for USB, bleak for Bluetooth |
| **Raw streaming** | Up to four sensors at once (firmware 1.3.0 or newer); full rate on USB; about 6 kB/s shared on Bluetooth |
| **Exports** | CSV, WAV, NumPy `.npz`, PNG; settings as a file; the trend log as CSV |
:::

## Limits to keep in mind {#sec-spec-limits}

* The accelerometer cannot see the kilohertz range in which bearings and gears ring. Those faults rely on the
  microphones and on the accelerometer's envelope band of 150 to 360 Hz.
* There is no phase reference.
* Absolute sound levels need a microphone calibration. Vibration amplitudes need a rigid mounting and, for
  the best accuracy, a gain calibration.
* One capture measures one point. Judge a machine by all its bearings and directions.
* The ISO limits are guidance, and the device is not rated for explosive atmospheres or wet environments.
