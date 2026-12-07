// =============================================================================
//  MachineMedic - test_baseline.cpp
//  Baseline ("healthy fingerprint") learner and anomaly score:
//    * healthy captures score < 2, a faulty one > 3 (the default warning)
//    * sd floor: a perfectly steady learning set does not make the model
//      hypersensitive
//    * CRC / validity, feature masks, top deviating features
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include <cstring>
#include "src/analysis/Baseline.h"

using namespace mm;

namespace {

// A capture of a healthy pump with natural scatter (relative sd ~ `spread`).
void capture(mmtest::Rng& rng, float spread, VibrationResult& v, AcousticResult& x, AcousticResult& p) {
  auto k = [&](float s) { return 1.0f + s * rng.gauss(); };
  std::memset(&v, 0, sizeof v);
  v.valid = true;
  v.source = SENSOR_ADXL;
  v.axesMask = 7;
  v.primaryAxis = AXIS_Z;
  v.axialAxis = AXIS_X;
  for (int a = 0; a < 3; ++a) {
    AxisFeatures& f = v.axis[a];
    const float lvl = (a == AXIS_Z) ? 1.2f : (a == AXIS_Y ? 1.0f : 0.6f);
    f.velRms = lvl * k(spread);
    for (int o = 0; o < ORDER_COUNT; ++o) f.orders[o] = 0.04f * lvl * k(2.0f * spread);
    f.orders[ORD_1X] = 0.8f * lvl * k(spread);
    f.orders[ORD_2X] = 0.2f * lvl * k(spread);
    f.accRms = 0.08f * k(spread);
    f.hfRms = 0.02f * k(spread);
    f.kurtosis = 3.0f * k(0.5f * spread);
    f.crest = 3.6f * k(0.5f * spread);
    f.noiseFloorVel = 0.005f * k(spread);
    f.nonSyncVel = 0.05f * k(2.0f * spread);
    f.subSyncVel = 0.02f * k(2.0f * spread);
  }
  v.env.valid = true;
  v.env.rms = 0.004f * k(spread);
  v.overallVel = v.axis[AXIS_Z].velRms;
  std::memset(&x, 0, sizeof x);
  x.valid = true;
  x.source = SENSOR_XMIC;
  x.levelDbA = 78.0f + 10.0f * spread * rng.gauss();
  x.kurtosis = 3.2f * k(0.5f * spread);
  x.hfRatioDb = -12.0f + 10.0f * spread * rng.gauss();
  x.centroidHz = 1500.0f * k(spread);
  x.flatness = 0.2f * k(spread);
  x.env.valid = true;
  x.env.rms = 0.003f * k(spread);
  p = x;
  p.source = SENSOR_PDM;
  p.levelDbA -= 3.0f;
}

BaselineModel learn(mmtest::Rng& rng, float spread, int n, bool withPdm = true) {
  BaselineLearner L;
  L.begin(1, (uint8_t)n);
  for (int i = 0; i < n; ++i) {
    VibrationResult v;
    AcousticResult x, p;
    capture(rng, spread, v, x, p);
    float f[BASELINE_FEATURES];
    const uint32_t m = baselineFeatures(&v, &x, withPdm ? &p : nullptr, f);
    const bool done = L.add(f, m);
    CHECK(done == (i == n - 1));
  }
  BaselineModel bl;
  CHECK(L.complete());
  CHECK(L.finalize(bl, 1700000000u));
  return bl;
}

} // namespace

MM_TEST(baseline_healthy_vs_faulty) {
  mmtest::Rng rng(2024);
  const BaselineModel bl = learn(rng, 0.05f, 10);
  CHECK(baselineValid(bl));
  CHECK(bl.count == 10 && bl.profile == 1 && bl.createdUnix == 1700000000u);
  CHECK(bl.validMask == 0x00FFFFFFu);               // every feature present
  // new healthy captures
  float worst = 0.0f;
  for (int i = 0; i < 20; ++i) {
    VibrationResult v;
    AcousticResult x, p;
    capture(rng, 0.05f, v, x, p);
    float f[BASELINE_FEATURES];
    const uint32_t m = baselineFeatures(&v, &x, &p, f);
    const float s = baselineScore(bl, f, m, nullptr, nullptr, 0);
    if (s > worst) worst = s;
  }
  mmtest::note("worst healthy score over 20 captures: %.2f", worst);
  CHECK(worst < 2.0f);
  // faulty: early bearing damage + looseness (HF x3, kurtosis 5, 2X x3, mic +5 dB)
  VibrationResult v;
  AcousticResult x, p;
  capture(rng, 0.0f, v, x, p);
  v.axis[AXIS_Z].hfRms *= 3.0f;
  v.axis[AXIS_Z].kurtosis = 5.0f;
  v.axis[AXIS_Z].orders[ORD_2X] *= 3.0f;
  v.env.rms *= 3.0f;
  x.levelDbA += 5.0f;
  x.kurtosis = 5.0f;
  float f[BASELINE_FEATURES];
  const uint32_t m = baselineFeatures(&v, &x, &p, f);
  uint8_t ti[3];
  float tz[3];
  const float s = baselineScore(bl, f, m, ti, tz, 3);
  mmtest::note("faulty score %.2f, top: %s %+.1f, %s %+.1f, %s %+.1f", s,
               baselineFeatureName(ti[0]), tz[0], baselineFeatureName(ti[1]), tz[1],
               baselineFeatureName(ti[2]), tz[2]);
  CHECK(s > 3.0f);
  CHECK(ti[0] != 0xFF && std::fabs(tz[0]) >= std::fabs(tz[1]) && std::fabs(tz[1]) >= std::fabs(tz[2]));
  CHECK(tz[0] > 5.0f);                               // deviations are increases
  bool hf = false;
  for (int i = 0; i < 3; ++i) hf = hf || std::strcmp(baselineFeatureName(ti[i]), "HF acc") == 0 ||
                                       std::strcmp(baselineFeatureName(ti[i]), "kurt") == 0;
  CHECK(hf);
}

MM_TEST(baseline_sd_floor_and_partial_features) {
  mmtest::Rng rng(1);
  // perfectly repeatable learning set: sd would be 0 without the floor
  const BaselineModel bl = learn(rng, 0.0f, 5, false);
  CHECK(baselineValid(bl));
  CHECK((bl.validMask & 0x00F00000u) == 0);         // PDM features absent
  CHECK(bl.sd[0] >= 0.05f - 1e-6f);                 // log10 decades floor
  CHECK(bl.sd[14] >= 1.0f - 1e-6f);                 // dB floor
  VibrationResult v;
  AcousticResult x, p;
  capture(rng, 0.0f, v, x, p);
  float f[BASELINE_FEATURES];
  uint32_t m = baselineFeatures(&v, &x, &p, f);
  CHECK(baselineScore(bl, f, m, nullptr, nullptr, 0) < 0.01f);    // identical
  // re-mounting the sensor changes the amplitudes by ~10 %: still well below 2
  for (int a = 0; a < 3; ++a) { v.axis[a].velRms *= 1.12f; v.axis[a].orders[ORD_1X] *= 1.1f; }
  v.overallVel = v.axis[AXIS_Z].velRms;
  m = baselineFeatures(&v, &x, &p, f);
  const float s = baselineScore(bl, f, m, nullptr, nullptr, 0);
  mmtest::note("12 %% amplitude change -> score %.2f", s);
  CHECK(s < 1.0f);
  // nothing in common -> NAN
  float g[BASELINE_FEATURES];
  const uint32_t mg = baselineFeatures(nullptr, nullptr, &p, g);
  CHECK(std::isnan(baselineScore(bl, g, mg, nullptr, nullptr, 0)));
  // feature names
  CHECK(std::strcmp(baselineFeatureName(0), "vel") == 0);
  CHECK(std::strcmp(baselineFeatureName(1), "1X") == 0);
  CHECK(std::strcmp(baselineFeatureName(14), "mic dBA") == 0);
  CHECK(std::strcmp(baselineFeatureName(99), "?") == 0);
}

MM_TEST(baseline_crc_and_validity) {
  mmtest::Rng rng(9);
  BaselineModel bl = learn(rng, 0.05f, 4);
  CHECK(baselineValid(bl));
  CHECK(bl.crc == baselineCrc(bl));
  BaselineModel b = bl;
  b.sd[3] *= 1.01f;
  CHECK(!baselineValid(b));                          // CRC mismatch
  b = bl;
  b.magic ^= 1u;
  b.crc = baselineCrc(b);
  CHECK(!baselineValid(b));                          // wrong magic
  b = bl;
  b.sd[2] = 0.0f;
  b.crc = baselineCrc(b);
  CHECK(!baselineValid(b));                          // degenerate sd
  // an all-zero (erased / never written) slot is not a model
  BaselineModel z;
  std::memset(&z, 0, sizeof z);
  CHECK(!baselineValid(z));
  // learner edge cases
  BaselineLearner L;
  L.begin(0, 0);                                     // 0 -> default 10 captures
  CHECK(L.target() == 10 && L.count() == 0 && !L.complete());
  BaselineModel out;
  CHECK(!L.finalize(out, 0));                        // needs >= 2 captures
  float f[BASELINE_FEATURES];
  for (int i = 0; i < BASELINE_FEATURES; ++i) f[i] = 1.0f;
  L.add(f, 0x1u);
  L.add(f, 0x1u);
  CHECK(L.finalize(out, 0) && out.validMask == 0x1u && baselineValid(out));
}
