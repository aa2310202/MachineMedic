// =============================================================================
//  MachineMedic - Diagnosis.h
//  Rule + evidence-scoring fault diagnosis with sensor fusion.
//
//  Each fault has a set of evidence functions (soft ramps 0..1 over feature
//  ratios such as 2X/1X, axial/radial, kurtosis, envelope SNR at BPFO, ...).
//  Scores are weighted, gated by data quality and speed confidence, and fused
//  across sensors:
//     unbalance / misalignment / bent shaft / resonance  -> accelerometer
//     looseness, bearing, gear, electrical, rub          -> accelerometer + mic
//     cavitation, squeal, leaks                          -> microphone (+ accel HF)
//  Disabled/missing sensors simply remove their evidence (confidence drops and
//  the fault is listed in notAssessable when nothing remains).
//  Severity comes from the fault-specific amplitude vs ISO limits / alarm
//  thresholds; health = 100 minus penalties.
//  See docs/diagnostics.md for the full rule tables.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../core/Types.h"
#include "AnalysisConfig.h"
#include "Baseline.h"

namespace mm {

struct DiagnosisInputs {
  const VibrationResult* adxl;     // may be null / !valid
  const VibrationResult* imu;      // may be null / !valid
  const AcousticResult* xmic;      // may be null / !valid
  const AcousticResult* pdm;       // may be null / !valid
  const BaselineModel* baseline;   // may be null
  const BumpResult* bump;          // may be null
  const EnvReading* env;           // may be null
  const MachineProfile* profile;   // thresholds (custom alarm mode); may be null
};

class Diagnoser {
public:
  void diagnose(const DiagnosisInputs& in, const AnalysisConfig& cfg,
                uint32_t captureId, uint32_t timestampMs, DiagnosisResult& out);
};

const char* faultKey(uint8_t fault);      // protocol id, e.g. "unbalance", "bearing_outer"
const char* faultName(uint8_t fault);     // "Unbalance", "Bearing outer race"
const char* faultShort(uint8_t fault);    // <= 10 chars for the OLED, e.g. "UNBALANCE"
const char* faultAdvice(uint8_t fault);   // one-line recommended action
const char* severityName(uint8_t sev);    // "Info","Watch","Warning","Alarm"

} // namespace mm
