// =============================================================================
//  MachineMedic - SpeedEstimator.cpp
//  Running speed (1X) from the spectral line pattern.
//
//  1. Peak list: up to kMaxPk strongest lines (>= 8 dB over the local median
//     floor, parabolic-interpolated frequencies) between 0.45 x the lowest
//     candidate and kHarm x the highest.
//  2. Candidates: every peak divided by 1..4 that falls in the search window
//     (so a missing or weak fundamental is still found through 2X, 3X ...).
//  3. Score(c) = sum_h w_h A(h c) - 1/2 sum_h w_h A((h - 1/2) c),
//     w_h = 1/sqrt(h), h = 1..6, A = amplitude of the peak matching that
//     frequency within max(0.6 bin, 0.4 %), else 0.  The harmonic sum favours
//     the true fundamental over multiples, the inter-harmonic penalty stops
//     sub-multiples (c/2 also "explains" every harmonic of c) from winning.
//     Lines on an exact multiple of the mains frequency (1x/2x LF for
//     vibration, up to 6x for sound) count only 10 %: they are electrical
//     (magnetostriction, 2xLF) and must not be taken for a shaft.
//     A candidate without its own fundamental line scores x 0.75.  Inside a
//     hint window a mild prior (<= -20 % at the window edges) breaks ties in
//     favour of the nominal speed.
//  4. Refinement: amplitude x order weighted mean of f_h / h over the matched
//     non-electrical harmonics (higher orders pin the frequency down better).
//  5. Confidence = (0.4 + 0.6 margin) x (0.3 + 0.7 q_snr) x q_harm
//     margin: best vs best unrelated (> 3 % away) candidate score,
//     q_snr:  strongest matched harmonic prominence, 8 dB -> 0 .. 25 dB -> 1,
//     q_harm: 1 / 0.85 / 0.65 for >= 3 / 2 / 1 matched harmonics,
//     x 0.5 when the hint window failed and the full range was searched
//     (a window "fails" when no matched harmonic is >= 12 dB prominent)
//     (x 0.8 more for the acoustic estimate).
//  Cost: one findPeaks() pass (~100 window medians) + ~60 candidates x 12
//  list look-ups: a few ms on the M4F.  Stack ~1.5 KB, no heap.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "SpeedEstimator.h"
#include <math.h>
#include "../dsp/Dsp.h"

namespace mm {

namespace {

const uint8_t kMaxPk = 14;           // peaks considered
const uint8_t kMaxDiv = 4;           // candidate = peak / 1..kMaxDiv
const uint8_t kHarm = 6;             // harmonics scored
const uint8_t kMaxCand = kMaxPk * kMaxDiv;
const uint16_t kScratch = 192;       // median scratch for findPeaks (floats)
const float kMinProm = 8.0f;         // dB, peak list threshold
const float kCredibleDb = 12.0f;     // a window "has" a shaft line only if one harmonic is this prominent
const float kLineWeight = 0.1f;      // weight of exact mains multiples
const float kHarmW[kHarm + 1] = {0.0f, 1.0f, 0.70710678f, 0.57735027f, 0.5f, 0.44721360f, 0.40824829f};

struct Ctx {
  Peak pk[kMaxPk];
  uint8_t np;
  float df;
  float top;           // highest usable frequency
  float lineHz;
  uint8_t lineMult;    // de-weight k * lineHz for k = 1..lineMult
};

struct Score {
  float score;
  float refinedHz;
  uint8_t clean;       // matched harmonics that are not mains multiples
  float bestProm;      // prominence of the strongest clean match (dB)
};

inline float maxf(float a, float b) { return a > b ? a : b; }
inline float clamp01(float v) { return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v); }

inline float matchTol(const Ctx& c, float f) { return maxf(0.6f * c.df, 0.004f * f); }

bool onMains(const Ctx& c, float f) {
  if (!(c.lineHz > 0.0f)) return false;
  for (uint8_t m = 1; m <= c.lineMult; ++m) {
    const float lf = (float)m * c.lineHz;
    if (fabsf(f - lf) <= maxf(0.6f * c.df, 0.002f * lf)) return true;
  }
  return false;
}

// Strongest peak within the tolerance of f, -1 if none.
int matchPeak(const Ctx& c, float f) {
  const float tol = matchTol(c, f);
  int best = -1;
  for (uint8_t i = 0; i < c.np; ++i) {
    if (fabsf(c.pk[i].freqHz - f) <= tol && (best < 0 || c.pk[i].amp > c.pk[best].amp)) best = i;
  }
  return best;
}

Score scoreCandidate(const Ctx& c, float f0) {
  Score s;
  s.score = 0.0f;
  s.clean = 0;
  s.bestProm = -1.0f;
  float num = 0.0f, den = 0.0f;
  bool fundamental = false;
  for (uint8_t h = 1; h <= kHarm; ++h) {
    const float fh = (float)h * f0;
    if (fh > c.top) break;
    const int j = matchPeak(c, fh);
    if (j >= 0) {
      const Peak& p = c.pk[j];
      const bool mains = onMains(c, p.freqHz);
      s.score += kHarmW[h] * p.amp * (mains ? kLineWeight : 1.0f);
      if (h == 1) fundamental = true;
      if (!mains) {
        ++s.clean;
        if (p.prominenceDb > s.bestProm) s.bestProm = p.prominenceDb;
        const float wt = p.amp * (float)h;
        num += wt * p.freqHz / (float)h;
        den += wt;
      }
    }
    const int ji = matchPeak(c, ((float)h - 0.5f) * f0);   // inter-harmonic penalty
    if (ji >= 0) {
      const Peak& p = c.pk[ji];
      s.score -= 0.5f * kHarmW[h] * p.amp * (onMains(c, p.freqHz) ? kLineWeight : 1.0f);
    }
  }
  // A candidate whose own fundamental is absent is less likely (it is often
  // a sub-multiple of an unrelated series, e.g. BPFO/3); keep it possible.
  if (!fundamental) s.score *= 0.75f;
  s.refinedHz = (den > 0.0f) ? num / den : f0;
  return s;
}

// Search [lo, hi]; hint > 0 adds the mild prior.  false if nothing usable.
bool searchWindow(Ctx& c, const float* amp, uint32_t nb, float lo, float hi, float hint,
                  float enbwBins, SpeedEstimate& out, float confScale) {
  if (!(hi > lo)) return false;
  float scratch[kScratch];
  const float pLo = maxf(0.45f * lo, c.df);
  float pHi = (float)kHarm * hi * 1.02f;
  if (pHi > c.top) pHi = c.top;
  c.np = dsp::findPeaks(amp, nb, c.df, pLo, pHi, kMinProm, enbwBins, c.pk, kMaxPk, scratch, kScratch);
  if (c.np == 0) return false;

  float cand[kMaxCand];
  uint8_t nc = 0;
  for (uint8_t i = 0; i < c.np; ++i) {
    for (uint8_t k = 1; k <= kMaxDiv; ++k) {
      const float f = c.pk[i].freqHz / (float)k;
      if (f < lo || f > hi) continue;
      bool dup = false;
      for (uint8_t j = 0; j < nc; ++j) dup |= fabsf(cand[j] - f) < 0.3f * c.df;
      if (!dup && nc < kMaxCand) cand[nc++] = f;
    }
  }
  if (nc == 0) return false;

  const float halfW = 0.5f * (hi - lo);
  int best = -1;
  Score bestS = {0.0f, 0.0f, 0, -1.0f};
  float scores[kMaxCand];
  for (uint8_t i = 0; i < nc; ++i) {
    Score s = scoreCandidate(c, cand[i]);
    if (hint > 0.0f && halfW > 0.0f) {
      const float d = (cand[i] - hint) / halfW;
      s.score *= 1.0f - 0.2f * clamp01(d * d);
    }
    scores[i] = s.score;
    if (s.clean > 0 && s.score > 0.0f && (best < 0 || s.score > bestS.score)) {
      best = i;
      bestS = s;
    }
  }
  // A few marginal noise peaks are no evidence: without one clearly
  // prominent harmonic the window counts as empty (-> fallback / no speed).
  if (best < 0 || bestS.bestProm < kCredibleDb) return false;

  // Strongest competitor that is not the same speed.
  float second = 0.0f;
  for (uint8_t i = 0; i < nc; ++i) {
    if (fabsf(cand[i] / cand[best] - 1.0f) > 0.03f && scores[i] > second) second = scores[i];
  }
  const float margin = clamp01((bestS.score - second) / bestS.score);
  const float qSnr = clamp01((bestS.bestProm - kMinProm) / 17.0f);
  const float qHarm = (bestS.clean >= 3) ? 1.0f : (bestS.clean == 2 ? 0.85f : 0.65f);
  out.hz = bestS.refinedHz;
  out.confidence = clamp01((0.4f + 0.6f * margin) * (0.3f + 0.7f * qSnr) * qHarm * confScale);
  return true;
}

SpeedEstimate estimate(const float* amp, uint32_t nb, float df, float hintHz, float tolPct,
                       float lineHz, float fMinHz, float fMaxHz, float enbwBins,
                       uint8_t lineMult, uint8_t source, float confScale) {
  SpeedEstimate out;
  out.hz = NAN;
  out.confidence = 0.0f;
  out.source = SPEED_NONE;
  if (!amp || nb < 16 || !(df > 0.0f)) return out;

  Ctx c;
  c.np = 0;
  c.df = df;
  c.top = (float)(nb - 2) * df;
  c.lineHz = lineHz;
  c.lineMult = lineMult;
  const float rangeLo = maxf(fMinHz, 2.0f * df);
  const float rangeHi = (fMaxHz < c.top) ? fMaxHz : c.top;

  bool ok = false;
  if (hintHz > 0.0f) {
    const float tol = (tolPct > 0.0f ? tolPct : 0.0f) * 0.01f;
    float lo = hintHz * (1.0f - tol), hi = hintHz * (1.0f + tol);
    if (lo < 2.0f * df) lo = 2.0f * df;
    if (hi > c.top) hi = c.top;
    ok = searchWindow(c, amp, nb, lo, hi, hintHz, enbwBins, out, confScale);
    if (!ok) confScale *= 0.5f;                       // hint failed: full range, less trust
  }
  if (!ok) ok = searchWindow(c, amp, nb, rangeLo, rangeHi, 0.0f, enbwBins, out, confScale);
  if (!ok) {
    out.hz = NAN;
    out.confidence = 0.0f;
    return out;
  }
  out.source = source;
  return out;
}

} // namespace

SpeedEstimate estimateSpeed(const float* velAmp, uint32_t nb, float df,
                            float hintHz, float tolPct, float lineHz,
                            float fMinHz, float fMaxHz, float enbwBins) {
  return estimate(velAmp, nb, df, hintHz, tolPct, lineHz, fMinHz, fMaxHz, enbwBins,
                  2, SPEED_AUTO, 1.0f);
}

SpeedEstimate estimateSpeedAcoustic(const float* audioAmp, uint32_t nb, float df,
                                    float hintHz, float tolPct, float lineHz, float enbwBins) {
  // Shaft speeds of interest: 5 Hz (300 rpm) .. 300 Hz (18000 rpm), at least
  // 3 bins up (audio spectra are coarse: 3.9 Hz/bin at 16 kHz / 4096).
  const float fMin = (5.0f > 3.0f * df) ? 5.0f : 3.0f * df;
  return estimate(audioAmp, nb, df, hintHz, tolPct, lineHz, fMin, 300.0f, enbwBins,
                  6, SPEED_ACOUSTIC, 0.8f);
}

} // namespace mm
