// =============================================================================
//  MachineMedic - test_bands.cpp
//  Six-band method (docs/diagnostics.md "Manual analysis"): velocity RMS per
//  band of orders of 1X, each band's largest bin, edges from the settings
//  (sorted), no speed -> no bands, a band above the velocity band -> NAN.
//  The bands are computed on the very velocity spectrum the ISO overall uses,
//  so with band 1 starting below vib.lo the six band powers add up to the
//  overall velocity squared.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include "src/analysis/VibrationAnalyzer.h"
#include "src/analysis/AnalysisConfig.h"
#include "src/core/Settings.h"
#include "src/dsp/Dsp.h"
#include <cmath>
#include <cstring>
#include <vector>

using namespace mm;

namespace {

const float kF0 = 24.6f;           // shaft speed (Hz), 1476 rpm
const float kLsb = 0.0039f;
const int16_t kClip = 4095;
enum { AX = 0, AY = 1, AZ = 2 };

AnalysisConfig manualConfig(float f1) {
  AnalysisConfig c = defaultAnalysisConfig();
  c.speedMode = SPEEDMODE_MANUAL;    // the exact 1X: band edges land where the test expects them
  c.rpmNominal = f1 * 60.0f;
  return c;
}

// 800 Hz x 2048 (the I2C default): 1X 3.5 mm/s and 2X 1.2 mm/s on Z.
sig::Machine3 unbalance(float fs, uint32_t n, float f1, uint32_t seed) {
  sig::Machine3 m(fs, n, f1);
  m.gravity(0.03f, -0.02f, 0.998f);
  mmtest::Rng rng(seed);
  m.noise(0.003f, rng);
  m.order(AZ, 1, 3.5f).order(AZ, 2, 1.2f, 0.7f).order(AY, 1, 2.0f, 1.1f).order(AX, 1, 0.5f);
  return m;
}

VibrationResult run(const sig::Machine3& m, const AnalysisConfig& cfg) {
  const std::vector<int16_t> q = m.capture(kLsb, kClip);
  VibrationResult r;
  VibrationAnalyzer va;
  CHECK(va.analyze(SENSOR_ADXL, q.data(), (uint16_t)m.n, 0x07, m.fs, kLsb, kClip, cfg, 1, 0, r) && r.valid);
  return r;
}

void noteBands(const VibrationResult& r, int a, const char* tag) {
  const BandValue* b = r.axis[a].bands;
  mmtest::note("%s %c: %.3f %.3f %.3f %.3f %.3f %.3f mm/s | peaks %.2f/%.3f %.2f/%.3f %.2f/%.3f Hz/mm/s", tag, "XYZ"[a],
               b[0].rms, b[1].rms, b[2].rms, b[3].rms, b[4].rms, b[5].rms, b[0].peakHz, b[0].peakAmp, b[1].peakHz,
               b[1].peakAmp, b[2].peakHz, b[2].peakAmp);
}

} // namespace

// ----------------------------------------------------------- dsp helper ---
MM_TEST(bands_dsp_band_rms_and_peak) {
  // A Hann main lobe (A at bin 100, A/2 next to it) on a 0.01 floor:
  // toneRms = sqrt(A^2 + 2 (A/2)^2) / sqrt(1.5) = A exactly.
  const float A = 2.0f, enbw = 1.5f;
  std::vector<float> amp(512, 0.01f);
  amp[100] = A;
  amp[99] = amp[101] = 0.5f * A;
  float hz = 0.0f, pk = 0.0f;
  const float rms = dsp::bandRmsPeak(amp.data(), 512, 0.5f, 90, 110, enbw, &hz, &pk);
  double p = 0.0;
  for (int k = 90; k <= 110; ++k) p += (double)amp[k] * amp[k];
  CHECK_REL(rms, std::sqrt(p / enbw), 1e-5);
  CHECK_NEAR(hz, 50.0, 1e-3);                      // symmetric lobe: no interpolation offset, df 0.5 Hz
  CHECK_REL(pk, A, 1e-3);
  // A band that ends right after the lobe's flank: its largest bin is the
  // flank (101), and the line amplitude counts only the band's own bins.
  float hz2 = 0.0f, pk2 = 0.0f;
  dsp::bandRmsPeak(amp.data(), 512, 0.5f, 101, 110, enbw, &hz2, &pk2);
  CHECK(pk2 < 0.5f * A);
  CHECK(std::fabs(hz2 - 50.5f) <= 0.26f);         // within half a bin of bin 101
  // empty range and range clipping
  float hz3 = 1.0f, pk3 = 1.0f;
  CHECK(std::isnan(dsp::bandRmsPeak(amp.data(), 512, 0.5f, 120, 110, enbw, &hz3, &pk3)));
  CHECK(std::isnan(hz3) && std::isnan(pk3));
  CHECK(std::isfinite(dsp::bandRmsPeak(amp.data(), 512, 0.5f, -5, 3, enbw, nullptr, nullptr)));   // from bin 1
  mmtest::note("band rms %.4f, peak %.3f Hz %.4f; flank band peak %.3f Hz %.4f", rms, hz, pk, hz2, pk2);
}

// ------------------------------------------------------ the six bands ---
MM_TEST(bands_1x_in_band2_2x_in_band3) {
  const sig::Machine3 m = unbalance(800.0f, 2048, kF0, 301);
  const VibrationResult r = run(m, manualConfig(kF0));
  noteBands(r, AZ, "800 Hz");
  for (uint8_t i = 0; i < MM_BANDS; ++i) CHECK_NEAR(r.bandEdges[i], MM_BAND_EDGE_DEFAULT[i], 1e-6);
  CHECK_NEAR(r.bandHiHz, 360.0, 1e-3);            // vib.hi 1000 Hz capped at 0.45 x 800 Hz
  const BandValue* b = r.axis[AZ].bands;
  // band 2 (0.8X-1.2X): the 1X line
  CHECK_REL(b[1].rms, 3.5, 0.03);
  CHECK_NEAR(b[1].peakHz, kF0, 0.15);
  CHECK_REL(b[1].peakAmp, 3.5, 0.03);
  // band 3 (1.2X-2.2X): the 2X line
  CHECK_REL(b[2].rms, 1.2, 0.05);
  CHECK_NEAR(b[2].peakHz, 2.0f * kF0, 0.15);
  CHECK_REL(b[2].peakAmp, 1.2, 0.05);
  // the other bands hold only noise
  CHECK(b[0].rms < 0.1f);
  CHECK(b[3].rms < 0.15f && b[4].rms < 0.15f && b[5].rms < 0.15f);
  // band 1 starts below vib.lo (0.2X = 4.9 Hz < 10 Hz), band 6 ends at its
  // top: the six bands cover exactly the bins of the ISO overall
  double p = 0.0;
  for (uint8_t i = 0; i < MM_BANDS; ++i) p += (double)b[i].rms * b[i].rms;
  CHECK_REL(std::sqrt(p), r.axis[AZ].velRms, 1e-4);
  // the radial Y axis has its own bands (1X 2.0 mm/s)
  CHECK_REL(r.axis[AY].bands[1].rms, 2.0, 0.04);
  mmtest::note("Z velRms %.4f, sqrt(sum bands^2) %.4f", r.axis[AZ].velRms, std::sqrt(p));
}

MM_TEST(bands_3200hz_band6_to_vib_hi) {
  // 3200 Hz x 4096: vib.hi 1000 Hz is inside the usable band (1440 Hz), so
  // band 6 (10.2X = 251 Hz ..) ends at 1000 Hz; a 23X line lands in it.
  sig::Machine3 m = unbalance(3200.0f, 4096, kF0, 302);
  m.order(AZ, 23, 0.8f);
  const VibrationResult r = run(m, manualConfig(kF0));
  noteBands(r, AZ, "3200 Hz");
  CHECK_NEAR(r.bandHiHz, 1000.0, 1e-3);
  const BandValue& b6 = r.axis[AZ].bands[5];
  CHECK_REL(b6.peakAmp, 0.8, 0.05);
  CHECK_NEAR(b6.peakHz, 23.0f * kF0, 0.2);
  CHECK(b6.rms >= b6.peakAmp * 0.99f);
}

MM_TEST(bands_edges_from_settings_sorted) {
  Settings s;
  std::memset(&s, 0, sizeof s);
  // zero (an old or blank record): the defaults
  AnalysisConfig c0 = makeAnalysisConfig(s, SENSOR_ADXL);
  for (uint8_t i = 0; i < MM_BANDS; ++i) CHECK_NEAR(c0.bandEdges[i], MM_BAND_EDGE_DEFAULT[i], 1e-6);
  // edges as set, also out of order: the analyzer uses them sorted
  const float unsorted[MM_BANDS] = { 1.2f, 0.2f, 0.8f, 3.8f, 2.2f, 10.2f };
  for (uint8_t i = 0; i < MM_BANDS; ++i) s.bandEdge[i] = unsorted[i];
  AnalysisConfig cu = makeAnalysisConfig(s, SENSOR_ADXL);
  for (uint8_t i = 0; i < MM_BANDS; ++i) CHECK_NEAR(cu.bandEdges[i], unsorted[i], 1e-6);
  cu.speedMode = SPEEDMODE_MANUAL;
  cu.rpmNominal = kF0 * 60.0f;
  const sig::Machine3 m = unbalance(800.0f, 2048, kF0, 303);
  const VibrationResult ru = run(m, cu);
  const VibrationResult rd = run(m, manualConfig(kF0));
  for (uint8_t i = 0; i < MM_BANDS; ++i) {
    CHECK_NEAR(ru.bandEdges[i], MM_BAND_EDGE_DEFAULT[i], 1e-6);
    CHECK_NEAR(ru.axis[AZ].bands[i].rms, rd.axis[AZ].bands[i].rms, 1e-6);
  }
  // narrow custom bands: 2X alone in band 4 (1.9X-2.1X), nothing in band 3
  const float narrow[MM_BANDS] = { 0.5f, 0.9f, 1.1f, 1.9f, 2.1f, 5.0f };
  for (uint8_t i = 0; i < MM_BANDS; ++i) s.bandEdge[i] = narrow[i];
  AnalysisConfig cn = makeAnalysisConfig(s, SENSOR_ADXL);
  cn.speedMode = SPEEDMODE_MANUAL;
  cn.rpmNominal = kF0 * 60.0f;
  const VibrationResult rn = run(m, cn);
  noteBands(rn, AZ, "custom edges");
  const BandValue* b = rn.axis[AZ].bands;
  CHECK_REL(b[1].rms, 3.5, 0.03);                 // 0.9X-1.1X: 1X
  CHECK(b[2].rms < 0.15f);                         // 1.1X-1.9X: empty
  CHECK_REL(b[3].rms, 1.2, 0.05);                  // 1.9X-2.1X: 2X
  CHECK_NEAR(b[3].peakHz, 2.0f * kF0, 0.15);
}

MM_TEST(bands_no_speed_no_bands) {
  // Broadband noise only, automatic speed: nothing to anchor the orders on.
  sig::Machine3 m(800.0f, 2048, kF0);
  m.gravity(0.0f, 0.0f, 1.0f);
  mmtest::Rng rng(304);
  m.noise(0.004f, rng);
  AnalysisConfig c = defaultAnalysisConfig();
  c.rpmNominal = 0.0f;                             // no hint
  const VibrationResult r = run(m, c);
  mmtest::note("speed %.3f Hz (conf %.2f)", r.speed.hz, r.speed.confidence);
  CHECK(std::isnan(r.speed.hz));
  for (int a = 0; a < 3; ++a)
    for (uint8_t i = 0; i < MM_BANDS; ++i) {
      CHECK(std::isnan(r.axis[a].bands[i].rms));
      CHECK(std::isnan(r.axis[a].bands[i].peakHz) && std::isnan(r.axis[a].bands[i].peakAmp));
    }
  CHECK(std::isfinite(r.overallVel));              // the overall level is still measured
}

MM_TEST(bands_above_velocity_band_are_nan) {
  // 3000 rpm at 800 Hz: band 6 starts at 10.2 x 50 = 510 Hz, above the
  // usable 360 Hz -> no bins (NAN); band 5 (190-510 Hz) is cut at 360 Hz.
  const float f1 = 50.0f;
  const sig::Machine3 m = unbalance(800.0f, 2048, f1, 305);
  const VibrationResult r = run(m, manualConfig(f1));
  noteBands(r, AZ, "50 Hz");
  const BandValue* b = r.axis[AZ].bands;
  CHECK(std::isnan(b[5].rms) && std::isnan(b[5].peakHz));
  CHECK(std::isfinite(b[4].rms));
  CHECK_REL(b[1].rms, 3.5, 0.03);
  double p = 0.0;
  for (uint8_t i = 0; i < 5; ++i) p += (double)b[i].rms * b[i].rms;
  CHECK_REL(std::sqrt(p), r.axis[AZ].velRms, 1e-4);
}
