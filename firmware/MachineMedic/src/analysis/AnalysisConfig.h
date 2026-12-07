// =============================================================================
//  MachineMedic - AnalysisConfig.h
//  Immutable snapshot of everything the analysis engine needs for one capture,
//  built from Settings + the active MachineProfile.  Decouples the engine from
//  the settings registry (host-testable: tests fill this struct directly).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../core/Types.h"
#include "../core/Settings.h"

namespace mm {

struct AnalysisConfig {
  uint8_t window;            // WindowType
  float velLoHz, velHiHz;    // ISO velocity band
  float hfLoHz;              // high-frequency band low edge (to fmax)
  float envLoHz, envHiHz;    // accelerometer envelope band (clamped to < 0.45 fs by analyzer)
  float micEnvLoHz, micEnvHiHz; // acoustic envelope band
  uint16_t audioFftN;        // Welch segment length for audio
  float lineHz;              // 50 / 60
  uint8_t primaryAxis;       // radial axis used for primary features (Z, or X if axial == Z)
  uint8_t axialAxis;         // Axis or AXIS_NONE
  uint8_t speedMode;         // SpeedMode
  float rpmNominal;          // RPM (manual exact / auto hint)
  float rpmTolPct;           // auto search window
  bool bearingValid;
  float bearingOrders[BD_COUNT]; // BPFO, BPFI, BSF, FTF as multiples of 1X
  uint16_t gearTeeth;
  uint8_t blades;
  uint16_t motorPoles;
  uint8_t isoClass;          // IsoClass
  uint8_t machineType;       // MachineType
  // calibration for the sensor being analysed
  float offsetG[3];          // subtracted (g)
  float gain[3];             // multiplier
  float micDbOffset;         // dBFS -> dB SPL
  uint8_t minConfidence;     // diag.minconf (0..100)
  uint8_t avgCount;          // fft.avg
  uint8_t avgMode;           // AvgMode
  float bandEdges[MM_BANDS]; // six-band method: edges in orders of 1X (band.e0..e5; the
                             // analyzer sorts them, band 6 ends at the velocity band top)
};

// Build from settings for a given sensor (fills the matching calibration).
// Pure function: reads only the Settings struct (no registry, no Arduino).
AnalysisConfig makeAnalysisConfig(const Settings& s, uint8_t sensor);

// Automatic Diagnostic with the "Auto" setup (diag.setup = DIAG_SETUP_AUTO):
// nothing about the machine is assumed.  Tachless speed search over the full
// velocity band (no RPM hint), generic machine, no bearing / gear / blade /
// pole data, so the rules that need them report "not assessable".  ISO
// class, line frequency, axes, bands, windows and calibration stay as set.
void applyAutoDiagSetup(AnalysisConfig& c);

// External mic: dBFS -> dB SPL offset of a record whose int16 full scale is
// fullScaleV volts.  cal.xmicDb is defined at 0.15 V (the circuit at x4);
// every halving of the range adds 6.02 dB.  The direct input picks its range
// per record, so the offset follows the record, not the settings.
float xmicDbOffset(const Settings& s, float fullScaleV);

// Defaults useful for unit tests (Hann, 10..1000 Hz, 50 Hz mains, Z primary, X axial, no bearing).
AnalysisConfig defaultAnalysisConfig();

} // namespace mm
