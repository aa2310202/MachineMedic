// =============================================================================
//  MachineMedic - SpectrumTools.cpp
//  Operations on single-sided RMS amplitude spectra (see Dsp.h):
//  band RMS, tone RMS, median noise floors, tone prominence, peak search,
//  acceleration -> velocity -> displacement, A-weighting and the centi-dB
//  storage encoding.
//
//  Floors and prominences
//    The "floor" around a bin is the MEDIAN amplitude of a window of bins:
//    robust against the lines themselves, cheap (quickselect) and
//    unbiased by a few strong components.  Prominence/SNR = 20 log10(peak bin
//    amplitude / floor).  (Peak-bin rather than power-summed amplitude so that
//    a noise-only spectrum does not read systematically high.)
//    findPeaks() uses windows of +/-max(8 bins, 4*ENBW, ~8 % of f) that are
//    re-evaluated block-wise (about 100 medians for a 2049-bin spectrum),
//    and clipped to the search range so that zeroed out-of-band bins (e.g.
//    below the velocity band) never pull the floor down.
//
//  Cost: no log10f/powf per bin anywhere - thresholds are compared in the
//  linear domain and dB values use the fast log2 of DspPrivate.h.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Dsp.h"
#include "DspPrivate.h"

namespace mm {
namespace dsp {

namespace {

const float kBinEps = 1e-4f;   // guards ceil/floor of f/df against float jitter

// Keeps float -> int conversions defined for NaN / huge inputs (NaN -> -1e9).
inline float clampBinArg(float x) {
  if (!(x > -1e9f)) return -1e9f;
  return (x > 1e9f) ? 1e9f : x;
}

inline int32_t ceilBin(float f, float df) {
  const float x = clampBinArg(f / df - kBinEps);
  int32_t k = (int32_t)x;
  if ((float)k < x) ++k;
  return k;
}

inline int32_t floorBin(float f, float df) {
  const float x = clampBinArg(f / df + kBinEps);
  int32_t k = (int32_t)x;
  if ((float)k > x) --k;
  return k;
}

inline int32_t roundBin(float f, float df) { return (int32_t)(f / df + 0.5f); }

inline int32_t clampI(int32_t v, int32_t lo, int32_t hi) { return v < lo ? lo : (v > hi ? hi : v); }

inline uint32_t ceilEnbw(float enbwBins) {
  if (!(enbwBins > 0.0f)) return 1;
  uint32_t g = (uint32_t)enbwBins;
  if ((float)g < enbwBins) ++g;
  return g ? g : 1;
}

// Median of amp[lo..hi] (inclusive, clipped to [rLo, rHi]) excluding
// [xLo, xHi]; subsampled with a constant stride if it exceeds `cap`.
float windowMedian(const float* amp, int32_t lo, int32_t hi, int32_t rLo, int32_t rHi,
                   int32_t xLo, int32_t xHi, float* scratch, uint32_t cap) {
  if (lo < rLo) lo = rLo;
  if (hi > rHi) hi = rHi;
  if (hi < lo || !scratch || cap == 0) return NAN;
  int32_t avail = hi - lo + 1;
  const int32_t eLo = (xLo > lo) ? xLo : lo, eHi = (xHi < hi) ? xHi : hi;
  if (eHi >= eLo) avail -= eHi - eLo + 1;
  if (avail <= 0) return NAN;
  const uint32_t stride = ((uint32_t)avail + cap - 1) / cap;
  uint32_t m = 0, skip = 0;
  for (int32_t k = lo; k <= hi; ++k) {
    if (k >= xLo && k <= xHi) continue;
    if (skip == 0) {
      scratch[m++] = amp[k];
      skip = stride - 1;
    } else {
      --skip;
    }
  }
  return medianInPlace(scratch, m);
}

// Index of the largest bin in [kLo, kHi] (both valid indices, kLo <= kHi).
inline int32_t argMax(const float* amp, int32_t kLo, int32_t kHi) {
  int32_t km = kLo;
  float best = amp[kLo];
  for (int32_t k = kLo + 1; k <= kHi; ++k)
    if (amp[k] > best) { best = amp[k]; km = k; }
  return km;
}

// Max-bin search window for a tone at fHz with tolerance tolHz (>= 1 bin),
// clipped to bins 1..nb-1.  false if fHz is outside the spectrum.
bool toneWindow(uint32_t nb, float df, float fHz, float tolHz, int32_t& kLo, int32_t& kHi) {
  if (!(df > 0.0f) || nb < 3 || !(fHz > 0.0f)) return false;
  const int32_t last = (int32_t)nb - 1;
  if (fHz > (float)last * df + 0.5f * df) return false;
  const float tol = (tolHz > df) ? tolHz : df;
  kLo = clampI(ceilBin(fHz - tol, df), 1, last);
  kHi = clampI(floorBin(fHz + tol, df), 1, last);
  if (kHi < kLo) kLo = kHi = clampI(roundBin(fHz, df), 1, last);
  return true;
}

// Power-summed RMS of +/-g bins around km divided by the ENBW (bins >= 1).
inline float powerSum(const float* amp, uint32_t nb, int32_t km, uint32_t g, float enbwBins) {
  const int32_t lo = clampI(km - (int32_t)g, 1, (int32_t)nb - 1);
  const int32_t hi = clampI(km + (int32_t)g, 1, (int32_t)nb - 1);
  float p = 0.0f;
  for (int32_t k = lo; k <= hi; ++k) p += amp[k] * amp[k];
  const float e = (enbwBins > 0.0f) ? enbwBins : 1.0f;
  return sqrtf(p / e);
}

// Parabolic interpolation on the log amplitude ("Gaussian" interpolation):
// bias < 0.05 bin for Hann.  Returns the fractional offset in [-0.5, 0.5].
inline float logParabola(const float* amp, uint32_t nb, int32_t k) {
  if (k <= 0 || k >= (int32_t)nb - 1) return 0.0f;
  const float a = amp[k - 1], b = amp[k], c = amp[k + 1];
  if (!(a > 0.0f) || !(b > 0.0f) || !(c > 0.0f)) return 0.0f;
  const float la = detail::fastLog2(a), lb = detail::fastLog2(b), lc = detail::fastLog2(c);
  const float den = la - 2.0f * lb + lc;
  if (!(den < 0.0f)) return 0.0f;
  float d = 0.5f * (la - lc) / den;
  if (d > 0.5f) d = 0.5f;
  if (d < -0.5f) d = -0.5f;
  return d;
}

// Largest bin amplitude within +/-1 bin of fHz (the bin maximum of a peak
// whose interpolated frequency is fHz).
inline float binPeak(const float* amp, uint32_t nb, float fHz, float df) {
  const int32_t k = clampI(roundBin(fHz, df), 1, (int32_t)nb - 2);
  float m = amp[k];
  if (amp[k - 1] > m) m = amp[k - 1];
  if (amp[k + 1] > m) m = amp[k + 1];
  return m;
}

inline float ratioDb(float num, float den) {
  if (!(num > 0.0f)) return NAN;
  if (!(den > 1e-30f)) return 120.0f;                 // floor is exactly zero: cap
  const float db = detail::fastDb20(num / den);
  return (db > 120.0f) ? 120.0f : db;
}

} // namespace

// ------------------------------------------------------------------------------
float bandRms(const float* amp, uint32_t nb, float df, float f1, float f2, float enbwBins) {
  if (!amp || nb == 0 || !(df > 0.0f) || !(f2 >= f1)) return 0.0f;
  int32_t kLo = ceilBin(f1 > 0.0f ? f1 : 0.0f, df);
  int32_t kHi = floorBin(f2, df);
  if (kLo < 0) kLo = 0;
  if (kHi > (int32_t)nb - 1) kHi = (int32_t)nb - 1;
  if (kHi < kLo) return 0.0f;                          // band outside the spectrum
  float p = 0.0f;
  for (int32_t k = kLo; k <= kHi; ++k) p += amp[k] * amp[k];
  const float e = (enbwBins > 0.0f) ? enbwBins : 1.0f;
  return sqrtf(p / e);
}

float bandRmsPeak(const float* amp, uint32_t nb, float df, int32_t k0, int32_t k1, float enbwBins,
                  float* peakHz, float* peakAmp) {
  if (peakHz) *peakHz = NAN;
  if (peakAmp) *peakAmp = NAN;
  if (!amp || nb < 3 || !(df > 0.0f)) return NAN;
  k0 = clampI(k0, 1, (int32_t)nb - 1);
  if (k1 > (int32_t)nb - 1) k1 = (int32_t)nb - 1;
  if (k1 < k0) return NAN;
  float p = 0.0f;
  for (int32_t k = k0; k <= k1; ++k) p += amp[k] * amp[k];
  const float e = (enbwBins > 0.0f) ? enbwBins : 1.0f;
  const int32_t km = argMax(amp, k0, k1);
  if (peakHz) *peakHz = ((float)km + logParabola(amp, nb, km)) * df;
  if (peakAmp) {
    const int32_t g = (int32_t)ceilEnbw(enbwBins);
    const int32_t lo = km - g < k0 ? k0 : km - g, hi = km + g > k1 ? k1 : km + g;
    float q = 0.0f;
    for (int32_t k = lo; k <= hi; ++k) q += amp[k] * amp[k];
    *peakAmp = sqrtf(q / e);
  }
  return sqrtf(p / e);
}

float toneRms(const float* amp, uint32_t nb, float df, float fHz, float tolHz,
              float enbwBins, float* foundHz) {
  int32_t kLo, kHi;
  if (!amp || !toneWindow(nb, df, fHz, tolHz, kLo, kHi)) {
    if (foundHz) *foundHz = NAN;
    return NAN;
  }
  const int32_t km = argMax(amp, kLo, kHi);
  if (foundHz) *foundHz = ((float)km + logParabola(amp, nb, km)) * df;
  return powerSum(amp, nb, km, ceilEnbw(enbwBins), enbwBins);
}

float medianFloor(const float* amp, uint32_t nb, uint32_t k0, uint32_t k1, float* scratch, uint32_t scratchCap) {
  if (!amp || nb == 0) return NAN;
  if (k1 > nb - 1) k1 = nb - 1;
  if (k0 > k1) return NAN;
  return windowMedian(amp, (int32_t)k0, (int32_t)k1, 0, (int32_t)nb - 1, 1, 0, scratch, scratchCap);
}

float toneSnrDb(const float* amp, uint32_t nb, float df, float fHz, float tolHz,
                float halfWidthHz, float enbwBins, float* scratch, uint32_t scratchCap) {
  int32_t kLo, kHi;
  if (!amp || !toneWindow(nb, df, fHz, tolHz, kLo, kHi)) return NAN;
  const int32_t km = argMax(amp, kLo, kHi);
  // Exclude the tone's own main lobe from the floor estimate.
  const int32_t g = (int32_t)ceilEnbw(enbwBins) + 1;
  int32_t h = (int32_t)(halfWidthHz / df + 0.5f);
  if (h < g + 6) h = g + 6;
  // Near either end of the spectrum the window is shifted inwards instead of
  // clipped, so it keeps its 2h - 2g floor bins.  A clipped window left e.g.
  // only 7 bins for a 10 Hz cage line in a 3.9 Hz/bin envelope spectrum, and
  // the median of 7 Rayleigh-distributed bins scatters by +/-2 dB (1 sigma):
  // enough to turn a noise bin into a "16 dB line" on a healthy machine.
  int32_t lo = km - h, hi = km + h;
  if (lo < 1) { hi += 1 - lo; lo = 1; }
  if (hi > (int32_t)nb - 1) { lo -= hi - ((int32_t)nb - 1); hi = (int32_t)nb - 1; }
  const float fl = windowMedian(amp, lo, hi, 1, (int32_t)nb - 1, km - g, km + g, scratch, scratchCap);
  if (fl != fl) return NAN;                            // NaN: no floor bins available
  return ratioDb(amp[km], fl);
}

uint8_t findPeaks(const float* amp, uint32_t nb, float df, float fMin, float fMax,
                  float minProminenceDb, float enbwBins, Peak* out, uint8_t maxPeaks,
                  float* scratch, uint32_t scratchCap) {
  if (!amp || !out || maxPeaks == 0 || nb < 5 || !(df > 0.0f) || !scratch || scratchCap < 8) return 0;
  if (!(fMax > 0.0f) || !(fMax > fMin)) return 0;
  const int32_t k0 = clampI(ceilBin(fMin > 0.0f ? fMin : 0.0f, df), 1, (int32_t)nb - 2);
  const int32_t k1 = clampI(floorBin(fMax, df), 1, (int32_t)nb - 2);
  if (k1 - k0 < 2) return 0;

  const uint32_t g = ceilEnbw(enbwBins);
  const int32_t hMin = (int32_t)((g * 4 > 8) ? g * 4 : 8);
  // Merging maxima into one line:
  //  * closer than ceil(ENBW) bins: same main lobe (flat-top: 4 bins);
  //  * up to 2*ceil(ENBW)+1 bins: a maximum more than 20 dB below its
  //    neighbour is that neighbour's side lobe (Hann: -31 dB at 2.5 bins,
  //    which still clears the noise floor next to a strong 1X);
  //  * otherwise two lines, e.g. a 4-pole motor's 4X at 98.4 Hz next to
  //    2xLF at 100 Hz, 2.2 bins apart at 0.78 Hz/bin.
  const float dLobe = (float)g, dSide = (float)(2 * g + 1);
  const float kSideRatio = 0.1f;
  const float thr = detail::fastExp2(minProminenceDb * 0.16609640f);   // 10^(dB/20)

  uint8_t count = 0;
  int32_t blockEnd = k0;                               // floor valid for k < blockEnd
  float fl = 0.0f;
  for (int32_t k = k0; k <= k1; ++k) {
    if (k >= blockEnd) {
      int32_t h = (k * 5) / 64;                        // ~8 % of the frequency
      if (h < hMin) h = hMin;
      const int32_t lo = k - h, hi = k + 2 * h;        // block [k, k+h) centred in its window
      fl = windowMedian(amp, lo, hi, k0, k1, 1, 0, scratch, scratchCap);
      if (fl != fl) fl = 0.0f;
      blockEnd = k + h;
    }
    const float a = amp[k];
    if (!(a > amp[k - 1]) || a < amp[k + 1]) continue; // local maximum (first bin of a plateau)
    if (a < thr * fl) continue;

    Peak p;
    p.freqHz = ((float)k + logParabola(amp, nb, k)) * df;
    p.amp = powerSum(amp, nb, k, g, enbwBins);
    p.prominenceDb = ratioDb(a, fl);

    // merge with an existing peak that belongs to the same spectral line
    int dup = -1;
    float dupBin = 0.0f;
    for (uint8_t i = 0; i < count; ++i) {
      const float dBins = fabsf(out[i].freqHz - p.freqHz) / df;
      if (dBins > dSide) continue;
      const float ai = binPeak(amp, nb, out[i].freqHz, df);
      if (dBins < dLobe || a < kSideRatio * ai || ai < kSideRatio * a) { dup = i; dupBin = ai; break; }
    }
    if (dup >= 0) {
      if (a <= dupBin) continue;                       // the existing line is the stronger one
      for (uint8_t i = (uint8_t)dup; i + 1 < count; ++i) out[i] = out[i + 1];   // remove, re-insert
      --count;
    }
    if (count == maxPeaks && p.amp <= out[count - 1].amp) continue;
    int pos = (count < maxPeaks) ? count : count - 1;
    while (pos > 0 && out[pos - 1].amp < p.amp) {
      if (pos < maxPeaks) out[pos] = out[pos - 1];
      --pos;
    }
    out[pos] = p;
    if (count < maxPeaks) ++count;
  }
  return count;
}

void accToVelInPlace(float* amp, uint32_t nb, float df, float fLo, float fHi) {
  if (!amp || nb == 0) return;
  if (!(df > 0.0f)) { for (uint32_t k = 0; k < nb; ++k) amp[k] = 0.0f; return; }
  int32_t kLo = ceilBin(fLo, df), kHi = floorBin(fHi, df);
  if (kLo < 1) kLo = 1;                                 // DC has no velocity
  if (kHi > (int32_t)nb - 1) kHi = (int32_t)nb - 1;
  const float c = G_MMS2 / (TWO_PI_F * df);            // v_k = a_k * G / (2 pi k df)
  for (int32_t k = 0; k < (int32_t)nb; ++k) {
    if (k < kLo || k > kHi) amp[k] = 0.0f;
    else amp[k] *= c / (float)k;
  }
}

void velToDispInPlace(float* amp, uint32_t nb, float df, float fLo, float fHi) {
  if (!amp || nb == 0) return;
  if (!(df > 0.0f)) { for (uint32_t k = 0; k < nb; ++k) amp[k] = 0.0f; return; }
  int32_t kLo = ceilBin(fLo, df), kHi = floorBin(fHi, df);
  if (kLo < 1) kLo = 1;
  if (kHi > (int32_t)nb - 1) kHi = (int32_t)nb - 1;
  const float c = 1000.0f / (TWO_PI_F * df);           // um = (mm/s) * 1000 / (2 pi f)
  for (int32_t k = 0; k < (int32_t)nb; ++k) {
    if (k < kLo || k > kHi) amp[k] = 0.0f;
    else amp[k] *= c / (float)k;
  }
}

// IEC 61672-1 A-weighting with the exact pole frequencies (Annex E):
//   20.598997, 107.65265, 737.86223, 12194.217 Hz;
//   A(f) = 20 log10 RA(f) + 1.999656 dB  (0.00 dB at 1 kHz).
// Factored so every term is <= 1 (no float overflow at high f).
float aWeightDb(float f) {
  if (!(f > 0.0f)) return -200.0f;
  const float f2 = f * f;
  const float c1 = 20.598997f * 20.598997f;
  const float c2 = 107.65265f * 107.65265f;
  const float c3 = 737.86223f * 737.86223f;
  const float c4 = 12194.217f * 12194.217f;
  const float ra = (f2 / (f2 + c1)) * (f2 / (sqrtf(f2 + c2) * sqrtf(f2 + c3))) * (c4 / (f2 + c4));
  if (!(ra > 1e-10f)) return -200.0f;
  return detail::fastDb20(ra) + 1.999656f;
}

int16_t ampToCdb(float amp) {
  if (!(amp > 0.0f)) return INT16_MIN;                 // 0, negative or NaN: "no data"
  // Saturate outside the code range (+/-32767 cdB = 10^(+/-16.38)); the
  // thresholds lie beyond it so every code survives cdb -> amp -> cdb.
  if (amp >= 1e17f) return 32767;                      // incl. +inf
  if (amp < 1e-17f) return -32767;                     // also keeps fastLog2 off denormals
  const float v = 602.059991f * detail::fastLog2(amp);   // 2000*log10(amp)
  const int32_t c = (int32_t)(v + (v >= 0.0f ? 0.5f : -0.5f));
  return (int16_t)clampI(c, -32767, 32767);
}

float cdbToAmp(int16_t cdb) {
  if (cdb == INT16_MIN) return 0.0f;
  return detail::fastExp2((float)cdb * 0.0016609640f);   // 10^(cdb/2000) = 2^(cdb*log2(10)/2000)
}

} // namespace dsp
} // namespace mm
