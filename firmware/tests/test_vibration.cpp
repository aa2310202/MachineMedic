// =============================================================================
//  MachineMedic - test_vibration.cpp
//  VibrationAnalyzer on synthetic 3-axis ADXL345 captures (3.9 mg/LSB,
//  interleaved x,y,z int16, gravity on Z, X = shaft direction):
//    healthy, unbalance, parallel misalignment, angular misalignment, bent
//    shaft, looseness, outer race (6205 BPFO impacts ringing an in-band
//    resonance), inner race (BPFI impacts modulated by 1X),
//  at 800 Hz (I2C default) and 3200 Hz.  The tests assert the FEATURES the
//  diagnosis relies on - order ratios, harmonic counts, envelope SNRs,
//  speed, ISO zone - not a diagnosis (that is test_diagnosis*).
//
//  Shaft: 4-pole motor at 1476 rpm (24.6 Hz), nominal 1480 rpm +/-20 %.
//  Bearing: CWRU SKF 6205-2RS -> BPFO 88.19 Hz, BPFI 133.21 Hz.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include "src/analysis/VibrationAnalyzer.h"
#include "src/analysis/Bearings.h"
#include "src/analysis/Iso.h"
#include "src/analysis/SpectrumStore.h"
#include "src/dsp/Dsp.h"
#include <chrono>
#include <cmath>
#include <cstring>

using namespace mm;

namespace {

const float kF0 = 24.6f;           // shaft speed (Hz)
const float kLsb = 0.0039f;        // ADXL345 full resolution
const int16_t kClip = 4095;        // +/-16 g range, 13-bit

enum { AX = 0, AY = 1, AZ = 2 };   // sensor axes; X axial, Y/Z radial

AnalysisConfig baseConfig(bool bearing) {
  AnalysisConfig c = defaultAnalysisConfig();
  c.rpmNominal = 1480.0f;
  c.rpmTolPct = 20.0f;
  if (bearing) {
    BearingConfig b = {0, 0, 0.0f, 0.0f, 0.0f};
    for (uint8_t i = 0; i < bearingLibraryCount(); ++i)
      if (std::strcmp(bearingLibrary(i).name, "6205-2RS SKF") == 0) b.libIndex = (uint8_t)(2 + i);
    c.bearingValid = resolveBearing(b, c.bearingOrders);
  }
  return c;
}

sig::Machine3 machine(float fs, uint32_t n, uint32_t seed) {
  sig::Machine3 m(fs, n, kF0);
  m.gravity(0.05f, -0.02f, 0.998f);
  mmtest::Rng rng(seed);
  m.noise(0.003f, rng);
  return m;
}

VibrationResult run(const sig::Machine3& m, const AnalysisConfig& cfg, uint32_t id = 1) {
  const std::vector<int16_t> q = m.capture(kLsb, kClip);
  VibrationResult r;
  VibrationAnalyzer va;
  const bool ok = va.analyze(SENSOR_ADXL, q.data(), (uint16_t)m.n, 0x07, m.fs, kLsb, kClip, cfg, id, 1000, r);
  CHECK(ok && r.valid);
  return r;
}

inline float ord(const VibrationResult& r, int axis, uint8_t idx) { return r.axis[axis].orders[idx]; }
inline float maxRadial1X(const VibrationResult& r) {
  return std::fmax(ord(r, AY, ORD_1X), ord(r, AZ, ORD_1X));
}

void noteAxis(const VibrationResult& r, int a, const char* tag) {
  const AxisFeatures& f = r.axis[a];
  mmtest::note("%s %c: vel %.2f mm/s, 1X %.2f 2X %.2f 3X %.2f 0.5X %.2f, harm %u half %u, non-sync %.3f, "
               "kurt %.2f crest %.2f", tag, "XYZ"[a], f.velRms, f.orders[ORD_1X], f.orders[ORD_2X], f.orders[ORD_3X],
               f.orders[ORD_0_5X], f.harmonicCount, f.halfHarmonicCount, f.nonSyncVel, f.kurtosis, f.crest);
}

void noteEnv(const VibrationResult& r, const char* tag) {
  const EnvelopeFeatures& e = r.env;
  mmtest::note("%s env %.0f-%.0f Hz fs %.0f: BPFO %.1f dB (%u) BPFI %.1f dB (%u) BSF %.1f FTF %.1f, sb %.1f, 1X %.1f, "
               "kurt %.1f, top %.1f Hz", tag, e.bandLoHz, e.bandHiHz, e.fs, e.defectSnrDb[BD_BPFO],
               e.defectHarmonics[BD_BPFO], e.defectSnrDb[BD_BPFI], e.defectHarmonics[BD_BPFI], e.defectSnrDb[BD_BSF],
               e.defectSnrDb[BD_FTF], e.innerSidebandDb, e.syncSnrDb, e.bandKurtosis,
               e.peakCount ? e.peaks[0].freqHz : 0.0f);
}

void checkSpeed(const VibrationResult& r) {
  CHECK(r.speed.source == SPEED_AUTO);
  CHECK_REL(r.speed.hz, kF0, 0.005);
  CHECK(r.speed.confidence > 0.5f);
}

} // namespace

// ------------------------------------------------------------------ healthy ---
MM_TEST(vib_healthy_all_fields) {
  sig::Machine3 m = machine(3200.0f, 4096, 101);
  m.order(AZ, 1, 0.40f).order(AY, 1, 0.35f, 1.2f).order(AX, 1, 0.15f).order(AZ, 2, 0.06f);
  const VibrationResult r = run(m, baseConfig(true));
  checkSpeed(r);
  CHECK(r.source == SENSOR_ADXL && r.captureId == 1 && r.timestampMs == 1000);
  CHECK(r.n == 4096 && r.fs == 3200.0f);
  CHECK_NEAR(r.df, 3200.0 / 4096, 1e-6);
  CHECK_NEAR(r.fmaxHz, 1250.0, 1e-3);
  CHECK(r.axesMask == 0x07 && r.primaryAxis == AXIS_Z && r.axialAxis == AXIS_X);
  CHECK(r.isoZone == ZONE_A && r.overallVel < 0.71f);
  CHECK_REL(r.overallVel, r.axis[AZ].velRms, 1e-6);
  CHECK(!r.clipped && !r.overrun);
  for (int a = 0; a < 3; ++a) {
    const AxisFeatures& f = r.axis[a];
    const float v[] = {f.dcG, f.accRms, f.accPeak, f.accP2P, f.crest, f.kurtosis, f.skewness, f.velRms,
                       f.accBandRms, f.hfRms, f.dispP2P, f.noiseFloorVel, f.subSyncVel, f.nonSyncVel};
    bool finite = true;
    for (float x : v) finite &= std::isfinite(x);
    for (uint8_t i = 0; i < ORDER_COUNT; ++i) finite &= std::isfinite(f.orders[i]);   // 10X = 246 Hz in band
    CHECK_MSG(finite, "every feature of an analysed axis is computed");
    CHECK(f.harmonicCount == 0 && f.halfHarmonicCount == 0);
    CHECK(f.nonSyncVel < 0.05f);
    CHECK(f.kurtosis < 3.6f && f.crest < 5.0f);
    // 4X = 98.4 Hz is only 2 bins (0.78 Hz/bin) from 2xLF = 100 Hz: not resolvable
    CHECK(std::isnan(f.line2xVel));
  }
  CHECK_NEAR(r.axis[AZ].dcG, 0.998, 0.005);
  CHECK_NEAR(r.tiltPitchDeg, std::atan2(-0.05, std::sqrt(0.02 * 0.02 + 0.998 * 0.998)) * 57.29578, 0.3);
  CHECK_NEAR(r.tiltRollDeg, std::atan2(-0.02, 0.998) * 57.29578, 0.3);
  // envelope: computed, nothing bearing-like
  CHECK(r.env.valid && std::isfinite(r.env.rms) && std::isfinite(r.env.bandKurtosis));
  for (uint8_t d = 0; d < BD_COUNT; ++d) {
    CHECK(std::isfinite(r.env.defectSnrDb[d]));
    CHECK(r.env.defectSnrDb[d] < 10.0f);
  }
  CHECK(std::isfinite(r.env.syncSnrDb) && std::isfinite(r.env.innerSidebandDb));
  CHECK_NEAR(r.env.bandKurtosis, 3.0, 0.6);
  // spectra landed in the store with the estimated speed
  const SpectrumView z = g_spectra.view(SLOT_ADXL_Z), x = g_spectra.view(SLOT_ADXL_X);
  const SpectrumView e = g_spectra.view(SLOT_ADXL_ENV);
  CHECK(z.valid && z.nbins == 2049 && z.captureId == 1 && z.kind == SPEC_ACC);
  CHECK(z.speedHz == r.speed.hz && x.speedHz == r.speed.hz);
  CHECK(e.valid && e.kind == SPEC_ENV && std::fabs(e.df - r.env.df) < 1e-6f);
  // the stored acceleration spectrum reproduces the 1X velocity (power sum
  // of the Hann main lobe / ENBW: 24.6 Hz sits half-way between two bins)
  const int k1 = (int)(kF0 / z.df + 0.5f);
  double p = 0;
  for (int k = k1 - 2; k <= k1 + 2; ++k) {
    const double v = SpectrumStore::valueAt(z, (uint16_t)k, SPEC_VEL);
    p += v * v;
  }
  CHECK_REL(std::sqrt(p / 1.5), 0.40, 0.03);
  noteAxis(r, AZ, "healthy");
  noteEnv(r, "healthy");
}

// ---------------------------------------------------------------- unbalance ---
MM_TEST(vib_unbalance_800hz) {
  sig::Machine3 m = machine(800.0f, 2048, 202);
  m.order(AZ, 1, 3.5f).order(AY, 1, 3.0f, 1.57f).order(AX, 1, 0.5f);
  m.order(AZ, 2, 0.15f).tone(AZ, 100.0f, 0.3f);      // a little 2X, a 2xLF line
  const VibrationResult r = run(m, baseConfig(false));
  checkSpeed(r);
  const AxisFeatures& z = r.axis[AZ];
  CHECK_REL(z.orders[ORD_1X], 3.5, 0.03);
  CHECK(z.orders[ORD_2X] / z.orders[ORD_1X] < 0.1f);
  CHECK(ord(r, AX, ORD_1X) / maxRadial1X(r) < 0.3f);
  CHECK(z.harmonicCount == 0 && z.halfHarmonicCount == 0);
  CHECK_REL(z.velRms, std::sqrt(3.5 * 3.5 + 0.15 * 0.15 + 0.3 * 0.3), 0.05);
  CHECK(r.isoZone == ZONE_C);                         // class I: 1.8 < 3.5 <= 4.5
  // 1X displacement 3.5/(2 pi 24.6) mm RMS -> sine-equivalent p-p
  CHECK_REL(z.dispP2P, 2.828 * 3.5 / (6.2832 * kF0) * 1000.0, 0.08);
  CHECK_REL(z.line2xVel, 0.3, 0.1);                   // 4X = 98.4 Hz is 4 bins away: resolvable
  CHECK(z.peakCount >= 1);
  CHECK_NEAR(z.peaks[0].freqHz, kF0, 0.1);
  CHECK_REL(z.peaks[0].amp, 3.5, 0.03);
  CHECK(z.nonSyncVel < 0.1f);                         // the 100 Hz line is electrical, not "non-sync"
  // exactly the three lines: 1X, 2xLF, 2X (no side-lobe "peaks" next to the strong 1X)
  CHECK(z.peakCount == 3);
  for (uint8_t i = 0; i < z.peakCount; ++i)
    mmtest::note("peak %u: %.2f Hz %.3f mm/s %.1f dB", i, z.peaks[i].freqHz, z.peaks[i].amp, z.peaks[i].prominenceDb);
  // band clamp at 800 Hz ODR: velocity band 10..360 Hz, envelope 150..360 Hz
  CHECK_NEAR(r.env.bandLoHz, 150.0, 1e-3);
  CHECK_NEAR(r.env.bandHiHz, 360.0, 1e-3);
  noteAxis(r, AZ, "unbalance");
}

// ------------------------------------------------------------- misalignment ---
MM_TEST(vib_parallel_misalignment) {
  sig::Machine3 m = machine(3200.0f, 4096, 303);
  m.order(AZ, 1, 1.5f).order(AZ, 2, 2.2f).order(AZ, 3, 0.6f);
  m.order(AY, 1, 1.2f, 0.7f).order(AY, 2, 1.8f, 2.0f).order(AY, 3, 0.4f);
  m.order(AX, 1, 0.3f).order(AX, 2, 0.4f);
  const VibrationResult r = run(m, baseConfig(false));
  checkSpeed(r);
  const AxisFeatures& z = r.axis[AZ];
  CHECK(z.orders[ORD_2X] / z.orders[ORD_1X] > 1.2f);           // 2X dominant radially
  CHECK(ord(r, AX, ORD_1X) / maxRadial1X(r) < 0.5f);           // ... axial stays low
  CHECK(z.harmonicCount >= 2 && z.harmonicCount <= 3);
  CHECK(z.halfHarmonicCount == 0);
  noteAxis(r, AZ, "parallel");
  noteAxis(r, AX, "parallel");
}

MM_TEST(vib_angular_misalignment) {
  sig::Machine3 m = machine(3200.0f, 4096, 404);
  m.order(AX, 1, 2.5f).order(AX, 2, 1.8f, 0.4f).order(AX, 3, 0.5f);   // axial 1X + 2X
  m.order(AZ, 1, 1.4f).order(AZ, 2, 0.7f);
  m.order(AY, 1, 1.2f, 1.0f).order(AY, 2, 0.5f);
  const VibrationResult r = run(m, baseConfig(false));
  checkSpeed(r);
  CHECK(ord(r, AX, ORD_1X) / maxRadial1X(r) > 1.2f);
  CHECK(ord(r, AX, ORD_2X) / ord(r, AX, ORD_1X) > 0.5f);
  // ISO overall uses the radial axes only (axial X is 3.1 mm/s here)
  CHECK_REL(r.overallVel, std::sqrt(1.4 * 1.4 + 0.7 * 0.7), 0.05);
  CHECK(r.isoZone == ZONE_B);
  CHECK(r.axis[AX].velRms > r.overallVel);
  noteAxis(r, AX, "angular");
}

MM_TEST(vib_bent_shaft) {
  sig::Machine3 m = machine(3200.0f, 4096, 505);
  m.order(AX, 1, 3.0f).order(AX, 2, 0.4f);           // axial 1X dominant, little 2X
  m.order(AZ, 1, 1.8f).order(AZ, 2, 0.2f);
  m.order(AY, 1, 1.6f, 1.3f);
  const VibrationResult r = run(m, baseConfig(false));
  checkSpeed(r);
  CHECK(ord(r, AX, ORD_1X) / maxRadial1X(r) > 1.4f);
  CHECK(ord(r, AX, ORD_2X) / ord(r, AX, ORD_1X) < 0.25f);
  CHECK(r.axis[AX].harmonicCount <= 1);
  noteAxis(r, AX, "bent");
}

// ---------------------------------------------------------------- looseness ---
MM_TEST(vib_mechanical_looseness) {
  sig::Machine3 m = machine(3200.0f, 4096, 606);
  const float harm[] = {2.0f, 1.0f, 0.8f, 0.6f, 0.5f, 0.45f};
  for (int k = 0; k < 6; ++k) m.order(AZ, (float)(k + 1), harm[k], 0.3f * k * k);
  const float half[] = {0.6f, 0.7f, 0.5f, 0.45f};      // 0.5X 1.5X 2.5X 3.5X
  for (int k = 0; k < 4; ++k) m.order(AZ, 0.5f + k, half[k], 1.0f + k);
  m.order(AY, 1, 1.5f).order(AX, 1, 0.4f);
  const VibrationResult r = run(m, baseConfig(false));
  checkSpeed(r);
  const AxisFeatures& z = r.axis[AZ];
  CHECK(z.harmonicCount >= 4);
  CHECK(z.halfHarmonicCount >= 3);
  CHECK_REL(z.orders[ORD_0_5X], 0.6, 0.05);
  CHECK(z.subSyncVel > 0.5f);                          // 0.5X inside 0.2X..0.8X
  noteAxis(r, AZ, "looseness");

  // same machine, unbalance only: counts stay at zero (threshold 20 % of 1X)
  sig::Machine3 u = machine(3200.0f, 4096, 607);
  u.order(AZ, 1, 2.0f).order(AZ, 2, 0.3f).order(AZ, 3, 0.2f).order(AZ, 0.5f, 0.1f);
  const VibrationResult ru = run(u, baseConfig(false));
  CHECK(ru.axis[AZ].harmonicCount == 0 && ru.axis[AZ].halfHarmonicCount == 0);
}

// ------------------------------------------------------------ bearing faults ---
namespace {
struct BearingCase { float fs; uint32_t n; float resHz; float envLo, envHi; bool impulsive; };
const BearingCase kBearingCases[] = {
  // ADXL over SPI, 1 kHz resonance in a custom band: ring-downs (tau 2.7 ms)
  // die out between impacts -> impulsive waveform
  {3200.0f, 4096, 1000.0f, 700.0f, 1300.0f, true},
  // I2C default rate + default band (-> 150..360 Hz): a 280 Hz mode rings
  // for ~10 ms, about one impact period - the waveform is no longer
  // impulsive, the envelope still shows the defect rate
  {800.0f, 2048, 280.0f, 150.0f, 380.0f, false},
};
}

MM_TEST(vib_bearing_outer_race_bpfo) {
  int i = 0;
  for (const BearingCase& bc : kBearingCases) {
    AnalysisConfig cfg = baseConfig(true);
    cfg.envLoHz = bc.envLo;
    cfg.envHiHz = bc.envHi;
    const float bpfo = cfg.bearingOrders[BD_BPFO] * kF0;
    sig::Machine3 m = machine(bc.fs, bc.n, 707 + i);
    m.order(AZ, 1, 1.0f).order(AZ, 2, 0.25f).order(AZ, 3, 0.12f).order(AY, 1, 0.8f).order(AX, 1, 0.3f);
    mmtest::Rng rng(70 + i);
    sig::ImpactTrain it = sig::impactTrain(bpfo, bc.resHz, 0.4f);
    it.zeta = 0.06f;
    m.impacts(AZ, it, rng);
    const VibrationResult r = run(m, cfg);
    checkSpeed(r);
    CHECK(r.env.valid);
    CHECK(r.env.defectSnrDb[BD_BPFO] > 12.0f);
    CHECK(r.env.defectHarmonics[BD_BPFO] >= 2);
    // no other defect line stands out (a noise-only search window reads
    // ~6 dB on its own: the maximum of ~10 bins vs their median)
    CHECK(r.env.defectSnrDb[BD_BPFI] < 12.0f);
    CHECK(r.env.defectSnrDb[BD_FTF] < 12.0f);
    CHECK(r.env.defectSnrDb[BD_BPFO] - r.env.defectSnrDb[BD_BPFI] > 15.0f);
    CHECK(r.axis[AZ].nonSyncVel > 0.1f);              // BPFO harmonics are not shaft orders
    if (bc.impulsive) {
      CHECK(r.env.bandKurtosis > 4.0f);
      CHECK(r.axis[AZ].kurtosis > 3.5f);
    }
    CHECK(r.env.peakCount >= 1);
    if (r.env.peakCount) CHECK_NEAR(r.env.peaks[0].freqHz, bpfo, 0.02 * bpfo);
    mmtest::note("fs %.0f: BPFO %.2f Hz, resonance %.0f Hz; speed %.3f Hz conf %.2f", bc.fs, bpfo, bc.resHz,
                 r.speed.hz, r.speed.confidence);
    noteEnv(r, "outer");
    noteAxis(r, AZ, "outer");
    ++i;
  }
}

MM_TEST(vib_bearing_inner_race_bpfi) {
  int i = 0;
  for (const BearingCase& bc : kBearingCases) {
    AnalysisConfig cfg = baseConfig(true);
    cfg.envLoHz = bc.envLo;
    cfg.envHiHz = bc.envHi;
    const float bpfi = cfg.bearingOrders[BD_BPFI] * kF0;
    sig::Machine3 m = machine(bc.fs, bc.n, 808 + i);
    m.order(AZ, 1, 1.0f).order(AZ, 2, 0.25f).order(AZ, 3, 0.12f).order(AY, 1, 0.8f).order(AX, 1, 0.3f);
    mmtest::Rng rng(80 + i);
    sig::ImpactTrain it = sig::impactTrain(bpfi, bc.resHz, 0.4f);
    it.zeta = 0.06f;
    it.amHz = kF0;                                     // defect passes through the load zone once per rev
    it.amDepth = 0.8f;
    m.impacts(AZ, it, rng);
    const VibrationResult r = run(m, cfg);
    checkSpeed(r);
    CHECK(r.env.defectSnrDb[BD_BPFI] > 12.0f);
    CHECK(r.env.defectHarmonics[BD_BPFI] >= 1);
    CHECK(r.env.innerSidebandDb > 6.0f);               // +/-1X sidebands
    CHECK(r.env.syncSnrDb > 6.0f);                     // and the 1X modulation line itself
    CHECK(r.env.defectSnrDb[BD_BPFO] < 12.0f);
    CHECK(r.env.defectSnrDb[BD_BPFI] - r.env.defectSnrDb[BD_BPFO] > 15.0f);
    mmtest::note("fs %.0f: BPFI %.2f Hz", bc.fs, bpfi);
    noteEnv(r, "inner");
    ++i;
  }
}

// ----------------------------------------------------- options and edge cases ---
MM_TEST(vib_manual_speed_axes_subset_and_clipping) {
  sig::Machine3 m = machine(800.0f, 2048, 909);
  m.order(AZ, 1, 2.0f).order(AZ, 2, 0.5f);
  AnalysisConfig cfg = baseConfig(false);
  cfg.speedMode = SPEEDMODE_MANUAL;
  cfg.rpmNominal = kF0 * 60.0f;
  const std::vector<int16_t> q = m.capture(kLsb, kClip);
  VibrationAnalyzer va;
  VibrationResult r;
  CHECK(va.analyze(SENSOR_ADXL, q.data(), 2048, 1u << AXIS_Z, 800.0f, kLsb, kClip, cfg, 5, 0, r));
  CHECK(r.speed.source == SPEED_MANUAL && r.speed.confidence == 1.0f);
  CHECK_NEAR(r.speed.hz, kF0, 1e-4);
  CHECK(r.axesMask == 0x04 && r.primaryAxis == AXIS_Z);
  CHECK_REL(r.axis[AZ].orders[ORD_1X], 2.0, 0.03);
  CHECK(std::isnan(r.axis[AX].velRms) && std::isnan(r.axis[AY].orders[ORD_1X]));
  CHECK(r.axis[AX].peakCount == 0 && r.axis[AY].harmonicCount == 0);
  CHECK(std::isnan(r.tiltPitchDeg) && std::isnan(r.tiltRollDeg));   // needs all 3 axes
  CHECK_REL(r.overallVel, r.axis[AZ].velRms, 1e-6);
  CHECK(!r.clipped);
  CHECK(!(r.env.defectSnrDb[BD_BPFO] == r.env.defectSnrDb[BD_BPFO]));   // no bearing -> NaN

  // primary falls back to a radial axis when Z is not analysed
  CHECK(va.analyze(SENSOR_ADXL, q.data(), 2048, (1u << AXIS_X) | (1u << AXIS_Y), 800.0f, kLsb, kClip, cfg, 6, 0, r));
  CHECK(r.primaryAxis == AXIS_Y);

  // clipping: +/-16 g range exceeded
  sig::Machine3 big(800.0f, 2048, kF0);
  big.gravity(0.0f, 0.0f, 1.0f).order(AZ, 1, 400.0f);   // ~6.3 g RMS at 24.6 Hz -> 8.9 g peak
  big.order(AZ, 3, 600.0f);                             // + 3X -> beyond 16 g
  const std::vector<int16_t> qb = big.capture(kLsb, kClip);
  CHECK(va.analyze(SENSOR_ADXL, qb.data(), 2048, 0x07, 800.0f, kLsb, kClip, cfg, 7, 0, r));
  CHECK(r.clipped);

  // calibration: offset and gain are applied before everything else
  cfg.gain[AZ] = 2.0f;
  cfg.offsetG[AZ] = 0.5f;
  CHECK(va.analyze(SENSOR_ADXL, q.data(), 2048, 0x07, 800.0f, kLsb, kClip, cfg, 8, 0, r));
  CHECK_NEAR(r.axis[AZ].dcG, (0.998 - 0.5) * 2.0, 0.01);
  CHECK_REL(r.axis[AZ].orders[ORD_1X], 4.0, 0.03);

  // rejected input
  CHECK(!va.analyze(SENSOR_ADXL, nullptr, 2048, 0x07, 800.0f, kLsb, kClip, cfg, 9, 0, r) && !r.valid);
  CHECK(!va.analyze(SENSOR_ADXL, q.data(), 32, 0x07, 800.0f, kLsb, kClip, cfg, 9, 0, r));
  CHECK(!va.analyze(SENSOR_ADXL, q.data(), 2048, 0, 800.0f, kLsb, kClip, cfg, 9, 0, r));
}

MM_TEST(vib_imu_source_and_slow_rate) {
  // Onboard IMU: 1024 samples at ~400 Hz, different scale; IMU slots, no env slot.
  sig::Machine3 m(400.0f, 1024, kF0);
  m.gravity(0.0f, 0.0f, 1.0f).order(AZ, 1, 2.5f).order(AY, 1, 2.0f);
  mmtest::Rng rng(1001);
  m.noise(0.002f, rng);
  const float lsb = 1.0f / 8192.0f;                   // +/-4 g
  const std::vector<int16_t> q = m.capture(lsb, 32767);
  VibrationAnalyzer va;
  VibrationResult r;
  g_spectra.invalidate(SLOT_IMU_Z);
  CHECK(va.analyze(SENSOR_IMU, q.data(), 1024, 0x07, 400.0f, lsb, 32767, baseConfig(true), 11, 0, r));
  CHECK(r.source == SENSOR_IMU);
  CHECK_REL(r.speed.hz, kF0, 0.005);
  CHECK_REL(r.axis[AZ].orders[ORD_1X], 2.5, 0.03);
  CHECK(g_spectra.view(SLOT_IMU_Z).valid && g_spectra.view(SLOT_IMU_Z).nbins == 513);
  CHECK_NEAR(r.env.bandHiHz, 180.0, 1e-3);            // envelope band moved below 0.45 fs
  CHECK(r.env.bandLoHz < r.env.bandHiHz);

  // 100 Hz ODR: velocity band 10..45 Hz, HF band moved into range
  sig::Machine3 s(100.0f, 1024, kF0);
  s.gravity(0.0f, 0.0f, 1.0f).order(AZ, 1, 2.5f);
  const std::vector<int16_t> qs = s.capture(lsb, 32767);
  CHECK(va.analyze(SENSOR_IMU, qs.data(), 1024, 0x07, 100.0f, lsb, 32767, baseConfig(false), 12, 0, r));
  CHECK_REL(r.axis[AZ].velRms, 2.5, 0.05);
  CHECK(std::isfinite(r.axis[AZ].hfRms));
  CHECK(std::isnan(r.axis[AZ].orders[ORD_2X]));       // 49.2 Hz > 45 Hz: out of band
}

MM_TEST(vib_analysis_timing) {
  // Host timing (the M4F at 64 MHz is very roughly 50-100x slower than a
  // desktop core for this float code; see README for measured estimates).
  sig::Machine3 m = machine(3200.0f, 4096, 1111);
  m.order(AZ, 1, 2.0f).order(AZ, 2, 0.8f).order(AY, 1, 1.5f).order(AX, 1, 0.5f);
  const std::vector<int16_t> q = m.capture(kLsb, kClip);
  const AnalysisConfig cfg = baseConfig(true);
  VibrationAnalyzer va;
  VibrationResult r;
  const int reps = 20;
  const auto t0 = std::chrono::steady_clock::now();
  for (int i = 0; i < reps; ++i) va.analyze(SENSOR_ADXL, q.data(), 4096, 0x07, 3200.0f, kLsb, kClip, cfg, i, 0, r);
  const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count() / reps;
  CHECK(r.valid);
  mmtest::note("analyze(): 3 axes x 4096 @ 3200 Hz + envelope: %.2f ms per capture on the host", ms);
}
