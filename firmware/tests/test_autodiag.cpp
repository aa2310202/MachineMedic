// =============================================================================
//  MachineMedic - test_autodiag.cpp
//  What the host harness reaches of Automatic Diagnostic (App.cpp itself
//  needs the hardware; its gating - no diagnosis, anomaly or alarm while it
//  is off - is covered by reading, the golden frames and the UI snapshots):
//    * the "Auto" setup (applyAutoDiagSetup): nothing about the machine is
//      assumed - tachless speed over the whole velocity band, no bearing /
//      gear / blade / pole data, so those rules report "not assessable";
//      the profile's ISO class, line frequency, axes and bands stay;
//    * the "Machine details" setup (the profile as entered) diagnoses the
//      same capture with those rules assessed;
//    * the measurement features (overall, ISO zone, orders, six bands,
//      peaks) do not depend on a diagnosis: manual analysis has them all.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include <cmath>
#include <cstring>
#include "src/analysis/VibrationAnalyzer.h"
#include "src/analysis/Diagnosis.h"
#include "src/analysis/AnalysisConfig.h"
#include "src/analysis/Iso.h"

using namespace mm;

namespace {

const float kLsb = 0.0039f;
const int16_t kClip = 4095;

// A fully described machine profile: 4-pole motor, 6205 bearing, a 13-tooth
// gear and a 5-blade fan, speed hint 1480 rpm +/-20 %.
AnalysisConfig profileConfig() {
  AnalysisConfig c = defaultAnalysisConfig();
  c.speedMode = SPEEDMODE_AUTO;
  c.rpmNominal = 1480.0f;
  c.rpmTolPct = 20.0f;
  c.machineType = MT_FAN;
  c.isoClass = ISO_CLASS_II;
  c.lineHz = 60.0f;
  c.gearTeeth = 13;
  c.blades = 5;
  c.motorPoles = 4;
  c.bearingValid = true;
  c.bearingOrders[BD_BPFO] = 3.5848f;
  c.bearingOrders[BD_BPFI] = 5.4152f;
  c.bearingOrders[BD_BSF] = 2.3567f;
  c.bearingOrders[BD_FTF] = 0.39828f;
  c.bandEdges[0] = 0.3f;
  return c;
}

VibrationResult analyse(const sig::Machine3& m, const AnalysisConfig& c) {
  const std::vector<int16_t> q = m.capture(kLsb, kClip);
  VibrationResult r;
  VibrationAnalyzer va;
  CHECK(va.analyze(SENSOR_ADXL, q.data(), (uint16_t)m.n, 0x07, m.fs, kLsb, kClip, c, 1, 1000, r) && r.valid);
  return r;
}

DiagnosisResult diagnose(const VibrationResult& v, const AnalysisConfig& c) {
  DiagnosisInputs in;
  std::memset(&in, 0, sizeof in);
  in.adxl = &v;
  DiagnosisResult d;
  Diagnoser().diagnose(in, c, 1, 1000, d);
  return d;
}

bool na(const DiagnosisResult& d, uint8_t f) { return (d.notAssessable & (1u << f)) != 0; }

} // namespace

MM_TEST(autodiag_auto_setup_assumes_nothing) {
  AnalysisConfig c = profileConfig();
  applyAutoDiagSetup(c);
  CHECK(c.speedMode == SPEEDMODE_AUTO && c.rpmNominal == 0.0f);    // tachless, no hint
  CHECK(c.machineType == MT_GENERIC);
  CHECK(!c.bearingValid && std::isnan(c.bearingOrders[BD_BPFO]));
  CHECK(c.gearTeeth == 0 && c.blades == 0 && c.motorPoles == 0);
  // kept from the profile / settings
  CHECK(c.isoClass == ISO_CLASS_II && c.lineHz == 60.0f);
  CHECK(c.axialAxis == AXIS_X && c.primaryAxis == AXIS_Z);
  CHECK_NEAR(c.bandEdges[0], 0.3, 1e-6);
  // a manual RPM in the profile is ignored too
  AnalysisConfig m = profileConfig();
  m.speedMode = SPEEDMODE_MANUAL;
  m.rpmNominal = 2950.0f;
  applyAutoDiagSetup(m);
  CHECK(m.speedMode == SPEEDMODE_AUTO && m.rpmNominal == 0.0f);
}

MM_TEST(autodiag_setups_on_one_capture) {
  // 2950 rpm (49.2 Hz) while the profile still says 1480 rpm +/-20 %: inside
  // that window the profile setup takes 0.5X for the shaft (24.6 Hz "explains"
  // 1X and 2X as its 2nd and 4th harmonics) and reads unbalance as 2X; the
  // Auto setup searches the whole band and finds the true 1X.
  const float f1 = 2950.0f / 60.0f;
  sig::Machine3 m(800.0f, 2048, f1);
  m.gravity(0.02f, -0.03f, 0.998f);
  mmtest::Rng rng(511);
  m.noise(0.003f, rng);
  m.order(AXIS_Z, 1.0f, 4.2f).order(AXIS_Z, 2.0f, 0.6f, 0.4f).order(AXIS_Y, 1.0f, 3.1f, 1.0f).order(AXIS_X, 1.0f, 0.8f);

  const AnalysisConfig cp = profileConfig();
  AnalysisConfig ca = profileConfig();
  applyAutoDiagSetup(ca);
  const VibrationResult vp = analyse(m, cp);
  const VibrationResult va = analyse(m, ca);
  mmtest::note("speed: profile %.3f Hz conf %.2f, auto %.3f Hz conf %.2f", vp.speed.hz, vp.speed.confidence,
               va.speed.hz, va.speed.confidence);
  CHECK_REL(va.speed.hz, f1, 0.005);
  CHECK(va.speed.source == SPEED_AUTO);
  CHECK(va.speed.confidence > 0.3f);

  const DiagnosisResult dp = diagnose(vp, cp);
  const DiagnosisResult da = diagnose(va, ca);
  mmtest::note("not assessable: profile 0x%05X, auto 0x%05X; top: profile %s, auto %s", (unsigned)dp.notAssessable,
               (unsigned)da.notAssessable, dp.count ? faultKey(dp.findings[0].fault) : "-",
               da.count ? faultKey(da.findings[0].fault) : "-");
  CHECK(dp.valid && da.valid);
  // Auto: the rules that need machine data are not assessable ...
  for (uint8_t f : { (uint8_t)FAULT_BEARING_OUTER, (uint8_t)FAULT_BEARING_INNER, (uint8_t)FAULT_BEARING_BALL,
                     (uint8_t)FAULT_BEARING_CAGE, (uint8_t)FAULT_GEAR_MESH, (uint8_t)FAULT_BLADE_PASS,
                     (uint8_t)FAULT_ROTOR_BAR })
    CHECK_MSG(na(da, f), faultKey(f));
  // ... while Machine details assesses the bearing and blade-pass rules
  CHECK(!na(dp, FAULT_BEARING_OUTER) && !na(dp, FAULT_BEARING_INNER) && !na(dp, FAULT_BLADE_PASS));
  // the strong radial 1X: unbalance for the Auto setup
  CHECK(da.count && da.findings[0].fault == FAULT_UNBALANCE);
}

MM_TEST(autodiag_manual_analysis_needs_no_diagnosis) {
  // Every measurement value of manual analysis comes from the analyzer
  // alone: overall + ISO zone, orders, six bands, peaks - no Diagnoser.
  const float f1 = 24.6f;
  sig::Machine3 m(800.0f, 2048, f1);
  m.gravity(0.0f, 0.0f, 1.0f);
  mmtest::Rng rng(512);
  m.noise(0.003f, rng);
  m.order(AXIS_Z, 1.0f, 2.5f).order(AXIS_Z, 3.0f, 0.7f, 0.3f);
  AnalysisConfig c = defaultAnalysisConfig();
  c.speedMode = SPEEDMODE_MANUAL;
  c.rpmNominal = f1 * 60.0f;
  const VibrationResult r = analyse(m, c);
  CHECK(std::isfinite(r.overallVel) && r.isoZone <= ZONE_D);
  CHECK_REL(r.axis[AXIS_Z].orders[ORD_1X], 2.5, 0.03);
  CHECK_REL(r.axis[AXIS_Z].bands[1].rms, 2.5, 0.03);
  CHECK_REL(r.axis[AXIS_Z].bands[3].peakAmp, 0.7, 0.05);           // 3X in band 4 (2.2X-3.8X)
  CHECK(r.axis[AXIS_Z].peakCount >= 2);
  CHECK_NEAR(r.axis[AXIS_Z].peaks[0].freqHz, f1, 0.15);
}
