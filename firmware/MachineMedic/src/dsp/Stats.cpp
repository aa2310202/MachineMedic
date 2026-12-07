// =============================================================================
//  MachineMedic - Stats.cpp
//  Time-domain statistics (mean, RMS, peak, crest factor, skewness, kurtosis)
//  and an in-place median (quickselect).
//
//  Two passes: the mean is computed exactly in integer counts (int16 input),
//  then the central moments of d = x - mean.  The moment sums are accumulated
//  in blocks of 256 samples whose partial sums are added to the totals; this
//  keeps the float rounding error at ~(256 + n/256)*eps instead of n*eps, so
//  kurtosis stays accurate for 16k-sample audio records without double math.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Dsp.h"

namespace mm {
namespace dsp {

namespace {

const uint32_t kBlock = 256;

TimeStats nanStats() {
  TimeStats t;
  t.mean = t.rms = t.peak = t.p2p = t.crest = t.kurtosis = t.skewness = t.minV = t.maxV = NAN;
  return t;
}

// Shared finish: moments are in input units (counts for int16), then scaled.
TimeStats finish(float meanIn, float minIn, float maxIn, float s2, float s3, float s4,
                 uint32_t n, float scale, float bias) {
  TimeStats t;
  const float invN = 1.0f / (float)n;
  const float m2 = s2 * invN, m3 = s3 * invN, m4 = s4 * invN;
  const float as = fabsf(scale);
  float lo = minIn * scale + bias, hi = maxIn * scale + bias;
  if (scale < 0.0f) { const float tmp = lo; lo = hi; hi = tmp; }
  t.mean = meanIn * scale + bias;
  t.minV = lo;
  t.maxV = hi;
  t.p2p = hi - lo;
  t.rms = sqrtf(m2) * as;
  const float dHi = maxIn - meanIn, dLo = meanIn - minIn;
  t.peak = ((dHi > dLo) ? dHi : dLo) * as;
  if (m2 > 0.0f && t.rms > 0.0f) {
    t.crest = t.peak / t.rms;
    t.kurtosis = m4 / (m2 * m2);
    t.skewness = m3 / (m2 * sqrtf(m2));
    if (scale < 0.0f) t.skewness = -t.skewness;
  } else {                                  // constant signal: shape factors undefined
    t.crest = NAN;
    t.kurtosis = NAN;
    t.skewness = NAN;
  }
  return t;
}

inline void swapF(float& a, float& b) { const float t = a; a = b; b = t; }

// k-th smallest (0-based) of a[0..n-1]; partially reorders a.
// Hoare partition with median-of-three pivot -> O(n) on typical spectra and
// no quadratic blow-up on sorted input.
float selectKth(float* a, int32_t n, int32_t k) {
  int32_t lo = 0, hi = n - 1;
  while (lo < hi) {
    const int32_t mid = lo + (hi - lo) / 2;
    if (a[mid] < a[lo]) swapF(a[mid], a[lo]);
    if (a[hi] < a[lo]) swapF(a[hi], a[lo]);
    if (a[hi] < a[mid]) swapF(a[hi], a[mid]);
    const float pivot = a[mid];
    int32_t i = lo, j = hi;
    while (i <= j) {
      while (a[i] < pivot) ++i;
      while (a[j] > pivot) --j;
      if (i <= j) {
        swapF(a[i], a[j]);
        ++i;
        --j;
      }
    }
    if (k <= j) hi = j;
    else if (k >= i) lo = i;
    else return a[k];                      // j < k < i: equal to the pivot
  }
  return a[k];
}

} // namespace

TimeStats timeStatsI16(const int16_t* src, uint32_t n, uint8_t stride, float scale, float bias) {
  if (!src || n == 0 || stride == 0) return nanStats();
  int64_t sum = 0;
  int32_t mn = 32767, mx = -32768;
  for (uint32_t i = 0; i < n; ++i) {
    const int32_t v = src[(size_t)i * stride];
    sum += v;
    if (v < mn) mn = v;
    if (v > mx) mx = v;
  }
  const float m = (float)sum / (float)n;
  float s2 = 0.0f, s3 = 0.0f, s4 = 0.0f;
  uint32_t i = 0;
  while (i < n) {
    const uint32_t end = (n - i > kBlock) ? i + kBlock : n;
    float b2 = 0.0f, b3 = 0.0f, b4 = 0.0f;
    for (; i < end; ++i) {
      const float d = (float)src[(size_t)i * stride] - m;
      const float d2 = d * d;
      b2 += d2;
      b3 += d2 * d;
      b4 += d2 * d2;
    }
    s2 += b2;
    s3 += b3;
    s4 += b4;
  }
  return finish(m, (float)mn, (float)mx, s2, s3, s4, n, scale, bias);
}

TimeStats timeStatsF(const float* x, uint32_t n) {
  if (!x || n == 0) return nanStats();
  float sum = 0.0f, mn = x[0], mx = x[0];
  uint32_t i = 0;
  while (i < n) {
    const uint32_t end = (n - i > kBlock) ? i + kBlock : n;
    float b = 0.0f;
    for (; i < end; ++i) {
      const float v = x[i];
      b += v;
      if (v < mn) mn = v;
      if (v > mx) mx = v;
    }
    sum += b;
  }
  const float m = sum / (float)n;
  float s2 = 0.0f, s3 = 0.0f, s4 = 0.0f;
  i = 0;
  while (i < n) {
    const uint32_t end = (n - i > kBlock) ? i + kBlock : n;
    float b2 = 0.0f, b3 = 0.0f, b4 = 0.0f;
    for (; i < end; ++i) {
      const float d = x[i] - m;
      const float d2 = d * d;
      b2 += d2;
      b3 += d2 * d;
      b4 += d2 * d2;
    }
    s2 += b2;
    s3 += b3;
    s4 += b4;
  }
  return finish(m, mn, mx, s2, s3, s4, n, 1.0f, 0.0f);
}

float medianInPlace(float* x, uint32_t n) {
  if (!x || n == 0) return NAN;
  if (n == 1) return x[0];
  const int32_t k = (int32_t)(n / 2);
  const float upper = selectKth(x, (int32_t)n, k);
  if (n & 1u) return upper;
  // even n: the lower middle element is the maximum of the left partition
  float lower = x[0];
  for (int32_t i = 1; i < k; ++i)
    if (x[i] > lower) lower = x[i];
  return 0.5f * (lower + upper);
}

} // namespace dsp
} // namespace mm
