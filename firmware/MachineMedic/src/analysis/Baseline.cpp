// =============================================================================
//  MachineMedic - Baseline.cpp
//  "Healthy fingerprint" learner and anomaly score (see Baseline.h and
//  docs/diagnostics.md, section "Baseline anomaly").
//
//  Feature vector (24 entries, fixed meaning - stored in flash, so the order
//  must never change without bumping BaselineModel::version):
//    0..13  ADXL primary radial axis R (+ axial A, other radial R2, envelope)
//    14..19 external microphone
//    20..23 onboard PDM microphone
//  Amplitudes are compared in the LOG domain (log10): machine vibration
//  amplitudes are roughly log-normal and a fault multiplies them, so a
//  doubling counts the same at 0.5 mm/s as at 5 mm/s.  Levels that already
//  are decibels (dB(A), HF ratio) are used as they are.
//
//  Standard-deviation floor: a machine that was very steady while learning
//  would otherwise get a tiny sd and every later re-mounting of the sensor
//  would look like an anomaly.  sd >= max(5 % of the mean, absolute floor);
//  "5 % of the mean" is applied to the physical quantity, i.e. log10(1.05)
//  decades for log features and 20 log10(1.05) = 0.42 dB for dB features.
//
//  "non-sync" is the power sum of the peak-list lines that are not shaft
//  orders: on a healthy machine it jumps between "no line" and a single
//  10 dB noise line of 0.02-0.1 mm/s, i.e. by a decade from one capture to
//  the next.  With the generic 0.08-decade floor one such jump scored +18 sd
//  and raised a false WARNING on a healthy motor (Monte-Carlo test); its eps
//  is 0.02 mm/s and its floor 0.3 decades, so a jump to a noise line adds
//  ~2 sd while a real bearing line (0.3-1 mm/s) still adds 4-6 sd.
//  The floors are applied again at scoring time (and log features of the
//  model clamped to their eps), so models stored by older firmware with
//  smaller floors are scored the same way.
//
//  Score = RMS of the per-feature z-scores (each clamped to +/-25 so a single
//  feature cannot dominate without bound) over the features valid in both the
//  model and the current capture.  ~1 for captures like the learning set;
//  the default warning threshold (m.anomw) is 3.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Baseline.h"
#include <string.h>
#include <stddef.h>

namespace mm {

namespace {

const uint32_t kMagic = 0x31424D4Du;   // bytes "MMB1" in memory (little endian)
const uint8_t kVersion = 1;
const float kZClamp = 25.0f;

enum FeatKind : uint8_t { FK_LOG = 0, FK_DB = 1 };

struct FeatDef {
  const char* name;   // short label for the OLED / evidence text
  uint8_t kind;       // FeatKind
  float absFloor;     // absolute sd floor in feature units (decades or dB)
  float eps;          // log features: values below are clamped (0 -> eps)
};

const float kRel5Log = 0.0211893f;     // log10(1.05)
const float kRel5Db = 0.4237859f;      // 20*log10(1.05)

const FeatDef kFeat[BASELINE_FEATURES] = {
  { "vel",      FK_LOG, 0.05f, 0.005f },  //  0 overall velocity (mm/s)
  { "1X",       FK_LOG, 0.05f, 0.005f },  //  1 R 1X (mm/s)
  { "2X",       FK_LOG, 0.06f, 0.005f },  //  2 R 2X
  { "3X-10X",   FK_LOG, 0.08f, 0.005f },  //  3 R RSS of 3X..10X
  { "acc",      FK_LOG, 0.05f, 1e-4f },   //  4 R acceleration RMS (g)
  { "HF acc",   FK_LOG, 0.06f, 1e-4f },   //  5 R high-frequency band (g)
  { "kurt",     FK_LOG, 0.03f, 1.0f },    //  6 R kurtosis
  { "crest",    FK_LOG, 0.03f, 1.0f },    //  7 R crest factor
  { "floor",    FK_LOG, 0.06f, 1e-4f },   //  8 R velocity noise floor (mm/s)
  { "non-sync", FK_LOG, 0.30f, 0.02f },   //  9 R non-synchronous lines (mm/s), see below
  { "axial",    FK_LOG, 0.05f, 0.005f },  // 10 A velocity RMS
  { "radial2",  FK_LOG, 0.05f, 0.005f },  // 11 R2 velocity RMS
  { "env",      FK_LOG, 0.06f, 1e-5f },   // 12 accelerometer envelope RMS (g)
  { "sub-sync", FK_LOG, 0.08f, 0.005f },  // 13 R 0.2X..0.8X (mm/s)
  { "mic dBA",  FK_DB,  1.0f,  0.0f },    // 14 external mic dB(A)
  { "mic kurt", FK_LOG, 0.03f, 1.0f },    // 15 external mic kurtosis
  { "mic HF",   FK_DB,  1.0f,  0.0f },    // 16 external mic HF ratio (dB)
  { "mic cent", FK_LOG, 0.03f, 10.0f },   // 17 external mic centroid (Hz)
  { "mic flat", FK_LOG, 0.05f, 1e-4f },   // 18 external mic flatness
  { "mic env",  FK_LOG, 0.06f, 1e-6f },   // 19 external mic envelope RMS (Pa)
  { "pdm dBA",  FK_DB,  1.0f,  0.0f },    // 20 onboard mic dB(A)
  { "pdm kurt", FK_LOG, 0.03f, 1.0f },    // 21 onboard mic kurtosis
  { "pdm HF",   FK_DB,  1.0f,  0.0f },    // 22 onboard mic HF ratio (dB)
  { "pdm cent", FK_LOG, 0.03f, 10.0f },   // 23 onboard mic centroid (Hz)
};

inline bool finitef(float x) { return x == x && x < 3e38f && x > -3e38f; }

// Writes feature i if v is usable; returns the mask bit (0 when not).
uint32_t put(float out[BASELINE_FEATURES], uint8_t i, float v) {
  if (!finitef(v)) return 0;
  const FeatDef& d = kFeat[i];
  if (d.kind == FK_LOG) {
    if (v < d.eps) v = d.eps;                    // 0 (e.g. no sub-sync line) -> floor value
    out[i] = log10f(v);
  } else {
    out[i] = v;
  }
  return 1u << i;
}

// Bitwise CRC-32 (IEEE 802.3, reflected 0xEDB88320, init/xorout 0xFFFFFFFF):
// identical to zlib crc32(); no table - the model is only ~200 bytes.
uint32_t crc32(const uint8_t* p, size_t n) {
  uint32_t c = 0xFFFFFFFFu;
  for (size_t i = 0; i < n; ++i) {
    c ^= p[i];
    for (int b = 0; b < 8; ++b) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
  }
  return c ^ 0xFFFFFFFFu;
}

inline bool axisOk(const VibrationResult& v, uint8_t a) {
  return a < 3 && (v.axesMask & (1u << a));
}

} // namespace

// ------------------------------------------------------------------ features --
uint32_t baselineFeatures(const VibrationResult* adxl, const AcousticResult* xmic,
                          const AcousticResult* pdm, float out[BASELINE_FEATURES]) {
  for (uint8_t i = 0; i < BASELINE_FEATURES; ++i) out[i] = NAN;
  uint32_t mask = 0;
  if (adxl && adxl->valid && axisOk(*adxl, adxl->primaryAxis)) {
    const uint8_t r = adxl->primaryAxis;
    const AxisFeatures& R = adxl->axis[r];
    mask |= put(out, 0, adxl->overallVel);
    mask |= put(out, 1, R.orders[ORD_1X]);
    mask |= put(out, 2, R.orders[ORD_2X]);
    {
      float s = 0.0f;
      bool any = false;
      for (uint8_t k = ORD_3X; k <= ORD_10X; ++k) {
        const float a = R.orders[k];
        if (finitef(a)) { s += a * a; any = true; }
      }
      if (any) mask |= put(out, 3, sqrtf(s));
    }
    mask |= put(out, 4, R.accRms);
    mask |= put(out, 5, R.hfRms);
    mask |= put(out, 6, R.kurtosis);
    mask |= put(out, 7, R.crest);
    mask |= put(out, 8, R.noiseFloorVel);
    mask |= put(out, 9, R.nonSyncVel);
    const uint8_t a = adxl->axialAxis;
    if (axisOk(*adxl, a) && a != r) {
      mask |= put(out, 10, adxl->axis[a].velRms);
      const uint8_t r2 = (uint8_t)(3u - r - a);     // the remaining (radial) axis
      if (axisOk(*adxl, r2)) mask |= put(out, 11, adxl->axis[r2].velRms);
    }
    if (adxl->env.valid) mask |= put(out, 12, adxl->env.rms);
    mask |= put(out, 13, R.subSyncVel);
  }
  if (xmic && xmic->valid) {
    mask |= put(out, 14, xmic->levelDbA);
    mask |= put(out, 15, xmic->kurtosis);
    mask |= put(out, 16, xmic->hfRatioDb);
    mask |= put(out, 17, xmic->centroidHz);
    mask |= put(out, 18, xmic->flatness);
    if (xmic->env.valid) mask |= put(out, 19, xmic->env.rms);
  }
  if (pdm && pdm->valid) {
    mask |= put(out, 20, pdm->levelDbA);
    mask |= put(out, 21, pdm->kurtosis);
    mask |= put(out, 22, pdm->hfRatioDb);
    mask |= put(out, 23, pdm->centroidHz);
  }
  return mask;
}

const char* baselineFeatureName(uint8_t i) {
  return (i < BASELINE_FEATURES) ? kFeat[i].name : "?";
}

// ------------------------------------------------------------------- learner --
void BaselineLearner::begin(uint8_t profile, uint8_t targetCaptures) {
  profile_ = profile;
  target_ = (targetCaptures < 2) ? (uint8_t)(targetCaptures ? 2 : 10) : targetCaptures;
  n_ = 0;
  mask_ = 0;
  for (uint8_t i = 0; i < BASELINE_FEATURES; ++i) { sum_[i] = 0.0; sumSq_[i] = 0.0; cnt_[i] = 0; }
}

bool BaselineLearner::add(const float f[BASELINE_FEATURES], uint32_t validMask) {
  if (n_ == 0) {
    // begin() may have been skipped: the accumulators are not initialised by
    // the (header-defined) class, so start from a clean slate on first use.
    mask_ = 0;
    for (uint8_t i = 0; i < BASELINE_FEATURES; ++i) { sum_[i] = 0.0; sumSq_[i] = 0.0; cnt_[i] = 0; }
  }
  if (complete()) return true;                    // extra captures are ignored
  if (!f) return complete();
  for (uint8_t i = 0; i < BASELINE_FEATURES; ++i) {
    if (!(validMask & (1u << i)) || !finitef(f[i])) continue;
    sum_[i] += (double)f[i];
    sumSq_[i] += (double)f[i] * (double)f[i];
    if (cnt_[i] < 255) ++cnt_[i];
    mask_ |= 1u << i;
  }
  ++n_;
  return complete();
}

bool BaselineLearner::finalize(BaselineModel& out, uint32_t createdUnix) {
  memset(&out, 0, sizeof out);
  if (n_ < 2) return false;
  // a feature must be present in >= 60 % of the captures (and at least 2)
  uint8_t need = (uint8_t)(((uint32_t)n_ * 6u + 9u) / 10u);
  if (need < 2) need = 2;
  uint32_t mask = 0;
  for (uint8_t i = 0; i < BASELINE_FEATURES; ++i) {
    out.mean[i] = 0.0f;
    out.sd[i] = 0.0f;
    const uint8_t c = cnt_[i];
    if (!(mask_ & (1u << i)) || c < need) continue;
    const double mean = sum_[i] / (double)c;
    double var = (sumSq_[i] - (double)c * mean * mean) / (double)(c - 1);
    if (var < 0.0) var = 0.0;
    float sd = sqrtf((float)var);
    const FeatDef& d = kFeat[i];
    float fl = d.absFloor;
    const float rel = (d.kind == FK_LOG) ? kRel5Log : kRel5Db;
    if (rel > fl) fl = rel;
    if (sd < fl) sd = fl;
    out.mean[i] = (float)mean;
    out.sd[i] = sd;
    mask |= 1u << i;
  }
  if (!mask) return false;
  out.magic = kMagic;
  out.version = kVersion;
  out.profile = profile_;
  out.count = n_;
  out.reserved = 0;
  out.validMask = mask;
  out.createdUnix = createdUnix;
  out.crc = baselineCrc(out);
  return true;
}

// --------------------------------------------------------------------- score --
float baselineScore(const BaselineModel& m, const float f[BASELINE_FEATURES], uint32_t validMask,
                    uint8_t* topIdx, float* topZ, uint8_t nTop) {
  if (!topIdx || !topZ) nTop = 0;
  for (uint8_t t = 0; t < nTop; ++t) { topIdx[t] = 0xFF; topZ[t] = NAN; }
  if (m.magic != kMagic || !f) return NAN;
  const uint32_t common = m.validMask & validMask;
  float s2 = 0.0f;
  uint8_t cnt = 0;
  uint8_t used = 0;
  for (uint8_t i = 0; i < BASELINE_FEATURES; ++i) {
    if (!(common & (1u << i))) continue;
    if (!finitef(f[i]) || !(m.sd[i] > 0.0f) || !finitef(m.mean[i])) continue;
    const FeatDef& d = kFeat[i];
    const float rel = (d.kind == FK_LOG) ? kRel5Log : kRel5Db;
    const float sd = fmaxf(m.sd[i], fmaxf(d.absFloor, rel));
    float mean = m.mean[i];
    if (d.kind == FK_LOG) mean = fmaxf(mean, log10f(d.eps));
    const float z = (f[i] - mean) / sd;
    const float zc = (z > kZClamp) ? kZClamp : (z < -kZClamp ? -kZClamp : z);
    s2 += zc * zc;
    ++cnt;
    // keep the nTop largest |z| (insertion sort, nTop is tiny)
    if (nTop) {
      const float az = fabsf(z);
      int pos = (used < nTop) ? used : -1;
      if (pos < 0 && az > fabsf(topZ[nTop - 1])) pos = nTop - 1;
      if (pos >= 0) {
        while (pos > 0 && fabsf(topZ[pos - 1]) < az) {
          topZ[pos] = topZ[pos - 1];
          topIdx[pos] = topIdx[pos - 1];
          --pos;
        }
        topZ[pos] = z;
        topIdx[pos] = i;
        if (used < nTop) ++used;
      }
    }
  }
  if (!cnt) return NAN;
  return sqrtf(s2 / (float)cnt);
}

bool baselineValid(const BaselineModel& m) {
  if (m.magic != kMagic || m.version != kVersion || m.count < 2) return false;
  if (!m.validMask || (m.validMask >> BASELINE_FEATURES)) return false;
  if (m.crc != baselineCrc(m)) return false;
  for (uint8_t i = 0; i < BASELINE_FEATURES; ++i) {
    if (!(m.validMask & (1u << i))) continue;
    if (!finitef(m.mean[i]) || !finitef(m.sd[i]) || !(m.sd[i] > 0.0f)) return false;
  }
  return true;
}

uint32_t baselineCrc(const BaselineModel& m) {
  return crc32(reinterpret_cast<const uint8_t*>(&m), offsetof(BaselineModel, crc));
}

} // namespace mm
