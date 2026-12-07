// =============================================================================
//  MachineMedic - test_acoustic.cpp
//  AcousticAnalyzer on synthetic audio: calibrated levels, IEC 61672
//  A-weighting, IEC 61260 octave bands, line hum, cavitation (broadband HF
//  noise) vs tonal sound, squeal vs gear whine, envelope detection of
//  bearing impacts at BPFO, clipping.
//
//  Calibration used throughout: micDbOffset = 120 dB, i.e. a full-scale sine
//  (23170.475 counts RMS) is 120 dB SPL, 94 dB SPL (1 Pa) is -26 dBFS.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include "src/analysis/AcousticAnalyzer.h"
#include "src/analysis/SpectrumStore.h"
#include "src/dsp/Dsp.h"

using namespace mm;

namespace {

const float kOffset = 120.0f;

// counts RMS of a tone at `spl` dB SPL with the test calibration
float countsFor(float spl) { return MM_DBFS_REF_COUNTS * std::pow(10.0f, (spl - kOffset) / 20.0f); }

AnalysisConfig micCfg() {
  AnalysisConfig c = defaultAnalysisConfig();
  c.window = WIN_HANN;
  c.audioFftN = 4096;
  c.lineHz = 50.0f;
  c.micDbOffset = kOffset;
  c.micEnvLoHz = 2000.0f;
  c.micEnvHiHz = 8000.0f;
  c.bearingValid = false;
  c.gearTeeth = 0;
  c.blades = 0;
  c.avgCount = 1;
  c.avgMode = AVG_LINEAR;
  return c;
}

AcousticResult analyze(const sig::Buf& x, float fs, const AnalysisConfig& c, float speedHz = NAN,
                       uint8_t src = SENSOR_XMIC) {
  std::vector<int16_t> q = sig::toI16(x, 1.0f);
  AcousticResult r;
  AcousticAnalyzer a;
  a.analyze(src, q.data(), (uint32_t)q.size(), fs, c, speedHz, 7, 1000, true, r);
  return r;
}

// IEC 61672-1 exact A-weighting (double precision reference).
double aWeightRef(double f) {
  const double f2 = f * f;
  const double ra = (12194.217 * 12194.217 * f2 * f2) /
                    ((f2 + 20.598997 * 20.598997) *
                     std::sqrt((f2 + 107.65265 * 107.65265) * (f2 + 737.86223 * 737.86223)) *
                     (f2 + 12194.217 * 12194.217));
  return 20.0 * std::log10(ra) + 1.99966;
}

} // namespace

MM_TEST(acoustic_tone_level_calibrated) {
  // 1 kHz, 94 dB SPL on both microphone paths
  struct Case { float fs; uint32_t n; uint8_t src; } cases[2] = {
    { 32000.0f, 16384, SENSOR_XMIC }, { 16000.0f, 8192, SENSOR_PDM } };
  for (const Case& k : cases) {
    sig::Buf x = sig::zeros(k.n);
    sig::addSine(x, k.fs, 1000.0f, countsFor(94.0f));
    mmtest::Rng rng(11);
    sig::addNoise(x, 2.0f, rng);
    const AcousticResult r = analyze(x, k.fs, micCfg(), NAN, k.src);
    CHECK(r.valid);
    CHECK(r.source == k.src);
    CHECK_NEAR(r.levelDbFs, -26.0f, 0.05f);
    CHECK_NEAR(r.levelDbSpl, 94.0f, 0.05f);
    CHECK_NEAR(r.levelDbA, 94.0f, 0.15f);              // A(1 kHz) = 0 dB
    CHECK_NEAR(r.peakDbSpl, 94.0f + 3.01f, 0.1f);      // Lpk of a sine = Lrms + 3 dB
    CHECK_NEAR(r.crest, 1.414f, 0.02f);
    CHECK_NEAR(r.kurtosis, 1.5f, 0.05f);               // sine
    CHECK(r.fftN == 4096);
    CHECK_NEAR(r.df, k.fs / 4096.0f, 1e-3f);
    CHECK(r.segments == (uint8_t)(1 + (k.n - 4096) / 2048));
    CHECK_NEAR(r.octaveDb[4], 94.0f, 0.2f);            // 1 kHz band
    CHECK(r.octaveDb[3] < 60.0f && r.octaveDb[5] < 60.0f);
    CHECK(r.peakCount >= 1);
    CHECK_NEAR(r.peaks[0].freqHz, 1000.0f, 1.0f);
    CHECK_NEAR(r.peaks[0].amp, 94.0f, 0.3f);            // tonal line in dB SPL
    CHECK(r.tonalityDb > 40.0f);
    CHECK(r.flatness < 0.05f);
    CHECK_NEAR(r.centroidHz, 1000.0f, 30.0f);
    CHECK(!r.clipped);
    const SpectrumView v = g_spectra.view(k.src == SENSOR_XMIC ? SLOT_XMIC : SLOT_PDM);
    CHECK(v.valid && std::fabs(v.df - r.df) < 1e-4f);
    mmtest::note("fs %.0f: %.2f dBFS %.2f dB SPL %.2f dB(A) Lpk %.2f oct1k %.2f",
                 k.fs, r.levelDbFs, r.levelDbSpl, r.levelDbA, r.peakDbSpl, r.octaveDb[4]);
  }
}

MM_TEST(acoustic_a_weighting_iec61672) {
  // IEC 61672-1 Table 2 (nominal): 100 Hz -19.1 dB, 1 kHz 0.0 dB, 10 kHz -2.5 dB
  const float f[3] = { 100.0f, 1000.0f, 10000.0f };
  const float iec[3] = { -19.1f, 0.0f, -2.5f };
  const float fs = 32000.0f;
  for (int i = 0; i < 3; ++i) {
    sig::Buf x = sig::zeros(16384);
    sig::addSine(x, fs, f[i], countsFor(80.0f));
    const AcousticResult r = analyze(x, fs, micCfg());
    const float a = r.levelDbA - r.levelDbSpl;
    mmtest::note("%5.0f Hz: dB(A)-dB = %.2f dB (IEC %.1f, exact formula %.2f)", f[i], a, iec[i],
                 aWeightRef(f[i]));
    CHECK_NEAR(a, iec[i], 0.5f);
    CHECK_NEAR(a, aWeightRef(f[i]), 0.2f);
  }
  // the DSP helper agrees with the reference at the exact base-10 octave centres
  CHECK_NEAR(dsp::aWeightDb(31.6228f), -39.4f, 0.1f);
  CHECK_NEAR(dsp::aWeightDb(1000.0f), 0.0f, 0.02f);
  CHECK_NEAR(dsp::aWeightDb(3981.07f), 1.0f, 0.1f);
}

MM_TEST(acoustic_octave_band_of_tone) {
  const float fs = 16000.0f;                           // PDM 16 kHz: Nyquist 8 kHz
  sig::Buf x = sig::zeros(8192);
  sig::addSine(x, fs, 250.0f, countsFor(80.0f));
  mmtest::Rng rng(5);
  sig::addNoise(x, 1.0f, rng);
  const AcousticResult r = analyze(x, fs, micCfg(), NAN, SENSOR_PDM);
  CHECK(r.valid);
  CHECK_NEAR(r.octaveDb[2], 80.0f, 0.3f);              // 250 Hz band (177.8 .. 354.8 Hz)
  CHECK(r.octaveDb[1] < 55.0f);
  CHECK(r.octaveDb[3] < 55.0f);
  CHECK(std::isnan(r.octaveDb[8]));                   // 16 kHz band centre above Nyquist
  CHECK(!std::isnan(r.octaveDb[7]));                  // 8 kHz band: partial up to Nyquist
  // band power sums back to the total (all energy is in the 250 Hz band)
  double p = 0.0;
  for (int b = 0; b < OCTAVE_COUNT; ++b)
    if (!std::isnan(r.octaveDb[b])) p += std::pow(10.0, r.octaveDb[b] / 10.0);
  CHECK_NEAR(10.0 * std::log10(p), r.levelDbSpl, 0.2);
}

MM_TEST(acoustic_line_hum_detection) {
  const float fs = 32000.0f;
  mmtest::Rng rng(21);
  sig::Buf noise = sig::zeros(16384);
  sig::addNoise(noise, 100.0f, rng);
  sig::Buf hum = noise;
  sig::addSine(hum, fs, 100.0f, 300.0f);              // 2 x 50 Hz magnetostriction hum
  const AcousticResult rh = analyze(hum, fs, micCfg());
  const AcousticResult rn = analyze(noise, fs, micCfg());
  mmtest::note("hum %.1f dB with 100 Hz tone, %.1f dB noise only", rh.humDb, rn.humDb);
  CHECK(rh.humDb > 20.0f);
  CHECK(rn.humDb < 8.0f);
  // 60 Hz mains: hum at 120 Hz
  AnalysisConfig c60 = micCfg();
  c60.lineHz = 60.0f;
  sig::Buf h60 = noise;
  sig::addSine(h60, fs, 120.0f, 300.0f);
  CHECK(analyze(h60, fs, c60).humDb > 20.0f);
  CHECK(analyze(hum, fs, c60).humDb < 8.0f);         // 100 Hz is not 60 Hz hum
}

MM_TEST(acoustic_cavitation_index_broadband_vs_tonal) {
  const float fs = 32000.0f;
  mmtest::Rng rng(3);
  sig::Buf white = sig::zeros(16384);
  sig::addNoise(white, 2000.0f, rng);
  const AcousticResult rw = analyze(white, fs, micCfg());
  sig::Buf tonal = sig::zeros(16384);
  const float h[5] = { 2000.0f, 1500.0f, 1000.0f, 800.0f, 600.0f };
  sig::addHarmonics(tonal, fs, 300.0f, h, 5);
  sig::addNoise(tonal, 20.0f, rng);
  const AcousticResult rt = analyze(tonal, fs, micCfg());
  mmtest::note("white: cav %.2f flat %.2f HF %.1f dB | tonal: cav %.2f flat %.3f HF %.1f dB",
               rw.cavitationIndex, rw.flatness, rw.hfRatioDb, rt.cavitationIndex, rt.flatness, rt.hfRatioDb);
  CHECK(rw.cavitationIndex > 0.7f);
  CHECK(rw.flatness > 0.6f);
  CHECK(rw.hfRatioDb > -1.5f && rw.hfRatioDb <= 0.0f);   // 87.5 % of white noise is above 2 kHz
  CHECK(rt.cavitationIndex < 0.2f);
  CHECK(rt.flatness < 0.2f);
  CHECK(rt.hfRatioDb < -20.0f);
  CHECK(rw.squealIndex < 0.2f);                         // no tone in white noise
  CHECK(rw.kurtosis > 2.8f && rw.kurtosis < 3.2f);      // Gaussian
}

MM_TEST(acoustic_squeal_vs_gear_whine) {
  const float fs = 32000.0f;
  mmtest::Rng rng(8);
  sig::Buf x = sig::zeros(16384);
  sig::addSine(x, fs, 2500.0f, 3000.0f);
  sig::addNoise(x, 100.0f, rng);
  AnalysisConfig c = micCfg();
  // 2500 Hz is ~101.2 x 24.7 Hz: no shaft harmonic, no gear -> squeal
  const AcousticResult rs = analyze(x, fs, c, 24.7f);
  // the same tone is the mesh frequency of a 100-tooth gear at 25 Hz -> whine, not squeal
  c.gearTeeth = 100;
  const AcousticResult rg = analyze(x, fs, c, 25.0f);
  // a low-order (10X) shaft harmonic is not a squeal either
  AnalysisConfig c2 = micCfg();
  const AcousticResult rh = analyze(x, fs, c2, 250.0f);
  mmtest::note("squeal %.2f (free tone), %.2f (GMF), %.2f (10X); cavitation %.2f",
               rs.squealIndex, rg.squealIndex, rh.squealIndex, rs.cavitationIndex);
  CHECK(rs.squealIndex > 0.6f);
  CHECK(rg.squealIndex < 0.1f);
  CHECK(rh.squealIndex < 0.1f);
  CHECK(rs.cavitationIndex < 0.1f);                     // strong HF tone: not cavitation
}

MM_TEST(acoustic_envelope_bpfo_impacts) {
  const float fs = 32000.0f, shaft = 25.0f;
  AnalysisConfig c = micCfg();
  c.bearingValid = true;                               // CWRU / SKF 6205-2RS factors
  c.bearingOrders[BD_BPFO] = 3.5848f;
  c.bearingOrders[BD_BPFI] = 5.4152f;
  c.bearingOrders[BD_BSF] = 2.3567f;
  c.bearingOrders[BD_FTF] = 0.39828f;
  mmtest::Rng rng(42);
  sig::Buf base = sig::zeros(16384);
  sig::addSine(base, fs, 4.0f * shaft, 500.0f);        // some machine tone
  sig::addNoise(base, 200.0f, rng);
  sig::Buf faulty = base;
  sig::ImpactTrain it = sig::impactTrain(3.5848f * shaft, 4000.0f, 3000.0f);
  it.zeta = 0.05f;
  it.jitterPct = 1.0f;
  sig::addImpacts(faulty, fs, it, rng);
  const AcousticResult rf = analyze(faulty, fs, c, shaft);
  const AcousticResult rh = analyze(base, fs, c, shaft);
  mmtest::note("BPFO %.1f Hz: env SNR %.1f dB x%u harmonics (healthy %.1f dB); BPFI %.1f dB; "
               "env fs %.0f df %.2f band %.0f-%.0f kurt %.1f",
               3.5848f * shaft, rf.env.defectSnrDb[BD_BPFO], rf.env.defectHarmonics[BD_BPFO],
               rh.env.defectSnrDb[BD_BPFO], rf.env.defectSnrDb[BD_BPFI], rf.env.fs, rf.env.df,
               rf.env.bandLoHz, rf.env.bandHiHz, rf.env.bandKurtosis);
  CHECK(rf.env.valid);
  CHECK_NEAR(rf.env.bandLoHz, 2000.0f, 1e-3f);
  CHECK_NEAR(rf.env.bandHiHz, 8000.0f, 1e-3f);
  CHECK(rf.env.defectSnrDb[BD_BPFO] > 10.0f);
  CHECK(rf.env.defectHarmonics[BD_BPFO] >= 2);
  CHECK(rf.env.defectSnrDb[BD_BPFI] < 8.0f);
  CHECK(rh.env.defectSnrDb[BD_BPFO] < 8.0f);
  CHECK(rf.env.bandKurtosis > rh.env.bandKurtosis + 1.0f);   // impulsive
  CHECK(rf.env.peakCount >= 1);
  CHECK_NEAR(rf.env.peaks[0].freqHz, 3.5848f * shaft, 2.0f * rf.env.df);
  CHECK(!std::isnan(rf.env.syncSnrDb));
  // without the speed no order matching is possible
  const AcousticResult rn = analyze(faulty, fs, c, NAN);
  CHECK(std::isnan(rn.env.defectSnrDb[BD_BPFO]));
  CHECK(std::isnan(rn.env.syncSnrDb));
  CHECK(rn.env.valid);
}

// The audio arena (Limits.h) gives the external mic 8192 samples while the
// onboard mic records too (the PDM mic gets the remaining 4096) and one mic
// alone up to 12288 (not a power of two).  Every length must give a usable
// spectrum and envelope; the 12288 record must use all of its samples in the
// envelope FFT (decimation 12 -> 1024 points, 2.6 Hz bins), not 2/3 of them.
MM_TEST(acoustic_arena_record_lengths) {
  const float fs = 32000.0f, shaft = 25.0f;
  AnalysisConfig c = micCfg();
  c.bearingValid = true;
  c.bearingOrders[BD_BPFO] = 3.5848f;
  c.bearingOrders[BD_BPFI] = 5.4152f;
  c.bearingOrders[BD_BSF] = 2.3567f;
  c.bearingOrders[BD_FTF] = 0.39828f;
  const uint32_t lens[4] = { 12288, 8192, 4096, 2048 };
  for (int i = 0; i < 4; ++i) {
    mmtest::Rng rng(500u + (uint32_t)i);
    sig::Buf x = sig::zeros(lens[i]);
    sig::addNoise(x, 200.0f, rng);
    sig::ImpactTrain it = sig::impactTrain(3.5848f * shaft, 4500.0f, 3000.0f);
    it.zeta = 0.04f;
    sig::addImpacts(x, fs, it, rng);
    const AcousticResult r = analyze(x, fs, c, shaft);
    mmtest::note("n %5u: fft %u x%u seg, env fs %.0f df %.2f, BPFO %.1f dB x%u", (unsigned)lens[i],
                 (unsigned)r.fftN, (unsigned)r.segments, r.env.fs, r.env.df, r.env.defectSnrDb[BD_BPFO],
                 (unsigned)r.env.defectHarmonics[BD_BPFO]);
    CHECK(r.valid && r.env.valid && r.n == lens[i]);
    CHECK(r.fftN == (lens[i] >= 4096 ? 4096 : lens[i]));
    CHECK(r.segments == (lens[i] >= 4096 ? 1 + (lens[i] - 4096) / 2048 : 1));
    CHECK_NEAR(r.env.df, fs / (float)lens[i], 1e-3f);      // the whole record reaches the envelope FFT
    CHECK(r.env.defectSnrDb[BD_BPFO] > 12.0f);
  }
}

MM_TEST(acoustic_clipping_and_invalid_input) {
  const float fs = 16000.0f;
  sig::Buf x = sig::zeros(8192);
  sig::addSine(x, fs, 440.0f, 30000.0f);              // peak 42426 counts -> clipped
  const AcousticResult r = analyze(x, fs, micCfg(), NAN, SENSOR_PDM);
  CHECK(r.valid);
  CHECK(r.clipped);
  sig::Buf y = sig::zeros(8192);
  sig::addSine(y, fs, 440.0f, 10000.0f);
  CHECK(!analyze(y, fs, micCfg(), NAN, SENSOR_PDM).clipped);
  // too short / no data -> invalid, all NAN
  AcousticResult z;
  AcousticAnalyzer a;
  std::vector<int16_t> s(100, 0);
  CHECK(!a.analyze(SENSOR_PDM, s.data(), 100, fs, micCfg(), NAN, 1, 0, false, z));
  CHECK(!z.valid);
  CHECK(std::isnan(z.levelDbSpl));
  CHECK(!a.analyze(SENSOR_PDM, nullptr, 8192, fs, micCfg(), NAN, 1, 0, false, z));
}
