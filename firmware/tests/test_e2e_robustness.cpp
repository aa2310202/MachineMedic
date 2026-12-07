// =============================================================================
//  MachineMedic - test_e2e_robustness.cpp
//  Monte-Carlo robustness campaign for the complete diagnosis chain:
//
//    synthetic 3-axis ADXL345 capture (int16, 3.9 mg/LSB, +/-4095 counts)
//    + synthetic external-mic capture (32 kHz, 8192 samples, 12-bit SAADC x16)
//      -> VibrationAnalyzer + AcousticAnalyzer + Diagnoser
//    with configs built by makeAnalysisConfig() from a Settings struct holding
//    the registry defaults (auto speed, hint 1480 RPM +/-20 %, class I, ...),
//    exactly like App::runAnalysis() (mic speed shared at confidence >= 0.5).
//
//  Every scenario is run R times (default 20, env MM_E2E_N) at the default
//  800 Hz ODR x 2048 and at 3200 Hz x 4096.  Each realisation draws a new
//  machine: shaft speed 1400..1550 RPM (an induction motor with an electrical
//  fault: 1400..1490), fault amplitudes +/-30 % around a nominal value,
//  healthy background amplitudes, noise levels (ADXL345 noise density x
//  0.8..1.5), speed wander, resonance frequencies and all phases.
//
//  Pass criteria (docs/diagnostics.md, "Validation"):
//    * detection: the expected fault is the top finding, or the second one
//      when the top finding is a listed sibling that the same evidence
//      supports equally (e.g. bent shaft vs angular misalignment without
//      phase) -> >= 90 % for every scenario marked detectable;
//    * healthy machines (motor with a 6205 bearing, pump, fan, gearbox, and a
//      motor against its own learned baseline): no finding and no level
//      >= WARNING, level WATCH in <= 5 % of the runs.
//  Scenarios marked "limit" (per sample rate, LIM_*) document what the
//  sensors cannot do reliably - bearing defects from the accelerometer alone,
//  and the gear mesh at 800 Hz, where the 568 Hz GMF lies above the
//  accelerometer bandwidth and only the microphone hears it; they are
//  reported but not asserted.
//
//  Signal models (all amplitudes RMS; the numbers are physical judgement,
//  not measurements - see the Validation section for the limitations):
//    vibration: orders in velocity (mm/s) on Z (primary radial), Y (radial)
//      and X (axial); 2xLF magnetic line; ADXL345 white noise 430 ug/rtHz (Z)
//      and 290 ug/rtHz (X/Y) over fs/2; broadband machine floor; speed wander
//      <= 0.1 %; components above Nyquist are dropped (ideal ADXL345
//      anti-aliasing); bearing defects as impact trains (rolling slip jitter)
//      ringing structural modes - a weak low mode inside the 800 Hz ODR band
//      (4-40 mg, log-uniform: whether a machine has one is unknown) and a
//      stronger one at 0.6-1.3 kHz that only the 3200 Hz ODR sees.
//    sound: octave-band shaped machine noise (peak 500 Hz-1 kHz, -3..-7 dB
//      per octave above), 100/200 Hz hum, cooling-fan tone, SAADC noise and
//      12-bit quantisation; fault sounds as described per scenario.
//
//  Generator: independent of the firmware DSP (own double-precision FFT for
//  the shaped noise; sig:: helpers for impacts), deterministic per seed.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include "SignalGen.h"
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include "src/analysis/AcousticAnalyzer.h"
#include "src/analysis/AnalysisConfig.h"
#include "src/analysis/Baseline.h"
#include "src/analysis/BumpTest.h"
#include "src/analysis/Diagnosis.h"
#include "src/analysis/SpectrumStore.h"
#include "src/analysis/VibrationAnalyzer.h"
#include "src/core/Settings.h"

using namespace mm;

namespace {

const double kPi = 3.14159265358979323846;
const double kG = 9806.65;            // mm/s^2 per g
const float kLsb = 0.0039f;           // ADXL345 full resolution
const int16_t kClip = 4095;           // 13 bit at +/-16 g (adxl.range default)
const float kFsMic = 32000.0f;
const uint32_t kNMic = 8192;          // external mic share of the audio arena
const double kMicDb = 118.5;          // cal.xmic.db default (gain x4)
const uint8_t kTeeth = 23;
const uint8_t kFanBlades = 6;
const uint8_t kPumpVanes = 7;
const float kSpeedShare = 0.5f;       // App::runAnalysis SPEED_CONF_SHARE

// ------------------------------------------------------------- randomness --
struct Rnd {
  mmtest::Rng g;
  explicit Rnd(uint32_t seed) : g(seed) {}
  double u(double a, double b) { return a + (b - a) * (double)g.uniform(); }
  double n() { return (double)g.gauss(); }
  double ph() { return u(0.0, 2.0 * kPi); }
  double pm(double nominal, double frac) { return nominal * u(1.0 - frac, 1.0 + frac); }
};

// ---------------------------------------------- double FFT (generator only) --
void fftD(std::vector<double>& re, std::vector<double>& im, bool inverse) {
  const size_t n = re.size();
  for (size_t i = 1, j = 0; i < n; ++i) {
    size_t bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { std::swap(re[i], re[j]); std::swap(im[i], im[j]); }
  }
  for (size_t len = 2; len <= n; len <<= 1) {
    const double ang = 2.0 * kPi / (double)len * (inverse ? 1.0 : -1.0);
    const double wr = std::cos(ang), wi = std::sin(ang);
    for (size_t i = 0; i < n; i += len) {
      double cr = 1.0, ci = 0.0;
      for (size_t k = 0; k < len / 2; ++k) {
        double& ar = re[i + k];
        double& ai = im[i + k];
        double& br = re[i + k + len / 2];
        double& bi = im[i + k + len / 2];
        const double vr = br * cr - bi * ci, vi = br * ci + bi * cr;
        br = ar - vr; bi = ai - vi;
        ar += vr; ai += vi;
        const double t = cr * wr - ci * wi;
        ci = cr * wi + ci * wr;
        cr = t;
      }
    }
  }
}

// Gaussian noise with amplitude-density shape gain(f), scaled to rmsTarget
// (circular, so no filter transient).  n must be a power of two.
template <class Gain>
std::vector<double> shapedNoise(uint32_t n, double fs, double rmsTarget, Rnd& r, Gain gain) {
  std::vector<double> re(n, 0.0), im(n, 0.0);
  for (uint32_t k = 1; k < n / 2; ++k) {
    const double gk = gain((double)k * fs / (double)n);
    if (!(gk > 0.0)) continue;
    re[k] = gk * r.n();
    im[k] = gk * r.n();
    re[n - k] = re[k];
    im[n - k] = -im[k];
  }
  fftD(re, im, true);
  double s2 = 0.0;
  for (uint32_t i = 0; i < n; ++i) s2 += re[i] * re[i];
  const double rms = std::sqrt(s2 / (double)n);
  const double k = (rms > 0.0) ? rmsTarget / rms : 0.0;
  for (uint32_t i = 0; i < n; ++i) re[i] *= k;
  return re;
}

// RMS of x in [fLo, fHi] (Parseval on a rectangular-window FFT).
double bandRmsD(const std::vector<double>& x, double fs, double fLo, double fHi) {
  const size_t n = x.size();
  std::vector<double> re(x), im(n, 0.0);
  fftD(re, im, false);
  double p = 0.0;
  for (size_t k = 1; k < n / 2; ++k) {
    const double f = (double)k * fs / (double)n;
    if (f >= fLo && f <= fHi) p += 2.0 * (re[k] * re[k] + im[k] * im[k]);
  }
  return std::sqrt(p) / (double)n;
}

// ---------------------------------------------------------- 3-axis machine --
// Axis 0 = X (axial, m.axial default), 1 = Y (radial), 2 = Z (radial, normal
// to the mounting face = primary).  Accelerations in g.
struct Vib {
  float fs;
  uint32_t n;
  double f1;
  std::vector<double> th;              // shaft angle (rad), includes the speed wander
  std::vector<double> a[3];

  Vib(float fs_, uint32_t n_, double f1_, Rnd& r) : fs(fs_), n(n_), f1(f1_), th(n_) {
    for (int k = 0; k < 3; ++k) a[k].assign(n, 0.0);
    // speed wander up to 0.1 % with a 1..4 s period (load / supply variation)
    const double dep = r.u(0.0, 0.001), fw = 1.0 / r.u(1.0, 4.0), pw = r.ph();
    for (uint32_t i = 0; i < n; ++i) {
      const double t = (double)i / fs;
      th[i] = 2.0 * kPi * f1 * t - f1 * dep / fw * (std::cos(2.0 * kPi * fw * t + pw) - std::cos(pw));
    }
  }
  // synchronous component k x 1X with velocity velRms (mm/s).  Components
  // above Nyquist are dropped: the ADXL345's decimation filter (bandwidth
  // ODR/2) is assumed to remove them (real parts alias somewhat - listed as a
  // limitation in docs/diagnostics.md), e.g. a 570 Hz gear mesh at 800 Hz ODR.
  void order(int ax, double k, double velRms, double ph) {
    if (!(velRms > 0.0) || k * f1 >= 0.5 * fs) return;
    const double amp = std::sqrt(2.0) * velRms * 2.0 * kPi * k * f1 / kG;
    for (uint32_t i = 0; i < n; ++i) a[ax][i] += amp * std::sin(k * th[i] + ph);
  }
  // fixed-frequency component (2xLF, ...) with velocity velRms (mm/s)
  void tone(int ax, double f, double velRms, double ph) {
    if (!(velRms > 0.0) || f >= 0.5 * fs) return;
    const double amp = std::sqrt(2.0) * velRms * 2.0 * kPi * f / kG;
    const double w = 2.0 * kPi * f / fs;
    for (uint32_t i = 0; i < n; ++i) a[ax][i] += amp * std::sin(w * (double)i + ph);
  }
  void white(int ax, double sigmaG, Rnd& r) {
    for (uint32_t i = 0; i < n; ++i) a[ax][i] += sigmaG * r.n();
  }
  // band-limited flat acceleration noise (machine floor)
  void band(int ax, double rmsG, double fLo, double fHi, Rnd& r) {
    if (!(rmsG > 0.0)) return;
    const std::vector<double> x =
        shapedNoise(n, fs, rmsG, r, [&](double f) { return (f >= fLo && f <= fHi) ? 1.0 : 0.0; });
    for (uint32_t i = 0; i < n; ++i) a[ax][i] += x[i];
  }
  void impacts(int ax, const sig::ImpactTrain& p, Rnd& r) {
    if (!(p.peak > 0.0f) || p.resonanceHz >= 0.48f * fs) return;
    sig::Buf b = sig::zeros(n);
    mmtest::Rng g(r.g.next());
    sig::addImpacts(b, fs, p, g);
    for (uint32_t i = 0; i < n; ++i) a[ax][i] += b[i];
  }
  std::vector<int16_t> capture() const {
    std::vector<int16_t> q(3 * (size_t)n);
    for (uint32_t i = 0; i < n; ++i)
      for (int k = 0; k < 3; ++k) {
        double c = std::floor(a[k][i] / kLsb + 0.5);
        if (c > kClip) c = kClip;
        if (c < -kClip) c = -kClip;
        q[3 * (size_t)i + (size_t)k] = (int16_t)c;
      }
    return q;
  }
};

// ------------------------------------------------------------------- sound --
// Pressure in Pa at the external mic.
struct Snd {
  double fs = kFsMic;
  uint32_t n = kNMic;
  std::vector<double> p;
  Snd() : p(kNMic, 0.0) {}

  static double pa(double dbSpl) { return 20e-6 * std::pow(10.0, dbSpl / 20.0); }

  // Broadband noise with the given octave-band levels (dB SPL, bands 63 Hz
  // .. 16 kHz); the per-Hz density is interpolated in log frequency.
  void octaves(const double L[9], Rnd& r) {
    double dens[9], ptot = 0.0;
    for (int b = 0; b < 9; ++b) {
      const double fc = 1000.0 * std::pow(2.0, (double)b - 4.0);
      dens[b] = L[b] - 10.0 * std::log10(0.7071 * fc);
      if (fc * 0.7071 < 0.5 * fs) ptot += std::pow(10.0, L[b] / 10.0);
    }
    const double rms = 20e-6 * std::sqrt(ptot);
    const std::vector<double> x = shapedNoise(n, fs, rms, r, [&](double f) {
      if (f < 20.0) return 0.0;
      double xb = std::log2(f / 1000.0) + 4.0;
      if (xb < 0.0) xb = 0.0;
      if (xb > 8.0) xb = 8.0;
      const int b0 = (xb >= 8.0) ? 7 : (int)xb;
      const double t = xb - (double)b0;
      const double d = dens[b0] + (dens[b0 + 1] - dens[b0]) * t;
      double g = std::pow(10.0, d / 20.0);
      if (f > 14000.0) g *= std::exp(-(f - 14000.0) / 600.0);   // capsule / front-end roll-off
      return g;
    });
    for (uint32_t i = 0; i < n; ++i) p[i] += x[i];
  }
  void tone(double f, double dbSpl, double ph, double fmDepth = 0.0, double fmHz = 0.0) {
    const double a = std::sqrt(2.0) * pa(dbSpl);
    double phase = ph;
    for (uint32_t i = 0; i < n; ++i) {
      const double t = (double)i / fs;
      const double fi = f * (1.0 + fmDepth * std::sin(2.0 * kPi * fmHz * t));
      phase += 2.0 * kPi * fi / fs;
      p[i] += a * std::sin(phase);
    }
  }
  // impact train scaled so that its RMS in [fLo, fHi] is snr x the RMS of
  // what is already in that band (the healthy background)
  void impactsRel(sig::ImpactTrain it, double snr, double fLo, double fHi, Rnd& r) {
    sig::Buf b = sig::zeros(n);
    it.peak = 1.0f;
    mmtest::Rng g(r.g.next());
    sig::addImpacts(b, (float)fs, it, g);
    std::vector<double> x(b.begin(), b.end());
    const double bi = bandRmsD(x, fs, fLo, fHi), bb = bandRmsD(p, fs, fLo, fHi);
    const double k = (bi > 0.0) ? snr * bb / bi : 0.0;
    for (uint32_t i = 0; i < n; ++i) p[i] += k * x[i];
  }
  // add a buffer scaled so that its RMS in [fLo, fHi] is snr x the background
  void addRel(const std::vector<double>& x, double snr, double fLo, double fHi) {
    const double bi = bandRmsD(x, fs, fLo, fHi), bb = bandRmsD(p, fs, fLo, fHi);
    const double k = (bi > 0.0) ? snr * bb / bi : 0.0;
    for (uint32_t i = 0; i < n; ++i) p[i] += k * x[i];
  }
  // SAADC: pascal -> counts (cal offset), white ADC noise, 12-bit steps x16
  std::vector<int16_t> counts(double adcLsbRms, Rnd& r) const {
    const double paPerCount = 20e-6 * std::pow(10.0, kMicDb / 20.0) / 23170.475;
    std::vector<int16_t> q(n);
    for (uint32_t i = 0; i < n; ++i) {
      double c = p[i] / paPerCount + 16.0 * adcLsbRms * r.n();
      c = 16.0 * std::floor(c / 16.0 + 0.5);
      if (c > 32752.0) c = 32752.0;
      if (c < -32768.0) c = -32768.0;
      q[i] = (int16_t)c;
    }
    return q;
  }
};

// --------------------------------------------------------------- scenarios --
enum Scn : uint8_t {
  H_MOTOR, H_PUMP, H_FAN, H_GEARBOX, H_BASELINE,
  F_UNBALANCE, F_MIS_PARALLEL, F_MIS_ANGULAR, F_BENT, F_LOOSE,
  F_BRG_OUTER, F_BRG_INNER, F_BRG_WEAR, F_CAVITATION, F_ELECTRICAL, F_GEAR, F_BLADE,
  F_RUB, F_SUBSYNC, F_RESONANCE, F_ANOMALY,
  L_BRG_OUTER_ACC, L_BRG_INNER_ACC, L_BRG_OUTER_ACC_HB,
  SCN_COUNT
};

struct ScnDef {
  const char* name;
  uint8_t expect;        // FAULT_NONE for healthy
  uint8_t sib[2];        // acceptable top finding when `expect` is second (0 = none)
  const char* evidence;  // required substring of the expected finding's evidence (or null)
  uint8_t limit;         // documents a sensor limit (reported, not asserted): LIM_* bits
};
const uint8_t LIM_800 = 1, LIM_3200 = 2, LIM_ALL = 3;

const ScnDef kScn[SCN_COUNT] = {
  { "healthy motor 6205", FAULT_NONE, {0, 0}, nullptr, 0 },
  { "healthy pump", FAULT_NONE, {0, 0}, nullptr, 0 },
  { "healthy fan", FAULT_NONE, {0, 0}, nullptr, 0 },
  { "healthy gearbox", FAULT_NONE, {0, 0}, nullptr, 0 },
  { "healthy + baseline", FAULT_NONE, {0, 0}, nullptr, 0 },
  { "unbalance", FAULT_UNBALANCE, {0, 0}, nullptr, 0 },
  { "misalign parallel", FAULT_MISALIGNMENT, {0, 0}, "parallel", 0 },
  { "misalign angular", FAULT_MISALIGNMENT, {FAULT_BENT_SHAFT, 0}, nullptr, 0 },
  { "bent shaft", FAULT_BENT_SHAFT, {FAULT_MISALIGNMENT, 0}, nullptr, 0 },
  { "looseness", FAULT_LOOSENESS, {0, 0}, nullptr, 0 },
  { "bearing outer 6205", FAULT_BEARING_OUTER, {0, 0}, nullptr, 0 },
  { "bearing inner 6205", FAULT_BEARING_INNER, {0, 0}, nullptr, 0 },
  { "bearing, no geometry", FAULT_BEARING_WEAR, {0, 0}, nullptr, 0 },
  { "cavitation (pump)", FAULT_CAVITATION, {0, 0}, nullptr, 0 },
  { "electrical 2xLF", FAULT_ELECTRICAL, {0, 0}, nullptr, 0 },
  { "gear mesh 23T", FAULT_GEAR_MESH, {0, 0}, nullptr, LIM_800 },   // GMF 570 Hz > 400 Hz bandwidth: mic only
  { "blade pass (fan)", FAULT_BLADE_PASS, {0, 0}, nullptr, 0 },
  { "rub", FAULT_RUB, {FAULT_LOOSENESS, 0}, nullptr, 0 },
  { "sub-synchronous", FAULT_SUBSYNC, {0, 0}, nullptr, 0 },
  { "resonance (bump)", FAULT_RESONANCE, {FAULT_UNBALANCE, 0}, nullptr, 0 },
  { "anomaly vs baseline", FAULT_ANOMALY, {0, 0}, nullptr, 0 },
  { "brg outer, accel only", FAULT_BEARING_OUTER, {0, 0}, nullptr, LIM_ALL },
  { "brg inner, accel only", FAULT_BEARING_INNER, {0, 0}, nullptr, LIM_ALL },
  { "brg outer, accel, enva 500-1400", FAULT_BEARING_OUTER, {0, 0}, nullptr, LIM_ALL },
};

struct Prof {
  uint8_t type = MT_MOTOR;
  bool bearing = false;
  uint16_t teeth = 0;
  uint8_t blades = 0;
  float envLo = 150.0f, envHi = 380.0f;        // enva.lo / enva.hi (registry defaults)
};

Prof profileFor(uint8_t s) {
  Prof p;
  switch (s) {
    case H_MOTOR: case H_BASELINE: case F_BRG_OUTER: case F_BRG_INNER: case F_ANOMALY:
    case L_BRG_OUTER_ACC: case L_BRG_INNER_ACC:
      p.bearing = true; break;
    case L_BRG_OUTER_ACC_HB:                    // envelope band raised for a 3200 Hz ODR
      p.bearing = true; p.envLo = 500.0f; p.envHi = 1400.0f; break;
    case H_PUMP: case F_CAVITATION: p.type = MT_PUMP; p.blades = kPumpVanes; break;
    case H_FAN: case F_BLADE: p.type = MT_FAN; p.blades = kFanBlades; break;
    case H_GEARBOX: case F_GEAR: p.type = MT_GEARBOX; p.teeth = kTeeth; break;
    default: break;
  }
  return p;
}

// Settings with the registry defaults (core/Settings.cpp) for everything the
// analysis reads, plus the scenario's machine profile.
Settings settingsFor(const Prof& pr, float fs, uint16_t n) {
  Settings s;
  std::memset(&s, 0, sizeof s);
  s.adxlEn = 1; s.adxlRange = 3; s.adxlOdr = (uint16_t)fs; s.adxlN = n;
  s.xmicEn = 1; s.xmicGain = 2; s.xmicRate = 32000; s.xmicN = (uint16_t)kNMic; s.xmicDetect = 1;
  s.pdmGain = 20;
  s.fftWindow = WIN_HANN; s.fftAvg = 1; s.fftAvgMode = AVG_LINEAR;
  s.velLoHz = 10.0f; s.velHiHz = 1000.0f; s.hfLoHz = 200.0f;
  s.envALoHz = pr.envLo; s.envAHiHz = pr.envHi; s.envMLoHz = 2000.0f; s.envMHiHz = 8000.0f;
  s.audioFftN = 4096; s.diagAuto = 1; s.diagMinConf = 40;
  s.activeProfile = 0;
  MachineProfile& p = s.profiles[0];
  p.type = pr.type; p.isoClass = ISO_CLASS_I; p.speedMode = SPEEDMODE_AUTO; p.point = MP_MOTOR_DE;
  p.rpm = 1480.0f; p.rpmTolPct = 20.0f; p.lineHz = 50; p.motorPoles = 0;
  p.gearTeeth = pr.teeth; p.blades = pr.blades; p.axialOpt = 0;
  p.bearing.libIndex = pr.bearing ? 2 : 0;          // 2 = library[0] = 6205-2RS SKF
  p.bearing.balls = 9; p.bearing.ballDiaMm = 7.94f; p.bearing.pitchDiaMm = 39.04f; p.bearing.contactDeg = 0.0f;
  p.alarmMode = ALARMMODE_ISO; p.velWarn = 2.8f; p.velAlarm = 7.1f; p.accWarn = 1.0f; p.accAlarm = 3.0f;
  p.kurtWarn = 4.0f; p.crestWarn = 6.0f; p.dbWarn = 85.0f; p.tempWarn = 55.0f; p.anomalyWarn = 3.0f;
  for (int i = 0; i < 3; ++i) { s.cal.adxlGain[i] = 1.0f; s.cal.imuGain[i] = 1.0f; }
  s.cal.xmicDb = (float)kMicDb; s.cal.pdmDb = 130.0f; s.cal.pdmCalGain = 20;
  return s;
}

// 6205 orders (CWRU), used by the generator only
const double kBpfo = 3.5848, kBpfi = 5.4152;

// One machine = healthy background parameters drawn once per realisation, so
// that the anomaly scenario can re-measure "the same machine".
struct Machine {
  double rpm;
  double v1, r2, r3, r456[3], y1, y2, x1, x2;     // orders (mm/s / ratios)
  double ph[3][16];                               // phases per axis and component
  double lf, noiseK, floorG;
  double hum, humPh, fanTone, fanOrd, Lpeak, slope, Lj[9];
  double adc;
  uint8_t prof;                                   // scenario that defines the type
  double blade, bladeMic, gmf, gmfMic;            // healthy type-specific components
  void draw(Rnd& r, uint8_t scn, bool electrical) {
    rpm = electrical ? r.u(1400.0, 1490.0) : r.u(1400.0, 1550.0);
    v1 = r.u(0.25, 0.6);
    r2 = r.u(0.05, 0.25); r3 = r.u(0.02, 0.10);
    for (int i = 0; i < 3; ++i) r456[i] = r.u(0.0, 0.05);
    y1 = r.u(0.6, 1.0); y2 = r.u(0.05, 0.25);
    x1 = r.u(0.15, 0.45); x2 = r.u(0.1, 0.4);
    for (int a = 0; a < 3; ++a) for (int k = 0; k < 16; ++k) ph[a][k] = r.ph();
    lf = r.u(0.01, 0.05);
    noiseK = r.u(0.8, 1.5);
    floorG = r.u(0.001, 0.004);
    hum = r.u(55.0, 68.0); humPh = r.ph();
    fanOrd = (double)(7 + 2 * (int)r.u(0.0, 2.999)); fanTone = r.u(55.0, 65.0);
    Lpeak = r.u(68.0, 78.0); slope = r.u(-7.0, -3.0);
    for (int b = 0; b < 9; ++b) Lj[b] = r.u(-2.0, 2.0);
    adc = r.u(0.5, 1.2);
    prof = scn;
    blade = r.u(0.05, 0.2); bladeMic = r.u(60.0, 70.0);
    gmf = r.u(0.1, 0.3); gmfMic = r.u(60.0, 70.0);
  }
};

struct Case {
  float fs;
  uint16_t n;
  double f1;
  std::vector<int16_t> xyz;
  std::vector<int16_t> mic;
  bool useMic = true;
  bool hasBump = false;
  BumpResult bump;
};

// healthy vibration of machine m (scale = amplitude factor for the anomaly scenario)
void healthyVib(Vib& v, const Machine& m, Rnd& r, double scale = 1.0, double floorScale = 1.0) {
  const double z1 = m.v1 * scale;
  v.order(2, 1.0, z1, m.ph[2][0]);
  v.order(2, 2.0, z1 * m.r2, m.ph[2][1]);
  v.order(2, 3.0, z1 * m.r3, m.ph[2][2]);
  for (int i = 0; i < 3; ++i) v.order(2, 4.0 + i, z1 * m.r456[i], m.ph[2][3 + i]);
  v.order(1, 1.0, z1 * m.y1, m.ph[1][0]);
  v.order(1, 2.0, z1 * m.y1 * m.y2, m.ph[1][1]);
  v.order(1, 3.0, z1 * m.y1 * m.r3, m.ph[1][2]);
  v.order(0, 1.0, z1 * m.x1, m.ph[0][0]);
  v.order(0, 2.0, z1 * m.x1 * m.x2, m.ph[0][1]);
  v.tone(2, 100.0, m.lf, m.ph[2][6]);
  v.tone(1, 100.0, 0.8 * m.lf, m.ph[1][6]);
  v.tone(0, 100.0, 0.4 * m.lf, m.ph[0][6]);
  const double hz = std::sqrt(0.5 * v.fs);
  v.white(2, 430e-6 * hz * m.noiseK, r);
  v.white(1, 290e-6 * hz * m.noiseK, r);
  v.white(0, 290e-6 * hz * m.noiseK, r);
  for (int a = 0; a < 3; ++a) v.band(a, m.floorG * floorScale, 20.0, 0.45 * v.fs, r);
  // type-specific normal components
  const Prof pr = profileFor(m.prof);
  if (pr.blades) {
    v.order(2, (double)pr.blades, m.blade * scale, m.ph[2][7]);
    v.order(1, (double)pr.blades, 0.7 * m.blade * scale, m.ph[1][7]);
  }
  if (pr.teeth) {
    v.order(2, (double)pr.teeth, m.gmf * scale, m.ph[2][8]);
    v.order(1, (double)pr.teeth, 0.6 * m.gmf * scale, m.ph[1][8]);
  }
}

void healthySnd(Snd& s, const Machine& m, double f1, Rnd& r, double db = 0.0, double slopeDelta = 0.0) {
  double L[9];
  for (int b = 0; b < 9; ++b) {
    const double rel = (b < 4) ? -3.0 * (4 - b) : (m.slope + slopeDelta) * (b - 4);
    L[b] = m.Lpeak + db + rel + m.Lj[b];
  }
  s.octaves(L, r);
  s.tone(100.0, m.hum + db, m.humPh);
  s.tone(200.0, m.hum + db - 7.0, m.humPh + 1.0);
  s.tone(m.fanOrd * f1, m.fanTone + db, m.ph[0][9]);
  const Prof pr = profileFor(m.prof);
  if (pr.blades) s.tone((double)pr.blades * f1, m.bladeMic + db, m.ph[0][10]);
  if (pr.teeth) s.tone((double)pr.teeth * f1, m.gmfMic + db, m.ph[0][11]);
}

void bumpFor(Case& c, double fn, Rnd& r) {
  BumpAnalyzer ba;
  ba.reset();
  const uint16_t nh = BUMP_N;
  for (int h = 0; h < 3; ++h) {
    sig::Buf z = sig::zeros(nh);
    const float t0 = (float)r.u(0.02, 0.08);
    sig::addDecayingSine(z, c.fs, (float)fn, (float)r.u(0.02, 0.05), (float)r.u(0.3, 0.8), t0);
    sig::addDecayingSine(z, c.fs, (float)(fn * r.u(2.5, 4.0)), 0.04f, (float)r.u(0.1, 0.3), t0);
    mmtest::Rng g(r.g.next());
    sig::addNoise(z, 0.009f, g);
    const std::vector<int16_t> q = sig::toI16(z, kLsb, kClip);
    ba.addHit(q.data(), nh, 1, 0, c.fs, kLsb);
  }
  c.hasBump = ba.finalize(c.bump, 0);
}

// Builds the capture(s) of one realisation.  anomalyStage: 0 = normal case,
// 1 = a baseline-learning capture of the same machine, 2 = the changed machine.
Case build(uint8_t scn, float fs, uint16_t n, Machine& m, Rnd& r, int anomalyStage = 0) {
  Case c;
  c.fs = fs;
  c.n = n;
  double rpm = m.rpm;
  if (anomalyStage == 1) rpm *= r.u(0.997, 1.003);
  c.f1 = rpm / 60.0;
  Vib v(fs, n, c.f1, r);
  Snd s;
  const double f1 = c.f1;
  // anomaly: a change that no specific rule describes - the broadband
  // vibration floor x2.5-4 and a louder, brighter sound, while the
  // synchronous lines stay about where they were
  double ampScale = 1.0, floorScale = 1.0, micDb = 0.0, slopeD = 0.0;
  if (anomalyStage == 1) { ampScale = r.u(0.95, 1.05); floorScale = r.u(0.95, 1.05); micDb = r.u(-0.5, 0.5); }
  if (anomalyStage == 2) {
    ampScale = r.u(0.9, 1.3); floorScale = r.u(2.5, 4.0); micDb = r.u(4.0, 7.0); slopeD = r.u(1.5, 3.0);
  }
  healthyVib(v, m, r, ampScale, floorScale);
  healthySnd(s, m, f1, r, micDb, slopeD);

  switch (scn) {
    case F_UNBALANCE: {
      const double z = r.pm(3.0, 0.3);
      v.order(2, 1.0, z, r.ph());
      v.order(1, 1.0, z * r.u(0.6, 1.0), r.ph());
      v.order(0, 1.0, z * r.u(0.1, 0.35), r.ph());
      break;
    }
    case F_MIS_PARALLEL: {
      const double z = r.pm(1.5, 0.3);
      v.order(2, 1.0, z, r.ph());
      v.order(2, 2.0, z * r.u(0.8, 1.5), r.ph());
      v.order(2, 3.0, z * r.u(0.2, 0.45), r.ph());
      const double y = z * r.u(0.7, 1.0);
      v.order(1, 1.0, y, r.ph());
      v.order(1, 2.0, y * r.u(0.8, 1.5), r.ph());
      const double x = z * r.u(0.15, 0.35);
      v.order(0, 1.0, x, r.ph());
      v.order(0, 2.0, x * r.u(0.3, 0.8), r.ph());
      break;
    }
    case F_MIS_ANGULAR: {
      const double z = r.pm(1.5, 0.3);
      v.order(2, 1.0, z, r.ph());
      v.order(2, 2.0, z * r.u(0.3, 0.6), r.ph());
      v.order(1, 1.0, z * r.u(0.7, 1.0), r.ph());
      v.order(1, 2.0, z * r.u(0.2, 0.5), r.ph());
      const double x = z * r.u(0.7, 1.1);
      v.order(0, 1.0, x, r.ph());
      v.order(0, 2.0, x * r.u(0.5, 1.0), r.ph());
      v.order(0, 3.0, x * r.u(0.1, 0.3), r.ph());
      break;
    }
    case F_BENT: {
      const double z = r.pm(2.0, 0.3);
      v.order(2, 1.0, z, r.ph());
      v.order(2, 2.0, z * r.u(0.05, 0.2), r.ph());
      v.order(1, 1.0, z * r.u(0.7, 1.0), r.ph());
      const double x = z * r.u(0.8, 1.2);
      v.order(0, 1.0, x, r.ph());
      v.order(0, 2.0, x * r.u(0.05, 0.25), r.ph());
      break;
    }
    case F_LOOSE: {
      const double z = r.pm(1.5, 0.3);
      v.order(2, 1.0, z, r.ph());
      const double h[9] = { r.u(0.4, 0.8), r.u(0.3, 0.6), r.u(0.2, 0.45), r.u(0.2, 0.45), r.u(0.2, 0.4),
                            r.u(0.15, 0.35), r.u(0.15, 0.35), r.u(0.1, 0.3), r.u(0.1, 0.3) };
      for (int k = 0; k < 9; ++k) {
        v.order(2, 2.0 + k, z * h[k], r.ph());
        v.order(1, 2.0 + k, 0.8 * z * h[k] * r.u(0.7, 1.3), r.ph());
      }
      const double half[4] = { r.u(0.1, 0.3), r.u(0.15, 0.35), r.u(0.1, 0.3), r.u(0.1, 0.25) };
      for (int k = 0; k < 4; ++k) {
        v.order(2, 0.5 + k, z * half[k], r.ph());
        v.order(1, 0.5 + k, 0.8 * z * half[k], r.ph());
      }
      v.order(1, 1.0, 0.8 * z, r.ph());
      v.order(0, 1.0, z * r.u(0.15, 0.4), r.ph());
      for (int a = 0; a < 3; ++a) v.band(a, m.floorG * r.u(2.0, 4.0), 20.0, 0.45 * fs, r);
      // once-per-revolution impacts (rattle): a low structural mode
      sig::ImpactTrain it = sig::impactTrain((float)f1, (float)r.u(120.0, 300.0), (float)r.pm(0.05, 0.3));
      it.zeta = (float)r.u(0.03, 0.08);
      it.jitterPct = (float)r.u(0.5, 2.0);
      v.impacts(2, it, r);
      sig::ImpactTrain im = sig::impactTrain((float)f1, (float)r.u(1000.0, 3000.0), 1.0f);
      im.zeta = (float)r.u(0.03, 0.08);
      im.jitterPct = (float)r.u(0.5, 2.0);
      s.impactsRel(im, r.u(0.5, 1.5), 500.0, 5000.0, r);
      break;
    }
    case F_BRG_OUTER: case F_BRG_INNER: case F_BRG_WEAR:
    case L_BRG_OUTER_ACC: case L_BRG_INNER_ACC: case L_BRG_OUTER_ACC_HB: {
      const bool inner = (scn == F_BRG_INNER || scn == L_BRG_INNER_ACC);
      const double rate = (inner ? kBpfi : kBpfo) * f1;
      const double depth = inner ? r.u(0.5, 1.0) : 0.0;
      const double jit = r.u(0.5, 1.5);
      // weak low structural mode inside the 800 Hz ODR band: whether a
      // machine has one and how strongly the impacts excite it is unknown,
      // so its peak response is drawn log-uniformly over a decade (4-40 mg)
      const double loPk = 0.004 * std::pow(10.0, r.u(0.0, 1.0));
      sig::ImpactTrain lo = sig::impactTrain((float)rate, (float)r.u(200.0, 340.0), (float)loPk);
      lo.zeta = (float)r.u(0.03, 0.08); lo.jitterPct = (float)jit;
      lo.amHz = inner ? (float)f1 : 0.0f; lo.amDepth = (float)depth;
      v.impacts(2, lo, r);
      v.impacts(1, [&] { sig::ImpactTrain t = lo; t.peak *= 0.6f; return t; }(), r);
      // stronger mid-frequency mode: only the 3200 Hz ODR sees it
      sig::ImpactTrain mid = sig::impactTrain((float)rate, (float)r.u(600.0, 1300.0), (float)r.pm(0.12, 0.3));
      mid.zeta = (float)r.u(0.02, 0.06); mid.jitterPct = (float)jit;
      mid.amHz = lo.amHz; mid.amDepth = lo.amDepth;
      v.impacts(2, mid, r);
      // the same impacts ring the housing at a few kHz: audible near the housing
      sig::ImpactTrain hi = sig::impactTrain((float)rate, (float)r.u(2500.0, 6500.0), 1.0f);
      hi.zeta = (float)r.u(0.02, 0.06); hi.jitterPct = (float)jit;
      hi.amHz = lo.amHz; hi.amDepth = lo.amDepth;
      s.impactsRel(hi, r.u(0.7, 2.0), 2000.0, 8000.0, r);
      if (scn == L_BRG_OUTER_ACC || scn == L_BRG_INNER_ACC || scn == L_BRG_OUTER_ACC_HB) c.useMic = false;
      break;
    }
    case F_CAVITATION: {
      // bubble collapse: dense random bursts of broadband HF noise (crackle)
      std::vector<double> x = shapedNoise(kNMic, kFsMic, 1.0, r,
                                          [](double f) { return (f >= 1500.0 && f <= 14000.0) ? 1.0 : 0.0; });
      const double rate = r.u(300.0, 3000.0);      // collapses per second
      std::vector<double> envl(kNMic, 0.15);
      for (double t = r.u(0.0, 1.0 / rate); t < (double)kNMic / kFsMic; t += -std::log(1e-9 + r.u(0.0, 1.0)) / rate) {
        const double a = r.u(0.5, 1.5);
        const int i0 = (int)(t * kFsMic);
        for (int i = i0; i < (int)kNMic && i < i0 + 64; ++i) envl[(size_t)i] += a * std::exp(-(double)(i - i0) / 12.0);
      }
      for (uint32_t i = 0; i < kNMic; ++i) x[i] *= envl[i];
      s.addRel(x, r.u(2.5, 6.0), 2000.0, 14000.0);
      // the pump structure: broadband HF floor up
      for (int a = 0; a < 3; ++a) v.band(a, r.u(0.006, 0.02), 150.0, 0.45 * fs, r);
      break;
    }
    case F_ELECTRICAL: {
      const double z = r.pm(1.4, 0.3);
      v.tone(2, 100.0, z, r.ph());
      v.tone(1, 100.0, z * r.u(0.5, 1.0), r.ph());
      v.tone(0, 100.0, z * r.u(0.2, 0.5), r.ph());
      s.tone(100.0, m.hum + r.u(10.0, 18.0), r.ph());
      s.tone(200.0, m.hum + r.u(4.0, 10.0), r.ph());
      break;
    }
    case F_GEAR: {
      const double g = r.pm(1.2, 0.3);
      const double gmf = (double)kTeeth;
      v.order(2, gmf, g, r.ph());
      v.order(1, gmf, 0.6 * g, r.ph());
      for (int sb = -2; sb <= 2; ++sb)
        if (sb) v.order(2, gmf + sb, g * r.u(0.2, 0.5) / (sb < -1 || sb > 1 ? 1.6 : 1.0), r.ph());
      const double lv = m.gmfMic + r.u(12.0, 20.0);
      s.tone(gmf * f1, lv, r.ph());
      s.tone(2.0 * gmf * f1, lv - r.u(4.0, 9.0), r.ph());
      for (int sb = -2; sb <= 2; ++sb)
        if (sb) s.tone((gmf + sb) * f1, lv - r.u(6.0, 12.0) - (sb < -1 || sb > 1 ? 4.0 : 0.0), r.ph());
      break;
    }
    case F_BLADE: {
      const double b = r.pm(2.0, 0.3);
      v.order(2, (double)kFanBlades, b, r.ph());
      v.order(1, (double)kFanBlades, b * r.u(0.5, 0.9), r.ph());
      s.tone((double)kFanBlades * f1, m.bladeMic + r.u(10.0, 16.0), r.ph());
      break;
    }
    case F_RUB: {
      const double z = r.pm(1.5, 0.3);
      // partial rub: truncated waveform -> half orders and harmonics, phase-locked
      v.order(2, 1.0, z, 0.0);
      v.order(2, 0.5, z * r.u(0.25, 0.5), 0.0);
      v.order(2, 1.5, z * r.u(0.1, 0.25), 0.0);
      v.order(2, 2.5, z * r.u(0.05, 0.15), 0.0);
      v.order(2, 2.0, z * r.u(0.2, 0.4), 0.0);
      v.order(2, 3.0, z * r.u(0.1, 0.25), 0.0);
      v.order(1, 1.0, z * r.u(0.6, 0.9), r.ph());
      v.order(1, 0.5, z * r.u(0.15, 0.35), r.ph());
      v.order(0, 1.0, z * r.u(0.15, 0.4), r.ph());
      // squeal: narrowband tone that is no shaft harmonic, slight wobble
      double fsq = r.u(1500.0, 6000.0);
      const double ord = fsq / f1, fr = ord - std::floor(ord);
      if (fr < 0.25 || fr > 0.75) fsq += 0.5 * f1;      // keep it off the integer orders
      s.tone(fsq, m.Lpeak + m.slope * std::log2(fsq / 1000.0) - 10.0 + r.u(20.0, 32.0), r.ph(), 0.003, 3.0);
      break;
    }
    case F_SUBSYNC: {
      const double z = r.pm(1.0, 0.3);
      const double o = r.u(0.38, 0.47);
      v.order(2, 1.0, z, r.ph());
      v.order(2, o, z * r.u(0.6, 1.4), r.ph());
      v.order(1, 1.0, z * r.u(0.6, 1.0), r.ph());
      v.order(1, o, z * r.u(0.4, 1.0), r.ph());
      break;
    }
    case F_RESONANCE: {
      const double z = r.pm(3.0, 0.3);
      v.order(2, 1.0, z, r.ph());
      v.order(1, 1.0, z * r.u(0.3, 0.7), r.ph());
      v.order(0, 1.0, z * r.u(0.1, 0.3), r.ph());
      bumpFor(c, f1 * r.u(0.94, 1.06), r);
      break;
    }
    default:
      break;
  }
  c.xyz = v.capture();
  c.mic = s.counts(m.adc, r);
  return c;
}

struct Outcome {
  DiagnosisResult d;
  VibrationResult v;
  AcousticResult x;
};

void runCase(const Case& c, uint8_t scn, const BaselineModel* base, uint32_t id, Outcome& o) {
  const Settings s = settingsFor(profileFor(scn), c.fs, c.n);
  const AnalysisConfig cfgA = makeAnalysisConfig(s, SENSOR_ADXL);
  VibrationAnalyzer va;
  va.analyze(SENSOR_ADXL, c.xyz.data(), c.n, 0x07, c.fs, kLsb, kClip, cfgA, id, 0, o.v);
  const float speed = (o.v.valid && o.v.speed.hz == o.v.speed.hz && o.v.speed.confidence >= kSpeedShare)
                          ? o.v.speed.hz : NAN;
  std::memset(&o.x, 0, sizeof o.x);
  if (c.useMic) {
    const AnalysisConfig cfgX = makeAnalysisConfig(s, SENSOR_XMIC);
    AcousticAnalyzer aa;
    aa.analyze(SENSOR_XMIC, c.mic.data(), (uint32_t)c.mic.size(), kFsMic, cfgX, speed, id, 0, true, o.x);
  }
  DiagnosisInputs in;
  std::memset(&in, 0, sizeof in);
  in.adxl = o.v.valid ? &o.v : nullptr;
  in.xmic = (c.useMic && o.x.valid) ? &o.x : nullptr;
  in.baseline = base;
  in.bump = c.hasBump ? &c.bump : nullptr;
  in.profile = &s.profiles[0];
  Diagnoser().diagnose(in, cfgA, id, 0, o.d);
}

// ------------------------------------------------------------- statistics --
struct Stat {
  int runs = 0, hit = 0, hitSib = 0, watch = 0, warn = 0, sevOk = 0;
  int wrongTop[FAULT_COUNT] = {0};
  float confSum = 0.0f;
  float worstConf[FAULT_COUNT] = {0};   // healthy: highest confidence seen per fault
  uint8_t worstSev[FAULT_COUNT] = {0};
};

const FaultFinding* findF(const DiagnosisResult& d, uint8_t f) {
  for (uint8_t i = 0; i < d.count; ++i)
    if (d.findings[i].fault == f) return &d.findings[i];
  return nullptr;
}

bool isSib(const ScnDef& sd, uint8_t f) { return f && (sd.sib[0] == f || sd.sib[1] == f); }

int envInt(const char* name, int def) {
  const char* v = std::getenv(name);
  return (v && *v) ? std::atoi(v) : def;
}

void dumpRun(const char* tag, const Outcome& o, double f1) {
  const VibrationResult& v = o.v;
  const AxisFeatures& R = v.axis[v.primaryAxis];
  mmtest::note("    %s: true %.2f Hz, est %.2f Hz conf %.2f, overall %.2f, 1X %.2f 2X %.2f, kurt %.1f; "
               "env BPFO %.1f BPFI %.1f | mic cav %.2f sq %.2f hum %.1f envBPFO %.1f BPFI %.1f",
               tag, f1, v.speed.hz, v.speed.confidence, v.overallVel, R.orders[ORD_1X], R.orders[ORD_2X],
               R.kurtosis, v.env.defectSnrDb[BD_BPFO], v.env.defectSnrDb[BD_BPFI], o.x.cavitationIndex,
               o.x.squealIndex, o.x.humDb, o.x.env.defectSnrDb[BD_BPFO], o.x.env.defectSnrDb[BD_BPFI]);
  char e1[160] = "", e2[160] = "";
  int l1 = 0, l2 = 0;
  for (uint8_t i = 0; i < v.env.peakCount && i < 4; ++i)
    l1 += std::snprintf(e1 + l1, sizeof e1 - (size_t)l1, " %.1fHz/%.0fdB", v.env.peaks[i].freqHz,
                        v.env.peaks[i].prominenceDb);
  for (uint8_t i = 0; i < o.x.env.peakCount && i < 4; ++i)
    l2 += std::snprintf(e2 + l2, sizeof e2 - (size_t)l2, " %.1fHz/%.0fdB", o.x.env.peaks[i].freqHz,
                        o.x.env.peaks[i].prominenceDb);
  mmtest::note("      env peaks accel:%s (df %.2f) | mic:%s (df %.2f) | mic envK %.1f accel envK %.1f sub %.3f",
               e1, v.env.df, e2, o.x.env.df, o.x.env.bandKurtosis, v.env.bandKurtosis, R.subSyncVel);
  char t1[260] = "", t2[260] = "";
  int m1 = 0, m2 = 0;
  for (uint8_t i = 0; i < o.x.peakCount && i < MM_MAX_PEAKS; ++i)
    m1 += std::snprintf(t1 + m1, sizeof t1 - (size_t)m1, " %.0fHz/%.0fdB/%.0f", o.x.peaks[i].freqHz,
                        o.x.peaks[i].prominenceDb, o.x.peaks[i].amp);
  for (uint8_t i = 0; i < R.peakCount && i < MM_MAX_PEAKS; ++i)
    m2 += std::snprintf(t2 + m2, sizeof t2 - (size_t)m2, " %.1fHz/%.0fdB/%.2f", R.peaks[i].freqHz,
                        R.peaks[i].prominenceDb, R.peaks[i].amp);
  mmtest::note("      mic lines (Hz/prom/dBSPL):%s", t1);
  mmtest::note("      R lines (Hz/prom/mm/s):%s", t2);
  if (std::getenv("MM_E2E_SPEC")) {           // first envelope bins (dB) of both sensors
    const uint8_t slots[2] = { SLOT_XMIC_ENV, SLOT_ADXL_ENV };
    for (int s = 0; s < 2; ++s) {
      const SpectrumView sv = g_spectra.view(slots[s]);
      char b[400] = "";
      int l = 0;
      for (uint16_t k = 0; sv.valid && k < sv.nbins && k < 40 && l < 360; ++k)
        l += std::snprintf(b + l, sizeof b - (size_t)l, " %.0f", sv.cdb[k] / 100.0);
      mmtest::note("      %s env dB:%s", s ? "accel" : "mic", b);
    }
  }
  for (uint8_t i = 0; i < o.d.count; ++i)
    mmtest::note("      #%u %-10s %3u%% %-7s %s", (unsigned)i, faultShort(o.d.findings[i].fault),
                 (unsigned)o.d.findings[i].confidence, severityName(o.d.findings[i].severity),
                 o.d.findings[i].evidence);
  mmtest::note("      level %s health %u", severityName(o.d.level), (unsigned)o.d.health);
}

// Runs every scenario at one sample rate; returns the statistics table.
void campaign(float fs, uint16_t n, int runs, Stat st[SCN_COUNT]) {
  const char* dump = std::getenv("MM_E2E_DUMP");     // substring of a scenario name -> per-run details
  for (uint8_t sc = 0; sc < SCN_COUNT; ++sc) {
    const ScnDef& sd = kScn[sc];
    Stat& S = st[sc];
    const bool verbose = dump && *dump && std::strstr(sd.name, dump);
    for (int k = 0; k < runs; ++k) {
      const uint32_t seed = 0x9E3779B9u * (uint32_t)(k + 1) ^ (uint32_t)(sc * 7919 + (fs > 1000.0f ? 104729 : 0));
      Rnd r(seed);
      Machine m;
      m.draw(r, sc, sc == F_ELECTRICAL);
      BaselineModel base;
      bool hasBase = false;
      if (sc == H_BASELINE || sc == F_ANOMALY) {
        BaselineLearner bl;
        bl.begin(0, 10);
        for (int j = 0; j < 10; ++j) {
          const Case cb = build(sc, fs, n, m, r, 1);
          Outcome ob;
          runCase(cb, H_MOTOR, nullptr, 100 + (uint32_t)j, ob);
          float f[BASELINE_FEATURES];
          const uint32_t mask = baselineFeatures(&ob.v, &ob.x, nullptr, f);
          bl.add(f, mask);
        }
        hasBase = bl.finalize(base, 0);
      }
      const Case c = build(sc, fs, n, m, r, sc == F_ANOMALY ? 2 : (sc == H_BASELINE ? 1 : 0));
      Outcome o;
      runCase(c, sc, hasBase ? &base : nullptr, (uint32_t)k + 1, o);
      const DiagnosisResult& d = o.d;
      ++S.runs;
      if (d.level >= SEV_WARNING) ++S.warn;
      else if (d.level == SEV_WATCH) ++S.watch;
      bool ok = false;
      if (sd.expect == FAULT_NONE) {
        for (uint8_t i = 0; i < d.count; ++i) {
          const FaultFinding& f = d.findings[i];
          if (f.confidence > S.worstConf[f.fault] * 100.0f) S.worstConf[f.fault] = f.confidence / 100.0f;
          if (f.severity > S.worstSev[f.fault]) S.worstSev[f.fault] = f.severity;
        }
        ok = d.level < SEV_WATCH;
      } else {
        const FaultFinding* f = findF(d, sd.expect);
        const bool top = d.count && d.findings[0].fault == sd.expect;
        const bool sib = !top && d.count >= 2 && d.findings[1].fault == sd.expect && isSib(sd, d.findings[0].fault);
        ok = (top || sib) && (!sd.evidence || (f && std::strstr(f->evidence, sd.evidence)));
        if (ok) {
          ++S.hit;
          if (sib) ++S.hitSib;
          S.confSum += f->confidence / 100.0f;
          if (f->severity >= SEV_WATCH) ++S.sevOk;
        } else {
          ++S.wrongTop[d.count ? d.findings[0].fault : FAULT_NONE];
        }
      }
      if (verbose || (!ok && dump && *dump == '*')) {
        char tag[64];
        std::snprintf(tag, sizeof tag, "%s #%d %s", sd.name, k, ok ? "ok" : "MISS");
        dumpRun(tag, o, c.f1);
      }
    }
  }
}

void report(float fs, uint16_t n, const Stat st[SCN_COUNT]) {
  mmtest::note("  --- %.0f Hz x %u ---------------------------------------------------------------", fs, (unsigned)n);
  for (uint8_t sc = 0; sc < SCN_COUNT; ++sc) {
    const ScnDef& sd = kScn[sc];
    const Stat& S = st[sc];
    if (sd.expect == FAULT_NONE) {
      // the three faults with the highest confidence seen on this healthy machine
      char worst[96] = "";
      int len = 0;
      float wc[FAULT_COUNT];
      std::memcpy(wc, S.worstConf, sizeof wc);
      for (int pass = 0; pass < 3 && len < 80; ++pass) {
        int bi = -1;
        for (int f = 1; f < FAULT_COUNT; ++f)
          if (wc[f] > 0.0f && (bi < 0 || wc[f] > wc[bi])) bi = f;
        if (bi < 0) break;
        len += std::snprintf(worst + len, sizeof worst - (size_t)len, " %s %.0f%%/%s", faultShort((uint8_t)bi),
                             100.0f * wc[bi], severityName(S.worstSev[bi]));
        wc[bi] = 0.0f;
      }
      mmtest::note("  %-22s runs %3d  WATCH %5.1f%%  >=WARNING %5.1f%%  worst:%s", sd.name, S.runs,
                   100.0 * S.watch / S.runs, 100.0 * S.warn / S.runs, worst);
    } else {
      int wi = 0;
      for (uint8_t f = 0; f < FAULT_COUNT; ++f) if (S.wrongTop[f] > S.wrongTop[wi]) wi = f;
      mmtest::note("  %-22s runs %3d  detected %5.1f%% (sibling 1st %d)  conf %3.0f%%  sev>=WATCH %5.1f%%%s%s%s",
                   sd.name, S.runs, 100.0 * S.hit / S.runs, S.hitSib,
                   S.hit ? 100.0 * S.confSum / S.hit : 0.0, S.hit ? 100.0 * S.sevOk / S.hit : 0.0,
                   S.wrongTop[wi] ? "  miss->" : "", S.wrongTop[wi] ? faultShort((uint8_t)wi) : "",
                   (sd.limit & (fs > 1000.0f ? LIM_3200 : LIM_800)) ? "  [limit]" : "");
    }
  }
}

void check(float fs, const Stat st[SCN_COUNT]) {
  for (uint8_t sc = 0; sc < SCN_COUNT; ++sc) {
    const ScnDef& sd = kScn[sc];
    const Stat& S = st[sc];
    char msg[96];
    if (sd.expect == FAULT_NONE) {
      std::snprintf(msg, sizeof msg, "%s: WATCH %d/%d, WARNING+ %d", sd.name, S.watch, S.runs, S.warn);
      CHECK_MSG(S.warn == 0, msg);
      CHECK_MSG(S.watch * 20 <= S.runs, msg);                 // <= 5 %
    } else if (!(sd.limit & (fs > 1000.0f ? LIM_3200 : LIM_800))) {
      std::snprintf(msg, sizeof msg, "%s: detected %d/%d", sd.name, S.hit, S.runs);
      CHECK_MSG(S.hit * 10 >= S.runs * 9, msg);               // >= 90 %
    }
  }
}

} // namespace

MM_TEST(e2e_robustness_800hz) {
  const int runs = envInt("MM_E2E_N", 20);
  static Stat st[SCN_COUNT];
  for (auto& s : st) s = Stat();
  campaign(800.0f, 2048, runs, st);
  report(800.0f, 2048, st);
  check(800.0f, st);
}

MM_TEST(e2e_robustness_3200hz) {
  const int runs = envInt("MM_E2E_N", 20);
  static Stat st[SCN_COUNT];
  for (auto& s : st) s = Stat();
  campaign(3200.0f, 4096, runs, st);
  report(3200.0f, 4096, st);
  check(3200.0f, st);
}
