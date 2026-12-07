// =============================================================================
//  MachineMedic - SignalGen.h  (host unit tests only)
//  Deterministic synthetic signals for the DSP / analysis tests.
//
//    * sines and harmonic series (RMS amplitudes), velocity-specified tones
//    * white and band-limited Gaussian noise (seeded mmtest::Rng)
//    * bearing-defect model: a train of impacts, each ringing a structural
//      resonance (damped sinusoid), with period jitter (slip) and optional
//      amplitude modulation (inner-race load zone, ball defects at FTF)
//    * amplitude modulation, DC offsets, decaying sinusoids (bump tests)
//    * int16 quantisation (mono and x,y,z-interleaved, like the drivers)
//    * Machine3: a small 3-axis machine model that builds an ADXL345-like
//      capture (gravity on Z, synchronous orders specified in velocity units)
//
//  Conventions: all amplitudes are RMS unless the name says "peak";
//  acceleration in g, velocity in mm/s; time t = i / fs.  The same seed always
//  gives the same signal, so the tests are reproducible on every platform
//  (double-precision phase accumulation keeps long records exact).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <cstdint>
#include <vector>
#include "TestHarness.h"

namespace sig {

typedef std::vector<float> Buf;

static const double kPi  = 3.14159265358979323846;
static const float  kGmm = 9806.65f;         // 1 g in mm/s^2

// ------------------------------------------------------------------ basics --
Buf zeros(uint32_t n);
float rms(const Buf& x);                     // about the mean
float mean(const Buf& x);
void addDc(Buf& x, float dc);
void scale(Buf& x, float k);
void add(Buf& dst, const Buf& src);          // dst += src (sizes must match)

// x += sqrt(2)*rms*sin(2*pi*f*t + phase)
void addSine(Buf& x, float fs, float freqHz, float rmsAmp, float phaseRad = 0.0f);
// Acceleration tone (g) whose VELOCITY is velRmsMms (mm/s RMS) at freqHz.
void addVelSine(Buf& accG, float fs, float freqHz, float velRmsMms, float phaseRad = 0.0f);
float velToAccG(float freqHz, float velRmsMms);   // g RMS of a tone with that velocity
float accGToVel(float freqHz, float accRmsG);     // mm/s RMS

// Harmonic series: rmsAmp[k] at (k+1)*f0 for k = 0..count-1 (0 entries are
// skipped).  Phases are deterministic and deliberately not aligned.
void addHarmonics(Buf& x, float fs, float f0, const float* rmsAmp, int count);

// ------------------------------------------------------------------- noise --
void addNoise(Buf& x, float sigma, mmtest::Rng& rng);              // white Gaussian
// Gaussian noise band-limited to [fLo, fHi] (4th-order Butterworth band-pass,
// run twice forward to steepen the skirts), scaled to exactly `rmsAmp`.
void addBandNoise(Buf& x, float fs, float fLo, float fHi, float rmsAmp,
                  mmtest::Rng& rng);

// ----------------------------------------------------- bearing defect model --
struct ImpactTrain {
  float rateHz;        // impacts per second (e.g. BPFO order x shaft speed)
  float resonanceHz;   // structural resonance excited by each impact
  float zeta;          // damping ratio of that resonance (typ. 0.02 .. 0.10)
  float peak;          // peak amplitude of each ring-down (units of x, e.g. g)
  float jitterPct;     // RMS period jitter in % of the period (rolling slip)
  float amHz;          // impact-strength modulation frequency (0 = none),
                       //   e.g. 1X for an inner-race defect, FTF for a ball
  float amDepth;       // modulation depth 0..1 (strength = 1 + depth*cos(...))
  float startS;        // time of the first impact (s)
};
ImpactTrain impactTrain(float rateHz, float resonanceHz, float peak);  // sane defaults
void addImpacts(Buf& x, float fs, const ImpactTrain& p, mmtest::Rng& rng);

// x *= 1 + depth*cos(2*pi*fm*t + phase)
void amModulate(Buf& x, float fs, float fmHz, float depth, float phaseRad = 0.0f);

// x += peak*exp(-zeta*w*t')*sin(wd*t') for t' = t - t0 >= 0 (free decay of a
// single-degree-of-freedom mode; wd = w*sqrt(1-zeta^2)).
void addDecayingSine(Buf& x, float fs, float freqHz, float zeta, float peak, float t0S);

// -------------------------------------------------------- quantisation ------
// round(x / lsb) clamped to +/-clip (clip <= 32767).
std::vector<int16_t> toI16(const Buf& x, float lsb, int32_t clip = 32767);
std::vector<int16_t> interleave3(const Buf& x, const Buf& y, const Buf& z,
                                 float lsb, int32_t clip = 32767);

// ---------------------------------------------------- 3-axis machine model --
// Axis 0/1/2 = sensor X/Y/Z.  MachineMedic mounts the ADXL345 with Z normal to
// the mounting face (radial) and, by default, X along the shaft (axial).
struct Machine3 {
  float fs;
  uint32_t n;
  float shaftHz;
  Buf a[3];                                   // acceleration per axis, g

  Machine3(float fs, uint32_t n, float shaftHz);
  Machine3& gravity(float gx, float gy, float gz);                 // DC (g)
  // Synchronous tone at order*shaftHz with the given VELOCITY RMS (mm/s).
  Machine3& order(int axis, float order, float velRmsMms, float phaseRad = 0.0f);
  // Arbitrary tone in velocity units.
  Machine3& tone(int axis, float freqHz, float velRmsMms, float phaseRad = 0.0f);
  Machine3& noise(float sigmaG, mmtest::Rng& rng);                 // all axes
  Machine3& noise(int axis, float sigmaG, mmtest::Rng& rng);
  Machine3& impacts(int axis, const ImpactTrain& p, mmtest::Rng& rng);
  // Interleaved x,y,z int16 frames (ADXL345 full resolution: 3.9 mg/LSB).
  std::vector<int16_t> capture(float lsbG = 0.0039f, int32_t clipCounts = 4095) const;
};

} // namespace sig
