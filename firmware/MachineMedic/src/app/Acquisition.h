// =============================================================================
//  MachineMedic - Acquisition.h
//  Synchronised multi-sensor captures, triggered (bump) capture and raw
//  streaming of one or several sensors.  Owns the capture buffers (static):
//     ADXL  int16[MM_ACC_MAX_N*3]     interleaved x,y,z
//     IMU   int16[MM_IMU_MAX_N*3]     interleaved x,y,z
//     AUDIO int16[MM_AUDIO_ARENA_N]   external mic first (<= MM_AUDIO_XMIC_SHARE_N
//                                     while the PDM mic records too), PDM mic after it
//  Non-blocking: start() then call service() every loop (<= MM_LOOP_MAX_GAP_MS
//  apart while busy - the ADXL FIFO holds only 10 ms at 3200 Hz).  PDM and the
//  external mic fill their buffers by DMA/ISR on their own.
//  Capture parameters are read from g_settings at start().
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "../config/BoardConfig.h"
#include "../core/Types.h"

namespace mm {

class ADXL345; class OnboardIMU; class PdmMic; class ExtMic;

struct CaptureRequest {
  bool adxl, imu, pdm, xmic;
};

struct CaptureData {          // valid after done(); pointers stay valid until next start()
  uint32_t captureId;
  uint32_t tStartMs;
  uint8_t  sensorsMask;       // sensorBit() of sensors actually captured
  const int16_t* adxl; uint16_t adxlN; float adxlFs; float adxlLsbG; int16_t adxlClip; bool adxlOverrun;
  const int16_t* imu;  uint16_t imuN;  float imuFs;  float imuLsbG;  int16_t imuClip;  bool imuOverrun;
  const int16_t* pdm;  uint32_t pdmN;  float pdmFs;  bool pdmClipped;
  const int16_t* xmic; uint32_t xmicN; float xmicFs; float xmicFullScaleV; bool xmicClipped; bool xmicPlugged;
};

// Raw stream sink: frames of `channels` interleaved int16 samples of `sensor`.
// While several sensors stream, each one arrives in calls of its own.
typedef void (*StreamSink)(uint8_t sensor, const int16_t* data, uint16_t frames,
                           uint8_t channels, float fs, float scale);

// The sensors that can be raw-streamed (sensorBit() mask): ADXL, IMU, PDM, XMIC.
static const uint8_t STREAM_SENSOR_MASK = (uint8_t)((1u << SENSOR_ADXL) | (1u << SENSOR_IMU) |
                                                    (1u << SENSOR_PDM) | (1u << SENSOR_XMIC));

class Acquisition {
public:
  void begin(ADXL345* adxl, OnboardIMU* imu, PdmMic* pdm, ExtMic* xmic);

  // ---- block capture ----
  bool start(const CaptureRequest& req);   // false if nothing to capture / busy
  void service();                          // drain FIFOs, poll DMA; cheap when idle
  bool busy() const { return busy_; }
  bool done() const { return done_; }      // stays true until start()/clearDone()
  void clearDone() { done_ = false; }
  void abort();
  float progress() const;                  // 0..1 (slowest sensor)
  // A polled sensor FIFO is filling: the ADXL345 (32 entries = 40 ms at
  // 800 Hz; block capture, armed bump trigger or stream), the onboard IMU
  // (LSM9DS1: 32 slots = 34 ms at 952 Hz) or the SAADC ping-pong of an
  // ext-mic stream (1024 samples = 32 ms at 32 kHz).  Every loop() pass must
  // then stay short, so the UI sends its frame one tile row per call instead
  // of a ~25-37 ms full send() (docs/architecture.md, "Execution model").
  bool fifoActive() const;
  const CaptureData& data() const { return data_; }

  // ---- scratch RAM for a task that records no audio (the bump test) ----
  // Lends the audio arena (MM_AUDIO_ARENA_N int16, word aligned) while no
  // microphone capture fills it; the last capture's audio is dropped from
  // data() first, so nothing reads a stale waveform over the borrowed bytes.
  // The next capture that records a mic takes the arena back: the borrower
  // must not start one (a bump test records the ADXL only).  nullptr if a
  // mic capture is running or `bytes` does not fit.
  void* borrowAudioArena(size_t bytes);

  // ---- triggered capture (bump test) on the ADXL primary axis ----
  // Arms the ADXL at the configured ODR; when |a - mean| on `axis` exceeds
  // thresholdG, keeps `preSamples` before the trigger and fills BUMP-length record.
  bool startTriggered(uint8_t axis, float thresholdG, uint16_t preSamples, uint16_t total);
  bool waitingForTrigger() const { return armed_ && !triggered_; }

  // ---- raw streaming ----
  // Any set of ADXL, IMU, PDM and XMIC (sensorBit() mask) streams at once;
  // service() hands every sensor's samples to the sink, the ADXL first.
  // All or nothing: when one sensor does not start, the ones already started
  // are stopped again and false is returned (*failedSensor names it).
  bool startStreams(uint8_t mask, StreamSink sink, uint8_t* failedSensor = nullptr);
  void stopStream();                       // every streamed sensor
  bool streaming() const { return streamMask_ != 0; }
  uint8_t streamMask() const { return streamMask_; }
  uint8_t streamCount() const {            // sensors streaming
    uint8_t n = 0;
    for (uint8_t m = streamMask_; m; m = (uint8_t)(m & (m - 1u))) n++;
    return n;
  }
  uint8_t streamSensor() const {           // the first (lowest id) streamed sensor, 0xFF if none
    for (uint8_t s = 0; s <= SENSOR_XMIC; s++) if (streamMask_ & sensorBit(s)) return s;
    return 0xFF;
  }
  float streamRate(uint8_t sensor) const { // its sample rate (Hz), 0 if it is not streamed
    return (sensor <= SENSOR_XMIC && (streamMask_ & sensorBit(sensor))) ? streamFs_[sensor] : 0.0f;
  }

  // ---- live values for UI (updated whenever samples flow, or by pollLive()) ----
  void pollLive();                         // when idle: single ADXL/IMU read (~10 Hz by App)
  void latestAccG(float out[3]) const;     // last ADXL sample in g (calibrated)
  bool latestValid() const { return latestValid_; }

private:
  ADXL345* adxl_ = nullptr; OnboardIMU* imu_ = nullptr; PdmMic* pdm_ = nullptr; ExtMic* xmic_ = nullptr;
  CaptureRequest req_ = {};
  CaptureData data_ = {};
  bool busy_ = false, done_ = false;
  uint32_t adxlCount_ = 0, imuCount_ = 0;
  uint32_t startMs_ = 0, timeoutMs_ = 0;
  uint32_t nextId_ = 1;
  // triggered
  bool armed_ = false, triggered_ = false;
  // streaming
  uint8_t streamMask_ = 0;                 // sensorBit()s being streamed (0 = none)
  StreamSink sink_ = nullptr;
  float streamFs_[SENSOR_XMIC + 1] = {0, 0, 0, 0};   // per SensorId while streamed
  float latest_[3] = {0, 0, 0};
  bool latestValid_ = false;
  bool startStreamSensor(uint8_t sensor);  // configure + start one sensor's stream
  void stopStreamSensors(uint8_t mask);
  void serviceAudioStream(uint8_t sensor); // drain a mic stream into the sink
};

extern Acquisition g_acq;

} // namespace mm
