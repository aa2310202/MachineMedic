// =============================================================================
//  MachineMedic - test_dsp.cpp
//  Unit tests of the DSP primitives (src/dsp): FFT accuracy against a
//  double-precision DFT, the spectrum amplitude convention (RMS per bin,
//  coherent-gain corrected, ENBW band power), windows, statistics, filters,
//  envelope demodulation, peak search and the centi-dB encoding.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include "src/dsp/Dsp.h"
#include "src/core/Settings.h"
#include <algorithm>
#include <cmath>
#include <vector>

using namespace mm;
using namespace mm::dsp;

namespace {

const double kPiD = 3.14159265358979323846;

// Reference DFT (double): X[k] = sum x[t] exp(-2 pi i k t / n)
void dftRef(const std::vector<double>& re, const std::vector<double>& im,
            std::vector<double>& Xr, std::vector<double>& Xi, size_t kCount) {
  const size_t n = re.size();
  Xr.assign(kCount, 0.0);
  Xi.assign(kCount, 0.0);
  for (size_t k = 0; k < kCount; ++k) {
    double sr = 0, si = 0;
    for (size_t t = 0; t < n; ++t) {
      const double a = -2.0 * kPiD * (double)((k * t) % n) / (double)n;
      const double c = std::cos(a), s = std::sin(a);
      sr += re[t] * c - im[t] * s;
      si += re[t] * s + im[t] * c;
    }
    Xr[k] = sr;
    Xi[k] = si;
  }
}

// Amplitude spectrum of a float record (copied into workA) with window w.
uint32_t ampSpectrumF(const std::vector<float>& x, uint32_t n, uint8_t win, WindowInfo* wiOut) {
  float* a = workA();
  const WindowInfo wi = windowInfo(win, n);
  double m = 0;
  for (uint32_t i = 0; i < n; ++i) m += x[i];
  m /= n;
  for (uint32_t i = 0; i < n; ++i) a[i] = (float)(x[i] - m) * windowValue(win, i, n);
  rfft(a, (uint16_t)n);
  rmsAmplitudeInPlace(a, (uint16_t)n, wi.sum);
  if (wiOut) *wiOut = wi;
  return n / 2 + 1;
}

// Steady-state gain (dB) of a filter-processing lambda for a sine at f.
template <class F>
double sineGainDb(F&& process, float fs, float f) {
  const int n = 24000, skip = 8000;
  double si = 0, so = 0;
  for (int i = 0; i < n; ++i) {
    const float x = (float)std::sin(2.0 * kPiD * f * i / fs);
    const float y = process(x);
    if (i >= skip) { si += (double)x * x; so += (double)y * y; }
  }
  return 10.0 * std::log10(so / si);
}

} // namespace

// ------------------------------------------------------------------- FFT ---
MM_TEST(dsp_fft_init_and_buffers) {
  CHECK(fftInit());
  CHECK(workA() != nullptr);
  CHECK(workB() != nullptr);
  CHECK(workA() != workB());
  // Whole buffers are writable and independent.
  float* a = workA();
  float* b = workB();
  for (uint32_t i = 0; i < MM_FFT_MAX_N; ++i) a[i] = (float)i;
  for (uint32_t i = 0; i < MM_WORKB_N; ++i) b[i] = -(float)i;
  bool ok = true;
  for (uint32_t i = 0; i < MM_FFT_MAX_N; ++i) ok &= (a[i] == (float)i);
  for (uint32_t i = 0; i < MM_WORKB_N; ++i) ok &= (b[i] == -(float)i);
  CHECK_MSG(ok, "workA/workB overlap or are not fully writable");
  CHECK(MM_WORKB_N >= MM_ENV_MAX_N && MM_WORKB_N >= MM_AUDIO_MAX_BINS);
}

MM_TEST(dsp_cfft_matches_reference_dft) {
  mmtest::Rng rng(0xC0FFEEu);
  // up to the largest supported complex size (MM_FFT_MAX_N / 2, the base of
  // the largest real FFT)
  const uint16_t sizes[] = {2, 4, 8, 16, 64, 256, 1024, (uint16_t)(MM_FFT_MAX_N / 2)};
  for (uint16_t n : sizes) {
    std::vector<double> re(n), im(n), Xr, Xi;
    std::vector<float> d(2 * n), orig(2 * n);
    for (uint16_t i = 0; i < n; ++i) {
      re[i] = rng.gauss();
      im[i] = rng.gauss();
      d[2 * i] = (float)re[i];
      d[2 * i + 1] = (float)im[i];
    }
    orig = d;
    dftRef(re, im, Xr, Xi, n);
    cfft(d.data(), n, false);
    double maxRef = 0, maxErr = 0;
    for (uint16_t k = 0; k < n; ++k) {
      maxRef = std::max(maxRef, std::hypot(Xr[k], Xi[k]));
      maxErr = std::max(maxErr, std::hypot(d[2 * k] - Xr[k], d[2 * k + 1] - Xi[k]));
    }
    const double rel = maxErr / maxRef;
    CHECK_NEAR(rel, 0.0, 1e-4);
    // inverse (scaled by 1/n) restores the input
    cfft(d.data(), n, true);
    double invErr = 0, maxIn = 0;
    for (uint32_t i = 0; i < 2u * n; ++i) {
      invErr = std::max(invErr, (double)std::fabs(d[i] - orig[i]));
      maxIn = std::max(maxIn, (double)std::fabs(orig[i]));
    }
    CHECK_NEAR(invErr / maxIn, 0.0, 1e-5);
    if (n == MM_FFT_MAX_N / 2) mmtest::note("cfft n=%u: max error %.2e of max |X| (inverse %.2e)", (unsigned)n, rel, invErr / maxIn);
  }
}

MM_TEST(dsp_rfft_matches_reference_dft) {
  mmtest::Rng rng(0xBEEF01u);
  const uint16_t sizes[] = {16, 32, 128, 1024, 2048, (uint16_t)MM_FFT_MAX_N};   // up to the largest supported
  for (uint16_t n : sizes) {
    std::vector<double> re(n), im(n, 0.0), Xr, Xi;
    std::vector<float> d(n);
    for (uint16_t i = 0; i < n; ++i) {
      re[i] = rng.gauss() + 0.3;          // include a DC component
      d[i] = (float)re[i];
    }
    dftRef(re, im, Xr, Xi, n / 2 + 1);
    rfft(d.data(), n);
    double maxRef = 0, maxErr = 0;
    for (uint16_t k = 0; k <= n / 2; ++k) maxRef = std::max(maxRef, std::hypot(Xr[k], Xi[k]));
    maxErr = std::max(maxErr, std::fabs(d[0] - Xr[0]));
    maxErr = std::max(maxErr, std::fabs(d[1] - Xr[n / 2]));
    for (uint16_t k = 1; k < n / 2; ++k)
      maxErr = std::max(maxErr, std::hypot(d[2 * k] - Xr[k], d[2 * k + 1] - Xi[k]));
    const double rel = maxErr / maxRef;
    CHECK_NEAR(rel, 0.0, 1e-4);
    if (n == MM_FFT_MAX_N) mmtest::note("rfft n=%u: max error %.2e of max |X|", (unsigned)n, rel);
  }
}

MM_TEST(dsp_fft_rejects_unsupported_sizes) {
  // Unsupported sizes are a no-op (never write out of bounds).
  std::vector<float> d(64, 1.0f);
  rfft(d.data(), 24);                     // not a power of two
  rfft(d.data(), 8);                      // below 16
  cfft(d.data(), 12, false);
  rfft(d.data(), (uint16_t)(2 * MM_FFT_MAX_N));   // above the sine-table resolution
  cfft(d.data(), (uint16_t)MM_FFT_MAX_N, false);  // complex size above MM_FFT_MAX_N / 2
  bool same = true;
  for (float v : d) same &= (v == 1.0f);
  CHECK(same);
}

// --------------------------------------------------------------- windows ---
MM_TEST(dsp_window_enbw_and_gain) {
  struct E { uint8_t w; double enbw, cg; };
  const E expect[] = {
    {WIN_HANN, 1.5, 0.5}, {WIN_HAMMING, 1.3628, 0.54}, {WIN_BLACKMAN, 1.7268, 0.42},
    {WIN_FLATTOP, 3.7702, 0.21557895}, {WIN_RECT, 1.0, 1.0}};
  for (const E& e : expect) {
    const WindowInfo wi = windowInfo(e.w, 4096);
    CHECK_NEAR(wi.enbwBins, e.enbw, 2e-3);
    CHECK_NEAR(wi.coherentGain, e.cg, 1e-5);
    // closed-form sums equal the sampled window (power-of-two and odd sizes)
    const uint32_t ns[] = {4096, 1000, 7};
    for (uint32_t n : ns) {
      const WindowInfo w2 = windowInfo(e.w, n);
      double s1 = 0, s2 = 0;
      for (uint32_t i = 0; i < n; ++i) {
        const double v = windowValue(e.w, i, n);
        s1 += v;
        s2 += v * v;
      }
      CHECK_REL(w2.sum, s1, 1e-4);
      CHECK_REL(w2.sumSq, s2, 1e-4);
    }
  }
  // Hann shape: periodic (w[0] = 0, peak 1 at n/2), symmetric
  CHECK_NEAR(windowValue(WIN_HANN, 0, 1024), 0.0, 1e-7);
  CHECK_NEAR(windowValue(WIN_HANN, 512, 1024), 1.0, 1e-6);
  CHECK_NEAR(windowValue(WIN_HANN, 100, 1024), windowValue(WIN_HANN, 924, 1024), 1e-6);
  // unknown window id falls back to Hann
  CHECK_NEAR(windowValue(200, 256, 1024), windowValue(WIN_HANN, 256, 1024), 1e-7);
}

MM_TEST(dsp_load_windowed_int16) {
  // dst = ((src*scale + bias) - mean) * w, interleaved stride 3, channel 1
  const uint32_t n = 512;
  std::vector<int16_t> src(3 * n);
  mmtest::Rng rng(77);
  for (uint32_t i = 0; i < 3 * n; ++i) src[i] = (int16_t)(rng.gauss() * 300.0f + 250.0f);
  const float scale = 0.0039f, bias = -0.25f;
  float mean = 0;
  std::vector<float> dst(n);
  const WindowInfo wi = loadWindowedI16(src.data() + 1, 3, n, scale, bias, WIN_BLACKMAN, dst.data(), &mean);
  double m = 0;
  for (uint32_t i = 0; i < n; ++i) m += src[3 * i + 1] * (double)scale + bias;
  m /= n;
  CHECK_NEAR(mean, m, 1e-5);
  double maxErr = 0;
  for (uint32_t i = 0; i < n; ++i) {
    const double ref = (src[3 * i + 1] * (double)scale + bias - m) * windowValue(WIN_BLACKMAN, i, n);
    maxErr = std::max(maxErr, std::fabs(dst[i] - ref));
  }
  CHECK_NEAR(maxErr, 0.0, 1e-5);
  CHECK_NEAR(wi.enbwBins, 1.7268, 2e-3);
}

// ----------------------------------------------- amplitude conventions ---
MM_TEST(dsp_sine_rms_amplitude_hann_flattop) {
  // 1 g RMS at 100 Hz, as int16 at 3.9 mg/LSB (the ADXL345 scale)
  struct Case { float fs; uint32_t n; };
  const Case cases[] = {{3200.0f, 4096}, {800.0f, 2048}};
  for (const Case& c : cases) {
    sig::Buf x = sig::zeros(c.n);
    sig::addSine(x, c.fs, 100.0f, 1.0f, 0.3f);
    sig::addDc(x, 1.0f);                                  // gravity must not matter
    const std::vector<int16_t> q = sig::toI16(x, 0.0039f);
    const uint8_t wins[] = {WIN_HANN, WIN_FLATTOP};
    for (uint8_t w : wins) {
      float* a = workA();
      const WindowInfo wi = loadWindowedI16(q.data(), 1, c.n, 0.0039f, 0.0f, w, a, nullptr);
      rfft(a, (uint16_t)c.n);
      rmsAmplitudeInPlace(a, (uint16_t)c.n, wi.sum);
      const float df = c.fs / c.n;
      const uint32_t k = (uint32_t)(100.0f / df + 0.5f);
      CHECK_REL(a[k], 1.0, 0.01);
      CHECK_REL(toneRms(a, c.n / 2 + 1, df, 100.0f, 1.0f, wi.enbwBins, nullptr), 1.0, 0.01);
      CHECK_NEAR(a[0], 0.0, 0.01);                       // mean removed before windowing
      if (c.n == 4096) mmtest::note("%s: peak bin %.5f g, toneRms %.5f g", w == WIN_HANN ? "Hann" : "Flat-top",
                                    a[k], toneRms(a, c.n / 2 + 1, df, 100.0f, 1.0f, wi.enbwBins, nullptr));
    }
  }
  // Between bins: flat-top peak bin and Hann power-summed toneRms stay within 1 %.
  const float fs = 3200.0f, f = 100.39f;                  // 0.5 bin off at df = 0.78125
  const uint32_t n = 4096;
  sig::Buf x = sig::zeros(n);
  sig::addSine(x, fs, f, 1.0f);
  WindowInfo wi;
  uint32_t nb = ampSpectrumF(x, n, WIN_FLATTOP, &wi);
  float found = 0;
  CHECK_REL(toneRms(workA(), nb, fs / n, f, 2.0f, wi.enbwBins, &found), 1.0, 0.01);
  CHECK_REL(*std::max_element(workA(), workA() + nb), 1.0, 0.01);
  nb = ampSpectrumF(x, n, WIN_HANN, &wi);
  CHECK_REL(toneRms(workA(), nb, fs / n, f, 2.0f, wi.enbwBins, &found), 1.0, 0.01);
  CHECK_NEAR(found, f, 0.06f * fs / n);                  // log-parabolic interpolation
}

MM_TEST(dsp_velocity_and_displacement_conversion) {
  // 1 g RMS at 159.155 Hz (omega = 1000 rad/s) -> 9.80665 mm/s -> 9.80665 um
  const float fs = 3200.0f, f = 159.155f;
  const uint32_t n = 4096;
  sig::Buf x = sig::zeros(n);
  sig::addSine(x, fs, f, 1.0f);
  WindowInfo wi;
  const uint32_t nb = ampSpectrumF(x, n, WIN_HANN, &wi);
  float* a = workA();
  const float df = fs / n;
  accToVelInPlace(a, nb, df, 10.0f, 1000.0f);
  const float v = toneRms(a, nb, df, f, 1.5f, wi.enbwBins, nullptr);
  CHECK_REL(v, 9.80665, 0.01);
  CHECK(a[0] == 0.0f && a[5] == 0.0f);                   // below 10 Hz -> 0
  CHECK(a[nb - 1] == 0.0f);                              // above 1000 Hz -> 0
  velToDispInPlace(a, nb, df, 10.0f, 1000.0f);
  const float d = toneRms(a, nb, df, f, 1.5f, wi.enbwBins, nullptr);
  CHECK_REL(d, 9.80665, 0.01);
  mmtest::note("1 g RMS @ 159.155 Hz -> %.4f mm/s RMS -> %.4f um RMS", v, d);
}

MM_TEST(dsp_band_rms_white_noise) {
  // Parseval with the ENBW convention: band power over all bins == variance.
  mmtest::Rng rng(0x5EED5u);
  const uint32_t n = 4096, segs = 8;
  const float fs = 3200.0f;
  sig::Buf all = sig::zeros(n * segs);
  sig::addNoise(all, 0.1f, rng);
  const float timeRms = sig::rms(all);
  const uint8_t wins[] = {WIN_HANN, WIN_HAMMING, WIN_BLACKMAN, WIN_FLATTOP, WIN_RECT};
  for (uint8_t w : wins) {
    double p = 0, pSingle = 0;
    for (uint32_t s = 0; s < segs; ++s) {
      sig::Buf seg(all.begin() + s * n, all.begin() + (s + 1) * n);
      WindowInfo wi;
      const uint32_t nb = ampSpectrumF(seg, n, w, &wi);
      const float br = bandRms(workA(), nb, fs / n, 0.0f, fs / 2, wi.enbwBins);
      p += (double)br * br;
      if (s == 0) pSingle = (double)br * br;
    }
    const double est = std::sqrt(p / segs);
    CHECK_REL(est, timeRms, 0.03);
    CHECK_REL(std::sqrt(pSingle), timeRms, 0.06);
    mmtest::note("window %u: bandRms %.5f vs time RMS %.5f (%.2f %%)", (unsigned)w, est, timeRms,
                 100.0 * (est / timeRms - 1.0));
  }
  // band outside the spectrum / inverted band -> 0
  WindowInfo wi;
  sig::Buf seg(all.begin(), all.begin() + n);
  const uint32_t nb = ampSpectrumF(seg, n, WIN_HANN, &wi);
  CHECK(bandRms(workA(), nb, fs / n, 5000.0f, 6000.0f, wi.enbwBins) == 0.0f);
  CHECK(bandRms(workA(), nb, fs / n, 300.0f, 200.0f, wi.enbwBins) == 0.0f);
}

// ------------------------------------------------------------------ stats ---
MM_TEST(dsp_time_stats) {
  mmtest::Rng rng(0xA11CEu);
  const uint32_t n = 65536;
  std::vector<float> g(n);
  for (float& v : g) v = rng.gauss();
  TimeStats t = timeStatsF(g.data(), n);
  CHECK_NEAR(t.kurtosis, 3.0, 0.15);
  CHECK_NEAR(t.skewness, 0.0, 0.05);
  CHECK_NEAR(t.rms, 1.0, 0.02);
  mmtest::note("Gaussian n=%u: kurtosis %.4f skew %.4f crest %.2f", n, t.kurtosis, t.skewness, t.crest);

  // int16 path (quantised Gaussian, sigma 100 counts) with scale and bias
  std::vector<int16_t> q(n);
  for (uint32_t i = 0; i < n; ++i) q[i] = (int16_t)std::lround(g[i] * 100.0f + 500.0f);
  t = timeStatsI16(q.data(), n, 1, 0.0039f, -1.0f);
  CHECK_NEAR(t.kurtosis, 3.0, 0.15);
  CHECK_REL(t.rms, 100.0 * 0.0039, 0.02);
  CHECK_NEAR(t.mean, 500.0 * 0.0039 - 1.0, 0.005);

  // sine: kurtosis 1.5, crest sqrt(2), p2p 2*sqrt(2)*rms
  sig::Buf s = sig::zeros(8000);
  sig::addSine(s, 8000.0f, 50.0f, 2.0f);
  t = timeStatsF(s.data(), 8000);
  CHECK_NEAR(t.kurtosis, 1.5, 0.01);
  CHECK_NEAR(t.crest, 1.41421, 0.01);
  CHECK_NEAR(t.rms, 2.0, 0.001);
  CHECK_NEAR(t.p2p, 4.0 * 1.41421, 0.01);
  CHECK_NEAR(t.skewness, 0.0, 0.01);

  // interleaved int16 + negative scale
  std::vector<int16_t> il = {10, 0, 0, 20, 0, 0, 30, 0, 0, 40, 0, 0};
  t = timeStatsI16(il.data(), 4, 3, -1.0f, 0.0f);
  CHECK_NEAR(t.mean, -25.0, 1e-5);
  CHECK_NEAR(t.minV, -40.0, 1e-5);
  CHECK_NEAR(t.maxV, -10.0, 1e-5);
  CHECK_NEAR(t.peak, 15.0, 1e-5);

  // constant record: shape factors undefined, not a crash
  std::vector<int16_t> c(100, 7);
  t = timeStatsI16(c.data(), 100, 1, 1.0f, 0.0f);
  CHECK(t.rms == 0.0f);
  CHECK(std::isnan(t.kurtosis) && std::isnan(t.crest));
  t = timeStatsI16(nullptr, 0, 1, 1.0f, 0.0f);
  CHECK(std::isnan(t.mean));
}

MM_TEST(dsp_median_in_place) {
  mmtest::Rng rng(31337);
  for (uint32_t n = 1; n <= 300; n += (n < 20 ? 1 : 37)) {
    for (int pattern = 0; pattern < 4; ++pattern) {
      std::vector<float> v(n);
      for (uint32_t i = 0; i < n; ++i) {
        switch (pattern) {
          case 0: v[i] = rng.uniform(); break;
          case 1: v[i] = (float)i; break;                       // sorted
          case 2: v[i] = (float)(n - i); break;                 // reversed
          default: v[i] = (float)(rng.next() % 4); break;       // many duplicates
        }
      }
      std::vector<float> s = v;
      std::sort(s.begin(), s.end());
      const double ref = (n & 1) ? s[n / 2] : 0.5 * (s[n / 2 - 1] + s[n / 2]);
      CHECK_NEAR(medianInPlace(v.data(), n), ref, 1e-6);
    }
  }
  CHECK(std::isnan(medianInPlace(nullptr, 0)));
}

// ---------------------------------------------------------------- filters ---
MM_TEST(dsp_biquad_responses) {
  const float fs = 3200.0f;
  Biquad b;
  b.lowpass(fs, 200.0f);
  CHECK_NEAR(sineGainDb([&](float x) { return b.process(x); }, fs, 200.0f), -3.01, 0.1);
  b.lowpass(fs, 200.0f);
  CHECK_NEAR(sineGainDb([&](float x) { return b.process(x); }, fs, 20.0f), 0.0, 0.05);
  b.highpass(fs, 200.0f);
  CHECK_NEAR(sineGainDb([&](float x) { return b.process(x); }, fs, 200.0f), -3.01, 0.1);
  b.highpass(fs, 200.0f);
  CHECK_NEAR(sineGainDb([&](float x) { return b.process(x); }, fs, 1500.0f), 0.0, 0.05);
  b.bandpass(fs, 500.0f, 2.0f);
  CHECK_NEAR(sineGainDb([&](float x) { return b.process(x); }, fs, 500.0f), 0.0, 0.1);
  // degenerate corners: LP above Nyquist passes, HP at 0 Hz passes
  b.lowpass(fs, 5000.0f);
  CHECK_NEAR(b.process(0.7f), 0.7, 1e-7);
  b.highpass(fs, 0.0f);
  CHECK_NEAR(b.process(0.7f), 0.7, 1e-7);
}

MM_TEST(dsp_bandpass4_edges_minus_3db) {
  const float fs = 3200.0f, lo = 150.0f, hi = 380.0f;
  BandPass4 bp;
  auto gain = [&](float f) {
    bp.design(fs, lo, hi);
    return sineGainDb([&](float x) { return bp.process(x); }, fs, f);
  };
  const double gLo = gain(lo), gHi = gain(hi), gMid = gain(std::sqrt(lo * hi));
  CHECK_NEAR(gLo, -3.0, 0.3);
  CHECK_NEAR(gHi, -3.0, 0.3);
  CHECK_NEAR(gMid, 0.0, 0.3);
  CHECK(gain(lo / 2) < -22.0);                // 4th order: ~24 dB/octave
  CHECK(gain(hi * 2) < -22.0);
  mmtest::note("BandPass4 150..380 Hz @3200: %.2f dB @150, %.2f dB @239, %.2f dB @380, %.1f dB @75, %.1f dB @760",
               gLo, gMid, gHi, gain(lo / 2), gain(hi * 2));
  // ADXL rate: 800 Hz, band 142..360 Hz (clamped default)
  BandPass4 b2;
  b2.design(800.0f, 142.0f, 360.0f);
  CHECK_NEAR(sineGainDb([&](float x) { return b2.process(x); }, 800.0f, 142.0f), -3.0, 0.3);
  b2.design(800.0f, 142.0f, 360.0f);
  CHECK_NEAR(sineGainDb([&](float x) { return b2.process(x); }, 800.0f, 360.0f), -3.0, 0.3);

  LowPass4 lp;
  lp.design(fs, 300.0f);
  CHECK_NEAR(sineGainDb([&](float x) { return lp.process(x); }, fs, 300.0f), -3.01, 0.1);
  lp.design(fs, 300.0f);
  CHECK(sineGainDb([&](float x) { return lp.process(x); }, fs, 600.0f) < -23.0);
}

// --------------------------------------------------------------- envelope ---
MM_TEST(dsp_envelope_decimation) {
  CHECK(envelopeDecimation(32000.0f, 16384, 2048, 1000.0f) == 32);   // largest pow2 meeting minFsOut
  CHECK(envelopeDecimation(32000.0f, 16384, 2048, 6000.0f) == 8);    // buffer limit = 8 >= needed 5
  CHECK(envelopeDecimation(800.0f, 4096, 2048, 545.0f) == 2);        // buffer wins over bandwidth
  CHECK(envelopeDecimation(800.0f, 2048, 2048, 545.0f) == 1);
  CHECK(envelopeDecimation(3200.0f, 4096, 2048, 575.0f) == 4);
  CHECK(envelopeDecimation(3200.0f, 4096, 2048, 0.0f) == 2);         // no requirement: least that fits
  CHECK(envelopeDecimation(48000.0f, 1000, 2048, 7000.0f) == 4);     // dMax 6 -> pow2 4
  // 12288-sample audio record (one mic alone): 12 leaves 1024 = a power of two
  // (16 would leave 768, of which the envelope FFT could use only 512)
  CHECK(envelopeDecimation(32000.0f, 12288, 2048, 1525.0f) == 12);
  CHECK(envelopeDecimation(16000.0f, 12288, 2048, 1525.0f) == 6);
  for (uint32_t n = 1024; n <= 16384; n *= 2) {
    const uint16_t d = envelopeDecimation(16000.0f, n, MM_ENV_MAX_N, 1200.0f);
    CHECK(n / d <= MM_ENV_MAX_N);
  }
}

MM_TEST(dsp_envelope_impacts_87hz_line) {
  // 5 kHz resonance rung by impacts at 87 Hz, fs 32 kHz, in broadband noise.
  const float fs = 32000.0f;
  const uint32_t n = 16384;
  mmtest::Rng rng(87);
  sig::Buf x = sig::zeros(n);
  sig::ImpactTrain it = sig::impactTrain(87.0f, 5000.0f, 0.5f);
  it.zeta = 0.03f;
  sig::addImpacts(x, fs, it, rng);
  sig::addNoise(x, 0.05f, rng);
  const float lsb = 1.0f / 16384.0f;
  const std::vector<int16_t> q = sig::toI16(x, lsb);

  const uint16_t decim = envelopeDecimation(fs, n, MM_ENV_MAX_N, 1000.0f);
  float fsOut = 0, kurt = 0, brms = 0;
  float* env = workB();
  const uint32_t m = envelopeI16(q.data(), n, 1, lsb, fs, 3500.0f, 6500.0f, decim,
                                 env, MM_ENV_MAX_N, &fsOut, &kurt, &brms);
  CHECK(m == n / decim);
  CHECK_NEAR(fsOut, fs / decim, 1e-3);
  float* a = workA();
  for (uint32_t i = 0; i < m; ++i) a[i] = env[i] * windowValue(WIN_HANN, i, m);
  rfft(a, (uint16_t)m);
  rmsAmplitudeInPlace(a, (uint16_t)m, windowInfo(WIN_HANN, m).sum);
  const uint32_t nb = m / 2 + 1;
  const float df = fsOut / m;
  float scratch[256];
  const float snr1 = toneSnrDb(a, nb, df, 87.0f, 2.0f, 20.0f, 1.5f, scratch, 256);
  const float snr2 = toneSnrDb(a, nb, df, 174.0f, 3.0f, 20.0f, 1.5f, scratch, 256);
  const float snrOff = toneSnrDb(a, nb, df, 130.5f, 2.0f, 20.0f, 1.5f, scratch, 256);
  CHECK(snr1 > 20.0f);
  CHECK(snr2 > 12.0f);
  // Off-line probe at 1.5 x 87 Hz: no half-harmonic artefact.  The envelope of
  // impacts + noise is cyclostationary (the noise is gated by the ring-downs),
  // so its floor is heavier-tailed than Rayleigh and a single probe bin can
  // read ~10 dB; what matters is the large margin to the real line.
  CHECK(snrOff < 12.0f);
  CHECK(snr1 - snrOff > 25.0f);
  CHECK(kurt > 4.0f);                                     // impulsive band signal
  Peak pk[4];
  const uint8_t np = findPeaks(a, nb, df, 5.0f, 0.4f * fsOut, 10.0f, 1.5f, pk, 4, scratch, 256);
  CHECK(np >= 1);
  if (np) CHECK_NEAR(pk[0].freqHz, 87.0, 1.0);
  mmtest::note("decim %u -> %u samples @ %.0f Hz: SNR 87 Hz %.1f dB, 174 Hz %.1f dB, off-line %.1f dB, band kurtosis %.1f",
               decim, m, fsOut, snr1, snr2, snrOff, kurt);

  // Control: the same noise without impacts shows no 87 Hz line.
  sig::Buf y = sig::zeros(n);
  mmtest::Rng rng2(88);
  sig::addNoise(y, 0.05f, rng2);
  const std::vector<int16_t> q2 = sig::toI16(y, lsb);
  const uint32_t m2 = envelopeI16(q2.data(), n, 1, lsb, fs, 3500.0f, 6500.0f, decim,
                                  env, MM_ENV_MAX_N, &fsOut, &kurt, &brms);
  for (uint32_t i = 0; i < m2; ++i) a[i] = env[i] * windowValue(WIN_HANN, i, m2);
  rfft(a, (uint16_t)m2);
  rmsAmplitudeInPlace(a, (uint16_t)m2, windowInfo(WIN_HANN, m2).sum);
  CHECK(toneSnrDb(a, m2 / 2 + 1, df, 87.0f, 2.0f, 20.0f, 1.5f, scratch, 256) < 8.0f);
  CHECK_NEAR(kurt, 3.0, 0.3);                             // Gaussian band noise
}

MM_TEST(dsp_envelope_am_scale) {
  // AM carrier A(1 + m cos(2 pi fm t)) cos(2 pi fc t): the rectified-mean
  // envelope has a line of (2/pi)*A*m/sqrt(2) RMS at fm.
  const float fs = 32000.0f, fc = 5000.0f, fm = 87.0f, A = 0.8f, mdep = 0.5f;
  const uint32_t n = 16384;
  sig::Buf x = sig::zeros(n);
  sig::addSine(x, fs, fc, A / 1.41421356f);
  sig::amModulate(x, fs, fm, mdep);
  const float lsb = 1.0f / 16384.0f;
  const std::vector<int16_t> q = sig::toI16(x, lsb);
  float fsOut = 0, kurt = 0, brms = 0;
  const uint16_t decim = 16;
  const uint32_t m = envelopeI16(q.data(), n, 1, lsb, fs, 3000.0f, 7000.0f, decim,
                                 workB(), MM_ENV_MAX_N, &fsOut, &kurt, &brms);
  float* a = workA();
  for (uint32_t i = 0; i < m; ++i) a[i] = workB()[i] * windowValue(WIN_HANN, i, m);
  rfft(a, (uint16_t)m);
  rmsAmplitudeInPlace(a, (uint16_t)m, windowInfo(WIN_HANN, m).sum);
  const float line = toneRms(a, m / 2 + 1, fsOut / m, fm, 2.0f, 1.5f, nullptr);
  const double expect = 2.0 / kPiD * A * mdep / std::sqrt(2.0);
  CHECK_REL(line, expect, 0.05);
  CHECK(kurt < 3.0f);                                     // not impulsive
  CHECK_REL(brms, A / std::sqrt(2.0) * std::sqrt(1.0 + mdep * mdep / 2.0), 0.03);
  mmtest::note("AM envelope line %.4f (expected %.4f), band RMS %.4f, kurtosis %.2f", line, expect, brms, kurt);
}

// --------------------------------------------------------- spectrum tools ---
MM_TEST(dsp_find_peaks_and_tone_snr) {
  const float fs = 3200.0f;
  const uint32_t n = 4096;
  const float df = fs / n;
  mmtest::Rng rng(4242);
  sig::Buf x = sig::zeros(n);
  sig::addSine(x, fs, 50.0f, 0.20f);
  sig::addSine(x, fs, 123.4f, 0.50f);
  sig::addSine(x, fs, 600.0f, 0.05f);
  sig::addNoise(x, 0.01f, rng);
  WindowInfo wi;
  const uint32_t nb = ampSpectrumF(x, n, WIN_HANN, &wi);
  float scratch[512];
  Peak pk[8];
  const uint8_t np = findPeaks(workA(), nb, df, 5.0f, 1400.0f, 12.0f, wi.enbwBins, pk, 8, scratch, 512);
  CHECK(np == 3);
  if (np >= 3) {
    CHECK_NEAR(pk[0].freqHz, 123.4, 0.06 * df);
    CHECK_NEAR(pk[1].freqHz, 50.0, 0.06 * df);
    CHECK_NEAR(pk[2].freqHz, 600.0, 0.06 * df);
    CHECK_REL(pk[0].amp, 0.50, 0.02);
    CHECK_REL(pk[1].amp, 0.20, 0.02);
    CHECK_REL(pk[2].amp, 0.05, 0.03);
    CHECK(pk[2].prominenceDb > 20.0f);
    mmtest::note("peaks: %.3f Hz %.4f (%.1f dB), %.3f Hz %.4f (%.1f dB), %.3f Hz %.4f (%.1f dB)",
                 pk[0].freqHz, pk[0].amp, pk[0].prominenceDb, pk[1].freqHz, pk[1].amp, pk[1].prominenceDb,
                 pk[2].freqHz, pk[2].amp, pk[2].prominenceDb);
  }
  // maxPeaks limits the list to the strongest ones
  CHECK(findPeaks(workA(), nb, df, 5.0f, 1400.0f, 12.0f, wi.enbwBins, pk, 1, scratch, 512) == 1);
  CHECK_NEAR(pk[0].freqHz, 123.4, 0.06 * df);
  // tone SNR: strong line vs noise floor, and a line-free frequency
  CHECK(toneSnrDb(workA(), nb, df, 600.0f, 2.0f, 20.0f, wi.enbwBins, scratch, 512) > 25.0f);
  CHECK(toneSnrDb(workA(), nb, df, 333.0f, 1.0f, 20.0f, wi.enbwBins, scratch, 512) < 8.0f);
  // median floor of a pure noise region ~ Rayleigh median of the bin amplitude
  const float fl = medianFloor(workA(), nb, 900, 1500, scratch, 512);
  CHECK(fl > 0.0f && fl < 0.01f * 0.2f);

  // noise only: (almost) no peaks above 15 dB
  sig::Buf y = sig::zeros(n);
  sig::addNoise(y, 0.01f, rng);
  const uint32_t nb2 = ampSpectrumF(y, n, WIN_HANN, &wi);
  const uint8_t np2 = findPeaks(workA(), nb2, df, 5.0f, 1500.0f, 15.0f, wi.enbwBins, pk, 8, scratch, 512);
  CHECK(np2 <= 1);

  // flat-top: one peak per line despite the wide main lobe
  const uint32_t nb3 = ampSpectrumF(x, n, WIN_FLATTOP, &wi);
  const uint8_t np3 = findPeaks(workA(), nb3, df, 5.0f, 1400.0f, 12.0f, wi.enbwBins, pk, 8, scratch, 512);
  CHECK(np3 == 3);
}

MM_TEST(dsp_tone_rms_edges) {
  std::vector<float> a(100, 0.0f);
  a[40] = 1.0f;
  float f = 0;
  CHECK_NEAR(toneRms(a.data(), 100, 1.0f, 40.3f, 0.2f, 1.0f, &f), 1.0, 1e-6);   // tolerance >= 1 bin
  CHECK_NEAR(f, 40.0, 1e-6);
  CHECK(std::isnan(toneRms(a.data(), 100, 1.0f, 500.0f, 1.0f, 1.5f, &f)));      // beyond the spectrum
  CHECK(std::isnan(f));
  CHECK(std::isnan(toneRms(a.data(), 100, 1.0f, NAN, 1.0f, 1.5f, nullptr)));
  CHECK(std::isnan(toneRms(a.data(), 100, 0.0f, 40.0f, 1.0f, 1.5f, nullptr)));
}

MM_TEST(dsp_centi_db_round_trip) {
  CHECK(ampToCdb(1.0f) == 0);
  CHECK(ampToCdb(10.0f) == 2000);
  CHECK(ampToCdb(0.1f) == -2000);
  CHECK(ampToCdb(2.0f) == 602);
  CHECK(ampToCdb(0.0f) == INT16_MIN);
  CHECK(ampToCdb(-1.0f) == INT16_MIN);
  CHECK(ampToCdb(NAN) == INT16_MIN);
  CHECK(ampToCdb(INFINITY) == 32767);
  CHECK(ampToCdb(1e20f) == 32767);
  CHECK(ampToCdb(1e-20f) == -32767);
  CHECK(cdbToAmp(INT16_MIN) == 0.0f);
  CHECK_REL(cdbToAmp(2000), 10.0, 1e-6);
  CHECK_REL(cdbToAmp(-602), 0.5, 1e-4);                 // -6.02 dB
  // amplitude -> cdb -> amplitude: error bounded by the 0.005 dB quantisation
  double worst = 0;
  for (double e = -12.0; e <= 12.0; e += 0.0137) {
    const float a = (float)std::pow(10.0, e);
    const double r = cdbToAmp(ampToCdb(a)) / a - 1.0;
    worst = std::max(worst, std::fabs(r));
  }
  CHECK(worst <= 6.0e-4);
  // cdb -> amplitude -> cdb is exact for every code
  int bad = 0;
  for (int c = -32767; c <= 32767; ++c)
    if (ampToCdb(cdbToAmp((int16_t)c)) != c) ++bad;
  CHECK(bad == 0);
  // agreement with the exact definition round(2000*log10(amp))
  mmtest::Rng rng(99);
  int off1 = 0, offMore = 0;
  for (int i = 0; i < 200000; ++i) {
    const double a = std::pow(10.0, -8.0 + 16.0 * rng.uniform());
    const long exact = std::lround(2000.0 * std::log10((double)(float)a));
    const long got = ampToCdb((float)a);
    if (got != exact) { if (std::labs(got - exact) == 1) ++off1; else ++offMore; }
  }
  CHECK(offMore == 0);
  CHECK(off1 < 200);                       // only exact .5 ties may differ
  mmtest::note("round trip worst %.2e relative; %d codes mismatched; %d/200000 ties off by 1", worst, bad, off1);
}

MM_TEST(dsp_a_weighting) {
  // IEC 61672 values at the exact base-10 octave centres
  const double fc[] = {31.623, 63.096, 125.893, 251.189, 501.187, 1000.0, 1995.262, 3981.072, 7943.282, 15848.932};
  const double ref[] = {-39.44, -26.19, -16.10, -8.63, -3.23, 0.00, 1.20, 0.97, -1.11, -6.60};
  for (int i = 0; i < 10; ++i) CHECK_NEAR(aWeightDb((float)fc[i]), ref[i], 0.1);
  CHECK_NEAR(aWeightDb(1000.0f), 0.0, 0.01);
  CHECK(aWeightDb(0.0f) <= -199.0f);
  CHECK(aWeightDb(-5.0f) <= -199.0f);
}
