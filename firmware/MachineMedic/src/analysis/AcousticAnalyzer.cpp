// =============================================================================
//  MachineMedic - AcousticAnalyzer.cpp
//  Microphone capture (onboard PDM or external electret on the SAADC) ->
//  calibrated levels, spectral shape, tonal lines, hum, envelope and the
//  cavitation / squeal indices that feed the diagnosis (see
//  docs/diagnostics.md for how every number is used).
//
//  Pipeline (one call, borrows dsp::workA/workB):
//    1. time domain: RMS / peak / crest / kurtosis of the raw counts;
//       dBFS re a full-scale sine, dB SPL = dBFS + cfg.micDbOffset.
//    2. Welch spectrum: segments of cfg.audioFftN, 50 % overlap, cfg.window,
//       power-averaged into workB, then sqrt -> Pa RMS per bin (the samples
//       are scaled to pascal while loading, so the spectrum is calibrated).
//    3. features from that spectrum: dB(A) (A-weighting applied PER BIN, which
//       is more accurate than weighting octave bands), IEC 61260 base-10
//       octave bands, centroid / flatness / roll-off (100 Hz .. Nyquist),
//       HF ratio, line hum, tonal peaks, squeal and cavitation indices.
//    4. store the spectrum in g_spectra (SLOT_XMIC / SLOT_PDM).
//    5. envelope: band-pass cfg.micEnvLo..Hi (clamped to 0.45 fs), rectify,
//       low-pass, decimate (dsp::envelopeI16) -> envelope spectrum -> bearing
//       defect SNRs, BPFI sidebands, 1X line, strongest lines; stored in
//       SLOT_XMIC_ENV / SLOT_PDM_ENV.
//
//  Why per-bin A-weighting and power averaging: a Welch average of |X|^2 is
//  an unbiased PSD estimate, so the power sum of the bins divided by the
//  window ENBW equals the signal power (Parseval) - weighting each bin keeps
//  that property for the A-weighted level as well.
//
//  Cost (M4F, 4096-point segments): 3 FFTs + envelope for the 8192-sample
//  external-mic record (both mics on), 5 + envelope for the 12288-sample
//  maximum (one mic alone, Limits.h) -> ~15-30 ms; a few thousand logf() for
//  flatness - acceptable between captures.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "AcousticAnalyzer.h"
#include <string.h>
#include "SpectrumStore.h"
#include "../dsp/Dsp.h"
#include "../config/Limits.h"

namespace mm {

namespace {

const float kPref = 20e-6f;                 // 0 dB SPL reference pressure (Pa)
const int16_t kClipCounts = 32500;          // |sample| at or above -> clipped (~ -0.07 dBFS)
const float kMinRmsCounts = 1e-3f;          // floor for silent captures (-147 dBFS)
const float kTonalMinProm = 8.0f;           // dB, tonal peak list
const float kSquealMinProm = 10.0f;         // dB, candidate tones above 1 kHz
const float kEnvHarmSnr = 6.0f;             // dB, "harmonic present" in the envelope
const float kEnvBaseSnr = 8.0f;             // dB, 2nd harmonic accepted as the series base

inline bool finitef(float x) { return x == x && x < 3e38f && x > -3e38f; }

inline float ramp01(float x, float lo, float hi) {
  if (!(x == x)) return 0.0f;
  const float t = (x - lo) / (hi - lo);
  return t < 0.0f ? 0.0f : (t > 1.0f ? 1.0f : t);
}

inline float maxf(float a, float b) { return a > b ? a : b; }
inline float minf(float a, float b) { return a < b ? a : b; }

// 20*log10 of a pressure re 20 uPa (floored so that silence stays finite).
inline float splDb(float pa) { return 20.0f * log10f(maxf(pa, 1e-12f) / kPref); }

// IEC 61672-1 A-weighting as a LINEAR amplitude gain normalised to 1 at
// 1 kHz (exact pole frequencies of Annex E, same constants as dsp::aWeightDb;
// 1.258875 = 10^(1.999656/20)).  Linear form -> no powf per bin.
float aWeightGain(float f) {
  if (!(f > 0.0f)) return 0.0f;
  const float f2 = f * f;
  const float c1 = 20.598997f * 20.598997f;
  const float c2 = 107.65265f * 107.65265f;
  const float c3 = 737.86223f * 737.86223f;
  const float c4 = 12194.217f * 12194.217f;
  const float ra = (f2 / (f2 + c1)) * (f2 / (sqrtf(f2 + c2) * sqrtf(f2 + c3))) * (c4 / (f2 + c4));
  return ra * 1.258875f;
}

// Welch segment length: cfg.audioFftN rounded down to a power of two in
// [256, MM_AUDIO_FFT_MAX_N] and not longer than the capture.
uint32_t pickFftN(uint16_t req, uint32_t n) {
  uint32_t lim = req ? req : 4096u;
  if (lim > (uint32_t)MM_AUDIO_FFT_MAX_N) lim = MM_AUDIO_FFT_MAX_N;
  if (lim > n) lim = n;
  uint32_t p = 256;
  if (lim < p) return 0;
  while (p * 2u <= lim) p *= 2u;
  return p;
}

inline uint32_t binCeil(float f, float df) {
  if (!(f > 0.0f)) return 0;
  const float x = f / df - 1e-4f;
  uint32_t k = (uint32_t)x;
  if ((float)k < x) ++k;
  return k;
}

// Is a tone at f a harmonic of the shaft (1X) - i.e. gear whine, blade pass or
// a low-order mechanical harmonic rather than a squeal?  Above ~12X a plain
// integer-order test is meaningless (the tolerance covers every frequency), so
// only the known high-order sources (k x teeth, k x blades) are tested there.
bool isShaftHarmonic(float f, float speedHz, float df, const AnalysisConfig& cfg) {
  if (!(speedHz > 0.0f) || !(f > 0.0f)) return false;
  const float tol = maxf(1.5f * df, 0.01f * f);
  const float order = f / speedHz;
  const float bases[2] = { (float)cfg.gearTeeth, (float)cfg.blades };
  for (int b = 0; b < 2; ++b) {
    if (!(bases[b] > 0.0f)) continue;
    const float base = bases[b] * speedHz;          // GMF or BPF
    const float m = floorf(f / base + 0.5f);
    if (m >= 1.0f && fabsf(f - m * base) <= tol) return true;
  }
  if (order <= 12.5f) {
    const float h = floorf(order + 0.5f);
    if (h >= 1.0f && fabsf(f - h * speedHz) <= tol) return true;
  }
  return false;
}

// Spectral flatness (geometric / arithmetic mean of the power) of bins k0..k1.
float flatnessOf(const float* amp, uint32_t k0, uint32_t k1) {
  if (k1 < k0 + 4) return NAN;
  double lnSum = 0.0;          // a few thousand terms: double keeps the sum exact enough
  float pSum = 0.0f;
  for (uint32_t k = k0; k <= k1; ++k) {
    const float p = amp[k] * amp[k];
    pSum += p;
    lnSum += (double)logf(maxf(p, 1e-30f));
  }
  const float cnt = (float)(k1 - k0 + 1);
  const float am = pSum / cnt;
  if (!(am > 1e-30f)) return NAN;
  const float gm = expf((float)(lnSum / (double)cnt));
  const float fl = gm / am;
  return fl > 1.0f ? 1.0f : fl;
}

void resetEnvelope(EnvelopeFeatures& e) {
  memset(&e, 0, sizeof e);
  e.valid = false;
  e.bandLoHz = e.bandHiHz = e.fs = e.df = e.rms = e.bandKurtosis = NAN;
  for (uint8_t i = 0; i < BD_COUNT; ++i) e.defectSnrDb[i] = NAN;
  e.innerSidebandDb = NAN;
  e.syncSnrDb = NAN;
}

void resetResult(AcousticResult& r) {
  memset(&r, 0, sizeof r);
  r.valid = false;
  r.fs = r.df = NAN;
  r.levelDbFs = r.levelDbSpl = r.levelDbA = r.peakDbSpl = NAN;
  r.crest = r.kurtosis = NAN;
  for (uint8_t i = 0; i < OCTAVE_COUNT; ++i) r.octaveDb[i] = NAN;
  r.centroidHz = r.flatness = r.rolloffHz = r.hfRatioDb = NAN;
  r.humDb = r.tonalityDb = NAN;
  r.cavitationIndex = r.squealIndex = NAN;
  resetEnvelope(r.env);
}

// ------------------------------------------------------------- envelope ----
// Demodulates x in the acoustic envelope band and fills e.  On return the
// envelope amplitude spectrum (Pa) is in workA[0 .. *nbOut-1].
bool analyzeEnvelope(const int16_t* x, uint32_t n, float fs, float paPerCount,
                     const AnalysisConfig& cfg, float speedHz,
                     EnvelopeFeatures& e, uint32_t* nbOut) {
  *nbOut = 0;
  float hi = cfg.micEnvHiHz, lo = cfg.micEnvLoHz;
  const float hiMax = 0.45f * fs;
  if (!(hi > 0.0f) || hi > hiMax) hi = hiMax;
  if (!(lo > 0.0f)) lo = 0.25f * hi;
  if (lo > 0.8f * hi) lo = 0.5f * hi;              // keep at least ~an octave of carrier
  if (!(hi > lo) || lo < 20.0f) return false;

  // Envelope bandwidth actually needed: 4 harmonics of the fastest defect
  // (+1X sideband) when the bearing is known, else 1 kHz (rattles, looseness).
  const bool orders = cfg.bearingValid && speedHz > 0.0f;
  float need = 1000.0f;
  if (orders) {
    float mo = 0.0f;
    for (uint8_t d = 0; d < BD_COUNT; ++d) {
      const float o = (d == BD_BSF) ? 2.0f * cfg.bearingOrders[d] : cfg.bearingOrders[d];
      if (o > mo) mo = o;
    }
    need = maxf(250.0f, (4.2f * mo + 1.2f) * speedHz);
  }
  // The envelope low-pass (<= 2*need) must stay below 2*lo (rectified carrier).
  if (need > 0.8f * lo) need = 0.8f * lo;
  const uint16_t decim = dsp::envelopeDecimation(fs, n, MM_ENV_MAX_N, 2.5f * need);

  float* A = dsp::workA();
  float fsE = NAN, bandK = NAN, bandR = NAN;
  const uint32_t m = dsp::envelopeI16(x, n, 1, paPerCount, fs, lo, hi, decim,
                                      A, MM_ENV_MAX_N, &fsE, &bandK, &bandR);
  if (m < 64 || !(fsE > 0.0f)) return false;
  (void)bandR;

  uint32_t ne = 64;
  while (ne * 2u <= m) ne *= 2u;                    // power-of-two FFT length

  // RMS of the modulation (envelope minus its mean) over the FFT block.
  float mean = 0.0f;
  for (uint32_t i = 0; i < ne; ++i) mean += A[i];
  mean /= (float)ne;
  float s2 = 0.0f;
  for (uint32_t i = 0; i < ne; ++i) {
    const float d = A[i] - mean;
    s2 += d * d;
  }

  const dsp::WindowInfo wi = dsp::windowInfo(WIN_HANN, ne);
  for (uint32_t i = 0; i < ne; ++i) A[i] = (A[i] - mean) * dsp::windowValue(WIN_HANN, i, ne);
  dsp::rfft(A, (uint16_t)ne);
  dsp::rmsAmplitudeInPlace(A, (uint16_t)ne, wi.sum);

  const uint32_t nbE = ne / 2u + 1u;
  const float dfE = fsE / (float)ne;
  const float fTop = 0.4f * fsE;                    // usable envelope bandwidth
  float* scratch = A + MM_ENV_MAX_N;                // workA beyond the envelope spectrum
  const uint32_t cap = (uint32_t)MM_FFT_MAX_N - (uint32_t)MM_ENV_MAX_N;

  e.valid = true;
  e.bandLoHz = lo;
  e.bandHiHz = hi;
  e.fs = fsE;
  e.df = dfE;
  e.rms = sqrtf(s2 / (float)ne);
  e.bandKurtosis = bandK;

  // SNR of the envelope line nearest f (+/- 2 % + one bin), floor = median of
  // +/- max(25 % of f, 10 bins) without the line itself.
  struct Probe {
    const float* a; uint32_t nb; float df, enbw, top; float* s; uint32_t cap;
    // SNR of the strongest bin within +/-tol of f; *found = its interpolated frequency.
    float snr(float f, float tol, float* found = nullptr) const {
      if (found) *found = NAN;
      if (!(f > 0.0f) || f > top) return NAN;
      if (found) dsp::toneRms(a, nb, df, f, tol, enbw, found);
      return dsp::toneSnrDb(a, nb, df, f, tol, maxf(0.25f * f, 10.0f * df), enbw, s, cap);
    }
    float loose(float f, float* found = nullptr) const { return snr(f, 0.02f * f + df, found); }   // slip
  } pr = { A, nbE, dfE, wi.enbwBins, fTop, scratch, cap };

  if (orders) {
    for (uint8_t d = 0; d < BD_COUNT; ++d) {
      const float fd = ((d == BD_BSF) ? 2.0f : 1.0f) * cfg.bearingOrders[d] * speedHz;
      // A line closer than 4 bins to DC cannot be told from the slow wander
      // of the envelope in a record this short (32 kHz x 8192 = 0.26 s ->
      // 3.9 Hz bins: the cage line of a 6205 at 1480 RPM is 2.5 bins up).
      if (!(fd >= 4.0f * dfE)) continue;                    // stays NAN / 0 harmonics
      float f1 = NAN;
      const float s1 = pr.loose(fd, &f1);
      e.defectSnrDb[d] = s1;
      // Harmonics only at exact multiples of a line that was actually found:
      // the fundamental (+6 dB), else the 2nd harmonic (+8 dB).  Loose +/-2 %
      // windows at 2x..4x found a +6 dB noise bin so often that all four
      // "harmonics" were present in ~1 % of noise-only spectra per defect.
      uint8_t h = 0, k0 = 2;
      float base = NAN;
      if (s1 >= kEnvHarmSnr && f1 > 0.0f) {
        h = 1;
        base = f1;
      } else {
        float f2 = NAN;
        const float snr2 = pr.loose(2.0f * fd, &f2);
        if (snr2 >= kEnvBaseSnr && f2 > 0.0f) {
          h = 1;
          base = 0.5f * f2;
          k0 = 3;
        }
      }
      for (uint8_t k = k0; k <= 4 && base > 0.0f; ++k) {
        const float fk = (float)k * base;
        const float s = pr.snr(fk, maxf(1.5f * dfE, 0.005f * fk));
        if (s == s && s >= kEnvHarmSnr) ++h;
      }
      e.defectHarmonics[d] = h;
    }
    const float fi = cfg.bearingOrders[BD_BPFI] * speedHz;
    const float lo1 = pr.loose(fi - speedHz), hi1 = pr.loose(fi + speedHz);
    if (lo1 == lo1 && hi1 == hi1) e.innerSidebandDb = 0.5f * (lo1 + hi1);
    else if (lo1 == lo1) e.innerSidebandDb = lo1;
    else if (hi1 == hi1) e.innerSidebandDb = hi1;
  }
  if (speedHz > 0.0f) {
    e.syncSnrDb = (speedHz <= fTop)
        ? dsp::toneSnrDb(A, nbE, dfE, speedHz, 0.01f * speedHz + dfE,
                         maxf(0.3f * speedHz, 10.0f * dfE), wi.enbwBins, scratch, cap)
        : NAN;
  }
  e.peakCount = dsp::findPeaks(A, nbE, dfE, maxf(1.0f, 2.0f * dfE), fTop, 6.0f, wi.enbwBins,
                               e.peaks, 4, scratch, cap);
  *nbOut = nbE;
  return true;
}

} // namespace

// =============================================================================
bool AcousticAnalyzer::analyze(uint8_t source, const int16_t* x, uint32_t n, float fs,
                               const AnalysisConfig& cfg, float speedHz,
                               uint32_t captureId, uint32_t timestampMs, bool plugged,
                               AcousticResult& out) {
  resetResult(out);
  out.source = source;
  out.captureId = captureId;
  out.timestampMs = timestampMs;
  out.fs = fs;
  out.n = n;
  out.plugged = plugged;
  if (!(speedHz > 0.0f) || !finitef(speedHz)) speedHz = NAN;

  const uint32_t N = pickFftN(cfg.audioFftN, n);
  if (!x || N == 0 || !(fs > 1000.0f)) return false;

  // ------------------------------------------------------------ time domain --
  const dsp::TimeStats ts = dsp::timeStatsI16(x, n, 1, 1.0f, 0.0f);    // counts
  if (!(ts.rms == ts.rms)) return false;
  const float rmsC = maxf(ts.rms, kMinRmsCounts);
  out.levelDbFs = 20.0f * log10f(rmsC / MM_DBFS_REF_COUNTS);
  out.levelDbSpl = out.levelDbFs + cfg.micDbOffset;
  // Peak sound pressure level Lpk = 20 log10(|p|max / 20 uPa) (IEC 61672 definition).
  out.peakDbSpl = 20.0f * log10f(maxf(ts.peak, kMinRmsCounts) / MM_DBFS_REF_COUNTS) + cfg.micDbOffset;
  out.crest = ts.crest;
  out.kurtosis = ts.kurtosis;
  out.clipped = (ts.maxV >= (float)kClipCounts) || (ts.minV <= -(float)kClipCounts);

  // pascal per count: p = 20e-6 * 10^((dBFS + offset)/20), dBFS re 23170.475 counts RMS
  const float paPerCount = kPref * powf(10.0f, cfg.micDbOffset / 20.0f) / MM_DBFS_REF_COUNTS;

  // ---------------------------------------------------------- Welch average --
  float* A = dsp::workA();
  float* P = dsp::workB();                 // power accumulator, then Pa RMS per bin
  const uint32_t nb = N / 2u + 1u;
  const uint32_t hop = N / 2u;
  const uint32_t nseg = 1u + (n - N) / hop;
  const uint8_t win = (cfg.window < WIN_COUNT) ? cfg.window : (uint8_t)WIN_HANN;
  for (uint32_t k = 0; k < nb; ++k) P[k] = 0.0f;
  dsp::WindowInfo wi = dsp::windowInfo(win, N);
  for (uint32_t s = 0; s < nseg; ++s) {
    wi = dsp::loadWindowedI16(x + (size_t)s * hop, 1, N, paPerCount, 0.0f, win, A, nullptr);
    dsp::rfft(A, (uint16_t)N);
    dsp::rmsAmplitudeInPlace(A, (uint16_t)N, wi.sum);
    for (uint32_t k = 0; k < nb; ++k) P[k] += A[k] * A[k];
  }
  const float invSeg = 1.0f / (float)nseg;
  for (uint32_t k = 0; k < nb; ++k) P[k] = sqrtf(P[k] * invSeg);
  float* amp = P;                          // Pa RMS per bin from here on
  const float df = fs / (float)N;
  const float enbw = (wi.enbwBins > 0.0f) ? wi.enbwBins : 1.5f;
  const float nyq = 0.5f * fs;
  out.df = df;
  out.fftN = (uint16_t)N;
  out.segments = (uint8_t)(nseg > 255u ? 255u : nseg);
  float* scratch = A;                      // workA is free after the Welch loop
  const uint32_t scratchCap = MM_FFT_MAX_N;

  // ------------------------------------------------------------- dB(A) ------
  {
    float pw = 0.0f;
    for (uint32_t k = 1; k < nb; ++k) {
      const float g = aWeightGain((float)k * df);
      pw += amp[k] * amp[k] * g * g;
    }
    out.levelDbA = splDb(sqrtf(pw / enbw));
  }

  // ------------------------------------------------ octave bands (IEC 61260) --
  // Base-10 exact centres fm = 1000 * 10^(0.3 x), edges fm * 10^(+/-0.15).
  // A band whose centre is above Nyquist is NAN; a band straddling Nyquist is
  // summed up to Nyquist (partial).
  for (uint8_t b = 0; b < OCTAVE_COUNT; ++b) {
    const float x10 = (float)((int)b - 4);                // 63 Hz band = 1000 * G^-4
    const float fm = 1000.0f * powf(10.0f, 0.3f * x10);
    if (fm > nyq) continue;
    const float f1 = fm * 0.70794578f, f2 = minf(fm * 1.41253754f, nyq);
    uint32_t k0 = binCeil(f1, df);
    if (k0 < 1) k0 = 1;
    float pw = 0.0f;
    uint32_t cnt = 0;
    for (uint32_t k = k0; k < nb && (float)k * df < f2; ++k) { pw += amp[k] * amp[k]; ++cnt; }
    if (cnt) out.octaveDb[b] = splDb(sqrtf(pw / enbw));
  }

  // ------------------------------- centroid / flatness / roll-off (100 Hz..) --
  {
    uint32_t k0 = binCeil(100.0f, df);
    if (k0 < 1) k0 = 1;
    const uint32_t k1 = nb - 1u;
    float pSum = 0.0f, fpSum = 0.0f;
    for (uint32_t k = k0; k <= k1; ++k) {
      const float p = amp[k] * amp[k];
      pSum += p;
      fpSum += p * (float)k * df;
    }
    if (pSum > 0.0f && k1 > k0) {
      out.centroidHz = fpSum / pSum;
      out.flatness = flatnessOf(amp, k0, k1);
      const float target = 0.85f * pSum;
      float c = 0.0f;
      for (uint32_t k = k0; k <= k1; ++k) {
        c += amp[k] * amp[k];
        if (c >= target) { out.rolloffHz = (float)k * df; break; }
      }
    }
  }

  // ---------------------------------------------------- HF ratio (> 2 kHz) --
  float hfFlat = NAN;
  if (nyq > 2000.0f) {
    const uint32_t kT = binCeil(20.0f, df), kH = binCeil(2000.0f, df);
    float tot = 0.0f, hf = 0.0f;
    for (uint32_t k = (kT ? kT : 1u); k < nb; ++k) {
      const float p = amp[k] * amp[k];
      tot += p;
      if (k >= kH) hf += p;
    }
    if (tot > 0.0f) out.hfRatioDb = (hf > 0.0f) ? 10.0f * log10f(hf / tot) : -120.0f;
    // flatness of the HF band only (cavitation is broadband *high-frequency* noise;
    // the tonal low-frequency machine noise must not mask it)
    uint32_t kHi = (uint32_t)(0.45f * fs / df);
    if (kHi > nb - 1u) kHi = nb - 1u;
    hfFlat = flatnessOf(amp, kH, kHi);
  }

  // ---------------------------------------------------------- line hum -----
  if (cfg.lineHz > 0.0f) {
    float best = NAN;
    for (int h = 1; h <= 2; ++h) {
      const float f = cfg.lineHz * (float)h;
      if (f >= 0.45f * fs) continue;
      const float s = dsp::toneSnrDb(amp, nb, df, f, 1.0f, 0.4f * cfg.lineHz, enbw, scratch, scratchCap);
      if (s == s && !(s <= best)) best = s;
    }
    out.humDb = best;
  }

  // ------------------------------------------------------- tonal peaks -----
  {
    const float fLo = maxf(20.0f, 2.0f * df);
    out.peakCount = dsp::findPeaks(amp, nb, df, fLo, 0.45f * fs, kTonalMinProm, enbw,
                                   out.peaks, MM_MAX_PEAKS, scratch, scratchCap);
    float tonal = 0.0f;
    for (uint8_t i = 0; i < out.peakCount; ++i) {
      if (out.peaks[i].prominenceDb > tonal) tonal = out.peaks[i].prominenceDb;
      out.peaks[i].amp = splDb(out.peaks[i].amp);           // Pa -> dB SPL of the line
    }
    out.tonalityDb = tonal;
  }

  // ----------------------------------------------- squeal / cavitation -----
  // Squeal: strongest narrowband tone above 1 kHz that is not a shaft harmonic
  // (gear whine / blade pass are explained elsewhere).  Cavitation: broadband
  // HF energy (hfRatio), flat HF spectrum and NO strong HF tones.
  if (0.45f * fs > 1100.0f) {
    Peak hp[4];
    const uint8_t nh = dsp::findPeaks(amp, nb, df, 1000.0f, 0.45f * fs, kSquealMinProm, enbw,
                                      hp, 4, scratch, scratchCap);
    float sq = 0.0f, hfTone = 0.0f;
    for (uint8_t i = 0; i < nh; ++i) {
      if (hp[i].freqHz >= 2000.0f && hp[i].prominenceDb > hfTone) hfTone = hp[i].prominenceDb;
      if (isShaftHarmonic(hp[i].freqHz, speedHz, df, cfg)) continue;
      float s = ramp01(hp[i].prominenceDb, 12.0f, 30.0f);
      if (!(speedHz > 0.0f)) s *= 0.7f;                     // cannot rule out a harmonic
      if (s > sq) sq = s;
    }
    out.squealIndex = sq;
    if (out.hfRatioDb == out.hfRatioDb && hfFlat == hfFlat) {
      out.cavitationIndex = ramp01(out.hfRatioDb, -20.0f, -6.0f) *
                            ramp01(hfFlat, 0.3f, 0.7f) *
                            (1.0f - ramp01(hfTone, 10.0f, 25.0f));
    }
  }

  // ------------------------------------------------------------- store ------
  const bool ext = (source == SENSOR_XMIC);
  g_spectra.store(ext ? SLOT_XMIC : SLOT_PDM, amp, (uint16_t)nb, df, captureId, speedHz,
                  cfg.avgMode, cfg.avgCount);

  // ----------------------------------------------------------- envelope -----
  uint32_t nbE = 0;
  if (analyzeEnvelope(x, n, fs, paPerCount, cfg, speedHz, out.env, &nbE) && nbE > 0) {
    g_spectra.store(ext ? SLOT_XMIC_ENV : SLOT_PDM_ENV, dsp::workA(), (uint16_t)nbE, out.env.df,
                    captureId, speedHz, cfg.avgMode, cfg.avgCount);
  }

  out.valid = true;
  return true;
}

} // namespace mm
