// =============================================================================
//  MachineMedic - BumpTest.cpp
//  Impact ("bump") test: natural frequencies from averaged hit spectra.
//
//  Per hit: mean removal, then the DECAYING half of a Hann window,
//  w[i] = 0.5 (1 + cos(pi i / n)) - 1 at the trigger, 0 at the end of the
//  record.  The impact response is strongest right after the trigger, so a
//  symmetric window would throw most of it away; the half-Hann keeps the
//  start and only forces the tail to zero (no truncation leakage), like the
//  exponential window of modal testing.  Records shorter than BUMP_N are
//  zero-padded, so every hit lands on the same BUMP_N-point grid.
//  The RMS amplitude spectra (coherent-gain corrected, as everywhere in
//  MachineMedic) are averaged in power: hits differ in strength and phase,
//  power averaging keeps the modes and smooths the noise.
//
//  finalize(): local maxima in [max(2 Hz, 3 bins), 0.45 fs] that are
//  >= 12 dB above the median of that band and have >= 6 dB topographic
//  prominence (height above the higher of the valleys towards the next
//  higher maximum); the 5 strongest are reported sorted by frequency.  Damping from the half-power (-3 dB) bandwidth:
//    zeta = df_3dB / (2 fn),
//  with the taper's own half-power width (1.28 bins, ENBW 1.50 bins)
//  removed in quadrature; lines narrower than 1.3x that width are not
//  resolved (NAN), and so are lines whose -3 dB points run into a neighbour.
//  Verified offline: zeta 0.5 / 1 / 2 / 5 % at 50 Hz (800 Hz, 2048 points)
//  reads 0.53 / 1.06 / 2.03 / 5.03 %.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "BumpTest.h"
#include <math.h>
#include "../core/Settings.h"   // WindowType
#include "../dsp/Dsp.h"

namespace mm {

namespace {

const float kTaperHalfPower = 1.28f;  // half-Hann -3 dB full width (bins)
const float kMinPromDb = 6.0f;       // topographic prominence of a mode
const float kFloorRatio = 4.0f;      // ... and >= 12 dB above the median of the band
const uint8_t kMaxModes = 5;

// Fractional peak offset from a parabola through the log amplitudes.
float logParabola(float a, float b, float c) {
  if (!(a > 0.0f) || !(b > 0.0f) || !(c > 0.0f)) return 0.0f;
  const float la = logf(a), lb = logf(b), lc = logf(c);
  const float den = la - 2.0f * lb + lc;
  if (!(den < 0.0f)) return 0.0f;
  float d = 0.5f * (la - lc) / den;
  return (d > 0.5f) ? 0.5f : (d < -0.5f ? -0.5f : d);
}

// Half-power bandwidth around bin k of amplitude spectrum a -> damping in %.
float halfPowerDampingPct(const float* a, uint16_t nb, float df, float fn, int32_t k) {
  if (k < 2 || k > (int32_t)nb - 3 || !(fn > 0.0f)) return NAN;
  const float thr = a[k] * 0.70710678f;
  int32_t l = k;
  while (l > 1 && a[l - 1] >= thr) {
    if (a[l - 1] > a[l]) return NAN;                   // rising again: merged with a neighbour
    --l;
  }
  int32_t r = k;
  while (r < (int32_t)nb - 2 && a[r + 1] >= thr) {
    if (a[r + 1] > a[r]) return NAN;
    ++r;
  }
  if (l <= 1 || r >= (int32_t)nb - 2) return NAN;
  // linear interpolation of the -3 dB crossings
  const float fl = ((float)(l - 1) + (thr - a[l - 1]) / (a[l] - a[l - 1])) * df;
  const float fr = ((float)r + (a[r] - thr) / (a[r] - a[r + 1])) * df;
  const float bw = fr - fl;
  const float wbw = kTaperHalfPower * df;
  if (!(bw > 1.3f * wbw)) return NAN;                  // not resolved by the record length
  const float corr = sqrtf(bw * bw - wbw * wbw);
  return 100.0f * corr / (2.0f * fn);
}

} // namespace

void BumpAnalyzer::reset() {
  hits_ = 0;
  df_ = 0.0f;
  nb_ = 0;
  for (uint16_t i = 0; i < BUMP_BINS; ++i) avg_[i] = 0.0f;
}

bool BumpAnalyzer::addHit(const int16_t* data, uint16_t n, uint8_t stride, uint8_t channel,
                          float fs, float lsbToG) {
  if (!data || n < 64 || stride == 0 || channel >= stride || !(fs > 0.0f) || !(lsbToG > 0.0f))
    return false;
  if (n > BUMP_N) n = BUMP_N;
  const float df = fs / (float)BUMP_N;
  if (hits_ > 0 && fabsf(df - df_) > 1e-5f * df) return false;   // other rate: reset() first

  float* x = dsp::workA();
  int64_t sum = 0;
  for (uint16_t i = 0; i < n; ++i) sum += data[(size_t)i * stride + channel];
  const float mean = (float)sum / (float)n;
  float s1 = 0.0f;
  for (uint16_t i = 0; i < n; ++i) {
    // second half of a periodic Hann of length 2n = cos^2 taper from 1 to 0
    const float w = dsp::windowValue(WIN_HANN, (uint32_t)i + n, 2u * (uint32_t)n);
    s1 += w;
    x[i] = ((float)data[(size_t)i * stride + channel] - mean) * lsbToG * w;
  }
  for (uint16_t i = n; i < BUMP_N; ++i) x[i] = 0.0f;
  dsp::rfft(x, BUMP_N);
  dsp::rmsAmplitudeInPlace(x, BUMP_N, s1);

  const float wNew = 1.0f / (float)(hits_ + 1);      // running power mean
  for (uint16_t k = 0; k < BUMP_BINS; ++k) {
    const float pOld = (hits_ > 0) ? avg_[k] * avg_[k] : 0.0f;
    avg_[k] = sqrtf(pOld * (1.0f - wNew) + x[k] * x[k] * wNew);
  }
  if (hits_ < 255) ++hits_;
  df_ = df;
  nb_ = BUMP_BINS;
  return true;
}

bool BumpAnalyzer::finalize(BumpResult& out, uint32_t timeUnix) {
  out.valid = false;
  out.hits = hits_;
  out.count = 0;
  out.timeUnix = timeUnix;
  for (uint8_t i = 0; i < kMaxModes; ++i) {
    out.freqHz[i] = NAN;
    out.ampG[i] = NAN;
    out.dampingPct[i] = NAN;
  }
  if (hits_ == 0 || nb_ < 16 || !(df_ > 0.0f)) return false;

  const float fs = df_ * (float)BUMP_N;
  const float fLo = (2.0f > 3.0f * df_) ? 2.0f : 3.0f * df_;
  int32_t k0 = (int32_t)ceilf(fLo / df_), k1 = (int32_t)floorf(0.45f * fs / df_);
  if (k1 > (int32_t)nb_ - 2) k1 = (int32_t)nb_ - 2;
  if (k1 - k0 < 8) return false;
  float scratch[256];
  const float floorAmp = dsp::medianFloor(avg_, nb_, (uint32_t)k0, (uint32_t)k1, scratch, 256);
  const float minAmp = kFloorRatio * floorAmp;

  // Topographic prominence: a mode is a local maximum that stands kMinPromDb
  // above the higher of the two valleys separating it from the next higher
  // maximum on either side.  (A median floor would not work here: a damped
  // mode's skirt is often wider than any local floor window.)
  const float promRatio = dsp::cdbToAmp((int16_t)(kMinPromDb * 100.0f));
  int32_t kSel[kMaxModes];
  uint8_t ns = 0;
  for (int32_t k = k0; k <= k1; ++k) {
    const float a = avg_[k];
    if (!(a > avg_[k - 1]) || a < avg_[k + 1] || !(a >= minAmp)) continue;
    float lMin = a, rMin = a;
    int32_t j = k - 1;
    for (; j >= k0 && avg_[j] <= a; --j) if (avg_[j] < lMin) lMin = avg_[j];   // to the band edge if
    j = k + 1;
    for (; j <= k1 && avg_[j] <= a; ++j) if (avg_[j] < rMin) rMin = avg_[j];   // nothing is higher
    const float col = (lMin > rMin) ? lMin : rMin;
    if (!(a >= promRatio * col)) continue;
    // keep the kMaxModes strongest (by bin amplitude)
    if (ns == kMaxModes && a <= avg_[kSel[ns - 1]]) continue;
    int pos = (ns < kMaxModes) ? ns : ns - 1;
    while (pos > 0 && avg_[kSel[pos - 1]] < a) {
      if (pos < kMaxModes) kSel[pos] = kSel[pos - 1];
      --pos;
    }
    kSel[pos] = k;
    if (ns < kMaxModes) ++ns;
  }
  // ascending frequency
  for (uint8_t i = 1; i < ns; ++i) {
    const int32_t v = kSel[i];
    int j = i - 1;
    while (j >= 0 && kSel[j] > v) { kSel[j + 1] = kSel[j]; --j; }
    kSel[j + 1] = v;
  }
  for (uint8_t i = 0; i < ns; ++i) {
    const int32_t k = kSel[i];
    const float fn = ((float)k + logParabola(avg_[k - 1], avg_[k], avg_[k + 1])) * df_;
    out.freqHz[i] = fn;
    out.ampG[i] = avg_[k];
    out.dampingPct[i] = halfPowerDampingPct(avg_, nb_, df_, fn, k);
  }
  out.count = ns;
  out.valid = ns > 0;
  return out.valid;
}

const float* BumpAnalyzer::spectrum(uint16_t& nbins, float& df) const {
  nbins = nb_;
  df = df_;
  return avg_;
}

float bumpNearestNatural(const BumpResult& r, float fHz, float tolPct) {
  if (!r.valid || !(fHz > 0.0f) || !(tolPct >= 0.0f)) return NAN;
  float best = NAN, bestD = 0.0f;
  const uint8_t cnt = (r.count < 5) ? r.count : (uint8_t)5;
  for (uint8_t i = 0; i < cnt; ++i) {
    const float fn = r.freqHz[i];
    if (!(fn > 0.0f)) continue;
    const float d = fabsf(fHz - fn);
    if (d <= 0.01f * tolPct * fn && (best != best || d < bestD)) {
      best = fn;
      bestD = d;
    }
  }
  return best;
}

} // namespace mm
