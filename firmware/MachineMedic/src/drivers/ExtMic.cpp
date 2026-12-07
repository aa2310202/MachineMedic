// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - ExtMic.cpp
//  nRF52840 SAADC driver for the external electret mic, the mic bias / plug
//  sense node and the battery divider.  Raw NRF_SAADC register access with
//  polled EVENTS: no analogRead() (its nrfx driver would take the SAADC and
//  its IRQ), no nrfx, no SAADC_IRQHandler (libmbed already defines it).
//
//  Ownership: one SAADC, one user at a time (capture, stream or single shot).
//  Only CH[0] is ever enabled - that is what continuous mode requires, and it
//  sidesteps errata 212 (dead SAADC after multi -> single channel) and
//  241/276 (400 uA left after disabling a multi-channel scan).
//
//  Direct mode (xmic.input = Direct): SINGLE-ENDED AIN2 (A0 = the module's
//    AO), gain from AO's DC level (see ExtMic.h), BURST averaging of 2^k
//    conversions per sample (directBurst()); done() removes the record's
//    mean, scales x16 and flags clipping at raw <= 1 / >= 4094; streams
//    subtract AO's DC, measured before the start and then tracked.  The
//    module sense reads A0 with the SAADC pull-down, so an open input reads
//    ~0 V.
//  Circuit mode - mic capture: DIFFERENTIAL AIN2 (A0, signal) - AIN3 (A1, MID reference),
//    internal 0.6 V reference, gain x1/x2/x4, TACQ 3 us (front-end source
//    impedance ~3 kOhm < 10 kOhm), 12-bit, continuous mode on the SAADC local
//    timer (fs = 16 MHz / CC, CC 80..2047, exactly one channel) with EasyDMA
//    straight into the caller's buffer (<= 32767 samples): START, wait
//    STARTED, one SAMPLE, then done() polls END.  HFXO is started first so
//    fs is crystal-accurate.  done() then scales the 12-bit results x16 in
//    place (int16 full scale == fullScaleVolts()) and flags clipping
//    (|raw| >= 2046).
//  Stream: ping-pong DMA 2 x 1024 in the second half of the audio stream
//    buffers (AudioStreamBuf.h; the PDM ring has the first half, so both mics
//    can stream at once).  PPI channel 19 ties EVENTS_END to
//    TASKS_START so the SAADC re-arms in hardware; readStream() polls, and on
//    every END/STARTED queues the buffer just completed as the next PTR
//    (RESULT.PTR is double-buffered).  This is gapless as long as polls are
//    < 1 buffer apart (25.6 ms at 40 kHz); a later poll resynchronises.
//    (Cordio owns PPI 14/15; mbed's channel allocator hands out channels from
//    0 upwards for Serial1, so 19 - the last programmable one - is free.)
//  Single shot (saadcReadVolts): single-ended, gain 1/6, internal reference
//    (0..3.6 V), TACQ 40 us (the 100k bias / 50k battery nodes need it),
//    8x oversampling in BURST mode -> one SAMPLE, ~0.4 ms.  NAN while a
//    capture/stream owns the SAADC.
//  Errata: 237/252 - offset calibration never between START and END (only
//    when idle); 212 - SAADC power-cycle once before first use (also resets a
//    state left by the bootloader); 266 - internal reference only, never VDD/4.
//
//  Connection changes (the "plug" state: the mic module's AO level seen on
//  A2): every connect/disconnect steps the TIP node, and that step passes
//  through the 1 uF coupling cap into A0 (HPF tau ~0.1 s), so mic data from
//  the ~1 s after a change are garbage.  The driver reports the raw state -
//  plugged() = MM_XMIC_PLUG_MIN_V < bias(A2) < MM_XMIC_PLUG_MAX_V - and App
//  owns the hold-off: its checkPlug() polls biasVolts() periodically AND
//  right after every capture, stamps the time of each change and skips mic
//  captures / analysis until PLUG_SETTLE_MS (1 s) have passed.  done()
//  re-reads the bias the moment the SAADC is free, so lastPlugged() (copied
//  into CaptureData.xmicPlugged) is the state at the END of the record.
//  The bias cannot be sampled while a capture or stream owns the SAADC.
// =============================================================================
#include "ExtMic.h"
#include <math.h>
#include <pinDefinitions.h>
#include <hal/nrf_gpio.h>
#include "../config/BoardConfig.h"
#include "AudioStreamBuf.h"
#include "SensorBus.h"

namespace mm {

namespace {

static_assert(SAADC_CH_PSELP_PSELP_AnalogInput0 == 1 && SAADC_CH_PSELP_PSELP_AnalogInput7 == 8,
              "SAADC PSEL value must be AIN index + 1");

enum Owner : uint8_t { OWN_NONE = 0, OWN_SINGLE, OWN_CAPTURE, OWN_STREAM };

constexpr uint32_t kCcMin = 80, kCcMax = 2047;   // documented continuous-mode CC range
constexpr uint32_t kMaxDma = 32767;              // RESULT.MAXCNT is 15 bits
constexpr int32_t  kRawClip = 2046;
constexpr uint32_t kStreamN = audiostream::kSamples / 2;   // 1024 per ping-pong half
constexpr uint8_t  kPpiCh = 19;

constexpr uint32_t kCfgCommon =
    (SAADC_CH_CONFIG_RESP_Bypass << SAADC_CH_CONFIG_RESP_Pos) |
    (SAADC_CH_CONFIG_RESN_Bypass << SAADC_CH_CONFIG_RESN_Pos) |
    (SAADC_CH_CONFIG_REFSEL_Internal << SAADC_CH_CONFIG_REFSEL_Pos);
constexpr uint32_t kCfgMic = kCfgCommon |
    (SAADC_CH_CONFIG_TACQ_3us << SAADC_CH_CONFIG_TACQ_Pos) |
    (SAADC_CH_CONFIG_MODE_Diff << SAADC_CH_CONFIG_MODE_Pos);
constexpr uint32_t kCfgSingle = kCfgCommon |
    (SAADC_CH_CONFIG_GAIN_Gain1_6 << SAADC_CH_CONFIG_GAIN_Pos) |
    (SAADC_CH_CONFIG_TACQ_40us << SAADC_CH_CONFIG_TACQ_Pos) |
    (SAADC_CH_CONFIG_MODE_SE << SAADC_CH_CONFIG_MODE_Pos) |
    (SAADC_CH_CONFIG_BURST_Enabled << SAADC_CH_CONFIG_BURST_Pos);
const uint32_t kMicGain[3] = { SAADC_CH_CONFIG_GAIN_Gain1, SAADC_CH_CONFIG_GAIN_Gain2,
                               SAADC_CH_CONFIG_GAIN_Gain4 };
// Direct (single-ended) gains, highest first, and their 0.6 V / gain ranges.
const uint32_t kSeGain[8] = { SAADC_CH_CONFIG_GAIN_Gain4, SAADC_CH_CONFIG_GAIN_Gain2,
                              SAADC_CH_CONFIG_GAIN_Gain1, SAADC_CH_CONFIG_GAIN_Gain1_2,
                              SAADC_CH_CONFIG_GAIN_Gain1_3, SAADC_CH_CONFIG_GAIN_Gain1_4,
                              SAADC_CH_CONFIG_GAIN_Gain1_5, SAADC_CH_CONFIG_GAIN_Gain1_6 };
const float kSeRange[8] = { 0.15f, 0.3f, 0.6f, 1.2f, 1.8f, 2.4f, 3.0f, 3.6f };
constexpr uint32_t kCfgDirect = kCfgCommon |        // + TACQ, BURST: directBurst()
    (SAADC_CH_CONFIG_MODE_SE << SAADC_CH_CONFIG_MODE_Pos);
constexpr float kDirectHeadroomV = 0.30f;
constexpr int kStreamDcShift = 13;                  // stream DC tracker: tau = 8192 / fs (0.26 s at 32 kHz)

// Direct: AO has no anti-alias filter, so wideband noise on it - 3V3 ripple,
// the module's LM393 chattering, pickup on the lead - is folded into the band
// by the sampling and shows up as white noise.  Each sample is therefore the
// average of 2^k conversions taken back to back (BURST): for noise far above
// the band (uncorrelated from one 5 us conversion to the next) that is sqrt(2^k)
// less, while the band itself loses < 1.5 dB at 16 kHz.  The largest k whose
// burst, (TACQ + 2 us tconv) * 2^k, takes at most 80 % of the sample period
// wins (4x at 32 / 40 kHz, 8x at 16 / 20 kHz, 16x at 8 kHz), then the longest
// TACQ that still fits.  TACQ 3 us covers sources up to 10 kOhm (the module's
// bias resistor, or C3 at the pin).
struct DirectBurst { uint32_t tacq; uint32_t oversample; };
DirectBurst directBurst(uint32_t cc) {
  static const uint32_t kTacq[3]   = { SAADC_CH_CONFIG_TACQ_10us, SAADC_CH_CONFIG_TACQ_5us,
                                       SAADC_CH_CONFIG_TACQ_3us };
  static const uint32_t kTacqNs[3] = { 10000, 5000, 3000 };
  constexpr uint32_t kConvNs = 2000;                // tconv < 2 us
  const uint32_t budgetNs = cc * 50u;               // 80 % of cc / 16 MHz
  for (uint32_t k = 4; k >= 1; --k)                 // OVERSAMPLE: 1 = 2x .. 4 = 16x
    for (int t = 0; t < 3; ++t)
      if (((kTacqNs[t] + kConvNs) << k) <= budgetNs) return { kTacq[t], k };
  return { budgetNs >= kTacqNs[0] + kConvNs ? kTacq[0] : kTacq[2], 0 };   // no averaging
}
constexpr int32_t kSeRawMax = 4095;

volatile Owner s_owner = OWN_NONE;
bool s_inited = false;
bool s_capDone = false;
volatile int16_t s_single = 0;                   // EasyDMA target of the single shot (RAM)

inline int16_t* streamBuf(uint8_t i) { return audiostream::buf(audiostream::OWNER_SAADC) + i * kStreamN; }
uint8_t  s_dmaIdx = 0;                           // buffer the SAADC is filling
int8_t   s_readyIdx = -1;                        // buffer handed to the consumer
uint32_t s_readPos = 0;
uint32_t s_lastPollUs = 0, s_bufUs = 0;
uint32_t s_streamCc = 500;
uint8_t  s_streamGain = 2;
bool     s_direct = true;                        // input mode of the running capture / stream
uint8_t  s_seGain = 7;                           // its single-ended gain index (Direct)

inline uint32_t pselAin(uint8_t ain) { return SAADC_CH_PSELP_PSELP_AnalogInput0 + ain; }

bool waitEvent(volatile uint32_t& ev, uint32_t timeoutUs) {
  const uint32_t t0 = micros();
  while (ev == 0) {
    if (micros() - t0 > timeoutUs) return false;
  }
  return true;
}

void saadcStop() {
  NRF_SAADC->EVENTS_STOPPED = 0;
  NRF_SAADC->TASKS_STOP = 1;                     // STOPPED fires even if idle
  waitEvent(NRF_SAADC->EVENTS_STOPPED, 1000);
  NRF_SAADC->EVENTS_STOPPED = 0;
  NRF_SAADC->ENABLE = SAADC_ENABLE_ENABLE_Disabled;
}

void clearEvents() {
  NRF_SAADC->EVENTS_STARTED = 0;
  NRF_SAADC->EVENTS_END = 0;
  NRF_SAADC->EVENTS_DONE = 0;
  NRF_SAADC->EVENTS_RESULTDONE = 0;
  NRF_SAADC->EVENTS_STOPPED = 0;
  NRF_SAADC->EVENTS_CALIBRATEDONE = 0;
}

// Program CH[0] and make sure no other channel is enabled.
void setChannel(uint32_t pselp, uint32_t pseln, uint32_t config) {
  for (int i = 1; i < 8; i++) {
    NRF_SAADC->CH[i].PSELP = SAADC_CH_PSELP_PSELP_NC;
    NRF_SAADC->CH[i].PSELN = SAADC_CH_PSELP_PSELP_NC;
  }
  NRF_SAADC->CH[0].CONFIG = config;
  NRF_SAADC->CH[0].PSELN = pseln;
  NRF_SAADC->CH[0].PSELP = pselp;
}

// Errata 212 workaround sequence: power-cycles the SAADC core (registers are
// reset afterwards, every user re-programs them anyway).
void saadcPowerCycle() {
  volatile uint32_t* const keep = (volatile uint32_t*)0x40007640UL;
  volatile uint32_t* const power = (volatile uint32_t*)0x40007FFCUL;
  const uint32_t a = keep[0], b = keep[1], c = keep[2];
  *power = 0;
  (void)*power;
  *power = 1;
  keep[0] = a; keep[1] = b; keep[2] = c;
}

void calibrateNow() {                            // caller guarantees: idle
  NRF_SAADC->INTEN = 0;
  NRF_SAADC->ENABLE = SAADC_ENABLE_ENABLE_Enabled;
  NRF_SAADC->EVENTS_CALIBRATEDONE = 0;
  NRF_SAADC->TASKS_CALIBRATEOFFSET = 1;
  waitEvent(NRF_SAADC->EVENTS_CALIBRATEDONE, 5000);
  NRF_SAADC->EVENTS_CALIBRATEDONE = 0;
  saadcStop();                                   // so the next START begins clean
}

void initOnce() {
  if (s_inited || s_owner != OWN_NONE) return;
  NRF_SAADC->ENABLE = SAADC_ENABLE_ENABLE_Disabled;
  saadcPowerCycle();
  NRF_SAADC->INTEN = 0;                          // polled; the NVIC line stays off
  calibrateNow();
  s_inited = true;
}

void ensureHfxo() {
  if (sensorbus::hfxoRunning()) return;
  // Only the task, never clearing EVENTS_HFCLKSTARTED: the PDM library
  // busy-waits on that event and must still see it set afterwards.
  NRF_CLOCK->TASKS_HFCLKSTART = 1;
  const uint32_t t0 = micros();
  while (!sensorbus::hfxoRunning() && micros() - t0 < 5000) {}
}

uint32_t ccFor(uint32_t rateHz) {
  if (rateHz == 0) rateHz = 32000;
  uint32_t cc = (16000000UL + rateHz / 2) / rateHz;
  if (cc < kCcMin) cc = kCcMin;
  if (cc > kCcMax) cc = kCcMax;
  return cc;
}

// Differential mic channel in continuous mode; START issued and STARTED
// seen.  The caller triggers the single SAMPLE that starts the local timer.
bool startContinuous(int16_t* ptr, uint32_t count, uint32_t cc, uint8_t gainCode) {
  NRF_SAADC->ENABLE = SAADC_ENABLE_ENABLE_Disabled;
  NRF_SAADC->INTEN = 0;
  NRF_SAADC->RESOLUTION = SAADC_RESOLUTION_VAL_12bit;
  NRF_SAADC->OVERSAMPLE = SAADC_OVERSAMPLE_OVERSAMPLE_Bypass;
  if (s_direct) {
    const DirectBurst b = directBurst(cc);
    NRF_SAADC->OVERSAMPLE = b.oversample;
    const uint32_t burst = b.oversample ? SAADC_CH_CONFIG_BURST_Enabled : SAADC_CH_CONFIG_BURST_Disabled;
    setChannel(pselAin(MM_AIN_XMIC_SIG), SAADC_CH_PSELN_PSELN_NC,
               kCfgDirect | (kSeGain[s_seGain] << SAADC_CH_CONFIG_GAIN_Pos) |
               (b.tacq << SAADC_CH_CONFIG_TACQ_Pos) | (burst << SAADC_CH_CONFIG_BURST_Pos));
  } else
    setChannel(pselAin(MM_AIN_XMIC_SIG), pselAin(MM_AIN_XMIC_REF),
               kCfgMic | (kMicGain[gainCode] << SAADC_CH_CONFIG_GAIN_Pos));
  NRF_SAADC->SAMPLERATE = ((cc << SAADC_SAMPLERATE_CC_Pos) & SAADC_SAMPLERATE_CC_Msk) |
                          (SAADC_SAMPLERATE_MODE_Timers << SAADC_SAMPLERATE_MODE_Pos);
  NRF_SAADC->RESULT.PTR = (uint32_t)ptr;
  NRF_SAADC->RESULT.MAXCNT = count;
  clearEvents();
  NRF_SAADC->ENABLE = SAADC_ENABLE_ENABLE_Enabled;
  NRF_SAADC->TASKS_START = 1;
  if (!waitEvent(NRF_SAADC->EVENTS_STARTED, 1000)) return false;
  NRF_SAADC->EVENTS_STARTED = 0;
  return true;
}

// (Re)start the ping-pong stream from buffer 0.
bool streamArm() {
  NRF_PPI->CHENCLR = 1UL << kPpiCh;
  NRF_PPI->CH[kPpiCh].EEP = (uint32_t)&NRF_SAADC->EVENTS_END;
  NRF_PPI->CH[kPpiCh].TEP = (uint32_t)&NRF_SAADC->TASKS_START;
  if (!startContinuous(streamBuf(0), kStreamN, s_streamCc, s_streamGain)) return false;
  NRF_SAADC->RESULT.PTR = (uint32_t)streamBuf(1);  // latched by the next (PPI) START
  NRF_PPI->CHENSET = 1UL << kPpiCh;
  NRF_SAADC->TASKS_SAMPLE = 1;
  s_dmaIdx = 0;
  s_readyIdx = -1;
  s_readPos = 0;
  s_lastPollUs = micros();
  return true;
}

void streamHalt() {
  NRF_PPI->CHENCLR = 1UL << kPpiCh;              // first, or END would restart it
  saadcStop();
}

// Advance the ping-pong state machine.  False if the stream had to stop.
bool streamPoll() {
  const uint32_t now = micros();
  const bool late = (now - s_lastPollUs) >= s_bufUs - s_bufUs / 20;
  s_lastPollUs = now;
  if (NRF_SAADC->EVENTS_END == 0) return true;   // still filling
  if (late || !waitEvent(NRF_SAADC->EVENTS_STARTED, 100)) {
    // A poll >= one buffer period apart may have missed an END/STARTED pair,
    // so which buffer the DMA owns is unknown: restart cleanly (data lost).
    streamHalt();
    return streamArm();
  }
  NRF_SAADC->EVENTS_END = 0;
  NRF_SAADC->EVENTS_STARTED = 0;
  const uint8_t completed = s_dmaIdx;
  s_dmaIdx ^= 1;                                  // PPI restarted into the queued buffer
  NRF_SAADC->RESULT.PTR = (uint32_t)streamBuf(completed);  // queue it for the START after next
  s_readyIdx = (int8_t)completed;                 // unread rest of the old one is overwritten
  s_readPos = 0;
  return true;
}

// Direct: single-ended 12-bit result minus AO's DC -> int16; true if clipped.
inline bool scaleDirect(int16_t& s, int32_t dc) {
  const int32_t raw = s;
  int32_t v = raw - dc;
  if (v > 2047) v = 2047;
  if (v < -2048) v = -2048;
  s = (int16_t)(v * 16);
  return raw <= 1 || raw >= kSeRawMax - 1;
}

// 12-bit signed result -> int16 full scale; returns true if clipped.
inline bool scaleSample(int16_t& s) {
  int32_t v = s;
  if (v > 2047) v = 2047;
  if (v < -2048) v = -2048;
  s = (int16_t)(v * 16);
  return v >= kRawClip || v <= -kRawClip;
}

} // namespace

// ============================================================================
//  Single-shot helpers
// ============================================================================
float saadcReadVolts(uint8_t ain, bool pullDown) {
  if (ain > 7 || s_owner != OWN_NONE) return NAN;
  initOnce();
  s_owner = OWN_SINGLE;
  NRF_SAADC->ENABLE = SAADC_ENABLE_ENABLE_Disabled;
  NRF_SAADC->INTEN = 0;
  NRF_SAADC->RESOLUTION = SAADC_RESOLUTION_VAL_12bit;
  NRF_SAADC->OVERSAMPLE = SAADC_OVERSAMPLE_OVERSAMPLE_Over8x;   // averaged by BURST
  NRF_SAADC->SAMPLERATE = SAADC_SAMPLERATE_MODE_Task << SAADC_SAMPLERATE_MODE_Pos;
  setChannel(pselAin(ain), SAADC_CH_PSELN_PSELN_NC,
             pullDown ? ((kCfgSingle & ~SAADC_CH_CONFIG_RESP_Msk) |
                         (SAADC_CH_CONFIG_RESP_Pulldown << SAADC_CH_CONFIG_RESP_Pos))
                      : kCfgSingle);
  NRF_SAADC->RESULT.PTR = (uint32_t)&s_single;
  NRF_SAADC->RESULT.MAXCNT = 1;
  clearEvents();
  NRF_SAADC->ENABLE = SAADC_ENABLE_ENABLE_Enabled;
  NRF_SAADC->TASKS_START = 1;
  bool ok = waitEvent(NRF_SAADC->EVENTS_STARTED, 1000);
  NRF_SAADC->TASKS_SAMPLE = 1;
  ok = waitEvent(NRF_SAADC->EVENTS_END, 3000) && ok;   // 8 x (40 + 2) us
  saadcStop();
  s_owner = OWN_NONE;
  if (!ok) return NAN;
  int32_t raw = s_single;
  if (raw < 0) raw = 0;                           // noise around 0 V
  return (float)raw * (3.6f / 4096.0f);           // (0.6 V / (1/6)) / 2^12
}

bool saadcBusy() { return s_owner != OWN_NONE; }

void saadcCalibrate() {
  if (s_owner != OWN_NONE) return;               // errata 237/252: idle only
  if (!s_inited) { initOnce(); return; }         // initOnce() calibrates
  s_owner = OWN_SINGLE;
  calibrateNow();
  s_owner = OWN_NONE;
}

// ============================================================================
//  ExtMic
// ============================================================================
bool ExtMic::begin() {
  // Analog pins: input buffer disconnected, no pull (the GPIO reset state,
  // re-applied in case anything touched them).
  const pin_size_t pins[3] = { MM_PIN_XMIC_SIG, MM_PIN_XMIC_REF, MM_PIN_XMIC_BIAS };
  for (pin_size_t p : pins) nrf_gpio_cfg_default((uint32_t)digitalPinToPinName(p));
  initOnce();
  busy_ = false;
  streaming_ = false;
  s_capDone = false;
  lastPlugged_ = false;
  return true;
}

void ExtMic::setDirect(bool direct) {
  if (direct != direct_) lastDc_ = NAN;          // a reading of the other node
  direct_ = direct;
}

// Direct: the highest gain whose range (0.6 V / gain) clears AO's DC level by
// the headroom; the lowest gain (0..3.6 V) while the level is unknown.
uint8_t ExtMic::pickDirectGain() const {
  if (isnan(lastDc_)) return 7;
  for (uint8_t i = 0; i < 8; ++i)
    if (kSeRange[i] >= lastDc_ * 1.1f + kDirectHeadroomV) return i;
  return 7;
}

bool ExtMic::startCapture(int16_t* buf, uint32_t n, uint32_t rateHz, uint8_t gainCode) {
  if (buf == nullptr || n == 0 || n > kMaxDma || s_owner != OWN_NONE) return false;
  initOnce();
  ensureHfxo();
  const uint32_t cc = ccFor(rateHz);
  fs_ = 16.0e6f / (float)cc;
  s_direct = direct_;
  if (direct_) {
    gain_ = pickDirectGain();
    s_seGain = gain_;
    fullScale_ = kSeRange[gain_] * 0.5f;          // 2048 raw counts of 4096
  } else {
    gain_ = gainCode > 2 ? 2 : gainCode;
    fullScale_ = 0.6f / (float)(1U << gain_);
  }
  s_owner = OWN_CAPTURE;
  s_capDone = false;
  if (!startContinuous(buf, n, cc, gain_)) {
    saadcStop();
    s_owner = OWN_NONE;
    return false;
  }
  NRF_SAADC->TASKS_SAMPLE = 1;                    // starts the local sample timer
  buf_ = buf;
  n_ = n;
  clipped_ = false;
  busy_ = true;
  return true;
}

bool ExtMic::done() {
  if (s_capDone) return true;
  if (!busy_ || s_owner != OWN_CAPTURE || NRF_SAADC->EVENTS_END == 0) return false;
  NRF_SAADC->EVENTS_END = 0;
  saadcStop();
  s_owner = OWN_NONE;
  bool clip = false;
  if (s_direct) {
    int64_t sum = 0;                              // the record's mean = AO's DC
    for (uint32_t i = 0; i < n_; i++) sum += buf_[i];
    const int32_t dc = (int32_t)(sum / (int64_t)n_);
    for (uint32_t i = 0; i < n_; i++) clip |= scaleDirect(buf_[i], dc);
  } else {
    for (uint32_t i = 0; i < n_; i++) clip |= scaleSample(buf_[i]);
  }
  clipped_ = clip;
  busy_ = false;
  s_capDone = true;
  plugged();                                      // refresh the plug state right away
  return true;
}

void ExtMic::abort() {
  if (s_owner == OWN_CAPTURE || s_owner == OWN_STREAM) {
    streamHalt();
    if (s_owner == OWN_STREAM) audiostream::release(audiostream::OWNER_SAADC);
    s_owner = OWN_NONE;
  }
  busy_ = false;
  streaming_ = false;
  s_capDone = false;
}

float ExtMic::fullScaleVolts() const { return fullScale_; }

bool ExtMic::startStream(uint32_t rateHz, uint8_t gainCode) {
  if (s_owner != OWN_NONE) return false;
  if (!audiostream::claim(audiostream::OWNER_SAADC)) return false;   // its half is held by someone else
  initOnce();
  ensureHfxo();
  s_streamCc = ccFor(rateHz);
  fs_ = 16.0e6f / (float)s_streamCc;
  s_direct = direct_;
  if (direct_) {
    if (isnan(lastDc_)) biasVolts();              // its DC sets range and offset (SAADC still free)
    gain_ = pickDirectGain();
    s_seGain = gain_;
    fullScale_ = kSeRange[gain_] * 0.5f;
    const float dc = isnan(lastDc_) ? kSeRange[gain_] * 0.5f : lastDc_;
    streamDc_ = (int32_t)lroundf(dc / kSeRange[gain_] * 4096.0f * 256.0f);   // start value, then tracked
  } else {
    gain_ = gainCode > 2 ? 2 : gainCode;
    fullScale_ = 0.6f / (float)(1U << gain_);
  }
  s_streamGain = direct_ ? 0 : gain_;
  s_bufUs = (uint32_t)((float)kStreamN * 1.0e6f / fs_);
  s_owner = OWN_STREAM;
  if (!streamArm()) {
    stopStream();
    return false;
  }
  clipped_ = false;
  streaming_ = true;
  return true;
}

int ExtMic::readStream(int16_t* out, int maxSamples) {
  if (!streaming_ || s_owner != OWN_STREAM) return 0;
  if (!streamPoll()) {
    stopStream();
    return 0;
  }
  if (out == nullptr || maxSamples <= 0 || s_readyIdx < 0) return 0;
  uint32_t n = kStreamN - s_readPos;
  if (n > (uint32_t)maxSamples) n = (uint32_t)maxSamples;
  const int16_t* src = streamBuf((uint8_t)s_readyIdx) + s_readPos;
  bool clip = false;
  if (s_direct) {
    // AO's DC (raw x 256): the reading before the start is off by the
    // pull-down's load and drifts with temperature, so it is tracked with a
    // one-pole low-pass (a 0.6 Hz high-pass on the stream, like the circuit's
    // coupling capacitor).
    for (uint32_t i = 0; i < n; i++) {
      out[i] = src[i];
      streamDc_ += ((int32_t)src[i] * 256 - streamDc_) >> kStreamDcShift;
      clip |= scaleDirect(out[i], (streamDc_ + 128) >> 8);
    }
  } else {
    for (uint32_t i = 0; i < n; i++) {
      out[i] = src[i];
      clip |= scaleSample(out[i]);
    }
  }
  if (clip) clipped_ = true;
  s_readPos += n;
  if (s_readPos >= kStreamN) s_readyIdx = -1;
  return (int)n;
}

void ExtMic::stopStream() {
  if (s_owner == OWN_STREAM) {
    streamHalt();
    s_owner = OWN_NONE;
  }
  audiostream::release(audiostream::OWNER_SAADC);
  streaming_ = false;
}

float ExtMic::biasVolts() {
  const float v = direct_ ? saadcReadVolts(MM_AIN_XMIC_SIG, true)
                          : saadcReadVolts(MM_AIN_XMIC_BIAS) * MM_XMIC_BIAS_SENSE_DIV;
  if (!isnan(v)) lastDc_ = v;
  return v;
}

bool ExtMic::plugged() {
  const float v = biasVolts();
  if (isnan(v)) return lastPlugged_;             // SAADC busy: nothing new to learn
  // Module disconnected: nothing pulls TIP up, ~0 V (< MIN).  AO at the rail
  // (> MAX): no capsule current.  (The former jack design: open = pulled up.)
  lastPlugged_ = v > MM_XMIC_PLUG_MIN_V && v < MM_XMIC_PLUG_MAX_V;
  return lastPlugged_;
}

// ============================================================================
//  Battery
// ============================================================================
namespace {
bool s_chgPinsCfg = false;

inline uint32_t nrfPin(pin_size_t p) { return (uint32_t)digitalPinToPinName(p); }

// Resting-voltage curve of a 1S Li-ion cell at light load (~25 mA = C/50).
const float   kCurveV[] = {3.30f, 3.45f, 3.68f, 3.74f, 3.77f, 3.79f, 3.82f, 3.87f, 3.92f, 3.98f, 4.06f, 4.20f};
const uint8_t kCurveP[] = {   0,     5,    10,    20,    30,    40,    50,    60,    70,    80,    90,   100};
constexpr int kCurveN = sizeof(kCurveP) / sizeof(kCurveP[0]);
} // namespace

bool Battery::begin() {
  nrf_gpio_cfg_default(nrfPin(MM_PIN_BATT));      // analog input, buffer disconnected
  initOnce();
  st_ = {};
  filtered_ = -1.0f;
  return true;
}

uint8_t Battery::percentFromVolts(float v) {
  if (!(v > kCurveV[0])) return 0;
  if (v >= kCurveV[kCurveN - 1]) return 100;
  for (int i = 1; i < kCurveN; i++) {
    if (v < kCurveV[i]) {
      const float f = (v - kCurveV[i - 1]) / (kCurveV[i] - kCurveV[i - 1]);
      return (uint8_t)lroundf(kCurveP[i - 1] + f * (float)(kCurveP[i] - kCurveP[i - 1]));
    }
  }
  return 100;
}

void Battery::update(float dividerScale, bool chargePinsWired) {
  // TP4056 CHRG / STDBY: open drain through a Schottky, active LOW.  GPIO
  // registers directly, so enabling the option at runtime allocates nothing.
  const uint32_t pinChg = nrfPin(MM_PIN_CHG_STAT), pinDone = nrfPin(MM_PIN_CHG_DONE);
  if (chargePinsWired != s_chgPinsCfg) {
    if (chargePinsWired) {
      nrf_gpio_cfg_input(pinChg, NRF_GPIO_PIN_PULLUP);
      nrf_gpio_cfg_input(pinDone, NRF_GPIO_PIN_PULLUP);
    } else {
      nrf_gpio_cfg_default(pinChg);
      nrf_gpio_cfg_default(pinDone);
    }
    s_chgPinsCfg = chargePinsWired;
  }
  st_.charging = chargePinsWired && nrf_gpio_pin_read(pinChg) == 0;
  st_.chargeDone = chargePinsWired && nrf_gpio_pin_read(pinDone) == 0;

  const float raw = saadcReadVolts(MM_AIN_BATT);
  if (isnan(raw)) return;                         // mic owns the SAADC: keep the last value
  if (!(dividerScale >= 1.0f && dividerScale <= 10.0f)) dividerScale = MM_BATT_DIVIDER;
  const float v = raw * dividerScale;
  // EMA (tau ~3 updates) for a steady display; jump on big steps (power
  // switch toggled, first reading) and on a new divider scale (battery
  // calibration: the corrected value must show at once, not crawl there).
  if (filtered_ < 0.0f || fabsf(v - filtered_) > 0.25f || dividerScale != scale_) filtered_ = v;
  else filtered_ += 0.3f * (v - filtered_);
  scale_ = dividerScale;

  const bool vbus = (NRF_POWER->USBREGSTATUS & POWER_USBREGSTATUS_VBUSDETECT_Msk) != 0;
  st_.volts = filtered_;
  st_.present = filtered_ > MM_BATT_PRESENT_MIN_V;
  // Running from USB: no battery behind the switch, or the Nano's own USB is
  // live (its ~4.7 V on VIN out-votes the cell through the Schottky).
  st_.usbPowered = !st_.present || vbus;
  st_.percent = st_.present ? percentFromVolts(filtered_) : 0;
  st_.low = st_.present && filtered_ < cutoff_;
}

} // namespace mm
