// =============================================================================
//  MachineMedic - BumpTest.h
//  Impact ("bump") test for natural frequencies: machine OFF, tap the
//  structure near the sensor with a soft mallet a few times.  Each triggered
//  record (primary axis) is windowed (exponential/force-free: Hann on the
//  decay), its power spectrum is averaged; peaks of the average are the
//  natural frequencies.  The diagnosis flags resonance when 1X, 2X, blade
//  pass or GMF fall within +/-15 % of one of them.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../core/Types.h"

namespace mm {

static const uint16_t BUMP_N = 2048;          // samples per hit (primary axis)
static const uint16_t BUMP_BINS = BUMP_N / 2 + 1;

class BumpAnalyzer {
public:
  void reset();
  // One triggered record: n (<= BUMP_N) frames of interleaved xyz (stride 3) or a
  // single channel (stride 1); channel selects the axis inside a frame.
  bool addHit(const int16_t* data, uint16_t n, uint8_t stride, uint8_t channel,
              float fs, float lsbToG);
  uint8_t hits() const { return hits_; }
  bool finalize(BumpResult& out, uint32_t timeUnix);      // peak picking on the average
  // Averaged amplitude spectrum (g RMS) for display/transfer.
  const float* spectrum(uint16_t& nbins, float& df) const;
private:
  float avg_[BUMP_BINS];
  uint8_t hits_ = 0;
  float df_ = 0;
  uint16_t nb_ = 0;
};

// Resonance check helper used by the diagnosis: returns the natural frequency
// closest to f (within tolPct) or NAN.
float bumpNearestNatural(const BumpResult& r, float fHz, float tolPct);

} // namespace mm
