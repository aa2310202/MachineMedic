// =============================================================================
//  MachineMedic - SignalGen.cpp  (host unit tests only)
//  Implementation of the synthetic signal generator (see SignalGen.h).
//  Everything is computed in double precision and is completely independent
//  of the firmware DSP code under test (own filters, no dsp:: calls), so a
//  bug in the DSP layer cannot hide itself by also corrupting the stimulus.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "SignalGen.h"
#include <cmath>
#include <cstdio>
#include <algorithm>

namespace sig {

// ------------------------------------------------------------------ basics --
Buf zeros(uint32_t n) { return Buf(n, 0.0f); }

float mean(const Buf& x) {
  if (x.empty()) return 0.0f;
  double s = 0;
  for (float v : x) s += v;
  return (float)(s / (double)x.size());
}

float rms(const Buf& x) {
  if (x.empty()) return 0.0f;
  const double m = mean(x);
  double s = 0;
  for (float v : x) { const double d = v - m; s += d * d; }
  return (float)std::sqrt(s / (double)x.size());
}

void addDc(Buf& x, float dc) { for (float& v : x) v += dc; }
void scale(Buf& x, float k) { for (float& v : x) v *= k; }

void add(Buf& dst, const Buf& src) {
  const size_t n = std::min(dst.size(), src.size());
  for (size_t i = 0; i < n; ++i) dst[i] += src[i];
}

void addSine(Buf& x, float fs, float freqHz, float rmsAmp, float phaseRad) {
  const double a = std::sqrt(2.0) * rmsAmp;
  const double w = 2.0 * kPi * freqHz / fs;
  for (size_t i = 0; i < x.size(); ++i)
    x[i] += (float)(a * std::sin(w * (double)i + phaseRad));
}

float velToAccG(float freqHz, float velRmsMms) {
  return (float)(velRmsMms * 2.0 * kPi * freqHz / kGmm);
}

float accGToVel(float freqHz, float accRmsG) {
  return (float)(accRmsG * kGmm / (2.0 * kPi * freqHz));
}

void addVelSine(Buf& accG, float fs, float freqHz, float velRmsMms, float phaseRad) {
  addSine(accG, fs, freqHz, velToAccG(freqHz, velRmsMms), phaseRad);
}

void addHarmonics(Buf& x, float fs, float f0, const float* rmsAmp, int count) {
  for (int k = 0; k < count; ++k) {
    if (rmsAmp[k] == 0.0f) continue;
    const float phase = 0.5f + 0.37f * (float)(k * k);
    addSine(x, fs, f0 * (float)(k + 1), rmsAmp[k], phase);
  }
}

// ------------------------------------------------------------------- noise --
void addNoise(Buf& x, float sigma, mmtest::Rng& rng) {
  for (float& v : x) v += sigma * rng.gauss();
}

namespace {
// Minimal double-precision RBJ biquad (independent of mm::dsp::Biquad).
struct Bq {
  double b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0, z1 = 0, z2 = 0;
  void set(bool high, double fs, double fc, double q) {
    const double w0 = 2.0 * kPi * fc / fs, cs = std::cos(w0), al = std::sin(w0) / (2.0 * q);
    const double a0 = 1.0 + al;
    if (high) { b0 = (1.0 + cs) / 2.0; b1 = -(1.0 + cs); }
    else      { b0 = (1.0 - cs) / 2.0; b1 = 1.0 - cs; }
    b2 = b0;
    b0 /= a0; b1 /= a0; b2 /= a0;
    a1 = -2.0 * cs / a0; a2 = (1.0 - al) / a0;
    z1 = z2 = 0;
  }
  double run(double x) {
    const double y = b0 * x + z1;
    z1 = b1 * x - a1 * y + z2;
    z2 = b2 * x - a2 * y;
    return y;
  }
};
} // namespace

void addBandNoise(Buf& x, float fs, float fLo, float fHi, float rmsAmp, mmtest::Rng& rng) {
  const size_t n = x.size();
  if (n == 0) return;
  // Generate a longer record and drop the start so the filter transient is gone.
  const size_t lead = 2048;
  std::vector<double> w(n + lead);
  for (double& v : w) v = rng.gauss();
  Bq st[8];
  const double q[2] = {0.54119610, 1.30656296};      // 4th-order Butterworth
  for (int pass = 0; pass < 2; ++pass) {
    for (int s = 0; s < 2; ++s) st[pass * 4 + s].set(true, fs, fLo, q[s]);
    for (int s = 0; s < 2; ++s) st[pass * 4 + 2 + s].set(false, fs, fHi, q[s]);
  }
  for (double& v : w)
    for (int s = 0; s < 8; ++s) v = st[s].run(v);
  double m = 0, ss = 0;
  for (size_t i = 0; i < n; ++i) m += w[lead + i];
  m /= (double)n;
  for (size_t i = 0; i < n; ++i) { const double d = w[lead + i] - m; ss += d * d; }
  const double g = (ss > 0) ? rmsAmp / std::sqrt(ss / (double)n) : 0.0;
  for (size_t i = 0; i < n; ++i) x[i] += (float)((w[lead + i] - m) * g);
}

// ----------------------------------------------------- bearing defect model --
ImpactTrain impactTrain(float rateHz, float resonanceHz, float peak) {
  ImpactTrain p;
  p.rateHz = rateHz;
  p.resonanceHz = resonanceHz;
  p.zeta = 0.05f;
  p.peak = peak;
  p.jitterPct = 0.5f;
  p.amHz = 0.0f;
  p.amDepth = 0.0f;
  p.startS = 0.0f;
  return p;
}

static void addRingdown(Buf& x, double fs, double t0, double freqHz, double zeta, double amp) {
  const double w = 2.0 * kPi * freqHz;
  const double wd = w * std::sqrt(std::max(1e-9, 1.0 - zeta * zeta));
  const double decay = zeta * w;
  const double tEnd = t0 + std::log(1e5) / std::max(decay, 1e-9);    // until -100 dB
  long i0 = (long)std::ceil(t0 * fs);
  if (i0 < 0) i0 = 0;
  const long i1 = std::min<long>((long)x.size() - 1, (long)std::floor(tEnd * fs));
  for (long i = i0; i <= i1; ++i) {
    const double t = (double)i / fs - t0;
    x[(size_t)i] += (float)(amp * std::exp(-decay * t) * std::sin(wd * t));
  }
}

void addImpacts(Buf& x, float fs, const ImpactTrain& p, mmtest::Rng& rng) {
  if (!(p.rateHz > 0) || x.empty()) return;
  const double T = 1.0 / p.rateHz;
  const double dur = (double)x.size() / fs;
  double t = p.startS;
  while (t < dur) {
    double strength = 1.0;
    if (p.amHz > 0) strength = 1.0 + p.amDepth * std::cos(2.0 * kPi * p.amHz * t);
    if (strength < 0) strength = 0;
    addRingdown(x, fs, t, p.resonanceHz, p.zeta, p.peak * strength);
    double period = T * (1.0 + 0.01 * p.jitterPct * rng.gauss());
    if (period < 0.2 * T) period = 0.2 * T;
    t += period;
  }
}

void amModulate(Buf& x, float fs, float fmHz, float depth, float phaseRad) {
  const double w = 2.0 * kPi * fmHz / fs;
  for (size_t i = 0; i < x.size(); ++i)
    x[i] *= (float)(1.0 + depth * std::cos(w * (double)i + phaseRad));
}

void addDecayingSine(Buf& x, float fs, float freqHz, float zeta, float peak, float t0S) {
  addRingdown(x, fs, t0S, freqHz, zeta, peak);
}

// -------------------------------------------------------- quantisation ------
static int16_t quant(float v, float lsb, int32_t clip) {
  double c = std::floor((double)v / lsb + 0.5);
  if (c > clip) c = clip;
  if (c < -clip) c = -clip;
  return (int16_t)c;
}

std::vector<int16_t> toI16(const Buf& x, float lsb, int32_t clip) {
  if (clip > 32767) clip = 32767;
  std::vector<int16_t> out(x.size());
  for (size_t i = 0; i < x.size(); ++i) out[i] = quant(x[i], lsb, clip);
  return out;
}

std::vector<int16_t> interleave3(const Buf& x, const Buf& y, const Buf& z, float lsb, int32_t clip) {
  if (clip > 32767) clip = 32767;
  const size_t n = std::min(x.size(), std::min(y.size(), z.size()));
  std::vector<int16_t> out(3 * n);
  for (size_t i = 0; i < n; ++i) {
    out[3 * i + 0] = quant(x[i], lsb, clip);
    out[3 * i + 1] = quant(y[i], lsb, clip);
    out[3 * i + 2] = quant(z[i], lsb, clip);
  }
  return out;
}

// ---------------------------------------------------- 3-axis machine model --
Machine3::Machine3(float fs_, uint32_t n_, float shaftHz_) : fs(fs_), n(n_), shaftHz(shaftHz_) {
  for (int a_ = 0; a_ < 3; ++a_) a[a_] = zeros(n_);
}

Machine3& Machine3::gravity(float gx, float gy, float gz) {
  addDc(a[0], gx); addDc(a[1], gy); addDc(a[2], gz);
  return *this;
}

Machine3& Machine3::order(int axis, float ord, float velRmsMms, float phaseRad) {
  addVelSine(a[axis], fs, ord * shaftHz, velRmsMms, phaseRad);
  return *this;
}

Machine3& Machine3::tone(int axis, float freqHz, float velRmsMms, float phaseRad) {
  addVelSine(a[axis], fs, freqHz, velRmsMms, phaseRad);
  return *this;
}

Machine3& Machine3::noise(float sigmaG, mmtest::Rng& rng) {
  for (int k = 0; k < 3; ++k) addNoise(a[k], sigmaG, rng);
  return *this;
}

Machine3& Machine3::noise(int axis, float sigmaG, mmtest::Rng& rng) {
  addNoise(a[axis], sigmaG, rng);
  return *this;
}

Machine3& Machine3::impacts(int axis, const ImpactTrain& p, mmtest::Rng& rng) {
  addImpacts(a[axis], fs, p, rng);
  return *this;
}

std::vector<int16_t> Machine3::capture(float lsbG, int32_t clipCounts) const {
  return interleave3(a[0], a[1], a[2], lsbG, clipCounts);
}

} // namespace sig
