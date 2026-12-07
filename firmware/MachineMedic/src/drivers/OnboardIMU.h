// =============================================================================
//  MachineMedic - OnboardIMU.h
//  Onboard IMU of the Nano 33 BLE Sense on Wire1, auto-detected:
//    Rev1: LSM9DS1  (accel/gyro 0x6B, WHO_AM_I 0x0F = 0x68; mag 0x1E)
//    Rev2: BMI270   (0x68, CHIP_ID 0x00 = 0x24) + BMM150 mag (0x10)
//  Rev2 init uses the Arduino_BMI270_BMM150 library (config-file upload), then
//  reconfigures ODR/range/FIFO with direct register writes.
//  The IMU sits on the Nano PCB (not on the nut), so it is a secondary
//  vibration channel; it is also used for tilt and orientation.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>

namespace mm {

class OnboardIMU {
public:
  enum Chip : uint8_t { CHIP_NONE = 0, CHIP_LSM9DS1 = 1, CHIP_BMI270 = 2 };

  bool begin();                          // Wire1 must be begun (App does it)
  bool present() const { return chip_ != CHIP_NONE; }
  Chip chip() const { return chip_; }
  uint8_t boardRev() const;              // 1 (LSM9DS1), 2 (BMI270) or 0
  const char* chipName() const;          // "LSM9DS1", "BMI270+BMM150", "none"

  // odrLevel 0..3 -> LSM9DS1 {119,238,476,952} Hz, BMI270 {100,200,400,800} Hz
  // rangeCode 0..3 -> +/-2/4/8/16 g.  Returns actual accel ODR (Hz).
  float configure(uint8_t odrLevel, uint8_t rangeCode, bool gyroOn, bool magOn);
  float odrHz() const { return odr_; }
  float accelLsbToG() const { return lsbG_; }
  int16_t fullScaleCounts() const { return 32767; }

  bool start();                          // accel streaming through the FIFO
  void stop();
  int readFifo(int16_t* outXYZ, int maxSamples);   // interleaved raw accel counts
  uint16_t overruns() const { return overruns_; }
  void clearOverruns() { overruns_ = 0; }

  bool readAccel(float& x, float& y, float& z);    // g   (direct register read)
  bool readGyro(float& x, float& y, float& z);     // deg/s (needs gyroOn)
  bool readMag(float& x, float& y, float& z);      // uT  (needs magOn)

private:
  Chip chip_ = CHIP_NONE;
  float odr_ = 0;
  float lsbG_ = 0.000122f;
  float gyroLsb_ = 0.0f;
  bool gyroOn_ = false, magOn_ = false;
  uint16_t overruns_ = 0;
};

} // namespace mm
