// =============================================================================
//  MachineMedic - hardware test 08: battery path, divider and charge status
//
//  Power path (Rev2 board, see hardware/README.md):
//    cell -> TP4056 B+/B- ; TP4056 OUT+ -> slide switch -> VBAT_SW
//    VBAT_SW -> Schottky (SS14/1N5817, anode at VBAT_SW, stripe towards VIN) -> VIN
//    TP4056 OUT- -> Nano GND (system ground)
//    VBAT_SW -[100k]- A6 -[100k]- GND, 100 nF A6 -> GND   (MM_BATT_DIVIDER = 2.0)
//  Optional charge status (each through a Schottky, cathode at the TP4056 pad):
//    TP4056 CHRG (pin 7) -> D6, STDBY (pin 6) -> D7, read with INPUT_PULLUP
//
//  This stand-alone sketch may use analogRead() (the firmware does not - it
//  owns the SAADC through registers). A6 is read against the internal 2.4 V
//  range so the result does not depend on the 3V3 rail.
//
//  What it shows every second: A6 voltage, battery voltage, rough charge %,
//  remaining runtime at ~25 mA, Nano USB present, TP4056 charge state - and
//  warnings for the classic wiring faults. The RGB LED shows the state too, so
//  you can test on battery alone (USB unplugged):
//    green = >= 3.7 V   yellow = 3.4-3.7 V   red = < 3.4 V (firmware cut-off)
//    short red flash = switch OFF / no battery   magenta = > 4.3 V (fault!)
//    followed by blue = charging, cyan = charged (only if D6/D7 are wired)
//
//  PASS when: switch ON -> VBAT equals your multimeter reading at TP4056 OUT+
//  within ~2 %; switch OFF -> "switch OFF / no battery"; on battery alone the
//  board starts and the LED blinks; with USB in the Nano and the switch ON the
//  voltage does NOT creep up above 4.2 V (that would mean a missing diode).
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2, core arduino:mbed_nano
//  Usage : Serial Monitor 115200 baud (or no computer: watch the RGB LED).
//  Docs  : docs/bring-up.md (step 10; step 2 checks the power path without the Nano)
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <math.h>
#include <stdarg.h>
#include "nrf.h"

static const uint8_t PIN_BATT = A6;          // MM_PIN_BATT   (P0.28 = AIN4)
static const uint8_t PIN_CHRG = D6;          // MM_PIN_CHG_STAT (TP4056 CHRG, active LOW)
static const uint8_t PIN_STDBY = D7;         // MM_PIN_CHG_DONE (TP4056 STDBY, active LOW)
static const float DIVIDER = 2.0f;           // MM_BATT_DIVIDER (100k / 100k)
static const float PRESENT_MIN_V = 2.50f;    // MM_BATT_PRESENT_MIN_V
static const float CUTOFF_V = 3.40f;         // firmware default pwr.cutoff
static const float FULL_RUNTIME_H = 40.0f;   // ~1200 mAh at ~25 mA (hardware/README.md)

// Rough resting-voltage -> charge table for a 1S Li-ion at ~25 mA load.
// Uncalibrated: good to ~10 %, only meant as a plausibility check.
static const float kV[] = {3.40f, 3.61f, 3.67f, 3.71f, 3.75f, 3.79f, 3.85f, 3.92f, 4.00f, 4.10f, 4.20f};
static const uint8_t kPct[] = {0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100};

static void say(const char* fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

static uint8_t percent(float v) {
  if (v <= kV[0]) return 0;
  for (size_t i = 1; i < sizeof(kV) / sizeof(kV[0]); i++) {
    if (v < kV[i]) {
      return (uint8_t)(kPct[i - 1] + (kPct[i] - kPct[i - 1]) * (v - kV[i - 1]) / (kV[i] - kV[i - 1]));
    }
  }
  return 100;
}

static void rgb(bool r, bool g, bool b) {          // the RGB LED is active LOW
  digitalWrite(LEDR, r ? LOW : HIGH);
  digitalWrite(LEDG, g ? LOW : HIGH);
  digitalWrite(LEDB, b ? LOW : HIGH);
}

static bool usbPresent() {
  return (NRF_POWER->USBREGSTATUS & POWER_USBREGSTATUS_VBUSDETECT_Msk) != 0;
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) {}
  pinMode(LEDR, OUTPUT);
  pinMode(LEDG, OUTPUT);
  pinMode(LEDB, OUTPUT);
  rgb(false, false, false);
  pinMode(PIN_CHRG, INPUT_PULLUP);
  pinMode(PIN_STDBY, INPUT_PULLUP);

  analogReadResolution(12);
  analogReference(AR_INTERNAL2V4);                 // 0.6 V reference x 1/4 -> 0..2.4 V
  analogAcquisitionTime(AT_40_US);                 // 50 kOhm source (100k || 100k)

  say("\n==================== MachineMedic battery test ====================\n"
      "Measure the cell with a multimeter at TP4056 OUT+ / OUT- and compare.\n"
      "Toggle the slide switch, plug/unplug the TP4056 USB-C charger, then try\n"
      "the board on battery alone (USB unplugged: watch the RGB LED).\n\n");
}

void loop() {
  static uint32_t last = 0;
  if (millis() - last < 1000) return;
  last = millis();

  uint32_t sum = 0;
  for (int i = 0; i < 16; i++) sum += (uint32_t)analogRead(PIN_BATT);
  const float raw = (float)sum / 16.0f;
  const float a6 = raw * 2.4f / 4095.0f;
  const float vbat = a6 * DIVIDER;

  const bool chrg = digitalRead(PIN_CHRG) == LOW;
  const bool stdby = digitalRead(PIN_STDBY) == LOW;
  const char* chg = "not detected (no charger, or D6/D7 not wired)";
  if (chrg && !stdby) chg = "CHARGING (CHRG low)";
  if (!chrg && stdby) chg = "CHARGED (STDBY low)";
  if (chrg && stdby) chg = "both LOW - no charger input, or a wiring fault";
  const bool usb = usbPresent();

  const bool present = vbat >= PRESENT_MIN_V;
  const uint8_t pct = present ? percent(vbat) : 0;
  say("A6 %.3f V (raw %4.0f)  VBAT %.3f V", a6, raw, vbat);
  if (present) {
    say("  ~%3u %%  ~%4.1f h left @25 mA", pct, FULL_RUNTIME_H * pct / 100.0f);
  } else {
    say("  switch OFF / no battery          ");
  }
  say("  | Nano USB %s | TP4056: %s\n", usb ? "yes" : "no ", chg);

  // ---- classic faults ------------------------------------------------------
  if (raw > 3950.0f) {
    say("  [FAIL] A6 at full scale: the lower 100k (A6 -> GND) is missing or VBAT_SW\n"
        "         is wired straight to A6. Never put more than 3.3 V on A6!\n");
  } else if (vbat > 4.30f) {
    say("  [FAIL] VBAT above 4.3 V. Either the divider is not 100k/100k, or the cell\n"
        "         is being charged through VIN by the Nano's USB: is the Schottky\n"
        "         fitted, anode at VBAT_SW and stripe (cathode) towards VIN?\n");
  } else if (present && vbat < CUTOFF_V) {
    say("  [WARN] Below the firmware cut-off (%.2f V): charge the cell.\n", CUTOFF_V);
  }
  if (!present && !usb) {
    // cannot normally happen: we are running, so power comes from somewhere
    say("  [INFO] Running without USB but A6 reads no battery: the divider is not\n"
        "         connected to VBAT_SW (it must sit BEFORE the diode).\n");
  }

  // ---- LED code ------------------------------------------------------------
  if (!present) {
    rgb(true, false, false);
    delay(40);
  } else if (vbat > 4.30f) {
    rgb(true, false, true);
    delay(300);
  } else if (vbat >= 3.7f) {
    rgb(false, true, false);
    delay(200);
  } else if (vbat >= CUTOFF_V) {
    rgb(true, true, false);
    delay(200);
  } else {
    rgb(true, false, false);
    delay(200);
  }
  rgb(false, false, false);
  if (chrg != stdby) {                             // exactly one active: valid status
    delay(150);
    rgb(false, chrg ? false : true, true);         // blue = charging, cyan = charged
    delay(200);
    rgb(false, false, false);
  }
}
