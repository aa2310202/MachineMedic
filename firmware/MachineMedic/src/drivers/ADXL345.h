// =============================================================================
//  MachineMedic - ADXL345.h
//  Register-level driver for the ADXL345 with bus detection:
//    I2C (Keyestudio KS0012 5-pin module: only I2C is broken out; shares Wire
//    with the OLED; ODR <= 800 Hz recommended, 1600 Hz experimental) or
//    4-wire SPI (8-pin GY-291-type boards; up to 3200 Hz).
//  Uses FIFO stream mode, polled (no interrupt pins on the KS0012), so samples
//  are never lost between service() calls.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "../config/BoardConfig.h"

namespace mm {

class ADXL345 {
public:
  enum Bus : uint8_t { BUS_NONE = 0, BUS_SPI = 1, BUS_I2C = 2 };

  // busPref: 0 = auto (I2C 0x53, 0x1D on Wire first, then SPI with
  // CS = MM_PIN_ADXL_CS, mode 3, MM_ADXL_SPI_HZ), 1 = I2C only, 2 = SPI only.
  // Wire must already be begun at 400 kHz. Checks DEVID == 0xE5 and leaves
  // the device in standby. Returns true if found.
  bool begin(uint8_t busPref = 0);
  bool present() const { return bus_ != BUS_NONE; }
  Bus bus() const { return bus_; }
  const char* busName() const;          // "SPI", "I2C 0x53", "none"
  uint8_t i2cAddress() const { return addr_; }

  // rangeCode 0..3 = +/-2/4/8/16 g, always FULL_RES (3.9 mg/LSB).
  // odrHz in {100,200,400,800,1600,3200}; on I2C clamps to MM_ADXL_I2C_MAX_ODR.
  // Returns the ODR actually configured (Hz).
  float configure(uint16_t odrHz, uint8_t rangeCode);
  float odrHz() const { return odr_; }
  float lsbToG() const { return 0.0039f; }
  int16_t fullScaleCounts() const;      // clip threshold in counts for the range

  bool start();                         // clear FIFO, stream mode, measure on
  void stop();                          // standby

  // Drain every sample currently in the FIFO (max maxSamples) into outXYZ as
  // interleaved x,y,z int16 (raw counts). Returns triplets read.
  // Must be called at least every ~25/odr seconds while running.
  int readFifo(int16_t* outXYZ, int maxSamples);
  uint8_t fifoLevel();                  // entries waiting (0..32)
  uint16_t overruns() const { return overruns_; } // FIFO found full (possible loss)
  void clearOverruns() { overruns_ = 0; }

  bool readXYZ(int16_t& x, int16_t& y, int16_t& z); // one sample from DATAX0..
  bool readG(float& x, float& y, float& z);         // same, in g (no calibration)

  // Datasheet self-test (SELF_TEST bit): deltaG = on - off per axis (g).
  // pass = every axis reached the datasheet's minimum change (scaled for
  // VS = 3.3 V); exceeding the maximum is not a failure per ADI.
  bool selfTest(float deltaG[3], bool& pass);

  // Activity interrupt on INT1 (threshold 62.5 mg/LSB), e.g. for wake / trigger.
  bool enableActivityInterrupt(float thresholdG);
  void disableInterrupts();

  uint8_t readReg(uint8_t reg);
  void writeReg(uint8_t reg, uint8_t val);
  void readRegs(uint8_t reg, uint8_t* buf, uint8_t n);

private:
  Bus bus_ = BUS_NONE;
  uint8_t addr_ = 0;
  float odr_ = 0;
  uint8_t range_ = 3;
  uint16_t overruns_ = 0;
  uint32_t lastFifoReadUs_ = 0;
};

} // namespace mm
