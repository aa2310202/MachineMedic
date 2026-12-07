// =============================================================================
//  MachineMedic - ui_snapshots/shim/Wire.h
//  Fake I2C bus for the host build: an "OLED" answers at 0x3C (unless the TFT
//  pass switched it off) so Display::begin() takes the normal path; all
//  transfers go nowhere.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include "Arduino.h"

extern bool g_hostOledPresent;         // host_fakes.cpp (TFT snapshots: no OLED)

class TwoWire {
public:
  void begin() {}
  void end() {}
  void setClock(uint32_t) {}
  void beginTransmission(uint8_t addr) { addr_ = addr; }
  uint8_t endTransmission(bool = true) { return (addr_ == 0x3C && g_hostOledPresent) ? 0 : 2; }
  size_t write(uint8_t) { return 1; }
  size_t write(const uint8_t*, size_t n) { return n; }
  uint8_t requestFrom(uint8_t, uint8_t n, bool = true) { return n; }
  int available() { return 0; }
  int read() { return 0; }
private:
  uint8_t addr_ = 0;
};
extern TwoWire Wire;
extern TwoWire Wire1;
