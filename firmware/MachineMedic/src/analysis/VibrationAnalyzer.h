// =============================================================================
//  MachineMedic - VibrationAnalyzer.h
//  Accelerometer capture -> per-axis features, speed, orders, envelope,
//  ISO zone, tilt.  Stores spectra into g_spectra (acc per axis + envelope of
//  the primary axis).  Uses dsp::workA()/workB() as scratch.
//
//  Pipeline per axis: int16 -> g (cal offset/gain) -> mean removal -> window ->
//  rfft -> RMS amplitude spectrum -> features (acc) -> store -> velocity
//  spectrum (in place) -> velocity features/orders/peaks.
//  Speed: manual (cfg.speedMode) or estimated on the primary axis first, then
//  shared by all axes.  Envelope: primary axis band [envLoHz, envHiHz]
//  (clamped to 0.45 fs) -> envelope spectrum -> bearing defect SNRs.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../core/Types.h"
#include "AnalysisConfig.h"

namespace mm {

class VibrationAnalyzer {
public:
  // xyz: interleaved int16 samples (3 channels per frame, x,y,z), n frames.
  // axesMask selects axes to analyse (bit per Axis). lsbToG = sensor scale.
  // source = SENSOR_ADXL or SENSOR_IMU (selects spectrum slots).
  bool analyze(uint8_t source, const int16_t* xyz, uint16_t n, uint8_t axesMask,
               float fs, float lsbToG, int16_t clipCounts,
               const AnalysisConfig& cfg, uint32_t captureId, uint32_t timestampMs,
               VibrationResult& out);
};

} // namespace mm
