// =============================================================================
//  MachineMedic - test_speed.cpp
//  Running-speed estimation (analysis/SpeedEstimator): harmonic series in
//  noise, with and without the nominal-RPM hint, a missing fundamental, a
//  strong 2 x line-frequency line that must not be taken for the shaft, a
//  sweep of speeds/rates, noise only, and the acoustic variant.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include "src/dsp/Dsp.h"
#include "src/core/Settings.h"
#include "src/analysis/SpeedEstimator.h"
#include <cmath>
#include <vector>

using namespace mm;

namespace {

struct Tone { float hz, velMms; };

// Accelerometer record (g) with the given velocity tones + white noise,
// quantised at 3.9 mg/LSB, turned into a velocity spectrum (mm/s per bin,
// 10 Hz .. 0.45 fs) in workA - exactly what VibrationAnalyzer hands over.
uint32_t velSpectrum(float fs, uint32_t n, const std::vector<Tone>& tones, float noiseG,
                     uint32_t seed, float* enbw) {
  sig::Buf x = sig::zeros(n);
  float ph = 0.3f;
  for (const Tone& t : tones) { sig::addVelSine(x, fs, t.hz, t.velMms, ph); ph += 1.1f; }
  mmtest::Rng rng(seed);
  sig::addNoise(x, noiseG, rng);
  sig::addDc(x, 1.0f);
  const std::vector<int16_t> q = sig::toI16(x, 0.0039f);
  float* a = dsp::workA();
  const dsp::WindowInfo wi = dsp::loadWindowedI16(q.data(), 1, n, 0.0039f, 0.0f, WIN_HANN, a, nullptr);
  dsp::rfft(a, (uint16_t)n);
  dsp::rmsAmplitudeInPlace(a, (uint16_t)n, wi.sum);
  const uint32_t nb = n / 2 + 1;
  dsp::accToVelInPlace(a, nb, fs / n, 10.0f, 0.45f * fs);
  *enbw = wi.enbwBins;
  return nb;
}

// A 4-pole motor at 1476 rpm on 50 Hz mains: 1X..4X plus a strong 2xLF
// (100 Hz, magnetostriction) and a 50 Hz line, both stronger than 2X.
std::vector<Tone> motor(float f0) {
  return {{f0, 2.0f}, {2 * f0, 0.7f}, {3 * f0, 0.4f}, {4 * f0, 0.25f}, {100.0f, 3.0f}, {50.0f, 1.0f}};
}

} // namespace

MM_TEST(speed_harmonic_series_with_hint) {
  const float fs = 800.0f, f0 = 24.6f;
  float enbw;
  const uint32_t nb = velSpectrum(fs, 2048, motor(f0), 0.004f, 11, &enbw);
  const SpeedEstimate s = estimateSpeed(dsp::workA(), nb, fs / 2048, 1480.0f / 60.0f, 20.0f, 50.0f,
                                        10.0f, 360.0f, enbw);
  CHECK(s.source == SPEED_AUTO);
  CHECK_REL(s.hz, f0, 0.005);
  CHECK(s.confidence > 0.6f);
  mmtest::note("hint 24.67 Hz: %.4f Hz (%.3f %%), confidence %.2f", s.hz, 100.0 * (s.hz / f0 - 1), s.confidence);
}

MM_TEST(speed_no_hint_ignores_2xLF_line) {
  // Without a hint the strongest line (100 Hz = 2xLF) is the obvious - and
  // wrong - answer; 100/4 = 25 Hz is 1 bin from the true 24.6 Hz.
  const float fs = 800.0f, f0 = 24.6f;
  float enbw;
  const uint32_t nb = velSpectrum(fs, 2048, motor(f0), 0.004f, 12, &enbw);
  const SpeedEstimate s = estimateSpeed(dsp::workA(), nb, fs / 2048, 0.0f, 20.0f, 50.0f, 10.0f, 360.0f, enbw);
  CHECK(s.source == SPEED_AUTO);
  CHECK_REL(s.hz, f0, 0.005);
  CHECK(std::fabs(s.hz - 100.0f) > 1.0f && std::fabs(s.hz - 50.0f) > 1.0f && std::fabs(s.hz - 25.0f) > 0.2f);
  mmtest::note("no hint: %.4f Hz, confidence %.2f", s.hz, s.confidence);

  // the same with 60 Hz mains (120 Hz line)
  std::vector<Tone> t = {{f0 * 1.2f, 2.0f}, {2.4f * f0, 0.7f}, {3.6f * f0, 0.4f}, {120.0f, 3.0f}};
  const uint32_t nb2 = velSpectrum(fs, 2048, t, 0.004f, 13, &enbw);
  const SpeedEstimate s2 = estimateSpeed(dsp::workA(), nb2, fs / 2048, 0.0f, 20.0f, 60.0f, 10.0f, 360.0f, enbw);
  CHECK_REL(s2.hz, 1.2f * f0, 0.005);
}

MM_TEST(speed_missing_fundamental) {
  // Misalignment-like: 1X buried in the noise, 2X and 3X strong.
  const float fs = 3200.0f, f0 = 29.3f;
  float enbw;
  const uint32_t nb = velSpectrum(fs, 4096, {{2 * f0, 3.0f}, {3 * f0, 1.0f}, {100.0f, 2.0f}}, 0.01f, 14, &enbw);
  const SpeedEstimate s = estimateSpeed(dsp::workA(), nb, fs / 4096, 1750.0f / 60.0f, 15.0f, 50.0f,
                                        10.0f, 1000.0f, enbw);
  CHECK_REL(s.hz, f0, 0.005);
  mmtest::note("2X+3X only: %.4f Hz, confidence %.2f", s.hz, s.confidence);
}

MM_TEST(speed_sweep_rates_and_speeds) {
  struct C { float fs; uint32_t n; float f0; float hintRpm; };
  const C cases[] = {
    {800.0f, 2048, 12.4f, 750.0f},    // 744 rpm, 8-pole-ish
    {800.0f, 2048, 49.1f, 2950.0f},   // 2-pole: 1X 0.9 Hz below the 50 Hz line
    {800.0f, 4096, 37.0f, 0.0f},
    {1600.0f, 2048, 61.7f, 3700.0f},
    {3200.0f, 4096, 24.6f, 1480.0f},
    {3200.0f, 4096, 98.3f, 0.0f},     // 5900 rpm, no hint
  };
  int i = 0;
  for (const C& c : cases) {
    std::vector<Tone> t = {{c.f0, 1.5f}, {2 * c.f0, 0.6f}, {3 * c.f0, 0.3f}, {100.0f, 2.5f}};
    float enbw;
    const uint32_t nb = velSpectrum(c.fs, c.n, t, 0.005f, 100 + i++, &enbw);
    const SpeedEstimate s = estimateSpeed(dsp::workA(), nb, c.fs / c.n, c.hintRpm / 60.0f, 20.0f, 50.0f,
                                          10.0f, 0.45f * c.fs, enbw);
    CHECK_REL(s.hz, c.f0, 0.005);
    mmtest::note("fs %.0f n %u f0 %.2f hint %.0f rpm -> %.4f Hz (conf %.2f)", c.fs, c.n, c.f0, c.hintRpm,
                 s.hz, s.confidence);
  }
}

MM_TEST(speed_hint_window_fallback) {
  // Nominal speed is wrong by far more than the tolerance: the full-range
  // search still finds the shaft, with reduced confidence.
  const float fs = 800.0f, f0 = 24.6f;
  float enbw;
  const uint32_t nb = velSpectrum(fs, 2048, motor(f0), 0.004f, 21, &enbw);
  const SpeedEstimate ok = estimateSpeed(dsp::workA(), nb, fs / 2048, 24.7f, 10.0f, 50.0f, 10.0f, 360.0f, enbw);
  const SpeedEstimate fb = estimateSpeed(dsp::workA(), nb, fs / 2048, 2900.0f / 60.0f, 10.0f, 50.0f,
                                         10.0f, 360.0f, enbw);
  CHECK_REL(fb.hz, f0, 0.005);
  CHECK(fb.confidence < ok.confidence);
  CHECK(fb.confidence <= 0.5f);
  mmtest::note("fallback: %.3f Hz conf %.2f (in-window conf %.2f)", fb.hz, fb.confidence, ok.confidence);
}

MM_TEST(speed_noise_only_and_bad_input) {
  float enbw;
  const uint32_t nb = velSpectrum(800.0f, 2048, {}, 0.01f, 31, &enbw);
  const SpeedEstimate s = estimateSpeed(dsp::workA(), nb, 800.0f / 2048, 24.7f, 20.0f, 50.0f, 10.0f, 360.0f, enbw);
  CHECK(s.source == SPEED_NONE || s.confidence < 0.35f);
  mmtest::note("noise only: source %u, %.3f Hz, confidence %.2f", (unsigned)s.source, s.hz, s.confidence);
  const SpeedEstimate bad = estimateSpeed(nullptr, 0, 0.0f, 0.0f, 0.0f, 50.0f, 10.0f, 360.0f, 1.5f);
  CHECK(bad.source == SPEED_NONE && std::isnan(bad.hz) && bad.confidence == 0.0f);
}

MM_TEST(speed_acoustic_tonal_comb) {
  // Fan noise: blade/shaft comb at 24.6 Hz harmonics + 100 Hz hum in pink-ish
  // noise, 16 kHz, Welch-like single 4096 segment (3.9 Hz/bin).
  const float fs = 16000.0f, f0 = 24.6f;
  const uint32_t n = 4096;
  sig::Buf x = sig::zeros(n);
  mmtest::Rng rng(41);
  const float amps[6] = {0.02f, 0.015f, 0.012f, 0.008f, 0.006f, 0.004f};
  sig::addHarmonics(x, fs, f0, amps, 6);
  sig::addSine(x, fs, 100.0f, 0.03f);
  sig::addSine(x, fs, 200.0f, 0.01f);
  sig::addNoise(x, 0.002f, rng);
  float* a = dsp::workA();
  const dsp::WindowInfo wi = dsp::windowInfo(WIN_HANN, n);
  for (uint32_t i = 0; i < n; ++i) a[i] = x[i] * dsp::windowValue(WIN_HANN, i, n);
  dsp::rfft(a, (uint16_t)n);
  dsp::rmsAmplitudeInPlace(a, (uint16_t)n, wi.sum);
  const SpeedEstimate s = estimateSpeedAcoustic(a, n / 2 + 1, fs / n, 24.7f, 20.0f, 50.0f, wi.enbwBins);
  CHECK(s.source == SPEED_ACOUSTIC);
  CHECK_REL(s.hz, f0, 0.01);
  CHECK(s.confidence > 0.3f && s.confidence <= 0.8f);
  mmtest::note("acoustic: %.3f Hz (%.2f %%), confidence %.2f", s.hz, 100.0 * (s.hz / f0 - 1), s.confidence);
}
