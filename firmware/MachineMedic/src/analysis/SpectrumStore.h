// =============================================================================
//  MachineMedic - SpectrumStore.h
//  Holds the most recent spectra (int16 centi-dB, see dsp::ampToCdb) for the UI
//  and the protocol.  Static storage (~30 KB).  Optional averaging across
//  captures is done here (linear power / peak-hold / exponential) so it costs
//  no extra RAM.
//
//  Units of the stored amplitude (before dB encoding):
//    SPEC_ACC        g RMS per bin
//    SPEC_ENV        envelope amplitude, g (accel) or Pa (audio)
//    SPEC_AUDIO      Pa RMS per bin (calibrated; dB SPL = 20log10(amp/20e-6))
//  Velocity / displacement views are derived on the fly from SPEC_ACC:
//    vel_mm_s = acc_g * 9806.65 / (2*pi*f)
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../config/Limits.h"
#include "../core/Types.h"

namespace mm {

enum SpecKind : uint8_t {
  SPEC_ACC = 0,        // acceleration amplitude spectrum
  SPEC_VEL = 1,        // (derived) velocity
  SPEC_ENV = 2,        // envelope spectrum
  SPEC_AUDIO = 3,      // acoustic pressure spectrum
  SPEC_DISP = 4        // (derived) displacement
};

enum SpecSlot : uint8_t {
  SLOT_ADXL_X = 0, SLOT_ADXL_Y, SLOT_ADXL_Z, SLOT_ADXL_ENV,
  SLOT_IMU_X, SLOT_IMU_Y, SLOT_IMU_Z,
  SLOT_PDM, SLOT_PDM_ENV,
  SLOT_XMIC, SLOT_XMIC_ENV,
  SLOT_COUNT,
  SLOT_INVALID = 0xFF
};

struct SpectrumView {
  bool valid;
  const int16_t* cdb;  // nbins values
  uint16_t nbins;
  float df;            // Hz per bin
  uint8_t source;      // SensorId
  uint8_t axis;        // Axis or AXIS_NONE
  uint8_t kind;        // SpecKind (stored kind: ACC, ENV or AUDIO)
  uint32_t captureId;
  float speedHz;       // 1X at the time of capture (NAN if unknown)
  uint8_t averages;    // captures combined
};

class SpectrumStore {
public:
  // Store amp[0..nbins-1] (linear, units per SpecKind). Truncates to slot capacity.
  // avgMode/avgCount from Settings: combines with the existing content when
  // nbins/df match and fewer than avgCount captures are combined (linear/exp/peak).
  void store(uint8_t slot, const float* amp, uint16_t nbins, float df,
             uint32_t captureId, float speedHz, uint8_t avgMode, uint8_t avgCount);
  SpectrumView view(uint8_t slot) const;
  uint16_t capacity(uint8_t slot) const;
  void invalidate(uint8_t slot);
  void resetAverages();                         // next store() starts fresh
  static uint8_t slotFor(uint8_t source, uint8_t axis, uint8_t kind); // SLOT_INVALID if none
  static uint8_t sourceOf(uint8_t slot);
  static uint8_t axisOf(uint8_t slot);
  static uint8_t kindOf(uint8_t slot);
  // Value of bin k in the requested (possibly derived) kind, linear units.
  static float valueAt(const SpectrumView& v, uint16_t k, uint8_t kind);
};

extern SpectrumStore g_spectra;

} // namespace mm
