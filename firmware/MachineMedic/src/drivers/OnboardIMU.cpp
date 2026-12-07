// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - OnboardIMU.cpp
//  Onboard IMU on Wire1, detected at begin():
//
//  Rev1 LSM9DS1 (accel/gyro 0x6B, magnetometer 0x1E) - plain register driver.
//    FIFO (32 slots) in continuous mode, read through the output registers:
//    one 6-byte read of OUT_X_XL per sample (the FIFO has no data port).
//    With the gyro on, both sensors run at ODR_G and every FIFO slot holds a
//    gyro triplet AND an accel triplet: readFifo() then reads OUT_X_G and
//    OUT_X_XL for every slot (gyro first, as the slot is laid out) so both
//    stay in step, returns the accel triplets and keeps the newest gyro
//    triplet for readGyro().  That doubles the bus time per sample, so with
//    the gyro on prefer odrLevel <= 2 (476 Hz).
//    Multi-byte reads set the sub-address MSB like Arduino_LSM9DS1 does: the
//    magnetometer needs it for auto-increment, the accel/gyro part accepts it.
//
//  Rev2 BMI270 (0x68) + BMM150 (0x10).  The BMI270 needs an 8 KB config file
//    upload, so begin() lets Arduino_BMI270_BMM150 do the init (once, at
//    boot: it re-creates the Wire1 object) and then owns the chip with direct
//    register writes: advanced power save off, ACC_CONF/ACC_RANGE as
//    requested, header-less accel-only FIFO (2 KB, 6 bytes per frame) read in
//    bursts from FIFO_DATA.  Counts are scaled with the range set here (the
//    library's readAcceleration() assumes +/-4 g).  The magnetometer stays a
//    library job (it holds the BMM150 trim data); it sleeps unless magOn.
//
//  Axes: Rev2 data are remapped exactly like Arduino_BMI270_BMM150 does on the
//  Nano 33 BLE (x = -y_chip, y = -x_chip), so both board revisions report the
//  same board axes as the official libraries.  Magnetometer axes are as each
//  chip / library delivers them.
//
//  The true ODR is measured while the FIFO is drained (SensorBus.h RateMeter).
//  stop() only ends FIFO streaming: the accelerometer keeps running so
//  readAccel() always returns fresh data for the tilt / level screens.
//  File-static state: the firmware has exactly one onboard IMU (g_imu).
// =============================================================================
#include "OnboardIMU.h"
#include <Wire.h>
#include <math.h>
#include <Arduino_BMI270_BMM150.h>
#include "../config/BoardConfig.h"
#include "../core/Log.h"
#include "SensorBus.h"

namespace mm {

namespace {

namespace sb = sensorbus;

// ---- LSM9DS1 ---------------------------------------------------------------
constexpr uint8_t LSM_AG = 0x6B, LSM_M = 0x1E;
constexpr uint8_t LSM_WHO_AM_I = 0x0F, LSM_AG_ID = 0x68, LSM_M_ID = 0x3D;
constexpr uint8_t LSM_CTRL_REG1_G  = 0x10;
constexpr uint8_t LSM_OUT_X_G      = 0x18;
constexpr uint8_t LSM_CTRL_REG6_XL = 0x20;
constexpr uint8_t LSM_CTRL_REG8    = 0x22;
constexpr uint8_t LSM_CTRL_REG9    = 0x23;
constexpr uint8_t LSM_OUT_X_XL     = 0x28;
constexpr uint8_t LSM_FIFO_CTRL    = 0x2E;
constexpr uint8_t LSM_FIFO_SRC     = 0x2F;
constexpr uint8_t LSM_CTRL_REG1_M  = 0x20;
constexpr uint8_t LSM_CTRL_REG2_M  = 0x21;
constexpr uint8_t LSM_CTRL_REG3_M  = 0x22;
constexpr uint8_t LSM_CTRL_REG4_M  = 0x23;
constexpr uint8_t LSM_OUT_X_M      = 0x28;
constexpr uint8_t LSM_AUTO_INC     = 0x80;
constexpr uint8_t LSM_REG8_RESET   = 0x05;   // SW_RESET | IF_ADD_INC
constexpr uint8_t LSM_REG8_BDU_INC = 0x44;   // BDU | IF_ADD_INC
constexpr uint8_t LSM_REG9_FIFO_EN = 0x02;
constexpr uint8_t LSM_FIFO_BYPASS  = 0x00;   // also empties the FIFO
constexpr uint8_t LSM_FIFO_CONT    = 0xC0;   // FMODE 110: continuous (newest 32 kept)
constexpr uint8_t LSM_FIFO_OVRN    = 0x40;
constexpr uint8_t LSM_GYRO_2000DPS = 0x18;   // FS_G = 11
constexpr uint8_t LSM_M_RESET      = 0x0C;   // REBOOT | SOFT_RST
constexpr uint8_t LSM_M_REG1_20HZ  = 0xB4;   // temp comp, medium perf XY, 20 Hz
constexpr uint8_t LSM_M_REG4_MED   = 0x04;   // medium perf Z
constexpr uint8_t LSM_M_CONT       = 0x00;
constexpr uint8_t LSM_M_OFF        = 0x03;
constexpr float   LSM_M_UT_LSB     = 0.014f;  // +/-4 gauss: 0.14 mgauss/LSB
constexpr float   LSM_G_DPS_LSB    = 0.070f;  // +/-2000 dps
const uint8_t kLsmOdrCode[4] = {3, 4, 5, 6};             // 119/238/476/952 Hz
const float   kLsmOdrHz[4]   = {119.0f, 238.0f, 476.0f, 952.0f};
const uint8_t kLsmFsBits[4]  = {0, 2, 3, 1};             // FS_XL for 2/4/8/16 g
const float   kLsmLsbG[4]    = {0.061e-3f, 0.122e-3f, 0.244e-3f, 0.732e-3f};

// ---- BMI270 / BMM150 ---------------------------------------------------------
constexpr uint8_t BMI_ADDR = 0x68, BMI_CHIP_ID_VAL = 0x24;
constexpr uint8_t BMI_CHIP_ID      = 0x00;
constexpr uint8_t BMI_ACC_X        = 0x0C;
constexpr uint8_t BMI_GYR_X        = 0x12;
constexpr uint8_t BMI_EVENT        = 0x1B;
constexpr uint8_t BMI_INT_STATUS   = 0x21;   // INTERNAL_STATUS
constexpr uint8_t BMI_FIFO_LENGTH  = 0x24;
constexpr uint8_t BMI_FIFO_DATA    = 0x26;   // no auto-increment: a burst streams the FIFO
constexpr uint8_t BMI_ACC_CONF     = 0x40;
constexpr uint8_t BMI_ACC_RANGE    = 0x41;
constexpr uint8_t BMI_GYR_RANGE    = 0x43;
constexpr uint8_t BMI_FIFO_DOWNS   = 0x45;
constexpr uint8_t BMI_FIFO_CONFIG0 = 0x48;
constexpr uint8_t BMI_FIFO_CONFIG1 = 0x49;
constexpr uint8_t BMI_PWR_CONF     = 0x7C;
constexpr uint8_t BMI_PWR_CTRL     = 0x7D;
constexpr uint8_t BMI_CMD          = 0x7E;
constexpr uint8_t BMI_INIT_OK      = 0x01;   // INTERNAL_STATUS.message
constexpr uint8_t BMI_CMD_FIFO_FLUSH = 0xB0;
constexpr uint8_t BMI_ACC_PERF_NORM = 0xA0;  // filter_perf=1, bwp=2 (normal, -3 dB ~0.4 x ODR)
constexpr uint8_t BMI_FIFO_DOWNS_FILT = 0x88; // filtered accel+gyro data, no downsampling
constexpr uint8_t BMI_FIFO_ACC_ONLY = 0x40;  // acc_en, header-less
constexpr uint8_t BMI_PWR_ACC = 0x04, BMI_PWR_GYR = 0x02;
constexpr size_t  kBmiFifoBytes = 2048;
const uint8_t kBmiOdrCode[4] = {0x08, 0x09, 0x0A, 0x0B};  // 100/200/400/800 Hz
constexpr float   BMI_G_DPS_LSB = 1.0f / 16.384f;          // +/-2000 dps
constexpr uint8_t BMM_ADDR = 0x10, BMM_CHIP_ID = 0x40, BMM_CHIP_ID_VAL = 0x32;
constexpr uint8_t BMM_OP_MODE = 0x4C, BMM_OP_NORMAL = 0x00, BMM_OP_SLEEP = 0x06;

// ---- per-call bus budget ------------------------------------------------------
constexpr uint32_t kBudgetUs = 3000;          // keep Acquisition::service() short
constexpr int kBmiMaxFrames = 20;             // 120 bytes (~2.7 ms at 400 kHz)

bool  s_streaming = false;
bool  s_magPresent = false;
float s_nominalHz = 0.0f;
float s_rateCorr[4] = {1, 1, 1, 1};          // measured / nominal per odrLevel
uint8_t s_odrLevel = 3;
sb::RateMeter s_rate;
int16_t s_lastAcc[3] = {0, 0, 0};             // newest FIFO samples (LSM9DS1 while streaming)
int16_t s_lastGyro[3] = {0, 0, 0};
bool  s_lastValid = false;

inline bool lsmRead(uint8_t dev, uint8_t reg, uint8_t* b, size_t n) {
  return sb::readRegs(Wire1, dev, (uint8_t)(reg | (n > 1 ? LSM_AUTO_INC : 0)), b, n);
}
inline bool lsmWrite(uint8_t dev, uint8_t reg, uint8_t v) { return sb::writeReg(Wire1, dev, reg, v); }
inline bool bmiRead(uint8_t reg, uint8_t* b, size_t n) { return sb::readRegs(Wire1, BMI_ADDR, reg, b, n); }
inline bool bmiWrite(uint8_t reg, uint8_t v) {
  const bool ok = sb::writeReg(Wire1, BMI_ADDR, reg, v);
  delayMicroseconds(2);                       // >= 2 us between writes (power save is off)
  return ok;
}

// Chip triplet -> board axes (Rev2 remap of Arduino_BMI270_BMM150 on the Nano 33 BLE).
inline void bmiRemap(const uint8_t* b, int16_t out[3]) {
  const int16_t cx = sb::le16(b), cy = sb::le16(b + 2), cz = sb::le16(b + 4);
  out[0] = sb::neg16(cy);
  out[1] = sb::neg16(cx);
  out[2] = cz;
}
inline void lsmTriplet(const uint8_t* b, int16_t out[3]) {
  out[0] = sb::le16(b); out[1] = sb::le16(b + 2); out[2] = sb::le16(b + 4);
}

} // namespace

// ============================================================================
bool OnboardIMU::begin() {
  chip_ = CHIP_NONE;
  s_streaming = false;
  s_magPresent = false;
  for (float& c : s_rateCorr) c = 1.0f;
  s_lastValid = false;
  overruns_ = 0;
  uint8_t id = 0;

  if (sb::readReg(Wire1, LSM_AG, LSM_WHO_AM_I, id) && id == LSM_AG_ID) {
    lsmWrite(LSM_AG, LSM_CTRL_REG8, LSM_REG8_RESET);
    if (sb::readReg(Wire1, LSM_M, LSM_WHO_AM_I, id) && id == LSM_M_ID) {
      s_magPresent = true;
      lsmWrite(LSM_M, LSM_CTRL_REG2_M, LSM_M_RESET);
    }
    delay(10);                                // reset / reboot time
    lsmWrite(LSM_AG, LSM_CTRL_REG8, LSM_REG8_BDU_INC);
    lsmWrite(LSM_AG, LSM_CTRL_REG1_G, 0);     // gyro off until configure(gyroOn)
    if (s_magPresent) lsmWrite(LSM_M, LSM_CTRL_REG3_M, LSM_M_OFF);
    chip_ = CHIP_LSM9DS1;
  } else if (sb::readReg(Wire1, BMI_ADDR, BMI_CHIP_ID, id) && id == BMI_CHIP_ID_VAL) {
    // ~1 s: soft reset + 8 KB config upload at 100 kHz.  Its return value is
    // unreliable (the BMM150 result overwrites BMI270 errors), so the BMI270
    // is verified through INTERNAL_STATUS below.
    (void)IMU_BMI270_BMM150.begin(BOSCH_ACCEL_AND_MAGN);
    Wire1.setClock(MM_I2C_CLOCK_HZ);          // begin() re-created Wire1 at 100 kHz
    uint8_t st = 0;
    if (!(sb::readReg(Wire1, BMI_ADDR, BMI_CHIP_ID, id) && id == BMI_CHIP_ID_VAL &&
          sb::readReg(Wire1, BMI_ADDR, BMI_INT_STATUS, st) && (st & 0x0F) == BMI_INIT_OK)) {
      logf("IMU: BMI270 init failed (status 0x%02X)", st);
      return false;
    }
    s_magPresent = sb::readReg(Wire1, BMM_ADDR, BMM_CHIP_ID, id) && id == BMM_CHIP_ID_VAL;
    // Advanced power save adds 450 us waits around every register access
    // and stalls the FIFO: turn it off, then wait for it to take effect.
    bmiWrite(BMI_PWR_CONF, 0x00);
    delayMicroseconds(1000);
    bmiWrite(BMI_FIFO_CONFIG1, 0x00);
    bmiWrite(BMI_FIFO_CONFIG0, 0x00);         // stop_on_full = 0: keep the newest data
    bmiWrite(BMI_FIFO_DOWNS, BMI_FIFO_DOWNS_FILT);
    chip_ = CHIP_BMI270;
  } else {
    return false;
  }
  configure(3, 1, false, false);              // defaults until Acquisition configures
  return true;
}

uint8_t OnboardIMU::boardRev() const {
  return chip_ == CHIP_LSM9DS1 ? 1 : chip_ == CHIP_BMI270 ? 2 : 0;
}

const char* OnboardIMU::chipName() const {
  switch (chip_) {
    case CHIP_LSM9DS1: return "LSM9DS1";
    case CHIP_BMI270:  return s_magPresent ? "BMI270+BMM150" : "BMI270";
    default:           return "none";
  }
}

float OnboardIMU::configure(uint8_t odrLevel, uint8_t rangeCode, bool gyroOn, bool magOn) {
  if (!present()) return 0.0f;
  if (odrLevel > 3) odrLevel = 3;
  if (rangeCode > 3) rangeCode = 3;
  const bool wasStreaming = s_streaming;
  if (wasStreaming) stop();
  magOn = magOn && s_magPresent;

  if (chip_ == CHIP_LSM9DS1) {
    const uint8_t odr = (uint8_t)(kLsmOdrCode[odrLevel] << 5);
    // BW_SCAL_ODR = 0: the anti-alias filter follows the ODR (408 Hz at 952 Hz).
    lsmWrite(LSM_AG, LSM_CTRL_REG6_XL, (uint8_t)(odr | (kLsmFsBits[rangeCode] << 3)));
    // Gyro on => accel + gyro both run at ODR_G, so give it the same rate.
    lsmWrite(LSM_AG, LSM_CTRL_REG1_G, gyroOn ? (uint8_t)(odr | LSM_GYRO_2000DPS) : 0);
    if (s_magPresent) {
      if (magOn) {
        lsmWrite(LSM_M, LSM_CTRL_REG1_M, LSM_M_REG1_20HZ);
        lsmWrite(LSM_M, LSM_CTRL_REG2_M, 0x00);          // +/-4 gauss
        lsmWrite(LSM_M, LSM_CTRL_REG4_M, LSM_M_REG4_MED);
        lsmWrite(LSM_M, LSM_CTRL_REG3_M, LSM_M_CONT);
      } else {
        lsmWrite(LSM_M, LSM_CTRL_REG3_M, LSM_M_OFF);
      }
    }
    s_nominalHz = kLsmOdrHz[odrLevel];
    lsbG_ = kLsmLsbG[rangeCode];
    gyroLsb_ = LSM_G_DPS_LSB;
  } else {
    bmiWrite(BMI_ACC_CONF, (uint8_t)(BMI_ACC_PERF_NORM | kBmiOdrCode[odrLevel]));
    bmiWrite(BMI_ACC_RANGE, rangeCode);                  // 0..3 = 2/4/8/16 g
    bmiWrite(BMI_GYR_RANGE, 0x00);                       // +/-2000 dps (library default)
    bmiWrite(BMI_PWR_CTRL, (uint8_t)(BMI_PWR_ACC | (gyroOn ? BMI_PWR_GYR : 0)));
    uint8_t ev = 0;
    if (sb::readReg(Wire1, BMI_ADDR, BMI_EVENT, ev) && ((ev >> 2) & 0x07) != 0) {
      logf("IMU: BMI270 config error %u", (unsigned)((ev >> 2) & 0x07));
    }
    if (s_magPresent) sb::writeReg(Wire1, BMM_ADDR, BMM_OP_MODE, magOn ? BMM_OP_NORMAL : BMM_OP_SLEEP);
    s_nominalHz = (float)(100U << odrLevel);
    lsbG_ = (float)(2 << rangeCode) / 32768.0f;          // 16384/8192/4096/2048 LSB/g
    gyroLsb_ = BMI_G_DPS_LSB;
  }
  gyroOn_ = gyroOn;
  magOn_ = magOn;
  s_odrLevel = odrLevel;
  odr_ = s_nominalHz * s_rateCorr[odrLevel];
  if (wasStreaming) start();
  return odr_;
}

bool OnboardIMU::start() {
  if (!present()) return false;
  bool ok;
  if (chip_ == CHIP_LSM9DS1) {
    ok = lsmWrite(LSM_AG, LSM_FIFO_CTRL, LSM_FIFO_BYPASS);
    ok = lsmWrite(LSM_AG, LSM_CTRL_REG9, LSM_REG9_FIFO_EN) && ok;
    ok = lsmWrite(LSM_AG, LSM_FIFO_CTRL, LSM_FIFO_CONT) && ok;
  } else {
    ok = bmiWrite(BMI_FIFO_CONFIG1, BMI_FIFO_ACC_ONLY);
    ok = bmiWrite(BMI_CMD, BMI_CMD_FIFO_FLUSH) && ok;
  }
  s_streaming = ok;
  s_lastValid = false;
  s_rate.start();
  s_rate.setNominal(s_nominalHz);
  return ok;
}

void OnboardIMU::stop() {
  if (!present()) return;
  if (chip_ == CHIP_LSM9DS1) {
    lsmWrite(LSM_AG, LSM_FIFO_CTRL, LSM_FIFO_BYPASS);
    lsmWrite(LSM_AG, LSM_CTRL_REG9, 0x00);
  } else {
    bmiWrite(BMI_FIFO_CONFIG1, 0x00);
    bmiWrite(BMI_CMD, BMI_CMD_FIFO_FLUSH);
  }
  s_streaming = false;
}

int OnboardIMU::readFifo(int16_t* outXYZ, int maxSamples) {
  if (!present() || !s_streaming || outXYZ == nullptr || maxSamples <= 0) return 0;
  const uint32_t t0 = micros();
  int got = 0;

  if (chip_ == CHIP_LSM9DS1) {
    uint8_t src = 0;
    if (!sb::readReg(Wire1, LSM_AG, LSM_FIFO_SRC, src)) return 0;
    const int unread = src & 0x3F;
    if (src & LSM_FIFO_OVRN) {                // a slot was overwritten
      if (overruns_ < 0xFFFF) overruns_++;
      s_rate.lost();
    }
    const float r = s_rate.ratio((uint32_t)unread);
    if (r > 0.0f) { s_rateCorr[s_odrLevel] = r; odr_ = s_nominalHz * r; }
    const int n = unread < maxSamples ? unread : maxSamples;
    uint8_t b[6];
    while (got < n) {
      if (gyroOn_) {
        if (!lsmRead(LSM_AG, LSM_OUT_X_G, b, 6)) break;
        lsmTriplet(b, s_lastGyro);
      }
      if (!lsmRead(LSM_AG, LSM_OUT_X_XL, b, 6)) break;
      lsmTriplet(b, outXYZ + 3 * got);
      got++;
      if (micros() - t0 > kBudgetUs) break;
    }
  } else {
    uint8_t lb[2];
    if (!bmiRead(BMI_FIFO_LENGTH, lb, 2)) return 0;
    const size_t len = ((size_t)(lb[1] & 0x3F) << 8) | lb[0];
    const int frames = (int)(len / 6);
    if (len >= kBmiFifoBytes - 12) {          // (nearly) full: oldest frames replaced
      if (overruns_ < 0xFFFF) overruns_++;
      s_rate.lost();
    }
    const float r = s_rate.ratio((uint32_t)frames);
    if (r > 0.0f) { s_rateCorr[s_odrLevel] = r; odr_ = s_nominalHz * r; }
    int n = frames < maxSamples ? frames : maxSamples;
    if (n > kBmiMaxFrames) n = kBmiMaxFrames;
    uint8_t b[6 * kBmiMaxFrames];
    if (n > 0 && bmiRead(BMI_FIFO_DATA, b, (size_t)n * 6)) {
      for (int i = 0; i < n; i++) bmiRemap(b + 6 * i, outXYZ + 3 * i);
      got = n;
    }
  }

  if (got > 0) {
    memcpy(s_lastAcc, outXYZ + 3 * (got - 1), sizeof(s_lastAcc));
    s_lastValid = true;
  }
  s_rate.consumed((uint32_t)got);
  return got;
}

bool OnboardIMU::readAccel(float& x, float& y, float& z) {
  x = y = z = 0.0f;
  if (!present()) return false;
  int16_t v[3];
  uint8_t b[6];
  if (chip_ == CHIP_LSM9DS1) {
    if (s_streaming) {
      // The output registers ARE the FIFO head while streaming: reading them
      // would steal a sample from the capture, so report the newest one read.
      if (!s_lastValid) return false;
      memcpy(v, s_lastAcc, sizeof(v));
    } else {
      if (!lsmRead(LSM_AG, LSM_OUT_X_XL, b, 6)) return false;
      lsmTriplet(b, v);
    }
  } else {
    if (!bmiRead(BMI_ACC_X, b, 6)) return false;   // data registers are independent of the FIFO
    bmiRemap(b, v);
  }
  x = v[0] * lsbG_;
  y = v[1] * lsbG_;
  z = v[2] * lsbG_;
  return true;
}

bool OnboardIMU::readGyro(float& x, float& y, float& z) {
  x = y = z = 0.0f;
  if (!present() || !gyroOn_) return false;
  int16_t v[3];
  uint8_t b[6];
  if (chip_ == CHIP_LSM9DS1) {
    if (s_streaming) {
      if (!s_lastValid) return false;
      memcpy(v, s_lastGyro, sizeof(v));
    } else {
      if (!lsmRead(LSM_AG, LSM_OUT_X_G, b, 6)) return false;
      lsmTriplet(b, v);
    }
  } else {
    if (!bmiRead(BMI_GYR_X, b, 6)) return false;
    bmiRemap(b, v);
  }
  x = v[0] * gyroLsb_;
  y = v[1] * gyroLsb_;
  z = v[2] * gyroLsb_;
  return true;
}

bool OnboardIMU::readMag(float& x, float& y, float& z) {
  x = y = z = 0.0f;
  if (!present() || !magOn_) return false;
  if (chip_ == CHIP_LSM9DS1) {
    uint8_t b[6];
    if (!lsmRead(LSM_M, LSM_OUT_X_M, b, 6)) return false;
    x = sb::le16(b) * LSM_M_UT_LSB;
    y = sb::le16(b + 2) * LSM_M_UT_LSB;
    z = sb::le16(b + 4) * LSM_M_UT_LSB;
    return true;
  }
  return IMU_BMI270_BMM150.readMagneticField(x, y, z) == 1;   // uT, trim-compensated
}

} // namespace mm
