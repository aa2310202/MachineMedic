// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - AudioStreamBuf.h   (private helper of PdmMic.cpp and
//  ExtMic.cpp - not a public interface)
//  The buffers for raw audio STREAMING: one half for the PDM ISR ring, the
//  other for the SAADC ping-pong DMA (2 x 1024), so both microphones can
//  stream at the same time (Acquisition streams several sensors at once).
//  Block captures do not use them (they fill Acquisition's arena).
//  Each half has one owner at a time: claim()/release() run in the main loop
//  only, and a claimant whose half is held by someone else fails cleanly (its
//  startStream() returns false).
//
//  The halves are not static memory of their own: they borrow the DSP work
//  buffer B (dsp::workB(), 8 KB) - the PDM ring its first 4 KB, the SAADC
//  ping-pong the second 4 KB.  workB holds nothing outside an analysis, and
//  App never analyses while a stream runs (MODE_STREAM owns the acquisition;
//  a capture/analysis first stops the stream, and stop() ends the PDM
//  interrupt / waits for the SAADC STOPPED event before workB is touched
//  again).  This saves 8 KB of the tight static-RAM budget (config/Limits.h).
//  The uses are separated in time and in different translation units, so the
//  int16/float views never mix in one function.
// =============================================================================
#pragma once
#include <stdint.h>
#include "../dsp/Dsp.h"

namespace mm {
namespace audiostream {

constexpr uint32_t kSamples = 2048;          // per half; power of two (PDM ring index mask)
enum : uint8_t { OWNER_NONE = 0, OWNER_PDM = 1, OWNER_SAADC = 2 };

static_assert(2 * kSamples * sizeof(int16_t) <= MM_WORKB_N * sizeof(float),
              "both audio stream halves must fit into dsp::workB()");

// The half a driver streams through: PDM ring first, SAADC ping-pong second.
inline uint8_t halfOf(uint8_t who) { return who == OWNER_SAADC ? 1 : 0; }
inline int16_t* buf(uint8_t who) {
  return reinterpret_cast<int16_t*>(dsp::workB()) + halfOf(who) * kSamples;
}

extern uint8_t g_owner[2];                   // owner per half; defined in PdmMic.cpp

inline bool claim(uint8_t who) {
  uint8_t& o = g_owner[halfOf(who)];
  if (o != OWNER_NONE && o != who) return false;
  o = who;
  return true;
}
inline void release(uint8_t who) {
  uint8_t& o = g_owner[halfOf(who)];
  if (o == who) o = OWNER_NONE;
}

} // namespace audiostream
} // namespace mm
