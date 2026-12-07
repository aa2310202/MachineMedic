// =============================================================================
//  MachineMedic - Types.h
//  Shared data model used by drivers, analysis, app, UI and comms.
//  Plain structs only (no Arduino dependency) so the analysis engine can be
//  unit-tested on a PC (see firmware/tests).
//
//  Conventions
//   * Acceleration in g (1 g = 9.80665 m/s^2), velocity in mm/s, displacement
//     in micrometres, frequency in Hz, sound pressure in Pa / dB SPL.
//   * Amplitude spectra are SINGLE-SIDED RMS amplitude per bin: a sinusoid of
//     RMS value A centred on bin k gives amp[k] ~= A (window coherent gain
//     corrected).  Band RMS = sqrt(sum(amp^2) / ENBW_bins).
//   * "Velocity RMS" = ISO 10816 overall value in the velocity band
//     (default 10..1000 Hz).
//   * Floats that are not available are set to NAN (use isnan()).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <math.h>

#ifndef NAN
#define NAN (__builtin_nanf(""))
#endif

namespace mm {

// ---------------------------------------------------------------- sensors ---
enum SensorId : uint8_t {
  SENSOR_ADXL = 0,   // external ADXL345 on the nut (primary vibration sensor)
  SENSOR_IMU  = 1,   // onboard LSM9DS1 (Rev1) / BMI270 (Rev2)
  SENSOR_PDM  = 2,   // onboard PDM microphone
  SENSOR_XMIC = 3,   // external mic module (KY-037 type) on A0/A1/A2
  SENSOR_ENV  = 4,   // onboard temperature / humidity / pressure
  SENSOR_BATT = 5,   // battery monitor
  SENSOR_COUNT = 6
};
static inline uint8_t sensorBit(uint8_t s) { return (uint8_t)(1u << s); }

enum Axis : uint8_t { AXIS_X = 0, AXIS_Y = 1, AXIS_Z = 2, AXIS_NONE = 0xFF };

// Order index table used for AxisFeatures::orders[]
enum OrderIdx : uint8_t {
  ORD_0_5X = 0, ORD_1X, ORD_1_5X, ORD_2X, ORD_2_5X, ORD_3X, ORD_4X,
  ORD_5X, ORD_6X, ORD_7X, ORD_8X, ORD_9X, ORD_10X, ORDER_COUNT
};
static const float ORDER_VALUES[ORDER_COUNT] = {
  0.5f, 1.0f, 1.5f, 2.0f, 2.5f, 3.0f, 4.0f, 5.0f, 6.0f, 7.0f, 8.0f, 9.0f, 10.0f
};

// Rolling-bearing defect frequencies (multiples of shaft speed)
enum BearingDefect : uint8_t { BD_BPFO = 0, BD_BPFI = 1, BD_BSF = 2, BD_FTF = 3, BD_COUNT = 4 };

static const uint8_t MM_MAX_PEAKS    = 8;
static const uint8_t MM_MAX_FINDINGS = 8;
static const uint8_t MM_BANDS        = 6;   // six-band method (Settings band.e0..e5)
static const uint8_t OCTAVE_COUNT    = 9;   // 63,125,250,500,1k,2k,4k,8k,16k Hz
static const float   OCTAVE_CENTRES[OCTAVE_COUNT] = {
  63.f, 125.f, 250.f, 500.f, 1000.f, 2000.f, 4000.f, 8000.f, 16000.f
};

struct Peak {
  float freqHz;        // refined (parabolic interpolation)
  float amp;           // units depend on context (documented at each use)
  float prominenceDb;  // peak above local spectral floor, dB
};

// ------------------------------------------------------------------ speed ---
enum SpeedSource : uint8_t {
  SPEED_NONE = 0,      // unknown -> order-based rules disabled
  SPEED_MANUAL = 1,    // user-entered RPM
  SPEED_AUTO = 2,      // estimated from the vibration spectrum (harmonic search)
  SPEED_ACOUSTIC = 3   // estimated from the acoustic spectrum (fallback)
};
struct SpeedEstimate {
  float hz;            // shaft speed (1X) in Hz, NAN if unknown
  float confidence;    // 0..1
  uint8_t source;      // SpeedSource
};

// ------------------------------------------------------------- envelope ----
struct EnvelopeFeatures {
  bool valid;
  float bandLoHz, bandHiHz;          // demodulation band
  float fs;                          // envelope sample rate after decimation
  float df;                          // envelope spectrum resolution
  float rms;                         // envelope RMS (g for accel, Pa for audio).  Accel: analytic
                                     // (amplitude) envelope; audio: rectified mean (~2/pi of it)
  float bandKurtosis;                // kurtosis of the band-passed signal (impulsiveness)
  float defectSnrDb[BD_COUNT];       // envelope peak at BPFO/BPFI/BSF*2/FTF vs local floor (NAN if n/a)
  uint8_t defectHarmonics[BD_COUNT]; // harmonics (1x..4x of defect freq) above +6 dB, counted at
                                     // exact multiples of the line found (not loose windows)
  float innerSidebandDb;             // BPFI +/- 1X sidebands vs floor (NAN if n/a)
  float syncSnrDb;                   // envelope line at 1X vs floor (rub/looseness modulation)
  uint8_t peakCount;
  Peak peaks[4];                     // strongest envelope lines (amp in source units)
};

// ------------------------------------------------------------- vibration ---
// One band of the six-band method: velocity bins with e_i x 1X <= f < e_(i+1) x 1X
// (band 6: to the top of the velocity band).  NAN when the band has no bin.
struct BandValue {
  float rms;            // mm/s RMS of the band: sqrt(sum v_k^2 / ENBW)
  float peakHz;         // largest bin of the band, interpolated frequency
  float peakAmp;        // its line amplitude, mm/s RMS (main lobe inside the band)
};

struct AxisFeatures {
  // --- time domain (acceleration, g) ---
  float dcG;            // mean value (gravity projection) - used for tilt/orientation
  float accRms;         // AC RMS (mean removed), full capture bandwidth
  float accPeak;        // max |x - mean|
  float accP2P;         // max - min
  float crest;          // accPeak / accRms
  float kurtosis;       // 4th standardised moment (3.0 = Gaussian)
  float skewness;
  // --- frequency domain ---
  float velRms;         // mm/s RMS in [velLoHz, velHiHz] (ISO overall)
  float accBandRms;     // g RMS in [velLoHz, 0.45 fs]  (0.45 fs = usable band, see Settings.h)
  float hfRms;          // g RMS in [hfLoHz, 0.45 fs] - bearing/gear high-frequency energy
  float dispP2P;        // um peak-to-peak (from displacement spectrum, sine-equivalent)
  float noiseFloorVel;  // median velocity amplitude per bin in the velocity band, mm/s
  float orders[ORDER_COUNT]; // velocity RMS (mm/s) of the line at k x 1X (NAN if speed unknown/out of band)
  float subSyncVel;     // mm/s RMS in 0.2X..0.8X (oil whirl / belt / rub)
  float line2xVel;      // mm/s RMS at exactly 2 x line frequency if resolvable from 2X, else NAN
  float nonSyncVel;     // mm/s RMS of significant peaks NOT near k*0.5X (bearing indicator)
  uint8_t harmonicCount;     // harmonics 2X..10X above BOTH 20% of 1X and 3x the local floor
                             // (SKF CM5003; the blade-pass order is not counted)
  uint8_t halfHarmonicCount; // 0.5X,1.5X,2.5X,3.5X above the same threshold
  uint8_t peakCount;
  Peak peaks[MM_MAX_PEAKS];  // strongest spectral lines, amp = velocity mm/s RMS
  BandValue bands[MM_BANDS]; // six-band method (all NAN without a speed)
};

struct VibrationResult {
  bool valid;
  uint8_t source;       // SENSOR_ADXL or SENSOR_IMU
  uint32_t captureId;
  uint32_t timestampMs; // millis() at capture start
  float fs;             // sample rate (Hz)
  float df;             // FFT bin spacing (Hz)
  uint16_t n;           // samples per axis analysed = FFT length (largest power of two
                        // <= the record, <= MM_ACC_MAX_N); df and the spectra refer to it
  float fmaxHz;         // usable bandwidth (fs / 2.56)
  uint8_t axesMask;     // bit per axis analysed
  uint8_t primaryAxis;  // radial axis used as primary (default Z = perpendicular to the nut)
  uint8_t axialAxis;    // shaft-direction axis (AXIS_NONE if unknown)
  AxisFeatures axis[3];
  EnvelopeFeatures env; // envelope (demodulation) of the primary axis
  SpeedEstimate speed;
  float overallVel;     // mm/s, max velRms of the radial axes -> ISO zone
  float bandEdges[MM_BANDS]; // six-band edges used (orders of 1X, ascending); 1X = speed.hz
  float bandHiHz;       // upper end of band 6 (Hz): vib.hi within the usable bandwidth
  uint8_t isoZone;      // 0=A 1=B 2=C 3=D (255 = n/a)
  float tiltPitchDeg, tiltRollDeg; // from DC gravity
  bool clipped;         // samples near full scale (range too small)
  bool overrun;         // FIFO overrun during capture (data gap)
};

// --------------------------------------------------------------- acoustic --
struct AcousticResult {
  bool valid;
  uint8_t source;       // SENSOR_PDM or SENSOR_XMIC
  uint32_t captureId;
  uint32_t timestampMs;
  float fs;             // sample rate
  float df;             // FFT bin spacing of the stored spectrum
  uint32_t n;           // samples analysed
  uint16_t fftN;        // Welch segment length
  uint8_t segments;     // Welch segments averaged
  float levelDbFs;      // RMS re full-scale sine (0 dBFS = FS sine)
  float levelDbSpl;     // calibrated: dBFS + calibration offset
  float levelDbA;       // A-weighted SPL
  float peakDbSpl;      // peak sample level, dB SPL equivalent
  float crest;          // peak/RMS of the waveform
  float kurtosis;       // waveform kurtosis (impulsiveness)
  float octaveDb[OCTAVE_COUNT]; // dB SPL per octave band (NAN above Nyquist)
  float centroidHz;     // spectral centroid (100 Hz .. Nyquist)
  float flatness;       // spectral flatness 0..1 (1 = white noise, 0 = pure tone)
  float rolloffHz;      // 85 % energy roll-off frequency
  float hfRatioDb;      // energy above 2 kHz relative to total, dB (<= 0)
  float humDb;          // prominence of line-frequency hum (1x/2x LF) over floor, dB
  float tonalityDb;     // strongest tonal prominence over local floor, dB
  uint8_t peakCount;
  Peak peaks[MM_MAX_PEAKS]; // tonal lines, amp = dB SPL of the line
  EnvelopeFeatures env;     // demodulated acoustic envelope (bearing impacts, rattles)
  float cavitationIndex;    // 0..1 broadband HF noise, high flatness, no tones
  float squealIndex;        // 0..1 narrowband HF tone (rub / belt squeal / bearing squeal)
  bool clipped;
  bool plugged;             // external mic detected (XMIC only)
};

// -------------------------------------------------------------- diagnosis --
enum FaultId : uint8_t {
  FAULT_NONE = 0,
  FAULT_UNBALANCE,         // 1X radial dominant
  FAULT_MISALIGNMENT,      // 2X radial and/or 1X/2X axial (evidence says angular/parallel)
  FAULT_BENT_SHAFT,        // 1X axial dominant
  FAULT_LOOSENESS,         // harmonics + half-harmonics, impacting
  FAULT_BEARING_OUTER,     // BPFO in envelope / spectrum
  FAULT_BEARING_INNER,     // BPFI (+/-1X sidebands)
  FAULT_BEARING_BALL,      // 2xBSF (+/-FTF)
  FAULT_BEARING_CAGE,      // FTF
  FAULT_BEARING_WEAR,      // generic: HF energy, kurtosis, non-synchronous lines, acoustic impacts
  FAULT_GEAR_MESH,         // GMF + sidebands (needs gear teeth)
  FAULT_BLADE_PASS,        // blade/vane pass frequency high (fans, pumps)
  FAULT_ELECTRICAL,        // 2 x line frequency vibration / magnetic hum
  FAULT_ROTOR_BAR,         // pole-pass sidebands around 1X (needs motor poles + fine resolution)
  FAULT_CAVITATION,        // broadband HF acoustic noise (pumps)
  FAULT_RUB,               // rub / squeal: sub-harmonics + HF tone
  FAULT_SUBSYNC,           // sub-synchronous line 0.3..0.8X (oil whirl / belt)
  FAULT_RESONANCE,         // running frequency near a measured natural frequency (bump test)
  FAULT_ANOMALY,           // deviation from the learned healthy baseline
  FAULT_SENSOR,            // measurement quality problem (clipping, overrun, loose mount)
  FAULT_COUNT
};

enum Severity : uint8_t { SEV_INFO = 0, SEV_WATCH = 1, SEV_WARNING = 2, SEV_ALARM = 3 };

struct FaultFinding {
  uint8_t fault;        // FaultId
  uint8_t confidence;   // 0..100
  uint8_t severity;     // Severity
  uint8_t sensors;      // bitmask of SensorId that contributed (sensorBit())
  char evidence[72];    // short reason, e.g. "1X 4.1mm/s=86% of overall, 2X 9%"
};

struct DiagnosisResult {
  bool valid;
  uint32_t captureId;
  uint32_t timestampMs;
  uint8_t count;                        // findings with confidence >= diag.minconf
  FaultFinding findings[MM_MAX_FINDINGS]; // sorted: severity desc, then confidence desc
  uint8_t health;       // 0..100 machine health score (100 = perfect)
  uint8_t level;        // worst Severity (incl. ISO zone and alarm thresholds)
  float anomaly;        // baseline anomaly score (NAN if no baseline)
  uint8_t sensorsUsed;  // bitmask of sensors that fed this diagnosis
  uint32_t notAssessable; // bit per FaultId that could not be assessed (missing sensor/config)
};

// ------------------------------------------------------------------ misc ---
struct EnvReading {
  bool valid;
  float tempC;          // NAN if not available
  float humidity;       // %RH, NAN if not available
  float pressureHpa;    // NAN if not available
  uint32_t tMs;
};

struct BatteryStatus {
  float volts;          // battery voltage (after the power switch); ~0 when switched off
  uint8_t percent;      // 0..100 (Li-ion curve)
  bool present;         // volts > MM_BATT_PRESENT_MIN_V
  bool usbPowered;      // running from USB (battery absent / switched off)
  bool charging;        // only if charge-status pins are wired (pwr.chgdet)
  bool chargeDone;
  bool low;             // below cut-off
};

// Bump (impact) test result - natural frequencies of the structure
struct BumpResult {
  bool valid;
  uint8_t hits;         // number of impacts averaged
  uint8_t count;        // natural frequencies found
  float freqHz[5];
  float ampG[5];        // averaged spectral peak amplitude (g)
  float dampingPct[5];  // half-power bandwidth estimate (NAN if not resolvable)
  uint32_t timeUnix;    // 0 if clock not set
};

} // namespace mm
