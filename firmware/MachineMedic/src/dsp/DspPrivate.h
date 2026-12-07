// =============================================================================
//  MachineMedic - DspPrivate.h
//  INTERNAL helpers shared by the src/dsp translation units.  Not part of the
//  public DSP API (that is Dsp.h) - do not include from outside src/dsp.
//
//  * One quarter-wave sine table (MM_FFT_MAX_N/4 floats = 4 KB, constant
//    data in FLASH - SineTable.cpp) serves the FFT twiddles, the rfft split
//    step and the window functions, so no sinf/cosf is evaluated per sample
//    or per butterfly, and no RAM is spent on it.
//  * Fast log2/exp2 for the centi-dB encoding (~10x cheaper than
//    log10f/powf on the M4F, accurate to ~1e-7 relative - far below the
//    0.01 dB quantisation of the encoding).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <string.h>
#include "../config/Limits.h"

namespace mm {
namespace dsp {
namespace detail {

static const uint32_t TRIG_N = MM_FFT_MAX_N;   // angular resolution: one turn = TRIG_N steps
static const uint32_t TRIG_Q = TRIG_N / 4;     // quarter-wave table length (1024)
static_assert((TRIG_N & (TRIG_N - 1)) == 0 && TRIG_N >= 64, "MM_FFT_MAX_N must be a power of two");

extern const float g_sinQ[TRIG_Q];             // sin(2*pi*i/TRIG_N), i in [0, TRIG_Q) - SineTable.cpp

inline bool isPow2(uint32_t n) { return n != 0 && (n & (n - 1)) == 0; }

// sin(2*pi*i/TRIG_N) for i in [0, TRIG_Q]; the table stops one short of the
// quarter turn (keeps it at exactly 4 KB), sin(pi/2) = 1 is supplied here.
inline float qsin(uint32_t i) { return (i < TRIG_Q) ? g_sinQ[i] : 1.0f; }

// cos(2*pi*idx/TRIG_N) for any idx (wraps modulo one turn).
inline float cosTurn(uint32_t idx) {
  idx &= (TRIG_N - 1);
  const uint32_t r = idx & (TRIG_Q - 1);
  switch (idx / TRIG_Q) {
    case 0:  return qsin(TRIG_Q - r);
    case 1:  return -qsin(r);
    case 2:  return -qsin(TRIG_Q - r);
    default: return qsin(r);
  }
}

// sin and cos of 2*pi*idx/TRIG_N for idx in [0, TRIG_N/2] (upper half circle).
inline void sinCosHalf(uint32_t idx, float& s, float& c) {
  if (idx <= TRIG_Q) {
    s = qsin(idx);
    c = qsin(TRIG_Q - idx);
  } else {
    const uint32_t j = idx - TRIG_Q;
    s = qsin(TRIG_Q - j);
    c = -qsin(j);
  }
}

// log2(x) for finite x > 0 in the normal range (callers screen 0/NaN/inf).
// x = m * 2^e with m folded into [sqrt(0.5), sqrt(2)); ln(m) from the
// atanh series in t = (m-1)/(m+1), |t| <= 0.1716 -> 5 terms give < 1e-9.
inline float fastLog2(float x) {
  uint32_t bits;
  memcpy(&bits, &x, sizeof bits);
  int32_t e = (int32_t)((bits >> 23) & 0xFFu) - 127;
  bits = (bits & 0x007FFFFFu) | 0x3F800000u;        // mantissa -> [1, 2)
  float m;
  memcpy(&m, &bits, sizeof m);
  if (m > 1.41421356f) { m *= 0.5f; ++e; }
  const float t = (m - 1.0f) / (m + 1.0f);
  const float t2 = t * t;
  const float lnm = t * (2.0f + t2 * (0.66666667f + t2 * (0.4f + t2 * (0.28571429f + t2 * 0.22222222f))));
  return (float)e + lnm * 1.44269504f;               // ln -> log2
}

// 2^y for y in [-126, 127].  y = i + f with i = round(y), |f| <= 0.5;
// 2^f from a degree-6 Taylor series of exp(f*ln2) (error < 2e-7).
inline float fastExp2(float y) {
  if (y < -126.0f) return 0.0f;
  if (y > 127.0f) y = 127.0f;
  int32_t i = (int32_t)(y + (y >= 0.0f ? 0.5f : -0.5f));
  const float r = (y - (float)i) * 0.69314718f;
  const float p = 1.0f + r * (1.0f + r * (0.5f + r * (0.16666667f + r * (0.041666667f +
                  r * (0.0083333333f + r * 0.0013888889f)))));
  if (i < -126) return 0.0f;
  const uint32_t bits = (uint32_t)(i + 127) << 23;
  float s;
  memcpy(&s, &bits, sizeof s);
  return p * s;
}

// 20*log10(ratio) using fastLog2 (ratio > 0 finite).  20*log10(2) = 6.0206.
inline float fastDb20(float ratio) { return 6.02059991f * fastLog2(ratio); }

} // namespace detail
} // namespace dsp
} // namespace mm
