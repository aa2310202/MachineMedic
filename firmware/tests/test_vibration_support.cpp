// =============================================================================
//  MachineMedic - test_vibration_support.cpp
//  Building blocks of the vibration analysis: bearing defect factors (CWRU
//  and NSK-derived library), ISO 10816 zones, the Settings -> AnalysisConfig
//  snapshot and the SpectrumStore (centi-dB storage, averaging, derived
//  velocity/displacement views).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "src/analysis/AnalysisConfig.h"
#include "src/analysis/Bearings.h"
#include "src/analysis/Iso.h"
#include "src/analysis/SpectrumStore.h"
#include "src/dsp/Dsp.h"
#include <cmath>
#include <cstring>
#include <vector>

using namespace mm;

namespace {

int libIndexOf(const char* name) {
  for (uint8_t i = 0; i < bearingLibraryCount(); ++i)
    if (std::strcmp(bearingLibrary(i).name, name) == 0) return i;
  return -1;
}

void checkOrders(const char* name, double bpfo, double bpfi, double bsf, double ftf, double tol) {
  const int i = libIndexOf(name);
  CHECK_MSG(i >= 0, name);
  if (i < 0) return;
  float o[BD_COUNT];
  bearingOrders(bearingLibrary((uint8_t)i), o);
  CHECK_NEAR(o[BD_BPFO], bpfo, tol);
  CHECK_NEAR(o[BD_BPFI], bpfi, tol);
  CHECK_NEAR(o[BD_BSF], bsf, tol);
  CHECK_NEAR(o[BD_FTF], ftf, tol);
}

Settings blankSettings() {
  Settings s;
  std::memset(&s, 0, sizeof s);
  s.fftWindow = WIN_FLATTOP;
  s.velLoHz = 2.0f;
  s.velHiHz = 900.0f;
  s.hfLoHz = 500.0f;
  s.envALoHz = 600.0f;
  s.envAHiHz = 1400.0f;
  s.envMLoHz = 3000.0f;
  s.envMHiHz = 9000.0f;
  s.audioFftN = 2048;
  s.diagMinConf = 55;
  s.fftAvg = 4;
  s.fftAvgMode = AVG_EXPONENTIAL;
  s.xmicGain = 2;
  s.pdmGain = 30;
  s.activeProfile = 1;
  MachineProfile& p = s.profiles[1];
  p.type = MT_PUMP;
  p.isoClass = ISO3_G2_FLEX;
  p.speedMode = SPEEDMODE_MANUAL;
  p.rpm = 2970.0f;
  p.rpmTolPct = 10.0f;
  p.lineHz = 60;
  p.motorPoles = 2;
  p.gearTeeth = 0;
  p.blades = 6;
  p.axialOpt = 0;
  p.bearing.libIndex = 0;
  for (int i = 0; i < 3; ++i) {
    s.cal.adxlOffset[i] = 0.01f * (i + 1);
    s.cal.adxlGain[i] = 1.0f + 0.01f * (i + 1);
    s.cal.imuOffset[i] = -0.02f * (i + 1);
    s.cal.imuGain[i] = 0.99f;
  }
  s.cal.xmicDb = 118.5f;
  s.cal.pdmDb = 120.0f;
  s.cal.pdmCalGain = 20;
  return s;
}

} // namespace

// ----------------------------------------------------------------- bearings ---
MM_TEST(bearing_cwru_6205_and_6203_factors) {
  // CWRU Bearing Data Center: 6205-2RS JEM SKF and 6203-2RS JEM SKF.
  // BSF is the spin frequency; CWRU's "rolling element" factor is 2 x BSF.
  checkOrders("6205-2RS SKF", 3.5848, 5.4152, 4.7135 / 2.0, 0.39828, 6e-4);
  checkOrders("6203-2RS SKF", 3.0530, 4.9469, 3.9874 / 2.0, 0.3817, 6e-4);
  float o[BD_COUNT];
  bearingOrders(bearingLibrary((uint8_t)libIndexOf("6205-2RS SKF")), o);
  CHECK_NEAR(2.0f * o[BD_BSF], 4.7135, 1e-3);
  // NOT the erroneous SKF CM5003 ball formula (n/2 x ...) which gives ~4.31
  CHECK(std::fabs(o[BD_BSF] - 4.314) > 1.0);
  mmtest::note("6205: BPFO %.4f BPFI %.4f BSF %.4f (2x %.4f) FTF %.4f", o[0], o[1], o[2], 2 * o[2], o[3]);
}

MM_TEST(bearing_nsk_derived_library) {
  // FTF / BPFO / BPFI / BSF with pitch = (bore + OD) / 2 (research digest)
  checkOrders("6000 NSK", 2.574, 4.426, 1.758, 0.368, 1.5e-3);
  checkOrders("6202 NSK", 3.048, 4.952, 1.981, 0.381, 1.5e-3);
  checkOrders("6204 NSK", 3.052, 4.948, 1.992, 0.382, 1.5e-3);
  checkOrders("6208 NSK", 3.607, 5.393, 2.421, 0.401, 1.5e-3);
  checkOrders("6300 NSK", 2.047, 3.953, 1.416, 0.341, 1.5e-3);
  checkOrders("6306 NSK", 3.066, 4.934, 2.025, 0.383, 1.5e-3);

  CHECK(bearingOptionCount() == bearingLibraryCount() + 2);
  CHECK(std::strcmp(bearingOptionLabel(0), "None") == 0);
  CHECK(std::strcmp(bearingOptionLabel(1), "Custom") == 0);
  CHECK(std::strcmp(bearingOptionLabel(bearingOptionCount()), "?") == 0);
  bool labelsOk = true, sourcesOk = true, geomOk = true;
  for (uint8_t i = 0; i < bearingLibraryCount(); ++i) {
    const BearingGeometry& g = bearingLibrary(i);
    labelsOk &= std::strlen(g.name) <= 13 && std::strcmp(bearingOptionLabel(2 + i), g.name) == 0;
    sourcesOk &= g.source && std::strlen(g.source) > 10;
    float o[BD_COUNT];
    bearingOrders(g, o);
    geomOk &= o[BD_BPFO] > 1.5f && o[BD_BPFI] > o[BD_BPFO] && o[BD_FTF] > 0.3f && o[BD_FTF] < 0.5f;
  }
  CHECK(labelsOk);
  CHECK(sourcesOk);
  CHECK(geomOk);
}

MM_TEST(bearing_resolve_profile_selection) {
  float o[BD_COUNT];
  BearingConfig c = {0, 9, 7.94f, 39.04f, 0.0f};
  CHECK(!resolveBearing(c, o));
  CHECK(std::isnan(o[BD_BPFO]));
  c.libIndex = 1;                                       // custom = the 6205 geometry
  CHECK(resolveBearing(c, o));
  CHECK_NEAR(o[BD_BPFO], 3.5848, 1e-3);
  c.contactDeg = 15.0f;                                 // angular contact lowers d/D cos a
  CHECK(resolveBearing(c, o));
  CHECK_NEAR(o[BD_BPFO], 4.5 * (1.0 - 7.94 / 39.04 * std::cos(15.0 * 3.14159265 / 180.0)), 1e-4);
  c.contactDeg = 0.0f;
  c.pitchDiaMm = 5.0f;                                  // pitch < ball: impossible
  CHECK(!resolveBearing(c, o));
  c.pitchDiaMm = 39.04f;
  c.balls = 1;
  CHECK(!resolveBearing(c, o));
  c.libIndex = (uint8_t)(2 + libIndexOf("6203-2RS SKF"));
  CHECK(resolveBearing(c, o));
  CHECK_NEAR(o[BD_BPFI], 4.9469, 1e-3);
  c.libIndex = (uint8_t)(2 + bearingLibraryCount());    // beyond the library
  CHECK(!resolveBearing(c, o));
}

// ---------------------------------------------------------------------- ISO ---
MM_TEST(iso_zones_and_limits) {
  struct L { uint8_t c; float ab, bc, cd; };
  const L t[] = {{ISO_CLASS_I, 0.71f, 1.8f, 4.5f}, {ISO_CLASS_II, 1.12f, 2.8f, 7.1f},
                 {ISO_CLASS_III, 1.8f, 4.5f, 11.2f}, {ISO_CLASS_IV, 2.8f, 7.1f, 18.0f},
                 {ISO3_G2_RIGID, 1.4f, 2.8f, 4.5f}, {ISO3_G2_FLEX, 2.3f, 4.5f, 7.1f},
                 {ISO3_G1_RIGID, 2.3f, 4.5f, 7.1f}, {ISO3_G1_FLEX, 3.5f, 7.1f, 11.0f}};
  for (const L& l : t) {
    float ab, bc, cd;
    isoLimits(l.c, ab, bc, cd);
    CHECK(ab == l.ab && bc == l.bc && cd == l.cd);
    CHECK(isoZone(0.5f * l.ab, l.c) == ZONE_A);
    CHECK(isoZone(l.ab, l.c) == ZONE_A);                // boundary belongs to the lower zone
    CHECK(isoZone(1.01f * l.ab, l.c) == ZONE_B);
    CHECK(isoZone(1.01f * l.bc, l.c) == ZONE_C);
    CHECK(isoZone(1.01f * l.cd, l.c) == ZONE_D);
    CHECK_NEAR(isoGaugePosition(l.cd, l.c), 1.0 / 1.5, 1e-6);
    CHECK(isoGaugePosition(10.0f * l.cd, l.c) == 1.0f);
    CHECK(std::strlen(isoClassName(l.c)) > 0);
  }
  CHECK(isoZone(NAN, ISO_CLASS_I) == ZONE_NA);
  CHECK(isoZone(1.0f, ISO_CLASS_COUNT) == ZONE_NA);
  CHECK(isoGaugePosition(0.0f, ISO_CLASS_I) == 0.0f);
  CHECK(isoGaugePosition(NAN, ISO_CLASS_I) == 0.0f);
  CHECK(std::strcmp(isoZoneName(ZONE_C), "C") == 0 && std::strcmp(isoZoneName(ZONE_NA), "-") == 0);
  CHECK(std::strcmp(isoZoneMeaning(ZONE_A), "Good") == 0);
  CHECK(std::strcmp(isoZoneMeaning(ZONE_D), "Unacceptable") == 0);
  CHECK(std::strcmp(isoClassName(ISO_CLASS_I), "ISO I <15kW") == 0);
}

// ----------------------------------------------------------- AnalysisConfig ---
MM_TEST(analysis_config_defaults) {
  const AnalysisConfig c = defaultAnalysisConfig();
  CHECK(c.window == WIN_HANN);
  CHECK(c.velLoHz == 10.0f && c.velHiHz == 1000.0f);
  CHECK(c.lineHz == 50.0f);
  CHECK(c.primaryAxis == AXIS_Z && c.axialAxis == AXIS_X);
  CHECK(!c.bearingValid && std::isnan(c.bearingOrders[BD_BPFO]));
  CHECK(c.gain[0] == 1.0f && c.offsetG[2] == 0.0f);
  CHECK(c.avgCount == 1);
}

MM_TEST(analysis_config_from_settings) {
  Settings s = blankSettings();
  AnalysisConfig c = makeAnalysisConfig(s, SENSOR_ADXL);
  CHECK(c.window == WIN_FLATTOP);
  CHECK(c.velLoHz == 2.0f && c.velHiHz == 900.0f && c.hfLoHz == 500.0f);
  CHECK(c.envLoHz == 600.0f && c.envHiHz == 1400.0f);
  CHECK(c.micEnvLoHz == 3000.0f && c.micEnvHiHz == 9000.0f && c.audioFftN == 2048);
  CHECK(c.lineHz == 60.0f);
  CHECK(c.speedMode == SPEEDMODE_MANUAL && c.rpmNominal == 2970.0f && c.rpmTolPct == 10.0f);
  CHECK(c.motorPoles == 2 && c.blades == 6 && c.gearTeeth == 0);
  CHECK(c.isoClass == ISO3_G2_FLEX && c.machineType == MT_PUMP);
  CHECK(c.minConfidence == 55 && c.avgCount == 4 && c.avgMode == AVG_EXPONENTIAL);
  CHECK(!c.bearingValid);
  // axes: m.axial 0=X 1=Y 2=Z 3=Unknown; primary Z unless Z is axial
  CHECK(c.axialAxis == AXIS_X && c.primaryAxis == AXIS_Z);
  s.profiles[1].axialOpt = 1;
  c = makeAnalysisConfig(s, SENSOR_ADXL);
  CHECK(c.axialAxis == AXIS_Y && c.primaryAxis == AXIS_Z);
  s.profiles[1].axialOpt = 2;
  c = makeAnalysisConfig(s, SENSOR_ADXL);
  CHECK(c.axialAxis == AXIS_Z && c.primaryAxis == AXIS_X);
  s.profiles[1].axialOpt = 3;
  c = makeAnalysisConfig(s, SENSOR_ADXL);
  CHECK(c.axialAxis == AXIS_NONE && c.primaryAxis == AXIS_Z);
  // calibration per sensor
  CHECK_NEAR(c.offsetG[1], 0.02, 1e-6);
  CHECK_NEAR(c.gain[2], 1.03, 1e-6);
  c = makeAnalysisConfig(s, SENSOR_IMU);
  CHECK_NEAR(c.offsetG[2], -0.06, 1e-6);
  CHECK_NEAR(c.gain[0], 0.99, 1e-6);
  c = makeAnalysisConfig(s, SENSOR_PDM);
  CHECK(c.gain[0] == 1.0f && c.offsetG[0] == 0.0f);
  CHECK_NEAR(c.micDbOffset, 120.0 - 0.5 * (30 - 20), 1e-4);
  // external mic: calibrated at gain x4, +6.02 dB per halving of the gain
  const float expect[3] = {118.5f + 12.0412f, 118.5f + 6.0206f, 118.5f};
  for (uint8_t g = 0; g < 3; ++g) {
    s.xmicGain = g;
    c = makeAnalysisConfig(s, SENSOR_XMIC);
    CHECK_NEAR(c.micDbOffset, expect[g], 1e-3);
  }
  // bearing selection and the active profile index
  s.profiles[1].bearing.libIndex = (uint8_t)(2 + libIndexOf("6205-2RS SKF"));
  c = makeAnalysisConfig(s, SENSOR_ADXL);
  CHECK(c.bearingValid);
  CHECK_NEAR(c.bearingOrders[BD_BPFI], 5.4152, 1e-3);
  s.activeProfile = 0;                                  // zeroed profile -> sane fallbacks
  c = makeAnalysisConfig(s, SENSOR_ADXL);
  CHECK(c.lineHz == 50.0f && c.rpmNominal == 0.0f && c.rpmTolPct == 20.0f && !c.bearingValid);
  // garbage in -> defaults out
  s.fftWindow = 99;
  s.velLoHz = NAN;
  s.cal.adxlGain[0] = 0.0f;
  c = makeAnalysisConfig(s, SENSOR_ADXL);
  CHECK(c.window == WIN_HANN && c.velLoHz == 10.0f && c.gain[0] == 1.0f);
}

// ------------------------------------------------------------ SpectrumStore ---
MM_TEST(spectrum_store_slots_and_round_trip) {
  CHECK(SpectrumStore::slotFor(SENSOR_ADXL, AXIS_Y, SPEC_ACC) == SLOT_ADXL_Y);
  CHECK(SpectrumStore::slotFor(SENSOR_ADXL, AXIS_Z, SPEC_VEL) == SLOT_ADXL_Z);
  CHECK(SpectrumStore::slotFor(SENSOR_ADXL, AXIS_NONE, SPEC_ENV) == SLOT_ADXL_ENV);
  CHECK(SpectrumStore::slotFor(SENSOR_IMU, AXIS_X, SPEC_DISP) == SLOT_IMU_X);
  CHECK(SpectrumStore::slotFor(SENSOR_IMU, AXIS_NONE, SPEC_ENV) == SLOT_INVALID);
  CHECK(SpectrumStore::slotFor(SENSOR_PDM, AXIS_NONE, SPEC_AUDIO) == SLOT_PDM);
  CHECK(SpectrumStore::slotFor(SENSOR_XMIC, AXIS_NONE, SPEC_ENV) == SLOT_XMIC_ENV);
  CHECK(SpectrumStore::slotFor(SENSOR_ENV, AXIS_NONE, SPEC_ACC) == SLOT_INVALID);
  CHECK(SpectrumStore::slotFor(SENSOR_ADXL, AXIS_NONE, SPEC_ACC) == SLOT_INVALID);
  for (uint8_t s = 0; s < SLOT_COUNT; ++s) {
    const uint8_t src = SpectrumStore::sourceOf(s), ax = SpectrumStore::axisOf(s), k = SpectrumStore::kindOf(s);
    CHECK(SpectrumStore::slotFor(src, ax, k) == s);
  }
  CHECK(g_spectra.capacity(SLOT_ADXL_X) == MM_ACC_MAX_BINS);
  CHECK(g_spectra.capacity(SLOT_ADXL_ENV) == MM_ENV_MAX_BINS);
  CHECK(g_spectra.capacity(SLOT_IMU_Z) == MM_IMU_MAX_BINS);
  CHECK(g_spectra.capacity(SLOT_XMIC) == MM_AUDIO_MAX_BINS);
  CHECK(g_spectra.capacity(SLOT_COUNT) == 0);

  std::vector<float> a(MM_IMU_MAX_BINS + 100);
  for (size_t k = 0; k < a.size(); ++k) a[k] = 0.001f * (float)(k + 1);
  a[3] = 0.0f;
  g_spectra.store(SLOT_IMU_Y, a.data(), (uint16_t)a.size(), 0.5f, 77, 24.6f, AVG_LINEAR, 1);
  const SpectrumView v = g_spectra.view(SLOT_IMU_Y);
  CHECK(v.valid && v.nbins == MM_IMU_MAX_BINS);         // truncated to capacity
  CHECK(v.source == SENSOR_IMU && v.axis == AXIS_Y && v.kind == SPEC_ACC);
  CHECK(v.captureId == 77 && v.speedHz == 24.6f && v.averages == 1 && v.df == 0.5f);
  double worst = 0;
  for (uint16_t k = 0; k < v.nbins; ++k) {
    if (k == 3) continue;
    worst = std::fmax(worst, std::fabs(SpectrumStore::valueAt(v, k, SPEC_ACC) / a[k] - 1.0));
  }
  CHECK(worst < 6e-4);                                  // 0.01 dB code step
  CHECK(v.cdb[3] == INT16_MIN && SpectrumStore::valueAt(v, 3, SPEC_ACC) == 0.0f);
  CHECK(SpectrumStore::valueAt(v, v.nbins, SPEC_ACC) == 0.0f);
  // derived views: v = a*G/(2 pi f), d = v*1000/(2 pi f); DC -> 0
  const double f = 100 * 0.5, w = 2 * 3.14159265358979 * f;
  CHECK_REL(SpectrumStore::valueAt(v, 100, SPEC_VEL), a[100] * 9806.65 / w, 1e-3);
  CHECK_REL(SpectrumStore::valueAt(v, 100, SPEC_DISP), a[100] * 9806.65 / w * 1000.0 / w, 1e-3);
  CHECK(SpectrumStore::valueAt(v, 0, SPEC_VEL) == 0.0f);
  g_spectra.invalidate(SLOT_IMU_Y);
  CHECK(!g_spectra.view(SLOT_IMU_Y).valid && g_spectra.view(SLOT_IMU_Y).nbins == 0);
  CHECK(!g_spectra.view(SLOT_COUNT).valid);
}

MM_TEST(spectrum_store_averaging_modes) {
  const uint16_t nb = 64;
  std::vector<float> a1(nb, 1.0f), a2(nb, 3.0f), a3(nb, 2.0f);
  const uint8_t s = SLOT_ADXL_X;
  auto val = [&](uint16_t k) { return SpectrumStore::valueAt(g_spectra.view(s), k, SPEC_ACC); };

  // linear: power mean over a block of 2, then a fresh block
  g_spectra.invalidate(s);
  g_spectra.store(s, a1.data(), nb, 1.0f, 1, NAN, AVG_LINEAR, 2);
  g_spectra.store(s, a2.data(), nb, 1.0f, 2, NAN, AVG_LINEAR, 2);
  CHECK_REL(val(10), std::sqrt((1.0 + 9.0) / 2.0), 1e-3);
  CHECK(g_spectra.view(s).averages == 2);
  g_spectra.store(s, a3.data(), nb, 1.0f, 3, NAN, AVG_LINEAR, 2);
  CHECK_REL(val(10), 2.0, 1e-3);
  CHECK(g_spectra.view(s).averages == 1);

  // peak hold
  g_spectra.resetAverages();
  g_spectra.store(s, a2.data(), nb, 1.0f, 4, NAN, AVG_PEAKHOLD, 3);
  g_spectra.store(s, a1.data(), nb, 1.0f, 5, NAN, AVG_PEAKHOLD, 3);
  g_spectra.store(s, a3.data(), nb, 1.0f, 6, NAN, AVG_PEAKHOLD, 3);
  CHECK_REL(val(5), 3.0, 1e-3);
  CHECK(g_spectra.view(s).averages == 3 && g_spectra.view(s).captureId == 6);

  // exponential: exact mean while warming up, then weight 1/N forever
  g_spectra.resetAverages();
  g_spectra.store(s, a1.data(), nb, 1.0f, 7, NAN, AVG_EXPONENTIAL, 2);
  g_spectra.store(s, a2.data(), nb, 1.0f, 8, NAN, AVG_EXPONENTIAL, 2);
  CHECK_REL(val(1), std::sqrt(5.0), 1e-3);
  g_spectra.store(s, a3.data(), nb, 1.0f, 9, NAN, AVG_EXPONENTIAL, 2);
  CHECK_REL(val(1), std::sqrt(0.5 * 5.0 + 0.5 * 4.0), 1e-3);
  CHECK(g_spectra.view(s).averages == 2);

  // different bin spacing or count: start over
  g_spectra.store(s, a1.data(), nb, 2.0f, 10, NAN, AVG_EXPONENTIAL, 2);
  CHECK_REL(val(1), 1.0, 1e-3);
  g_spectra.store(s, a2.data(), nb / 2, 2.0f, 11, NAN, AVG_EXPONENTIAL, 2);
  CHECK_REL(val(1), 3.0, 1e-3);
  CHECK(g_spectra.view(s).nbins == nb / 2);
  // avgCount 1 = no averaging
  g_spectra.store(s, a1.data(), nb, 1.0f, 12, NAN, AVG_LINEAR, 1);
  g_spectra.store(s, a2.data(), nb, 1.0f, 13, NAN, AVG_LINEAR, 1);
  CHECK_REL(val(1), 3.0, 1e-3);
  g_spectra.invalidate(s);
}
