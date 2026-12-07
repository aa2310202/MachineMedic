// =============================================================================
//  MachineMedic - Window.cpp
//  Spectral windows (periodic / "DFT-even" cosine sums) and the windowed
//  int16 -> float loader used in front of every FFT.
//
//  w(theta) = sum_k b_k cos(k*theta), theta = 2*pi*i/n (periodic: the window
//  repeats with period n, which is what an n-point DFT sees).  Coefficients:
//    Hann      0.5, -0.5                                     ENBW 1.500 bins
//    Hamming   0.54, -0.46                                   ENBW 1.363
//    Blackman  0.42, -0.5, 0.08                              ENBW 1.727
//    Flat-top  0.21557895, -0.41663158, 0.277263158,
//              -0.083578947, 0.006947368 (MATLAB flattopwin) ENBW 3.770
//              (scalloping < 0.02 dB -> amplitude-accurate between bins)
//    Rect      1                                             ENBW 1.000
//  For a periodic cosine sum with n > 2*K the sums are exact closed forms:
//    S1 = n*b0,  S2 = n*(b0^2 + sum_{k>=1} b_k^2 / 2)
//  so windowInfo() costs nothing and matches the sampled window exactly.
//
//  Cost: the window is generated from the shared quarter-wave table using its
//  four-fold symmetry (one table lookup per 4 samples), then applied in a
//  single multiply pass - no sinf/cosf per sample.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Dsp.h"
#include "DspPrivate.h"
#include "../core/Settings.h"

namespace mm {
namespace dsp {

namespace {

struct CosSum {
  uint8_t terms;
  float b[5];
};

const CosSum kWindows[WIN_COUNT] = {
  {2, {0.5f, -0.5f, 0.0f, 0.0f, 0.0f}},                                        // WIN_HANN
  {2, {0.54f, -0.46f, 0.0f, 0.0f, 0.0f}},                                      // WIN_HAMMING
  {3, {0.42f, -0.5f, 0.08f, 0.0f, 0.0f}},                                      // WIN_BLACKMAN
  {5, {0.21557895f, -0.41663158f, 0.277263158f, -0.083578947f, 0.006947368f}}, // WIN_FLATTOP
  {1, {1.0f, 0.0f, 0.0f, 0.0f, 0.0f}},                                         // WIN_RECT
};

// Unknown window ids fall back to Hann (the default) rather than failing.
inline const CosSum& coeffs(uint8_t type) {
  return kWindows[(type < WIN_COUNT) ? type : (uint8_t)WIN_HANN];
}

inline float evalCosSum(const CosSum& w, float c) {
  // Chebyshev recurrence: cos((k+1)t) = 2 cos t cos(kt) - cos((k-1)t)
  float sum = w.b[0];
  float ckm1 = 1.0f, ck = c;
  for (uint8_t k = 1; k < w.terms; ++k) {
    sum += w.b[k] * ck;
    const float cn = 2.0f * c * ck - ckm1;
    ckm1 = ck;
    ck = cn;
  }
  return sum;
}

inline bool tableSize(uint32_t n) { return detail::isPow2(n) && n >= 4 && n <= detail::TRIG_N; }

// dst[0..n-1] = window.  For table sizes the cosine sum is split into its
// even (E) and odd (O) harmonic parts:  w(t) = w(2pi-t) = E+O and
// w(pi-t) = w(pi+t) = E-O, so one quarter of the samples is evaluated.
void fillWindow(uint8_t type, uint32_t n, float* dst) {
  const CosSum& w = coeffs(type);
  if (w.terms == 1) {
    for (uint32_t i = 0; i < n; ++i) dst[i] = 1.0f;
    return;
  }
  if (tableSize(n)) {
    const uint32_t step = detail::TRIG_N / n, q = n / 4, h = n / 2;
    for (uint32_t i = 0; i <= q; ++i) {
      const float c = detail::qsin(detail::TRIG_Q - i * step);   // cos(2*pi*i/n)
      float e = w.b[0], o = 0.0f;
      float ckm1 = 1.0f, ck = c;
      for (uint8_t k = 1; k < w.terms; ++k) {
        if (k & 1) o += w.b[k] * ck; else e += w.b[k] * ck;
        const float cn = 2.0f * c * ck - ckm1;
        ckm1 = ck;
        ck = cn;
      }
      dst[i] = e + o;
      dst[h - i] = e - o;
      dst[h + i] = e - o;
      if (i) dst[n - i] = e + o;
    }
    return;
  }
  for (uint32_t i = 0; i < n; ++i) dst[i] = windowValue(type, i, n);
}

} // namespace

float windowValue(uint8_t windowType, uint32_t i, uint32_t n) {
  const CosSum& w = coeffs(windowType);
  if (n == 0) return 0.0f;
  if (w.terms == 1 || n == 1) return 1.0f;
  i %= n;
  float c;
  if (tableSize(n)) {
    c = detail::cosTurn(i * (detail::TRIG_N / n));
  } else {
    c = cosf(TWO_PI_F * ((float)i / (float)n));
  }
  return evalCosSum(w, c);
}

WindowInfo windowInfo(uint8_t windowType, uint32_t n) {
  WindowInfo wi;
  if (n == 0) {
    wi.sum = wi.sumSq = 0.0f;
    wi.enbwBins = NAN;
    wi.coherentGain = NAN;
    return wi;
  }
  const CosSum& w = coeffs(windowType);
  if (n > 2u * (uint32_t)(w.terms - 1)) {
    float sq = w.b[0] * w.b[0];
    for (uint8_t k = 1; k < w.terms; ++k) sq += 0.5f * w.b[k] * w.b[k];
    wi.sum = (float)n * w.b[0];
    wi.sumSq = (float)n * sq;
  } else {                                     // tiny n: sum the samples
    float s1 = 0.0f, s2 = 0.0f;
    for (uint32_t i = 0; i < n; ++i) {
      const float v = windowValue(windowType, i, n);
      s1 += v;
      s2 += v * v;
    }
    wi.sum = s1;
    wi.sumSq = s2;
  }
  wi.enbwBins = (wi.sum != 0.0f) ? (float)n * wi.sumSq / (wi.sum * wi.sum) : NAN;
  wi.coherentGain = wi.sum / (float)n;
  return wi;
}

WindowInfo loadWindowedI16(const int16_t* src, uint8_t stride, uint32_t n,
                           float scale, float bias, uint8_t windowType,
                           float* dst, float* meanOut) {
  const WindowInfo wi = windowInfo(windowType, n);
  if (!src || !dst || n == 0 || stride == 0) {
    if (meanOut) *meanOut = NAN;
    return wi;
  }
  // Mean in integer counts first (exact), so the gravity offset (~1 g on Z)
  // is removed before the window is applied - otherwise its leakage would
  // dominate the lowest bins.
  int64_t sum = 0;
  for (uint32_t i = 0; i < n; ++i) sum += src[(size_t)i * stride];
  const float meanC = (float)sum / (float)n;
  if (meanOut) *meanOut = meanC * scale + bias;

  fillWindow(windowType, n, dst);
  for (uint32_t i = 0; i < n; ++i)
    dst[i] *= ((float)src[(size_t)i * stride] - meanC) * scale;
  return wi;
}

} // namespace dsp
} // namespace mm
