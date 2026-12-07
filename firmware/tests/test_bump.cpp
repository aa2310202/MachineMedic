// =============================================================================
//  MachineMedic - test_bump.cpp
//  Impact (bump) test (analysis/BumpTest): averaged hit spectra of decaying
//  sinusoids -> natural frequencies within 2 %, half-power damping, record
//  handling (stride/channel, short records, rate changes) and the resonance
//  look-up used by the diagnosis.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include "src/analysis/BumpTest.h"
#include <cmath>
#include <vector>

using namespace mm;

namespace {

struct Mode { float hz, zeta, peakG; };

// One hit: free decay of the given modes starting at t0 (a few ms of
// pre-trigger), gravity on the axis, sensor noise, 3.9 mg/LSB.
std::vector<int16_t> hit(float fs, uint32_t n, const std::vector<Mode>& modes, float strength,
                         uint32_t seed, float t0 = 0.004f) {
  sig::Buf x = sig::zeros(n);
  for (const Mode& m : modes) sig::addDecayingSine(x, fs, m.hz, m.zeta, m.peakG * strength, t0);
  sig::addDc(x, 1.0f);
  mmtest::Rng rng(seed);
  sig::addNoise(x, 0.003f, rng);
  return sig::toI16(x, 0.0039f);
}

} // namespace

MM_TEST(bump_single_mode_frequency_and_damping) {
  const float fs = 800.0f;
  const std::vector<Mode> modes = {{37.5f, 0.02f, 0.5f}};
  BumpAnalyzer b;
  b.reset();
  const float strength[3] = {1.0f, 0.7f, 1.3f};      // hits are never equally hard
  for (int h = 0; h < 3; ++h) {
    const std::vector<int16_t> q = hit(fs, BUMP_N, modes, strength[h], 10 + h);
    CHECK(b.addHit(q.data(), BUMP_N, 1, 0, fs, 0.0039f));
  }
  CHECK(b.hits() == 3);
  BumpResult r;
  CHECK(b.finalize(r, 1234));
  CHECK(r.valid && r.hits == 3 && r.timeUnix == 1234);
  CHECK(r.count >= 1);
  CHECK_REL(r.freqHz[0], 37.5, 0.02);
  CHECK_NEAR(r.dampingPct[0], 2.0, 0.6);
  CHECK(r.ampG[0] > 0.0f);
  for (uint8_t i = r.count; i < 5; ++i) CHECK(std::isnan(r.freqHz[i]));
  mmtest::note("37.5 Hz / 2 %%: found %.2f Hz, damping %.2f %%, amp %.4f g", r.freqHz[0], r.dampingPct[0], r.ampG[0]);

  uint16_t nb = 0;
  float df = 0;
  const float* s = b.spectrum(nb, df);
  CHECK(s && nb == BUMP_BINS);
  CHECK_NEAR(df, fs / BUMP_N, 1e-6);
  const int k = (int)(37.5f / df + 0.5f);
  CHECK(s[k] > 10.0f * s[(int)(150.0f / df)]);
}

MM_TEST(bump_three_modes_sorted) {
  const float fs = 800.0f;
  const std::vector<Mode> modes = {{142.0f, 0.03f, 0.4f}, {23.0f, 0.015f, 0.3f}, {61.0f, 0.025f, 0.6f}};
  BumpAnalyzer b;
  b.reset();
  for (int h = 0; h < 4; ++h) {
    const std::vector<int16_t> q = hit(fs, BUMP_N, modes, 0.8f + 0.15f * h, 20 + h);
    CHECK(b.addHit(q.data(), BUMP_N, 1, 0, fs, 0.0039f));
  }
  BumpResult r;
  CHECK(b.finalize(r, 0));
  CHECK(r.count >= 3);
  const float expect[3] = {23.0f, 61.0f, 142.0f};
  const float zeta[3] = {1.5f, 2.5f, 3.0f};
  for (int i = 0; i < 3 && i < r.count; ++i) {
    CHECK_REL(r.freqHz[i], expect[i], 0.02);
    CHECK_NEAR(r.dampingPct[i], zeta[i], 0.3 * zeta[i] + 0.3);
    mmtest::note("mode %d: %.2f Hz (expected %.1f), damping %.2f %% (%.1f), amp %.4f g",
                 i, r.freqHz[i], expect[i], r.dampingPct[i], zeta[i], r.ampG[i]);
  }
  for (int i = 1; i < r.count; ++i) CHECK(r.freqHz[i] > r.freqHz[i - 1]);
  // diagnosis helper: 1X at 1480 rpm = 24.7 Hz is within 15 % of the 23 Hz mode
  CHECK_NEAR(bumpNearestNatural(r, 24.7f, 15.0f), r.freqHz[0], 1e-6);
  CHECK_NEAR(bumpNearestNatural(r, 150.0f, 15.0f), r.freqHz[2], 1e-6);
  CHECK(std::isnan(bumpNearestNatural(r, 40.0f, 15.0f)));
  CHECK(std::isnan(bumpNearestNatural(r, NAN, 15.0f)));
}

MM_TEST(bump_interleaved_short_record_3200hz) {
  // xyz frames, Z channel, 1500 samples (zero-padded to BUMP_N), 3200 Hz
  const float fs = 3200.0f;
  const uint32_t n = 1500;
  const std::vector<Mode> modes = {{312.0f, 0.02f, 0.8f}};
  BumpAnalyzer b;
  b.reset();
  for (int h = 0; h < 2; ++h) {
    sig::Buf x = sig::zeros(n), y = sig::zeros(n), z = sig::zeros(n);
    sig::addDecayingSine(z, fs, 312.0f, 0.02f, 0.8f, 0.002f);
    sig::addDecayingSine(x, fs, 95.0f, 0.02f, 0.8f, 0.002f);   // other axis, other mode: ignored
    sig::addDc(z, 1.0f);
    mmtest::Rng rng(30 + h);
    sig::addNoise(z, 0.003f, rng);
    const std::vector<int16_t> q = sig::interleave3(x, y, z, 0.0039f);
    CHECK(b.addHit(q.data(), (uint16_t)n, 3, 2, fs, 0.0039f));
  }
  BumpResult r;
  CHECK(b.finalize(r, 0));
  CHECK(r.count >= 1);
  CHECK_REL(r.freqHz[0], 312.0, 0.02);
  CHECK(std::isnan(bumpNearestNatural(r, 95.0f, 10.0f)));
  mmtest::note("312 Hz on Z (1500 of 2048 samples): %.2f Hz, damping %.2f %%", r.freqHz[0], r.dampingPct[0]);
}

MM_TEST(bump_input_handling) {
  BumpAnalyzer b;
  b.reset();
  BumpResult r;
  CHECK(!b.finalize(r, 0) && !r.valid && r.count == 0 && r.hits == 0);
  uint16_t nb = 99;
  float df = 1;
  b.spectrum(nb, df);
  CHECK(nb == 0);
  const std::vector<int16_t> q = hit(800.0f, BUMP_N, {{50.0f, 0.02f, 0.5f}}, 1.0f, 40);
  CHECK(!b.addHit(nullptr, BUMP_N, 1, 0, 800.0f, 0.0039f));
  CHECK(!b.addHit(q.data(), 16, 1, 0, 800.0f, 0.0039f));
  CHECK(!b.addHit(q.data(), BUMP_N, 1, 1, 800.0f, 0.0039f));   // channel >= stride
  CHECK(!b.addHit(q.data(), BUMP_N, 1, 0, 0.0f, 0.0039f));
  CHECK(b.addHit(q.data(), BUMP_N, 1, 0, 800.0f, 0.0039f));
  CHECK(!b.addHit(q.data(), BUMP_N, 1, 0, 1600.0f, 0.0039f));  // other rate: reset first
  CHECK(b.hits() == 1);
  b.reset();
  CHECK(b.hits() == 0);
  CHECK(b.addHit(q.data(), BUMP_N, 1, 0, 1600.0f, 0.0039f));
  CHECK(b.finalize(r, 0));
  CHECK_REL(r.freqHz[0], 100.0, 0.02);                   // same samples read at twice the rate

  // nothing but noise: no natural frequency
  b.reset();
  sig::Buf x = sig::zeros(BUMP_N);
  mmtest::Rng rng(41);
  sig::addNoise(x, 0.003f, rng);
  const std::vector<int16_t> qn = sig::toI16(x, 0.0039f);
  CHECK(b.addHit(qn.data(), BUMP_N, 1, 0, 800.0f, 0.0039f));
  b.finalize(r, 0);
  CHECK(r.count <= 1);
}
