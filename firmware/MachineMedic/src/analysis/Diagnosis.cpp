// =============================================================================
//  MachineMedic - Diagnosis.cpp
//  Evidence-scoring fault diagnosis with accelerometer + microphone fusion.
//  The complete rule tables (every threshold and weight used below) are in
//  docs/diagnostics.md - keep the two in sync.
//
//  How a finding is scored
//    * Every piece of evidence is a soft ramp 0..1:
//        ramp(x, lo, hi) = clamp((x - lo) / (hi - lo), 0, 1)   (NaN -> 0)
//      so a rule degrades gracefully instead of flipping at a hard limit.
//    * Each rule has KEY evidence (multiplicative: without it the fault is not
//      there) and SUPPORTING evidence (a weighted mean that scales the key
//      between ~60-75 % and 100 %, depending on the rule).
//    * Order-based rules are multiplied by the speed confidence s (a wrong 1X
//      makes every order wrong).  Bearing-defect and gear-mesh findings use
//      s + (1 - s) x corroboration instead: a defect line series or a GMF
//      sideband comb found exactly where the estimated 1X predicts it is
//      itself evidence that the 1X is right.  Rules based on vibration AMPLITUDE are
//      multiplied by the significance gate g = ramp(overall, 0.3 x A/B, A/B):
//      every machine has some 1X - a pattern only matters once the vibration
//      is noticeable (below 0.3 x A/B it vanishes, below A/B it is INFO
//      because the fault amplitude is then inside zone A).
//    * Sensors are fused per rule: the accelerometer and the microphones each
//      give an evidence value (weighted by how much the sensor is trusted for
//      that fault); fused = max + agreement bonus when both see it.
//    * Clipped / overrun captures add a FAULT_SENSOR finding and halve the
//      evidence from that sensor.
//  Severity = fault-related amplitude vs the ISO zone limits of the machine
//  class (or the profile's custom velocity thresholds), demoted one level when
//  the confidence is below 60 %.  Bearings use the damage stage instead (ISO
//  velocity charts are of little help for early bearing damage - SKF CM5003).
//
//  No phase reference and one sensor: bent shaft vs angular misalignment and
//  unbalance vs eccentricity cannot be separated with certainty - the rules
//  report likelihoods and the evidence text says so.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Diagnosis.h"
#include <string.h>
#include <stdio.h>
#include "Iso.h"
#include "BumpTest.h"

namespace mm {

namespace {

// ------------------------------------------------------------------ helpers --
inline bool fin(float x) { return x == x && x < 3e38f && x > -3e38f; }
inline float maxf(float a, float b) { return a > b ? a : b; }
inline float minf(float a, float b) { return a < b ? a : b; }
inline float clamp01(float x) { return (x == x) ? (x < 0.0f ? 0.0f : (x > 1.0f ? 1.0f : x)) : 0.0f; }

// Soft evidence ramp: 0 at lo, 1 at hi (NaN -> 0).
inline float ramp(float x, float lo, float hi) {
  if (!(x == x)) return 0.0f;
  return clamp01((x - lo) / (hi - lo));
}
inline float ratio(float a, float b) { return (fin(a) && fin(b) && b > 0.0f) ? a / b : NAN; }
inline float sq0(float a) { return fin(a) ? a * a : 0.0f; }
inline int pct(float r) {
  if (!fin(r)) return 0;
  const float p = r * 100.0f + 0.5f;
  return (int)(p < 0.0f ? 0.0f : (p > 999.0f ? 999.0f : p));
}
inline int idb(float d) { return fin(d) ? (int)floorf(d + 0.5f) : 0; }

// Weighted mean of the available (finite) terms.
struct WMean {
  float s = 0.0f, w = 0.0f;
  void add(float v, float wt) { if (fin(v)) { s += v * wt; w += wt; } }
  float get(float neutral) const { return (w > 0.0f) ? s / w : neutral; }
};

// Two-sensor fusion: the stronger evidence plus a bonus when both agree.
inline float fuse(float a, float b, float bonus) {
  const float hi = maxf(a, b), lo = minf(a, b);
  return clamp01(hi + ((lo > 0.25f) ? bonus * lo : 0.0f));
}

struct Cand {
  uint8_t fault;
  float conf;        // 0..1
  uint8_t sev;
  uint8_t sensors;
  char ev[72];
};

struct Ctx {
  const DiagnosisInputs* in;
  const AnalysisConfig* cfg;
  // vibration source (ADXL, else onboard IMU)
  const VibrationResult* v;
  uint8_t vSensor;
  float vTrust;      // 1.0 ADXL (on the machine), 0.7 IMU (inside the enclosure)
  float vQual;       // 0.5 when clipped / overrun
  const AxisFeatures* R;    // primary radial
  const AxisFeatures* A;    // axial (null if unknown)
  const AxisFeatures* R2;   // other radial (null if axial unknown)
  float r1;          // R 1X velocity (mm/s), NAN if unknown
  float velR;        // R velocity RMS
  float floorFrac;   // broadband (non-line) share of R velocity, NAN if unknown
  // speed
  float speedHz, speedF;
  bool speedOk;
  // severity limits
  float ab, bc, cd, abRef;
  bool custom;
  float velWarn, velAlarm;
  float g;           // significance gate
  // microphones (external first)
  const AcousticResult* mic[2];
  uint8_t micSensor[2];
  float micTrust[2];
  uint8_t nMic;
  // profile thresholds
  float accWarn, accAlarm, kurtWarn, crestWarn, dbWarn, tempWarn, anomWarn;
};

inline uint8_t bit(uint8_t s) { return sensorBit(s); }

uint8_t velSev(const Ctx& c, float amp) {
  if (!fin(amp)) return SEV_INFO;
  if (c.custom) {
    if (amp >= c.velAlarm) return SEV_ALARM;
    if (amp >= c.velWarn) return SEV_WARNING;
    if (amp >= 0.5f * c.velWarn) return SEV_WATCH;
    return SEV_INFO;
  }
  if (amp >= c.cd) return SEV_ALARM;
  if (amp >= c.bc) return SEV_WARNING;
  if (amp >= c.ab) return SEV_WATCH;
  return SEV_INFO;
}

// Final severity: amplitude-gated rules are INFO below the significance gate;
// weak evidence (< 60 %) is demoted one level.
uint8_t finishSev(const Ctx& c, uint8_t sev, float conf, bool gated) {
  if (gated && c.g <= 0.0f) sev = SEV_INFO;
  if (conf < 0.6f && sev > SEV_INFO) --sev;
  return sev;
}

inline float vibConf(const Ctx& c, float pattern, bool orderBased) {
  float k = pattern * c.vQual * c.vTrust * c.g;
  if (orderBased) k *= c.speedF;
  return clamp01(k);
}

inline float ord(const AxisFeatures* a, uint8_t idx) { return a ? a->orders[idx] : NAN; }

// Strongest line within tol of f in the radial axes' peak lists (velocity).
bool vibLine(const Ctx& c, float f, float tol, Peak* out) {
  if (!c.v || !(f > 0.0f)) return false;
  const AxisFeatures* ax[3] = { c.R, c.R2, c.A };
  bool found = false;
  for (int a = 0; a < 3; ++a) {
    if (!ax[a]) continue;
    const uint8_t n = ax[a]->peakCount > MM_MAX_PEAKS ? MM_MAX_PEAKS : ax[a]->peakCount;
    for (uint8_t i = 0; i < n; ++i) {
      const Peak& p = ax[a]->peaks[i];
      if (fabsf(p.freqHz - f) <= tol && (!found || p.amp > out->amp)) { *out = p; found = true; }
    }
  }
  return found;
}

// Strongest peak-list line of one axis between 0.2X and 0.8X (velocity,
// mm/s; 0 if none); *order receives its order.
float axisSubsyncLine(const AxisFeatures& a, float speedHz, float* order) {
  float best = 0.0f;
  const uint8_t n = a.peakCount > MM_MAX_PEAKS ? MM_MAX_PEAKS : a.peakCount;
  for (uint8_t i = 0; i < n; ++i) {
    const float r = a.peaks[i].freqHz / speedHz;
    if (r >= 0.2f && r <= 0.8f && a.peaks[i].amp > best) {
      best = a.peaks[i].amp;
      if (order) *order = r;
    }
  }
  return best;
}

// Strongest sub-synchronous line of the radial axes (R, R2).
float subsyncLine(const Ctx& c, float* order) {
  if (!c.v || !c.speedOk) return 0.0f;
  float o1 = NAN, o2 = NAN;
  const float l1 = axisSubsyncLine(*c.R, c.speedHz, &o1);
  const float l2 = c.R2 ? axisSubsyncLine(*c.R2, c.speedHz, &o2) : 0.0f;
  if (order) *order = (l2 > l1) ? o2 : o1;
  return maxf(l1, l2);
}

bool micLine(const AcousticResult& m, float f, float tol, Peak* out) {
  bool found = false;
  const uint8_t n = m.peakCount > MM_MAX_PEAKS ? MM_MAX_PEAKS : m.peakCount;
  for (uint8_t i = 0; i < n; ++i) {
    const Peak& p = m.peaks[i];
    if (fabsf(p.freqHz - f) <= tol && (!found || p.amp > out->amp)) { *out = p; found = true; }
  }
  return found;
}

const char* stageText(int stage) {
  switch (stage) {
    case 2: return "stage 2 (early)";
    case 3: return "stage 3";
    default: return "stage 4 (late)";
  }
}

// ======================================================== individual rules ==
// Each rule returns false when the fault cannot be assessed (missing sensor or
// configuration) and otherwise fills `o` (o.conf may be 0).

// ---- UNBALANCE: 1X radial dominant, harmonics < 15 % of 1X (SKF CM5003) ----
bool ruleUnbalance(const Ctx& c, Cand& o) {
  if (!c.v || !c.speedOk || !fin(c.r1) || !(c.velR > 0.0f)) return false;
  const float share = c.r1 / c.velR;
  // Largest other line relative to 1X: harmonics 2X..5X (vane pass excluded),
  // the half orders 0.5X/1.5X/2.5X and the strongest 0.2-0.8X line.  "1X with
  // very little else" is the unbalance pattern; strong half orders point to
  // rub / looseness and a sub-synchronous line to whirl or belts instead.
  float hmax = subsyncLine(c, nullptr);
  for (uint8_t k = ORD_0_5X; k <= ORD_5X; ++k) {
    if (k == ORD_1X) continue;
    if (c.cfg->blades && fabsf(ORDER_VALUES[k] - (float)c.cfg->blades) < 0.01f) continue;  // vane pass
    const float h = ord(c.R, k);
    if (fin(h) && h > hmax) hmax = h;
  }
  const float hr = hmax / maxf(c.r1, 1e-6f);
  const float e1 = ramp(share, 0.5f, 0.8f);
  const float e2 = 1.0f - ramp(hr, 0.15f, 0.5f);
  // axial 1X comparable to radial points to bent shaft / angular misalignment
  // (or an overhung rotor) rather than plain unbalance: key evidence, not
  // support.  Unbalance keeps the axial 1X below ~50 % of the radial (SKF):
  // at 70 % only 0.4 of the evidence is left (overhung rotors remain possible).
  const float eAx = c.A ? 1.0f - 0.8f * ramp(ratio(ord(c.A, ORD_1X), c.r1), 0.35f, 0.8f) : 1.0f;
  WMean s;
  if (c.R2) {
    const float o2 = ord(c.R2, ORD_1X);
    if (fin(o2)) s.add(ramp(minf(o2, c.r1) / maxf(maxf(o2, c.r1), 1e-6f), 0.2f, 0.5f), 0.5f);
  }
  s.add(1.0f - ramp(c.R->crest, 5.0f, 8.0f), 0.5f);                   // no impacting
  const float pattern = e1 * (0.4f + 0.6f * e2) * eAx * (0.6f + 0.4f * s.get(0.7f));
  o.conf = vibConf(c, pattern, true);
  const float amp = maxf(c.r1, fin(ord(c.R2, ORD_1X)) ? ord(c.R2, ORD_1X) : 0.0f);
  o.sev = finishSev(c, velSev(c, amp), o.conf, true);
  o.sensors = bit(c.vSensor);
  snprintf(o.ev, sizeof o.ev, "1X %.2fmm/s=%d%% of overall, 2X %d%%, harm max %d%%",
           (double)c.r1, pct(share), pct(ratio(ord(c.R, ORD_2X), c.r1)), pct(hr));
  return true;
}

// ---- MISALIGNMENT: radial 2X/1X (parallel), axial 1X/2X (angular) ----------
bool ruleMisalignment(const Ctx& c, Cand& o) {
  if (!c.v || !c.speedOk || !fin(c.r1) || !fin(ord(c.R, ORD_2X))) return false;
  const float r2x = ord(c.R, ORD_2X);
  float q = r2x / maxf(c.r1, 1e-6f);
  if (c.R2 && fin(ord(c.R2, ORD_1X)) && fin(ord(c.R2, ORD_2X)))
    q = maxf(q, ord(c.R2, ORD_2X) / maxf(ord(c.R2, ORD_1X), 1e-6f));
  const float eRad = ramp(q, 0.4f, 1.0f);       // SKF: >= 50 % likely; 2X >= 1X is unambiguous
  const float e3 = ramp(ratio(ord(c.R, ORD_3X), c.r1), 0.2f, 0.5f);
  float eAng = 0.0f, aRat = NAN, a1 = NAN, a2 = NAN;
  if (c.A) {
    a1 = ord(c.A, ORD_1X);
    a2 = ord(c.A, ORD_2X);
    const float am = maxf(fin(a1) ? a1 : 0.0f, fin(a2) ? a2 : 0.0f);
    aRat = am / maxf(maxf(c.r1, r2x), 1e-6f);
    // axial above ~50 % of the radial is the angular sign (SKF); full at 60 %
    const float eAx = ramp(aRat, 0.25f, 0.6f);
    eAng = eAx * (0.6f + 0.4f * ramp(ratio(a2, a1), 0.3f, 0.8f));     // with axial 2X
  }
  // Each type has its own support: 3X for parallel (offset) misalignment, a
  // raised radial 2X for angular (the coupling bends the shaft twice per
  // revolution); an angular case rarely shows 3X.
  const float pPar = eRad * (0.75f + 0.25f * e3);
  const float pAng = eAng * (0.75f + 0.25f * ramp(q, 0.2f, 0.6f));
  const float pattern = maxf(pPar, pAng);
  o.conf = vibConf(c, pattern, true);
  const float amp = maxf(sqrtf(sq0(r2x) + sq0(ord(c.R, ORD_3X))), sqrtf(sq0(a1) + sq0(a2)));
  uint8_t sev = velSev(c, amp);
  if (q >= 1.5f && c.g >= 0.5f && sev < SEV_WATCH) sev = SEV_WATCH;  // "severe" ratio tier
  o.sev = finishSev(c, sev, o.conf, true);
  o.sensors = bit(c.vSensor);
  const char* tier = (q >= 1.5f) ? "severe" : (q >= 0.5f ? "coupling dmg likely" : "ok");
  if (c.A)
    snprintf(o.ev, sizeof o.ev, "2X/1X %d%% (%s), axial %d%% of radial: %s",
             pct(q), tier, pct(aRat), (pAng > pPar) ? "angular" : "parallel");
  else
    snprintf(o.ev, sizeof o.ev, "2X/1X %d%% (%s), 3X %d%%; axial unknown",
             pct(q), tier, pct(ratio(ord(c.R, ORD_3X), c.r1)));
  return true;
}

// ---- BENT SHAFT: axial 1X comparable to radial 1X, axial 2X < 1X ----------
bool ruleBentShaft(const Ctx& c, Cand& o) {
  if (!c.v || !c.speedOk || !c.A || !fin(c.r1) || !fin(ord(c.A, ORD_1X))) return false;
  const float a1 = ord(c.A, ORD_1X);
  const float rA = a1 / maxf(c.r1, 1e-6f);
  const float e1 = ramp(rA, 0.5f, 0.75f) * (1.0f - 0.4f * ramp(rA, 1.2f, 2.0f));
  const float a21 = ratio(ord(c.A, ORD_2X), a1);
  const float e2 = 1.0f - 0.7f * ramp(a21, 0.4f, 0.8f);   // strong axial 2X -> angular misalignment
  const float e3 = ramp(maxf(c.r1, a1) / maxf(maxf(c.velR, c.A->velRms), 1e-6f), 0.4f, 0.7f);
  const float pattern = e1 * e2 * (0.6f + 0.4f * e3);
  // Without a phase reference bent shaft and angular misalignment look alike:
  // the confidence is capped at 75 %.
  o.conf = vibConf(c, pattern, true) * 0.75f;
  o.sev = finishSev(c, velSev(c, maxf(a1, c.r1)), o.conf, true);
  o.sensors = bit(c.vSensor);
  snprintf(o.ev, sizeof o.ev, "axial 1X %d%% of radial, A2X %d%% of A1X; needs phase",
           pct(rA), pct(a21));
  return true;
}

// ---- LOOSENESS: >= 3 multiples 2X..10X > 20 % of 1X, half-orders (SKF) ------
bool ruleLooseness(const Ctx& c, Cand& o) {
  if (!c.v || !c.speedOk || !fin(c.r1)) return false;
  const float floorV = fin(c.R->noiseFloorVel) ? c.R->noiseFloorVel : 0.0f;
  const float thr = maxf(0.2f * c.r1, 3.0f * floorV);
  const float thrHalf = maxf(0.15f * c.r1, 3.0f * floorV);
  uint8_t count = 0, half = 0;
  float s2 = sq0(c.r1);
  for (uint8_t k = ORD_2X; k <= ORD_10X; ++k) {
    const float a = ord(c.R, k);
    if (!fin(a)) continue;
    s2 += a * a;
    if (c.cfg->blades && fabsf(ORDER_VALUES[k] - (float)c.cfg->blades) < 0.01f) continue;
    if (k == ORD_2_5X) { if (a > thrHalf) ++half; continue; }
    if (a > thr) ++count;
  }
  const uint8_t kLow[2] = { ORD_0_5X, ORD_1_5X };
  for (uint8_t j = 0; j < 2; ++j) {
    const float a = ord(c.R, kLow[j]);
    if (!fin(a)) continue;
    s2 += a * a;
    if (a > thrHalf) ++half;
  }
  const float key = clamp01(ramp((float)count, 1.5f, 3.5f) + 0.5f * ramp((float)half, 0.5f, 2.0f));
  WMean s;
  s.add(maxf(ramp(c.R->crest, 5.0f, 8.0f), ramp(c.R->kurtosis, 4.0f, 8.0f)), 0.5f);  // impacting
  s.add(ramp(c.floorFrac, 0.3f, 0.6f), 0.5f);                                       // raised floor
  float pattern = key * (0.75f + 0.25f * s.get(0.3f));
  o.sensors = bit(c.vSensor);
  // Mic rattle support: impacts once per revolution show as a 1X line in the
  // acoustic envelope, or as an impulsive (high kurtosis) sound.
  float rattle = 0.0f;
  for (uint8_t i = 0; i < c.nMic; ++i) {
    const AcousticResult& m = *c.mic[i];
    const float r = maxf(m.env.valid ? ramp(m.env.syncSnrDb, 6.0f, 15.0f) : 0.0f,
                         ramp(m.kurtosis, 4.0f, 8.0f)) * c.micTrust[i];
    if (r > rattle) rattle = r;
    if (r > 0.3f && key > 0.3f) o.sensors |= bit(c.micSensor[i]);
  }
  if (rattle > 0.3f && key > 0.3f) pattern = clamp01(pattern + 0.15f * rattle);
  o.conf = vibConf(c, pattern, true);
  o.sev = finishSev(c, velSev(c, sqrtf(s2)), o.conf, true);
  snprintf(o.ev, sizeof o.ev, "%u multiples >20%% of 1X, %u half-orders%s%s",
           (unsigned)count, (unsigned)half, half ? " (type C: fits)" : "",
           (rattle > 0.3f && key > 0.3f) ? ", mic rattle" : "");
  return true;
}

// ---- rolling-element bearing defects (geometry known) ----------------------
float bearingEvidence(float snr, uint8_t harm) {
  // Fundamental (+ harmonics), or >= 3..4 harmonics without the fundamental
  // (SKF CM5003 p.15).  Calibrated against noise: a Rayleigh-distributed
  // envelope bin exceeds k x its median with p = 2^-(k^2), i.e. +6 dB with
  // p ~ 6 %, +8 dB ~ 1.3 %, +12 dB ~ 2e-5.  Every capture probes 4 defects x 4
  // harmonics x 2 sensors (+ a +/-2 % search window), so the onset is 8 dB and
  // full evidence 14 dB.  Harmonics are counted at exact multiples of the
  // line found (+6 dB in a ~3-bin window: p ~ 18 % each), so a full count of
  // 4 still happens by chance in ~0.1-0.3 % of noise spectra per defect -
  // about as often as a single 11 dB line - and is weighted like one (0.6);
  // a count of 3 (~4 %) is weak.  The Monte-Carlo test (healthy machines)
  // showed 0.75 x ramp(h, 2, 4) raising WATCH findings on noise.
  const float a = ramp(snr, 8.0f, 14.0f) * (0.8f + 0.2f * ramp((float)harm, 1.0f, 3.0f));
  const float b = 0.6f * ramp((float)harm, 2.5f, 4.0f);
  return maxf(a, b);
}

const char* const kBrgLabel[BD_COUNT] = { "BPFO", "BPFI", "2xBSF", "FTF" };

struct BrgEval {
  bool ok;            // assessable (geometry + speed + an envelope)
  bool vEnv;          // accelerometer envelope available for this defect
  float fd;           // defect frequency (Hz)
  float eA, eM;       // accelerometer / microphone evidence
  float snrA, snrM;
  uint8_t harmA, harmM;
  int8_t mic;         // index into Ctx::mic of the microphone used (-1 none)
  bool line;          // defect line visible in the velocity spectrum
  float fused;        // final evidence 0..1
};

// Defect line from an envelope LINE LIST (the strongest 4 lines) when the
// analyzer had no speed for its own defect search: the App shares the ADXL
// speed with the microphones only above 50 % confidence, but a weak 1X on a
// quiet machine gives 0.4 at 3200 Hz while the mic envelope carries a clear
// BPFO series.  snr = prominence of the listed line within the slip window
// (0 if none is listed), harm = listed lines at exact multiples of it,
// side = mean prominence of listed lines at +/-1X (NAN if none).
// false if the frequency is not resolvable in that envelope.
bool envListDefect(const EnvelopeFeatures& e, float fd, float speedHz, float* snr, uint8_t* harm,
                   float* side) {
  *snr = NAN; *harm = 0; *side = NAN;
  if (!e.valid || !(e.df > 0.0f) || !(fd >= 4.0f * e.df) || !(fd <= 0.4f * e.fs)) return false;
  const uint8_t n = e.peakCount > 4 ? 4 : e.peakCount;
  int best = -1;
  for (uint8_t i = 0; i < n; ++i)
    if (fabsf(e.peaks[i].freqHz - fd) <= 0.02f * fd + 1.5f * e.df &&
        (best < 0 || e.peaks[i].prominenceDb > e.peaks[best].prominenceDb)) best = i;
  *snr = 0.0f;
  if (best < 0) return true;
  const float f1 = e.peaks[best].freqHz;
  *snr = e.peaks[best].prominenceDb;
  uint8_t h = 1;
  float ss = 0.0f;
  uint8_t ns = 0;
  for (uint8_t i = 0; i < n; ++i) {
    if ((int)i == best) continue;
    const float f = e.peaks[i].freqHz;
    for (int k = 2; k <= 4; ++k)
      if (fabsf(f - (float)k * f1) <= maxf(1.5f * e.df, 0.005f * (float)k * f1)) { ++h; break; }
    if (speedHz > 0.0f && fabsf(fabsf(f - f1) - speedHz) <= maxf(1.5f * e.df, 0.01f * f)) {
      ss += e.peaks[i].prominenceDb;
      ++ns;
    }
  }
  *harm = h;
  if (ns) *side = ss / (float)ns;
  return true;
}

// Evaluates the four defects together so that one strong defect does not make
// the others light up through its harmonics and sidebands.
void evalBearings(const Ctx& c, BrgEval be[BD_COUNT]) {
  memset(be, 0, sizeof(BrgEval) * BD_COUNT);
  if (!c.cfg->bearingValid || !c.speedOk) return;
  for (uint8_t d = 0; d < BD_COUNT; ++d) {
    BrgEval& b = be[d];
    b.mic = -1;
    b.snrA = b.snrM = NAN;
    b.vEnv = c.v && c.v->env.valid && fin(c.v->env.defectSnrDb[d]);
    b.fd = ((d == BD_BSF) ? 2.0f : 1.0f) * c.cfg->bearingOrders[d] * c.speedHz;
    // per mic: the analyzer's own defect search, else its envelope line list
    float mSnr[2] = {NAN, NAN}, mSide[2] = {NAN, NAN};
    uint8_t mHarm[2] = {0, 0};
    bool mEnv = false;
    for (uint8_t i = 0; i < c.nMic; ++i) {
      const EnvelopeFeatures& e = c.mic[i]->env;
      if (!e.valid) continue;
      if (fin(e.defectSnrDb[d])) {
        mSnr[i] = e.defectSnrDb[d];
        mHarm[i] = e.defectHarmonics[d];
        mSide[i] = e.innerSidebandDb;
      } else if (!envListDefect(e, b.fd, c.speedHz, &mSnr[i], &mHarm[i], &mSide[i])) {
        continue;
      }
      mEnv = true;
    }
    if (!b.vEnv && !mEnv) continue;
    b.ok = true;
    if (b.vEnv) {
      const EnvelopeFeatures& e = c.v->env;
      b.snrA = e.defectSnrDb[d];
      b.harmA = e.defectHarmonics[d];
      b.eA = bearingEvidence(b.snrA, b.harmA);
      if (d == BD_BPFI) b.eA = clamp01(b.eA * (0.8f + 0.4f * ramp(e.innerSidebandDb, 3.0f, 10.0f)));
      // The ADXL envelope band sits at the bottom of the bearing resonances
      // (I2C bandwidth); the IMU is inside the enclosure.
      b.eA *= c.vQual * ((c.vSensor == SENSOR_ADXL) ? 0.9f : 0.6f);
    }
    for (uint8_t i = 0; i < c.nMic; ++i) {
      if (!fin(mSnr[i])) continue;
      float ev = bearingEvidence(mSnr[i], mHarm[i]);
      if (d == BD_BPFI) ev = clamp01(ev * (0.8f + 0.4f * ramp(mSide[i], 3.0f, 10.0f)));
      ev *= c.micTrust[i];
      if (b.mic < 0 || ev > b.eM) {
        b.eM = ev;
        b.snrM = mSnr[i];
        b.harmM = mHarm[i];
        b.mic = (int8_t)i;
      }
    }
    b.fused = fuse(b.eA, b.eM, 0.3f);
  }
  // A weaker defect whose frequency coincides with a harmonic (or a +/-1X,
  // +/-2X sideband of a harmonic) of the strongest one is most likely leakage.
  int best = -1;
  for (uint8_t d = 0; d < BD_COUNT; ++d)
    if (be[d].ok && (best < 0 || be[d].fused > be[best].fused)) best = d;
  if (best >= 0 && be[best].fused >= 0.4f) {
    const float fb = be[best].fd;
    for (uint8_t d = 0; d < BD_COUNT; ++d) {
      if (!be[d].ok || (int)d == best || be[d].fused >= 0.8f * be[best].fused) continue;
      bool coincide = false;
      for (int k = 1; k <= 4 && !coincide; ++k)
        for (int m = -2; m <= 2 && !coincide; ++m)
          coincide = fabsf(be[d].fd - ((float)k * fb + (float)m * c.speedHz)) <= 0.03f * be[d].fd;
      if (coincide) be[d].fused *= 0.4f;
    }
  }
  for (uint8_t d = 0; d < BD_COUNT; ++d) {
    BrgEval& b = be[d];
    if (!b.ok) continue;
    // Stage 3: the defect line (or 2x) also stands out in the velocity
    // spectrum.  Only checked when the envelope already shows the defect -
    // random lines of the peak list coincide with some defect too often.
    if (c.v && b.fused >= 0.35f) {
      for (int k = 1; k <= 2 && !b.line; ++k) {
        Peak p;
        const float f = b.fd * (float)k;
        b.line = vibLine(c, f, 0.01f * f + c.v->df, &p) && p.prominenceDb >= 12.0f;
      }
      if (b.line) b.fused = clamp01(b.fused + 0.1f);
    }
    // The cage line (~0.4X, ~10 Hz) is less specific (belts, whirl) and sits
    // where the envelope floor rises towards DC: without harmonics it counts
    // little (0.55), with 3 harmonics as before (0.8).
    if (d == BD_FTF) b.fused *= 0.55f + 0.25f * ramp((float)maxf(b.harmA, b.harmM), 1.0f, 3.0f);
  }
}

bool ruleBearing(const Ctx& c, const BrgEval be[BD_COUNT], uint8_t d, Cand& o) {
  const BrgEval& b = be[d];
  if (!b.ok) return false;
  // A defect line found at the predicted multiple of the estimated 1X, with
  // harmonics at exact multiples of it, is itself evidence that the speed is
  // right (a wrong 1X puts the defect frequency elsewhere; by chance a +10 dB
  // line with 2 tight harmonics happens in < 0.1 % of noise spectra).  So the
  // speed factor is raised towards 1 by that corroboration instead of scaling
  // a clear defect down because the 1X line itself was weak.
  const float corr = maxf(ramp(b.snrA, 10.0f, 20.0f) * ramp((float)b.harmA, 1.0f, 3.0f),
                          ramp(b.snrM, 10.0f, 20.0f) * ramp((float)b.harmM, 1.0f, 3.0f));
  o.conf = clamp01(b.fused * (c.speedF + (1.0f - c.speedF) * corr));
  const uint8_t harm = b.harmA > b.harmM ? b.harmA : b.harmM;
  // stage 3 from harmonics only with a clear fundamental: a count of 3-4
  // next to an 7-11 dB line is what noise produces now and then
  const float snrBest = maxf(fin(b.snrA) ? b.snrA : -99.0f, fin(b.snrM) ? b.snrM : -99.0f);
  int stage = 2;
  if (b.line || (harm >= 3 && snrBest >= 12.0f) ||
      (d == BD_BPFI && b.fused >= 0.35f && b.vEnv && c.v->env.innerSidebandDb >= 6.0f)) stage = 3;
  const bool hfHigh = c.v && fin(c.R->hfRms) && c.R->hfRms >= c.accAlarm;
  if (stage == 3 && (ramp(c.floorFrac, 0.3f, 0.6f) >= 0.7f || hfHigh)) stage = 4;
  uint8_t sev = (stage == 2) ? SEV_WATCH : (stage == 3 ? SEV_WARNING : SEV_ALARM);
  if (c.v && fin(c.R->hfRms) && c.R->hfRms >= c.accWarn && sev < SEV_WARNING) sev = SEV_WARNING;
  o.sev = finishSev(c, sev, o.conf, false);
  o.sensors = 0;
  if (b.eA > 0.0f) o.sensors |= bit(c.vSensor);
  if (b.mic >= 0 && b.eM > 0.0f) o.sensors |= bit(c.micSensor[b.mic]);
  if (!o.sensors) o.sensors = b.vEnv ? bit(c.vSensor) : bit(c.micSensor[b.mic >= 0 ? b.mic : 0]);

  char a[32] = "", m[32] = "";
  if (b.vEnv) snprintf(a, sizeof a, " env %ddB x%u", idb(b.snrA), (unsigned)b.harmA);
  if (b.mic >= 0) snprintf(m, sizeof m, ", mic %ddB x%u", idb(b.snrM), (unsigned)b.harmM);
  snprintf(o.ev, sizeof o.ev, "%s %.0fHz%s%s%s; %s", kBrgLabel[d], (double)b.fd, a, m,
           b.line ? ", in spectrum" : "", stageText(stage));
  return true;
}

// Generic bearing-defect line series in an envelope spectrum (no geometry
// needed): the strongest listed envelope line that is not a shaft order
// (rattle and rub modulate at k x 1X), not below 1.5X (cage / belts), not a
// mains multiple, and that brings its 2nd harmonic or both +/-1X sidebands
// (the inner-race load zone) along.  Impacts at a non-synchronous rate with
// harmonics are the classic bearing signature (B&K BO0210); a single line is
// weak evidence - the strongest of ~1000 noise bins reaches 10 dB by chance.
// With a configured bearing, lines at 1x/2x a defect frequency are left to
// the specific defect rules (no double counting of the same impacts).
float envSeries(const EnvelopeFeatures& e, float speedHz, const AnalysisConfig& cfg, float* fOut) {
  const float lineHz = cfg.lineHz;
  if (!e.valid || !(e.df > 0.0f)) return 0.0f;
  float best = 0.0f;
  const uint8_t n = e.peakCount > 4 ? 4 : e.peakCount;
  for (uint8_t i = 0; i < n; ++i) {
    const float f = e.peaks[i].freqHz;
    if (!(f > 0.0f)) continue;
    if (speedHz > 0.0f) {
      const float r = f / speedHz, k = floorf(r + 0.5f);
      if (r < 1.5f || fabsf(r - k) < 0.04f) continue;
    }
    bool mains = false;
    for (int m = 1; m <= 4 && !mains; ++m) mains = fabsf(f - (float)m * lineHz) <= maxf(2.0f * e.df, 0.01f * f);
    if (mains) continue;
    bool known = false;
    if (cfg.bearingValid && speedHz > 0.0f)
      for (uint8_t d = 0; d < BD_COUNT && !known; ++d)
        for (int k = 1; k <= 2 && !known; ++k) {
          const float fd = (float)k * ((d == BD_BSF) ? 2.0f : 1.0f) * cfg.bearingOrders[d] * speedHz;
          known = fabsf(f - fd) <= 0.03f * fd + 1.5f * e.df;
        }
    if (known) continue;
    // partner: the 2nd harmonic, or BOTH +/-1X sidebands.  One sideband-like
    // neighbour is not enough: a strong shaft tone inside the envelope band
    // leaves a shelf in the envelope spectrum (tone x noise) whose edge looks
    // like a line, often with a second edge 1X away (healthy pump, vane pass).
    bool harm2 = false, sbLo = false, sbHi = false;
    for (uint8_t j = 0; j < n; ++j) {
      if (j == i) continue;
      const float g = e.peaks[j].freqHz;
      harm2 = harm2 || fabsf(g - 2.0f * f) <= maxf(2.0f * e.df, 0.015f * f);
      if (speedHz > 0.0f) {
        const float tol = maxf(2.0f * e.df, 0.03f * speedHz);
        sbLo = sbLo || fabsf(g - (f - speedHz)) <= tol;
        sbHi = sbHi || fabsf(g - (f + speedHz)) <= tol;
      }
    }
    const bool series = harm2 || (sbLo && sbHi);
    const float ev = ramp(e.peaks[i].prominenceDb, 10.0f, 18.0f) * (series ? 1.0f : 0.4f);
    if (ev > best) { best = ev; if (fOut) *fOut = f; }
  }
  return (speedHz > 0.0f) ? best : 0.6f * best;    // unknown speed: could be a shaft order
}

// ---- BEARING WEAR / LUBRICATION: generic impulsiveness + HF energy ----------
bool ruleBearingWear(const Ctx& c, Cand& o) {
  if (!c.v && !c.nMic) return false;
  float eV = 0.0f, eM = 0.0f;
  int8_t micUsed = -1;
  // non-synchronous envelope line series from either sensor
  const float spd = c.speedOk ? c.speedHz : NAN;
  float lV = 0.0f, lM = 0.0f, fLV = NAN, fLM = NAN;
  int8_t lMic = -1;
  if (c.v && c.v->env.valid)
    lV = envSeries(c.v->env, spd, *c.cfg, &fLV) * c.vQual * ((c.vSensor == SENSOR_ADXL) ? 0.9f : 0.6f);
  for (uint8_t i = 0; i < c.nMic; ++i) {
    float f = NAN;
    const float e = envSeries(c.mic[i]->env, spd, *c.cfg, &f) * c.micTrust[i];
    if (e > lM) { lM = e; fLM = f; lMic = (int8_t)i; }
  }
  const float eL = fuse(lV, lM, 0.3f);
  if (c.v) {
    WMean s;
    s.add(ramp(c.R->kurtosis, 3.5f, 8.0f), 0.30f);
    s.add(ramp(c.R->crest, 5.0f, 8.0f), 0.15f);
    s.add(ramp(c.R->hfRms, 0.3f * c.accWarn, c.accWarn), 0.25f);
    if (c.speedOk) s.add(ramp(ratio(c.R->nonSyncVel, c.velR), 0.3f, 0.6f), 0.15f);
    if (c.v->env.valid) s.add(ramp(c.v->env.bandKurtosis, 4.0f, 10.0f), 0.15f);
    eV = s.get(0.0f) * c.vQual * c.vTrust;
  }
  for (uint8_t i = 0; i < c.nMic; ++i) {
    const AcousticResult& m = *c.mic[i];
    WMean s;
    s.add(ramp(m.kurtosis, 4.0f, 10.0f), 0.4f);
    if (m.env.valid) s.add(ramp(m.env.bandKurtosis, 4.0f, 10.0f), 0.4f);
    s.add(ramp(m.hfRatioDb, -12.0f, -3.0f), 0.2f);
    const float e = s.get(0.0f) * c.micTrust[i] * 0.8f;     // sound is supporting evidence
    if (e > eM) { eM = e; micUsed = (int8_t)i; }
  }
  // the line series is key evidence on its own (periodic impacts), the
  // statistics (kurtosis, crest, HF, band kurtosis) support or replace it
  o.conf = fuse(fuse(eV, eM, 0.25f), eL, 0.25f);
  uint8_t sev = SEV_INFO;
  if (c.v) {
    if (fin(c.R->kurtosis) && c.R->kurtosis >= c.kurtWarn) sev = SEV_WATCH;
    if (fin(c.R->crest) && c.R->crest >= c.crestWarn) sev = SEV_WATCH;
    if (fin(c.R->hfRms) && c.R->hfRms >= c.accWarn) sev = SEV_WARNING;
    if (fin(c.R->hfRms) && c.R->hfRms >= c.accAlarm) sev = SEV_ALARM;
  } else if (eM > 0.5f) {
    sev = SEV_WATCH;
  }
  if (eL >= 0.5f && sev < SEV_WATCH) sev = SEV_WATCH;   // stage 2: envelope lines only
  o.sev = finishSev(c, sev, o.conf, false);
  o.sensors = 0;
  if (eV > 0.0f || lV > 0.0f) o.sensors |= bit(c.vSensor);
  if (micUsed >= 0 && eM > 0.0f) o.sensors |= bit(c.micSensor[micUsed]);
  if (lMic >= 0 && lM > 0.0f) o.sensors |= bit(c.micSensor[lMic]);
  if (eL >= maxf(eV, eM) && eL > 0.0f) {
    const float fl = (lV >= lM) ? fLV : fLM;
    snprintf(o.ev, sizeof o.ev, "env line %.0fHz=%.2fX (%s), non-sync: set bearing for type",
             (double)fl, (double)(c.speedOk ? fl / c.speedHz : NAN),
             (lV > 0.0f && lM > 0.0f) ? "accel+mic" : (lV > lM ? "accel" : "mic"));
  } else if (c.v && micUsed >= 0)
    snprintf(o.ev, sizeof o.ev, "kurt %.1f crest %.1f HF %.3fg; mic kurt %.1f",
             (double)c.R->kurtosis, (double)c.R->crest, (double)c.R->hfRms,
             (double)c.mic[micUsed]->kurtosis);
  else if (c.v)
    snprintf(o.ev, sizeof o.ev, "kurt %.1f crest %.1f HF %.3fg env-kurt %.1f",
             (double)c.R->kurtosis, (double)c.R->crest, (double)c.R->hfRms,
             (double)(c.v->env.valid ? c.v->env.bandKurtosis : NAN));
  else {
    const AcousticResult& m = *c.mic[micUsed >= 0 ? micUsed : 0];
    snprintf(o.ev, sizeof o.ev, "mic kurt %.1f env-kurt %.1f HF %ddB (no accel)",
             (double)m.kurtosis, (double)m.env.bandKurtosis, idb(m.hfRatioDb));
  }
  return true;
}

// ---- GEAR MESH: GMF = teeth x 1X, +/-1X sidebands ---------------------------
bool ruleGearMesh(const Ctx& c, Cand& o) {
  const uint16_t teeth = c.cfg->gearTeeth;
  if (!teeth || !c.speedOk) return false;
  const float gmf = (float)teeth * c.speedHz;
  const bool vibPath = c.v && gmf <= 0.95f * c.v->fmaxHz;
  bool micPath = false;
  for (uint8_t i = 0; i < c.nMic; ++i) if (gmf <= 0.45f * c.mic[i]->fs) micPath = true;
  if (!vibPath && !micPath) return false;

  float eV = 0.0f, eM = 0.0f, ampV = NAN, prom = NAN;
  unsigned sbV = 0, sbM = 0;
  int8_t micUsed = -1;
  if (vibPath) {
    Peak p;
    const float tol = 0.015f * gmf + 1.5f * c.v->df;
    if (vibLine(c, gmf, tol, &p)) {
      ampV = p.amp;
      prom = p.prominenceDb;
      const float sbTol = minf(tol, 0.4f * c.speedHz);
      for (int s = -2; s <= 2; ++s) {
        Peak q;
        if (s && vibLine(c, gmf + (float)s * c.speedHz, sbTol, &q)) ++sbV;
      }
      Peak h;
      const float harm2 = (2.0f * gmf <= 0.95f * c.v->fmaxHz && vibLine(c, 2.0f * gmf, 2.0f * tol, &h)) ? 0.1f : 0.0f;
      eV = ramp(p.prominenceDb, 6.0f, 20.0f) *
           (0.35f + 0.65f * maxf(ramp((float)sbV, 0.0f, 2.0f), ramp(ratio(ampV, c.velR), 0.3f, 0.8f)));
      eV = clamp01(eV + harm2) * c.vQual * c.vTrust * (0.5f + 0.5f * c.g);
    }
  }
  for (uint8_t i = 0; i < c.nMic; ++i) {
    const AcousticResult& m = *c.mic[i];
    if (gmf > 0.45f * m.fs) continue;
    Peak p, p2;
    const float tol = 0.015f * gmf + 1.5f * m.df;
    bool ok = micLine(m, gmf, tol, &p);
    const bool has2 = 2.0f * gmf <= 0.45f * m.fs && micLine(m, 2.0f * gmf, 2.0f * tol, &p2);
    if (!ok && has2) { p = p2; ok = true; }        // whine at 2xGMF only
    if (!ok) continue;
    const float harm2 = (has2 && p.freqHz < 1.5f * gmf) ? 0.1f : 0.0f;   // GMF and 2xGMF both tonal
    unsigned sb = 0;
    const float sbTol = minf(tol, 0.4f * c.speedHz);
    for (int s = -2; s <= 2; ++s) {
      Peak q;
      if (s && micLine(m, p.freqHz + (float)s * c.speedHz, sbTol, &q)) ++sb;
    }
    // a whine 20 dB over the local floor next to the housing is pronounced;
    // the shaft-rate sidebands (modulation: wear, eccentricity) are the key
    const float e = clamp01(ramp(p.prominenceDb, 8.0f, 20.0f) * (0.35f + 0.65f * ramp((float)sb, 0.0f, 2.0f)) +
                            harm2) * c.micTrust[i];
    if (e > eM) { eM = e; sbM = sb; micUsed = (int8_t)i; if (!fin(prom)) prom = p.prominenceDb; }
  }
  // Sidebands at exactly +/-1X, +/-2X around a line at teeth x 1X confirm
  // the speed estimate itself (as a bearing line series does): the speed
  // factor is raised towards 1 by that comb.
  const float corr = ramp((float)(sbV > sbM ? sbV : sbM), 1.0f, 3.0f);
  o.conf = clamp01(fuse(eV, eM, 0.25f) * (c.speedF + (1.0f - c.speedF) * corr));
  uint8_t sev = SEV_INFO;
  if (eV > 0.0f) sev = velSev(c, ampV);
  else if (eM > 0.0f) sev = (sbM >= 2 && o.conf >= 0.7f) ? SEV_WARNING : SEV_WATCH;
  o.sev = finishSev(c, sev, o.conf, eV > 0.0f);
  o.sensors = 0;
  if (eV > 0.0f) o.sensors |= bit(c.vSensor);
  if (micUsed >= 0 && eM > 0.0f) o.sensors |= bit(c.micSensor[micUsed]);
  snprintf(o.ev, sizeof o.ev, "GMF %.0fHz (%uT) +%ddB, %u sidebands (%s)", (double)gmf, (unsigned)teeth,
           idb(prom), sbV > sbM ? sbV : sbM,
           (eV > 0.0f && eM > 0.0f) ? "accel+mic" : (eV > 0.0f ? "accel" : (vibPath ? "mic" : "mic, >accel bw")));
  return true;
}

// ---- BLADE / VANE PASS: BPF = blades x 1X high ------------------------------
bool ruleBladePass(const Ctx& c, Cand& o) {
  const uint8_t blades = c.cfg->blades;
  if (!blades || !c.speedOk) return false;
  const float bpf = (float)blades * c.speedHz;
  const bool vibPath = c.v && bpf <= 0.95f * c.v->fmaxHz;
  bool micPath = false;
  for (uint8_t i = 0; i < c.nMic; ++i) if (bpf <= 0.45f * c.mic[i]->fs) micPath = true;
  if (!vibPath && !micPath) return false;
  float eV = 0.0f, eM = 0.0f, amp = NAN;
  int8_t micUsed = -1;
  if (vibPath) {
    for (uint8_t k = ORD_2X; k <= ORD_10X; ++k)
      if (fabsf(ORDER_VALUES[k] - (float)blades) < 0.01f) amp = ord(c.R, k);
    if (!fin(amp)) {
      Peak p;
      if (vibLine(c, bpf, 0.015f * bpf + 1.5f * c.v->df, &p)) amp = p.amp;
    }
    if (fin(amp)) {
      eV = maxf(ramp(ratio(amp, c.velR), 0.35f, 0.7f), 0.8f * ramp(ratio(amp, c.r1), 1.0f, 2.5f));
      eV *= c.vQual * c.vTrust * c.g;
    }
  }
  for (uint8_t i = 0; i < c.nMic; ++i) {
    const AcousticResult& m = *c.mic[i];
    Peak p;
    if (bpf > 0.45f * m.fs || !micLine(m, bpf, 0.015f * bpf + 1.5f * m.df, &p)) continue;
    // a blade-pass tone is normal fan/pump noise: supporting evidence only
    const float e = 0.5f * ramp(p.prominenceDb, 10.0f, 25.0f) * c.micTrust[i];
    if (e > eM) { eM = e; micUsed = (int8_t)i; }
  }
  const float fused = (eV > 0.0f) ? clamp01(eV + ((eV > 0.25f) ? 0.2f * eM : 0.0f)) : 0.6f * eM;
  o.conf = clamp01(fused * c.speedF);
  o.sev = finishSev(c, (eV > 0.0f) ? velSev(c, amp) : (uint8_t)SEV_INFO, o.conf, true);
  o.sensors = 0;
  if (eV > 0.0f) o.sensors |= bit(c.vSensor);
  if (micUsed >= 0 && eM > 0.0f) o.sensors |= bit(c.micSensor[micUsed]);
  if (fin(amp))
    snprintf(o.ev, sizeof o.ev, "BPF %.0fHz (%u blades) %.2fmm/s = %d%% of overall%s", (double)bpf,
             (unsigned)blades, (double)amp, pct(ratio(amp, c.velR)), eM > 0.0f ? ", mic tone" : "");
  else
    snprintf(o.ev, sizeof o.ev, "BPF %.0fHz (%u blades): tone in mic only", (double)bpf, (unsigned)blades);
  return true;
}

// ---- ELECTRICAL: vibration at exactly 2 x line frequency + magnetic hum -----
bool ruleElectrical(const Ctx& c, Cand& o) {
  if (!(c.cfg->lineHz > 0.0f)) return false;
  float lx = NAN;
  if (c.v) {
    const AxisFeatures* ax[2] = { c.R, c.R2 };
    for (int a = 0; a < 2; ++a)
      if (ax[a] && fin(ax[a]->line2xVel) && !(ax[a]->line2xVel <= lx)) lx = ax[a]->line2xVel;
  }
  float hum = NAN;
  int8_t micUsed = -1;
  float eM = 0.0f;
  for (uint8_t i = 0; i < c.nMic; ++i) {
    if (!fin(c.mic[i]->humDb)) continue;
    const float e = ramp(c.mic[i]->humDb, 10.0f, 25.0f) * c.micTrust[i];
    if (micUsed < 0 || e > eM) { eM = e; hum = c.mic[i]->humDb; micUsed = (int8_t)i; }
  }
  if (!fin(lx) && micUsed < 0) return false;
  float eV = 0.0f;
  if (fin(lx)) {
    const float floorV = fin(c.R->noiseFloorVel) ? c.R->noiseFloorVel : 0.0f;
    eV = ramp(ratio(lx, c.velR), 0.15f, 0.45f) * ((lx > 3.0f * floorV) ? 1.0f : 0.3f);
  }
  // hum alone does not make a machine fault (transformers, other motors)
  float fused = (eV > 0.0f) ? clamp01(eV + ((eV > 0.2f) ? 0.3f * eM : 0.0f)) : 0.5f * eM;
  const uint8_t t = c.cfg->machineType;
  const float typeF = (t == MT_MOTOR) ? 1.0f : (t == MT_GEARBOX ? 0.6f : 0.85f);
  const float q = (eV > 0.0f) ? c.vQual * c.vTrust * c.g : 1.0f;
  o.conf = clamp01(fused * typeF * q);
  o.sev = finishSev(c, fin(lx) ? velSev(c, lx) : (uint8_t)SEV_INFO, o.conf, fin(lx));
  o.sensors = 0;
  if (eV > 0.0f) o.sensors |= bit(c.vSensor);
  if (micUsed >= 0 && eM > 0.0f) o.sensors |= bit(c.micSensor[micUsed]);
  if (fin(lx))
    snprintf(o.ev, sizeof o.ev, "2xLF %.0fHz %.2fmm/s=%d%% of overall, hum %+ddB; power-off test",
             (double)(2.0f * c.cfg->lineHz), (double)lx, pct(ratio(lx, c.velR)), idb(hum));
  else
    snprintf(o.ev, sizeof o.ev, "hum at 1x/2x LF %+ddB (mic only); try power-off test", idb(hum));
  return true;
}

// ---- ROTOR BAR: pole-pass sidebands around 1X -------------------------------
bool ruleRotorBar(const Ctx& c, Cand& o) {
  const uint16_t poles = c.cfg->motorPoles;
  if (!poles || !(c.cfg->lineHz > 0.0f) || !c.v || !c.speedOk || !fin(c.r1)) return false;
  const float ns = 2.0f * c.cfg->lineHz / (float)poles;          // synchronous speed, rev/s
  const float slip = (ns - c.speedHz) / ns;
  const float fp = (float)poles * (ns - c.speedHz);               // pole-pass frequency
  o.sensors = bit(c.vSensor);
  if (!(slip > 0.002f) || slip > 0.1f) {                          // not an induction-motor slip
    o.conf = 0.0f;
    o.sev = SEV_INFO;
    snprintf(o.ev, sizeof o.ev, "slip %.1f%% outside 0.2..10%%: check poles/speed", (double)(slip * 100.0f));
    return true;
  }
  if (c.v->df > fp / 3.0f) return false;                          // sidebands not resolvable
  const float tol = maxf(c.v->df, 0.15f * fp);
  Peak lo, hi;
  const bool fl = vibLine(c, c.speedHz - fp, tol, &lo), fh = vibLine(c, c.speedHz + fp, tol, &hi);
  float sb = 0.0f;
  if (fl) sb = lo.amp;
  if (fh && hi.amp > sb) sb = hi.amp;
  const float rdb = (sb > 0.0f) ? 20.0f * log10f(sb / maxf(c.r1, 1e-6f)) : -99.0f;
  const float e = ramp(rdb, -40.0f, -25.0f) * ((fl && fh) ? 1.0f : 0.7f);
  const float typeF = (c.cfg->machineType == MT_MOTOR) ? 1.0f : 0.6f;
  o.conf = vibConf(c, e * typeF, true);
  o.sev = finishSev(c, (rdb > -20.0f && o.conf >= 0.6f) ? SEV_WARNING : SEV_WATCH, o.conf, true);
  snprintf(o.ev, sizeof o.ev, "1X +/-Fp %.2fHz sidebands %ddB re 1X (%s); confirm MCSA",
           (double)fp, idb(rdb), (fl && fh) ? "both" : ((fl || fh) ? "one" : "none"));
  return true;
}

// ---- CAVITATION / FLOW NOISE: broadband HF sound, flat spectrum, no tones ---
bool ruleCavitation(const Ctx& c, Cand& o) {
  float eM = -1.0f;
  int8_t micUsed = -1;
  for (uint8_t i = 0; i < c.nMic; ++i) {
    if (!fin(c.mic[i]->cavitationIndex)) continue;
    const float e = c.mic[i]->cavitationIndex * c.micTrust[i];
    if (e > eM) { eM = e; micUsed = (int8_t)i; }
  }
  if (micUsed < 0) return false;
  float eA = NAN;
  if (c.v) eA = ramp(ratio(c.R->hfRms, c.R->accBandRms), 0.5f, 0.8f);   // accel HF floor
  const uint8_t t = c.cfg->machineType;
  const float typeF = (t == MT_PUMP) ? 1.0f :
                      ((t == MT_COMPRESSOR || t == MT_FAN || t == MT_GENERIC) ? 0.6f : 0.35f);
  const float fused = eM * (fin(eA) ? (0.8f + 0.2f * eA) : 0.85f) * typeF;
  o.conf = clamp01(fused);
  o.sev = finishSev(c, (t == MT_PUMP && o.conf >= 0.7f) ? SEV_WARNING : SEV_WATCH, o.conf, false);
  o.sensors = bit(c.micSensor[micUsed]);
  if (fin(eA) && eA > 0.3f) o.sensors |= bit(c.vSensor);
  const AcousticResult& m = *c.mic[micUsed];
  snprintf(o.ev, sizeof o.ev, "%s: HF noise idx %.2f, flat %.2f, HF %ddB%s",
           (t == MT_PUMP) ? "cavitation" : "flow noise", (double)m.cavitationIndex,
           (double)m.flatness, idb(m.hfRatioDb), (t == MT_PUMP) ? "; check NPSH" : "");
  return true;
}

// ---- RUB / SQUEAL: half-orders + waveform asymmetry + HF tone ---------------
bool ruleRub(const Ctx& c, Cand& o) {
  const bool vib = c.v && c.speedOk && fin(c.r1);
  float eS = 0.0f;
  int8_t micUsed = -1;
  for (uint8_t i = 0; i < c.nMic; ++i) {
    if (!fin(c.mic[i]->squealIndex)) continue;
    const float e = c.mic[i]->squealIndex * c.micTrust[i];
    if (micUsed < 0 || e > eS) { eS = e; micUsed = (int8_t)i; }
  }
  if (!vib && micUsed < 0) return false;
  float eV = 0.0f, h05 = NAN;
  if (vib) {
    h05 = ratio(ord(c.R, ORD_0_5X), c.r1);
    unsigned half = 0;
    const uint8_t kHalf[3] = { ORD_0_5X, ORD_1_5X, ORD_2_5X };
    for (uint8_t j = 0; j < 3; ++j) {
      const float a = ord(c.R, kHalf[j]);
      if (fin(a) && a > 0.15f * c.r1) ++half;
    }
    const float sub = maxf(ramp(h05, 0.1f, 0.35f), 0.8f * ramp((float)half, 1.0f, 3.0f));
    // waveform asymmetry (a truncated orbit) is minor support only: the
    // acceleration skewness of a partial rub is often small
    eV = sub * (0.75f + 0.25f * ramp(fabsf(c.R->skewness), 0.3f, 1.0f)) * c.speedF *
         c.vQual * c.vTrust * c.g;
  }
  // rubs are hard to confirm without an orbit: cap at 85 %
  o.conf = minf(0.85f, fuse(0.8f * eV, 0.8f * eS, 0.3f));
  // WARNING when both sensors see it strongly, or when both contribute and
  // the fused confidence is high (squeal + clear half orders)
  const bool both = (eV > 0.5f && eS > 0.5f) || (o.conf >= 0.7f && eV > 0.25f && eS > 0.25f);
  o.sev = finishSev(c, both ? SEV_WARNING : SEV_WATCH, o.conf, false);
  o.sensors = 0;
  if (eV > 0.0f) o.sensors |= bit(c.vSensor);
  if (micUsed >= 0 && eS > 0.0f) o.sensors |= bit(c.micSensor[micUsed]);
  // the squeal tone: strongest mic line above 1 kHz
  float fSq = NAN;
  if (micUsed >= 0) {
    const AcousticResult& m = *c.mic[micUsed];
    float best = -1e9f;
    for (uint8_t i = 0; i < m.peakCount && i < MM_MAX_PEAKS; ++i)
      if (m.peaks[i].freqHz >= 1000.0f && m.peaks[i].prominenceDb > best) {
        best = m.peaks[i].prominenceDb;
        fSq = m.peaks[i].freqHz;
      }
  }
  if (vib && micUsed >= 0)
    snprintf(o.ev, sizeof o.ev, "0.5X %d%% of 1X, skew %.1f; squeal %.0fHz idx %.2f",
             pct(h05), (double)c.R->skewness, (double)fSq, (double)c.mic[micUsed]->squealIndex);
  else if (vib)
    snprintf(o.ev, sizeof o.ev, "0.5X %d%% of 1X, skew %.1f (no mic for squeal)", pct(h05),
             (double)c.R->skewness);
  else
    snprintf(o.ev, sizeof o.ev, "squeal %.0fHz idx %.2f: rub/belt slip/dry bearing", (double)fSq,
             (double)c.mic[micUsed]->squealIndex);
  return true;
}

// ---- SUB-SYNCHRONOUS 0.2..0.8X: oil whirl (journal bearings), belts, cage ---
// The key is the strongest discrete LINE between 0.2X and 0.8X in the radial
// velocity peak lists (>= 10 dB prominent), not the band RMS subSyncVel: the
// accelerometer noise integrates to velocity as 1/f, so 10..20 Hz of pure
// ADXL345 noise is already ~0.15 mm/s - 30-50 % of a healthy machine's 1X,
// which made the band RMS report "sub-synchronous" on healthy machines.
bool ruleSubsync(const Ctx& c, Cand& o) {
  if (!c.v || !c.speedOk || !fin(c.r1) || !fin(c.R->subSyncVel)) return false;
  float fo = NAN;
  const float ss = subsyncLine(c, &fo);
  float e = 0.0f;
  const AxisFeatures* ax[2] = { c.R, c.R2 };
  for (int a = 0; a < 2; ++a) {                    // the line's share on its own axis
    if (!ax[a]) continue;
    const float l = axisSubsyncLine(*ax[a], c.speedHz, nullptr);
    if (!(l > 0.0f)) continue;
    e = maxf(e, maxf(ramp(ratio(l, ax[a]->velRms), 0.15f, 0.4f),
                     ramp(ratio(l, ax[a]->orders[ORD_1X]), 0.25f, 0.6f)));
  }
  const bool exactHalf = fin(fo) && fabsf(fo - 0.5f) < 0.03f;
  if (exactHalf) e *= 0.5f;                        // exactly 0.5X: looseness / rub, not whirl
  o.conf = vibConf(c, e, true);
  o.sev = finishSev(c, velSev(c, ss), o.conf, true);
  o.sensors = bit(c.vSensor);
  const char* why;
  if (exactHalf) why = "0.5X: looseness/rub";
  else if (c.cfg->bearingValid && fin(fo) && fabsf(fo - c.cfg->bearingOrders[BD_FTF]) < 0.03f)
    why = "near FTF: cage";
  else if (fin(fo) && fo >= 0.38f && fo <= 0.49f && !c.cfg->bearingValid)
    why = "oil whirl if journal brg";
  else why = "belt/whirl?";
  if (fin(fo))
    snprintf(o.ev, sizeof o.ev, "sub-sync %.2fmm/s (%d%% of 1X) at %.2fX: %s", (double)ss,
             pct(ratio(ss, c.r1)), (double)fo, why);
  else
    snprintf(o.ev, sizeof o.ev, "no line 0.2-0.8X (band RMS %.2fmm/s)", (double)c.R->subSyncVel);
  return true;
}

// ---- RESONANCE: forcing frequency within +/-15 % of a bump-test natural freq --
bool ruleResonance(const Ctx& c, Cand& o) {
  const BumpResult* b = c.in->bump;
  if (!b || !b->valid || !b->count || !c.v || !c.speedOk) return false;
  struct Forcing { const char* name; float f; float amp; };
  Forcing fl[4];
  uint8_t n = 0;
  fl[n++] = { "1X", c.speedHz, c.r1 };
  fl[n++] = { "2X", 2.0f * c.speedHz, ord(c.R, ORD_2X) };
  if (c.cfg->blades) {
    const float f = (float)c.cfg->blades * c.speedHz;
    Peak p;
    fl[n++] = { "BPF", f, vibLine(c, f, 0.015f * f + 1.5f * c.v->df, &p) ? p.amp : NAN };
  }
  if (c.cfg->gearTeeth) {
    const float f = (float)c.cfg->gearTeeth * c.speedHz;
    Peak p;
    fl[n++] = { "GMF", f, vibLine(c, f, 0.015f * f + 1.5f * c.v->df, &p) ? p.amp : NAN };
  }
  float bestE = 0.0f, bestNat = NAN;
  int bi = -1;
  for (uint8_t i = 0; i < n; ++i) {
    const float nat = bumpNearestNatural(*b, fl[i].f, 15.0f);
    if (!fin(nat) || !(nat > 0.0f)) continue;
    const float close = ramp(1.0f - fabsf(fl[i].f - nat) / (0.15f * nat), 0.0f, 0.6f);
    const float sig = fin(fl[i].amp) ? ramp(ratio(fl[i].amp, c.velR), 0.2f, 0.5f) : 0.5f;
    const float e = close * (0.4f + 0.6f * sig);
    if (bi < 0 || e > bestE) { bestE = e; bestNat = nat; bi = i; }
  }
  o.sensors = bit(c.vSensor);
  if (bi < 0) {
    o.conf = 0.0f;
    o.sev = SEV_INFO;
    snprintf(o.ev, sizeof o.ev, "no natural freq within 15%% of 1X/2X/BPF/GMF");
    return true;
  }
  o.conf = vibConf(c, bestE, true);
  o.sev = finishSev(c, velSev(c, fl[bi].amp), o.conf, true);
  snprintf(o.ev, sizeof o.ev, "%s %.1fHz within %d%% of natural freq %.1fHz (bump test)",
           fl[bi].name, (double)fl[bi].f, pct(fabsf(fl[bi].f - bestNat) / bestNat), (double)bestNat);
  return true;
}

// ---- ANOMALY: deviation from the learned healthy baseline --------------------
bool ruleAnomaly(const Ctx& c, Cand& o, float* scoreOut) {
  const BaselineModel* m = c.in->baseline;
  if (!m || !baselineValid(*m)) return false;
  float f[BASELINE_FEATURES];
  const uint32_t mask = baselineFeatures(c.in->adxl, c.in->xmic, c.in->pdm, f);
  uint8_t ti[3];
  float tz[3];
  const float score = baselineScore(*m, f, mask, ti, tz, 3);
  if (!fin(score)) return false;
  *scoreOut = score;
  const float w = c.anomWarn;
  // The user's own threshold defines the severity directly (no demotion):
  // 0.75 x warn -> WATCH, warn -> WARNING, 3 x warn -> ALARM.
  o.conf = ramp(score, 0.4f * w, 1.2f * w);
  o.sev = (score >= 3.0f * w) ? SEV_ALARM : (score >= w ? SEV_WARNING : (score >= 0.75f * w ? SEV_WATCH : SEV_INFO));
  o.sensors = 0;
  for (uint8_t i = 0; i < 3; ++i) {
    if (ti[i] == 0xFF) continue;
    o.sensors |= bit(ti[i] < 14 ? SENSOR_ADXL : (ti[i] < 20 ? SENSOR_XMIC : SENSOR_PDM));
  }
  int len = snprintf(o.ev, sizeof o.ev, "score %.1f (warn %.1f):", (double)score, (double)w);
  for (uint8_t i = 0; i < 3 && len > 0 && len < (int)sizeof o.ev; ++i) {
    if (ti[i] == 0xFF || !fin(tz[i])) continue;
    len += snprintf(o.ev + len, sizeof o.ev - (size_t)len, " %s %+.1fsd", baselineFeatureName(ti[i]),
                    (double)tz[i]);
  }
  return true;
}

// ---- SENSOR / measurement quality -------------------------------------------
bool ruleSensor(const Ctx& c, Cand& o) {
  const DiagnosisInputs& in = *c.in;
  const VibrationResult* vr[2] = { in.adxl, in.imu };
  const char* vn[2] = { "ADXL", "IMU" };
  const AcousticResult* ar[2] = { in.xmic, in.pdm };
  const char* an[2] = { "ext mic", "PDM mic" };
  bool any = false;
  for (int i = 0; i < 2; ++i) any = any || (vr[i] && vr[i]->valid) || (ar[i] && ar[i]->valid);
  if (!any) return false;
  o.conf = 0.0f;
  o.sev = SEV_WATCH;
  o.sensors = 0;
  o.ev[0] = 0;
  int len = 0;
  for (int i = 0; i < 2; ++i) {
    const VibrationResult* r = vr[i];
    if (!r || !r->valid || !(r->clipped || r->overrun)) continue;
    o.conf = maxf(o.conf, r->clipped ? 0.95f : 0.9f);
    o.sensors |= bit(i == 0 ? SENSOR_ADXL : SENSOR_IMU);
    if (len >= 0 && len < (int)sizeof o.ev)
      len += snprintf(o.ev + len, sizeof o.ev - (size_t)len, "%s%s%s%s", len ? "; " : "", vn[i],
                      r->clipped ? " clipped: raise range" : "", r->overrun ? " FIFO overrun" : "");
  }
  for (int i = 0; i < 2; ++i) {
    const AcousticResult* r = ar[i];
    if (!r || !r->valid || !r->clipped) continue;
    o.conf = maxf(o.conf, 0.95f);
    o.sensors |= bit(i == 0 ? SENSOR_XMIC : SENSOR_PDM);
    if (len >= 0 && len < (int)sizeof o.ev)
      len += snprintf(o.ev + len, sizeof o.ev - (size_t)len, "%s%s clipped: lower gain", len ? "; " : "", an[i]);
  }
  return true;
}

// ------------------------------------------------------------------ context --
void buildContext(const DiagnosisInputs& in, const AnalysisConfig& cfg, Ctx& c) {
  memset(&c, 0, sizeof c);
  c.in = &in;
  c.cfg = &cfg;
  c.r1 = c.velR = c.floorFrac = c.speedHz = NAN;

  if (in.adxl && in.adxl->valid && in.adxl->axesMask) { c.v = in.adxl; c.vSensor = SENSOR_ADXL; c.vTrust = 1.0f; }
  else if (in.imu && in.imu->valid && in.imu->axesMask) { c.v = in.imu; c.vSensor = SENSOR_IMU; c.vTrust = 0.7f; }
  if (c.v) {
    const VibrationResult& v = *c.v;
    c.vQual = (v.clipped || v.overrun) ? 0.5f : 1.0f;
    uint8_t p = v.primaryAxis;
    if (p > 2 || !(v.axesMask & (1u << p))) {
      p = (v.axesMask & 4u) ? 2 : ((v.axesMask & 1u) ? 0 : 1);
    }
    c.R = &v.axis[p];
    const uint8_t a = v.axialAxis;
    if (a <= 2 && a != p && (v.axesMask & (1u << a))) {
      c.A = &v.axis[a];
      const uint8_t r2 = (uint8_t)(3u - p - a);
      if (v.axesMask & (1u << r2)) c.R2 = &v.axis[r2];
    }
    c.r1 = c.R->orders[ORD_1X];
    if (!fin(c.r1)) c.r1 = NAN;
    c.velR = c.R->velRms;
    // broadband share of the velocity: median floor per bin (x1.2 Rayleigh
    // RMS/median) power-summed over the velocity band, relative to velRms
    if (v.df > 0.0f && fin(c.R->noiseFloorVel) && c.velR > 0.0f) {
      const float hi = minf(cfg.velHiHz, v.fmaxHz > 0.0f ? v.fmaxHz : cfg.velHiHz);
      const float bins = (hi - cfg.velLoHz) / v.df;
      if (bins > 4.0f) c.floorFrac = 1.2f * c.R->noiseFloorVel * sqrtf(bins / 1.5f) / c.velR;
    }
    const SpeedEstimate& s = v.speed;
    if (fin(s.hz) && s.hz > 0.0f && s.source != SPEED_NONE) {
      c.speedHz = s.hz;
      c.speedF = (s.source == SPEED_MANUAL) ? 1.0f : clamp01(s.confidence);
    }
  }
  if (!(c.speedHz > 0.0f) && cfg.speedMode == SPEEDMODE_MANUAL && cfg.rpmNominal > 0.0f) {
    c.speedHz = cfg.rpmNominal / 60.0f;          // mic-only diagnosis with a manual RPM
    c.speedF = 1.0f;
  }
  c.speedOk = (c.speedHz > 0.0f) && c.speedF > 0.0f;

  isoLimits(cfg.isoClass, c.ab, c.bc, c.cd);
  if (!(c.ab > 0.0f)) { c.ab = 0.71f; c.bc = 1.8f; c.cd = 4.5f; }   // class I fallback
  const MachineProfile* pr = in.profile;
  c.custom = pr && pr->alarmMode == ALARMMODE_CUSTOM && pr->velWarn > 0.0f && pr->velAlarm > 0.0f;
  if (c.custom) { c.velWarn = pr->velWarn; c.velAlarm = maxf(pr->velAlarm, pr->velWarn); }
  c.abRef = c.custom ? minf(c.ab, 0.5f * c.velWarn) : c.ab;
  c.g = c.v ? ramp(c.v->overallVel, 0.3f * c.abRef, c.abRef) : 0.0f;

  // profile thresholds (defaults = Settings.h defaults)
  c.accWarn = (pr && pr->accWarn > 0.0f) ? pr->accWarn : 1.0f;
  c.accAlarm = (pr && pr->accAlarm > 0.0f) ? maxf(pr->accAlarm, c.accWarn) : 3.0f;
  c.kurtWarn = (pr && pr->kurtWarn > 0.0f) ? pr->kurtWarn : 4.0f;
  c.crestWarn = (pr && pr->crestWarn > 0.0f) ? pr->crestWarn : 6.0f;
  c.dbWarn = (pr && pr->dbWarn > 0.0f) ? pr->dbWarn : 85.0f;
  c.tempWarn = (pr && pr->tempWarn > 0.0f) ? pr->tempWarn : 55.0f;
  c.anomWarn = (pr && pr->anomalyWarn > 0.0f) ? pr->anomalyWarn : 3.0f;

  // microphones: the external mic module is aimed at the machine; the
  // onboard PDM mic sits in the enclosure and hears more of the room.
  const AcousticResult* mics[2] = { in.xmic, in.pdm };
  const uint8_t ms[2] = { SENSOR_XMIC, SENSOR_PDM };
  const float mt[2] = { 0.9f, 0.7f };
  for (int i = 0; i < 2; ++i) {
    if (!mics[i] || !mics[i]->valid) continue;
    c.mic[c.nMic] = mics[i];
    c.micSensor[c.nMic] = ms[i];
    c.micTrust[c.nMic] = mt[i] * (mics[i]->clipped ? 0.5f : 1.0f);
    ++c.nMic;
  }
}

// Health penalty of a severity (scaled by confidence by the caller).
const float kSevPenalty[4] = { 2.0f, 10.0f, 25.0f, 45.0f };

// ISO-based penalty: 0..5 in zone A, 5..20 in B, 20..45 in C, 45..70 in D.
float isoPenalty(const Ctx& c, float v) {
  if (!fin(v)) return 0.0f;
  const float a = c.custom ? 0.5f * c.velWarn : c.ab;
  const float b = c.custom ? c.velWarn : c.bc;
  const float d = c.custom ? c.velAlarm : c.cd;
  if (v <= a) return 5.0f * v / a;
  if (v <= b) return 5.0f + 15.0f * (v - a) / (b - a);
  if (v <= d) return 20.0f + 25.0f * (v - b) / maxf(d - b, 1e-6f);
  return minf(70.0f, 45.0f + 25.0f * (v - d) / maxf(0.6f * d, 1e-6f));
}

} // namespace

// =============================================================================
void Diagnoser::diagnose(const DiagnosisInputs& in, const AnalysisConfig& cfg,
                         uint32_t captureId, uint32_t timestampMs, DiagnosisResult& out) {
  memset(&out, 0, sizeof out);
  out.captureId = captureId;
  out.timestampMs = timestampMs;
  out.anomaly = NAN;
  out.level = SEV_INFO;

  Ctx c;
  buildContext(in, cfg, c);
  if (c.v) out.sensorsUsed |= bit(c.vSensor);
  for (uint8_t i = 0; i < c.nMic; ++i) out.sensorsUsed |= bit(c.micSensor[i]);
  const bool envOk = in.env && in.env->valid && fin(in.env->tempC);
  if (envOk) out.sensorsUsed |= bit(SENSOR_ENV);
  if (!c.v && !c.nMic) {
    out.valid = false;
    out.health = 0;
    out.notAssessable = (uint32_t)((1ull << FAULT_COUNT) - 2u);   // everything but FAULT_NONE
    return;
  }

  // ---- run every rule --------------------------------------------------------
  Cand cand[FAULT_COUNT];
  uint8_t nc = 0;
  float anomaly = NAN;
  BrgEval brg[BD_COUNT];
  evalBearings(c, brg);
  for (uint8_t f = FAULT_UNBALANCE; f < FAULT_COUNT; ++f) {
    Cand& o = cand[nc];
    memset(&o, 0, sizeof o);
    o.fault = f;
    bool ok = false;
    switch (f) {
      case FAULT_UNBALANCE:     ok = ruleUnbalance(c, o); break;
      case FAULT_MISALIGNMENT:  ok = ruleMisalignment(c, o); break;
      case FAULT_BENT_SHAFT:    ok = ruleBentShaft(c, o); break;
      case FAULT_LOOSENESS:     ok = ruleLooseness(c, o); break;
      case FAULT_BEARING_OUTER: ok = ruleBearing(c, brg, BD_BPFO, o); break;
      case FAULT_BEARING_INNER: ok = ruleBearing(c, brg, BD_BPFI, o); break;
      case FAULT_BEARING_BALL:  ok = ruleBearing(c, brg, BD_BSF, o); break;
      case FAULT_BEARING_CAGE:  ok = ruleBearing(c, brg, BD_FTF, o); break;
      case FAULT_BEARING_WEAR:  ok = ruleBearingWear(c, o); break;
      case FAULT_GEAR_MESH:     ok = ruleGearMesh(c, o); break;
      case FAULT_BLADE_PASS:    ok = ruleBladePass(c, o); break;
      case FAULT_ELECTRICAL:    ok = ruleElectrical(c, o); break;
      case FAULT_ROTOR_BAR:     ok = ruleRotorBar(c, o); break;
      case FAULT_CAVITATION:    ok = ruleCavitation(c, o); break;
      case FAULT_RUB:           ok = ruleRub(c, o); break;
      case FAULT_SUBSYNC:       ok = ruleSubsync(c, o); break;
      case FAULT_RESONANCE:     ok = ruleResonance(c, o); break;
      case FAULT_ANOMALY:       ok = ruleAnomaly(c, o, &anomaly); break;
      case FAULT_SENSOR:        ok = ruleSensor(c, o); break;
      default: break;
    }
    if (!ok) { out.notAssessable |= 1u << f; continue; }
    if (f == FAULT_ANOMALY) out.anomaly = anomaly;
    ++nc;
  }

  // A reported bearing-defect finding explains the generic wear indicators
  // (the impacts that raise kurtosis / crest / HF come from that defect).
  const float minConf = (float)cfg.minConfidence / 100.0f;
  float bestBrg = 0.0f;
  for (uint8_t i = 0; i < nc; ++i)
    if (cand[i].fault >= FAULT_BEARING_OUTER && cand[i].fault <= FAULT_BEARING_CAGE)
      bestBrg = maxf(bestBrg, cand[i].conf);
  for (uint8_t i = 0; i < nc; ++i)
    if (cand[i].fault == FAULT_BEARING_WEAR && bestBrg >= maxf(minConf, 0.5f * cand[i].conf))
      cand[i].conf = 0.0f;

  // ---- keep confident findings, sort severity desc then confidence desc ------
  uint8_t idx[FAULT_COUNT];
  uint8_t nk = 0;
  for (uint8_t i = 0; i < nc; ++i) {
    const float cf = cand[i].conf;
    if (!(cf > 0.0f) || cf + 1e-4f < minConf) continue;
    idx[nk++] = i;
  }
  for (uint8_t i = 1; i < nk; ++i) {                 // insertion sort (<= 19 items)
    const uint8_t t = idx[i];
    int j = (int)i - 1;
    while (j >= 0) {
      const Cand& a = cand[idx[j]];
      const Cand& b = cand[t];
      const bool before = (b.sev > a.sev) || (b.sev == a.sev && b.conf > a.conf);
      if (!before) break;
      idx[j + 1] = idx[j];
      --j;
    }
    idx[j + 1] = t;
  }
  out.count = (nk > MM_MAX_FINDINGS) ? MM_MAX_FINDINGS : nk;
  for (uint8_t i = 0; i < out.count; ++i) {
    const Cand& s = cand[idx[i]];
    FaultFinding& f = out.findings[i];
    f.fault = s.fault;
    f.confidence = (uint8_t)(clamp01(s.conf) * 100.0f + 0.5f);
    f.severity = s.sev;
    f.sensors = s.sensors;
    memcpy(f.evidence, s.ev, sizeof f.evidence);
    f.evidence[sizeof f.evidence - 1] = 0;
  }

  // ---- overall level: findings + ISO zone + profile thresholds ---------------
  float pen[MM_MAX_FINDINGS + 4];
  uint8_t np = 0;
  uint8_t level = SEV_INFO;
  for (uint8_t i = 0; i < out.count; ++i) {
    const FaultFinding& f = out.findings[i];
    if (f.fault == FAULT_SENSOR) continue;          // a measurement problem, not machine health
    if (f.severity > level) level = f.severity;
    pen[np++] = kSevPenalty[f.severity] * (0.5f + 0.5f * (float)f.confidence / 100.0f);
  }
  uint8_t thrLevel = SEV_INFO;
  if (c.v) {
    const float ov = c.v->overallVel;
    uint8_t iso = SEV_INFO;
    if (fin(ov)) {
      if (c.custom) iso = (ov >= c.velAlarm) ? SEV_ALARM : (ov >= c.velWarn ? SEV_WARNING : SEV_INFO);
      else iso = (ov >= c.cd) ? SEV_ALARM : (ov >= c.bc ? SEV_WARNING : SEV_INFO);   // zone D / C
    }
    if (iso > level) level = iso;
    pen[np++] = isoPenalty(c, ov);
    const float acc = c.R->accRms;
    if (fin(acc) && acc >= c.accAlarm) thrLevel = SEV_ALARM;
    else if (fin(acc) && acc >= c.accWarn) thrLevel = SEV_WARNING;
    if ((fin(c.R->kurtosis) && c.R->kurtosis >= c.kurtWarn) || (fin(c.R->crest) && c.R->crest >= c.crestWarn))
      if (thrLevel < SEV_WATCH) thrLevel = SEV_WATCH;
  }
  for (uint8_t i = 0; i < c.nMic; ++i)
    if (fin(c.mic[i]->levelDbA) && c.mic[i]->levelDbA >= c.dbWarn && thrLevel < SEV_WATCH) thrLevel = SEV_WATCH;
  if (envOk && in.env->tempC >= c.tempWarn && thrLevel < SEV_WATCH) thrLevel = SEV_WATCH;
  if (thrLevel > level) level = thrLevel;
  if (thrLevel > SEV_INFO) pen[np++] = (thrLevel == SEV_WATCH) ? 5.0f : (thrLevel == SEV_WARNING ? 20.0f : 40.0f);
  out.level = level;

  // ---- health = 100 - (largest penalty + 30 % of the others) -----------------
  float pmax = 0.0f, psum = 0.0f;
  for (uint8_t i = 0; i < np; ++i) { psum += pen[i]; pmax = maxf(pmax, pen[i]); }
  const float h = 100.0f - (pmax + 0.3f * (psum - pmax));
  out.health = (uint8_t)(h <= 0.0f ? 0 : (h >= 100.0f ? 100 : (int)(h + 0.5f)));
  out.valid = true;
}

// ----------------------------------------------------------------- tables ---
namespace {
struct FaultText { const char* key; const char* name; const char* shortName; const char* advice; };
// keys and names: docs/protocol.md section 5 (ASCII "2x" for the OLED fonts)
const FaultText kFaults[FAULT_COUNT] = {
  { "none",          "No fault",                      "OK",         "No action required" },
  { "unbalance",     "Unbalance",                     "UNBALANCE",  "Balance the rotor; check for build-up or missing weights" },
  { "misalignment",  "Misalignment",                  "MISALIGN",   "Check shaft alignment and coupling wear; check soft foot" },
  { "bent_shaft",    "Bent shaft",                    "BENT SHAFT", "Check shaft run-out with a dial gauge; confirm with phase" },
  { "looseness",     "Mechanical looseness",          "LOOSENESS",  "Tighten foot/housing bolts; check fits, base and cracks" },
  { "bearing_outer", "Bearing outer race",            "BRG OUTER",  "Plan bearing replacement; check lubrication, trend envelope" },
  { "bearing_inner", "Bearing inner race",            "BRG INNER",  "Plan bearing replacement soon; inner-race damage grows fast" },
  { "bearing_ball",  "Bearing rolling element",       "BRG BALL",   "Plan bearing replacement; check lubricant contamination" },
  { "bearing_cage",  "Bearing cage",                  "BRG CAGE",   "Replace the bearing; cage damage can seize it suddenly" },
  { "bearing_wear",  "Bearing wear / lubrication",    "BRG WEAR",   "Lubricate per spec and re-measure; trend kurtosis and HF" },
  { "gear_mesh",     "Gear mesh",                     "GEAR MESH",  "Inspect teeth for wear/pitting, backlash and the oil" },
  { "blade_pass",    "Blade / vane pass",             "BLADE PASS", "Check operating point, impeller gap and blade damage" },
  { "electrical",    "Electrical (2x line frequency)", "ELECTRICAL", "Power-off test; check air gap, soft foot and supply" },
  { "rotor_bar",     "Rotor bar",                     "ROTOR BAR",  "Confirm with motor current analysis (MCSA) under load" },
  { "cavitation",    "Cavitation / flow noise",       "CAVITATION", "Raise suction pressure (NPSH); check strainer and valves" },
  { "rub",           "Rub / squeal",                  "RUB/SQUEAL", "Check seals, guards and belt tension for rubbing contact" },
  { "subsync",       "Sub-synchronous (whirl / belt)", "SUBSYNC",   "Check belts, journal bearing oil/clearance and cage" },
  { "resonance",     "Resonance",                     "RESONANCE",  "Change speed, stiffness or mass to detune the resonance" },
  { "anomaly",       "Deviation from baseline",       "ANOMALY",    "Compare with the baseline and inspect what has changed" },
  { "sensor",        "Measurement quality",           "SENSOR",     "Fix range/gain and mounting, then measure again" },
};
const char* const kSeverity[4] = { "Info", "Watch", "Warning", "Alarm" };
} // namespace

const char* faultKey(uint8_t fault) { return fault < FAULT_COUNT ? kFaults[fault].key : "unknown"; }
const char* faultName(uint8_t fault) { return fault < FAULT_COUNT ? kFaults[fault].name : "Unknown"; }
const char* faultShort(uint8_t fault) { return fault < FAULT_COUNT ? kFaults[fault].shortName : "?"; }
const char* faultAdvice(uint8_t fault) { return fault < FAULT_COUNT ? kFaults[fault].advice : ""; }
const char* severityName(uint8_t sev) { return sev < 4 ? kSeverity[sev] : "?"; }

} // namespace mm
