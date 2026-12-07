// =============================================================================
//  MachineMedic - PdmMic.h
//  Onboard PDM microphone (MP34DT05/06) via the core PDM library.
//  Block capture (DMA + onReceive ISR copying into the caller's buffer) and a
//  streaming mode (ISR -> internal ring buffer) for raw audio over USB.
//  Samples are int16, full scale = 32768.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>

namespace mm {

static const uint8_t PDM_DEFAULT_GAIN = 20;     // library default (see PdmMic.cpp)

class PdmMic {
public:
  bool begin();                                  // cheap; nothing started
  // Start capturing n samples into buf. sampleRate 16000 or 41667.
  bool startCapture(int16_t* buf, uint32_t n, uint32_t sampleRate, uint8_t gain);
  bool done() const;                             // n samples captured
  uint32_t count() const;                        // samples captured so far
  void stop();                                   // PDM.end(), mic powered down
  bool running() const;
  float sampleRate() const { return fs_; }
  bool clipped() const { return clipped_; }

  // Streaming (continuous) mode
  bool startStream(uint32_t sampleRate, uint8_t gain);
  int readStream(int16_t* out, int maxSamples);  // returns samples copied
  uint32_t streamDropped() const { return dropped_; }

  // internal: called from the PDM onReceive ISR
  void onPdmData();

private:
  volatile bool running_ = false, streaming_ = false;
  int16_t* buf_ = nullptr;
  volatile uint32_t n_ = 0, count_ = 0;
  float fs_ = 16000;
  volatile bool clipped_ = false;
  volatile uint32_t dropped_ = 0;
};

extern PdmMic* g_pdmInstance;                    // for the ISR trampoline

} // namespace mm
