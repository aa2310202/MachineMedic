// =============================================================================
//  MachineMedic - Fft.cpp
//  Radix-2 complex FFT, real FFT (n/2-point complex FFT + split step) and the
//  conversion of the packed real spectrum to single-sided RMS amplitudes.
//
//  Design notes (Cortex-M4F @ 64 MHz, no data cache, zero-wait SRAM):
//   * Twiddles come from ONE quarter-wave sine table (1024 floats = 4 KB of
//     FLASH, resolution 2*pi/4096, SineTable.cpp) shared with the window
//     functions.  Every twiddle is an exact table value - no recurrence, so
//     no error build-up.
//   * Loop order "twiddle outside, butterflies inside": each twiddle is looked
//     up once per stage (n lookups per FFT in total) and the inner loop is a
//     plain multiply-add butterfly.  Strided access costs nothing here
//     because the M4 has no cache.
//   * Operation count: (n/2)*log2(n) butterflies; a 4096-point real FFT is a
//     2048-point complex FFT (11264 butterflies) + 1024 split iterations.
//   * Float only.  Accuracy vs. a double-precision DFT is ~1e-6 relative.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Dsp.h"
#include "DspPrivate.h"

namespace mm {
namespace dsp {

using detail::TRIG_N;

// The twiddle table is constant data (SineTable.cpp) - nothing to build any
// more; kept so callers need not know.
bool fftInit() {
  return true;
}

// In-place bit-reversal permutation of n complex (re,im) points.
static void bitReverse(float* d, uint32_t n) {
  uint32_t j = 0;
  for (uint32_t i = 0; i < n - 1; ++i) {
    if (i < j) {
      float* a = d + 2 * i;
      float* b = d + 2 * j;
      const float tr = a[0], ti = a[1];
      a[0] = b[0]; a[1] = b[1];
      b[0] = tr;   b[1] = ti;
    }
    uint32_t m = n >> 1;
    while (j & m) { j ^= m; m >>= 1; }
    j |= m;
  }
}

// Forward: X[k] = sum x[t] exp(-2*pi*i*k*t/n), unscaled.
// Inverse: conjugate twiddles and scaled by 1/n, so cfft(inverse) undoes
// cfft(forward) exactly (numpy.fft.ifft convention).
void cfft(float* data, uint16_t n, bool inverse) {
  if (!data || n < 2 || !detail::isPow2(n) || n > TRIG_N / 2) return;   // unsupported size: no-op
  bitReverse(data, n);

  for (uint32_t half = 1; half < n; half <<= 1) {
    const uint32_t span = half << 1;
    const uint32_t tstep = TRIG_N / span;                 // table steps per twiddle index
    // j = 0: twiddle = 1, no multiplications
    for (uint32_t i = 0; i < n; i += span) {
      float* a = data + 2 * i;
      float* b = a + 2 * half;
      const float br = b[0], bi = b[1];
      b[0] = a[0] - br;
      b[1] = a[1] - bi;
      a[0] += br;
      a[1] += bi;
    }
    for (uint32_t j = 1; j < half; ++j) {
      float s, c;
      detail::sinCosHalf(j * tstep, s, c);                // angle 2*pi*j/span in (0, pi)
      const float wr = c;
      const float wi = inverse ? s : -s;
      for (uint32_t i = j; i < n; i += span) {
        float* a = data + 2 * i;
        float* b = a + 2 * half;
        const float tr = wr * b[0] - wi * b[1];
        const float ti = wr * b[1] + wi * b[0];
        b[0] = a[0] - tr;
        b[1] = a[1] - ti;
        a[0] += tr;
        a[1] += ti;
      }
    }
  }

  if (inverse) {
    const float k = 1.0f / (float)n;
    for (uint32_t i = 0; i < 2u * n; ++i) data[i] *= k;
  }
}

// Real FFT via an n/2-point complex FFT of z[t] = x[2t] + i*x[2t+1] and the
// split  X[k] = Fe[k] + W^k Fo[k],  X[n/2-k] = conj(Fe[k] - W^k Fo[k])  with
//   Fe = (Z[k] + conj Z[m-k]) / 2,  Fo = (Z[k] - conj Z[m-k]) / 2i,
//   W = exp(-2*pi*i/n), m = n/2.
void rfft(float* data, uint16_t n) {
  if (!data || n < 16 || !detail::isPow2(n) || n > TRIG_N) return;      // unsupported size: no-op
  const uint32_t m = n / 2;
  cfft(data, (uint16_t)m, false);

  const float z0r = data[0], z0i = data[1];
  data[0] = z0r + z0i;                                   // X[0]   (real)
  data[1] = z0r - z0i;                                   // X[n/2] (real), packed into Im X[0]

  const uint32_t step = TRIG_N / n;
  for (uint32_t k = 1; k < m / 2; ++k) {
    float* p = data + 2 * k;
    float* q = data + 2 * (m - k);
    const float er = 0.5f * (p[0] + q[0]);
    const float ei = 0.5f * (p[1] - q[1]);
    const float orr = 0.5f * (p[1] + q[1]);
    const float oi = -0.5f * (p[0] - q[0]);
    float s, c;
    detail::sinCosHalf(k * step, s, c);                  // angle 2*pi*k/n < pi/2
    const float tr = c * orr + s * oi;                   // Re(W^k * Fo), W^k = c - i s
    const float ti = c * oi - s * orr;                   // Im(W^k * Fo)
    p[0] = er + tr;
    p[1] = ei + ti;
    q[0] = er - tr;
    q[1] = ti - ei;
  }
  // k = n/4 pairs with itself: X[n/4] = conj(Z[n/4])
  data[2 * (m / 2) + 1] = -data[2 * (m / 2) + 1];
}

// Packed rfft output -> single-sided RMS amplitude, written to data[0..n/2].
// Bin k only reads data[2k], data[2k+1] (>= index k), so ascending k never
// overwrites unread input; X[n/2] (stored in data[1]) is saved first.
void rmsAmplitudeInPlace(float* data, uint16_t n, float windowSum) {
  if (!data || n < 4 || !(windowSum > 0.0f)) return;
  const uint32_t h = n / 2;
  const float inv = 1.0f / windowSum;
  const float k2 = 1.41421356f * inv;                    // sqrt(2)/S1 for 0 < k < n/2
  const float nyq = data[1];
  data[0] = fabsf(data[0]) * inv;
  for (uint32_t k = 1; k < h; ++k) {
    const float re = data[2 * k];
    const float im = data[2 * k + 1];
    data[k] = sqrtf(re * re + im * im) * k2;
  }
  data[h] = fabsf(nyq) * inv;
}

} // namespace dsp
} // namespace mm
