// =============================================================================
//  MachineMedic - Acquisition.cpp
//  Synchronised block captures, triggered (bump) capture, raw streaming and
//  the live tilt value.  See Acquisition.h for the public contract and
//  docs/architecture.md ("Execution model") for the timing rules.
//
//  Ownership of the sensors
//    Exactly one "user" owns the ADXL345 at a time: a block capture, a
//    triggered capture, a raw stream, or the low-rate live mode used for the
//    bubble level while idle.  Every start*() takes the ADXL over (configure +
//    start clears its FIFO), and every capture ends with ADXL standby, so the
//    next pollLive() simply re-arms live mode.
//
//  Raw streams
//    Any set of the four sensors streams at once (e.g. ADXL + IMU, or both
//    mics: each mic driver has its own half of the stream buffers, see
//    drivers/AudioStreamBuf.h).  service() drains every streamed sensor on
//    each call - the ADXL first, as in a block capture - so the I2C time per
//    loop is that of a block capture of the same sensors.
//
//  Why polled FIFOs?
//    The Keyestudio KS0012 breaks out no interrupt pins and Wire must never be
//    used from an ISR anyway, so the 32-entry ADXL FIFO is drained from the
//    main loop.  At 800 Hz that leaves 40 ms between service() calls, at
//    3200 Hz (SPI boards) only 10 ms - hence MM_LOOP_MAX_GAP_MS.
//    The microphones need no help: PDM fills the buffer from its ISR, the
//    external mic by SAADC EasyDMA.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Acquisition.h"
#include "Hardware.h"
#include "../core/Settings.h"
#include "../analysis/AnalysisConfig.h"
#include "../analysis/AcousticAnalyzer.h"

namespace mm {

Acquisition g_acq;

namespace {

// ----------------------------------------------------------- capture RAM ----
// Static, word aligned (EasyDMA needs RAM buffers; alignment keeps memcpy fast).
alignas(4) int16_t s_adxlBuf[MM_ACC_MAX_N * 3];
alignas(4) int16_t s_imuBuf[MM_IMU_MAX_N * 3];
alignas(4) int16_t s_audio[MM_AUDIO_ARENA_N];

// Shortest record worth analysing after a timeout (FFT of >= 256 points).
const uint32_t MIN_VIB_FRAMES = 256;
const uint32_t MIN_AUDIO_SAMPLES = 1024;

// Arena split (Limits.h): the ext mic's share must leave the PDM mic a record
// worth analysing, and both offsets must stay word aligned for EasyDMA.
static_assert(MM_AUDIO_XMIC_SHARE_N < MM_AUDIO_ARENA_N &&
              MM_AUDIO_ARENA_N - MM_AUDIO_XMIC_SHARE_N >= MIN_AUDIO_SAMPLES,
              "audio arena: the PDM mic needs room next to the ext mic's share");
static_assert(MM_AUDIO_XMIC_SHARE_N % 2 == 0, "audio arena: keep the PDM part word aligned");

// Live mode: the ADXL runs at a low ODR while nothing else uses it, so the
// level screen gets fresh, averaged samples (in standby the data registers
// would just hold a stale value).
const uint16_t LIVE_ODR_HZ = 100;
const uint8_t ADXL_FIFO_FRAMES = 33;          // 32 FIFO entries + the output registers

// Triggered capture: pre-trigger history ring (frames of x,y,z).
const uint16_t PRE_RING_FRAMES = 256;
const uint16_t TRIG_SETTLE_FRAMES = 64;       // samples used to seed the running mean

// Streaming: chunk sizes per sink call (protocol RAW frames stay small).
const uint16_t STREAM_VIB_FRAMES = 64;
const uint16_t STREAM_AUDIO_SAMPLES = 256;
const uint8_t STREAM_AUDIO_READS = 4;         // catch up after a slow loop iteration

// --------------------------------------------------------- capture state ----
uint32_t s_adxlTarget = 0, s_imuTarget = 0, s_pdmTarget = 0, s_xmicTarget = 0;
bool s_adxlRun = false, s_imuRun = false, s_pdmRun = false, s_xmicRun = false;
bool s_adxlUsed = false, s_imuUsed = false, s_pdmUsed = false, s_xmicUsed = false;
float s_adxlFs = 0, s_imuFs = 0;
uint32_t s_xmicStartMs = 0;
int16_t* s_pdmBuf = nullptr;
int16_t* s_xmicBuf = nullptr;

bool s_liveOn = false;

// triggered.  RAM is tight (docs/architecture.md, "Memory budget"), so the
// pre-trigger ring borrows the IMU capture buffer: a bump test records the
// ADXL only.
int16_t* const s_ring = s_imuBuf;
static_assert(PRE_RING_FRAMES * 3 <= MM_IMU_MAX_N * 3, "pre-trigger ring must fit the IMU buffer");
uint16_t s_ringHead = 0, s_ringFill = 0;
uint16_t s_trigPre = 0, s_trigTotal = 0;
uint8_t s_trigAxis = AXIS_Z;
float s_trigMean = 0, s_trigCounts = 0;
uint16_t s_trigSettle = 0;

// streaming (own small chunk: the last block capture must stay readable,
// e.g. for the "wave" command, while a raw stream runs).  One chunk serves
// every streamed sensor: the sink copies each one before the next read.
alignas(4) int16_t s_chunk[(STREAM_VIB_FRAMES * 3 > STREAM_AUDIO_SAMPLES) ? STREAM_VIB_FRAMES * 3
                                                                          : STREAM_AUDIO_SAMPLES];
float s_streamScale[SENSOR_XMIC + 1] = { 1.0f, 1.0f, 1.0f, 1.0f };   // units per count, per SensorId

inline uint32_t minU32(uint32_t a, uint32_t b) { return a < b ? a : b; }

// Sample rate of a finished record.  The drivers refine their ODR against
// micros() while the FIFO is drained (the oscillators are a few % off), so the
// value at the END of the record is the best estimate - also for the very
// first capture at a new ODR, where configure() could only return nominal.
// Falls back to the configure() value when the refinement looks implausible.
float measuredFs(float refined, float configured) {
  if (!(refined > 0.0f) || !(configured > 0.0f)) return configured;
  const float r = refined / configured;
  return (r > 0.9f && r < 1.1f) ? refined : configured;
}

uint32_t largestPow2(uint32_t n) {
  uint32_t p = 1;
  while ((p << 1) != 0 && (p << 1) <= n) p <<= 1;
  return n ? p : 0;
}

// Counts -> calibrated g with the ADXL calibration of the settings.
void calibratedG(const float rawG[3], float out[3]) {
  const Calibration& c = g_settings.cal;
  for (uint8_t i = 0; i < 3; i++) out[i] = (rawG[i] - c.adxlOffset[i]) * c.adxlGain[i];
}

// Pa per count of a microphone stream: p_rms = 20 uPa * 10^((dBFS + off)/20)
// with dBFS = 20 log10(rms / MM_DBFS_REF_COUNTS)  ->  linear in counts.
float micPaPerCount(uint8_t sensor) {
  const AnalysisConfig cfg = makeAnalysisConfig(g_settings, sensor);
  return 20e-6f * powf(10.0f, cfg.micDbOffset / 20.0f) / MM_DBFS_REF_COUNTS;
}

} // namespace

// ============================================================== lifecycle ====
void Acquisition::begin(ADXL345* adxl, OnboardIMU* imu, PdmMic* pdm, ExtMic* xmic) {
  adxl_ = adxl;
  imu_ = imu;
  pdm_ = pdm;
  xmic_ = xmic;
  busy_ = done_ = false;
  armed_ = triggered_ = false;
  streamMask_ = 0;
  s_liveOn = false;
}

// ========================================================== block capture ====
bool Acquisition::start(const CaptureRequest& req) {
  if (busy_) return false;
  req_ = req;
  done_ = false;
  s_liveOn = false;                       // the capture takes the ADXL over
  s_adxlRun = s_imuRun = s_pdmRun = s_xmicRun = false;
  s_adxlUsed = s_imuUsed = s_pdmUsed = s_xmicUsed = false;
  adxlCount_ = imuCount_ = 0;

  memset(&data_, 0, sizeof(data_));
  data_.captureId = nextId_;
  data_.tStartMs = millis();

  const Settings& s = g_settings;
  float expectedS = 0.0f;                 // duration of the slowest sensor

  // Audio arena (Limits.h): the external mic has priority.  It starts first
  // and takes min(xmic.n, MM_AUDIO_XMIC_SHARE_N) at the start of the arena
  // when the PDM mic records too (min(xmic.n, all of it) otherwise); the PDM
  // mic gets min(pdm.n, the rest behind what the ext mic actually took) - so
  // a SAADC that refuses to start leaves the whole arena to the PDM mic.
  // Microphones before the accelerometers: they run autonomously (DMA /
  // ISR), and the PDM start-up transient is better spent while the
  // accelerometers are still being configured.
  const bool wantPdm = req.pdm && pdm_ != nullptr;
  const bool wantXmic = req.xmic && xmic_ != nullptr;
  uint32_t audioUsed = 0;                 // arena samples given to the ext mic
  if (wantXmic) {
    const uint32_t cap = wantPdm ? (uint32_t)MM_AUDIO_XMIC_SHARE_N : (uint32_t)MM_AUDIO_ARENA_N;
    s_xmicTarget = minU32(s.xmicN ? s.xmicN : (uint32_t)MM_AUDIO_XMIC_SHARE_N, cap);
    s_xmicBuf = s_audio;
    if (xmic_->startCapture(s_xmicBuf, s_xmicTarget, s.xmicRate, s.xmicGain)) {
      s_xmicRun = s_xmicUsed = true;
      s_xmicStartMs = millis();
      audioUsed = s_xmicTarget;
      const float fs = xmic_->sampleRate() > 0 ? xmic_->sampleRate() : (float)s.xmicRate;
      const float t = (float)s_xmicTarget / fs;
      if (t > expectedS) expectedS = t;
    }
  }
  if (wantPdm) {
    s_pdmTarget = minU32(s.pdmN ? s.pdmN : 4096u, (uint32_t)MM_AUDIO_ARENA_N - audioUsed);
    s_pdmBuf = s_audio + audioUsed;
    if (pdm_->startCapture(s_pdmBuf, s_pdmTarget, s.pdmRate, s.pdmGain)) {
      s_pdmRun = s_pdmUsed = true;
      const float fs = pdm_->sampleRate() > 0 ? pdm_->sampleRate() : (float)s.pdmRate;
      const float t = (float)s_pdmTarget / fs;
      if (t > expectedS) expectedS = t;
    }
  }
  if (req.imu && imu_ != nullptr && imu_->present()) {
    s_imuTarget = minU32(s.imuN ? s.imuN : 1024u, MM_IMU_MAX_N);
    if (s_imuTarget < 64) s_imuTarget = 64;
    s_imuFs = imu_->configure(s.imuOdr, s.imuRange, s.imuGyro != 0, s.imuMag != 0);
    imu_->clearOverruns();
    if (s_imuFs > 0 && imu_->start()) {
      s_imuRun = s_imuUsed = true;
      const float t = (float)s_imuTarget / s_imuFs;
      if (t > expectedS) expectedS = t;
    }
  }
  // ADXL last: its 32-entry FIFO is the tightest deadline of all.
  if (req.adxl && adxl_ != nullptr && adxl_->present()) {
    s_adxlTarget = minU32(s.adxlN ? s.adxlN : 2048u, MM_ACC_MAX_N);
    if (s_adxlTarget < 64) s_adxlTarget = 64;
    s_adxlFs = adxl_->configure(s.adxlOdr, s.adxlRange);
    adxl_->clearOverruns();
    if (s_adxlFs > 0 && adxl_->start()) {
      s_adxlRun = s_adxlUsed = true;
      const float t = (float)s_adxlTarget / s_adxlFs;
      if (t > expectedS) expectedS = t;
    }
  }

  if (!(s_adxlRun || s_imuRun || s_pdmRun || s_xmicRun)) return false;

  nextId_++;
  startMs_ = millis();
  timeoutMs_ = (uint32_t)(2000.0f * expectedS) + 500u;   // 2x expected + 500 ms
  busy_ = true;
  return true;
}

void Acquisition::service() {
  if (streaming()) {
    // ------------------------------------------------------------ stream --
    // Every streamed sensor on every call, the ADXL first: its 32-entry FIFO
    // is the tightest deadline (MM_LOOP_MAX_GAP_MS).  The IMU FIFO comes
    // next; the microphones fill their rings by ISR / DMA on their own.
    if (streamMask_ & sensorBit(SENSOR_ADXL)) {
      const int n = adxl_->readFifo(s_chunk, STREAM_VIB_FRAMES);
      if (n > 0) {
        const float lsb = adxl_->lsbToG();
        const int16_t* last = &s_chunk[(n - 1) * 3];
        const float raw[3] = { last[0] * lsb, last[1] * lsb, last[2] * lsb };
        calibratedG(raw, latest_);
        latestValid_ = true;
        if (sink_) sink_(SENSOR_ADXL, s_chunk, (uint16_t)n, 3, streamFs_[SENSOR_ADXL], s_streamScale[SENSOR_ADXL]);
      }
    }
    if (streamMask_ & sensorBit(SENSOR_IMU)) {
      const int n = imu_->readFifo(s_chunk, STREAM_VIB_FRAMES);
      if (n > 0 && sink_) sink_(SENSOR_IMU, s_chunk, (uint16_t)n, 3, streamFs_[SENSOR_IMU], s_streamScale[SENSOR_IMU]);
    }
    if (streamMask_ & sensorBit(SENSOR_PDM)) serviceAudioStream(SENSOR_PDM);
    if (streamMask_ & sensorBit(SENSOR_XMIC)) serviceAudioStream(SENSOR_XMIC);
    return;
  }

  if (armed_) {
    // --------------------------------------------------------- triggered --
    int16_t tmp[ADXL_FIFO_FRAMES * 3];
    const int n = adxl_->readFifo(tmp, ADXL_FIFO_FRAMES);
    for (int f = 0; f < n; f++) {
      const int16_t* fr = &tmp[f * 3];
      if (!triggered_) {
        const float v = (float)fr[s_trigAxis];
        bool fire = false;
        if (s_trigSettle > 0) {
          // seed the running mean (gravity projection + offset)
          s_trigMean = (s_trigSettle == TRIG_SETTLE_FRAMES) ? v : s_trigMean + (v - s_trigMean) * 0.0625f;
          s_trigSettle--;
        } else if (fabsf(v - s_trigMean) > s_trigCounts) {
          fire = true;
        } else {
          s_trigMean += (v - s_trigMean) * (1.0f / 256.0f);   // follow slow drift only
        }
        if (!fire) {
          memcpy(&s_ring[s_ringHead * 3], fr, 3 * sizeof(int16_t));
          s_ringHead = (uint16_t)((s_ringHead + 1) % PRE_RING_FRAMES);
          if (s_ringFill < PRE_RING_FRAMES) s_ringFill++;
          continue;
        }
        // Trigger: copy the newest s_trigPre frames of history, oldest first.
        triggered_ = true;
        adxl_->clearOverruns();
        const uint16_t pre = s_ringFill < s_trigPre ? s_ringFill : s_trigPre;
        uint16_t idx = (uint16_t)((s_ringHead + PRE_RING_FRAMES - pre) % PRE_RING_FRAMES);
        for (uint16_t k = 0; k < pre; k++) {
          memcpy(&s_adxlBuf[k * 3], &s_ring[idx * 3], 3 * sizeof(int16_t));
          idx = (uint16_t)((idx + 1) % PRE_RING_FRAMES);
        }
        adxlCount_ = pre;
      }
      if (adxlCount_ < s_trigTotal) {
        memcpy(&s_adxlBuf[adxlCount_ * 3], fr, 3 * sizeof(int16_t));
        adxlCount_++;
      }
    }
    if (n > 0) {
      const float lsb = adxl_->lsbToG();
      const int16_t* last = &tmp[(n - 1) * 3];
      const float raw[3] = { last[0] * lsb, last[1] * lsb, last[2] * lsb };
      calibratedG(raw, latest_);
      latestValid_ = true;
    }
    if (triggered_ && adxlCount_ >= s_trigTotal) {
      adxl_->stop();
      data_.adxl = s_adxlBuf;
      data_.adxlN = (uint16_t)s_trigTotal;
      data_.adxlFs = measuredFs(adxl_->odrHz(), s_adxlFs);
      data_.adxlLsbG = adxl_->lsbToG();
      data_.adxlClip = adxl_->fullScaleCounts();
      data_.adxlOverrun = adxl_->overruns() > 0;
      data_.sensorsMask = sensorBit(SENSOR_ADXL);
      armed_ = false;
      busy_ = false;
      done_ = true;
    }
    return;
  }

  if (!busy_) return;

  // ------------------------------------------------------------ block --------
  if (s_adxlRun) {
    const int n = adxl_->readFifo(&s_adxlBuf[adxlCount_ * 3], (int)(s_adxlTarget - adxlCount_));
    if (n > 0) {
      const float lsb = adxl_->lsbToG();
      const int16_t* last = &s_adxlBuf[(adxlCount_ + n - 1) * 3];
      const float raw[3] = { last[0] * lsb, last[1] * lsb, last[2] * lsb };
      calibratedG(raw, latest_);
      latestValid_ = true;
      adxlCount_ += (uint32_t)n;
    }
    if (adxlCount_ >= s_adxlTarget) {
      adxl_->stop();
      s_adxlRun = false;
    }
  }
  if (s_imuRun) {
    const int n = imu_->readFifo(&s_imuBuf[imuCount_ * 3], (int)(s_imuTarget - imuCount_));
    if (n > 0) imuCount_ += (uint32_t)n;
    if (imuCount_ >= s_imuTarget) {
      imu_->stop();
      s_imuRun = false;
    }
  }
  if (s_pdmRun && pdm_->done()) {
    pdm_->stop();                         // mic off until the next capture
    s_pdmRun = false;
  }
  if (s_xmicRun && xmic_->done()) s_xmicRun = false;   // done() finalises (x16 scaling) once

  const bool timedOut = (millis() - startMs_) > timeoutMs_;
  if (!(s_adxlRun || s_imuRun || s_pdmRun || s_xmicRun) || timedOut) {
    // ---- finish: publish what we have; incomplete records are truncated to
    //      a power of two and flagged (overrun = data gap / short record).
    //      The minimum lengths apply to such truncated records only: a
    //      complete record is published at whatever length was asked for
    //      (the self-test reads 128 IMU samples). ----
    uint8_t mask = 0;
    if (s_adxlUsed) {
      bool shortRec = false;
      uint32_t n = adxlCount_;
      if (s_adxlRun) { adxl_->stop(); s_adxlRun = false; shortRec = true; n = largestPow2(n); }
      if (shortRec ? n >= MIN_VIB_FRAMES : n > 0) {
        data_.adxl = s_adxlBuf;
        data_.adxlN = (uint16_t)n;
        data_.adxlFs = measuredFs(adxl_->odrHz(), s_adxlFs);
        data_.adxlLsbG = adxl_->lsbToG();
        data_.adxlClip = adxl_->fullScaleCounts();
        data_.adxlOverrun = shortRec || adxl_->overruns() > 0;
        mask |= sensorBit(SENSOR_ADXL);
      }
    }
    if (s_imuUsed) {
      bool shortRec = false;
      uint32_t n = imuCount_;
      if (s_imuRun) { imu_->stop(); s_imuRun = false; shortRec = true; n = largestPow2(n); }
      if (shortRec ? n >= MIN_VIB_FRAMES : n > 0) {
        data_.imu = s_imuBuf;
        data_.imuN = (uint16_t)n;
        data_.imuFs = measuredFs(imu_->odrHz(), s_imuFs);
        data_.imuLsbG = imu_->accelLsbToG();
        data_.imuClip = imu_->fullScaleCounts();
        data_.imuOverrun = shortRec || imu_->overruns() > 0;
        mask |= sensorBit(SENSOR_IMU);
      }
    }
    if (s_pdmUsed) {
      const bool shortRec = s_pdmRun;
      uint32_t n = s_pdmRun ? pdm_->count() : s_pdmTarget;
      if (s_pdmRun) { pdm_->stop(); s_pdmRun = false; }
      if (n > s_pdmTarget) n = s_pdmTarget;
      if (shortRec ? n >= MIN_AUDIO_SAMPLES : n > 0) {
        data_.pdm = s_pdmBuf;
        data_.pdmN = n;
        data_.pdmFs = pdm_->sampleRate();
        data_.pdmClipped = pdm_->clipped();
        mask |= sensorBit(SENSOR_PDM);
      }
    }
    if (s_xmicUsed) {
      // An unfinished SAADC record is unusable (not yet rescaled) -> dropped.
      if (s_xmicRun) { xmic_->abort(); s_xmicRun = false; }
      else {
        data_.xmic = s_xmicBuf;
        data_.xmicN = s_xmicTarget;
        data_.xmicFs = xmic_->sampleRate();
        data_.xmicFullScaleV = xmic_->fullScaleVolts();
        data_.xmicClipped = xmic_->clipped();
        mask |= sensorBit(SENSOR_XMIC);
      }
      data_.xmicPlugged = xmic_->lastPlugged();
    }
    data_.sensorsMask = mask;
    busy_ = false;
    done_ = true;
  }
}

void Acquisition::abort() {
  // Full reset: block capture, trigger, stream and live mode.
  const uint8_t st = streamMask_;
  if (adxl_ && adxl_->present() && (s_adxlRun || armed_ || s_liveOn || (st & sensorBit(SENSOR_ADXL)))) adxl_->stop();
  if (imu_ && imu_->present() && (s_imuRun || (st & sensorBit(SENSOR_IMU)))) imu_->stop();
  if (pdm_ && (s_pdmRun || (st & sensorBit(SENSOR_PDM)))) pdm_->stop();
  if (xmic_) {
    if (s_xmicRun) xmic_->abort();
    if (st & sensorBit(SENSOR_XMIC)) xmic_->stopStream();
  }
  s_adxlRun = s_imuRun = s_pdmRun = s_xmicRun = false;
  s_liveOn = false;
  armed_ = triggered_ = false;
  streamMask_ = 0;
  sink_ = nullptr;
  for (float& f : streamFs_) f = 0;
  busy_ = false;
  done_ = false;
}

float Acquisition::progress() const {
  if (armed_) return triggered_ && s_trigTotal ? (float)adxlCount_ / (float)s_trigTotal : 0.0f;
  if (!busy_) return done_ ? 1.0f : 0.0f;
  float p = 1.0f;
  if (s_adxlRun && s_adxlTarget) { const float q = (float)adxlCount_ / (float)s_adxlTarget; if (q < p) p = q; }
  if (s_imuRun && s_imuTarget) { const float q = (float)imuCount_ / (float)s_imuTarget; if (q < p) p = q; }
  if (s_pdmRun && s_pdmTarget) { const float q = (float)pdm_->count() / (float)s_pdmTarget; if (q < p) p = q; }
  if (s_xmicRun && s_xmicTarget) {
    // no sample counter for the SAADC DMA -> estimate from the elapsed time
    const float fs = xmic_->sampleRate() > 0 ? xmic_->sampleRate() : 32000.0f;
    const float q = (float)(millis() - s_xmicStartMs) * fs / (1000.0f * (float)s_xmicTarget);
    if (q < p) p = q;
  }
  if (p < 0) p = 0;
  return p > 0.99f ? 0.99f : p;
}

bool Acquisition::fifoActive() const {
  // The IMU counts too: on Rev1 the LSM9DS1's 32-slot FIFO overflows if a
  // full OLED frame plus the rest of the loop ever takes > 34 ms (Rev2's
  // BMI270 holds 2 KB, but one rule for both keeps it simple).  So does an
  // ext-mic stream: its SAADC ping-pong must be polled within one 1024-sample
  // buffer (32 ms at 32 kHz, 25.6 ms at 40 kHz) - less than a full TFT frame
  // (~37 ms) - or the stream restarts and loses samples (ExtMic.cpp).
  return (busy_ && (s_adxlRun || s_imuRun)) || armed_ ||
         (streamMask_ & (sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_IMU) | sensorBit(SENSOR_XMIC))) != 0;
}

// ============================================================ arena loan ====
void* Acquisition::borrowAudioArena(size_t bytes) {
  if (bytes > sizeof(s_audio) || s_pdmRun || s_xmicRun) return nullptr;
  data_.pdm = data_.xmic = nullptr;
  data_.pdmN = data_.xmicN = 0;
  data_.sensorsMask = (uint8_t)(data_.sensorsMask & ~(sensorBit(SENSOR_PDM) | sensorBit(SENSOR_XMIC)));
  return s_audio;
}

// ====================================================== triggered capture ====
bool Acquisition::startTriggered(uint8_t axis, float thresholdG, uint16_t preSamples, uint16_t total) {
  if (busy_ || adxl_ == nullptr || !adxl_->present() || axis > AXIS_Z) return false;
  if (total > MM_ACC_MAX_N) total = MM_ACC_MAX_N;
  if (total < 64) total = 64;
  uint16_t pre = preSamples;
  if (pre > PRE_RING_FRAMES) pre = PRE_RING_FRAMES;
  if (pre > total / 2) pre = total / 2;

  s_liveOn = false;
  s_adxlFs = adxl_->configure(g_settings.adxlOdr, g_settings.adxlRange);
  if (s_adxlFs <= 0) return false;
  const float lsb = adxl_->lsbToG();
  s_trigCounts = (thresholdG > 0 ? thresholdG : 0.3f) / (lsb > 0 ? lsb : 0.0039f);
  adxl_->clearOverruns();
  if (!adxl_->start()) return false;

  memset(&data_, 0, sizeof(data_));
  data_.captureId = nextId_++;
  data_.tStartMs = millis();
  s_trigAxis = axis;
  s_trigPre = pre;
  s_trigTotal = total;
  s_trigSettle = TRIG_SETTLE_FRAMES;
  s_trigMean = 0;
  s_ringHead = s_ringFill = 0;
  adxlCount_ = 0;
  s_adxlRun = s_imuRun = s_pdmRun = s_xmicRun = false;
  armed_ = true;
  triggered_ = false;
  done_ = false;
  busy_ = true;
  startMs_ = millis();
  return true;
}

// ========================================================== raw streaming ====
bool Acquisition::startStreams(uint8_t mask, StreamSink sink, uint8_t* failedSensor) {
  if (failedSensor) *failedSensor = 0xFF;
  if (busy_ || sink == nullptr || mask == 0 || (mask & ~STREAM_SENSOR_MASK)) return false;
  // Same order as start(): the microphones first (they run on their own, and
  // their start-up passes while the accelerometers are configured), the ADXL
  // last - its FIFO is the tightest deadline.
  static const uint8_t kOrder[SENSOR_XMIC + 1] = { SENSOR_XMIC, SENSOR_PDM, SENSOR_IMU, SENSOR_ADXL };
  uint8_t started = 0;
  for (uint8_t sensor : kOrder) {
    if (!(mask & sensorBit(sensor))) continue;
    if (!startStreamSensor(sensor)) {
      stopStreamSensors(started);          // all or nothing
      if (failedSensor) *failedSensor = sensor;
      return false;
    }
    started |= sensorBit(sensor);
  }
  streamMask_ = mask;
  sink_ = sink;
  done_ = false;
  busy_ = true;
  return true;
}

bool Acquisition::startStreamSensor(uint8_t sensor) {
  const Settings& s = g_settings;
  float fs = 0, scale = 1.0f;
  switch (sensor) {
    case SENSOR_ADXL:
      if (!adxl_ || !adxl_->present()) return false;
      s_liveOn = false;
      fs = adxl_->configure(s.adxlOdr, s.adxlRange);
      if (fs <= 0 || !adxl_->start()) return false;
      scale = adxl_->lsbToG();
      break;
    case SENSOR_IMU:
      if (!imu_ || !imu_->present()) return false;
      fs = imu_->configure(s.imuOdr, s.imuRange, s.imuGyro != 0, s.imuMag != 0);
      if (fs <= 0 || !imu_->start()) return false;
      scale = imu_->accelLsbToG();
      break;
    case SENSOR_PDM:
      if (!pdm_ || !pdm_->startStream(s.pdmRate, s.pdmGain)) return false;
      fs = pdm_->sampleRate();
      scale = micPaPerCount(SENSOR_PDM);
      break;
    case SENSOR_XMIC:
      if (!xmic_ || !xmic_->startStream(s.xmicRate, s.xmicGain)) return false;
      fs = xmic_->sampleRate();
      scale = 20e-6f * powf(10.0f, xmicDbOffset(g_settings, xmic_->fullScaleVolts()) / 20.0f) / MM_DBFS_REF_COUNTS;
      break;
    default:
      return false;
  }
  streamFs_[sensor] = fs;
  s_streamScale[sensor] = scale;
  return true;
}

// Stops the streams of `mask` (each one was started, so its driver exists).
void Acquisition::stopStreamSensors(uint8_t mask) {
  if (mask & sensorBit(SENSOR_ADXL)) adxl_->stop();
  if (mask & sensorBit(SENSOR_IMU)) imu_->stop();
  if (mask & sensorBit(SENSOR_PDM)) pdm_->stop();
  if (mask & sensorBit(SENSOR_XMIC)) xmic_->stopStream();
}

void Acquisition::stopStream() {
  if (!streaming()) return;
  stopStreamSensors(streamMask_);
  streamMask_ = 0;
  sink_ = nullptr;
  for (float& f : streamFs_) f = 0;
  busy_ = false;
}

// A mic stream: up to STREAM_AUDIO_READS chunks per call (catches up after a
// slow loop iteration), each handed to the sink before the next read.
void Acquisition::serviceAudioStream(uint8_t sensor) {
  for (uint8_t r = 0; r < STREAM_AUDIO_READS; r++) {
    const int n = (sensor == SENSOR_PDM) ? pdm_->readStream(s_chunk, STREAM_AUDIO_SAMPLES)
                                         : xmic_->readStream(s_chunk, STREAM_AUDIO_SAMPLES);
    if (n <= 0) break;
    if (sink_) sink_(sensor, s_chunk, (uint16_t)n, 1, streamFs_[sensor], s_streamScale[sensor]);
    if (n < (int)STREAM_AUDIO_SAMPLES) break;
  }
}

// ============================================================ live values ====
void Acquisition::pollLive() {
  if (busy_ || adxl_ == nullptr || !adxl_->present()) return;
  if (!g_settings.adxlEn) {               // disabled by the user: leave it alone
    if (s_liveOn) { adxl_->stop(); s_liveOn = false; }
    latestValid_ = false;
    return;
  }
  if (!s_liveOn) {
    // (Re)arm live mode; samples are there on the next call.
    if (adxl_->configure(LIVE_ODR_HZ, g_settings.adxlRange) > 0 && adxl_->start()) s_liveOn = true;
    return;
  }
  // Average everything queued since the last poll (~10 samples at 10 Hz):
  // a calmer bubble level than a single sample.
  int16_t tmp[ADXL_FIFO_FRAMES * 3];
  const int n = adxl_->readFifo(tmp, ADXL_FIFO_FRAMES);
  if (n <= 0) return;
  int32_t sum[3] = { 0, 0, 0 };
  for (int f = 0; f < n; f++)
    for (uint8_t a = 0; a < 3; a++) sum[a] += tmp[f * 3 + a];
  const float k = adxl_->lsbToG() / (float)n;
  const float raw[3] = { sum[0] * k, sum[1] * k, sum[2] * k };
  calibratedG(raw, latest_);
  latestValid_ = true;
}

void Acquisition::latestAccG(float out[3]) const {
  out[0] = latest_[0];
  out[1] = latest_[1];
  out[2] = latest_[2];
}

} // namespace mm
