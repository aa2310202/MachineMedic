// =============================================================================
//  MachineMedic - Filters.cpp
//  Biquad designs (RBJ "Audio EQ Cookbook", bilinear transform with
//  pre-warping, so the -3 dB / centre frequencies land exactly where asked)
//  and the 4th-order Butterworth cascades used by the envelope detector.
//
//  Butterworth 4th order = two 2nd-order sections with
//    Q1 = 1/(2 cos(pi/8))  = 0.5411961,  Q2 = 1/(2 cos(3pi/8)) = 1.3065630
//  pre-warped to the same corner -> |H(fc)| = Q1*Q2 = 1/sqrt(2) (-3.01 dB).
//
//  Numerics: 1 - cos(w0) is computed as 2 sin^2(w0/2), which keeps the
//  low-pass numerator accurate for corners far below Nyquist in float.
//  Out-of-range corners degrade gracefully instead of producing unstable
//  coefficients: a low-pass at/above Nyquist passes everything, a high-pass at
//  <= 0 Hz passes everything, a high-pass at/above Nyquist blocks everything.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Dsp.h"

namespace mm {
namespace dsp {

namespace {

const float kQ1 = 0.54119610f;
const float kQ2 = 1.30656296f;
const float kMaxFrac = 0.4999f;         // highest usable corner as a fraction of fs

inline void setIdentity(Biquad& b) {
  b.b0 = 1.0f; b.b1 = 0.0f; b.b2 = 0.0f; b.a1 = 0.0f; b.a2 = 0.0f;
  b.reset();
}

inline void setZero(Biquad& b) {
  b.b0 = 0.0f; b.b1 = 0.0f; b.b2 = 0.0f; b.a1 = 0.0f; b.a2 = 0.0f;
  b.reset();
}

// Common RBJ quantities for corner fc at rate fs with quality q.
struct Rbj {
  float cs, omc, alpha, a0inv;
};

inline Rbj rbj(float fs, float fc, float q) {
  Rbj r;
  const float w0 = TWO_PI_F * fc / fs;
  const float sh = sinf(0.5f * w0);
  r.cs = cosf(w0);
  r.omc = 2.0f * sh * sh;                 // 1 - cos(w0), accurate for small w0
  r.alpha = sinf(w0) / (2.0f * ((q > 0.05f) ? q : 0.05f));
  r.a0inv = 1.0f / (1.0f + r.alpha);
  return r;
}

} // namespace

void Biquad::lowpass(float fs, float fc, float q) {
  if (!(fs > 0.0f) || !(fc > 0.0f)) { setZero(*this); return; }
  if (fc >= kMaxFrac * fs) { setIdentity(*this); return; }
  const Rbj r = rbj(fs, fc, q);
  b0 = 0.5f * r.omc * r.a0inv;
  b1 = r.omc * r.a0inv;
  b2 = b0;
  a1 = -2.0f * r.cs * r.a0inv;
  a2 = (1.0f - r.alpha) * r.a0inv;
  reset();
}

void Biquad::highpass(float fs, float fc, float q) {
  if (!(fs > 0.0f)) { setZero(*this); return; }
  if (!(fc > 0.0f)) { setIdentity(*this); return; }
  if (fc >= kMaxFrac * fs) { setZero(*this); return; }
  const Rbj r = rbj(fs, fc, q);
  const float opc = 2.0f - r.omc;         // 1 + cos(w0)
  b0 = 0.5f * opc * r.a0inv;
  b1 = -opc * r.a0inv;
  b2 = b0;
  a1 = -2.0f * r.cs * r.a0inv;
  a2 = (1.0f - r.alpha) * r.a0inv;
  reset();
}

void Biquad::bandpass(float fs, float f0, float q) {
  if (!(fs > 0.0f) || !(f0 > 0.0f) || f0 >= kMaxFrac * fs) { setZero(*this); return; }
  const Rbj r = rbj(fs, f0, q);
  b0 = r.alpha * r.a0inv;                 // constant 0 dB peak gain at f0
  b1 = 0.0f;
  b2 = -b0;
  a1 = -2.0f * r.cs * r.a0inv;
  a2 = (1.0f - r.alpha) * r.a0inv;
  reset();
}

void BandPass4::design(float fs, float fLo, float fHi) {
  s[0].highpass(fs, fLo, kQ1);
  s[1].highpass(fs, fLo, kQ2);
  s[2].lowpass(fs, fHi, kQ1);
  s[3].lowpass(fs, fHi, kQ2);
}

void BandPass4::reset() {
  for (int i = 0; i < 4; ++i) s[i].reset();
}

void LowPass4::design(float fs, float fc) {
  s[0].lowpass(fs, fc, kQ1);
  s[1].lowpass(fs, fc, kQ2);
}

void LowPass4::reset() {
  s[0].reset();
  s[1].reset();
}

} // namespace dsp
} // namespace mm
