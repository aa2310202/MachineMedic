// =============================================================================
//  MachineMedic - ExtMic.h
//  External microphone module (KY-037 type) + battery/AO measurement, all on
//  the nRF52840 SAADC, programmed directly through registers (NO analogRead()
//  anywhere in the firmware, so there is no conflict with the core's driver).
//
//  Two input modes (Settings "xmic.input", setDirect()):
//  * Direct (default): the module's AO straight on A0.  SINGLE-ENDED AIN2,
//    internal reference 0.6 V, the gain picked before every record from AO's
//    DC level (the largest of 4 .. 1/6 whose range 0.6 V / gain still has
//    0.3 V of headroom above it), 12-bit.  Every sample is the average of
//    4..16 conversions taken back to back (BURST, TACQ 3 us): AO has no
//    filter, so wideband noise on it (3V3 ripple, the module's comparator)
//    would fold into the band; averaging cuts it by sqrt(n).  A capture
//    subtracts the record's mean (AO's DC), a stream tracks the DC (~0.3 s).
//  * Circuit: DIFFERENTIAL  P = AIN2 (A0, AC-coupled signal biased to MID)
//                           N = AIN3 (A1, MID reference)
//    gain x1/x2/x4 -> +/-0.6/0.3/0.15 V.
//  Both: continuous mode with the SAADC local timer (fs = 16 MHz / CC),
//  EasyDMA straight into the capture buffer.  After a capture the 12-bit
//  results are scaled x16 in place so that int16 full scale (32768) ==
//  +/- fullScaleVolts() (Direct: half the single-ended range).
//
//  Single-shot helper (battery, module sense) uses gain 1/6, ref 0.6 V
//  (0..3.6 V range), TACQ 40 us, 8x oversampling; the Direct module sense on
//  A0 adds the SAADC's pull-down (~160 kOhm) so an open input reads ~0 V.  It
//  refuses (returns NAN) while a mic capture/stream owns the SAADC.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "../core/Types.h"

namespace mm {

// Single-ended voltage on an AIN channel (0..3.6 V). NAN if the SAADC is busy.
// pullDown: the SAADC's internal pull-down on the input during the reading.
float saadcReadVolts(uint8_t ain, bool pullDown = false);
bool  saadcBusy();
void  saadcCalibrate();                 // offset calibration (call at boot / big temp change)

class ExtMic {
public:
  bool begin();                         // configure pins (analog, input buffer off), calibrate
  void setDirect(bool direct);          // input mode for the next capture / stream / sense
  bool direct() const { return direct_; }
  // gainCode (Circuit only) 0 = x1 (+/-600 mV), 1 = x2 (+/-300 mV), 2 = x4 (+/-150 mV);
  // Direct picks its gain from the last AO level (biasVolts())
  bool startCapture(int16_t* buf, uint32_t n, uint32_t rateHz, uint8_t gainCode);
  bool done();                          // polls EVENTS_END; finalises the buffer once
  bool busy() const { return busy_; }
  void abort();
  float sampleRate() const { return fs_; }      // 16e6 / CC (actual)
  float fullScaleVolts() const;                 // volts at int16 full scale (last record / stream)
  bool clipped() const { return clipped_; }

  // Streaming with an internal ping-pong DMA buffer (USB raw audio)
  bool startStream(uint32_t rateHz, uint8_t gainCode);
  int readStream(int16_t* out, int maxSamples);
  void stopStream();

  // Module detection: AO's DC level (Direct: A0 with the pull-down; Circuit:
  // the sense node A2).  Not connected -> ~0 V.
  float biasVolts();                    // NAN if SAADC busy
  bool plugged();                       // MM_XMIC_PLUG_MIN_V < bias < MM_XMIC_PLUG_MAX_V
  bool lastPlugged() const { return lastPlugged_; }

private:
  volatile bool busy_ = false, streaming_ = false;
  int16_t* buf_ = nullptr;
  uint32_t n_ = 0;
  float fs_ = 32000;
  uint8_t gain_ = 2;                    // Circuit: 0..2 (x1..x4); Direct: index into the SE gains
  bool direct_ = true;
  float fullScale_ = 0.15f;             // volts at int16 full scale
  float lastDc_ = NAN;                  // last AO level read by biasVolts()
  int32_t streamDc_ = 0;                // Direct stream: AO's DC in raw counts x 256 (tracked)
  bool clipped_ = false;
  bool lastPlugged_ = false;
  uint8_t pickDirectGain() const;
};

class Battery {
public:
  bool begin();
  void update(float dividerScale, bool chargePinsWired); // ~every MM_BATT_PERIOD_MS; skips if SAADC busy
  const BatteryStatus& status() const { return st_; }
  float volts() const { return st_.volts; }
  uint8_t percent() const { return st_.percent; }
  static uint8_t percentFromVolts(float v);              // Li-ion discharge curve @ ~25 mA
  void setCutoff(float v) { cutoff_ = v; }

private:
  BatteryStatus st_ = {};
  float filtered_ = -1.0f;
  float scale_ = 0.0f;                                   // divider scale of filtered_
  float cutoff_ = 3.40f;
};

} // namespace mm
