// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - PdmMic.cpp
//  Onboard PDM microphone (MP34DT05/06) through the core's PDM library.
//
//  Pitfalls of the nRF52 PDM library (mbed_nano 4.5.0) handled here:
//  * Only 16000 and 41667 Hz exist.  begin(41667) never writes RATIO, so
//    after an earlier 16 kHz session it would run at 2.667 MHz / 80 = 33 kHz:
//    RATIO is set to 64 before every 41667 Hz begin().
//  * The library cannot be restarted cleanly, so every start is a full
//    end() + begin() (begin() re-zeroes its two 512-byte halves; the realloc
//    inside keeps the same size, so no new heap block appears).
//  * Gain = raw GAINL/GAINR value: 0..80 = -20..+20 dB in 0.5 dB steps,
//    default 20 (= -10 dB).  Clamped to 0..80.
//  * onReceive runs INSIDE the PDM interrupt (priority 7, 1 KB shared stack).
//    The half it hands over is refilled by EasyDMA one period later, and if
//    it is not completely read before the next STARTED event the library
//    silently disables the PDM.  So onPdmData() copies everything at once:
//    straight into the capture buffer, into the stream ring, or (in 64-byte
//    chunks) into a static sink - never into a local array (1 KB ISR stack),
//    never Serial/Wire/heap.
//  * getBufferSize() is not implemented for nRF52 (link error) - never called;
//    the half size is the library default (DEFAULT_PDM_BUFFER_SIZE = 512 B,
//    i.e. one callback per 256 samples = 16 ms at 16 kHz, 6.1 ms at 41.7 kHz).
//  * The first callbacks after begin() contain zeros and the mic needs time
//    to start: ~50 ms of audio is discarded after every begin().
//  Stall watchdog: if no callback arrives for 100 ms (the library stops after
//  an overflow, e.g. when interrupts were blocked by a flash erase), the PDM
//  is restarted from done()/readStream(); a capture then restarts from zero
//  so the record stays contiguous.
//  Stream ring: the first 2048-sample half of the audio stream buffers
//  (AudioStreamBuf.h; the SAADC stream has the other half, so both mics can
//  stream at once): 128 ms of slack at 16 kHz, 49 ms at 41.7 kHz; samples
//  that do not fit are counted in streamDropped().
//  Clipping: |sample| >= 32700 sets clipped().
// =============================================================================
#include "PdmMic.h"
#include <PDM.h>
#include <string.h>
#include "AudioStreamBuf.h"

namespace mm {

PdmMic* g_pdmInstance = nullptr;

namespace audiostream {
uint8_t g_owner[2] = { OWNER_NONE, OWNER_NONE };   // the halves themselves are dsp::workB() (AudioStreamBuf.h)
} // namespace audiostream

namespace {

constexpr uint32_t kSinkN = 32;              // drain chunk for samples nobody keeps
constexpr uint32_t kRingN = audiostream::kSamples;
static_assert((kRingN & (kRingN - 1)) == 0, "ring size must be a power of two");
constexpr int16_t  kClip = 32700;
constexpr uint32_t kDiscardMs = 50;
constexpr uint32_t kStallMs = 100;
constexpr uint8_t  kMaxGain = 80;

int16_t s_sink[kSinkN];
inline int16_t* ring() { return audiostream::buf(audiostream::OWNER_PDM); }   // stream ring (borrowed DSP scratch)
volatile uint32_t s_head = 0;                // written by the ISR only
volatile uint32_t s_tail = 0;                // written by readStream() only
volatile uint32_t s_discard = 0;             // samples still to drop after begin()
volatile uint32_t s_callbacks = 0;           // ISR counter for the stall watchdog
uint32_t s_wdCount = 0, s_wdMs = 0;
uint32_t s_rate = 16000;
uint8_t  s_gain = PDM_DEFAULT_GAIN;

inline void compilerBarrier() { __asm volatile("" ::: "memory"); }

void pdmIsr() {
  if (g_pdmInstance) {
    g_pdmInstance->onPdmData();
  } else {
    while (PDM.available() > 0) PDM.read(s_sink, sizeof(s_sink));   // never leave data unread
  }
}

uint32_t pickRate(uint32_t hz) { return hz > 28833 ? 41667 : 16000; }   // nearest supported

// Full library restart (see header comment).  Main-loop context.
bool pdmBegin() {
  PDM.end();
  if (s_rate == 41667) NRF_PDM->RATIO = (PDM_RATIO_RATIO_Ratio64 << PDM_RATIO_RATIO_Pos);
  PDM.setGain(s_gain);
  s_discard = (uint32_t)((float)s_rate * (kDiscardMs / 1000.0f));
  s_wdCount = s_callbacks;
  s_wdMs = millis();
  return PDM.begin(1, (int)s_rate) == 1;
}

// True when callbacks stopped arriving for kStallMs (main-loop context).
bool pdmStalled() {
  const uint32_t c = s_callbacks;
  const uint32_t now = millis();
  if (c != s_wdCount) {
    s_wdCount = c;
    s_wdMs = now;
    return false;
  }
  return now - s_wdMs > kStallMs;
}

} // namespace

// ============================================================================
bool PdmMic::begin() {
  g_pdmInstance = this;
  PDM.onReceive(pdmIsr);
  return true;
}

bool PdmMic::startCapture(int16_t* buf, uint32_t n, uint32_t sampleRate, uint8_t gain) {
  if (buf == nullptr || n == 0) return false;
  stop();
  begin();
  s_rate = pickRate(sampleRate);
  s_gain = gain > kMaxGain ? kMaxGain : gain;
  fs_ = s_rate == 16000 ? 16000.0f : 41666.67f;   // 2.667 MHz / 64
  buf_ = buf;
  n_ = n;
  count_ = 0;
  clipped_ = false;
  streaming_ = false;
  running_ = true;                                // before begin(): the ISR may fire at once
  if (!pdmBegin()) {
    PDM.end();
    running_ = false;
    return false;
  }
  return true;
}

bool PdmMic::done() const {
  if (running_ && !streaming_ && count_ < n_ && pdmStalled()) {
    // done() is const in the contract, but polling is the only place the
    // watchdog can run; the single instance g_pdm is never a const object.
    PdmMic* self = const_cast<PdmMic*>(this);
    PDM.end();                                    // no ISR from here on
    self->count_ = 0;
    self->clipped_ = false;
    if (!pdmBegin()) {
      PDM.end();
      self->running_ = false;
    }
  }
  // Stays true after stop() so a capture that finished early is still "done".
  return !streaming_ && n_ > 0 && count_ >= n_;
}

uint32_t PdmMic::count() const {
  const uint32_t c = count_;
  return c < n_ ? c : n_;
}

void PdmMic::stop() {
  if (running_) PDM.end();                        // disables the IRQ, powers the mic down
  running_ = false;
  streaming_ = false;
  audiostream::release(audiostream::OWNER_PDM);
}

bool PdmMic::running() const { return running_; }

bool PdmMic::startStream(uint32_t sampleRate, uint8_t gain) {
  stop();
  if (!audiostream::claim(audiostream::OWNER_PDM)) return false;   // its half is held by someone else
  begin();
  s_rate = pickRate(sampleRate);
  s_gain = gain > kMaxGain ? kMaxGain : gain;
  fs_ = s_rate == 16000 ? 16000.0f : 41666.67f;
  buf_ = nullptr;
  n_ = 0;
  count_ = 0;
  s_head = 0;
  s_tail = 0;
  dropped_ = 0;
  clipped_ = false;
  streaming_ = true;
  running_ = true;
  if (!pdmBegin()) {
    stop();
    return false;
  }
  return true;
}

int PdmMic::readStream(int16_t* out, int maxSamples) {
  if (!streaming_ || out == nullptr || maxSamples <= 0) return 0;
  if (running_ && pdmStalled()) {
    PDM.end();
    dropped_ = dropped_ + (uint32_t)(fs_ * (kStallMs / 1000.0f));   // at least this much is missing
    s_head = 0;
    s_tail = 0;
    if (!pdmBegin()) {
      stop();
      return 0;
    }
  }
  const uint32_t head = s_head;
  compilerBarrier();                              // read the index before the data
  uint32_t tail = s_tail;
  uint32_t avail = head - tail;
  uint32_t n = avail < (uint32_t)maxSamples ? avail : (uint32_t)maxSamples;
  for (uint32_t done = 0; done < n;) {
    const uint32_t idx = tail & (kRingN - 1);
    uint32_t k = kRingN - idx;                    // contiguous run up to the wrap
    if (k > n - done) k = n - done;
    memcpy(out + done, &ring()[idx], k * sizeof(int16_t));
    done += k;
    tail += k;
  }
  compilerBarrier();                              // finish copying before releasing space
  s_tail = tail;
  return (int)n;
}

// ---- ISR (PDM onReceive) ------------------------------------------------------
void PdmMic::onPdmData() {
  s_callbacks = s_callbacks + 1;
  int avail = PDM.available();                    // bytes in the half just handed over
  while (avail > 0) {
    int16_t* dst = s_sink;
    uint32_t room = kSinkN;                       // samples that may go to dst
    uint8_t target = 0;                           // 0 sink, 1 discard, 2 capture, 3 ring
    if (s_discard > 0) {
      target = 1;
      if (room > s_discard) room = s_discard;
    } else if (running_ && streaming_) {
      const uint32_t head = s_head;
      const uint32_t freeN = kRingN - (head - s_tail);
      const uint32_t idx = head & (kRingN - 1);
      uint32_t contig = kRingN - idx;
      if (contig > freeN) contig = freeN;
      if (contig > 0) { target = 3; dst = &ring()[idx]; room = contig; }
    } else if (running_ && count_ < n_) {
      target = 2;
      dst = buf_ + count_;
      room = n_ - count_;
    }
    uint32_t bytes = (uint32_t)avail;
    if (bytes > room * 2) bytes = room * 2;
    const int got = PDM.read(dst, bytes);
    if (got <= 0) break;
    const uint32_t ns = (uint32_t)got / 2;
    avail -= got;

    if (target == 1) {
      s_discard = s_discard - ns;
      continue;
    }
    if (target == 0) {
      if (running_ && streaming_) dropped_ = dropped_ + ns;  // ring full
      continue;
    }
    for (uint32_t i = 0; i < ns; i++) {
      const int16_t v = dst[i];
      if (v >= kClip || v <= -kClip) { clipped_ = true; break; }
    }
    if (target == 2) {
      count_ = count_ + ns;
    } else {
      compilerBarrier();                          // data before the index
      s_head = s_head + ns;
    }
  }
}

} // namespace mm
