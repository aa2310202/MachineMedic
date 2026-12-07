// =============================================================================
//  MachineMedic - Baseline.h
//  "Healthy fingerprint" anomaly detection.  While the machine is known to be
//  good the user learns a baseline: K captures -> mean and standard deviation
//  of a feature vector (log-domain for amplitudes).  Afterwards every capture
//  gets an anomaly score = RMS of the per-feature z-scores over valid features
//  (plus the top deviating features for the evidence text).  Catches faults
//  that no fixed rule describes.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../core/Types.h"

namespace mm {

static const uint8_t BASELINE_FEATURES = 24;

struct BaselineModel {
  uint32_t magic;               // 'MMB1'
  uint8_t version;
  uint8_t profile;
  uint8_t count;                // captures used
  uint8_t reserved;
  uint32_t validMask;           // features present in the model
  float mean[BASELINE_FEATURES];
  float sd[BASELINE_FEATURES];
  uint32_t createdUnix;         // 0 if clock not set
  uint32_t crc;                 // CRC32 of the preceding bytes
};

// Feature vector from the latest results (any pointer may be null).
// Returns validMask (bit i set if out[i] is valid).
uint32_t baselineFeatures(const VibrationResult* adxl, const AcousticResult* xmic,
                          const AcousticResult* pdm, float out[BASELINE_FEATURES]);
const char* baselineFeatureName(uint8_t i);   // short, e.g. "vel", "1X", "mic dBA"

class BaselineLearner {
public:
  void begin(uint8_t profile, uint8_t targetCaptures);
  bool add(const float f[BASELINE_FEATURES], uint32_t validMask); // true when complete
  uint8_t count() const { return n_; }
  uint8_t target() const { return target_; }
  bool complete() const { return n_ >= target_; }
  bool finalize(BaselineModel& out, uint32_t createdUnix);
private:
  uint8_t profile_ = 0, target_ = 10, n_ = 0;
  uint32_t mask_ = 0;
  double sum_[BASELINE_FEATURES], sumSq_[BASELINE_FEATURES];
  uint8_t cnt_[BASELINE_FEATURES];
};

// Anomaly score (RMS z over features valid in both). Writes up to nTop of the
// most deviating features (index + signed z). NAN if nothing comparable.
float baselineScore(const BaselineModel& m, const float f[BASELINE_FEATURES], uint32_t validMask,
                    uint8_t* topIdx, float* topZ, uint8_t nTop);
bool baselineValid(const BaselineModel& m);
uint32_t baselineCrc(const BaselineModel& m);

} // namespace mm
