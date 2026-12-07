// =============================================================================
//  MachineMedic - Envelope.cpp
//  Amplitude demodulation ("enveloping") for bearing / impact detection:
//    x -> band-pass [fLo, fHi] (BandPass4) -> |.| (full-wave rectifier)
//      -> low-pass 0.4*fs/decim (LowPass4) -> keep every decim-th sample
//      -> remove the mean.
//  Periodic impacts (a defect hitting the rolling elements) ring a structural
//  resonance; the band-pass isolates the ringing, the rectifier + low-pass
//  recover its repetition rate, and the envelope SPECTRUM shows lines at the
//  defect frequency and its harmonics.
//
//  Implementation details
//   * The record mean is removed (in integer counts) before filtering, so the
//     gravity offset does not hit the band-pass as a huge step.
//   * Filter start-up: the cascade is pre-warmed on a time-reversed lead-in
//     (x[W], x[W-1] .. x[1], then x[0], x[1] ...), i.e. a mirror extension of
//     the record, so the first output samples are already in steady state and
//     the start of the envelope carries no artificial transient.
//   * Band kurtosis/RMS are moments of the band-passed signal (its mean is 0
//     by construction), accumulated block-wise like Stats.cpp.
//   * Anti-aliasing before the decimation: rectified impacts have strong
//     envelope harmonics far above the analysed range, and a single 4th-order
//     low-pass at 0.4*fsOut only attenuates content at 0.87*fsOut by ~27 dB -
//     it folds back to 0.13*fsOut as a ghost line right where the defect lines
//     are read.  When decimating, the low-pass is therefore run twice (8th
//     order: -28 dB at 0.6*fsOut, -54 dB at 0.87*fsOut, -0.8 dB at 0.3*fsOut).
//   * Note: |x| has harmonics around 2*f; with a band close to Nyquist (e.g.
//     ADXL at 800 Hz ODR) they fold back below Nyquist and can leave weak
//     "ghost" lines at |fs - 2 f_res| +/- k*f_defect.  Defect matching is done
//     at the expected frequencies only, so this rarely matters; a higher ODR
//     (or the acoustic envelope) removes it.
//   Cost per input sample: 6 biquads (8 when decimating) + rectifier + 2
//   moments (~120-200 cycles on the M4F, i.e. ~8-13 ms for 4096 samples).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Dsp.h"

namespace mm {
namespace dsp {

uint16_t envelopeDecimation(float fs, uint32_t n, uint32_t cap, float minFsOut) {
  if (n == 0 || cap == 0) return 1;
  uint32_t dMin = (n + cap - 1) / cap;               // n/decim must fit the output buffer
  if (dMin < 1) dMin = 1;
  if (dMin > 65535u) return 65535u;
  if (!(fs > 0.0f) || !(minFsOut > 0.0f)) {
    // no bandwidth requirement: least decimation that fits, rounded up to a
    // power of two so that n/decim stays a power of two for power-of-two n
    uint32_t p = 1;
    while (p < dMin) p <<= 1;
    return (uint16_t)((p > 65535u) ? dMin : p);
  }
  const float r = fs / minFsOut;
  uint32_t dMax = (r >= 65535.0f) ? 65535u : (uint32_t)r;
  if (dMax < 1) dMax = 1;
  if (dMax < dMin) return (uint16_t)dMin;            // the buffer limit wins (bandwidth reduced)
  // Largest decimation that still meets minFsOut (least CPU for the envelope
  // FFT, strongest anti-alias low-pass) and leaves a power of two of output
  // samples: the envelope FFT uses the largest power of two of them, so the
  // 12288-sample audio record (one mic alone) decimated by 16 = 768 samples
  // would lose a third of the record (and resolution); by 12 = 1024 uses all
  // of it.  Otherwise the largest power-of-two decimation, as before.
  if (dMax - dMin < 4096u) {
    for (uint32_t d = dMax; d >= dMin && d > 0; --d) {
      if (n % d) continue;
      const uint32_t m = n / d;
      if ((m & (m - 1u)) == 0u) return (uint16_t)d;
    }
  }
  uint32_t p = 1;
  while (p * 2u <= dMax) p <<= 1;
  return (uint16_t)((p >= dMin) ? p : dMax);
}

uint32_t envelopeI16(const int16_t* src, uint32_t n, uint8_t stride, float scale,
                     float fs, float fLo, float fHi, uint16_t decim,
                     float* out, uint32_t cap, float* fsOut,
                     float* bandKurtosis, float* bandRmsOut) {
  if (fsOut) *fsOut = NAN;
  if (bandKurtosis) *bandKurtosis = NAN;
  if (bandRmsOut) *bandRmsOut = NAN;
  if (!src || !out || n < 16 || stride == 0 || cap == 0 || decim == 0 || !(fs > 0.0f)) return 0;
  if (fHi > 0.49f * fs) fHi = 0.49f * fs;
  if (!(fLo > 0.0f) || !(fHi > fLo)) return 0;

  BandPass4 bp;
  bp.design(fs, fLo, fHi);
  const float fcLp = 0.4f * fs / (float)decim;
  LowPass4 lp, lp2;                                  // lp2: extra anti-alias stage
  lp.design(fs, fcLp);
  lp2.design(fs, fcLp);
  const bool aa2 = decim > 1;

  int64_t sum = 0;
  for (uint32_t i = 0; i < n; ++i) sum += src[(size_t)i * stride];
  const float meanC = (float)sum / (float)n;

  // Mirror pre-warm: a few time constants of the slowest section.
  uint32_t warm = (uint32_t)(3.0f * fs / fLo + 3.0f * fs / fcLp) + 8u;
  if (warm > n - 1) warm = n - 1;
  for (uint32_t i = warm; i >= 1; --i) {
    const float x = ((float)src[(size_t)i * stride] - meanC) * scale;
    const float e = lp.process(fabsf(bp.process(x)));
    if (aa2) lp2.process(e);
  }

  const uint32_t kBlock = 256;
  float s2 = 0.0f, s4 = 0.0f, b2 = 0.0f, b4 = 0.0f;
  uint32_t inBlock = 0, count = 0, phase = 0;
  for (uint32_t i = 0; i < n; ++i) {
    const float x = ((float)src[(size_t)i * stride] - meanC) * scale;
    const float y = bp.process(x);
    const float y2 = y * y;
    b2 += y2;
    b4 += y2 * y2;
    if (++inBlock == kBlock) { s2 += b2; s4 += b4; b2 = b4 = 0.0f; inBlock = 0; }
    float e = lp.process(fabsf(y));
    if (aa2) e = lp2.process(e);
    if (++phase == decim) {
      phase = 0;
      if (count < cap) out[count++] = e;
    }
  }
  s2 += b2;
  s4 += b4;

  if (count > 0) {
    float m = 0.0f;
    for (uint32_t i = 0; i < count; ++i) m += out[i];
    m /= (float)count;
    for (uint32_t i = 0; i < count; ++i) out[i] -= m;
  }
  const float m2 = s2 / (float)n, m4 = s4 / (float)n;
  if (fsOut) *fsOut = fs / (float)decim;
  if (bandRmsOut) *bandRmsOut = sqrtf(m2);
  if (bandKurtosis) *bandKurtosis = (m2 > 0.0f) ? m4 / (m2 * m2) : NAN;
  return count;
}

} // namespace dsp
} // namespace mm
