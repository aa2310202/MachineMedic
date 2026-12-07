// =============================================================================
//  MachineMedic - VibrationAnalyzer.cpp
//  Accelerometer capture -> VibrationResult (see VibrationAnalyzer.h).
//
//  Order of work (dsp::workA = spectrum, dsp::workB = scratch):
//   1. Bands: everything is clamped to the usable bandwidth top = 0.45 fs
//      (800 Hz ODR -> velocity 10..360 Hz).  An HF or envelope band that is
//      configured above it is moved into range instead of being dropped (HF:
//      upper half of the available band; envelope: same lo/hi ratio below
//      top), so changing the ODR never silently disables a feature.
//   2. Primary axis first: time statistics, windowed FFT -> acceleration
//      spectrum (g RMS/bin) -> acc band features -> copy to workB ->
//      velocity spectrum -> speed (manual, or estimated here and shared by
//      all axes) -> store the acceleration spectrum with that speed ->
//      velocity features.  Then the other axes with the known speed.
//   3. Velocity features: ISO overall, median floor, orders 0.5X..10X
//      (toneRms, tolerance max(1.5 bins, 1.5 %)), 0.2-0.8X band, 2xLF line
//      (when no shaft harmonic is within 3 bins of it, or when the line
//      clearly sits on 2xLF and not on the harmonic), harmonic and
//      half-harmonic counts, peaks, non-synchronous energy, the six bands
//      (below); finally the spectrum is integrated once more for the
//      displacement p-p.
//      Six-band method: band i holds the bins e_i x 1X <= f_k < e_(i+1) x 1X
//      of the velocity spectrum the ISO overall uses (bins outside
//      [velLo, velHi] count as zero); band 6 runs from e_5 x 1X to velHi.
//      rms = sqrt(sum v_k^2 / ENBW), plus the band's largest bin
//      (dsp::bandRmsPeak).  Edges that are not increasing are used sorted;
//      without a speed every band is NAN.
//   4. Envelope of the primary axis (analytic signal via FFT, alias-free -
//      see fftEnvelope()), Hann FFT of the envelope, bearing defect SNRs +
//      harmonics, BPFI +/-1X sidebands, 1X line.
//   5. ISO zone of the largest radial velocity, tilt from the DC gravity.
//
//  Harmonic / half-harmonic counts follow SKF CM5003 (looseness: "three or
//  more synchronous or 1/2 synchronous multiples ... greater than 20 % of the
//  1x"): a line counts when it exceeds BOTH 20 % of 1X and 3x (9.5 dB) its
//  local median floor; the blade-pass order is not counted (SKF: "harmonics
//  (except vane passing)").
//  Envelope defect lines are searched within +/-(1.5 bins + 2 %) of the
//  computed frequency (rolling elements slip), their harmonics only at exact
//  multiples of the line actually found (the fundamental, else the 2nd
//  harmonic) - never in loose windows, which find "harmonics" in noise.
//
//  Cost estimate (M4F @ 64 MHz, operation counts; 3 axes x 4096 samples at
//  3200 Hz): per axis FFT + window + amplitudes ~6 ms, peak/floor medians
//  ~5 ms, store + features ~2 ms; speed search ~5 ms; envelope (rfft 4096 +
//  inverse cfft 2048 + rfft 2048 + features) ~13 ms -> roughly 50-70 ms
//  (about half at 800 Hz x 2048).  The host test measures ~0.4 ms.
//  Stack: ~1.5 KB here + ~1.5 KB in the speed estimator; no heap.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "VibrationAnalyzer.h"
#include <math.h>
#include <string.h>
#include "../dsp/Dsp.h"
#include "Iso.h"
#include "SpectrumStore.h"
#include "SpeedEstimator.h"

namespace mm {

namespace {

const float kTopFrac = 0.45f;         // usable bandwidth as a fraction of fs
const uint16_t kScratch = 256;        // median scratch (floats, on the stack)
const uint8_t kAxisPeaks = 12;        // peaks per axis kept for the non-sync sum
const float kPeakPromDb = 10.0f;      // velocity peak list threshold
const float kSubPromDb = 12.0f;       // sub-synchronous lines (whitened spectrum)
const float kHarmFrac = 0.20f;        // harmonic counts: > 20 % of 1X ...
const float kHarmSnrDb = 9.54f;       // ... and > 3x the local floor
const float kEnvPeakPromDb = 8.0f;
const float kDefectHarmDb = 6.0f;     // envelope harmonic counted above +6 dB
const float kDefectBaseDb = 8.0f;     // 2nd harmonic accepted as the series base above +8 dB
const float kRadToDeg = 57.2957795f;

inline float maxf(float a, float b) { return a > b ? a : b; }
inline float minf(float a, float b) { return a < b ? a : b; }
inline bool finitePos(float v) { return v > 0.0f && v < 1e30f; }   // false for NaN

struct Bands {
  float top;              // 0.45 fs
  float velLo, velHi;     // ISO velocity band
  float subLo;            // velocity spectrum computed from here (<= velLo) for sub-sync lines
  bool velOk;
  float hfLo;             // HF band [hfLo, top]
  float envLo, envHi;     // envelope band
  bool envOk;
};

Bands makeBands(const AnalysisConfig& cfg, float fs, float df) {
  Bands b;
  b.top = kTopFrac * fs;
  b.velLo = maxf(finitePos(cfg.velLoHz) ? cfg.velLoHz : 10.0f, df);
  b.velHi = minf(finitePos(cfg.velHiHz) ? cfg.velHiHz : 1000.0f, b.top);
  b.velOk = b.velHi > b.velLo + 2.0f * df;
  b.subLo = minf(b.velLo, maxf(2.0f, 4.0f * df));    // above the DC leakage of the window

  float hf = finitePos(cfg.hfLoHz) ? cfg.hfLoHz : 200.0f;
  if (hf > 0.8f * b.top) hf = 0.5f * b.top;          // configured above the band: upper half
  b.hfLo = maxf(hf, b.velLo);

  float lo = finitePos(cfg.envLoHz) ? cfg.envLoHz : 150.0f;
  float hi = finitePos(cfg.envHiHz) ? cfg.envHiHz : 380.0f;
  if (!(hi > lo)) { lo = 150.0f; hi = 380.0f; }
  float ratio = lo / hi;
  ratio = (ratio < 0.1f) ? 0.1f : (ratio > 0.7f ? 0.7f : ratio);
  b.envHi = minf(hi, b.top);
  b.envLo = (lo <= 0.7f * b.envHi) ? lo : b.envHi * ratio;   // keep the band shape when moved
  b.envLo = maxf(b.envLo, maxf(4.0f * df, 2.0f));
  b.envOk = b.envHi > 1.2f * b.envLo;
  return b;
}

void clearAxis(AxisFeatures& a) {
  a.dcG = a.accRms = a.accPeak = a.accP2P = a.crest = a.kurtosis = a.skewness = NAN;
  a.velRms = a.accBandRms = a.hfRms = a.dispP2P = a.noiseFloorVel = NAN;
  for (uint8_t i = 0; i < ORDER_COUNT; ++i) a.orders[i] = NAN;
  a.subSyncVel = a.line2xVel = a.nonSyncVel = NAN;
  a.harmonicCount = a.halfHarmonicCount = 0;
  a.peakCount = 0;
  memset(a.peaks, 0, sizeof a.peaks);
  for (uint8_t i = 0; i < MM_BANDS; ++i) a.bands[i].rms = a.bands[i].peakHz = a.bands[i].peakAmp = NAN;
}

// The configured band edges, ascending (insertion sort of six values).
void sortedEdges(const AnalysisConfig& cfg, float* e) {
  for (uint8_t i = 0; i < MM_BANDS; ++i) {
    const float v = finitePos(cfg.bandEdges[i]) ? cfg.bandEdges[i] : MM_BAND_EDGE_DEFAULT[i];
    uint8_t j = i;
    while (j > 0 && e[j - 1] > v) { e[j] = e[j - 1]; --j; }
    e[j] = v;
  }
}

// Six-band method on the velocity spectrum (see the file header).  kLo/kHi
// are the bins of the velocity band [velLo, velHi] the ISO overall uses.
void sixBands(const float* vel, uint32_t nb, float df, float enbw, int32_t kLo, int32_t kHi, float f1,
              const float* edges, AxisFeatures& f) {
  if (kHi > (int32_t)nb - 1) kHi = (int32_t)nb - 1;
  for (uint8_t i = 0; i < MM_BANDS; ++i) {
    // first bin at or above e_i x 1X; the band ends before the next edge's first bin
    int32_t k0 = (int32_t)ceilf(edges[i] * f1 / df - 1e-4f);
    int32_t k1 = (i + 1 < MM_BANDS) ? (int32_t)ceilf(edges[i + 1] * f1 / df - 1e-4f) - 1 : kHi;
    if (k0 < kLo) k0 = kLo;
    if (k1 > kHi) k1 = kHi;
    BandValue& b = f.bands[i];
    b.rms = dsp::bandRmsPeak(vel, nb, df, k0, k1, enbw, &b.peakHz, &b.peakAmp);
  }
}

void clearEnv(EnvelopeFeatures& e) {
  e.valid = false;
  e.bandLoHz = e.bandHiHz = e.fs = e.df = e.rms = e.bandKurtosis = NAN;
  for (uint8_t i = 0; i < BD_COUNT; ++i) {
    e.defectSnrDb[i] = NAN;
    e.defectHarmonics[i] = 0;
  }
  e.innerSidebandDb = NAN;
  e.syncSnrDb = NAN;
  e.peakCount = 0;
  memset(e.peaks, 0, sizeof e.peaks);
}

inline uint32_t floorPow2(uint32_t v) {
  uint32_t p = 1;
  while (p * 2u <= v) p <<= 1;
  return p;
}

inline float orderTol(float f, float df) { return maxf(1.5f * df, 0.015f * f); }

// Velocity-domain features of one axis.  vel = velocity spectrum (zero
// outside the velocity band); it is turned into displacement at the end.
void velocityFeatures(float* vel, uint32_t nb, float df, float enbw, const Bands& b,
                      const SpeedEstimate& sp, const AnalysisConfig& cfg, const float* edges,
                      AxisFeatures& f, float* scratch) {
  const int32_t kLo = (int32_t)ceilf(b.velLo / df - 1e-4f);
  const int32_t kHi = (int32_t)floorf(b.velHi / df + 1e-4f);
  f.velRms = dsp::bandRms(vel, nb, df, b.velLo, b.velHi, enbw);
  f.noiseFloorVel = dsp::medianFloor(vel, nb, (uint32_t)kLo, (uint32_t)kHi, scratch, kScratch);

  Peak pk[kAxisPeaks];
  const uint8_t np = dsp::findPeaks(vel, nb, df, b.velLo, b.velHi, kPeakPromDb, enbw,
                                    pk, kAxisPeaks, scratch, kScratch);
  f.peakCount = (np < MM_MAX_PEAKS) ? np : MM_MAX_PEAKS;
  for (uint8_t i = 0; i < f.peakCount; ++i) f.peaks[i] = pk[i];

  const bool speedOk = finitePos(sp.hz);
  if (speedOk) {
    const float f1 = sp.hz;
    auto inBand = [&](float fq) { return fq >= b.velLo && fq <= b.velHi; };
    auto tone = [&](float fq) {
      return inBand(fq) ? dsp::toneRms(vel, nb, df, fq, orderTol(fq, df), enbw, nullptr) : NAN;
    };
    for (uint8_t i = 0; i < ORDER_COUNT; ++i) f.orders[i] = tone(ORDER_VALUES[i] * f1);

    // sub-synchronous band 0.2X..0.8X (part inside the velocity band)
    const float sLo = maxf(0.2f * f1, b.velLo), sHi = minf(0.8f * f1, b.velHi);
    f.subSyncVel = (sHi > sLo + df) ? dsp::bandRms(vel, nb, df, sLo, sHi, enbw) : NAN;

    // 2 x line frequency.  2X of a 2-pole or 4X of a 4-pole motor can sit
    // almost on 2xLF: with no shaft harmonic within 3 bins the line is
    // reported as measured; closer than that it is reported only when it is
    // a prominent (>= 12 dB) line whose interpolated frequency lies on 2xLF
    // (mains is stable to ~0.1 %) and >= 0.6 bin away from every harmonic -
    // i.e. the electrical line dominates the shared main lobe.  A 4-pole
    // motor at 1465-1490 RPM (4X 1.3-2.3 Hz below 100 Hz) was otherwise not
    // assessable at 3200 Hz x 4096 (0.78 Hz bins).
    const float f2l = 2.0f * cfg.lineHz;
    if (finitePos(f2l) && inBand(f2l)) {
      const float tol2 = maxf(df, 0.004f * f2l);
      float fFound = NAN;
      const float lx = dsp::toneRms(vel, nb, df, f2l, tol2, enbw, &fFound);
      float near = 1e9f, nearFound = 1e9f;
      for (uint8_t k = 1; k <= 8; ++k) {
        near = minf(near, fabsf((float)k * f1 - f2l));
        if (finitePos(fFound)) nearFound = minf(nearFound, fabsf((float)k * f1 - fFound));
      }
      if (near > 3.0f * df) {
        f.line2xVel = lx;
      } else if (finitePos(fFound) && fabsf(fFound - f2l) <= 0.3f * df && nearFound >= 0.6f * df) {
        const float snr = dsp::toneSnrDb(vel, nb, df, f2l, tol2, maxf(10.0f * df, 0.1f * f2l), enbw,
                                         scratch, kScratch);
        if (snr >= 12.0f) f.line2xVel = lx;
      }
    }

    // harmonic / half-harmonic counts
    const float a1 = f.orders[ORD_1X];
    const float thr = (a1 == a1) ? kHarmFrac * a1 : 0.0f;
    const float halfW = maxf(10.0f * df, 0.25f * f1);
    auto counts = [&](float ord, float amp) {
      const float fq = ord * f1;
      if (!(amp > thr) || !inBand(fq)) return false;
      const float snr = dsp::toneSnrDb(vel, nb, df, fq, orderTol(fq, df), halfW, enbw, scratch, kScratch);
      return snr > kHarmSnrDb;
    };
    static const uint8_t kHarmIdx[9] = {ORD_2X, ORD_3X, ORD_4X, ORD_5X, ORD_6X, ORD_7X, ORD_8X, ORD_9X, ORD_10X};
    uint8_t hc = 0;
    for (uint8_t i = 0; i < 9; ++i) {
      const float ord = ORDER_VALUES[kHarmIdx[i]];
      if (cfg.blades >= 2 && (float)cfg.blades == ord) continue;   // vane/blade pass is not looseness
      if (counts(ord, f.orders[kHarmIdx[i]])) ++hc;
    }
    f.harmonicCount = hc;
    uint8_t hh = 0;
    if (counts(0.5f, f.orders[ORD_0_5X])) ++hh;
    if (counts(1.5f, f.orders[ORD_1_5X])) ++hh;
    if (counts(2.5f, f.orders[ORD_2_5X])) ++hh;
    if (counts(3.5f, tone(3.5f * f1))) ++hh;
    f.halfHarmonicCount = hh;

    // non-synchronous lines: not near k x 0.5X and not on a mains multiple.
    // The order tolerance is capped at 0.1X so that it never covers more
    // than 40 % of the half-order grid (above ~17X a plain 1.5 % would make
    // every line "synchronous", e.g. BPFO harmonics around a resonance).
    float p2 = 0.0f;
    for (uint8_t i = 0; i < np; ++i) {
      const float fq = pk[i].freqHz;
      const float tol = maxf(1.5f * df, minf(0.015f * fq, 0.1f * f1));
      const float halfOrd = 0.5f * f1;
      const float k = floorf(fq / halfOrd + 0.5f);
      if (k >= 1.0f && fabsf(fq - k * halfOrd) <= tol) continue;
      bool mains = false;
      for (uint8_t m = 1; m <= 4 && !mains; ++m) mains = fabsf(fq - (float)m * cfg.lineHz) <= tol;
      if (mains) continue;
      p2 += pk[i].amp * pk[i].amp;
    }
    f.nonSyncVel = sqrtf(p2);

    sixBands(vel, nb, df, enbw, kLo, kHi, f1, edges, f);

    // Sub-synchronous lines (0.2X..0.8X).  At 1480 RPM that is 4.9..19.7 Hz
    // but the velocity band starts at 10 Hz, and belts run at 0.2-0.5X, oil
    // whirl at ~0.42X (10.4 Hz).  So the range is searched on its own, in
    // the WHITENED spectrum vel[k] * k (proportional to acceleration): the
    // ADXL345 noise is white in acceleration, so its velocity floor rises as
    // 1/f towards DC and a median floor clipped at the band edge made noise
    // bins look 10 dB "prominent" there (0.1-0.3 mm/s of pure noise per bin
    // at 5-10 Hz).  The lines found (>= 12 dB over the flat floor) replace the
    // main list's entries in that range; amplitudes are read back from the
    // velocity spectrum.  Band values (velRms, nonSyncVel, subSyncVel, ISO)
    // are unaffected.
    const float qLo = maxf(0.2f * f1, b.subLo), qHi = minf(0.8f * f1, b.velHi);
    const int32_t kq1 = (int32_t)(qHi / df) + 2;
    if (qHi > qLo + 8.0f * df && kq1 + 2 < (int32_t)nb) {
      float* w = dsp::workB();                      // free here (acc copy already stored)
      for (int32_t k = 0; k <= kq1 + 1; ++k) w[k] = vel[k] * (float)k;
      Peak subPk[3];
      const uint8_t ns = dsp::findPeaks(w, (uint32_t)(kq1 + 2), df, qLo, qHi, kSubPromDb, enbw, subPk, 3,
                                        scratch, kScratch);
      uint8_t m = 0;                                // drop the main list's lines in [qLo, qHi]
      for (uint8_t i = 0; i < f.peakCount; ++i)
        if (f.peaks[i].freqHz < qLo || f.peaks[i].freqHz > qHi) f.peaks[m++] = f.peaks[i];
      f.peakCount = m;
      for (uint8_t i = 0; i < ns; ++i) {
        Peak p = subPk[i];
        p.amp = dsp::toneRms(vel, nb, df, p.freqHz, df, enbw, nullptr);
        if (!(p.amp > 0.0f)) continue;
        uint8_t pos = f.peakCount;
        while (pos > 0 && f.peaks[pos - 1].amp < p.amp) --pos;
        if (pos >= MM_MAX_PEAKS) continue;
        const uint8_t last = (f.peakCount < MM_MAX_PEAKS) ? f.peakCount : (uint8_t)(MM_MAX_PEAKS - 1);
        for (uint8_t j = last; j > pos; --j) f.peaks[j] = f.peaks[j - 1];
        f.peaks[pos] = p;
        if (f.peakCount < MM_MAX_PEAKS) ++f.peakCount;
      }
    }
  }

  // displacement (um RMS per bin) -> sine-equivalent peak-to-peak of the band
  dsp::velToDispInPlace(vel, nb, df, b.velLo, b.velHi);
  f.dispP2P = 2.82842712f * dsp::bandRms(vel, nb, df, b.velLo, b.velHi, enbw);
}

// Analytic-signal ("FFT") envelope of src[3i] in [fLo, fHi]:
//   record (mean removed, 1/32-length cosine tapers at both ends against the
//   circular wrap-around) -> rfft -> keep the band bins, shifted to base band
//   -> inverse complex FFT of M points -> |z| = envelope at fsOut = M fs/n.
// Why not dsp::envelopeI16 (rectifier + low-pass)?  At the default 800 Hz ODR
// the envelope band (150..360 Hz) sits right under Nyquist, and |x| has its
// harmonics at 2f = 300..720 Hz: they alias straight back into the envelope
// spectrum as ghost lines at fs - 2 f_line, stronger than the defect lines.
// The analytic envelope has no 2f term at all, and choosing M >= 2.5 x the
// band width in bins makes the decimation alias-free too.
// band kurtosis: for a band signal x = e cos(phi) with uniform phase,
// kurt(x) = 1.5 E[e^4] / E[e^2]^2 (Gaussian noise -> 3, sine -> 1.5), and
// RMS(x) = sqrt(E[e^2] / 2) - both straight from the envelope samples.
// Memory: spectrum in workA[0, n), then the base band is built IN PLACE over
// it in workA[0, 2M) (the band bins only move down, see below), output in
// out[0, M) (M <= MM_ENV_MAX_N).  So workA needs max(n, 2M) floats, not
// n + 2M: a 4096-point record with M = 2048 fits MM_FFT_MAX_N = 4096.
// Returns M (0 on failure).
uint32_t fftEnvelope(const int16_t* src, uint32_t n, float scale, float fs, float fLo, float fHi,
                     float* out, float* fsOut, float* bandKurt) {
  float* a = dsp::workA();
  if (n > MM_FFT_MAX_N) return 0;
  const float df = fs / (float)n;
  int32_t kLo = (int32_t)ceilf(fLo / df - 1e-4f);
  int32_t kHi = (int32_t)floorf(fHi / df + 1e-4f);
  if (kLo < 1) kLo = 1;
  if (kHi > (int32_t)n / 2 - 1) kHi = (int32_t)n / 2 - 1;
  if (kHi - kLo < 4) return 0;
  uint32_t L = (uint32_t)(kHi - kLo + 1);
  uint32_t M = 64;
  while ((float)M < 2.5f * (float)L && M < MM_ENV_MAX_N) M <<= 1;
  while (2u * M > MM_FFT_MAX_N && M > 64) M >>= 1;
  if (L > M) { L = M; kHi = kLo + (int32_t)M - 1; }   // very wide band: keep its lower part

  int64_t sum = 0;
  for (uint32_t i = 0; i < n; ++i) sum += src[3 * i];
  const float meanC = (float)sum / (float)n;
  const uint32_t taper = n / 32;
  for (uint32_t i = 0; i < n; ++i) {
    float w = 1.0f;
    if (i < taper) w = dsp::windowValue(WIN_HANN, i, 2 * taper);                 // rising half
    else if (i >= n - taper) w = dsp::windowValue(WIN_HANN, n - i, 2 * taper);   // falling half
    a[i] = ((float)src[3 * i] - meanC) * scale * w;
  }
  dsp::rfft(a, (uint16_t)n);

  // Base band of M complex points, in place: bin kLo+j moves to slot j.  The
  // source index 2(kLo+j) is always above the destination 2j (kLo >= 1), so an
  // ascending copy never overwrites a bin before it is read; everything
  // above the band (up to 2M, possibly beyond n) is then zeroed.
  float* y = a;
  for (uint32_t j = 0; j < L; ++j) {                 // packed rfft: Re X_k = a[2k], Im X_k = a[2k+1]
    y[2 * j] = a[2 * (kLo + j)];
    y[2 * j + 1] = a[2 * (kLo + j) + 1];
  }
  for (uint32_t i = 2u * L; i < 2u * M; ++i) y[i] = 0.0f;
  dsp::cfft(y, (uint16_t)M, true);                   // includes 1/M
  // z(t) = (2/n) sum_k X_k e^{+i w_k t}: x = A cos -> |z| = A
  const float g = 2.0f * (float)M / (float)n;
  float s1 = 0.0f, s2 = 0.0f, s4 = 0.0f;
  for (uint32_t m = 0; m < M; ++m) {
    const float re = y[2 * m], im = y[2 * m + 1];
    const float e2 = g * g * (re * re + im * im);
    const float e = sqrtf(e2);
    out[m] = e;
    s1 += e;
    s2 += e2;
    s4 += e2 * e2;
  }
  const float mean = s1 / (float)M;
  for (uint32_t m = 0; m < M; ++m) out[m] -= mean;
  const float m2 = s2 / (float)M, m4 = s4 / (float)M;
  *fsOut = (float)M * df;
  *bandKurt = (m2 > 0.0f) ? 1.5f * m4 / (m2 * m2) : NAN;
  return M;
}

// Envelope analysis of one axis into e (+ store the envelope spectrum).
void envelopeFeatures(uint8_t source, const int16_t* src, uint32_t n, float fs, float scale,
                      const Bands& b, const SpeedEstimate& sp, const AnalysisConfig& cfg,
                      uint32_t captureId, EnvelopeFeatures& e, float* scratch) {
  if (!b.envOk) return;
  float* tbuf = dsp::workB();
  float* a = dsp::workA();
  float fsOut = NAN, kurt = NAN;
  const uint32_t mf = fftEnvelope(src, n, scale, fs, b.envLo, b.envHi, tbuf, &fsOut, &kurt);
  if (mf < 64 || !finitePos(fsOut)) return;

  float s2 = 0.0f;
  for (uint32_t i = 0; i < mf; ++i) s2 += tbuf[i] * tbuf[i];
  const dsp::WindowInfo wi = dsp::windowInfo(WIN_HANN, mf);   // Hann: detection, not amplitude flatness
  for (uint32_t i = 0; i < mf; ++i) a[i] = tbuf[i] * dsp::windowValue(WIN_HANN, i, mf);
  dsp::rfft(a, (uint16_t)mf);
  dsp::rmsAmplitudeInPlace(a, (uint16_t)mf, wi.sum);
  const uint32_t nb = mf / 2 + 1;
  const float df = fsOut / (float)mf;
  const float enbw = wi.enbwBins;

  e.valid = true;
  e.bandLoHz = b.envLo;
  e.bandHiHz = b.envHi;
  e.fs = fsOut;
  e.df = df;
  e.rms = sqrtf(s2 / (float)mf);
  e.bandKurtosis = kurt;

  const float fTop = 0.4f * fsOut;                   // envelope low-pass corner
  const float fBot = 2.0f * df;
  auto inRange = [&](float f) { return f >= fBot && f <= fTop; };
  auto snrAt = [&](float f, float tol) {
    const float halfW = maxf(12.0f * df, 0.15f * f);
    return dsp::toneSnrDb(a, nb, df, f, tol, halfW, enbw, scratch, kScratch);
  };

  e.peakCount = dsp::findPeaks(a, nb, df, fBot, fTop, kEnvPeakPromDb, enbw, e.peaks, 4, scratch, kScratch);

  const bool speedOk = finitePos(sp.hz);
  if (speedOk && inRange(sp.hz)) e.syncSnrDb = snrAt(sp.hz, orderTol(sp.hz, df));

  if (speedOk && cfg.bearingValid) {
    float found[BD_COUNT];
    for (uint8_t d = 0; d < BD_COUNT; ++d) {
      found[d] = NAN;
      const float ord = cfg.bearingOrders[d] * ((d == BD_BSF) ? 2.0f : 1.0f);   // ball defect at 2 x BSF
      const float fd = ord * sp.hz;
      if (!finitePos(fd) || !inRange(fd)) continue;
      const float tol = 1.5f * df + 0.02f * fd;      // rolling-element slip
      e.defectSnrDb[d] = snrAt(fd, tol);
      float fFound = NAN;
      dsp::toneRms(a, nb, df, fd, tol, enbw, &fFound);
      const bool hit = e.defectSnrDb[d] > kDefectHarmDb && finitePos(fFound);
      found[d] = hit ? fFound : NAN;
      // Harmonics are counted only at exact multiples of a line that was
      // actually found: the fundamental (+6 dB), else the 2nd harmonic
      // (+8 dB, it is searched in a 2x wider window).  A +/-2 % window at 4x
      // the defect frequency spans ~40 bins at 0.39 Hz/bin, and in noise one
      // of 40 Rayleigh bins exceeds +6 dB with p ~ 0.9 - the old loose
      // search counted "harmonics" on most healthy machines.
      uint8_t h = hit ? 1 : 0;
      float base = hit ? fFound : NAN;
      uint8_t k0 = 2;
      if (!hit && inRange(2.0f * fd)) {
        const float f2 = 2.0f * fd, t2 = 1.5f * df + 0.02f * f2;
        float f2Found = NAN;
        dsp::toneRms(a, nb, df, f2, t2, enbw, &f2Found);
        if (snrAt(f2, t2) > kDefectBaseDb && finitePos(f2Found)) {
          base = 0.5f * f2Found;
          h = 1;
          k0 = 3;
        }
      }
      for (uint8_t k = k0; k <= 4 && finitePos(base); ++k) {
        const float fk = (float)k * base;
        if (!inRange(fk)) break;
        if (snrAt(fk, maxf(1.5f * df, 0.005f * fk)) > kDefectHarmDb) ++h;
      }
      e.defectHarmonics[d] = h;
    }
    // BPFI sidebands at +/-1X (load-zone modulation of an inner-race defect)
    const float fi = finitePos(found[BD_BPFI]) ? found[BD_BPFI] : cfg.bearingOrders[BD_BPFI] * sp.hz;
    if (finitePos(fi)) {
      float sum = 0.0f;
      uint8_t cnt = 0;
      const float sb[2] = {fi - sp.hz, fi + sp.hz};
      for (uint8_t i = 0; i < 2; ++i) {
        if (!inRange(sb[i])) continue;
        const float s = snrAt(sb[i], maxf(1.5f * df, 0.01f * sb[i]));
        if (s == s) { sum += s; ++cnt; }
      }
      if (cnt) e.innerSidebandDb = sum / (float)cnt;
    }
  }

  const uint8_t slot = SpectrumStore::slotFor(source, AXIS_NONE, SPEC_ENV);
  if (slot != SLOT_INVALID)
    g_spectra.store(slot, a, (uint16_t)nb, df, captureId, sp.hz, cfg.avgMode, cfg.avgCount);
}

} // namespace

bool VibrationAnalyzer::analyze(uint8_t source, const int16_t* xyz, uint16_t n, uint8_t axesMask,
                                float fs, float lsbToG, int16_t clipCounts,
                                const AnalysisConfig& cfg, uint32_t captureId, uint32_t timestampMs,
                                VibrationResult& out) {
  out.valid = false;
  out.source = source;
  out.captureId = captureId;
  out.timestampMs = timestampMs;
  out.fs = fs;
  out.df = NAN;
  out.n = 0;
  out.fmaxHz = (fs > 0.0f) ? fs / 2.56f : NAN;
  out.axesMask = 0;
  out.primaryAxis = AXIS_NONE;
  out.axialAxis = (cfg.axialAxis <= AXIS_Z) ? cfg.axialAxis : (uint8_t)AXIS_NONE;
  for (uint8_t a = 0; a < 3; ++a) clearAxis(out.axis[a]);
  clearEnv(out.env);
  out.speed.hz = NAN;
  out.speed.confidence = 0.0f;
  out.speed.source = SPEED_NONE;
  out.overallVel = NAN;
  sortedEdges(cfg, out.bandEdges);
  out.bandHiHz = NAN;
  out.isoZone = ZONE_NA;
  out.tiltPitchDeg = out.tiltRollDeg = NAN;
  out.clipped = false;
  out.overrun = false;                               // set by the acquisition layer

  axesMask &= 0x07;
  const uint32_t nfft = floorPow2((n < MM_ACC_MAX_N) ? n : MM_ACC_MAX_N);
  if (!xyz || axesMask == 0 || nfft < 64 || !finitePos(fs) || !finitePos(lsbToG)) return false;

  const float df = fs / (float)nfft;
  const uint32_t nb = nfft / 2 + 1;
  out.df = df;
  out.n = (uint16_t)nfft;
  out.axesMask = axesMask;

  // primary radial axis: as configured if analysed, else the first analysed
  // non-axial axis, else whatever is there
  uint8_t prim = cfg.primaryAxis;
  if (prim > AXIS_Z || !(axesMask & (1u << prim))) {
    prim = AXIS_NONE;
    for (uint8_t a = 0; a < 3 && prim == AXIS_NONE; ++a)
      if ((axesMask & (1u << a)) && a != out.axialAxis) prim = a;
    for (uint8_t a = 0; a < 3 && prim == AXIS_NONE; ++a)
      if (axesMask & (1u << a)) prim = a;
  }
  out.primaryAxis = prim;

  const Bands b = makeBands(cfg, fs, df);
  if (b.velOk) {                                     // band 6 ends at the top of the velocity band
    const float last = (float)(nb - 1) * df;
    out.bandHiHz = minf(b.velHi, last);
  }
  float scratch[kScratch];
  float* spec = dsp::workA();
  float* backup = dsp::workB();
  float scale[3], bias[3];
  for (uint8_t a = 0; a < 3; ++a) {
    scale[a] = lsbToG * cfg.gain[a];
    bias[a] = -cfg.offsetG[a] * cfg.gain[a];         // g = (raw*lsb - offset) * gain
  }

  // manual speed is known up front
  if (cfg.speedMode == SPEEDMODE_MANUAL && finitePos(cfg.rpmNominal)) {
    out.speed.hz = cfg.rpmNominal / 60.0f;
    out.speed.confidence = 1.0f;
    out.speed.source = SPEED_MANUAL;
  }

  const uint8_t order[3] = {prim, (uint8_t)((prim + 1) % 3), (uint8_t)((prim + 2) % 3)};
  for (uint8_t oi = 0; oi < 3; ++oi) {
    const uint8_t ax = order[oi];
    if (!(axesMask & (1u << ax))) continue;
    AxisFeatures& f = out.axis[ax];
    const int16_t* src = xyz + ax;

    if (clipCounts > 0) {
      for (uint32_t i = 0; i < nfft && !out.clipped; ++i) {
        const int32_t v = src[3 * i];
        out.clipped = (v >= clipCounts || v <= -clipCounts);
      }
    }

    const dsp::TimeStats ts = dsp::timeStatsI16(src, nfft, 3, scale[ax], bias[ax]);
    f.dcG = ts.mean;
    f.accRms = ts.rms;
    f.accPeak = ts.peak;
    f.accP2P = ts.p2p;
    f.crest = ts.crest;
    f.kurtosis = ts.kurtosis;
    f.skewness = ts.skewness;

    const dsp::WindowInfo wi = dsp::loadWindowedI16(src, 3, nfft, scale[ax], bias[ax], cfg.window, spec, nullptr);
    dsp::rfft(spec, (uint16_t)nfft);
    dsp::rmsAmplitudeInPlace(spec, (uint16_t)nfft, wi.sum);
    const float enbw = wi.enbwBins;
    f.accBandRms = dsp::bandRms(spec, nb, df, b.velLo, b.top, enbw);
    f.hfRms = dsp::bandRms(spec, nb, df, b.hfLo, b.top, enbw);

    const uint8_t slot = SpectrumStore::slotFor(source, ax, SPEC_ACC);
    const bool estimate = (ax == prim) && out.speed.source == SPEED_NONE && b.velOk;
    if (estimate) memcpy(backup, spec, nb * sizeof(float));   // store after the speed is known
    else if (slot != SLOT_INVALID)
      g_spectra.store(slot, spec, (uint16_t)nb, df, captureId, out.speed.hz, cfg.avgMode, cfg.avgCount);

    if (!b.velOk) continue;                          // capture too slow for the velocity band
    dsp::accToVelInPlace(spec, nb, df, b.subLo, b.velHi);   // features below velLo: sub-sync only
    if (estimate) {
      const float hint = finitePos(cfg.rpmNominal) ? cfg.rpmNominal / 60.0f : 0.0f;
      out.speed = estimateSpeed(spec, nb, df, hint, cfg.rpmTolPct, cfg.lineHz, b.velLo, b.velHi, enbw);
    }
    if (estimate && slot != SLOT_INVALID)
      g_spectra.store(slot, backup, (uint16_t)nb, df, captureId, out.speed.hz, cfg.avgMode, cfg.avgCount);
    velocityFeatures(spec, nb, df, enbw, b, out.speed, cfg, out.bandEdges, f, scratch);
  }
  // envelope of the primary axis
  envelopeFeatures(source, xyz + prim, nfft, fs, scale[prim], b, out.speed, cfg, captureId, out.env, scratch);

  // ISO overall: largest radial velocity (all analysed axes if only the axial one is)
  float overall = NAN;
  for (int pass = 0; pass < 2 && overall != overall; ++pass) {
    for (uint8_t a = 0; a < 3; ++a) {
      if (!(axesMask & (1u << a)) || (pass == 0 && a == out.axialAxis)) continue;
      const float v = out.axis[a].velRms;
      if (v == v && (overall != overall || v > overall)) overall = v;
    }
  }
  out.overallVel = overall;
  out.isoZone = isoZone(overall, cfg.isoClass);

  // tilt from the gravity vector (needs all three axes)
  if (axesMask == 0x07) {
    const float gx = out.axis[0].dcG, gy = out.axis[1].dcG, gz = out.axis[2].dcG;
    const float g = sqrtf(gx * gx + gy * gy + gz * gz);
    if (g > 0.3f && g < 3.0f) {
      out.tiltRollDeg = atan2f(gy, gz) * kRadToDeg;
      out.tiltPitchDeg = atan2f(-gx, sqrtf(gy * gy + gz * gz)) * kRadToDeg;
    }
  }

  out.valid = true;
  return true;
}

} // namespace mm
