// =============================================================================
//  MachineMedic - Dsp.h
//  Signal-processing primitives (pure C++, float32, Cortex-M4F friendly).
//  NO Arduino dependency - compiled into the host unit tests as well.
//
//  Spectrum convention (see core/Types.h): single-sided RMS amplitude per bin.
//    amp[k] = sqrt(2)*|X[k]| / S1   (0 < k < n/2),  amp[0] = |X0|/S1,
//    amp[n/2] = |X[n/2]|/S1, where S1 = sum of window samples.
//    -> a sine with RMS A centred on a bin reads amp ~= A.
//    -> band RMS = sqrt(sum(amp^2) / enbwBins), enbwBins = n*S2/S1^2.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <math.h>
#include "../config/Limits.h"
#include "../core/Types.h"

namespace mm {
namespace dsp {

static const float PI_F  = 3.14159265358979f;
static const float TWO_PI_F = 6.28318530717959f;
static const float G_MMS2 = 9806.65f;        // 1 g in mm/s^2

// ------------------------------------------------------------- scratch -------
// Two shared scratch buffers owned by the DSP module (statically allocated).
// workA: MM_FFT_MAX_N floats (FFT input/output, in place).
// workB: MM_WORKB_N floats (Welch accumulator, envelope time signal, sorting).
// Borrowed by analyzers for the duration of one analyze() call only - and,
// outside analyses, by the audio drivers as their raw-stream buffers
// (drivers/AudioStreamBuf.h: while a mic stream runs, the PDM ring holds the
// first 4 KB of workB and the SAADC ping-pong the second 4 KB).
float* workA();
float* workB();

// --------------------------------------------------------------------- FFT ---
bool fftInit();                                   // no-op: the twiddle table is const data in flash
// In-place complex FFT on interleaved (re,im) data of n complex points (pow2 <= MM_FFT_MAX_N/2).
void cfft(float* data, uint16_t n, bool inverse);
// In-place real FFT of n real samples (pow2, 16..MM_FFT_MAX_N). Packed output:
//   data[0] = Re X0, data[1] = Re X[n/2], data[2k] = Re Xk, data[2k+1] = Im Xk (k=1..n/2-1)
void rfft(float* data, uint16_t n);
// Packed rfft output -> RMS amplitude spectrum IN PLACE: data[0..n/2] (n/2+1 bins).
void rmsAmplitudeInPlace(float* data, uint16_t n, float windowSum);

// ----------------------------------------------------------------- windows ---
struct WindowInfo {
  float sum;           // S1
  float sumSq;         // S2
  float enbwBins;      // n*S2/S1^2   (Hann 1.5, Hamming 1.36, Blackman 1.73, Flat-top ~3.77, Rect 1)
  float coherentGain;  // S1/n
};
float windowValue(uint8_t windowType, uint32_t i, uint32_t n);   // WindowType from Settings.h
WindowInfo windowInfo(uint8_t windowType, uint32_t n);
// dst[i] = ((src[i*stride] * scale + bias) - mean) * w[i], i < n. Returns window stats;
// *meanOut (optional) receives the mean of the scaled values.
WindowInfo loadWindowedI16(const int16_t* src, uint8_t stride, uint32_t n,
                           float scale, float bias, uint8_t windowType,
                           float* dst, float* meanOut);

// ------------------------------------------------------------------- stats ---
struct TimeStats {
  float mean, rms, peak, p2p, crest, kurtosis, skewness, minV, maxV;
  // rms about the mean; peak = max |x-mean|; crest = peak/rms; kurtosis 3 = Gaussian
};
TimeStats timeStatsI16(const int16_t* src, uint32_t n, uint8_t stride, float scale, float bias);
TimeStats timeStatsF(const float* x, uint32_t n);
float medianInPlace(float* x, uint32_t n);        // reorders x

// ----------------------------------------------------------------- filters ---
struct Biquad {                                    // Direct form I/II-T, float
  float b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0, z1 = 0, z2 = 0;
  void lowpass(float fs, float fc, float q = 0.70710678f);
  void highpass(float fs, float fc, float q = 0.70710678f);
  void bandpass(float fs, float f0, float q);      // constant 0 dB peak gain
  void reset() { z1 = z2 = 0; }
  inline float process(float x) {                  // transposed direct form II
    float y = b0 * x + z1;
    z1 = b1 * x - a1 * y + z2;
    z2 = b2 * x - a2 * y;
    return y;
  }
};
// 4th-order Butterworth band-pass: 2 x HP (Q 0.5412, 1.3066) at fLo + 2 x LP at fHi.
struct BandPass4 {
  Biquad s[4];
  void design(float fs, float fLo, float fHi);
  void reset();
  inline float process(float x) { return s[3].process(s[2].process(s[1].process(s[0].process(x)))); }
};
// 4th-order Butterworth low-pass (2 cascaded biquads)
struct LowPass4 {
  Biquad s[2];
  void design(float fs, float fc);
  void reset();
  inline float process(float x) { return s[1].process(s[0].process(x)); }
};

// --------------------------------------------------------- spectrum tools ---
inline float binFreq(uint32_t k, float df) { return (float)k * df; }
// Power-sum RMS of bins whose centre lies in [f1, f2].
float bandRms(const float* amp, uint32_t nb, float df, float f1, float f2, float enbwBins);
// Band of bins k0..k1 (clipped to 1..nb-1): returns its RMS (sqrt(sum amp^2 /
// ENBW)) and describes its largest bin: *peakHz = its interpolated frequency,
// *peakAmp = RMS of that line counted inside the band (+/- ceil(ENBW) bins,
// clipped to k0..k1, so a neighbour's main lobe never inflates it).  NAN (all
// three) for an empty range.  The six-band method (VibrationAnalyzer).
float bandRmsPeak(const float* amp, uint32_t nb, float df, int32_t k0, int32_t k1, float enbwBins,
                  float* peakHz, float* peakAmp);
// RMS of the tone nearest fHz: max bin within +/-tolHz (>= 1 bin), power-summed over
// +/- ceil(enbwBins) neighbours; *foundHz gets the parabolic-interpolated frequency.
float toneRms(const float* amp, uint32_t nb, float df, float fHz, float tolHz,
              float enbwBins, float* foundHz);
// Median amplitude of bins [k0, k1] (uses `scratch` of >= k1-k0+1 floats).
float medianFloor(const float* amp, uint32_t nb, uint32_t k0, uint32_t k1, float* scratch, uint32_t scratchCap);
// Tone prominence (dB) at fHz vs the local median floor of +/- halfWidthHz.
float toneSnrDb(const float* amp, uint32_t nb, float df, float fHz, float tolHz,
                float halfWidthHz, float enbwBins, float* scratch, uint32_t scratchCap);
// Local-maximum peaks in [fMin, fMax] with prominence >= minProminenceDb over the
// local floor; strongest first; amp = toneRms. Returns count (<= maxPeaks).
uint8_t findPeaks(const float* amp, uint32_t nb, float df, float fMin, float fMax,
                  float minProminenceDb, float enbwBins, Peak* out, uint8_t maxPeaks,
                  float* scratch, uint32_t scratchCap);
// Acceleration (g RMS) -> velocity (mm/s RMS) in place: v = a*G_MMS2/(2*pi*f);
// bins outside [fLo, fHi] are set to 0.
void accToVelInPlace(float* amp, uint32_t nb, float df, float fLo, float fHi);
// Velocity (mm/s RMS) -> displacement (um RMS) in place: d = v*1000/(2*pi*f).
void velToDispInPlace(float* amp, uint32_t nb, float df, float fLo, float fHi);
// A-weighting (IEC 61672) in dB at f.
float aWeightDb(float f);

// Compact storage encoding used by SpectrumStore and the wire protocol:
// centi-dB = round(2000*log10(amp)) (i.e. dB*100 of 20log10). amp <= 0 -> INT16_MIN.
int16_t ampToCdb(float amp);
float cdbToAmp(int16_t cdb);

// ---------------------------------------------------------------- envelope ---
// Choose an integer decimation so that n/decim <= cap and fs/decim >= minFsOut (if possible).
uint16_t envelopeDecimation(float fs, uint32_t n, uint32_t cap, float minFsOut);
// Amplitude demodulation: x = src[i*stride]*scale (+bias ignored after band-pass),
// band-pass [fLo,fHi] (BandPass4), full-wave rectify, low-pass at 0.4*fs/decim (LowPass4;
// run twice when decim > 1 for anti-aliasing),
// decimate by `decim`, remove the mean. Writes floor(n/decim) (<= cap) samples to out.
// Returns samples written; *fsOut = fs/decim; *bandKurtosis (optional) = kurtosis of the
// band-passed signal (impulsiveness); *bandRms (optional) = RMS of the band-passed signal.
uint32_t envelopeI16(const int16_t* src, uint32_t n, uint8_t stride, float scale,
                     float fs, float fLo, float fHi, uint16_t decim,
                     float* out, uint32_t cap, float* fsOut,
                     float* bandKurtosis, float* bandRms);

} // namespace dsp
} // namespace mm
