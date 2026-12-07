// =============================================================================
//  MachineMedic - test_diagnosis.cpp
//  Rule tests of the diagnosis engine on HAND-BUILT feature structs (no DSP in
//  the loop, so every test pins down exactly one rule):
//    * one test per fault: the expected finding is reported (usually on top)
//    * a healthy machine raises nothing above WATCH
//    * missing sensors / configuration -> notAssessable bits
//    * microphone + accelerometer agreement raises the confidence (fusion)
//    * data quality (clipping) -> FAULT_SENSOR and halved confidences
//    * tables (protocol keys), sorting, evidence length, custom thresholds
//  Machine: 1480 RPM (24.67 Hz) motor, ISO class I (A/B 0.71, B/C 1.8,
//  C/D 4.5 mm/s), ADXL Z radial (primary), X axial, Y radial.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include <cstring>
#include <string>
#include "src/analysis/Diagnosis.h"
#include "src/analysis/Baseline.h"

using namespace mm;

namespace {

const float kShaft = 24.67f;

void fillAxis(AxisFeatures& a, float velRms, float o1x) {
  std::memset(&a, 0, sizeof a);
  a.dcG = 0.0f;
  a.accRms = 0.04f;
  a.accPeak = 0.14f;
  a.accP2P = 0.28f;
  a.crest = 3.5f;
  a.kurtosis = 3.0f;
  a.skewness = 0.05f;
  a.velRms = velRms;
  a.accBandRms = 0.03f;
  a.hfRms = 0.01f;
  a.dispP2P = 5.0f;
  a.noiseFloorVel = 0.004f;
  for (int k = 0; k < ORDER_COUNT; ++k) a.orders[k] = 0.01f;
  a.orders[ORD_0_5X] = a.orders[ORD_1_5X] = a.orders[ORD_2_5X] = 0.005f;
  a.orders[ORD_1X] = o1x;
  a.orders[ORD_2X] = 0.15f * o1x;
  a.orders[ORD_3X] = 0.08f * o1x;
  a.subSyncVel = 0.01f;
  a.line2xVel = 0.01f;
  a.nonSyncVel = 0.03f;
  a.harmonicCount = 1;
  a.peakCount = 2;
  a.peaks[0] = { kShaft, o1x, 30.0f };
  a.peaks[1] = { 2.0f * kShaft, 0.15f * o1x, 15.0f };
}

void addPeak(AxisFeatures& a, float f, float amp, float prom) {
  if (a.peakCount < MM_MAX_PEAKS) a.peaks[a.peakCount++] = { f, amp, prom };
}

// Healthy small motor in zone A: 0.5 mm/s overall, dominant (residual) 1X.
VibrationResult healthyVib() {
  VibrationResult v;
  std::memset(&v, 0, sizeof v);
  v.valid = true;
  v.source = SENSOR_ADXL;
  v.captureId = 1;
  v.fs = 800.0f;
  v.n = 2048;
  v.df = 800.0f / 2048.0f;
  v.fmaxHz = 312.5f;
  v.axesMask = 7;
  v.primaryAxis = AXIS_Z;
  v.axialAxis = AXIS_X;
  fillAxis(v.axis[AXIS_X], 0.30f, 0.12f);      // axial
  fillAxis(v.axis[AXIS_Y], 0.42f, 0.28f);      // radial 2
  fillAxis(v.axis[AXIS_Z], 0.50f, 0.35f);      // radial (primary)
  v.axis[AXIS_Z].dcG = 1.0f;
  v.env.valid = true;
  v.env.bandLoHz = 150.0f;
  v.env.bandHiHz = 380.0f;
  v.env.fs = 800.0f;
  v.env.df = 0.39f;
  v.env.rms = 0.003f;
  v.env.bandKurtosis = 3.1f;
  for (int d = 0; d < BD_COUNT; ++d) { v.env.defectSnrDb[d] = 2.0f; v.env.defectHarmonics[d] = 0; }
  v.env.innerSidebandDb = 1.0f;
  v.env.syncSnrDb = 3.0f;
  v.speed = { kShaft, 0.9f, SPEED_AUTO };
  v.overallVel = 0.50f;
  v.isoZone = 0;
  return v;
}

AcousticResult healthyMic(uint8_t src) {
  AcousticResult m;
  std::memset(&m, 0, sizeof m);
  m.valid = true;
  m.source = src;
  m.fs = (src == SENSOR_XMIC) ? 32000.0f : 16000.0f;
  m.fftN = 4096;
  m.df = m.fs / 4096.0f;
  m.n = 16384;
  m.segments = 7;
  m.levelDbFs = -40.0f;
  m.levelDbSpl = 78.5f;
  m.levelDbA = 75.0f;
  m.peakDbSpl = 90.0f;
  m.crest = 4.2f;
  m.kurtosis = 3.1f;
  const float oct[OCTAVE_COUNT] = { 60, 65, 70, 72, 70, 66, 60, 52, NAN };
  for (int i = 0; i < OCTAVE_COUNT; ++i) m.octaveDb[i] = oct[i];
  m.centroidHz = 900.0f;
  m.flatness = 0.15f;
  m.rolloffHz = 3000.0f;
  m.hfRatioDb = -14.0f;
  m.humDb = 4.0f;
  m.tonalityDb = 15.0f;
  m.peakCount = 2;
  m.peaks[0] = { 148.0f, 70.0f, 15.0f };
  m.peaks[1] = { 296.0f, 62.0f, 10.0f };
  m.env.valid = true;
  m.env.bandLoHz = 2000.0f;
  m.env.bandHiHz = 8000.0f;
  m.env.fs = 2000.0f;
  m.env.df = 1.95f;
  m.env.rms = 0.002f;
  m.env.bandKurtosis = 3.2f;
  for (int d = 0; d < BD_COUNT; ++d) { m.env.defectSnrDb[d] = 2.0f; m.env.defectHarmonics[d] = 0; }
  m.env.innerSidebandDb = 1.0f;
  m.env.syncSnrDb = 2.0f;
  m.cavitationIndex = 0.05f;
  m.squealIndex = 0.0f;
  m.plugged = (src == SENSOR_XMIC);
  return m;
}

AnalysisConfig baseCfg() {
  AnalysisConfig c = defaultAnalysisConfig();
  c.lineHz = 50.0f;
  c.primaryAxis = AXIS_Z;
  c.axialAxis = AXIS_X;
  c.isoClass = ISO_CLASS_I;
  c.machineType = MT_MOTOR;
  c.minConfidence = 40;
  c.velLoHz = 10.0f;
  c.velHiHz = 1000.0f;
  c.bearingValid = false;
  c.gearTeeth = 0;
  c.blades = 0;
  c.motorPoles = 0;
  c.speedMode = SPEEDMODE_AUTO;
  return c;
}

void setBearing6205(AnalysisConfig& c) {      // CWRU / SKF 6205-2RS defect orders
  c.bearingValid = true;
  c.bearingOrders[BD_BPFO] = 3.5848f;
  c.bearingOrders[BD_BPFI] = 5.4152f;
  c.bearingOrders[BD_BSF] = 2.3567f;
  c.bearingOrders[BD_FTF] = 0.39828f;
}

struct Run {
  const VibrationResult* adxl = nullptr;
  const VibrationResult* imu = nullptr;
  const AcousticResult* xmic = nullptr;
  const AcousticResult* pdm = nullptr;
  const BaselineModel* baseline = nullptr;
  const BumpResult* bump = nullptr;
  const EnvReading* env = nullptr;
  const MachineProfile* profile = nullptr;
};

// Structural checks every diagnosis must pass.
void checkStructure(const DiagnosisResult& d) {
  CHECK(d.count <= MM_MAX_FINDINGS);
  CHECK(d.health <= 100);
  CHECK(d.level <= SEV_ALARM);
  for (uint8_t i = 0; i < d.count; ++i) {
    const FaultFinding& f = d.findings[i];
    const size_t len = std::strlen(f.evidence);
    CHECK_MSG(len > 0 && len <= 71, f.evidence);
    CHECK(f.fault > FAULT_NONE && f.fault < FAULT_COUNT);
    CHECK(f.confidence <= 100);
    CHECK(f.severity <= SEV_ALARM);
    CHECK(f.sensors != 0);
    CHECK((d.notAssessable & (1u << f.fault)) == 0);
    if (i) {
      const FaultFinding& p = d.findings[i - 1];
      CHECK(p.severity > f.severity || (p.severity == f.severity && p.confidence >= f.confidence));
    }
  }
}

DiagnosisResult diagnose(const Run& r, const AnalysisConfig& cfg) {
  DiagnosisInputs in;
  in.adxl = r.adxl;
  in.imu = r.imu;
  in.xmic = r.xmic;
  in.pdm = r.pdm;
  in.baseline = r.baseline;
  in.bump = r.bump;
  in.env = r.env;
  in.profile = r.profile;
  DiagnosisResult d;
  Diagnoser().diagnose(in, cfg, 42, 1234, d);
  checkStructure(d);
  for (uint8_t i = 0; i < d.count; ++i)
    mmtest::note("  #%u %-12s %3u%% %-7s s=0x%02X  %s", (unsigned)i, faultShort(d.findings[i].fault),
                 (unsigned)d.findings[i].confidence, severityName(d.findings[i].severity),
                 (unsigned)d.findings[i].sensors, d.findings[i].evidence);
  mmtest::note("  health %u level %s na=0x%05X", (unsigned)d.health, severityName(d.level),
               (unsigned)d.notAssessable);
  return d;
}

const FaultFinding* findF(const DiagnosisResult& d, uint8_t fault) {
  for (uint8_t i = 0; i < d.count; ++i)
    if (d.findings[i].fault == fault) return &d.findings[i];
  return nullptr;
}

int confOf(const DiagnosisResult& d, uint8_t fault) {
  const FaultFinding* f = findF(d, fault);
  return f ? f->confidence : 0;
}

bool topIs(const DiagnosisResult& d, uint8_t fault) { return d.count > 0 && d.findings[0].fault == fault; }

// Scale one axis to a new overall level (keeps the ratios).
void setRadial(VibrationResult& v, float velZ, float o1z, float velY, float o1y) {
  v.axis[AXIS_Z].velRms = velZ;
  v.axis[AXIS_Z].orders[ORD_1X] = o1z;
  v.axis[AXIS_Z].peaks[0].amp = o1z;
  v.axis[AXIS_Y].velRms = velY;
  v.axis[AXIS_Y].orders[ORD_1X] = o1y;
  v.axis[AXIS_Y].peaks[0].amp = o1y;
  v.overallVel = velZ > velY ? velZ : velY;
}

} // namespace

// ------------------------------------------------------------------------------
MM_TEST(diag_healthy_machine_no_false_alarm) {
  VibrationResult v = healthyVib();
  AcousticResult x = healthyMic(SENSOR_XMIC), p = healthyMic(SENSOR_PDM);
  EnvReading env = { true, 26.0f, 40.0f, 1013.0f, 0 };
  AnalysisConfig c = baseCfg();
  setBearing6205(c);
  c.blades = 0;
  Run r;
  r.adxl = &v; r.xmic = &x; r.pdm = &p; r.env = &env;
  const DiagnosisResult d = diagnose(r, c);
  CHECK(d.valid);
  CHECK(d.level <= SEV_WATCH);
  for (uint8_t i = 0; i < d.count; ++i) CHECK(d.findings[i].severity <= SEV_WATCH);
  CHECK(d.health >= 85);
  CHECK(std::isnan(d.anomaly));
  // noise-level envelope lines (a 9 dB line with 2 chance harmonics) are not a bearing finding
  VibrationResult vn = healthyVib();
  vn.env.defectSnrDb[BD_BPFI] = 9.0f;
  vn.env.defectHarmonics[BD_BPFI] = 2;
  Run rn;
  rn.adxl = &vn;
  CHECK(findF(diagnose(rn, c), FAULT_BEARING_INNER) == nullptr);
  CHECK(d.sensorsUsed == (sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC) | sensorBit(SENSOR_PDM) |
                          sensorBit(SENSOR_ENV)));
  // everything that needs configuration we did not give is not assessable
  CHECK(d.notAssessable & (1u << FAULT_GEAR_MESH));
  CHECK(d.notAssessable & (1u << FAULT_BLADE_PASS));
  CHECK(d.notAssessable & (1u << FAULT_ROTOR_BAR));
  CHECK(d.notAssessable & (1u << FAULT_RESONANCE));
  CHECK(d.notAssessable & (1u << FAULT_ANOMALY));
  CHECK(!(d.notAssessable & (1u << FAULT_BEARING_OUTER)));
  CHECK(!(d.notAssessable & (1u << FAULT_UNBALANCE)));
  CHECK(!(d.notAssessable & (1u << FAULT_NONE)));
  CHECK(d.captureId == 42 && d.timestampMs == 1234);

  // same machine in upper zone B (1.6 mm/s) with the same healthy shape: still <= WATCH
  VibrationResult vb = healthyVib();
  setRadial(vb, 1.6f, 1.0f, 1.3f, 0.8f);
  r.adxl = &vb;
  const DiagnosisResult db = diagnose(r, c);
  CHECK(db.level <= SEV_WATCH);
}

MM_TEST(diag_unbalance) {
  VibrationResult v = healthyVib();
  setRadial(v, 4.3f, 4.0f, 3.4f, 3.1f);             // zone C, 1X = 93 % of overall
  v.axis[AXIS_Z].orders[ORD_2X] = 0.3f;
  v.axis[AXIS_Z].orders[ORD_3X] = 0.1f;
  v.axis[AXIS_X].orders[ORD_1X] = 0.9f;             // low axial
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, baseCfg());
  CHECK(topIs(d, FAULT_UNBALANCE));
  CHECK(confOf(d, FAULT_UNBALANCE) >= 70);
  const FaultFinding* f = findF(d, FAULT_UNBALANCE);
  CHECK(f && f->severity == SEV_WARNING);           // 1X 4.0 mm/s: zone C of class I
  CHECK(f && std::strncmp(f->evidence, "1X 4.00mm/s=93% of overall", 26) == 0);
  CHECK(f && f->sensors == sensorBit(SENSOR_ADXL));
  CHECK(confOf(d, FAULT_MISALIGNMENT) < 40);
  CHECK(confOf(d, FAULT_LOOSENESS) < 40);
  CHECK(d.level >= SEV_WARNING);
  CHECK(d.health < 75);
  // strong harmonics contradict unbalance (SKF: harmonics < 15 % of 1X)
  VibrationResult h = v;
  h.axis[AXIS_Z].orders[ORD_2X] = 2.0f;
  h.axis[AXIS_Z].orders[ORD_3X] = 1.5f;
  r.adxl = &h;
  CHECK(confOf(diagnose(r, baseCfg()), FAULT_UNBALANCE) < confOf(d, FAULT_UNBALANCE) - 25);
  // speed confidence multiplies order-based scores
  VibrationResult s = v;
  s.speed.confidence = 0.45f;
  r.adxl = &s;
  const int c45 = confOf(diagnose(r, baseCfg()), FAULT_UNBALANCE);
  CHECK(c45 < confOf(d, FAULT_UNBALANCE) * 0.6f);
}

MM_TEST(diag_misalignment_parallel_and_angular) {
  // parallel: radial 2X = 120 % of 1X, 3X present, low axial
  VibrationResult v = healthyVib();
  setRadial(v, 3.4f, 2.0f, 2.8f, 1.7f);
  v.axis[AXIS_Z].orders[ORD_2X] = 2.4f;
  v.axis[AXIS_Z].orders[ORD_3X] = 0.8f;
  v.axis[AXIS_X].orders[ORD_1X] = 0.5f;
  v.axis[AXIS_X].orders[ORD_2X] = 0.4f;
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, baseCfg());
  CHECK(topIs(d, FAULT_MISALIGNMENT));
  CHECK(confOf(d, FAULT_MISALIGNMENT) >= 60);
  const FaultFinding* f = findF(d, FAULT_MISALIGNMENT);
  CHECK(f && std::strstr(f->evidence, "parallel") != nullptr);
  CHECK(f && std::strstr(f->evidence, "coupling dmg likely") != nullptr);   // SKF 50-150 % tier
  CHECK(confOf(d, FAULT_UNBALANCE) < confOf(d, FAULT_MISALIGNMENT));

  // angular: axial 1X and 2X comparable to radial
  VibrationResult a = healthyVib();
  setRadial(a, 2.6f, 2.0f, 2.2f, 1.7f);
  a.axis[AXIS_Z].orders[ORD_2X] = 0.6f;
  a.axis[AXIS_X].velRms = 2.5f;
  a.axis[AXIS_X].orders[ORD_1X] = 1.8f;
  a.axis[AXIS_X].orders[ORD_2X] = 1.5f;
  r.adxl = &a;
  const DiagnosisResult da = diagnose(r, baseCfg());
  const FaultFinding* fa = findF(da, FAULT_MISALIGNMENT);
  CHECK(topIs(da, FAULT_MISALIGNMENT));
  CHECK(fa && std::strstr(fa->evidence, "angular") != nullptr);
  CHECK(confOf(da, FAULT_MISALIGNMENT) > confOf(da, FAULT_BENT_SHAFT));   // axial 2X high

  // severe tier (2X/1X > 150 %)
  VibrationResult sv = v;
  sv.axis[AXIS_Z].orders[ORD_2X] = 3.4f;
  r.adxl = &sv;
  const FaultFinding* fs = findF(diagnose(r, baseCfg()), FAULT_MISALIGNMENT);
  CHECK(fs && std::strstr(fs->evidence, "severe") != nullptr);
}

MM_TEST(diag_bent_shaft) {
  VibrationResult v = healthyVib();
  setRadial(v, 2.6f, 2.1f, 2.2f, 1.8f);
  v.axis[AXIS_Z].orders[ORD_2X] = 0.3f;
  v.axis[AXIS_X].velRms = 2.3f;
  v.axis[AXIS_X].orders[ORD_1X] = 2.0f;            // axial 1X 95 % of radial
  v.axis[AXIS_X].orders[ORD_2X] = 0.3f;            // axial 2X < 1X
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, baseCfg());
  CHECK(topIs(d, FAULT_BENT_SHAFT));
  CHECK(confOf(d, FAULT_BENT_SHAFT) >= 50);
  CHECK(confOf(d, FAULT_BENT_SHAFT) <= 75);        // capped: no phase measurement
  const FaultFinding* f = findF(d, FAULT_BENT_SHAFT);
  CHECK(f && std::strstr(f->evidence, "phase") != nullptr);
  // axial direction unknown -> not assessable
  VibrationResult u = v;
  u.axialAxis = AXIS_NONE;
  r.adxl = &u;
  const DiagnosisResult du = diagnose(r, baseCfg());
  CHECK(du.notAssessable & (1u << FAULT_BENT_SHAFT));
  CHECK(!(du.notAssessable & (1u << FAULT_MISALIGNMENT)));
}

MM_TEST(diag_looseness) {
  VibrationResult v = healthyVib();
  setRadial(v, 2.4f, 1.5f, 2.0f, 1.2f);
  AxisFeatures& z = v.axis[AXIS_Z];
  z.orders[ORD_2X] = 0.8f;
  z.orders[ORD_3X] = 0.6f;
  z.orders[ORD_4X] = 0.5f;
  z.orders[ORD_5X] = 0.4f;
  z.orders[ORD_1_5X] = 0.3f;
  z.orders[ORD_2_5X] = 0.3f;
  z.crest = 5.5f;
  z.kurtosis = 4.5f;
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, baseCfg());
  CHECK(topIs(d, FAULT_LOOSENESS));
  CHECK(confOf(d, FAULT_LOOSENESS) >= 60);
  const FaultFinding* f = findF(d, FAULT_LOOSENESS);
  CHECK(f && std::strncmp(f->evidence, "4 multiples", 11) == 0);
  CHECK(f && std::strstr(f->evidence, "type C") != nullptr);
  // a rattling sound (1X line in the acoustic envelope) adds the mic as a sensor
  AcousticResult x = healthyMic(SENSOR_XMIC);
  x.env.syncSnrDb = 14.0f;
  x.kurtosis = 6.0f;
  r.xmic = &x;
  const DiagnosisResult dm = diagnose(r, baseCfg());
  const FaultFinding* fm = findF(dm, FAULT_LOOSENESS);
  CHECK(fm && (fm->sensors & sensorBit(SENSOR_XMIC)));
  CHECK(confOf(dm, FAULT_LOOSENESS) >= confOf(d, FAULT_LOOSENESS));
  // only two harmonics: SKF rule (>= 3) not met
  VibrationResult w = healthyVib();
  setRadial(w, 2.4f, 1.8f, 2.0f, 1.5f);
  w.axis[AXIS_Z].orders[ORD_2X] = 0.5f;
  w.axis[AXIS_Z].orders[ORD_3X] = 0.4f;
  Run r2;
  r2.adxl = &w;
  CHECK(confOf(diagnose(r2, baseCfg()), FAULT_LOOSENESS) < 40);
}

MM_TEST(diag_bearing_outer_race_accel) {
  VibrationResult v = healthyVib();
  v.env.defectSnrDb[BD_BPFO] = 14.0f;
  v.env.defectHarmonics[BD_BPFO] = 3;
  v.axis[AXIS_Z].kurtosis = 4.2f;
  AnalysisConfig c = baseCfg();
  setBearing6205(c);
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, c);
  CHECK(topIs(d, FAULT_BEARING_OUTER));
  CHECK(confOf(d, FAULT_BEARING_OUTER) >= 60);
  const FaultFinding* f = findF(d, FAULT_BEARING_OUTER);
  CHECK(f && f->severity == SEV_WARNING);           // 3 harmonics -> stage 3
  CHECK(f && std::strncmp(f->evidence, "BPFO 88Hz", 9) == 0);
  CHECK(f && std::strstr(f->evidence, "stage 3") != nullptr);
  CHECK(confOf(d, FAULT_BEARING_INNER) < 40);
  CHECK(findF(d, FAULT_BEARING_WEAR) == nullptr);   // explained by the specific defect
  // bearing faults bypass the ISO velocity gate: same evidence on a very smooth machine
  VibrationResult q = v;
  setRadial(q, 0.15f, 0.1f, 0.12f, 0.08f);
  r.adxl = &q;
  CHECK(confOf(diagnose(r, c), FAULT_BEARING_OUTER) >= 60);
}

MM_TEST(diag_bearing_fusion_mic_and_accel_agree) {
  AnalysisConfig c = baseCfg();
  setBearing6205(c);
  VibrationResult v = healthyVib();
  v.env.defectSnrDb[BD_BPFO] = 12.0f;               // an early, single envelope line
  v.env.defectHarmonics[BD_BPFO] = 1;
  AcousticResult x = healthyMic(SENSOR_XMIC);
  Run r;
  r.adxl = &v;
  r.xmic = &x;
  const DiagnosisResult dA = diagnose(r, c);        // accelerometer only sees it
  x.env.defectSnrDb[BD_BPFO] = 13.0f;
  x.env.defectHarmonics[BD_BPFO] = 2;
  const DiagnosisResult dF = diagnose(r, c);        // both see it
  const int cA = confOf(dA, FAULT_BEARING_OUTER), cF = confOf(dF, FAULT_BEARING_OUTER);
  mmtest::note("accel only %d%%, accel + mic %d%%", cA, cF);
  CHECK(cA >= 40);                                  // reported on its own ...
  CHECK(cF >= cA + 15);                             // ... and clearly stronger when both agree
  const FaultFinding* f = findF(dF, FAULT_BEARING_OUTER);
  CHECK(f && f->sensors == (sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC)));
  CHECK(f && std::strstr(f->evidence, "mic 13dB") != nullptr);
  // the microphone alone (accelerometer envelope flat) can still report it
  v.env.defectSnrDb[BD_BPFO] = 2.0f;
  v.env.defectHarmonics[BD_BPFO] = 0;
  const DiagnosisResult dM = diagnose(r, c);
  const FaultFinding* fm = findF(dM, FAULT_BEARING_OUTER);
  CHECK(fm && fm->sensors == sensorBit(SENSOR_XMIC));
}

MM_TEST(diag_bearing_inner_ball_cage) {
  AnalysisConfig c = baseCfg();
  setBearing6205(c);
  VibrationResult v = healthyVib();
  v.env.defectSnrDb[BD_BPFI] = 12.0f;
  v.env.defectHarmonics[BD_BPFI] = 2;
  v.env.innerSidebandDb = 8.0f;                     // +/-1X sidebands (load zone)
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, c);
  CHECK(topIs(d, FAULT_BEARING_INNER));
  const FaultFinding* f = findF(d, FAULT_BEARING_INNER);
  CHECK(f && std::strstr(f->evidence, "stage 3") != nullptr);   // sidebands -> stage 3
  VibrationResult nb = v;
  nb.env.innerSidebandDb = 0.0f;
  r.adxl = &nb;
  CHECK(confOf(diagnose(r, c), FAULT_BEARING_INNER) < confOf(d, FAULT_BEARING_INNER));

  VibrationResult b = healthyVib();
  b.env.defectSnrDb[BD_BSF] = 13.0f;
  b.env.defectHarmonics[BD_BSF] = 2;
  r.adxl = &b;
  const DiagnosisResult db = diagnose(r, c);
  CHECK(topIs(db, FAULT_BEARING_BALL));
  CHECK(std::strncmp(db.findings[0].evidence, "2xBSF 116Hz", 11) == 0);   // 4.7134 x 24.67

  VibrationResult g = healthyVib();
  g.env.defectSnrDb[BD_FTF] = 13.0f;
  g.env.defectHarmonics[BD_FTF] = 2;
  r.adxl = &g;
  const DiagnosisResult dg = diagnose(r, c);
  CHECK(topIs(dg, FAULT_BEARING_CAGE));
  CHECK(confOf(dg, FAULT_BEARING_CAGE) < confOf(db, FAULT_BEARING_BALL));  // less specific
}

MM_TEST(diag_bearing_not_assessable_without_geometry) {
  VibrationResult v = healthyVib();
  v.env.defectSnrDb[BD_BPFO] = 14.0f;              // ignored: no geometry configured
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, baseCfg());
  for (uint8_t f = FAULT_BEARING_OUTER; f <= FAULT_BEARING_CAGE; ++f)
    CHECK(d.notAssessable & (1u << f));
  CHECK(!(d.notAssessable & (1u << FAULT_BEARING_WEAR)));
  // geometry known but no speed -> still not assessable
  AnalysisConfig c = baseCfg();
  setBearing6205(c);
  VibrationResult s = v;
  s.speed = { NAN, 0.0f, SPEED_NONE };
  for (int a = 0; a < 3; ++a)
    for (int k = 0; k < ORDER_COUNT; ++k) s.axis[a].orders[k] = NAN;
  r.adxl = &s;
  const DiagnosisResult ds = diagnose(r, c);
  CHECK(ds.notAssessable & (1u << FAULT_BEARING_OUTER));
  CHECK(ds.notAssessable & (1u << FAULT_UNBALANCE));
  CHECK(ds.notAssessable & (1u << FAULT_LOOSENESS));
  CHECK(!(ds.notAssessable & (1u << FAULT_ELECTRICAL)));
}

MM_TEST(diag_bearing_wear_generic) {
  VibrationResult v = healthyVib();
  AxisFeatures& z = v.axis[AXIS_Z];
  z.kurtosis = 7.0f;
  z.crest = 7.5f;
  z.hfRms = 0.8f;                                   // accWarn 1.0 g
  z.nonSyncVel = 0.3f;
  v.env.bandKurtosis = 8.0f;
  AcousticResult x = healthyMic(SENSOR_XMIC);
  x.kurtosis = 8.0f;
  x.env.bandKurtosis = 9.0f;
  x.hfRatioDb = -5.0f;
  Run r;
  r.adxl = &v;
  r.xmic = &x;
  const DiagnosisResult d = diagnose(r, baseCfg());   // no bearing geometry
  CHECK(topIs(d, FAULT_BEARING_WEAR));
  CHECK(confOf(d, FAULT_BEARING_WEAR) >= 70);
  const FaultFinding* f = findF(d, FAULT_BEARING_WEAR);
  CHECK(f && f->sensors == (sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC)));
  CHECK(f && f->severity >= SEV_WATCH);
  // without the mic the confidence is lower
  r.xmic = nullptr;
  CHECK(confOf(diagnose(r, baseCfg()), FAULT_BEARING_WEAR) < confOf(d, FAULT_BEARING_WEAR));
}

MM_TEST(diag_gear_mesh_mic_and_accel) {
  AnalysisConfig c = baseCfg();
  c.machineType = MT_GEARBOX;
  c.gearTeeth = 21;
  const float gmf = 21.0f * kShaft;                 // 518 Hz > ADXL fmax 312 Hz -> microphone
  VibrationResult v = healthyVib();
  AcousticResult x = healthyMic(SENSOR_XMIC);
  x.peakCount = 0;
  x.peaks[x.peakCount++] = { gmf, 82.0f, 22.0f };
  x.peaks[x.peakCount++] = { gmf - kShaft, 70.0f, 12.0f };
  x.peaks[x.peakCount++] = { gmf + kShaft, 71.0f, 12.0f };
  Run r;
  r.adxl = &v;
  r.xmic = &x;
  const DiagnosisResult d = diagnose(r, c);
  const FaultFinding* f = findF(d, FAULT_GEAR_MESH);
  CHECK(topIs(d, FAULT_GEAR_MESH));
  CHECK(f && f->sensors == sensorBit(SENSOR_XMIC));
  CHECK(f && std::strstr(f->evidence, "2 sidebands") != nullptr);
  CHECK(f && std::strstr(f->evidence, ">accel bw") != nullptr);
  // SPI board at 3200 Hz: GMF inside the accelerometer band, both sensors agree
  VibrationResult w = healthyVib();
  w.fs = 3200.0f;
  w.df = 3200.0f / 4096.0f;
  w.fmaxHz = 1250.0f;
  w.n = 4096;
  addPeak(w.axis[AXIS_Z], gmf, 1.2f, 20.0f);
  addPeak(w.axis[AXIS_Z], gmf - kShaft, 0.3f, 10.0f);
  addPeak(w.axis[AXIS_Z], gmf + kShaft, 0.35f, 10.0f);
  setRadial(w, 1.6f, 0.4f, 1.2f, 0.3f);
  r.adxl = &w;
  const DiagnosisResult dw = diagnose(r, c);
  const FaultFinding* fw = findF(dw, FAULT_GEAR_MESH);
  CHECK(fw && fw->sensors == (sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC)));
  CHECK(confOf(dw, FAULT_GEAR_MESH) >= confOf(d, FAULT_GEAR_MESH));
  // no teeth configured -> not assessable
  CHECK(diagnose(r, baseCfg()).notAssessable & (1u << FAULT_GEAR_MESH));
}

MM_TEST(diag_blade_pass) {
  AnalysisConfig c = baseCfg();
  c.machineType = MT_FAN;
  c.blades = 6;
  VibrationResult v = healthyVib();
  setRadial(v, 2.6f, 0.9f, 2.0f, 0.7f);
  v.axis[AXIS_Z].orders[ORD_6X] = 2.2f;             // BPF carries 85 % of the overall
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, c);
  CHECK(topIs(d, FAULT_BLADE_PASS));
  const FaultFinding* f = findF(d, FAULT_BLADE_PASS);
  CHECK(f && std::strncmp(f->evidence, "BPF 148Hz (6 blades) 2.20mm/s", 29) == 0);
  CHECK(f && f->severity == SEV_WARNING);           // 2.2 mm/s line in zone C
  // the vane-pass order is excluded from the looseness harmonic count
  CHECK(confOf(d, FAULT_LOOSENESS) < 40);
}

MM_TEST(diag_electrical_2xlf) {
  AnalysisConfig c = baseCfg();
  VibrationResult v = healthyVib();
  setRadial(v, 2.0f, 0.8f, 1.6f, 0.6f);
  v.axis[AXIS_Z].line2xVel = 1.4f;                  // 70 % of the overall at exactly 100 Hz
  AcousticResult x = healthyMic(SENSOR_XMIC);
  x.humDb = 22.0f;
  Run r;
  r.adxl = &v;
  r.xmic = &x;
  const DiagnosisResult d = diagnose(r, c);
  CHECK(topIs(d, FAULT_ELECTRICAL));
  const FaultFinding* f = findF(d, FAULT_ELECTRICAL);
  CHECK(f && f->sensors == (sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC)));
  CHECK(f && std::strstr(f->evidence, "power-off") != nullptr);
  CHECK(f && std::strncmp(f->evidence, "2xLF 100Hz 1.40mm/s=70%", 23) == 0);
  // hum alone is weak evidence
  VibrationResult q = healthyVib();
  r.adxl = &q;
  CHECK(confOf(diagnose(r, c), FAULT_ELECTRICAL) < 40);
}

MM_TEST(diag_rotor_bar_pole_pass_sidebands) {
  AnalysisConfig c = baseCfg();
  c.motorPoles = 4;
  const float shaft = 24.2f;                        // 1452 RPM on 50 Hz: slip 3.2 %
  const float fp = 4.0f * (25.0f - shaft);          // 3.2 Hz pole-pass frequency
  VibrationResult v = healthyVib();
  v.speed.hz = shaft;
  v.df = 800.0f / 4096.0f;
  v.n = 4096;
  setRadial(v, 2.0f, 1.8f, 1.6f, 1.4f);
  v.axis[AXIS_Z].peaks[0].freqHz = shaft;
  addPeak(v.axis[AXIS_Z], shaft - fp, 1.8f * 0.04f, 12.0f);   // -28 dB re 1X
  addPeak(v.axis[AXIS_Z], shaft + fp, 1.8f * 0.035f, 11.0f);
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, c);
  const FaultFinding* f = findF(d, FAULT_ROTOR_BAR);
  CHECK(f != nullptr);
  CHECK(f && std::strstr(f->evidence, "(both)") != nullptr);
  CHECK(f && std::strstr(f->evidence, "3.20Hz") != nullptr);
  // resolution too coarse to separate the sidebands -> not assessable
  VibrationResult coarse = v;
  coarse.df = 1.25f;
  r.adxl = &coarse;
  CHECK(diagnose(r, c).notAssessable & (1u << FAULT_ROTOR_BAR));
  // poles unknown -> not assessable
  r.adxl = &v;
  CHECK(diagnose(r, baseCfg()).notAssessable & (1u << FAULT_ROTOR_BAR));
}

MM_TEST(diag_cavitation_pump) {
  AnalysisConfig c = baseCfg();
  c.machineType = MT_PUMP;
  VibrationResult v = healthyVib();
  v.axis[AXIS_Z].hfRms = 0.025f;
  v.axis[AXIS_Z].accBandRms = 0.03f;                // HF-dominated acceleration
  AcousticResult x = healthyMic(SENSOR_XMIC);
  x.cavitationIndex = 0.9f;
  x.flatness = 0.65f;
  x.hfRatioDb = -3.0f;
  Run r;
  r.adxl = &v;
  r.xmic = &x;
  const DiagnosisResult d = diagnose(r, c);
  CHECK(topIs(d, FAULT_CAVITATION));
  const FaultFinding* f = findF(d, FAULT_CAVITATION);
  CHECK(f && f->severity == SEV_WARNING);
  CHECK(f && (f->sensors & sensorBit(SENSOR_XMIC)));
  CHECK(f && std::strncmp(f->evidence, "cavitation", 10) == 0);
  // same sound on a motor is far less likely to be cavitation ("flow noise")
  AnalysisConfig m = c;
  m.machineType = MT_MOTOR;
  CHECK(confOf(diagnose(r, m), FAULT_CAVITATION) < 40);
  // no microphone -> not assessable
  r.xmic = nullptr;
  CHECK(diagnose(r, c).notAssessable & (1u << FAULT_CAVITATION));
}

MM_TEST(diag_rub_squeal) {
  VibrationResult v = healthyVib();
  setRadial(v, 2.2f, 1.6f, 1.8f, 1.3f);
  v.axis[AXIS_Z].orders[ORD_0_5X] = 0.6f;           // 0.5X = 38 % of 1X
  v.axis[AXIS_Z].orders[ORD_1_5X] = 0.3f;
  v.axis[AXIS_Z].skewness = 1.1f;                   // truncated waveform
  AcousticResult x = healthyMic(SENSOR_XMIC);
  x.squealIndex = 0.85f;
  x.peaks[x.peakCount++] = { 2350.0f, 74.0f, 26.0f };
  Run r;
  r.adxl = &v;
  r.xmic = &x;
  const DiagnosisResult d = diagnose(r, baseCfg());
  const FaultFinding* f = findF(d, FAULT_RUB);
  CHECK(f != nullptr);
  CHECK(confOf(d, FAULT_RUB) >= 60 && confOf(d, FAULT_RUB) <= 85);
  CHECK(f && f->sensors == (sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC)));
  CHECK(f && std::strstr(f->evidence, "squeal 2350Hz") != nullptr);
  // squeal alone (microphone only, no accelerometer)
  Run m;
  m.xmic = &x;
  const DiagnosisResult dm = diagnose(m, baseCfg());
  CHECK(findF(dm, FAULT_RUB) != nullptr);
  CHECK(confOf(dm, FAULT_RUB) < confOf(d, FAULT_RUB));
}

MM_TEST(diag_subsync_whirl) {
  VibrationResult v = healthyVib();
  setRadial(v, 2.4f, 1.5f, 2.0f, 1.2f);
  v.axis[AXIS_Z].subSyncVel = 1.0f;
  addPeak(v.axis[AXIS_Z], 0.43f * kShaft, 1.0f, 20.0f);
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, baseCfg());
  CHECK(topIs(d, FAULT_SUBSYNC));
  const FaultFinding* f = findF(d, FAULT_SUBSYNC);
  CHECK(f && std::strstr(f->evidence, "0.43X") != nullptr);
  CHECK(f && std::strstr(f->evidence, "whirl") != nullptr);
  // with a rolling-element bearing configured, 0.4X near FTF points to the cage
  AnalysisConfig c = baseCfg();
  setBearing6205(c);
  VibrationResult g = v;
  g.axis[AXIS_Z].peaks[g.axis[AXIS_Z].peakCount - 1].freqHz = 0.398f * kShaft;
  r.adxl = &g;
  const FaultFinding* fg = findF(diagnose(r, c), FAULT_SUBSYNC);
  CHECK(fg && std::strstr(fg->evidence, "cage") != nullptr);
}

MM_TEST(diag_resonance_bump_test) {
  VibrationResult v = healthyVib();
  setRadial(v, 3.0f, 2.6f, 2.4f, 2.0f);
  BumpResult b;
  std::memset(&b, 0, sizeof b);
  b.valid = true;
  b.hits = 3;
  b.count = 2;
  b.freqHz[0] = 25.6f;                              // 1X 24.67 Hz is 3.6 % below it
  b.freqHz[1] = 140.0f;
  b.ampG[0] = b.ampG[1] = 0.1f;
  Run r;
  r.adxl = &v;
  r.bump = &b;
  const DiagnosisResult d = diagnose(r, baseCfg());
  const FaultFinding* f = findF(d, FAULT_RESONANCE);
  CHECK(f != nullptr);
  CHECK(confOf(d, FAULT_RESONANCE) >= 50);
  CHECK(f && std::strncmp(f->evidence, "1X 24.7Hz within 4% of natural freq 25.6Hz", 42) == 0);
  // natural frequency far away -> nothing
  b.freqHz[0] = 40.0f;
  CHECK(confOf(diagnose(r, baseCfg()), FAULT_RESONANCE) == 0);
  // no bump test -> not assessable
  r.bump = nullptr;
  CHECK(diagnose(r, baseCfg()).notAssessable & (1u << FAULT_RESONANCE));
}

MM_TEST(diag_anomaly_against_baseline) {
  // learn a baseline from healthy captures with a little natural scatter
  mmtest::Rng rng(77);
  BaselineLearner L;
  L.begin(0, 10);
  for (int i = 0; i < 10; ++i) {
    VibrationResult v = healthyVib();
    AcousticResult x = healthyMic(SENSOR_XMIC);
    const float k = 1.0f + 0.04f * rng.gauss();
    v.overallVel *= k;
    v.axis[AXIS_Z].velRms *= k;
    v.axis[AXIS_Z].orders[ORD_1X] *= 1.0f + 0.04f * rng.gauss();
    v.axis[AXIS_Z].hfRms *= 1.0f + 0.05f * rng.gauss();
    x.levelDbA += 0.5f * rng.gauss();
    float f[BASELINE_FEATURES];
    const uint32_t m = baselineFeatures(&v, &x, nullptr, f);
    L.add(f, m);
  }
  BaselineModel bl;
  CHECK(L.finalize(bl, 0));
  CHECK(baselineValid(bl));
  VibrationResult v = healthyVib();
  AcousticResult x = healthyMic(SENSOR_XMIC);
  Run r;
  r.adxl = &v;
  r.xmic = &x;
  r.baseline = &bl;
  const DiagnosisResult dh = diagnose(r, baseCfg());
  CHECK(!std::isnan(dh.anomaly) && dh.anomaly < 2.0f);
  CHECK(findF(dh, FAULT_ANOMALY) == nullptr);
  CHECK(!(dh.notAssessable & (1u << FAULT_ANOMALY)));
  // a change no fixed rule describes: HF energy x4, kurtosis up, louder
  VibrationResult vf = healthyVib();
  vf.axis[AXIS_Z].hfRms = 0.04f;
  vf.axis[AXIS_Z].kurtosis = 4.0f;
  vf.axis[AXIS_Z].crest = 4.5f;
  vf.env.rms = 0.012f;
  AcousticResult xf = healthyMic(SENSOR_XMIC);
  xf.levelDbA = 81.0f;
  xf.hfRatioDb = -8.0f;
  r.adxl = &vf;
  r.xmic = &xf;
  const DiagnosisResult df = diagnose(r, baseCfg());
  const FaultFinding* f = findF(df, FAULT_ANOMALY);
  mmtest::note("anomaly healthy %.2f faulty %.2f", dh.anomaly, df.anomaly);
  CHECK(df.anomaly > 3.0f);
  CHECK(f && f->severity >= SEV_WARNING);
  CHECK(f && std::strncmp(f->evidence, "score ", 6) == 0);
  // corrupted model -> ignored (not assessable)
  BaselineModel bad = bl;
  bad.mean[0] += 1.0f;                              // CRC no longer matches
  r.baseline = &bad;
  CHECK(diagnose(r, baseCfg()).notAssessable & (1u << FAULT_ANOMALY));
}

MM_TEST(diag_sensor_quality_clipping) {
  VibrationResult v = healthyVib();
  setRadial(v, 4.3f, 4.0f, 3.4f, 3.1f);
  Run r;
  r.adxl = &v;
  const int clean = confOf(diagnose(r, baseCfg()), FAULT_UNBALANCE);
  VibrationResult cl = v;
  cl.clipped = true;
  r.adxl = &cl;
  const DiagnosisResult d = diagnose(r, baseCfg());
  const FaultFinding* s = findF(d, FAULT_SENSOR);
  CHECK(s != nullptr);
  CHECK(s && s->confidence >= 90 && s->severity == SEV_WATCH);
  CHECK(s && s->sensors == sensorBit(SENSOR_ADXL));
  CHECK(s && std::strstr(s->evidence, "ADXL clipped") != nullptr);
  const int halved = confOf(d, FAULT_UNBALANCE);
  mmtest::note("unbalance %d%% clean, %d%% clipped", clean, halved);
  CHECK(halved <= clean / 2 + 1);
  // clipped microphone
  AcousticResult x = healthyMic(SENSOR_XMIC);
  x.clipped = true;
  r.adxl = &v;
  r.xmic = &x;
  const FaultFinding* sm = findF(diagnose(r, baseCfg()), FAULT_SENSOR);
  CHECK(sm && (sm->sensors & sensorBit(SENSOR_XMIC)));
  // a clean capture has no sensor finding
  r.xmic = nullptr;
  CHECK(findF(diagnose(r, baseCfg()), FAULT_SENSOR) == nullptr);
}

MM_TEST(diag_not_assessable_and_imu_fallback) {
  // nothing at all
  Run none;
  DiagnosisInputs in;
  std::memset(&in, 0, sizeof in);
  DiagnosisResult d;
  Diagnoser().diagnose(in, baseCfg(), 1, 2, d);
  CHECK(!d.valid);
  CHECK(d.count == 0);
  for (uint8_t f = FAULT_UNBALANCE; f < FAULT_COUNT; ++f) CHECK(d.notAssessable & (1u << f));
  // microphone only: vibration rules are not assessable, acoustic ones are
  AcousticResult x = healthyMic(SENSOR_XMIC);
  Run m;
  m.xmic = &x;
  const DiagnosisResult dm = diagnose(m, baseCfg());
  CHECK(dm.valid);
  CHECK(dm.notAssessable & (1u << FAULT_UNBALANCE));
  CHECK(dm.notAssessable & (1u << FAULT_MISALIGNMENT));
  CHECK(dm.notAssessable & (1u << FAULT_LOOSENESS));
  CHECK(!(dm.notAssessable & (1u << FAULT_CAVITATION)));
  CHECK(!(dm.notAssessable & (1u << FAULT_BEARING_WEAR)));
  CHECK(!(dm.notAssessable & (1u << FAULT_ELECTRICAL)));    // hum
  CHECK(dm.sensorsUsed == sensorBit(SENSOR_XMIC));
  // onboard IMU as the fallback vibration sensor: lower trust
  VibrationResult a = healthyVib();
  setRadial(a, 4.3f, 4.0f, 3.4f, 3.1f);
  VibrationResult i = a;
  i.source = SENSOR_IMU;
  Run ra, ri;
  ra.adxl = &a;
  ri.imu = &i;
  const DiagnosisResult dA = diagnose(ra, baseCfg()), dI = diagnose(ri, baseCfg());
  const FaultFinding* fi = findF(dI, FAULT_UNBALANCE);
  CHECK(fi && fi->sensors == sensorBit(SENSOR_IMU));
  CHECK(confOf(dI, FAULT_UNBALANCE) < confOf(dA, FAULT_UNBALANCE));
  CHECK(dI.sensorsUsed == sensorBit(SENSOR_IMU));
}

MM_TEST(diag_iso_level_and_custom_thresholds) {
  VibrationResult v = healthyVib();
  setRadial(v, 5.0f, 1.2f, 4.0f, 1.0f);             // zone D of class I, no clear pattern
  for (int k = ORD_2X; k <= ORD_10X; ++k) v.axis[AXIS_Z].orders[k] = 0.3f;
  Run r;
  r.adxl = &v;
  const DiagnosisResult d = diagnose(r, baseCfg());
  CHECK(d.level == SEV_ALARM);                      // ISO zone D
  CHECK(d.health <= 55);
  AnalysisConfig c3 = baseCfg();
  c3.isoClass = ISO3_G1_FLEX;                       // 3.5 / 7.1 / 11.0 mm/s -> zone B
  CHECK(diagnose(r, c3).level <= SEV_WATCH);
  // custom velocity limits from the profile
  MachineProfile p;
  std::memset(&p, 0, sizeof p);
  p.alarmMode = ALARMMODE_CUSTOM;
  p.velWarn = 6.0f;
  p.velAlarm = 9.0f;
  p.accWarn = 1.0f;
  p.accAlarm = 3.0f;
  p.kurtWarn = 4.0f;
  p.crestWarn = 6.0f;
  p.dbWarn = 85.0f;
  p.tempWarn = 55.0f;
  p.anomalyWarn = 3.0f;
  r.profile = &p;
  CHECK(diagnose(r, baseCfg()).level <= SEV_WATCH);
  p.velWarn = 4.0f;
  CHECK(diagnose(r, baseCfg()).level == SEV_WARNING);
  // acceleration threshold of the profile raises the level as well
  p.velWarn = 6.0f;
  VibrationResult a = v;
  a.axis[AXIS_Z].accRms = 1.5f;
  r.adxl = &a;
  CHECK(diagnose(r, baseCfg()).level == SEV_WARNING);
  // temperature above the warning threshold -> WATCH
  VibrationResult q = healthyVib();
  EnvReading env = { true, 70.0f, 30.0f, 1000.0f, 0 };
  Run t;
  t.adxl = &q;
  t.env = &env;
  t.profile = &p;
  CHECK(diagnose(t, baseCfg()).level == SEV_WATCH);
}

MM_TEST(diag_tables_and_min_confidence) {
  const char* keys[FAULT_COUNT] = {
    "none", "unbalance", "misalignment", "bent_shaft", "looseness", "bearing_outer", "bearing_inner",
    "bearing_ball", "bearing_cage", "bearing_wear", "gear_mesh", "blade_pass", "electrical", "rotor_bar",
    "cavitation", "rub", "subsync", "resonance", "anomaly", "sensor" };
  for (uint8_t f = 0; f < FAULT_COUNT; ++f) {
    CHECK_MSG(std::strcmp(faultKey(f), keys[f]) == 0, keys[f]);
    CHECK(std::strlen(faultShort(f)) <= 10 && std::strlen(faultShort(f)) > 0);
    CHECK(std::strlen(faultName(f)) > 0);
    CHECK(std::strlen(faultAdvice(f)) > 0);
  }
  CHECK(std::strcmp(faultName(FAULT_BEARING_OUTER), "Bearing outer race") == 0);
  CHECK(std::strcmp(faultName(FAULT_LOOSENESS), "Mechanical looseness") == 0);
  CHECK(std::strcmp(faultKey(200), "unknown") == 0);
  CHECK(std::strcmp(severityName(SEV_INFO), "Info") == 0);
  CHECK(std::strcmp(severityName(SEV_WATCH), "Watch") == 0);
  CHECK(std::strcmp(severityName(SEV_WARNING), "Warning") == 0);
  CHECK(std::strcmp(severityName(SEV_ALARM), "Alarm") == 0);
  // minimum confidence filter (diag.minconf)
  VibrationResult v = healthyVib();
  setRadial(v, 4.3f, 4.0f, 3.4f, 3.1f);
  Run r;
  r.adxl = &v;
  AnalysisConfig c = baseCfg();
  c.minConfidence = 0;
  const DiagnosisResult all = diagnose(r, c);
  c.minConfidence = 95;
  const DiagnosisResult few = diagnose(r, c);
  CHECK(all.count > few.count);
  for (uint8_t i = 0; i < few.count; ++i) CHECK(few.findings[i].confidence >= 95);
}
