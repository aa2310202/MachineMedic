// =============================================================================
//  MachineMedic - test_diagnosis_e2e.cpp
//  End-to-end: synthetic machine signals -> VibrationAnalyzer (ADXL345 at the
//  default 800 Hz I2C ODR) + AcousticAnalyzer (external mic, 32 kHz) ->
//  Diagnoser.  Complements the rule tests in test_diagnosis.cpp (which use
//  hand-built feature structs) by checking that the rule thresholds work on
//  the features the real analysis chain produces.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include <cstring>
#include "src/analysis/VibrationAnalyzer.h"
#include "src/analysis/AcousticAnalyzer.h"
#include "src/analysis/Diagnosis.h"

using namespace mm;

namespace {

const float kF0 = 24.6f;           // shaft speed (Hz), 1476 RPM
const float kLsb = 0.0039f;        // ADXL345 full resolution
const int16_t kClip = 4095;        // +/-16 g, 13 bit
const float kFsA = 800.0f;         // default ODR on the shared I2C bus
const uint32_t kN = 2048;
const float kBpfo = 3.5848f;       // CWRU / SKF 6205-2RS

AnalysisConfig cfgE2E(bool bearing) {
  AnalysisConfig c = defaultAnalysisConfig();
  c.rpmNominal = 1480.0f;
  c.rpmTolPct = 20.0f;
  c.speedMode = SPEEDMODE_AUTO;
  c.isoClass = ISO_CLASS_I;
  c.machineType = MT_MOTOR;
  c.minConfidence = 40;
  c.micDbOffset = 120.0f;
  c.gearTeeth = 0;
  c.blades = 0;
  c.motorPoles = 0;
  c.bearingValid = bearing;
  if (bearing) {
    c.bearingOrders[BD_BPFO] = kBpfo;
    c.bearingOrders[BD_BPFI] = 5.4152f;
    c.bearingOrders[BD_BSF] = 2.3567f;
    c.bearingOrders[BD_FTF] = 0.39828f;
  }
  return c;
}

sig::Machine3 machine(uint32_t seed) {
  sig::Machine3 m(kFsA, kN, kF0);
  m.gravity(0.05f, -0.02f, 0.998f);
  mmtest::Rng rng(seed);
  m.noise(0.003f, rng);
  return m;
}

VibrationResult vib(const sig::Machine3& m, const AnalysisConfig& c) {
  const std::vector<int16_t> q = m.capture(kLsb, kClip);
  VibrationResult r;
  VibrationAnalyzer va;
  CHECK(va.analyze(SENSOR_ADXL, q.data(), (uint16_t)m.n, 0x07, m.fs, kLsb, kClip, c, 1, 1000, r));
  return r;
}

DiagnosisResult diag(const VibrationResult* v, const AcousticResult* x, const AnalysisConfig& c) {
  DiagnosisInputs in;
  std::memset(&in, 0, sizeof in);
  in.adxl = v;
  in.xmic = x;
  DiagnosisResult d;
  Diagnoser().diagnose(in, c, 1, 1000, d);
  if (v)
    mmtest::note("  speed %.2f Hz conf %.2f, overall %.2f mm/s, R 1X %.2f 2X %.2f", v->speed.hz,
                 v->speed.confidence, v->overallVel, v->axis[v->primaryAxis].orders[ORD_1X],
                 v->axis[v->primaryAxis].orders[ORD_2X]);
  for (uint8_t i = 0; i < d.count; ++i)
    mmtest::note("  #%u %-11s %3u%% %-7s %s", (unsigned)i, faultShort(d.findings[i].fault),
                 (unsigned)d.findings[i].confidence, severityName(d.findings[i].severity),
                 d.findings[i].evidence);
  mmtest::note("  health %u, level %s", (unsigned)d.health, severityName(d.level));
  return d;
}

bool topIs(const DiagnosisResult& d, uint8_t f) { return d.count && d.findings[0].fault == f; }

const FaultFinding* findF(const DiagnosisResult& d, uint8_t f) {
  for (uint8_t i = 0; i < d.count; ++i)
    if (d.findings[i].fault == f) return &d.findings[i];
  return nullptr;
}

} // namespace

MM_TEST(e2e_healthy_motor) {
  const AnalysisConfig c = cfgE2E(true);
  sig::Machine3 m = machine(1);
  m.order(AXIS_Z, 1.0f, 0.35f).order(AXIS_Y, 1.0f, 0.28f).order(AXIS_X, 1.0f, 0.1f);
  m.order(AXIS_Z, 2.0f, 0.05f);
  const VibrationResult v = vib(m, c);
  const DiagnosisResult d = diag(&v, nullptr, c);
  CHECK(d.valid);
  CHECK(d.level <= SEV_WATCH);
  for (uint8_t i = 0; i < d.count; ++i) CHECK(d.findings[i].severity <= SEV_WATCH);
  CHECK(d.health >= 85);
}

MM_TEST(e2e_unbalance) {
  const AnalysisConfig c = cfgE2E(false);
  sig::Machine3 m = machine(2);
  m.order(AXIS_Z, 1.0f, 4.0f).order(AXIS_Y, 1.0f, 3.0f).order(AXIS_X, 1.0f, 0.8f);
  m.order(AXIS_Z, 2.0f, 0.25f);
  const VibrationResult v = vib(m, c);
  const DiagnosisResult d = diag(&v, nullptr, c);
  CHECK(topIs(d, FAULT_UNBALANCE));
  CHECK(d.count && d.findings[0].confidence >= 60);
  CHECK(d.level >= SEV_WARNING);
}

MM_TEST(e2e_misalignment) {
  const AnalysisConfig c = cfgE2E(false);
  sig::Machine3 m = machine(3);
  m.order(AXIS_Z, 1.0f, 2.0f).order(AXIS_Z, 2.0f, 2.4f).order(AXIS_Z, 3.0f, 0.8f);
  m.order(AXIS_Y, 1.0f, 1.7f).order(AXIS_Y, 2.0f, 2.0f);
  m.order(AXIS_X, 1.0f, 0.5f).order(AXIS_X, 2.0f, 0.4f);
  const VibrationResult v = vib(m, c);
  const DiagnosisResult d = diag(&v, nullptr, c);
  CHECK(topIs(d, FAULT_MISALIGNMENT));
  const FaultFinding* f = findF(d, FAULT_MISALIGNMENT);
  CHECK(f && std::strstr(f->evidence, "parallel") != nullptr);
}

MM_TEST(e2e_looseness) {
  const AnalysisConfig c = cfgE2E(false);
  sig::Machine3 m = machine(4);
  const float o[7][2] = { {1.0f, 1.5f}, {1.5f, 0.3f}, {2.0f, 0.8f}, {2.5f, 0.3f}, {3.0f, 0.6f},
                          {4.0f, 0.5f}, {5.0f, 0.4f} };
  for (int i = 0; i < 7; ++i) m.order(AXIS_Z, o[i][0], o[i][1]).order(AXIS_Y, o[i][0], 0.8f * o[i][1]);
  m.order(AXIS_X, 1.0f, 0.4f);
  const VibrationResult v = vib(m, c);
  const DiagnosisResult d = diag(&v, nullptr, c);
  CHECK(topIs(d, FAULT_LOOSENESS));
}

MM_TEST(e2e_bearing_outer_accel_and_mic) {
  const AnalysisConfig c = cfgE2E(true);
  // accelerometer: impacts at BPFO ringing a 300 Hz housing mode (inside the
  // 150..380 Hz envelope band that an 800 Hz ODR allows)
  sig::Machine3 m = machine(5);
  m.order(AXIS_Z, 1.0f, 0.6f).order(AXIS_Y, 1.0f, 0.5f).order(AXIS_X, 1.0f, 0.2f);
  mmtest::Rng rng(55);
  sig::ImpactTrain it = sig::impactTrain(kBpfo * kF0, 300.0f, 0.25f);
  it.zeta = 0.05f;
  it.jitterPct = 0.5f;
  m.impacts(AXIS_Z, it, rng);
  const VibrationResult v = vib(m, c);
  // microphone: the same impacts ring the bearing housing at ~4 kHz
  const float fsM = 32000.0f;
  sig::Buf a = sig::zeros(16384);
  sig::addNoise(a, 150.0f, rng);
  sig::ImpactTrain im = sig::impactTrain(kBpfo * kF0, 4000.0f, 2500.0f);
  im.zeta = 0.05f;
  im.jitterPct = 0.5f;
  sig::addImpacts(a, fsM, im, rng);
  const std::vector<int16_t> q = sig::toI16(a, 1.0f);
  AcousticResult x;
  AcousticAnalyzer aa;
  CHECK(aa.analyze(SENSOR_XMIC, q.data(), (uint32_t)q.size(), fsM, c, v.speed.hz, 1, 1000, true, x));
  mmtest::note("  env BPFO: accel %.1f dB x%u, mic %.1f dB x%u", v.env.defectSnrDb[BD_BPFO],
               (unsigned)v.env.defectHarmonics[BD_BPFO], x.env.defectSnrDb[BD_BPFO],
               (unsigned)x.env.defectHarmonics[BD_BPFO]);
  const DiagnosisResult d = diag(&v, &x, c);
  CHECK(topIs(d, FAULT_BEARING_OUTER));
  const FaultFinding* f = findF(d, FAULT_BEARING_OUTER);
  CHECK(f && (f->sensors & sensorBit(SENSOR_XMIC)));
  CHECK(f && f->confidence >= 60);
  // the healthy machine with the same microphone placement: no bearing finding
  sig::Machine3 h = machine(6);
  h.order(AXIS_Z, 1.0f, 0.6f).order(AXIS_Y, 1.0f, 0.5f).order(AXIS_X, 1.0f, 0.2f);
  const VibrationResult vh = vib(h, c);
  sig::Buf b = sig::zeros(16384);
  sig::addNoise(b, 150.0f, rng);
  const std::vector<int16_t> qb = sig::toI16(b, 1.0f);
  AcousticResult xh;
  CHECK(aa.analyze(SENSOR_XMIC, qb.data(), (uint32_t)qb.size(), fsM, c, vh.speed.hz, 2, 1000, true, xh));
  const DiagnosisResult dh = diag(&vh, &xh, c);
  CHECK(findF(dh, FAULT_BEARING_OUTER) == nullptr);
  CHECK(dh.level <= SEV_WATCH);
}
