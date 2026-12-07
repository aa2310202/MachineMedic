// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - SensorBus.h   (private helper of the sensor drivers:
//  ADXL345.cpp, OnboardIMU.cpp, EnvSensors.cpp, ExtMic.cpp - not a public
//  interface)
//
//  * I2C register access on any TwoWire bus (Wire = ADXL345 + OLED,
//    Wire1 = onboard IMU + environmental sensors) with every result checked.
//  * RateMeter: measures a sensor's TRUE output data rate while its FIFO is
//    drained.  MEMS parts derive their ODR from an internal RC oscillator that
//    is only accurate to a few percent, and every FFT bin frequency (1X, 2xLF,
//    bearing tones) scales with the sample rate, so the drivers report the
//    measured rate instead of the nominal one once it is known.
//
//  Main-loop context only: mbed's Wire locks an RTOS mutex on every transfer
//  (fatal inside an ISR) and micros() is not meant for interrupt handlers.
// =============================================================================
#pragma once
#include <Arduino.h>
#include <Wire.h>
#include <string.h>

namespace mm {
namespace sensorbus {

// ---------------------------------------------------------------- I2C ------
// Write one register. False on NACK / bus error.
inline bool writeReg(TwoWire& w, uint8_t addr, uint8_t reg, uint8_t val) {
  w.beginTransmission(addr);
  w.write(reg);
  w.write(val);
  return w.endTransmission() == 0;
}

// Read n (1..255) consecutive bytes starting at `reg` (write + repeated start
// + read).  On failure buf is zeroed so callers never act on stale bytes.
inline bool readRegs(TwoWire& w, uint8_t addr, uint8_t reg, uint8_t* buf, size_t n) {
  w.beginTransmission(addr);
  w.write(reg);
  if (w.endTransmission(false) != 0 || w.requestFrom(addr, n) != n) {
    memset(buf, 0, n);
    return false;
  }
  for (size_t i = 0; i < n; i++) buf[i] = (uint8_t)w.read();
  return true;
}

inline bool readReg(TwoWire& w, uint8_t addr, uint8_t reg, uint8_t& val) {
  return readRegs(w, addr, reg, &val, 1);
}

// Address-only presence probe.  NOTE: with no data bytes queued, the mbed
// core's endTransmission() performs a 1-byte READ, not an empty write.
inline bool probe(TwoWire& w, uint8_t addr) {
  w.beginTransmission(addr);
  return w.endTransmission() == 0;
}

// Little-endian signed 16-bit from two register bytes.
inline int16_t le16(const uint8_t* p) {
  return (int16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

// -(v) without the int16 overflow at -32768 (used for axis remapping).
inline int16_t neg16(int16_t v) { return v == INT16_MIN ? INT16_MAX : (int16_t)-v; }

// micros() is derived from HFCLK: only trust it for rate measurements while
// HFCLK runs from the 32 MHz crystal (HFINT is a percent-level RC oscillator).
inline bool hfxoRunning() {
  const uint32_t want = (CLOCK_HFCLKSTAT_SRC_Xtal << CLOCK_HFCLKSTAT_SRC_Pos) |
                        (CLOCK_HFCLKSTAT_STATE_Running << CLOCK_HFCLKSTAT_STATE_Pos);
  return (NRF_CLOCK->HFCLKSTAT & (CLOCK_HFCLKSTAT_SRC_Msk | CLOCK_HFCLKSTAT_STATE_Msk)) == want;
}

// ---------------------------------------------------------- RateMeter ------
// Usage per FIFO session: start() when the FIFO is cleared, lost() when
// samples were dropped (overrun), consumed(n) after reading n samples and
// ratio(pending) right after each FIFO-level read.  The window starts at the
// first poll that sees data (removes the sensor turn-on delay from the
// estimate); the error is then <= 1 sample per window (0.05 % for 2048
// samples).  The window restarts every 30 s so micros() never wraps inside it.
class RateMeter {
public:
  void start() { armed_ = false; ok_ = true; read_ = 0; }
  void lost() { ok_ = false; }
  void consumed(uint32_t n) { read_ += n; }

  // Returns measured/nominal once >= 1 s was observed, else 0 (keep the old
  // correction).  Implausible results (> +/-8 %) are rejected.
  float ratio(uint32_t pending) {
    if (!ok_) return 0.0f;
    const uint32_t now = micros();
    const uint32_t produced = read_ + pending;
    if (!armed_) {
      if (pending == 0) return 0.0f;
      armed_ = true; t0_ = now; base_ = produced;
      return 0.0f;
    }
    const uint32_t dt = now - t0_;
    if (dt < 1000000UL) return 0.0f;
    const float rateHz = (float)(produced - base_) * 1.0e6f / (float)dt;
    if (dt > 30000000UL) { t0_ = now; base_ = produced; }
    if (!hfxoRunning() || nominal_ <= 0.0f) return 0.0f;
    const float r = rateHz / nominal_;
    return (r > 0.92f && r < 1.08f) ? r : 0.0f;
  }
  void setNominal(float hz) { nominal_ = hz; }

private:
  bool armed_ = false, ok_ = false;
  uint32_t t0_ = 0, base_ = 0, read_ = 0;
  float nominal_ = 0.0f;
};

} // namespace sensorbus
} // namespace mm
