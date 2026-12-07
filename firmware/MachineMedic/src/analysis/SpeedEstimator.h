// =============================================================================
//  MachineMedic - SpeedEstimator.h
//  Running-speed (1X) estimation from a velocity amplitude spectrum.
//  Candidate fundamentals (strong peaks, and peaks/k) are scored with a
//  weighted harmonic sum (k = 1..5) - favouring the nominal RPM window when a
//  hint is given - then refined by parabolic interpolation.  Lines that sit on
//  exactly 1x/2x line frequency are de-weighted (electrical, not mechanical).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../core/Types.h"

namespace mm {

// velAmp: velocity RMS amplitude spectrum (mm/s per bin), nb bins, df spacing.
// hintHz > 0 restricts the search to hintHz*(1 +/- tolPct/100) (falls back to the
// full range [fMinHz, fMaxHz] with reduced confidence if nothing is found there).
SpeedEstimate estimateSpeed(const float* velAmp, uint32_t nb, float df,
                            float hintHz, float tolPct, float lineHz,
                            float fMinHz, float fMaxHz, float enbwBins);

// Acoustic fallback (tonal comb in the audio spectrum, Pa per bin).
SpeedEstimate estimateSpeedAcoustic(const float* audioAmp, uint32_t nb, float df,
                                    float hintHz, float tolPct, float lineHz, float enbwBins);

} // namespace mm
