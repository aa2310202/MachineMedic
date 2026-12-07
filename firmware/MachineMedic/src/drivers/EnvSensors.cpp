// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - EnvSensors.cpp
//  Minimal register drivers for the environmental sensors on Wire1:
//    HTS221  (Rev1, 0x5F) humidity + temperature, one-shot, factory
//            calibration 0x30-0x3F (two-point linear interpolation)
//    HS3003  (Rev2, 0x44) humidity + temperature: measurement request (MR),
//            wait ~35 ms, data fetch (DF) of 4 bytes with status bits
//    LPS22HB (both, 0x5C) pressure + temperature, one-shot
//  read() starts every conversion first and then waits once, so the whole
//  read stays at ~35-40 ms.  The humidity chip's temperature is preferred
//  (the LPS22HB sits next to the nRF52840 and reads warmer); missing
//  quantities are NAN.
//
//  HS3003 measurement request: the datasheet MR is an address-only WRITE, but
//  with no data queued the mbed core's endTransmission() performs a 1-byte
//  READ instead (see SensorBus.h).  Method 1 is a write carrying one dummy
//  0x00 byte (the address+W header is the request; outside its 10 ms
//  power-up programming window the HS300x ignores command bytes) - exactly
//  what Arduino_HS300x 1.0.1 sends on this board, so it is tried first.
//  Method 0 is the address-only transaction (on mbed: that 1-byte read).
//  begin() keeps the first method that returns fresh data (status 00), and
//  read() switches method whenever a fetch comes back stale.
//  Data fetch: status = bits 7:6 of the FIRST byte (00 fresh, 01 stale), as
//  in the datasheet; 0x3FFF in either 14-bit word means "no measurement yet"
//  (Arduino_HS300x rejects that too).
//  Main-loop context only; never while a capture runs (blocking ~40 ms).
// =============================================================================
#include "EnvSensors.h"
#include <Wire.h>
#include <math.h>
#include <stdio.h>
#include "SensorBus.h"

namespace mm {

namespace {

namespace sb = sensorbus;

// ---- HTS221 ------------------------------------------------------------------
constexpr uint8_t HTS_ADDR = 0x5F, HTS_WHO_AM_I = 0x0F, HTS_ID = 0xBC;
constexpr uint8_t HTS_CTRL1 = 0x20, HTS_CTRL2 = 0x21, HTS_HUM_OUT = 0x28, HTS_CALIB = 0x30;
constexpr uint8_t HTS_AUTO_INC = 0x80;       // sub-address MSB = auto-increment
constexpr uint8_t HTS_CTRL1_ONESHOT = 0x84;  // PD = 1, BDU = 1, ODR = one-shot
constexpr uint8_t HTS_ONE_SHOT = 0x01;       // CTRL2 bit 0, self-clearing

// ---- HS3003 ------------------------------------------------------------------
constexpr uint8_t  HS_ADDR = 0x44;
constexpr uint32_t HS_MEAS_MS = 35;          // 14-bit RH + T conversion (with margin)

// ---- LPS22HB -----------------------------------------------------------------
constexpr uint8_t LPS_ADDR = 0x5C, LPS_WHO_AM_I = 0x0F, LPS_ID = 0xB1;
constexpr uint8_t LPS_CTRL1 = 0x10, LPS_CTRL2 = 0x11, LPS_PRESS_OUT = 0x28;
constexpr uint8_t LPS_CTRL1_ONESHOT = 0x02;  // ODR = 000 (one-shot), BDU = 1
constexpr uint8_t LPS_CTRL2_TRIGGER = 0x11;  // IF_ADD_INC (default 1) | ONE_SHOT

constexpr uint32_t kReadTimeoutMs = 40;

uint8_t s_hsMethod = 1;                      // HS3003 MR method that last gave fresh data

bool hsRequest(uint8_t method) {
  if (method == 0) return sb::probe(Wire1, HS_ADDR);
  Wire1.beginTransmission(HS_ADDR);
  Wire1.write((uint8_t)0x00);
  return Wire1.endTransmission() == 0;
}

// Data fetch: status (bits 7:6 of byte 0: 00 fresh, 01 stale), 14-bit RH, 14-bit T.
bool hsFetch(float& tC, float& rh, bool& fresh) {
  fresh = false;
  uint8_t b[4];
  if (Wire1.requestFrom(HS_ADDR, (size_t)4) != 4) return false;
  for (uint8_t& v : b) v = (uint8_t)Wire1.read();
  const uint8_t status = b[0] >> 6;
  if (status > 1) return false;
  const uint16_t rawH = (uint16_t)(((b[0] & 0x3F) << 8) | b[1]);
  const uint16_t rawT = (uint16_t)(((b[2] << 8) | b[3]) >> 2);
  if (rawH == 0x3FFF || rawT == 0x3FFF) return false;     // no conversion result yet
  rh = (float)rawH / 16383.0f * 100.0f;
  tC = (float)rawT / 16383.0f * 165.0f - 40.0f;
  fresh = (status == 0);
  return true;
}

// One complete blocking HS3003 cycle (used by begin() to pick the method).
bool hsMeasure(uint8_t method) {
  if (!hsRequest(method)) return false;
  delay(HS_MEAS_MS);
  float t, h;
  bool fresh;
  return hsFetch(t, h, fresh) && fresh;
}

inline bool validTemp(float t) { return t > -45.0f && t < 130.0f; }

} // namespace

// ============================================================================
bool EnvSensors::begin() {
  hasTemp_ = hasHum_ = hasPress_ = false;
  humChip_ = 0;
  uint8_t id = 0;

  if (sb::readReg(Wire1, HTS_ADDR, HTS_WHO_AM_I, id) && id == HTS_ID) {
    uint8_t c[16];
    if (sb::readRegs(Wire1, HTS_ADDR, HTS_CALIB | HTS_AUTO_INC, c, sizeof(c)) &&
        sb::writeReg(Wire1, HTS_ADDR, HTS_CTRL1, HTS_CTRL1_ONESHOT)) {
      hH0_ = c[0] / 2.0f;                                     // H0_rH_x2
      hH1_ = c[1] / 2.0f;                                     // H1_rH_x2
      hT0_ = (float)(((c[5] & 0x03) << 8) | c[2]) / 8.0f;     // T0_degC_x8 + msb bits
      hT1_ = (float)(((c[5] & 0x0C) << 6) | c[3]) / 8.0f;     // T1_degC_x8 + msb bits
      hH0out_ = sb::le16(c + 6);                              // H0_T0_OUT
      hH1out_ = sb::le16(c + 10);                             // H1_T0_OUT
      hT0out_ = sb::le16(c + 12);                             // T0_OUT
      hT1out_ = sb::le16(c + 14);                             // T1_OUT
      humChip_ = 1;
    }
  } else if (sb::probe(Wire1, HS_ADDR)) {
    humChip_ = 2;
    s_hsMethod = hsMeasure(1) ? 1 : (hsMeasure(0) ? 0 : 1);
  }

  if (sb::readReg(Wire1, LPS_ADDR, LPS_WHO_AM_I, id) && id == LPS_ID &&
      sb::writeReg(Wire1, LPS_ADDR, LPS_CTRL1, LPS_CTRL1_ONESHOT)) {
    hasPress_ = true;
  }

  hasHum_ = humChip_ != 0;
  hasTemp_ = hasHum_ || hasPress_;            // the LPS22HB also measures temperature
  const char* hum = humChip_ == 1 ? "HTS221" : humChip_ == 2 ? "HS3003" : "";
  if (hasHum_ && hasPress_) snprintf(names_, sizeof(names_), "%s+LPS22HB", hum);
  else if (hasHum_)         snprintf(names_, sizeof(names_), "%s", hum);
  else if (hasPress_)       snprintf(names_, sizeof(names_), "LPS22HB");
  else                      snprintf(names_, sizeof(names_), "none");
  return present();
}

bool EnvSensors::read(EnvReading& out) {
  out.valid = false;
  out.tempC = NAN;
  out.humidity = NAN;
  out.pressureHpa = NAN;
  out.tMs = millis();
  if (!hasTemp_ && !hasPress_) return false;

  // 1) Start every conversion so they run in parallel.
  bool htsGo = false, hsGo = false, lpsGo = false;
  if (humChip_ == 1) htsGo = sb::writeReg(Wire1, HTS_ADDR, HTS_CTRL2, HTS_ONE_SHOT);
  if (humChip_ == 2) hsGo = hsRequest(s_hsMethod);
  if (hasPress_) lpsGo = sb::writeReg(Wire1, LPS_ADDR, LPS_CTRL2, LPS_CTRL2_TRIGGER);
  const uint32_t t0 = millis();

  // 2) Wait for all of them (ONE_SHOT bits self-clear; HS3003 has no flag).
  bool htsDone = !htsGo, lpsDone = !lpsGo, hsDue = !hsGo;
  while (!(htsDone && lpsDone && hsDue)) {
    delay(2);                                 // yields to the BLE thread
    uint8_t v = 0;
    if (!htsDone) htsDone = sb::readReg(Wire1, HTS_ADDR, HTS_CTRL2, v) && !(v & HTS_ONE_SHOT);
    if (!lpsDone) lpsDone = sb::readReg(Wire1, LPS_ADDR, LPS_CTRL2, v) && !(v & 0x01);
    const uint32_t dt = millis() - t0;
    if (!hsDue) hsDue = dt >= HS_MEAS_MS;
    if (dt >= kReadTimeoutMs) break;
  }

  // 3) Collect.
  float humT = NAN, hum = NAN, lpsT = NAN, press = NAN;
  if (htsGo && htsDone) {
    uint8_t b[4];
    if (sb::readRegs(Wire1, HTS_ADDR, HTS_HUM_OUT | HTS_AUTO_INC, b, sizeof(b))) {
      const int16_t hOut = sb::le16(b), tOut = sb::le16(b + 2);
      if (hT1out_ != hT0out_) {
        humT = hT0_ + (hT1_ - hT0_) * (float)(tOut - hT0out_) / (float)(hT1out_ - hT0out_);
      }
      if (hH1out_ != hH0out_) {
        hum = hH0_ + (hH1_ - hH0_) * (float)(hOut - hH0out_) / (float)(hH1out_ - hH0out_);
        hum = hum < 0.0f ? 0.0f : (hum > 100.0f ? 100.0f : hum);
      }
    }
  }
  if (hsGo && hsDue) {
    float t, h;
    bool fresh = false;
    if (hsFetch(t, h, fresh) && fresh) {
      humT = t;
      hum = h;
    } else {
      s_hsMethod ^= 1;                        // stale: try the other request form next time
    }
  }
  if (lpsGo && lpsDone) {
    uint8_t b[5];
    if (sb::readRegs(Wire1, LPS_ADDR, LPS_PRESS_OUT, b, sizeof(b))) {
      int32_t raw = (int32_t)((uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16));
      if (raw & 0x800000) raw -= 0x1000000;  // 24-bit two's complement
      const float p = (float)raw / 4096.0f;   // hPa
      if (p > 260.0f && p < 1260.0f) press = p;
      lpsT = (float)sb::le16(b + 3) / 100.0f;
    }
  }

  if (!validTemp(humT)) humT = NAN;
  if (!validTemp(lpsT)) lpsT = NAN;
  out.tempC = isnan(humT) ? lpsT : humT;
  out.humidity = hum;
  out.pressureHpa = press;
  out.valid = !isnan(out.tempC) || !isnan(out.humidity) || !isnan(out.pressureHpa);
  return out.valid;
}

} // namespace mm
