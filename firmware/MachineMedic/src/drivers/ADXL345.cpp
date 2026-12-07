// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - ADXL345.cpp
//  Register-level ADXL345 driver (ADI datasheet Rev. G).
//
//  Bus: I2C on Wire (Keyestudio KS0012: only I2C is broken out, address 0x53,
//  0x1D as fallback) or 4-wire SPI mode 3 for 8-pin GY-291-type boards.
//  Data path: FIFO in STREAM mode, polled (the KS0012 has no INT pins):
//    readFifo() reads FIFO_STATUS once, then one 6-byte burst from DATAX0 per
//    entry.  Each entry needs its own burst because the address pointer runs
//    on into FIFO_CTL after DATAZ1, and a partial read discards the rest of
//    that sample.  The datasheet requires >= 5 us between the end of a data
//    read and the next FIFO / FIFO_STATUS access: an I2C transaction is far
//    slower than that, on SPI the driver waits explicitly.
//  I2C budget: ~0.21 ms per sample at 400 kHz, so one call reads at most 16
//    samples (~3.4 ms) and Acquisition simply calls again on the next loop.
//  Overruns: an overflow can only be seen as a full FIFO at the next poll
//    (only our reads lower the level), so INT_SOURCE.OVERRUN is checked
//    whenever the FIFO is found full; each hit increments overruns().
//  Sample rate: the ODR comes from the part's internal oscillator (a few %
//    off nominal), so the true rate is measured against micros() while the
//    FIFO is drained (see SensorBus.h) and odrHz() reports it.  The ratio is
//    kept per ODR code, so configure() already returns the measured rate of
//    that setting from earlier sessions (live mode, previous captures).
//
//  State that is not in the header (measuring flag, rate meter) is file-static:
//  the firmware has exactly one ADXL345 (g_adxl).  Main-loop context only.
// =============================================================================
#include "ADXL345.h"
#include <SPI.h>
#include <Wire.h>
#include <math.h>
#include <string.h>
#include "SensorBus.h"

namespace mm {

namespace {

// ---- register map ----------------------------------------------------------
constexpr uint8_t REG_DEVID         = 0x00;
constexpr uint8_t REG_THRESH_ACT    = 0x24;
constexpr uint8_t REG_ACT_INACT_CTL = 0x27;
constexpr uint8_t REG_BW_RATE       = 0x2C;
constexpr uint8_t REG_POWER_CTL     = 0x2D;
constexpr uint8_t REG_INT_ENABLE    = 0x2E;
constexpr uint8_t REG_INT_MAP       = 0x2F;
constexpr uint8_t REG_INT_SOURCE    = 0x30;
constexpr uint8_t REG_DATA_FORMAT   = 0x31;
constexpr uint8_t REG_DATAX0        = 0x32;
constexpr uint8_t REG_FIFO_CTL      = 0x38;
constexpr uint8_t REG_FIFO_STATUS   = 0x39;

constexpr uint8_t DEVID_ADXL345   = 0xE5;
constexpr uint8_t PWR_MEASURE     = 0x08;
constexpr uint8_t FMT_SELF_TEST   = 0x80;
constexpr uint8_t FMT_FULL_RES    = 0x08;   // 3.9 mg/LSB at every range
constexpr uint8_t FIFO_BYPASS     = 0x00;   // also clears the FIFO
constexpr uint8_t FIFO_STREAM     = 0x80;
constexpr uint8_t FIFO_WATERMARK  = 16;     // samples bits; only a status flag here (polled)
constexpr uint8_t INT_DATA_READY  = 0x80;
constexpr uint8_t INT_ACTIVITY    = 0x10;
constexpr uint8_t INT_OVERRUN     = 0x01;
constexpr uint8_t ACT_AC_XYZ      = 0xF0;   // AC-coupled activity on X, Y, Z
constexpr uint8_t SPI_READ        = 0x80;
constexpr uint8_t SPI_MULTI       = 0x40;
constexpr uint8_t BW_RATE_100HZ   = 0x0A;

constexpr float   LSB_G           = 0.0039f;
constexpr int     kI2cMaxPerCall  = 16;     // ~3.4 ms of bus time at 400 kHz
constexpr uint32_t kI2cBudgetUs   = 3500;
constexpr uint32_t kFifoGapUs     = 5;      // datasheet: >= 5 us after a data read

struct OdrCode { uint16_t hz; uint8_t code; };
constexpr OdrCode kOdr[] = {
  {100, 0x0A}, {200, 0x0B}, {400, 0x0C}, {800, 0x0D}, {1600, 0x0E}, {3200, 0x0F},
};

// Self-test (datasheet "Self-Test" section, Table 15 limits for full
// resolution scaled to VS = 3.3 V by the Table 14 factors 1.77 (X/Y) and
// 1.47 (Z)): X +0.35..+3.72 g, Y -3.72..-0.35 g, Z +0.44..+5.00 g.  Only the
// minimum magnitude decides: "a part is considered to pass if the minimum
// magnitude of change is achieved; a part that changes by more than the
// maximum magnitude is not necessarily a failure" (the self-test is bimodal).
constexpr int   kStSettle = 5;              // samples to discard after a change (>= 4 per ADI)
constexpr int   kStAverage = 50;            // samples averaged per state
constexpr float kStMinX = 0.35f;            // X must rise by at least this (g)
constexpr float kStMaxY = -0.35f;           // Y must fall by at least this (g)
constexpr float kStMinZ = 0.44f;            // Z must rise by at least this (g)

bool  s_measuring = false;                  // POWER_CTL.Measure as last written
float s_nominalHz = 800.0f;                 // nominal ODR of the current BW_RATE
float s_rateCorr[6] = {1, 1, 1, 1, 1, 1};   // measured / nominal per ODR code (kept across captures)
uint8_t s_odrIdx = 3;                       // kOdr / s_rateCorr index of the current BW_RATE
sensorbus::RateMeter s_rate;
const SPISettings s_spiSettings(MM_ADXL_SPI_HZ, MSBFIRST, SPI_MODE3);

// ---- SPI transport ---------------------------------------------------------
void spiXfer(uint8_t* buf, size_t n) {
  SPI.beginTransaction(s_spiSettings);
  digitalWrite(MM_PIN_ADXL_CS, LOW);
  SPI.transfer(buf, n);                     // in-place full duplex, one mbed call
  digitalWrite(MM_PIN_ADXL_CS, HIGH);
  SPI.endTransaction();
}

void spiRead(uint8_t reg, uint8_t* out, uint8_t n) {
  uint8_t buf[1 + 32];
  while (n > 0) {
    const uint8_t k = n > 32 ? 32 : n;
    buf[0] = (uint8_t)(SPI_READ | (k > 1 ? SPI_MULTI : 0) | (reg & 0x3F));
    memset(buf + 1, 0, k);
    spiXfer(buf, (size_t)k + 1);
    memcpy(out, buf + 1, k);
    out += k; reg = (uint8_t)(reg + k); n = (uint8_t)(n - k);
  }
}

void spiWrite(uint8_t reg, uint8_t val) {
  uint8_t buf[2] = { (uint8_t)(reg & 0x3F), val };
  spiXfer(buf, 2);
}

// ---- bus-independent register access --------------------------------------
bool busRead(ADXL345::Bus bus, uint8_t addr, uint8_t reg, uint8_t* buf, uint8_t n) {
  if (bus == ADXL345::BUS_I2C) return sensorbus::readRegs(Wire, addr, reg, buf, n);
  if (bus == ADXL345::BUS_SPI) { spiRead(reg, buf, n); return true; }
  memset(buf, 0, n);
  return false;
}

bool busWrite(ADXL345::Bus bus, uint8_t addr, uint8_t reg, uint8_t val) {
  if (bus == ADXL345::BUS_I2C) return sensorbus::writeReg(Wire, addr, reg, val);
  if (bus == ADXL345::BUS_SPI) { spiWrite(reg, val); return true; }  // SPI has no ACK
  return false;
}

} // namespace

// ============================================================================
bool ADXL345::begin(uint8_t busPref) {
  bus_ = BUS_NONE;
  addr_ = 0;
  overruns_ = 0;
  s_measuring = false;
  for (float& c : s_rateCorr) c = 1.0f;

  if (busPref != 2) {                       // auto or I2C: 0x53, then 0x1D
    const uint8_t addrs[2] = { MM_ADXL_I2C_ADDR_A, MM_ADXL_I2C_ADDR_B };
    for (uint8_t a : addrs) {
      uint8_t id = 0;
      if (sensorbus::readReg(Wire, a, REG_DEVID, id) && id == DEVID_ADXL345) {
        bus_ = BUS_I2C;
        addr_ = a;
        break;
      }
    }
  }

  if (bus_ == BUS_NONE && busPref != 1) {   // auto or SPI
    pinMode(MM_PIN_ADXL_CS, OUTPUT);
    digitalWrite(MM_PIN_ADXL_CS, HIGH);     // CS must never float (no default mode)
    SPI.begin();
    // MbedSPI only reprograms mode/clock when the SPISettings differ from the
    // cached ones, but a fresh SPI.begin() starts at 1 MHz mode 0: push a
    // different dummy setting so our mode-3 settings are really applied.
    SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE0));
    SPI.endTransaction();
    uint8_t id1 = 0, id2 = 0;
    spiRead(REG_DEVID, &id1, 1);
    spiRead(REG_DEVID, &id2, 1);            // twice: a floating CIPO must not pass by luck
    if (id1 == DEVID_ADXL345 && id2 == DEVID_ADXL345) {
      bus_ = BUS_SPI;
    } else {
      SPI.end();                            // release D11-D13 (D13 is the LED)
      pinMode(MM_PIN_ADXL_CS, INPUT);
    }
  }

  if (bus_ == BUS_NONE) return false;

  disableInterrupts();
  stop();                                   // standby + FIFO bypass
  configure(800, range_);                   // sane default until Acquisition configures
  return true;
}

const char* ADXL345::busName() const {
  switch (bus_) {
    case BUS_SPI: return "SPI";
    case BUS_I2C: return addr_ == MM_ADXL_I2C_ADDR_B ? "I2C 0x1D" : "I2C 0x53";
    default:      return "none";
  }
}

float ADXL345::configure(uint16_t odrHz, uint8_t rangeCode) {
  if (!present()) return 0.0f;
  if (rangeCode > 3) rangeCode = 3;
  uint16_t want = odrHz;
  if (bus_ == BUS_I2C && want > MM_ADXL_I2C_MAX_ODR) want = MM_ADXL_I2C_MAX_ODR;

  // Highest supported rate <= the request (100 Hz minimum).
  uint8_t idx = 0;
  for (uint8_t i = 0; i < 6; i++) {
    if (kOdr[i].hz <= want) idx = i;
  }
  const OdrCode& sel = kOdr[idx];

  const bool wasMeasuring = s_measuring;
  busWrite(bus_, addr_, REG_POWER_CTL, 0);  // ADI: change configuration in standby
  s_measuring = false;
  busWrite(bus_, addr_, REG_BW_RATE, sel.code);   // LOW_POWER = 0 (low-power mode is noisier)
  // FULL_RES, right-justified, INT pins active HIGH (attach RISING), 4-wire SPI.
  busWrite(bus_, addr_, REG_DATA_FORMAT, (uint8_t)(FMT_FULL_RES | rangeCode));
  range_ = rangeCode;
  s_nominalHz = (float)sel.hz;
  s_odrIdx = idx;
  odr_ = s_nominalHz * s_rateCorr[idx];
  if (wasMeasuring) start();
  return odr_;
}

int16_t ADXL345::fullScaleCounts() const {
  // Full resolution: 10/11/12/13-bit signed for +/-2/4/8/16 g.
  return (int16_t)((512 << range_) - 1);
}

bool ADXL345::start() {
  if (!present()) return false;
  bool ok = busWrite(bus_, addr_, REG_FIFO_CTL, FIFO_BYPASS);   // clears old samples
  ok = busWrite(bus_, addr_, REG_FIFO_CTL, FIFO_STREAM | FIFO_WATERMARK) && ok;
  (void)readReg(REG_INT_SOURCE);                                 // drop latched events
  ok = busWrite(bus_, addr_, REG_POWER_CTL, PWR_MEASURE) && ok;  // measure last
  // Read-back catches a sensor that vanished (SPI writes are never ACKed).
  ok = ok && readReg(REG_FIFO_CTL) == (FIFO_STREAM | FIFO_WATERMARK);
  s_measuring = ok;
  s_rate.start();
  s_rate.setNominal(s_nominalHz);
  lastFifoReadUs_ = micros();
  return ok;
}

void ADXL345::stop() {
  if (!present()) return;
  busWrite(bus_, addr_, REG_POWER_CTL, 0);           // standby (~0.1 uA)
  busWrite(bus_, addr_, REG_FIFO_CTL, FIFO_BYPASS);
  s_measuring = false;
}

uint8_t ADXL345::fifoLevel() {
  if (!present()) return 0;
  if (bus_ == BUS_SPI) { while (micros() - lastFifoReadUs_ < kFifoGapUs) {} }
  const uint8_t e = readReg(REG_FIFO_STATUS) & 0x3F; // 33 = 32 + the output register
  return e > 32 ? 32 : e;
}

int ADXL345::readFifo(int16_t* outXYZ, int maxSamples) {
  if (!present() || outXYZ == nullptr || maxSamples <= 0) return 0;
  const uint32_t t0 = micros();
  const bool spi = (bus_ == BUS_SPI);
  if (spi) { while (micros() - lastFifoReadUs_ < kFifoGapUs) {} }

  uint8_t st = 0;
  if (!busRead(bus_, addr_, REG_FIFO_STATUS, &st, 1)) return 0;
  const int entries = st & 0x3F;
  if (entries >= 32) {
    // Full at poll time: OVERRUN says whether a sample was actually replaced.
    if (readReg(REG_INT_SOURCE) & INT_OVERRUN) {
      if (overruns_ < 0xFFFF) overruns_++;
      s_rate.lost();
    }
  }
  const float r = s_rate.ratio((uint32_t)entries);
  if (r > 0.0f) {
    s_rateCorr[s_odrIdx] = r;
    odr_ = s_nominalHz * r;
  }

  int n = entries < maxSamples ? entries : maxSamples;
  if (!spi && n > kI2cMaxPerCall) n = kI2cMaxPerCall;
  int got = 0;
  uint8_t b[6];
  while (got < n) {
    if (spi) { while (micros() - lastFifoReadUs_ < kFifoGapUs) {} }
    const bool ok = busRead(bus_, addr_, REG_DATAX0, b, 6);
    lastFifoReadUs_ = micros();
    if (!ok) break;
    int16_t* o = outXYZ + 3 * got;
    o[0] = sensorbus::le16(b + 0);
    o[1] = sensorbus::le16(b + 2);
    o[2] = sensorbus::le16(b + 4);
    got++;
    if (!spi && (lastFifoReadUs_ - t0) > kI2cBudgetUs) break;  // keep the loop responsive
  }
  s_rate.consumed((uint32_t)got);
  return got;
}

bool ADXL345::readXYZ(int16_t& x, int16_t& y, int16_t& z) {
  x = y = z = 0;
  if (!present()) return false;
  uint8_t b[6];
  bool ok;
  if (s_measuring) {
    // Running in stream mode: this pops the OLDEST FIFO entry (<= 40 ms old
    // at 800 Hz).  Never call it while Acquisition drains the FIFO.
    if (bus_ == BUS_SPI) { while (micros() - lastFifoReadUs_ < kFifoGapUs) {} }
    ok = busRead(bus_, addr_, REG_DATAX0, b, 6);
    lastFifoReadUs_ = micros();
    if (ok) s_rate.consumed(1);
  } else {
    // Standby: the data registers are stale, so take one fresh conversion
    // (wake-up 1.1 ms + 1/ODR, i.e. ~2.5 ms at 800 Hz) and go back to standby.
    ok = busWrite(bus_, addr_, REG_POWER_CTL, PWR_MEASURE);
    busRead(bus_, addr_, REG_DATAX0, b, 6);          // clears a stale DATA_READY
    const uint32_t limitUs = (uint32_t)(2.0e6f / s_nominalHz) + 3000;
    const uint32_t t0 = micros();
    bool ready = false;
    while (ok && !ready) {
      ready = (readReg(REG_INT_SOURCE) & INT_DATA_READY) != 0;
      if (!ready && micros() - t0 > limitUs) ok = false;
    }
    ok = ok && busRead(bus_, addr_, REG_DATAX0, b, 6);
    busWrite(bus_, addr_, REG_POWER_CTL, 0);
  }
  if (!ok) return false;
  x = sensorbus::le16(b + 0);
  y = sensorbus::le16(b + 2);
  z = sensorbus::le16(b + 4);
  return true;
}

bool ADXL345::readG(float& x, float& y, float& z) {
  int16_t rx, ry, rz;
  const bool ok = readXYZ(rx, ry, rz);
  x = rx * LSB_G;
  y = ry * LSB_G;
  z = rz * LSB_G;
  return ok;
}

// Average `count` samples after discarding `settle` (FIFO cleared first, so
// no sample from before a configuration change is used).
static bool adxlAverage(ADXL345& dev, float odrHz, float mean[3]) {
  dev.writeReg(REG_FIFO_CTL, FIFO_BYPASS);
  dev.writeReg(REG_FIFO_CTL, FIFO_STREAM);
  int32_t sum[3] = {0, 0, 0};
  int seen = 0;
  const int total = kStSettle + kStAverage;
  const uint32_t timeoutMs = (uint32_t)(2000.0f * total / odrHz) + 200;
  const uint32_t t0 = millis();
  int16_t s[3 * 8];
  while (seen < total) {
    if (millis() - t0 > timeoutMs) return false;
    const int n = dev.readFifo(s, 8);
    for (int i = 0; i < n && seen < total; i++, seen++) {
      if (seen < kStSettle) continue;
      sum[0] += s[3 * i]; sum[1] += s[3 * i + 1]; sum[2] += s[3 * i + 2];
    }
    if (n == 0) delay(2);                  // ~10 ms per sample at 100 Hz: yield
  }
  for (int a = 0; a < 3; a++) mean[a] = (float)sum[a] / (float)kStAverage;
  return true;
}

bool ADXL345::selfTest(float deltaG[3], bool& pass) {
  pass = false;
  deltaG[0] = deltaG[1] = deltaG[2] = 0.0f;
  if (!present()) return false;

  // Save the configuration so the test is invisible to the rest of the app.
  const uint8_t bw = readReg(REG_BW_RATE), fmt = readReg(REG_DATA_FORMAT);
  const uint8_t fifo = readReg(REG_FIFO_CTL), pwr = readReg(REG_POWER_CTL);
  const uint8_t inten = readReg(REG_INT_ENABLE);
  const bool wasMeasuring = s_measuring;
  const uint16_t savedOverruns = overruns_;
  s_rate.lost();                            // 100 Hz test samples must not skew the ODR estimate

  // Datasheet conditions: normal power, 100 Hz, full resolution +/-16 g.
  bool ok = busWrite(bus_, addr_, REG_POWER_CTL, 0);
  ok = busWrite(bus_, addr_, REG_INT_ENABLE, 0) && ok;
  ok = busWrite(bus_, addr_, REG_BW_RATE, BW_RATE_100HZ) && ok;
  ok = busWrite(bus_, addr_, REG_DATA_FORMAT, FMT_FULL_RES | 0x03) && ok;
  ok = busWrite(bus_, addr_, REG_POWER_CTL, PWR_MEASURE) && ok;
  s_measuring = true;

  float off[3] = {0, 0, 0}, on[3] = {0, 0, 0};
  ok = ok && adxlAverage(*this, 100.0f, off);
  ok = ok && busWrite(bus_, addr_, REG_DATA_FORMAT, FMT_SELF_TEST | FMT_FULL_RES | 0x03);
  ok = ok && adxlAverage(*this, 100.0f, on);

  // Restore (FIFO cleared on the way, so no self-test sample leaks out).
  busWrite(bus_, addr_, REG_POWER_CTL, 0);
  busWrite(bus_, addr_, REG_DATA_FORMAT, (uint8_t)(fmt & ~FMT_SELF_TEST));
  busWrite(bus_, addr_, REG_BW_RATE, bw);
  busWrite(bus_, addr_, REG_INT_ENABLE, inten);
  busWrite(bus_, addr_, REG_FIFO_CTL, FIFO_BYPASS);
  busWrite(bus_, addr_, REG_FIFO_CTL, fifo);
  busWrite(bus_, addr_, REG_POWER_CTL, pwr);
  s_measuring = wasMeasuring;
  overruns_ = savedOverruns;
  s_rate.start();                           // the self-test samples must not count
  s_rate.setNominal(s_nominalHz);
  if (!ok) return false;

  for (int a = 0; a < 3; a++) deltaG[a] = (on[a] - off[a]) * LSB_G;
  pass = deltaG[0] >= kStMinX && deltaG[1] <= kStMaxY && deltaG[2] >= kStMinZ;
  return true;
}

bool ADXL345::enableActivityInterrupt(float thresholdG) {
  if (!present()) return false;
  long t = lroundf(thresholdG / 0.0625f);   // THRESH_ACT: 62.5 mg/LSB
  if (t < 1) t = 1;
  if (t > 255) t = 255;
  const uint8_t ctl = readReg(REG_ACT_INACT_CTL);
  const uint8_t map = readReg(REG_INT_MAP);
  const uint8_t en = readReg(REG_INT_ENABLE);
  // Configure with the source disabled, then enable (datasheet order).
  bool ok = busWrite(bus_, addr_, REG_INT_ENABLE, (uint8_t)(en & ~INT_ACTIVITY));
  ok = busWrite(bus_, addr_, REG_THRESH_ACT, (uint8_t)t) && ok;
  // AC-coupled: compares against the level at enable time, so gravity and
  // mounting angle do not count as activity.
  ok = busWrite(bus_, addr_, REG_ACT_INACT_CTL, (uint8_t)((ctl & 0x0F) | ACT_AC_XYZ)) && ok;
  ok = busWrite(bus_, addr_, REG_INT_MAP, (uint8_t)(map & ~INT_ACTIVITY)) && ok;  // -> INT1
  (void)readReg(REG_INT_SOURCE);
  ok = busWrite(bus_, addr_, REG_INT_ENABLE, (uint8_t)(en | INT_ACTIVITY)) && ok;
  if (!s_measuring) {                        // activity detection needs measure mode
    ok = busWrite(bus_, addr_, REG_POWER_CTL, PWR_MEASURE) && ok;
    s_measuring = true;
  }
  return ok;
}

void ADXL345::disableInterrupts() {
  if (!present()) return;
  busWrite(bus_, addr_, REG_INT_ENABLE, 0);
  (void)readReg(REG_INT_SOURCE);            // release a latched INT pin
}

uint8_t ADXL345::readReg(uint8_t reg) {
  uint8_t v = 0;
  busRead(bus_, addr_, reg, &v, 1);
  return v;
}

void ADXL345::writeReg(uint8_t reg, uint8_t val) {
  busWrite(bus_, addr_, reg, val);
}

void ADXL345::readRegs(uint8_t reg, uint8_t* buf, uint8_t n) {
  busRead(bus_, addr_, reg, buf, n);
}

} // namespace mm
