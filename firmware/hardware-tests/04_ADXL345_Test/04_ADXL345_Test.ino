// =============================================================================
//  MachineMedic - hardware test 04: ADXL345 accelerometer (I2C or SPI)
//
//  Wiring, Keyestudio KS0012 (5-pin header "3.3V SDA SCL GND +5V", I2C only):
//    3.3V -> 3V3   SDA -> A4   SCL -> A5   GND -> GND   +5V -> NOT CONNECTED
//    (shares the bus with the OLED; address 0x53 because SDO is tied to GND)
//  Alternative 8-pin GY-291-type board on 4-wire SPI (mode 3, <= 5 MHz):
//    VCC -> 3V3  GND -> GND  CS -> D10  SDO -> D12  SDA -> D11  SCL -> D13
//    INT1 -> D9 (optional)   INT2 -> not needed
//
//  What it does (same bus order as the firmware's "adxl.bus = Auto"):
//    1. finds the sensor: I2C 0x53, then 0x1D on Wire @ 400 kHz, then SPI
//    2. checks DEVID (register 0x00 must read 0xE5)
//    3. runs the datasheet self-test (+/-16 g full resolution, 100 Hz) and
//       compares the output change with the limits for VS = 3.3 V
//    4. measures the real output data rate through the FIFO (800 Hz = the
//       firmware default, plus 1600 Hz "experimental" on I2C / 3200 Hz on SPI)
//       and reports FIFO overruns (= samples lost because the bus was too slow)
//    5. streams live values: gravity per axis (g) and vibration RMS (mg)
//
//  PASS when: DEVID 0xE5, self-test PASS on X/Y/Z, measured rate within a few
//  percent of nominal with 0 overruns, |g| ~= 1.00 at rest and Z ~= +1 g with
//  the module lying flat, components up (Z is the axis through the nut).
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2, core arduino:mbed_nano
//  Usage : Serial Monitor 115200 baud. Send any key to repeat steps 1-4.
//  Docs  : docs/bring-up.md (step 6), hardware/README.md
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <math.h>
#include <stdarg.h>

// ---- pins / constants (identical to firmware/MachineMedic/src/config/BoardConfig.h)
static const uint8_t  PIN_CS      = D10;       // MM_PIN_ADXL_CS   (SPI boards only)
static const uint8_t  PIN_INT1    = D9;        // MM_PIN_ADXL_INT1 (SPI boards, optional)
static const uint32_t SPI_HZ      = 5000000UL; // MM_ADXL_SPI_HZ
static const uint32_t SPI_SLOW_HZ = 1000000UL; // first probe: forgiving on long jumpers
static const uint8_t  ADDR_A      = 0x53;      // MM_ADXL_I2C_ADDR_A (SDO = GND, KS0012)
static const uint8_t  ADDR_B      = 0x1D;      // MM_ADXL_I2C_ADDR_B (SDO = VCC)
static const float    LSB_G       = 0.0039f;   // full resolution: 3.9 mg/LSB (typ)

// ---- ADXL345 registers
static const uint8_t REG_DEVID       = 0x00;
static const uint8_t REG_BW_RATE     = 0x2C;
static const uint8_t REG_POWER_CTL   = 0x2D;
static const uint8_t REG_INT_ENABLE  = 0x2E;
static const uint8_t REG_INT_MAP     = 0x2F;
static const uint8_t REG_INT_SOURCE  = 0x30;
static const uint8_t REG_DATA_FORMAT = 0x31;
static const uint8_t REG_DATAX0      = 0x32;
static const uint8_t REG_FIFO_CTL    = 0x38;
static const uint8_t REG_FIFO_STATUS = 0x39;

static const uint8_t FMT_FULLRES_16G = 0x0B;   // FULL_RES | range +/-16 g, 4-wire SPI
static const uint8_t FMT_SELF_TEST   = 0x80;
static const uint8_t FIFO_BYPASS     = 0x00;
static const uint8_t FIFO_STREAM     = 0x9F;   // stream mode, watermark 31 (unused)

// Types come before the first function: the Arduino builder inserts its
// generated prototypes there.
enum Bus { BUS_NONE = 0, BUS_I2C, BUS_SPI };

struct Acc {                    // running sums for the live statistics
  uint32_t n;
  double s[3], q[3];            // double: E[x^2]-E[x]^2 needs the precision
};

static Bus      g_bus    = BUS_NONE;
static uint8_t  g_addr   = 0;
static uint32_t g_spiHz  = SPI_HZ;
static uint16_t g_liveHz = 800;

static void say(const char* fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

// =============================================================================
//  Register access for both buses
// =============================================================================
static void wr(uint8_t reg, uint8_t val) {
  if (g_bus == BUS_I2C) {
    Wire.beginTransmission(g_addr);
    Wire.write(reg);
    Wire.write(val);
    Wire.endTransmission();
  } else if (g_bus == BUS_SPI) {
    SPI.beginTransaction(SPISettings(g_spiHz, MSBFIRST, SPI_MODE3));
    digitalWrite(PIN_CS, LOW);
    SPI.transfer((uint8_t)(reg & 0x3F));             // bit7 = 0 write, bit6 = 0 single
    SPI.transfer(val);
    digitalWrite(PIN_CS, HIGH);
    SPI.endTransaction();
  }
}

// Burst read. One call = one bus transaction, which matters for the FIFO:
// reading DATAX0..DATAZ1 (6 bytes) in one burst pops exactly one sample.
static bool rdN(uint8_t reg, uint8_t* buf, uint8_t n) {
  if (g_bus == BUS_I2C) {
    Wire.beginTransmission(g_addr);
    Wire.write(reg);
    if (Wire.endTransmission(false) != 0) return false;   // repeated start
    if (Wire.requestFrom(g_addr, (size_t)n) != n) return false;
    for (uint8_t i = 0; i < n; i++) buf[i] = (uint8_t)Wire.read();
    return true;
  }
  if (g_bus == BUS_SPI) {
    SPI.beginTransaction(SPISettings(g_spiHz, MSBFIRST, SPI_MODE3));
    digitalWrite(PIN_CS, LOW);
    SPI.transfer((uint8_t)(0x80 | (n > 1 ? 0x40 : 0x00) | (reg & 0x3F)));  // read, multi-byte
    for (uint8_t i = 0; i < n; i++) buf[i] = SPI.transfer(0x00);
    digitalWrite(PIN_CS, HIGH);
    SPI.endTransaction();
    return true;
  }
  return false;
}

static uint8_t rd(uint8_t reg) {
  uint8_t v = 0;
  if (!rdN(reg, &v, 1)) return 0;
  return v;
}

static bool readSample(int16_t& x, int16_t& y, int16_t& z) {
  uint8_t b[6];
  if (!rdN(REG_DATAX0, b, 6)) return false;
  x = (int16_t)((uint16_t)b[0] | ((uint16_t)b[1] << 8));
  y = (int16_t)((uint16_t)b[2] | ((uint16_t)b[3] << 8));
  z = (int16_t)((uint16_t)b[4] | ((uint16_t)b[5] << 8));
  return true;
}

static uint8_t rateCode(uint16_t hz) {
  switch (hz) {
    case 100:  return 0x0A;
    case 200:  return 0x0B;
    case 400:  return 0x0C;
    case 800:  return 0x0D;
    case 1600: return 0x0E;
    default:   return 0x0F;                           // 3200 Hz
  }
}

// =============================================================================
//  1 + 2: find the sensor and check DEVID
// =============================================================================
static bool probeI2C(uint8_t addr) {
  Wire.beginTransmission(addr);
  if (Wire.endTransmission() != 0) return false;      // NACK
  g_bus = BUS_I2C;
  g_addr = addr;
  const uint8_t id = rd(REG_DEVID);
  say("  I2C 0x%02X answers, DEVID = 0x%02X %s\n", addr, id, id == 0xE5 ? "(ok)" : "(expected 0xE5!)");
  if (id == 0xE5) return true;
  g_bus = BUS_NONE;
  return false;
}

static bool probeSPI() {
  pinMode(PIN_CS, OUTPUT);
  digitalWrite(PIN_CS, HIGH);
  SPI.begin();
  g_bus = BUS_SPI;
  g_spiHz = SPI_SLOW_HZ;
  const uint8_t idSlow = rd(REG_DEVID);
  g_spiHz = SPI_HZ;
  const uint8_t idFast = rd(REG_DEVID);
  say("  SPI (CS = D10): DEVID = 0x%02X at 1 MHz, 0x%02X at 5 MHz\n", idSlow, idFast);
  if (idFast == 0xE5) return true;
  if (idSlow == 0xE5) {
    say("  [WARN] Works at 1 MHz but not at 5 MHz: wires too long or a poor breadboard\n"
        "         contact on SCL/SDA/SDO. Continuing at 1 MHz; shorten the wires.\n");
    g_spiHz = SPI_SLOW_HZ;
    return true;
  }
  SPI.end();
  g_bus = BUS_NONE;
  return false;
}

static bool findSensor() {
  say("Step 1/4  Looking for the ADXL345 (Auto: I2C 0x53, 0x1D, then SPI)\n");
  g_bus = BUS_NONE;
  if (probeI2C(ADDR_A) || probeI2C(ADDR_B)) {
    say("[PASS] ADXL345 on I2C at 0x%02X (KS0012 / I2C wiring).\n", g_addr);
    return true;
  }
  say("  nothing with DEVID 0xE5 on I2C - trying 4-wire SPI\n");
  if (probeSPI()) {
    say("[PASS] ADXL345 on SPI, %lu Hz (8-pin board wiring).\n", (unsigned long)g_spiHz);
    return true;
  }
  say("[FAIL] No ADXL345 found.\n"
      "       KS0012: '3.3V' -> 3V3, 'GND' -> GND, 'SDA' -> A4, 'SCL' -> A5,\n"
      "       '+5V' unconnected. Run 01_I2C_Scanner: if it shows nothing at\n"
      "       0x53, measure 3.3 V between the module's '3.3V' and 'GND' pins.\n"
      "       8-pin board on SPI: CS -> D10, SDO -> D12, SDA -> D11, SCL -> D13.\n");
  return false;
}

// =============================================================================
//  3: datasheet self-test
//  The electrostatic self-test force grows with VS^2; the 2.5 V limits of the
//  datasheet scaled by 1.77 (X/Y) and 1.47 (Z) give these limits at 3.3 V.
//  A part passes when the MINIMUM change is reached; a change above the
//  maximum is reported but is not necessarily a defect (datasheet note).
// =============================================================================
static bool averageAxes(int samples, float out[3]) {
  double sum[3] = {0, 0, 0};
  int got = 0;
  const uint32_t t0 = millis();
  while (got < samples && millis() - t0 < (uint32_t)samples * 30u + 200u) {
    if ((rd(REG_INT_SOURCE) & 0x80) == 0) continue;    // DATA_READY
    int16_t x, y, z;
    if (!readSample(x, y, z)) return false;
    sum[0] += x;
    sum[1] += y;
    sum[2] += z;
    got++;
  }
  if (got < samples) return false;
  for (int i = 0; i < 3; i++) out[i] = (float)(sum[i] / got) * LSB_G;
  return true;
}

static void discardSamples(int n) {
  int16_t x, y, z;
  const uint32_t t0 = millis();
  for (int i = 0; i < n && millis() - t0 < 500;) {
    if (rd(REG_INT_SOURCE) & 0x80) {
      readSample(x, y, z);
      i++;
    }
  }
}

static bool selfTest() {
  say("\nStep 2/4  Datasheet self-test (keep the sensor STILL for 2 s)\n");
  wr(REG_POWER_CTL, 0x00);                         // standby while configuring
  wr(REG_FIFO_CTL, FIFO_BYPASS);
  wr(REG_INT_ENABLE, 0x00);
  wr(REG_BW_RATE, 0x0A);                           // 100 Hz, normal power
  wr(REG_DATA_FORMAT, FMT_FULLRES_16G);
  wr(REG_POWER_CTL, 0x08);                         // measure
  delay(50);
  discardSamples(5);

  float off[3], on[3];
  if (!averageAxes(50, off)) {
    say("[FAIL] No data (DATA_READY never set). Bus or power problem.\n");
    return false;
  }
  wr(REG_DATA_FORMAT, FMT_FULLRES_16G | FMT_SELF_TEST);
  delay(50);
  discardSamples(5);                               // datasheet: ~4 samples to settle
  const bool ok = averageAxes(50, on);
  wr(REG_DATA_FORMAT, FMT_FULLRES_16G);            // self-test OFF again
  if (!ok) {
    say("[FAIL] No data with self-test enabled.\n");
    return false;
  }

  static const char kAxis[3] = {'X', 'Y', 'Z'};
  static const float kMin[3] = {0.35f, -3.72f, 0.44f};   // g, VS = 3.3 V
  static const float kMax[3] = {3.72f, -0.35f, 5.00f};
  bool pass = true;
  say("  axis   ST off (g)   ST on (g)   change (g)   limits @3.3 V\n");
  for (int i = 0; i < 3; i++) {
    const float d = on[i] - off[i];
    // X and Z must move positive, Y negative (datasheet sign convention)
    const bool minOk = (i == 1) ? (d <= kMax[i]) : (d >= kMin[i]);
    const bool overMax = (i == 1) ? (d < kMin[i]) : (d > kMax[i]);
    say("   %c    %+9.3f   %+9.3f   %+9.3f    %+.2f .. %+.2f  %s\n", kAxis[i], off[i], on[i], d,
        kMin[i], kMax[i], !minOk ? "FAIL" : (overMax ? "PASS (above max)" : "PASS"));
    pass = pass && minOk;
  }
  say("  Static reading |g| = %.3f g (expect 0.90-1.10 at rest)\n",
      sqrtf(off[0] * off[0] + off[1] * off[1] + off[2] * off[2]));
  if (pass) {
    say("[PASS] Self-test passed on all three axes.\n");
  } else {
    say("[FAIL] Self-test change too small. Repeat with the sensor resting on the\n"
        "       table (any vibration spoils the averages). If it fails again the\n"
        "       sensor is damaged (dropped on a hard floor?) or under-powered:\n"
        "       measure 3.3 V at its supply pin.\n");
  }
  return pass;
}

// =============================================================================
//  4: output data rate measured through the FIFO (stream mode, polled like the
//  firmware does - the KS0012 has no interrupt pins).
// =============================================================================
static void startStream(uint16_t hz) {
  wr(REG_POWER_CTL, 0x00);
  wr(REG_FIFO_CTL, FIFO_BYPASS);                   // clears the FIFO
  wr(REG_BW_RATE, rateCode(hz));
  wr(REG_DATA_FORMAT, FMT_FULLRES_16G);
  wr(REG_FIFO_CTL, FIFO_STREAM);
  wr(REG_POWER_CTL, 0x08);
}

// Drains the FIFO. Returns samples read; 'overrun' is set when the FIFO had
// overflowed (INT_SOURCE.Overrun) = at least one sample was lost.
static int drainFifo(bool& overrun, Acc* acc) {
  const uint8_t src = rd(REG_INT_SOURCE);
  if (src & 0x01) overrun = true;
  const uint8_t entries = rd(REG_FIFO_STATUS) & 0x3F;
  int16_t v[3];
  for (uint8_t i = 0; i < entries; i++) {
    if (!readSample(v[0], v[1], v[2])) break;
    if (acc) {
      acc->n++;
      for (int k = 0; k < 3; k++) {
        acc->s[k] += v[k];
        acc->q[k] += (double)v[k] * v[k];
      }
    }
  }
  return entries;
}

static void measureRate(uint16_t hz, bool experimental) {
  startStream(hz);
  delay(60);
  bool overrun = false;
  drainFifo(overrun, nullptr);                     // empty the FIFO, start the clock
  overrun = false;
  const uint32_t t0 = micros();
  uint32_t samples = 0, maxGapUs = 0, last = t0;
  while (micros() - t0 < 2000000UL) {
    samples += (uint32_t)drainFifo(overrun, nullptr);
    const uint32_t now = micros();
    if (now - last > maxGapUs) maxGapUs = now - last;
    last = now;
  }
  samples += (uint32_t)drainFifo(overrun, nullptr);
  const float secs = (float)(micros() - t0) * 1e-6f;
  const float rate = (float)samples / secs;
  const float dev = 100.0f * (rate - hz) / hz;
  say("  %4u Hz%s: measured %7.1f Hz (%+.1f %%), longest poll gap %lu us, overrun: %s\n", hz,
      experimental ? " (experimental)" : "               ", rate, dev, (unsigned long)maxGapUs,
      overrun ? "YES - samples lost" : "no");
  if (!experimental && overrun) {
    say("  [FAIL] Overrun at the default rate: the bus is too slow. Check that\n"
        "         nothing else slows Wire down and that the wires are short.\n");
  }
  if (fabsf(dev) > 8.0f) {
    say("  [WARN] Rate deviates more than 8 %% from nominal (internal oscillator).\n"
        "         Frequencies and RPM would be off by the same ratio.\n");
  }
}

static void rateTest() {
  say("\nStep 3/4  Output data rate through the FIFO (2 s each)\n");
  measureRate(800, false);
  if (g_bus == BUS_I2C) {
    measureRate(1600, true);
    say("  (1600 Hz on I2C is offered as 'experimental' by the firmware; overruns\n"
        "   there are tolerated and flagged. 3200 Hz needs an SPI board.)\n");
  } else {
    measureRate(1600, false);
    measureRate(3200, false);
  }
}

// Optional INT1 -> D9 check, only meaningful on SPI/8-pin boards.
static void int1Test() {
  if (g_bus != BUS_SPI) return;
  pinMode(PIN_INT1, INPUT_PULLDOWN);
  startStream(100);
  wr(REG_FIFO_CTL, FIFO_BYPASS);
  wr(REG_INT_MAP, 0x00);                           // all interrupts on INT1
  wr(REG_INT_ENABLE, 0x80);                        // DATA_READY
  bool sawHigh = false;
  const uint32_t t0 = millis();
  while (millis() - t0 < 100) {
    if (digitalRead(PIN_INT1) == HIGH) {
      sawHigh = true;
      break;
    }
  }
  wr(REG_INT_ENABLE, 0x00);
  say("  INT1 -> D9 (optional): %s\n", sawHigh ? "toggles (ok)" : "no signal (not wired - fine)");
}

// =============================================================================
//  5: live values
// =============================================================================
static Acc g_acc;
static uint32_t g_liveT0 = 0;
static bool g_liveOverrun = false;

static void startLive() {
  g_liveHz = 800;                                  // firmware default ODR
  startStream(g_liveHz);
  memset(&g_acc, 0, sizeof(g_acc));
  g_liveT0 = millis();
  g_liveOverrun = false;
  say("\nStep 4/4  Live values at %u Hz (gravity = mean, vibration = RMS around the mean)\n"
      "  Tap the table or hold it against a running machine: the RMS columns rise.\n"
      "  At rest expect roughly 4-8 mg RMS on X/Y and 6-12 mg on Z (sensor noise).\n\n",
      g_liveHz);
}

static void runAll() {
  say("\n==================== MachineMedic ADXL345 test ====================\n");
  if (!findSensor()) return;
  selfTest();
  rateTest();
  int1Test();
  startLive();
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 4000) {}
  Wire.begin();
  Wire.setClock(400000);                           // MM_I2C_CLOCK_HZ
  runAll();
}

void loop() {
  bool again = false;
  while (Serial.available() > 0) {
    Serial.read();
    again = true;
  }
  if (again) {
    runAll();
    return;
  }
  if (g_bus == BUS_NONE) return;

  drainFifo(g_liveOverrun, &g_acc);
  if (millis() - g_liveT0 >= 500 && g_acc.n > 0) {
    float mean[3], rms[3];
    for (int k = 0; k < 3; k++) {
      const double m = g_acc.s[k] / g_acc.n;
      double var = g_acc.q[k] / g_acc.n - m * m;
      if (var < 0) var = 0;
      mean[k] = (float)m * LSB_G;
      rms[k] = (float)sqrt(var) * LSB_G * 1000.0f;   // mg
    }
    const float mag = sqrtf(mean[0] * mean[0] + mean[1] * mean[1] + mean[2] * mean[2]);
    say("X %+6.3f  Y %+6.3f  Z %+6.3f g  |g| %5.3f   RMS X %5.1f  Y %5.1f  Z %5.1f mg  (%lu smp)%s\n",
        mean[0], mean[1], mean[2], mag, rms[0], rms[1], rms[2], (unsigned long)g_acc.n,
        g_liveOverrun ? "  OVERRUN" : "");
    memset(&g_acc, 0, sizeof(g_acc));
    g_liveOverrun = false;
    g_liveT0 = millis();
  }
}
