// =============================================================================
//  MachineMedic - BoardConfig.h
//  Pin map, hardware constants and RAM budget.  SINGLE SOURCE OF TRUTH for the
//  wiring: hardware/wiring-diagram.svg, hardware/README.md and docs must match.
//
//  Target: Arduino Nano 33 BLE Sense (Rev1: LSM9DS1/HTS221/LPS22HB,
//          Rev2: BMI270+BMM150/HS3003/LPS22HB) - nRF52840 @ 64 MHz,
//          Arduino "mbed_nano" core.  ALL I/O IS 3.3 V ONLY (not 5 V tolerant).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>

// -----------------------------------------------------------------------------
//  Rotary encoder module (KY-040 style: CLK, DT, SW, +, GND)  -> powered at 3V3
// -----------------------------------------------------------------------------
#define MM_PIN_ENC_A          D2      // KY-040 "CLK"  (P1.11)
#define MM_PIN_ENC_B          D3      // KY-040 "DT"   (P1.12)
#define MM_PIN_ENC_SW         D4      // KY-040 "SW"   (P1.15) active LOW, INPUT_PULLUP

// -----------------------------------------------------------------------------
//  ADXL345 accelerometer - mounted on the measuring nut (Z = perpendicular to
//  the mounting face).
//  Keyestudio KS0012 (5-pin header "3.3V SDA SCL GND +5V"): I2C ONLY
//    module "3.3V" -> Nano 3V3, "SDA" -> A4, "SCL" -> A5, "GND" -> GND,
//    "+5V" -> not connected.  Address 0x53 (SDO strapped to GND on the board).
//    Shares the bus with the OLED; ADI recommends ODR <= 800 Hz at 400 kHz I2C
//    (1600 Hz offered as "experimental", overruns are detected).
//  8-pin GY-291-type boards (GND VCC CS INT1 INT2 SDO SDA SCL) may instead use
//    4-wire SPI (mode 3, <= 5 MHz, up to 3200 Hz ODR):
//    D13 SCK -> "SCL", D11 COPI -> "SDA", D12 CIPO <- "SDO", D10 -> "CS".
//  Bus selection: Settings "adxl.bus" = Auto (I2C 0x53/0x1D first, then SPI),
//  I2C or SPI.  The FIFO is polled (no interrupt pins on the KS0012).
// -----------------------------------------------------------------------------
#define MM_PIN_ADXL_CS        D10     // P1.02  (SPI variant only)
#define MM_PIN_ADXL_INT1      D9      // P0.27  (SPI/8-pin variant only, optional)
#define MM_PIN_ADXL_INT2      D8      // P0.21  (unused)
#define MM_ADXL_SPI_HZ        5000000UL
#define MM_ADXL_I2C_ADDR_A    0x53
#define MM_ADXL_I2C_ADDR_B    0x1D
#define MM_ADXL_I2C_MAX_ODR   1600    // Hz; >800 Hz on I2C is experimental

// -----------------------------------------------------------------------------
//  Display: one of
//  * 1.44" 128x128 colour TFT, ST7735S, SPI (the "Nokia 5110" footprint module:
//    RST CE DC DIN CLK VCC BL GND) - the default build.  Write-only, so it
//    cannot be detected: it is used when Settings "disp.driver" selects a TFT
//    variant, or when no OLED answers on I2C.  It takes the SPI pins, so the
//    ADXL345 must be wired for I2C (the 5-pin KS0012 always is).
//  * 1.3" 128x64 OLED, I2C (SH1106 default, SSD1306 selectable) on Wire: A4 SDA, A5 SCL
// -----------------------------------------------------------------------------
#define MM_PIN_TFT_CS         D10     // P1.02  TFT "CE"
#define MM_PIN_TFT_DC         D9      // P0.27  TFT "DC"  (data / command)
#define MM_PIN_TFT_RST        D8      // P0.21  TFT "RST"
#define MM_PIN_TFT_BL         A3      // P0.29  TFT "BL"  backlight, PWM = brightness
//      D13 SCK -> TFT "CLK", D11 COPI -> TFT "DIN"; D12 (CIPO) stays free
#define MM_TFT_SPI_HZ         8000000UL
#define MM_OLED_I2C_ADDR      0x3C    // 7-bit
#define MM_I2C_CLOCK_HZ       400000UL

// -----------------------------------------------------------------------------
//  External microphone: a KY-037-type sound sensor module (electret capsule
//  biased on the module, LM393 comparator for its unused DO pin), read by the
//  nRF52840 SAADC in DIFFERENTIAL mode with internal gain (no op-amp needed):
//    3V3 -[100R]- MICVCC (10uF ELECTROLYTIC/TANTALUM to GND) -> module "+"
//    module "G" -> GND ; module "DO" not connected
//    module "AO" = TIP -[1uF FILM]- X -[1k]- A0 ; A0 -[100k]- MID ; A0 -[1n C0G]- MID
//    MID = 3V3 -[47k]- MID -[47k]- GND, 10uF ELECTROLYTIC/TANTALUM to GND ; MID -> A1
//    TIP -[100k]- A2 (100nF to GND)  = module sense (AO DC level)
//  NO X5R/X7R ceramics in the audio path: they are piezoelectric (microphonic)
//  and this device is bolted to a vibrating machine.  The 100R/10uF keep
//  radio supply noise off the module (it draws a few mA, so not more than
//  100R).  The 1n with the 1k and the module's own bias resistor is the
//  anti-alias pole (~14 kHz for a 10k bias resistor).
// -----------------------------------------------------------------------------
#define MM_PIN_XMIC_SIG       A0      // P0.04 = AIN2  (SAADC PSELP)
#define MM_PIN_XMIC_REF       A1      // P0.05 = AIN3  (SAADC PSELN)
#define MM_PIN_XMIC_BIAS      A2      // P0.30 = AIN6  (bias sense, single-ended)
#define MM_AIN_XMIC_SIG       2
#define MM_AIN_XMIC_REF       3
#define MM_AIN_XMIC_BIAS      6
#define MM_XMIC_BIAS_SENSE_DIV 1.0f   // A2 sees the AO voltage through 100k (no divider)
#define MM_XMIC_PLUG_MIN_V    0.30f   // below -> module not connected (nothing pulls TIP up)
#define MM_XMIC_PLUG_MAX_V    3.25f   // above -> AO at the rail: no capsule current / fault
#define MM_XMIC_SENS_DBV_PA   (-44.0f)// typical electret sensitivity (default calibration)

// -----------------------------------------------------------------------------
//  Battery: 1200 mAh 1S Li-ion, TP4056 USB-C charger (with DW01A protection)
//  TP4056 OUT+ -> slide switch -> VBAT_SW -> Schottky (anode at VBAT_SW) -> VIN
//  The Schottky is MANDATORY: the Nano's own USB feeds its VIN pin (~4.7 V)
//  through an onboard diode and would otherwise charge the cell uncontrolled.
//  TP4056 OUT- -> Nano GND (OUT- is behind the protection FETs, not B-).
//  Rev2 (MP2322 regulator) runs from 1S Li-ion on VIN; Rev1 (MPM3610, starts
//  at ~3.9 V) needs a 5 V boost module between VBAT_SW and VIN instead.
//  VBAT_SW -[100k]- A6 -[100k]- GND, 100 nF A6->GND (sense BEFORE the diode)
// -----------------------------------------------------------------------------
#define MM_PIN_BATT           A6      // P0.28 = AIN4
#define MM_AIN_BATT           4
#define MM_BATT_DIVIDER       2.0f    // (Rtop+Rbot)/Rbot - fine-tuned by calibration
#define MM_BATT_PRESENT_MIN_V 2.50f   // below -> switch OFF / no battery (USB powered)

// -----------------------------------------------------------------------------
//  Optional extras (firmware ignores them unless enabled in Settings)
// -----------------------------------------------------------------------------
#define MM_PIN_CHG_STAT       D6      // TP4056 CHRG  (pin 7) via Schottky, active LOW
#define MM_PIN_CHG_DONE       D7      // TP4056 STDBY (pin 6) via Schottky, active LOW
#define MM_PIN_BUZZER         D5      // passive piezo buzzer (PWM), optional
// Free for your own extensions: D0, D1, D12, A7 (and A3 with the OLED)

// -----------------------------------------------------------------------------
//  On-board resources (fixed by the board, from the mbed_nano variant)
//    LEDR/LEDG/LEDB  RGB status LED (active LOW)      LED_PWR  green power LED
//    LED_BUILTIN (D13) - shares SCK, flickers during SPI traffic (harmless)
//    Wire1           internal I2C: IMU, HTS221/HS3003, LPS22HB, APDS9960
//    PDM             MP34DT05/06 digital microphone
//    PIN_ENABLE_SENSORS_3V3 (P0.22), PIN_ENABLE_I2C_PULLUP (P1.00)
// -----------------------------------------------------------------------------

// -----------------------------------------------------------------------------
//  Buffer sizes, RAM budget and flash layout live in Limits.h (Arduino-free)
// -----------------------------------------------------------------------------
#include "Limits.h"

// -----------------------------------------------------------------------------
//  Timing
// -----------------------------------------------------------------------------
#define MM_LOOP_MAX_GAP_MS    5       // acquisition service() deadline while capturing
#define MM_UI_PARTIAL_MIN_MS  120     // min interval between partial OLED updates in capture
#define MM_BATT_PERIOD_MS     2000
#define MM_SETTINGS_SAVE_DELAY_MS 3000 // debounce before writing settings to flash
