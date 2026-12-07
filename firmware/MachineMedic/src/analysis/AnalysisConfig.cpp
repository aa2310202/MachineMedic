// =============================================================================
//  MachineMedic - AnalysisConfig.cpp
//  Settings + active MachineProfile -> AnalysisConfig snapshot.
//
//  Pure function of the Settings struct: no registry calls, no globals, so
//  the app can build one config per sensor right before analysing a capture
//  and the host tests can build configs from hand-made Settings.
//  Out-of-range values (e.g. from a corrupted or older settings image) are
//  replaced by the documented defaults instead of being passed on - the
//  analyzers must never see a zero gain, a NaN band edge or a bad axis index.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "AnalysisConfig.h"
#include <math.h>
#include "Bearings.h"

namespace mm {

namespace {

// Defaults (same values as the settings registry defaults).
const float kVelLo = 10.0f, kVelHi = 1000.0f, kHfLo = 200.0f;
const float kEnvALo = 150.0f, kEnvAHi = 380.0f;
const float kEnvMLo = 2000.0f, kEnvMHi = 8000.0f;
const float kXmicDbDefault = 118.5f;   // cal.xmic.db default (-44 dBV/Pa electret, gain x4)

inline float pos(float v, float def) { return (v > 0.0f && v < 1e6f) ? v : def; }   // rejects NaN too

inline uint8_t axisFromOpt(uint8_t opt) {
  return (opt <= AXIS_Z) ? opt : (uint8_t)AXIS_NONE;   // m.axial: 0=X 1=Y 2=Z 3=Unknown
}

// Primary radial axis: Z (normal to the mounting face) unless Z is the shaft
// direction, then X.
inline uint8_t primaryFor(uint8_t axial) {
  return (axial == AXIS_Z) ? (uint8_t)AXIS_X : (uint8_t)AXIS_Z;
}

void setCalIdentity(AnalysisConfig& c) {
  for (int i = 0; i < 3; ++i) {
    c.offsetG[i] = 0.0f;
    c.gain[i] = 1.0f;
  }
}

void copyCal(AnalysisConfig& c, const float* off, const float* gain) {
  for (int i = 0; i < 3; ++i) {
    c.offsetG[i] = (off[i] == off[i] && fabsf(off[i]) <= 16.0f) ? off[i] : 0.0f;
    c.gain[i] = (gain[i] > 0.1f && gain[i] < 10.0f) ? gain[i] : 1.0f;
  }
}

} // namespace

float xmicDbOffset(const Settings& s, float fullScaleV) {
  if (!(fullScaleV > 0.0f)) fullScaleV = 0.15f;
  return s.cal.xmicDb + 20.0f * log10f(fullScaleV / 0.15f);
}

AnalysisConfig defaultAnalysisConfig() {
  AnalysisConfig c;
  c.window = WIN_HANN;
  c.velLoHz = kVelLo;
  c.velHiHz = kVelHi;
  c.hfLoHz = kHfLo;
  c.envLoHz = kEnvALo;
  c.envHiHz = kEnvAHi;
  c.micEnvLoHz = kEnvMLo;
  c.micEnvHiHz = kEnvMHi;
  c.audioFftN = 4096;
  c.lineHz = 50.0f;
  c.axialAxis = AXIS_X;
  c.primaryAxis = AXIS_Z;
  c.speedMode = SPEEDMODE_AUTO;
  c.rpmNominal = 1480.0f;
  c.rpmTolPct = 20.0f;
  c.bearingValid = false;
  for (uint8_t i = 0; i < BD_COUNT; ++i) c.bearingOrders[i] = NAN;
  c.gearTeeth = 0;
  c.blades = 0;
  c.motorPoles = 0;
  c.isoClass = ISO_CLASS_I;
  c.machineType = MT_MOTOR;
  setCalIdentity(c);
  c.micDbOffset = kXmicDbDefault;
  c.minConfidence = 40;
  c.avgCount = 1;
  c.avgMode = AVG_LINEAR;
  for (uint8_t i = 0; i < MM_BANDS; ++i) c.bandEdges[i] = MM_BAND_EDGE_DEFAULT[i];
  return c;
}

void applyAutoDiagSetup(AnalysisConfig& c) {
  c.speedMode = SPEEDMODE_AUTO;
  c.rpmNominal = 0.0f;                 // no hint: the whole velocity band is searched
  c.machineType = MT_GENERIC;
  c.bearingValid = false;
  for (uint8_t i = 0; i < BD_COUNT; ++i) c.bearingOrders[i] = NAN;
  c.gearTeeth = 0;
  c.blades = 0;
  c.motorPoles = 0;
}

AnalysisConfig makeAnalysisConfig(const Settings& s, uint8_t sensor) {
  AnalysisConfig c = defaultAnalysisConfig();
  const MachineProfile& p = s.profiles[(s.activeProfile < MM_MAX_PROFILES) ? s.activeProfile : 0];

  c.window = (s.fftWindow < WIN_COUNT) ? s.fftWindow : (uint8_t)WIN_HANN;
  c.velLoHz = pos(s.velLoHz, kVelLo);
  c.velHiHz = pos(s.velHiHz, kVelHi);
  if (!(c.velHiHz > c.velLoHz)) { c.velLoHz = kVelLo; c.velHiHz = kVelHi; }
  c.hfLoHz = pos(s.hfLoHz, kHfLo);
  c.envLoHz = pos(s.envALoHz, kEnvALo);
  c.envHiHz = pos(s.envAHiHz, kEnvAHi);
  if (!(c.envHiHz > c.envLoHz)) { c.envLoHz = kEnvALo; c.envHiHz = kEnvAHi; }
  c.micEnvLoHz = pos(s.envMLoHz, kEnvMLo);
  c.micEnvHiHz = pos(s.envMHiHz, kEnvMHi);
  if (!(c.micEnvHiHz > c.micEnvLoHz)) { c.micEnvLoHz = kEnvMLo; c.micEnvHiHz = kEnvMHi; }
  c.audioFftN = (s.audioFftN == 1024 || s.audioFftN == 2048 || s.audioFftN == 4096) ? s.audioFftN : 4096;

  c.lineHz = (p.lineHz == 60) ? 60.0f : 50.0f;
  c.axialAxis = axisFromOpt(p.axialOpt);
  c.primaryAxis = primaryFor(c.axialAxis);
  c.speedMode = (p.speedMode == SPEEDMODE_MANUAL) ? (uint8_t)SPEEDMODE_MANUAL : (uint8_t)SPEEDMODE_AUTO;
  c.rpmNominal = (p.rpm > 0.0f && p.rpm <= 120000.0f) ? p.rpm : 0.0f;   // 0 = no hint
  c.rpmTolPct = (p.rpmTolPct >= 0.5f && p.rpmTolPct <= 80.0f) ? p.rpmTolPct : 20.0f;
  c.bearingValid = resolveBearing(p.bearing, c.bearingOrders);
  c.gearTeeth = p.gearTeeth;
  c.blades = p.blades;
  c.motorPoles = p.motorPoles;
  c.isoClass = (p.isoClass < ISO_CLASS_COUNT) ? p.isoClass : (uint8_t)ISO_CLASS_I;
  c.machineType = (p.type < MT_COUNT) ? p.type : (uint8_t)MT_GENERIC;

  // Calibration of the sensor being analysed.
  setCalIdentity(c);
  c.micDbOffset = 0.0f;
  switch (sensor) {
    case SENSOR_ADXL:
      copyCal(c, s.cal.adxlOffset, s.cal.adxlGain);
      break;
    case SENSOR_IMU:
      copyCal(c, s.cal.imuOffset, s.cal.imuGain);
      break;
    case SENSOR_XMIC: {
      // The circuit's range for xmic.gain (codes 0,1,2 = x1,x2,x4); a direct
      // record replaces it with its own range (xmicDbOffset()).
      static const float kGain[3] = {1.0f, 2.0f, 4.0f};
      const float g = kGain[(s.xmicGain < 3) ? s.xmicGain : 2];
      c.micDbOffset = xmicDbOffset(s, 0.6f / g);
      break;
    }
    case SENSOR_PDM:
      // nRF52840 PDM gain steps are 0.5 dB: more gain -> more dBFS for the
      // same pressure -> smaller offset.
      c.micDbOffset = s.cal.pdmDb - 0.5f * ((float)s.pdmGain - (float)s.cal.pdmCalGain);
      break;
    default:
      break;
  }

  c.minConfidence = (s.diagMinConf <= 100) ? s.diagMinConf : (uint8_t)100;
  c.avgCount = (s.fftAvg >= 1 && s.fftAvg <= 16) ? s.fftAvg : (uint8_t)1;
  c.avgMode = (s.fftAvgMode <= AVG_EXPONENTIAL) ? s.fftAvgMode : (uint8_t)AVG_LINEAR;
  for (uint8_t i = 0; i < MM_BANDS; ++i)
    c.bandEdges[i] = (s.bandEdge[i] >= 0.01f && s.bandEdge[i] <= 100.0f) ? s.bandEdge[i] : MM_BAND_EDGE_DEFAULT[i];
  return c;
}

} // namespace mm
