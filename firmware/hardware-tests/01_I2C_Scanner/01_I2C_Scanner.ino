// =============================================================================
//  MachineMedic - hardware test 01: I2C scanner (both buses)
//
//  Wire  (A4 = SDA, A5 = SCL) is the EXTERNAL bus. Expected devices:
//    0x53 (or 0x1D)  ADXL345 - Keyestudio KS0012 has SDO tied to GND -> 0x53
//    0x3C (or 0x3D)  1.3" OLED, SH1106 or SSD1306 - only with the OLED display;
//                    the default 1.44" TFT is on SPI and does not show here
//  Before each scan the idle level of SDA/SCL is tested with the nRF52840's
//  internal pull resistors: this finds swapped/missing wires, a line shorted
//  to GND and missing pull-ups (the OLED and KS0012 modules carry 4.7 kOhm).
//
//  Wire1 is the INTERNAL sensor bus of the Nano 33 BLE Sense. The IMU found
//  there tells you the board revision:
//    BMI270 @ 0x68 (CHIP_ID 0x24)    -> Rev2 (MP2322 regulator, runs from 1S Li-ion)
//    LSM9DS1 @ 0x6B (WHO_AM_I 0x68)  -> Rev1 (MPM3610: needs the 5 V boost option)
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2, core arduino:mbed_nano
//  Usage : Serial Monitor 115200 baud. Re-scans every 5 s, or send any key.
//  Docs  : docs/bring-up.md (steps 1 and 3), hardware/wiring-diagram.svg
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <Wire.h>
#include <stdarg.h>
#include "nrf_gpio.h"

// ---- types: declared before any function, because the Arduino builder inserts
//      its auto-generated prototypes in front of the first function definition.
enum LineState { LINE_OK = 0, LINE_WEAK_PULLUP, LINE_STUCK_LOW };

struct KnownDev {
  uint8_t addr;
  const char* name;
  uint8_t idReg;      // register holding a fixed ID, 0xFF = no simple ID check
  uint8_t idVal;
};

struct BusReport {
  uint8_t count;
  bool oled, adxl, adxlId;
  bool bmi270, lsm9ds1;
};

// ---- address book ----------------------------------------------------------------
static const KnownDev kExternal[] = {
  {0x3C, "OLED SH1106/SSD1306 (address jumper 0x78)", 0xFF, 0x00},
  {0x3D, "OLED SH1106/SSD1306 (address jumper 0x7A)", 0xFF, 0x00},
  {0x53, "ADXL345 (SDO = GND, e.g. Keyestudio KS0012)", 0x00, 0xE5},
  {0x1D, "ADXL345 (SDO = VCC)", 0x00, 0xE5},
};

static const KnownDev kInternal[] = {
  {0x10, "BMM150 magnetometer (Rev2)", 0xFF, 0x00},  // ID only readable after power-up
  {0x1E, "LSM9DS1 magnetometer (Rev1)", 0x0F, 0x3D},
  {0x39, "APDS9960 gesture/light/colour", 0x92, 0xAB},
  {0x44, "HS3003 humidity + temperature (Rev2)", 0xFF, 0x00},
  {0x5C, "LPS22HB pressure", 0x0F, 0xB1},
  {0x5F, "HTS221 humidity + temperature (Rev1)", 0x0F, 0xBC},
  {0x60, "ATECC608A crypto (Rev1, usually asleep)", 0xFF, 0x00},
  {0x68, "BMI270 accel + gyro (Rev2)", 0x00, 0x24},
  {0x6B, "LSM9DS1 accel + gyro (Rev1)", 0x0F, 0x68},
};

static bool g_wireStarted = false;

// ---- small printf helper (the mbed core has no Serial.printf) ----------------------
static void say(const char* fmt, ...) {
  char buf[192];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

// ---- register helpers ---------------------------------------------------------------
static bool readReg(TwoWire& bus, uint8_t addr, uint8_t reg, uint8_t& val) {
  bus.beginTransmission(addr);
  bus.write(reg);
  if (bus.endTransmission(false) != 0) return false;      // repeated start
  if (bus.requestFrom(addr, (size_t)1) != 1) return false;
  int v = bus.read();
  if (v < 0) return false;
  val = (uint8_t)v;
  return true;
}

static const KnownDev* lookup(const KnownDev* table, size_t n, uint8_t addr) {
  for (size_t i = 0; i < n; i++) {
    if (table[i].addr == addr) return &table[i];
  }
  return nullptr;
}

// ---- line diagnostics -----------------------------------------------------------------
// The nRF52840 internal pulls are ~13 kOhm. With the internal pull-DOWN on, a
// line still reads HIGH only if an external pull-up of about 5 kOhm or less is
// present. With the internal pull-UP on, a line that reads LOW is shorted to
// GND or held low by a stuck slave. An idle TWI peripheral releases both lines,
// so the test also works while Wire is running.

// Exactly what the core's nrfx TWI driver writes to PIN_CNF (0x60C): input
// connected, internal pull-up, drive S0D1 (open drain). Restoring it keeps
// Wire working after the test.
static void restoreTwiPin(uint32_t pin) {
  nrf_gpio_cfg(pin, NRF_GPIO_PIN_DIR_INPUT, NRF_GPIO_PIN_INPUT_CONNECT, NRF_GPIO_PIN_PULLUP,
               NRF_GPIO_PIN_S0D1, NRF_GPIO_PIN_NOSENSE);
}

static LineState checkLine(uint8_t arduinoPin) {
  const uint32_t pin = (uint32_t)digitalPinToPinName(arduinoPin);
  nrf_gpio_cfg_input(pin, NRF_GPIO_PIN_PULLUP);
  delayMicroseconds(200);
  const bool highWithPullup = nrf_gpio_pin_read(pin);
  nrf_gpio_cfg_input(pin, NRF_GPIO_PIN_PULLDOWN);
  delayMicroseconds(200);
  const bool highWithPulldown = nrf_gpio_pin_read(pin);
  restoreTwiPin(pin);
  if (!highWithPullup) return LINE_STUCK_LOW;
  if (!highWithPulldown) return LINE_WEAK_PULLUP;
  return LINE_OK;
}

// Classic I2C bus recovery: a slave interrupted mid-byte (e.g. the reset button
// was pressed during a transfer) keeps SDA low until it has clocked out its
// byte. Nine SCL pulses followed by a STOP release it. Only done before Wire is
// started: once enabled, the TWI peripheral owns the pins.
static void recoverBus(uint8_t sdaPin, uint8_t sclPin) {
  const uint32_t sda = (uint32_t)digitalPinToPinName(sdaPin);
  const uint32_t scl = (uint32_t)digitalPinToPinName(sclPin);
  nrf_gpio_cfg_input(sda, NRF_GPIO_PIN_PULLUP);
  for (int i = 0; i < 9; i++) {
    nrf_gpio_pin_clear(scl);
    nrf_gpio_cfg_output(scl);                       // SCL low
    delayMicroseconds(5);
    nrf_gpio_cfg_input(scl, NRF_GPIO_PIN_PULLUP);   // release, pulled high
    delayMicroseconds(5);
  }
  nrf_gpio_pin_clear(sda);                          // STOP: SDA low -> high, SCL high
  nrf_gpio_cfg_output(sda);
  delayMicroseconds(5);
  nrf_gpio_cfg_input(sda, NRF_GPIO_PIN_PULLUP);
  delayMicroseconds(5);
  restoreTwiPin(sda);
  restoreTwiPin(scl);
}

static const char* lineText(LineState s) {
  switch (s) {
    case LINE_OK:          return "OK (idles HIGH, external pull-up present)";
    case LINE_WEAK_PULLUP: return "no or weak (>= 10k) external pull-up";
    default:               return "STUCK LOW (short to GND, swapped wire or stuck device)";
  }
}

// Returns true if both lines look usable.
static bool diagnoseExternalLines() {
  LineState sda = checkLine(A4);
  LineState scl = checkLine(A5);
  if (sda == LINE_STUCK_LOW && scl != LINE_STUCK_LOW && !g_wireStarted) {
    say("  SDA stuck low - trying bus recovery (9 clocks + STOP)...\n");
    recoverBus(A4, A5);
    sda = checkLine(A4);
  }
  say("  SDA (A4): %s\n", lineText(sda));
  say("  SCL (A5): %s\n", lineText(scl));
  if (sda == LINE_STUCK_LOW || scl == LINE_STUCK_LOW) {
    say("  [FAIL] A bus line is held LOW. Unplug USB (power-cycle), then check\n"
        "         that no module has VCC/GND swapped and SDA/SCL are not on GND;\n"
        "         unplug the modules one by one to find the culprit.\n");
    return false;
  }
  if (sda == LINE_WEAK_PULLUP || scl == LINE_WEAK_PULLUP) {
    say("  [WARN] No strong external pull-up found. Normal if only a module with\n"
        "         10k pull-ups is connected; if devices are missing below, check\n"
        "         that the OLED VCC and KS0012 '3.3V' pins get 3V3, or add 4.7k\n"
        "         from A4 and A5 to 3V3.\n");
  }
  return true;
}

// ---- scanning -------------------------------------------------------------------------
static void scanBus(TwoWire& bus, const char* title, const KnownDev* table, size_t n,
                    BusReport& rep) {
  say("%s\n", title);
  for (uint8_t addr = 0x08; addr <= 0x77; addr++) {
    bus.beginTransmission(addr);
    if (bus.endTransmission() != 0) continue;          // NACK -> nothing there
    rep.count++;
    const KnownDev* k = lookup(table, n, addr);
    char idText[48] = "";
    bool idOk = false;
    if (k && k->idReg != 0xFF) {
      uint8_t v = 0;
      if (readReg(bus, addr, k->idReg, v)) {
        idOk = (v == k->idVal);
        snprintf(idText, sizeof(idText), "  ID reg 0x%02X = 0x%02X %s", k->idReg, v,
                 idOk ? "(ok)" : "(UNEXPECTED)");
      } else {
        snprintf(idText, sizeof(idText), "  ID read failed");
      }
    }
    say("  0x%02X  %-44s%s\n", addr, k ? k->name : "unknown device", idText);
    if (addr == 0x3C || addr == 0x3D) rep.oled = true;
    if (addr == 0x53 || addr == 0x1D) {
      rep.adxl = true;
      rep.adxlId = rep.adxlId || idOk;
    }
    if (addr == 0x68 && idOk) rep.bmi270 = true;
    if (addr == 0x6B && idOk) rep.lsm9ds1 = true;
  }
  if (rep.count == 0) say("  (no devices answered)\n");
}

static void runScan() {
  say("\n==================== MachineMedic I2C scan ====================\n");

  // ---- external bus ----
  say("External bus Wire (SDA = A4, SCL = A5) - line check:\n");
  const bool linesOk = diagnoseExternalLines();
  if (!g_wireStarted) {
    Wire.begin();
    g_wireStarted = true;
  }
  Wire.setClock(400000);                        // Wire.begin() starts at 100 kHz
  BusReport ext = {};
  if (linesOk) {
    scanBus(Wire, "External bus Wire @ 400 kHz:", kExternal,
            sizeof(kExternal) / sizeof(kExternal[0]), ext);
  }

  // ---- internal bus ----
  BusReport in = {};
  scanBus(Wire1, "Internal bus Wire1 (onboard sensors):", kInternal,
          sizeof(kInternal) / sizeof(kInternal[0]), in);

  // ---- verdict ----
  say("---------------------------------------------------------------\n");
  if (ext.oled) {
    say("[PASS] OLED found on Wire.\n");
  } else {
    say("[INFO] No OLED on Wire. Fine with the 1.44\" TFT (SPI: test 02b_TFT_Test).\n"
        "       Using the OLED? Wire it BY THE LABELS on its board (pin order\n"
        "       varies: GND-VCC-SCL-SDA or VCC-GND-SCL-SDA), VCC -> 3V3,\n"
        "       SDA -> A4, SCL -> A5.\n");
  }
  if (ext.adxl && ext.adxlId) {
    say("[PASS] ADXL345 found on Wire (DEVID 0xE5).\n");
  } else if (ext.adxl) {
    say("[FAIL] Something answers at 0x53/0x1D but DEVID is not 0xE5.\n");
  } else {
    say("[FAIL] ADXL345 not found on I2C: KS0012 '3.3V' -> 3V3, 'SDA' -> A4,\n"
        "       'SCL' -> A5, 'GND' -> GND, '+5V' unconnected. (8-pin GY-291\n"
        "       boards wired for SPI do not show up here - use test 04.)\n");
  }
  if (in.bmi270) {
    say("[INFO] Board revision: Rev2 (BMI270). Battery -> Schottky -> VIN is OK.\n");
  } else if (in.lsm9ds1) {
    say("[WARN] Board revision: Rev1 (LSM9DS1). Its MPM3610 regulator needs >= 4.5 V:\n"
        "       put a 5 V boost converter between VBAT_SW and VIN\n"
        "       (hardware/README.md, section 'Rev1 boards').\n");
  } else {
    say("[WARN] Board revision unknown: no onboard IMU answered on Wire1.\n");
  }
  say("Next scan in 5 s (send any key to scan now).\n");
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 4000) {}   // wait briefly for the Serial Monitor
  Wire1.begin();                                // onboard sensors are powered by initVariant()
  runScan();
}

void loop() {
  static uint32_t last = millis();
  bool now = false;
  while (Serial.available() > 0) {
    Serial.read();
    now = true;
  }
  if (now || millis() - last >= 5000) {
    last = millis();
    runScan();
  }
}
