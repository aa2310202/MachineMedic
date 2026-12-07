// =============================================================================
//  MachineMedic - EnvSensors.h
//  Onboard environmental sensors on Wire1 (minimal register drivers, no libs):
//    HTS221  (Rev1, 0x5F)  temperature + humidity
//    HS3003  (Rev2, 0x44)  temperature + humidity
//    LPS22HB (both, 0x5C)  pressure + temperature
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "../core/Types.h"

namespace mm {

class EnvSensors {
public:
  bool begin();                       // detect + configure (one-shot mode)
  bool present() const { return hasTemp_; }
  bool hasHumidity() const { return hasHum_; }
  bool hasPressure() const { return hasPress_; }
  const char* names() const { return names_; }   // e.g. "HTS221+LPS22HB"
  // Blocking read (<= ~40 ms). Fills NAN for missing quantities.
  bool read(EnvReading& out);

private:
  bool hasTemp_ = false, hasHum_ = false, hasPress_ = false;
  uint8_t humChip_ = 0;               // 0 none, 1 HTS221, 2 HS3003
  char names_[24] = "none";
  // HTS221 calibration
  float hT0_ = 0, hT1_ = 0, hH0_ = 0, hH1_ = 0;
  int16_t hT0out_ = 0, hT1out_ = 0, hH0out_ = 0, hH1out_ = 0;
};

} // namespace mm
