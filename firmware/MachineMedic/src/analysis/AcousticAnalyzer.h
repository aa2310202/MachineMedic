// =============================================================================
//  MachineMedic - AcousticAnalyzer.h
//  Microphone capture -> level (dBFS/dB SPL/dB(A)), octave bands, spectral
//  shape (centroid, flatness, roll-off, HF ratio), tonal peaks, line-frequency
//  hum, envelope (bearing impacts / rattles), cavitation & squeal indices.
//  Welch-averaged spectrum (segments of cfg.audioFftN, 50 % overlap) stored in
//  g_spectra (Pa RMS per bin) + envelope spectrum.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../core/Types.h"
#include "AnalysisConfig.h"

namespace mm {

class AcousticAnalyzer {
public:
  // x: int16 mono samples (int16 full scale = sensor full scale), n samples.
  // dBFS uses 0 dBFS = full-scale sine (RMS 23170.5 counts). Calibrated pressure:
  //   p_rms[Pa] = 20e-6 * 10^((dBFS + cfg.micDbOffset)/20)
  // speedHz (NAN if unknown) enables envelope order matching (bearing / 1X).
  bool analyze(uint8_t source, const int16_t* x, uint32_t n, float fs,
               const AnalysisConfig& cfg, float speedHz,
               uint32_t captureId, uint32_t timestampMs, bool plugged,
               AcousticResult& out);
};

// 0 dBFS reference in counts (RMS of a full-scale int16 sine)
static const float MM_DBFS_REF_COUNTS = 23170.475f;

} // namespace mm
