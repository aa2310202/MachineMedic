// =============================================================================
//  MachineMedic - SpectrumStore.cpp
//  Latest spectra per slot as int16 centi-dB (dsp::ampToCdb), plus averaging
//  across captures, in one static pool:
//    ADXL x/y/z   3 x MM_ACC_MAX_BINS   (2049)
//    IMU  x/y/z   3 x MM_IMU_MAX_BINS   ( 513)
//    PDM, XMIC    2 x MM_AUDIO_MAX_BINS (2049)
//    3 envelopes  3 x MM_ENV_MAX_BINS   (1025)   -> 14859 values = 29.7 KB
//
//  Averaging (fft.avg = N captures, fft.avgmode):
//    Linear       power mean of N captures, then the next capture starts a new
//                 block (so the display never mixes very old data in);
//    Peak hold    per-bin maximum over N captures, then a new block;
//    Exponential  P = (1-a) P + a P_new with a = 1/min(k, N): a true mean
//                 while warming up, then a running average that never resets.
//  Averaging happens in the power domain (averaging dB values would bias
//  noise low); every update decodes, combines and re-encodes each bin
//  (~1-2 ms per 2049-bin slot on the M4F, no extra RAM).  Content is only
//  combined when the bin count and spacing match the stored spectrum - a
//  changed ODR or FFT size simply starts over.
//
//  The class has no data members (SpectrumStore.h is a pure interface); the
//  storage below is shared by all instances, and g_spectra is the only one.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "SpectrumStore.h"
#include <math.h>
#include "../core/Settings.h"   // AvgMode
#include "../dsp/Dsp.h"

namespace mm {

SpectrumStore g_spectra;

namespace {

constexpr uint16_t kCap[SLOT_COUNT] = {
  MM_ACC_MAX_BINS, MM_ACC_MAX_BINS, MM_ACC_MAX_BINS, MM_ENV_MAX_BINS,   // ADXL x,y,z, env
  MM_IMU_MAX_BINS, MM_IMU_MAX_BINS, MM_IMU_MAX_BINS,                    // IMU x,y,z
  MM_AUDIO_MAX_BINS, MM_ENV_MAX_BINS,                                   // PDM, PDM env
  MM_AUDIO_MAX_BINS, MM_ENV_MAX_BINS,                                   // XMIC, XMIC env
};

constexpr uint32_t offsetOf(uint32_t slot) {
  return (slot == 0) ? 0u : offsetOf(slot - 1) + kCap[slot - 1];
}
constexpr uint32_t kPoolN = offsetOf(SLOT_COUNT - 1) + kCap[SLOT_COUNT - 1];
static_assert(SLOT_COUNT == 11, "update kCap/kOff when adding spectrum slots");
constexpr uint32_t kOff[SLOT_COUNT] = {
  offsetOf(0), offsetOf(1), offsetOf(2), offsetOf(3), offsetOf(4), offsetOf(5),
  offsetOf(6), offsetOf(7), offsetOf(8), offsetOf(9), offsetOf(10),
};

int16_t s_pool[kPoolN];

struct SlotMeta {
  bool valid;
  uint16_t nbins;
  float df;
  uint32_t captureId;
  float speedHz;
  uint8_t averages;     // captures combined in the current block (0 = start fresh)
};
SlotMeta s_meta[SLOT_COUNT];   // zero-initialised: all slots invalid

inline int16_t* slotData(uint8_t slot) { return s_pool + kOff[slot]; }

inline float powerOf(int16_t cdb) {
  const float a = dsp::cdbToAmp(cdb);
  return a * a;
}

inline float sanePower(float a) { return (a > 0.0f) ? a * a : 0.0f; }   // NaN/negative -> 0

} // namespace

void SpectrumStore::store(uint8_t slot, const float* amp, uint16_t nbins, float df,
                          uint32_t captureId, float speedHz, uint8_t avgMode, uint8_t avgCount) {
  if (slot >= SLOT_COUNT || !amp || nbins == 0 || !(df > 0.0f)) return;
  const uint16_t nb = (nbins < kCap[slot]) ? nbins : kCap[slot];
  SlotMeta& m = s_meta[slot];
  int16_t* d = slotData(slot);
  const uint8_t count = (avgCount < 1) ? (uint8_t)1 : avgCount;

  bool combine = count > 1 && m.valid && m.averages > 0 && m.nbins == nb &&
                 fabsf(m.df - df) <= 1e-4f * df;
  if (combine && avgMode != AVG_EXPONENTIAL && m.averages >= count) combine = false;   // block done

  if (!combine) {
    for (uint16_t k = 0; k < nb; ++k) d[k] = dsp::ampToCdb(amp[k]);
    m.averages = 1;
  } else if (avgMode == AVG_PEAKHOLD) {
    for (uint16_t k = 0; k < nb; ++k) {
      const int16_t c = dsp::ampToCdb(amp[k]);
      if (c > d[k]) d[k] = c;
    }
    ++m.averages;
  } else {
    // Linear: weight 1/(k+1) of the new capture gives the exact mean of the
    // block; exponential: the same during warm-up, then a fixed 1/N.
    uint8_t k1 = (uint8_t)(m.averages + 1);
    if (avgMode == AVG_EXPONENTIAL && k1 > count) k1 = count;
    const float w = 1.0f / (float)k1;
    for (uint16_t k = 0; k < nb; ++k) {
      const float p = (1.0f - w) * powerOf(d[k]) + w * sanePower(amp[k]);
      d[k] = dsp::ampToCdb(sqrtf(p));
    }
    m.averages = k1;
  }
  m.valid = true;
  m.nbins = nb;
  m.df = df;
  m.captureId = captureId;
  m.speedHz = speedHz;
}

SpectrumView SpectrumStore::view(uint8_t slot) const {
  SpectrumView v;
  if (slot >= SLOT_COUNT) {
    v.valid = false;
    v.cdb = nullptr;
    v.nbins = 0;
    v.df = 0.0f;
    v.source = SENSOR_COUNT;
    v.axis = AXIS_NONE;
    v.kind = SPEC_ACC;
    v.captureId = 0;
    v.speedHz = NAN;
    v.averages = 0;
    return v;
  }
  const SlotMeta& m = s_meta[slot];
  v.valid = m.valid;
  v.cdb = slotData(slot);
  v.nbins = m.valid ? m.nbins : 0;
  v.df = m.df;
  v.source = sourceOf(slot);
  v.axis = axisOf(slot);
  v.kind = kindOf(slot);
  v.captureId = m.captureId;
  v.speedHz = m.valid ? m.speedHz : NAN;
  v.averages = m.averages;
  return v;
}

uint16_t SpectrumStore::capacity(uint8_t slot) const {
  return (slot < SLOT_COUNT) ? kCap[slot] : 0;
}

void SpectrumStore::invalidate(uint8_t slot) {
  if (slot >= SLOT_COUNT) return;
  s_meta[slot].valid = false;
  s_meta[slot].nbins = 0;
  s_meta[slot].averages = 0;
}

void SpectrumStore::resetAverages() {
  for (uint8_t s = 0; s < SLOT_COUNT; ++s) s_meta[s].averages = 0;   // data stays visible
}

uint8_t SpectrumStore::slotFor(uint8_t source, uint8_t axis, uint8_t kind) {
  const bool vib = (kind == SPEC_ACC || kind == SPEC_VEL || kind == SPEC_DISP);
  switch (source) {
    case SENSOR_ADXL:
      if (kind == SPEC_ENV) return SLOT_ADXL_ENV;
      if (vib && axis <= AXIS_Z) return (uint8_t)(SLOT_ADXL_X + axis);
      return SLOT_INVALID;
    case SENSOR_IMU:
      if (vib && axis <= AXIS_Z) return (uint8_t)(SLOT_IMU_X + axis);
      return SLOT_INVALID;                          // no IMU envelope slot
    case SENSOR_PDM:
      if (kind == SPEC_AUDIO) return SLOT_PDM;
      if (kind == SPEC_ENV) return SLOT_PDM_ENV;
      return SLOT_INVALID;
    case SENSOR_XMIC:
      if (kind == SPEC_AUDIO) return SLOT_XMIC;
      if (kind == SPEC_ENV) return SLOT_XMIC_ENV;
      return SLOT_INVALID;
    default:
      return SLOT_INVALID;
  }
}

uint8_t SpectrumStore::sourceOf(uint8_t slot) {
  if (slot <= SLOT_ADXL_ENV) return SENSOR_ADXL;
  if (slot <= SLOT_IMU_Z) return SENSOR_IMU;
  if (slot <= SLOT_PDM_ENV) return SENSOR_PDM;
  if (slot <= SLOT_XMIC_ENV) return SENSOR_XMIC;
  return SENSOR_COUNT;
}

uint8_t SpectrumStore::axisOf(uint8_t slot) {
  if (slot <= SLOT_ADXL_Z) return (uint8_t)(slot - SLOT_ADXL_X);
  if (slot >= SLOT_IMU_X && slot <= SLOT_IMU_Z) return (uint8_t)(slot - SLOT_IMU_X);
  return AXIS_NONE;
}

uint8_t SpectrumStore::kindOf(uint8_t slot) {
  switch (slot) {
    case SLOT_ADXL_ENV: case SLOT_PDM_ENV: case SLOT_XMIC_ENV: return SPEC_ENV;
    case SLOT_PDM: case SLOT_XMIC: return SPEC_AUDIO;
    default: return SPEC_ACC;
  }
}

float SpectrumStore::valueAt(const SpectrumView& v, uint16_t k, uint8_t kind) {
  if (!v.valid || !v.cdb || k >= v.nbins) return 0.0f;
  const float a = dsp::cdbToAmp(v.cdb[k]);
  // Only acceleration spectra have derived views; any other request returns
  // the stored amplitude unchanged.
  if (v.kind != SPEC_ACC || (kind != SPEC_VEL && kind != SPEC_DISP)) return a;
  const float w = dsp::TWO_PI_F * (float)k * v.df;   // rad/s
  if (!(w > 0.0f)) return 0.0f;                      // DC has no velocity
  const float vel = a * dsp::G_MMS2 / w;             // mm/s RMS
  return (kind == SPEC_VEL) ? vel : vel * 1000.0f / w;   // um RMS
}

} // namespace mm
