// =============================================================================
//  MachineMedic - hardware test 07: onboard IMU (Rev1 LSM9DS1 / Rev2 BMI270)
//
//  No wiring: the IMU sits on the Nano's internal I2C bus (Wire1), powered by
//  the board's sensor rail. Which chip answers tells you the board revision:
//    Rev1: LSM9DS1 accel/gyro @ 0x6B (WHO_AM_I 0x0F = 0x68), mag @ 0x1E (0x3D)
//    Rev2: BMI270  accel/gyro @ 0x68 (CHIP_ID 0x00 = 0x24), BMM150 mag @ 0x10
//  The revision matters for POWER: Rev2 (MP2322 regulator) runs from the
//  Li-ion cell through the Schottky into VIN; Rev1 (MPM3610, starts at ~3.9 V)
//  needs the 5 V boost module (hardware/README.md, "Rev1 boards").
//
//  Rev1 is driven with plain register writes; Rev2 needs the BMI270 config
//  blob upload done by the Arduino_BMI270_BMM150 library (the firmware uses it
//  the same way). Install it with the Library Manager.
//
//  What it shows: chip + board revision, measured accelerometer data rate,
//  then live acceleration (g), |a|, tilt from vertical, gyro (deg/s) and
//  magnetic field (uT).
//
//  PASS when: a chip is detected, the measured rate matches the configured one,
//  |a| = 1.00 +/- 0.05 g at rest, the gyro follows when you rotate the board and
//  returns to ~0, and the field magnitude changes when you turn the board
//  (25-65 uT is the Earth's field; nearby steel/magnets add a lot).
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2, core arduino:mbed_nano
//  Libs  : Arduino_BMI270_BMM150 (Rev2)
//  Usage : Serial Monitor 115200 baud. Send any key to repeat the rate check.
//  Docs  : docs/bring-up.md (step 9)
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <Wire.h>
#include <Arduino_BMI270_BMM150.h>   // defines IMU (BMI270 + BMM150 on Wire1)
#include <math.h>
#include <stdarg.h>

// ---- LSM9DS1 (Rev1) registers
static const uint8_t LSM_AG = 0x6B, LSM_M = 0x1E;
static const uint8_t LSM_WHO_AM_I = 0x0F;          // AG: 0x68, M: 0x3D
static const uint8_t LSM_CTRL_REG1_G = 0x10;
static const uint8_t LSM_OUT_X_G = 0x18;
static const uint8_t LSM_CTRL_REG6_XL = 0x20;
static const uint8_t LSM_CTRL_REG8 = 0x22;
static const uint8_t LSM_STATUS = 0x27;            // bit0 XLDA, bit1 GDA
static const uint8_t LSM_OUT_X_XL = 0x28;
static const uint8_t LSM_CTRL_REG1_M = 0x20;
static const uint8_t LSM_OUT_X_M = 0x28;           // | 0x80 = auto-increment (mag)

static const float LSM_ACC_LSB = 0.000122f;        // g/LSB at +/-4 g
static const float LSM_GYR_LSB = 0.00875f;         // dps/LSB at 245 dps
static const float LSM_MAG_LSB = 0.014f;           // uT/LSB at +/-4 gauss

// Types before the first function (Arduino builder prototype placement).
enum Chip { CHIP_NONE = 0, CHIP_LSM9DS1, CHIP_BMI270 };

static Chip g_chip = CHIP_NONE;

static void say(const char* fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

// ---- Wire1 register helpers -------------------------------------------------------
static bool rdN(uint8_t addr, uint8_t reg, uint8_t* buf, uint8_t n) {
  Wire1.beginTransmission(addr);
  Wire1.write(reg);
  if (Wire1.endTransmission(false) != 0) return false;
  if (Wire1.requestFrom(addr, (size_t)n) != n) return false;
  for (uint8_t i = 0; i < n; i++) buf[i] = (uint8_t)Wire1.read();
  return true;
}

static int rd(uint8_t addr, uint8_t reg) {
  uint8_t v;
  return rdN(addr, reg, &v, 1) ? v : -1;
}

static void wr(uint8_t addr, uint8_t reg, uint8_t val) {
  Wire1.beginTransmission(addr);
  Wire1.write(reg);
  Wire1.write(val);
  Wire1.endTransmission();
}

static void xyz(const uint8_t* b, float lsb, float out[3]) {
  for (int i = 0; i < 3; i++) {
    out[i] = (float)(int16_t)((uint16_t)b[2 * i] | ((uint16_t)b[2 * i + 1] << 8)) * lsb;
  }
}

// ---- detection --------------------------------------------------------------------
static Chip detect() {
  const int bmi = rd(0x68, 0x00);
  const int lsm = rd(LSM_AG, LSM_WHO_AM_I);
  if (bmi == 0x24) {
    say("BMI270 found at 0x68 (CHIP_ID 0x24) -> board is a Nano 33 BLE Sense Rev2\n"
        "  Power: battery -> switch -> Schottky -> VIN is the supported wiring.\n");
    return CHIP_BMI270;
  }
  if (lsm == 0x68) {
    say("LSM9DS1 found at 0x6B (WHO_AM_I 0x68) -> board is a Nano 33 BLE Sense Rev1\n"
        "  Power: the Rev1 regulator (MPM3610) needs >= 4.5 V on VIN. Fit the 5 V\n"
        "  boost module between VBAT_SW and VIN (hardware/README.md, 'Rev1 boards').\n");
    const int m = rd(LSM_M, LSM_WHO_AM_I);
    say("  magnetometer 0x1E WHO_AM_I = 0x%02X %s\n", m & 0xFF, m == 0x3D ? "(ok)" : "(UNEXPECTED)");
    return CHIP_LSM9DS1;
  }
  say("[FAIL] No IMU on Wire1 (0x68 -> %d, 0x6B -> %d; -1 = no answer).\n"
      "       Unplug USB for a few seconds (power-cycle) and try again; check that\n"
      "       Tools > Board is 'Arduino Nano 33 BLE'. Nothing external is involved.\n",
      bmi, lsm);
  return CHIP_NONE;
}

// ---- Rev1: LSM9DS1 by registers ---------------------------------------------------------
static void lsmInit() {
  Wire1.setClock(400000);
  wr(LSM_AG, LSM_CTRL_REG8, 0x05);                  // SW reset, keep IF_ADD_INC
  delay(20);
  // With the gyro on, the accelerometer runs at the GYRO data rate, so both
  // get 952 Hz (the firmware's top IMU rate): gyro 245 dps, accel +/-4 g.
  wr(LSM_AG, LSM_CTRL_REG1_G, 0xC0);                // ODR_G 952 Hz, 245 dps
  wr(LSM_AG, LSM_CTRL_REG6_XL, 0xD0);               // ODR_XL 952 Hz, +/-4 g
  wr(LSM_M, LSM_CTRL_REG1_M, 0x7C);                 // XY ultra-high perf., 80 Hz
  wr(LSM_M, 0x21, 0x00);                            // CTRL_REG2_M: +/-4 gauss
  wr(LSM_M, 0x22, 0x00);                            // CTRL_REG3_M: continuous
  wr(LSM_M, 0x23, 0x0C);                            // CTRL_REG4_M: Z ultra-high perf.
  delay(50);
}

static bool lsmAccel(float a[3]) {
  uint8_t b[6];
  if (!rdN(LSM_AG, LSM_OUT_X_XL, b, 6)) return false;
  xyz(b, LSM_ACC_LSB, a);
  return true;
}

static void lsmRead(float a[3], float g[3], float m[3]) {
  uint8_t b[6];
  lsmAccel(a);
  if (rdN(LSM_AG, LSM_OUT_X_G, b, 6)) xyz(b, LSM_GYR_LSB, g);
  if (rdN(LSM_M, 0x80 | LSM_OUT_X_M, b, 6)) xyz(b, LSM_MAG_LSB, m);
}

// ---- data-rate check (counts data-ready flags for 1 s) ----------------------------------
static void rateCheck() {
  uint32_t n = 0;
  float a[3];
  const uint32_t t0 = micros();
  while (micros() - t0 < 1000000UL) {
    if (g_chip == CHIP_LSM9DS1) {
      const int st = rd(LSM_AG, LSM_STATUS);
      if (st >= 0 && (st & 0x01)) {
        lsmAccel(a);                                // reading clears XLDA
        n++;
      }
    } else if (IMU.accelerationAvailable()) {
      IMU.readAcceleration(a[0], a[1], a[2]);
      n++;
    }
  }
  const float nominal = (g_chip == CHIP_LSM9DS1) ? 952.0f : IMU.accelerationSampleRate();
  const float dev = 100.0f * ((float)n - nominal) / nominal;
  say("Accelerometer data rate: configured %.0f Hz, measured %lu Hz (%+.1f %%) %s\n", nominal,
      (unsigned long)n, dev, fabsf(dev) < 10.0f ? "PASS" : "CHECK");
  if (g_chip == CHIP_BMI270) {
    say("  (library default 100 Hz; the firmware reprograms up to ~800 Hz via registers)\n");
  }
}

static void startTest() {
  say("\n==================== MachineMedic onboard IMU test ====================\n");
  g_chip = detect();
  if (g_chip == CHIP_BMI270) {
    if (!IMU.begin()) {
      say("[FAIL] IMU.begin() failed (BMI270 config upload). Update the\n"
          "       Arduino_BMI270_BMM150 library and power-cycle the board.\n");
      g_chip = CHIP_NONE;
      return;
    }
  } else if (g_chip == CHIP_LSM9DS1) {
    lsmInit();
  } else {
    return;
  }
  rateCheck();
  say("\nLive values (lay the board flat, then tilt and rotate it):\n");
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 4000) {}
  Wire1.begin();                                    // sensor rail is enabled by the core
  delay(10);
  startTest();
}

void loop() {
  bool again = false;
  while (Serial.available() > 0) {
    Serial.read();
    again = true;
  }
  if (again) {
    startTest();
    return;
  }
  if (g_chip == CHIP_NONE) return;

  static uint32_t last = 0;
  if (millis() - last < 300) return;
  last = millis();

  float a[3] = {0, 0, 0}, g[3] = {0, 0, 0}, m[3] = {0, 0, 0};
  if (g_chip == CHIP_LSM9DS1) {
    lsmRead(a, g, m);
  } else {
    IMU.readAcceleration(a[0], a[1], a[2]);
    IMU.readGyroscope(g[0], g[1], g[2]);
    static float lastM[3] = {0, 0, 0};              // the BMM150 updates at only ~10 Hz
    if (IMU.magneticFieldAvailable()) IMU.readMagneticField(lastM[0], lastM[1], lastM[2]);
    memcpy(m, lastM, sizeof(m));
  }
  const float am = sqrtf(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]);
  const float tilt = am > 0.1f ? acosf(fminf(fmaxf(a[2] / am, -1.0f), 1.0f)) * 57.2958f : 0.0f;
  const float bm = sqrtf(m[0] * m[0] + m[1] * m[1] + m[2] * m[2]);
  say("a %+6.3f %+6.3f %+6.3f g |a| %5.3f%s tilt %5.1f deg   gyro %+7.1f %+7.1f %+7.1f dps   "
      "mag %+6.1f %+6.1f %+6.1f uT |B| %5.1f\n",
      a[0], a[1], a[2], am, (am > 0.95f && am < 1.05f) ? "    " : " (!)", tilt, g[0], g[1], g[2],
      m[0], m[1], m[2], bm);
}
