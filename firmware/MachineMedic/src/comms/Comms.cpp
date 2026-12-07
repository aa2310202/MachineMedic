// =============================================================================
//  MachineMedic - Comms.cpp
//  The comms core: Link output helpers (framing, text, line assembly), the
//  per-link session state, the deferred result publisher ("jobs"), the raw
//  stream router and mm::logf().
//
//  Pacing model (see docs/architecture.md "Capture deadline")
//   * poll() runs once per loop().  While a capture or a raw stream runs
//     (realtime()) every link gets at most one deferred frame per poll and the
//     transports drain only a small budget, so g_acq.service() keeps its
//     5 ms deadline.
//   * publishResults() runs between captures: it restarts the jobs of every
//     binary link with the new results and pushes as much as it can at once
//     (USB: up to cc::USB_PUBLISH_FLUSH_US of blocking drain), because the
//     capture buffers that waveforms are read from are reused by the next
//     capture.
//   * Command replies need room: a complete line is executed only once its
//     link can take a full-size frame, so a reply is never silently cut.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "CommsInternal.h"
#include "Links.h"
#include "Protocol.h"
#include "../core/Log.h"
#include "../core/Settings.h"
#include "../core/Storage.h"
#include "../app/App.h"
#include "../app/Acquisition.h"
#include "../analysis/SpectrumStore.h"
#include "../analysis/AnalysisConfig.h"
#include "../analysis/AcousticAnalyzer.h"
#include "../analysis/Diagnosis.h"
#include "../drivers/Power.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <math.h>

namespace mm {

Comms g_comms;

namespace {

LinkState s_state[LINK_COUNT];
alignas(4) char s_scratch[cc::SCRATCH_BYTES];
JsonWriter s_json(s_scratch, sizeof s_scratch);

uint8_t s_powerAction = PA_NONE;
uint32_t s_powerAtMs = 0;
bool s_saveDeferred = false;
bool s_logClearDeferred = false;
bool s_applyPending = false;
uint16_t s_applyExtra = 0;          // apply flags not tracked by the setters (defaults)
const Link* s_eventSkip = nullptr;  // publishEvent(): link that must not get this event

const char* const kSensorKeys[SENSOR_COUNT] = { "adxl", "imu", "pdm", "xmic", "env", "batt" };
const char* const kSlotKeys[SLOT_COUNT] = {
  "adxl_x", "adxl_y", "adxl_z", "adxl_env", "imu_x", "imu_y", "imu_z",
  "pdm", "pdm_env", "xmic", "xmic_env"
};
const char* const kSeverityKeys[4] = { "info", "watch", "warning", "alarm" };
const char* const kSpeedSrcKeys[4] = { "none", "manual", "auto", "acoustic" };

inline uint32_t msSince(uint32_t t) { return (uint32_t)(millis() - t); }

inline uint8_t lowestBit(uint32_t m) {
  uint8_t i = 0;
  while (!(m & 1u)) { m >>= 1; ++i; }
  return i;
}

inline int16_t clamp16(float v) {
  if (!(v == v)) return 0;
  if (v > 32767.0f) return 32767;
  if (v < -32767.0f) return -32767;
  return (int16_t)lrintf(v);
}

void eventHook(const char* json) { g_comms.publishEvent(json); }

// ------------------------------------------------------- waveform source ---
struct WaveSrc {
  const int16_t* p;       // first sample of the channel
  uint32_t n;             // samples
  uint8_t stride;         // int16 per frame (3 accel, 1 audio)
  uint8_t source, axis;
  float fs;               // capture rate
  float unit;             // physical units per raw count (g or Pa)
  float off, gain;        // calibration: value = (raw * unit - off) * gain
};

// Pa per int16 count of a microphone capture: 0 dBFS (MM_DBFS_REF_COUNTS RMS)
// corresponds to micDbOffset dB SPL - the same rule as AcousticAnalyzer.
float micPaPerCount(uint8_t sensor) {
  const AnalysisConfig c = makeAnalysisConfig(g_settings, sensor);
  float off = c.micDbOffset;
  if (!(off == off)) off = 120.0f;
  return 20e-6f * powf(10.0f, off / 20.0f) / MM_DBFS_REF_COUNTS;
}

bool waveSource(uint8_t ch, WaveSrc& ws) {
  if (ch >= WAVE_CHANNELS) return false;
  const CaptureData& d = g_acq.data();
  if (d.captureId == 0) return false;
  uint8_t src, axis;
  waveChannelInfo(ch, src, axis);
  ws.source = src;
  ws.axis = axis;
  ws.off = 0.0f;
  ws.gain = 1.0f;
  if (!(d.sensorsMask & sensorBit(src))) return false;
  switch (src) {
    case SENSOR_ADXL:
      if (!d.adxl || !d.adxlN) return false;
      ws.p = d.adxl + axis; ws.n = d.adxlN; ws.stride = 3; ws.fs = d.adxlFs; ws.unit = d.adxlLsbG;
      ws.off = g_settings.cal.adxlOffset[axis]; ws.gain = g_settings.cal.adxlGain[axis];
      break;
    case SENSOR_IMU:
      if (!d.imu || !d.imuN) return false;
      ws.p = d.imu + axis; ws.n = d.imuN; ws.stride = 3; ws.fs = d.imuFs; ws.unit = d.imuLsbG;
      ws.off = g_settings.cal.imuOffset[axis]; ws.gain = g_settings.cal.imuGain[axis];
      break;
    case SENSOR_PDM:
      if (!d.pdm || !d.pdmN) return false;
      ws.p = d.pdm; ws.n = d.pdmN; ws.stride = 1; ws.fs = d.pdmFs; ws.unit = micPaPerCount(SENSOR_PDM);
      break;
    case SENSOR_XMIC:
      if (!d.xmic || !d.xmicN) return false;
      ws.p = d.xmic; ws.n = d.xmicN; ws.stride = 1; ws.fs = d.xmicFs; ws.unit = micPaPerCount(SENSOR_XMIC);
      break;
    default:
      return false;
  }
  if (!(ws.gain > 0.0f)) ws.gain = 1.0f;
  return ws.fs > 0.0f && ws.unit > 0.0f;
}

// Decimated (averaged) physical value of output sample k.
inline float waveValue(const WaveSrc& ws, uint32_t k, uint8_t decim) {
  const int16_t* p = ws.p + (size_t)k * decim * ws.stride;
  int32_t sum = 0;
  for (uint8_t j = 0; j < decim; ++j) sum += p[(size_t)j * ws.stride];
  return ((float)sum / (float)decim * ws.unit - ws.off) * ws.gain;
}

bool startWave(Link& l, LinkState& st, uint8_t ch) {
  WaveSrc ws;
  if (!waveSource(ch, ws)) return false;
  const uint16_t maxPts = st.wavePts[ch];
  uint32_t decim = 1;
  if (maxPts && ws.n > maxPts) decim = (ws.n + maxPts - 1u) / maxPts;
  if (decim > 255u) decim = 255u;
  uint32_t total = ws.n / decim;
  if (maxPts && total > maxPts) total = maxPts;
  if (total > 65535u) total = 65535u;              // WaveformHeader.totalCount is u16
  if (!total) return false;
  // Scale from the largest |value| (an average never exceeds it): the int16
  // samples then use the full range regardless of sensor range / gain.
  float peak = 0.0f;
  for (uint32_t i = 0; i < total * decim; ++i) {
    const float v = fabsf(((float)ws.p[(size_t)i * ws.stride] * ws.unit - ws.off) * ws.gain);
    if (v > peak) peak = v;
  }
  WaveTask& w = st.wave;
  w.active = true;
  w.text = !l.binary;
  w.channel = ch;
  w.decim = (uint8_t)decim;
  w.captureId = g_acq.data().captureId;
  w.total = total;
  w.next = 0;
  w.scale = peak > 0.0f ? peak / 32000.0f : ws.unit;
  return true;
}

int waveFrameChunk(Link& l, LinkState& st) {
  WaveTask& w = st.wave;
  WaveSrc ws;
  if (!waveSource(w.channel, ws)) { w.active = false; return 0; }
  const uint16_t chunk = isBle(l) ? cc::WAVE_CHUNK_BLE : cc::WAVE_CHUNK_USB;
  uint32_t count = w.total - w.next;
  if (count > chunk) count = chunk;
  const size_t bytes = count * 2u;
  if (!roomForBulk(l, bytes + sizeof(proto::WaveformHeader) + 8u)) return -1;
  int16_t* out = reinterpret_cast<int16_t*>(scratch());
  const float inv = 1.0f / w.scale;
  for (uint32_t i = 0; i < count; ++i) out[i] = clamp16(waveValue(ws, w.next + i, w.decim) * inv);
  proto::WaveformHeader h;
  h.source = ws.source;
  h.axis = ws.stride == 1 ? (uint8_t)AXIS_NONE : ws.axis;
  h.decimation = w.decim;
  h.reserved = 0;
  h.captureId = w.captureId;
  h.fs = ws.fs / (float)w.decim;
  h.scale = w.scale;
  h.startIndex = w.next;
  h.count = (uint16_t)count;
  h.totalCount = (uint16_t)w.total;
  l.sendFrame2(proto::F_WAVEFORM, reinterpret_cast<const uint8_t*>(&h), sizeof h,
               reinterpret_cast<const uint8_t*>(out), (uint16_t)bytes);
  w.next += count;
  if (w.next >= w.total) w.active = false;
  return 1;
}

// Text mode: "wave" prints the samples as lines of 16 values (copy/paste).
int waveTextChunk(Link& l, LinkState& st) {
  WaveTask& w = st.wave;
  WaveSrc ws;
  if (!waveSource(w.channel, ws)) { w.active = false; return 0; }
  if (w.next == 0) {
    TextLine t;
    t.s("# wave ").s(sensorKey(ws.source));
    if (ws.stride != 1) t.c(' ').s(axisKey(ws.axis));
    t.s(": ").u(w.total).s(" points @ ").g(ws.fs / (float)w.decim, 1).s(" Hz, ")
     .s(ws.source <= SENSOR_IMU ? "g" : "Pa").nl();
    if (!printLine(l, t.str())) return -1;
  }
  TextLine t;
  const uint32_t end = (w.next + 16u < w.total) ? w.next + 16u : w.total;
  for (uint32_t k = w.next; k < end; ++k) {
    if (k != w.next) t.c(',');
    t.g(waveValue(ws, k, w.decim), 5);
  }
  t.nl();
  if (!printLine(l, t.str())) return -1;
  w.next = end;
  if (w.next >= w.total) w.active = false;
  return 1;
}

int pumpWave(Link& l, LinkState& st) {
  for (;;) {
    WaveTask& w = st.wave;
    if (!w.active) {
      if (!st.pendWave) return 0;
      const uint8_t ch = lowestBit(st.pendWave);
      st.pendWave &= (uint8_t)~(1u << ch);
      if (!startWave(l, st, ch)) continue;
    }
    // The next capture reuses the buffer: what is not out by then is dropped.
    if (!waveDataValid(w.captureId)) { w.active = false; st.pendWave = 0; return 0; }
    return w.text ? waveTextChunk(l, st) : waveFrameChunk(l, st);
  }
}

// ------------------------------------------------------------- spectra ---
int pumpSpectrum(Link& l, LinkState& st) {
  for (;;) {
    if (st.specSlot == 0xFF) {
      if (!st.pendSpec) return 0;
      const uint8_t s = lowestBit(st.pendSpec);
      st.pendSpec &= (uint16_t)~(1u << s);
      const SpectrumView v = g_spectra.view(s);
      if (!v.valid || !v.nbins || !v.cdb) continue;
      st.specSlot = s;
      st.specBin = 0;
      st.specCid = v.captureId;
    }
    const SpectrumView v = g_spectra.view(st.specSlot);
    if (!v.valid || !v.nbins || !v.cdb) { st.specSlot = 0xFF; continue; }
    if (v.captureId != st.specCid) {               // replaced mid-transfer: restart with the new data
      st.specCid = v.captureId;
      st.specBin = 0;
    }
    if (st.specBin >= v.nbins) { st.specSlot = 0xFF; continue; }
    const uint16_t chunk = isBle(l) ? cc::SPEC_CHUNK_BLE : cc::SPEC_CHUNK_USB;
    uint16_t count = (uint16_t)(v.nbins - st.specBin);
    if (count > chunk) count = chunk;
    if (!roomForBulk(l, (size_t)count * 2u + sizeof(proto::SpectrumHeader) + 8u)) return -1;
    proto::SpectrumHeader h;
    h.slot = st.specSlot;
    h.source = v.source;
    h.axis = v.axis;
    h.kind = v.kind;
    h.captureId = v.captureId;
    h.df = v.df;
    h.speedHz = v.speedHz;
    h.totalBins = v.nbins;
    h.startBin = st.specBin;
    h.count = count;
    h.averages = v.averages;
    h.reserved = 0;
    l.sendFrame2(proto::F_SPECTRUM, reinterpret_cast<const uint8_t*>(&h), sizeof h,
                 reinterpret_cast<const uint8_t*>(v.cdb + st.specBin), (uint16_t)(count * 2u));
    st.specBin = (uint16_t)(st.specBin + count);
    if (st.specBin >= v.nbins) st.specSlot = 0xFF;
    return 1;
  }
}

// --------------------------------------------------------------- trend ---
void trendTextLine(TextLine& t, uint16_t idx, const LogRecord& r) {
  t.u(idx).c(',').u(r.time).c(',').u(r.profile + 1u).c(',').u(r.point).c(',').u(r.flags).c(',').u(r.level).c(',');
  t.g(r.velRms_x100 / 100.0f, 2).c(',').g(r.accRms_x1000 / 1000.0f, 3).c(',').g(r.accPeak_x1000 / 1000.0f, 3).c(',');
  t.g(r.kurt_x100 / 100.0f, 2).c(',').g(r.crest_x100 / 100.0f, 2).c(',').u(r.rpm).c(',');
  t.g(r.amp1x_x100 / 100.0f, 2).c(',').g(r.amp2x_x100 / 100.0f, 2).c(',');
  const char* fk = r.topFault < FAULT_COUNT ? faultKey(r.topFault) : nullptr;
  t.s(fk ? fk : "?").c(',').u(r.topConf).c(',');
  if (r.micDbA_x10 != 0xFFFF) t.g(r.micDbA_x10 / 10.0f, 1);
  t.c(',');
  if (r.temp_x100 != INT16_MIN) t.g(r.temp_x100 / 100.0f, 2);
  t.c(',');
  if (r.health != 0xFF) t.u(r.health);              // 0xFF: no diagnosis (Automatic Diagnostic off)
  t.c(',');
  if (r.anomaly_x10 != 0xFF) t.g(r.anomaly_x10 / 10.0f, 1);
  t.nl();
}

int pumpTrend(Link& l, LinkState& st) {
  const uint16_t total = storage::logCount();
  if (!st.trendLeft || st.trendNext >= total) { st.trendActive = false; st.trendLeft = 0; return 0; }
  if (st.trendText) {
    LogRecord r;
    // storage::logRead() fails for a slot torn by a power loss during its
    // write (Storage.h): skip that one record instead of ending the transfer.
    while (!storage::logRead(st.trendNext, r)) {
      ++st.trendNext;
      if (!--st.trendLeft || st.trendNext >= total) { st.trendActive = false; st.trendLeft = 0; return 0; }
    }
    TextLine t;
    trendTextLine(t, st.trendNext, r);
    if (!printLine(l, t.str())) return -1;
    ++st.trendNext;
    if (!--st.trendLeft) st.trendActive = false;
    return 1;
  }
  const uint16_t chunk = isBle(l) ? cc::TREND_CHUNK_BLE : cc::TREND_CHUNK_USB;
  uint16_t n = st.trendLeft;
  if (n > chunk) n = chunk;
  if (n > total - st.trendNext) n = (uint16_t)(total - st.trendNext);
  if (!roomForBulk(l, sizeof(proto::TrendHeader) + (size_t)n * sizeof(LogRecord) + 8u)) return -1;
  uint8_t* p = reinterpret_cast<uint8_t*>(scratch());
  uint16_t got = 0;
  bool torn = false;
  for (uint16_t i = 0; i < n; ++i) {
    LogRecord r;
    // A slot torn by a power loss during its write reads as false: the frame
    // (consecutive records from h.start) ends before it and the slot is skipped.
    if (!storage::logRead((uint16_t)(st.trendNext + i), r)) { torn = true; break; }
    memcpy(p + sizeof(proto::TrendHeader) + (size_t)got * sizeof(LogRecord), &r, sizeof r);
    ++got;
  }
  if (got) {
    proto::TrendHeader h;
    h.total = total;
    h.start = st.trendNext;
    h.count = got;
    h.recordSize = (uint16_t)sizeof(LogRecord);
    memcpy(p, &h, sizeof h);
    l.sendFrame(proto::F_TREND, p, (uint16_t)(sizeof h + (size_t)got * sizeof(LogRecord)));
    st.trendNext = (uint16_t)(st.trendNext + got);
    st.trendLeft = (uint16_t)(st.trendLeft - got);
  }
  if (torn) {                                      // torn index < n <= trendLeft
    ++st.trendNext;
    --st.trendLeft;
  }
  if (!st.trendLeft || st.trendNext >= total) { st.trendActive = false; st.trendLeft = 0; }
  return 1;
}

// One deferred frame: 1 = sent, 0 = nothing to do, -1 = no room now.
// Order: DIAG first (small, most important), then waveforms (their source
// buffer is volatile), FEATURES, spectra, trend log.
int pumpOne(Link& l, LinkState& st) {
  if (st.pendDiag) {
    if (!trySendDiag(l)) return -1;
    st.pendDiag = false;
    return 1;
  }
  if (st.wave.active || st.pendWave) {
    const int r = pumpWave(l, st);
    if (r) return r;
  }
  while (st.pendFeat) {
    const uint8_t s = lowestBit(st.pendFeat);
    if (!resultValid(s)) { st.pendFeat &= (uint8_t)~(1u << s); continue; }
    if (!trySendFeatures(l, s)) return -1;
    st.pendFeat &= (uint8_t)~(1u << s);
    return 1;
  }
  if (st.specSlot != 0xFF || st.pendSpec) {
    const int r = pumpSpectrum(l, st);
    if (r) return r;
  }
  if (st.trendActive) return pumpTrend(l, st);
  return 0;
}

bool jobsPending(const LinkState& st) {
  return st.pendDiag || st.pendFeat || st.pendSpec || st.specSlot != 0xFF ||
         st.pendWave || st.wave.active || st.trendActive;
}

// ------------------------------------------------------------- streaming ---
// Several sensors may stream on one link at once (StreamState: mask, count k).
// Each one has its own decimator, chunk counter and part of the staging space;
// on BLE they share the raw budget (each is averaged to fit budget / k).
inline uint8_t maskCount(uint8_t m) {
  uint8_t n = 0;
  for (; m; m = (uint8_t)(m & (m - 1u))) ++n;
  return n;
}

uint16_t streamDecimation(const Link& l, uint8_t mode, float fs, uint8_t channels, uint8_t count) {
  float d = 1.0f;
  if (mode == SM_PLOT) d = fs / (float)cc::PLOT_MAX_HZ;
  else if (mode == SM_CSV) d = fs / (float)(isBle(l) ? cc::TEXT_CSV_MAX_HZ_BLE : cc::TEXT_CSV_MAX_HZ_USB);
  else if (isBle(l)) d = fs * (float)channels * 2.0f / ((float)cc::BLE_RAW_BUDGET_BPS / (float)(count ? count : 1u));
  if (!(d > 1.0f)) return 1;
  if (d > 65535.0f) return 65535;
  uint16_t r = (uint16_t)d;
  if ((float)r < d) ++r;                           // ceil
  return r;
}

// int16 of the link's staging space that each of `count` streamed sensors gets.
uint16_t stagePart(const Link& l, uint8_t count) {
  const uint16_t cap = isBle(l) ? cc::BLE_STAGE_SAMPLES : cc::USB_STAGE_SAMPLES;
  return count ? (uint16_t)(cap / count) : 0;
}

void flushStage(Link& l, StreamState& ss, uint8_t sensor) {
  SensorStream& s = ss.sub[sensor];
  if (!s.stageFrames) return;
  proto::RawHeader h;
  h.sensor = sensor;
  h.channels = s.channels;
  h.frames = s.stageFrames;
  h.seq = s.chunkSeq++;                            // per sensor; also counts dropped chunks: gaps are visible
  h.fs = s.fsIn / (float)s.decim;
  h.scale = s.scale;
  const size_t bytes = (size_t)s.stageFrames * s.channels * 2u;
  if (roomForStream(l, bytes + sizeof h + 8u)) {
    l.sendFrame2(proto::F_RAW, reinterpret_cast<const uint8_t*>(&h), sizeof h,
                 reinterpret_cast<const uint8_t*>(&ss.stage[s.stageOff]), (uint16_t)bytes);
  } else {
    ++ss.dropped;
  }
  s.stageFrames = 0;
}

// Every streamed sensor's partly filled chunk, in protocol order.
void flushStages(Link& l, StreamState& ss) {
  for (uint8_t s = 0; s <= SENSOR_XMIC; ++s)
    if (ss.mask & sensorBit(s)) flushStage(l, ss, s);
}

// `channels` is 1..3 (Comms::streamSink() clamps it).
void configureStream(Link& l, StreamState& ss, uint8_t sensor, float fs, uint8_t channels, float scale) {
  SensorStream& s = ss.sub[sensor];
  s.fsIn = fs;
  s.channels = channels;
  s.scale = scale;
  s.decim = streamDecimation(l, ss.mode, fs, s.channels, ss.count);
  s.phase = 0;
  for (float& a : s.acc) a = 0.0f;
  s.mn = 1e30f;
  s.mx = -1e30f;
  // its part of the stage: stage/k int16, placed by its rank among the streamed sensors
  const uint16_t part = stagePart(l, ss.count);
  s.stageOff = (uint16_t)(maskCount((uint8_t)(ss.mask & (sensorBit(sensor) - 1u))) * part);
  s.stageCap = (uint16_t)(part / s.channels);      // frames
  s.stageFrames = 0;
  s.configured = true;
  if (ss.mode == SM_CSV) {
    TextLine t;
    t.s("# stream ").s(sensorKey(sensor)).s(" ").g(fs / (float)s.decim, 2).s(" Hz");
    if (s.decim > 1) t.s(" (1/").u(s.decim).s(" averaged)");
    t.s(", columns ").s(s.channels == 1 ? "s" : "x,y,z").s(sensor <= SENSOR_IMU ? " [g]" : " [scaled]").nl();
    printLine(l, t.str());
  }
}

// Text output of one decimated frame (CSV or Serial Plotter: one sensor)
void emitTextFrame(Link& l, StreamState& ss, uint8_t sensor, const float* v) {
  if (l.lineReady) { ++ss.dropped; return; }      // a waiting command needs the room (see roomForStream)
  const SensorStream& s = ss.sub[sensor];
  TextLine t;
  if (ss.mode == SM_PLOT) {
    static const char* const kLbl[3] = { "x:", "y:", "z:" };
    if (s.channels == 1) {
      t.s("min:").g(s.mn * s.scale, 5).s(" max:").g(s.mx * s.scale, 5);
    } else {
      for (uint8_t c = 0; c < s.channels; ++c) {
        if (c) t.c(' ');
        t.s(kLbl[c]).g(v[c] * s.scale, 4);
      }
    }
  } else {
    for (uint8_t c = 0; c < s.channels; ++c) {
      if (c) t.c(',');
      t.g(v[c] * s.scale, sensor <= SENSOR_IMU ? 4 : 5);
    }
  }
  t.nl();
  if (!printLine(l, t.str())) ++ss.dropped;
}

void feedStream(Link& l, StreamState& ss, uint8_t sensor, const int16_t* data, uint16_t frames, uint8_t inChannels) {
  SensorStream& s = ss.sub[sensor];
  const uint8_t ch = s.channels;
  const uint16_t cap = s.stageCap;
  if (!cap) return;
  int16_t* const stage = &ss.stage[s.stageOff];
  for (uint16_t f = 0; f < frames; ++f) {
    const int16_t* in = data + (size_t)f * inChannels;
    if (s.decim == 1 && ss.mode == SM_RAW) {       // full rate: copy straight into the stage
      if (!s.stageFrames) s.stageStartMs = millis();
      memcpy(&stage[(size_t)s.stageFrames * ch], in, (size_t)ch * 2u);
      if (++s.stageFrames >= cap) flushStage(l, ss, sensor);
      continue;
    }
    for (uint8_t c = 0; c < ch; ++c) s.acc[c] += (float)in[c];
    if (ch == 1) {
      if (in[0] < s.mn) s.mn = in[0];
      if (in[0] > s.mx) s.mx = in[0];
    }
    if (++s.phase < s.decim) continue;
    float avg[3];
    const float inv = 1.0f / (float)s.phase;
    for (uint8_t c = 0; c < ch; ++c) { avg[c] = s.acc[c] * inv; s.acc[c] = 0.0f; }
    s.phase = 0;
    if (ss.mode == SM_RAW) {
      if (!s.stageFrames) s.stageStartMs = millis();
      int16_t* o = &stage[(size_t)s.stageFrames * ch];
      for (uint8_t c = 0; c < ch; ++c) o[c] = clamp16(avg[c]);
      if (++s.stageFrames >= cap) flushStage(l, ss, sensor);
    } else {
      emitTextFrame(l, ss, sensor, avg);
    }
    s.mn = 1e30f;
    s.mx = -1e30f;
  }
}

// ------------------------------------------------------- deferred flash ---
void runDeferredFlash() {
  if (s_saveDeferred) {
    s_saveDeferred = false;
    if (storage::available() && storage::saveSettings(g_settings)) settingsClearDirty();
  }
  if (s_logClearDeferred) {
    s_logClearDeferred = false;
    storage::logClear();
  }
}

void runPowerAction() {
  const uint8_t a = s_powerAction;
  s_powerAction = PA_NONE;
  usbLink().flushFor(50000);
  if (settingsDirty() && storage::available()) {
    if (storage::saveSettings(g_settings)) settingsClearDirty();
  }
  switch (a) {
    case PA_REBOOT: Power::reboot();
    case PA_DFU:    Power::rebootToBootloader();
    case PA_SLEEP:  g_app.sleepNow();
    default: break;
  }
}

void executeLine(Link& l) {
  LinkState& st = linkState(l);
  if (st.lineTooLong) {
    st.lineTooLong = false;
    if (l.binary) {
      JsonWriter& w = scratchJson();
      w.beginObject().kv("re", "error").kvb("ok", false).kv("err", "line too long (max 190)").endObject();
      sendJsonFrame(l, proto::F_JSON, w);
    } else {
      printLine(l, "ERR line too long (max 190 characters)\n");
    }
  } else {
    executeCommand(l, l.lineBuf);
  }
  l.lineLen = 0;
  l.lineBuf[0] = '\0';
  l.requestId = -1;
  l.lineReady = false;
}

// Room a link must have before a command runs: one maximum-size frame (the
// paginated schema / get-all replies are just under 4 KB).
size_t commandRoom(Link& l) {
  const size_t need = (size_t)proto::MAX_PAYLOAD + 8u + 64u;
  const size_t cap = linkCapacity(l);
  return cap > need + 256u ? need : cap / 2u;
}

} // namespace

// ============================================================ Link =========
bool Link::sendFrame(uint8_t type, const uint8_t* payload, uint16_t len) {
  return sendFrame2(type, payload, len, nullptr, 0);
}

bool Link::sendFrame2(uint8_t type, const uint8_t* hdr, uint16_t hlen, const uint8_t* body, uint16_t blen) {
  const uint32_t len = (uint32_t)hlen + blen;
  if (len > proto::MAX_PAYLOAD || (hlen && !hdr) || (blen && !body)) return false;
  if (txFree() < len + proto::HEADER_LEN + proto::TRAILER_LEN) {
    ++linkState(*this).framesDropped;
    return false;
  }
  const uint8_t h[proto::HEADER_LEN] = { proto::SOF1, proto::SOF2, type, seq,
                                         (uint8_t)(len & 0xFFu), (uint8_t)(len >> 8) };
  uint16_t crc = proto::crc16(h + 2, 4);
  if (hlen) crc = proto::crc16(hdr, hlen, crc);
  if (blen) crc = proto::crc16(body, blen, crc);
  const uint8_t t[proto::TRAILER_LEN] = { (uint8_t)(crc & 0xFFu), (uint8_t)(crc >> 8) };
  // txFree() was checked above and nothing else runs in between: all fit.
  write(h, sizeof h);
  if (hlen) write(hdr, hlen);
  if (blen) write(body, blen);
  write(t, sizeof t);
  ++seq;
  return true;
}

void Link::print(const char* s) {
  if (!s || !*s) return;
  const size_t n = strlen(s);
  if (binary) {                                    // console output -> TEXT frames
    size_t off = 0;
    while (off < n) {
      size_t k = n - off;
      if (k > 1024u) k = 1024u;
      if (!sendFrame(proto::F_TEXT, reinterpret_cast<const uint8_t*>(s) + off, (uint16_t)k)) return;
      off += k;
    }
    return;
  }
  if (txFree() < n) {                              // never cut a line in half
    ++linkState(*this).framesDropped;
    return;
  }
  write(reinterpret_cast<const uint8_t*>(s), n);
}

void Link::printf(const char* fmt, ...) {
  char buf[256];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof buf, fmt, ap);
  va_end(ap);
  print(buf);
}

void Link::sendJson(uint8_t type, const char* json) {
  if (!json) return;
  const size_t n = strlen(json);
  if (binary) {
    if (n <= proto::MAX_PAYLOAD) sendFrame(type, reinterpret_cast<const uint8_t*>(json), (uint16_t)n);
    return;
  }
  if (txFree() < n + 1u) return;                   // text mode: the JSON as one line
  write(reinterpret_cast<const uint8_t*>(json), n);
  write(reinterpret_cast<const uint8_t*>("\n"), 1);
}

void Link::feed(uint8_t c) {
  if (lineReady) return;                           // caller stops feeding until executed
  LinkState& st = linkState(*this);
  if (c == '\r' || c == 0) return;
  if (c == '\n') {
    if (st.rxOverflow) {                           // end of an over-long line: report it
      st.rxOverflow = false;
      st.lineTooLong = true;
      lineLen = 0;
      lineBuf[0] = '\0';
      lineReady = true;
      return;
    }
    lineBuf[lineLen] = '\0';
    if (lineLen) lineReady = true;                 // empty lines are ignored
    return;
  }
  if (st.rxOverflow) return;
  if (lineLen >= MAX_LINE) {
    st.rxOverflow = true;
    lineLen = 0;
    return;
  }
  if (c == '\t') c = ' ';
  if (c < 0x20) return;
  lineBuf[lineLen++] = (char)c;
}

// ======================================================= link registry =====
uint8_t linkIndex(const Link& l) {
  return (&l == static_cast<const Link*>(&bleLink())) ? LINK_BLE : LINK_USB;
}
LinkState& linkState(const Link& l) { return s_state[linkIndex(l)]; }
Link* linkAt(uint8_t index) {
  if (index == LINK_USB) return &usbLink();
  if (index == LINK_BLE) return g_comms.bleReady() ? static_cast<Link*>(&bleLink()) : nullptr;
  return nullptr;
}
bool isBle(const Link& l) { return linkIndex(l) == LINK_BLE; }
size_t linkPending(Link& l) { return isBle(l) ? bleLink().txPending() : usbLink().txPending(); }
size_t linkCapacity(Link& l) { return isBle(l) ? bleLink().txCapacity() : usbLink().txCapacity(); }

bool realtime() { return g_acq.busy() || g_acq.streaming(); }

void commsSessionReset(Link& l) {
  linkStopStream(l);
  cancelJobs(l);
  LinkState& st = linkState(l);
  st.measurePending = false;
  st.rxOverflow = false;
  st.lineTooLong = false;
  l.binary = false;
  l.subs = SUBS_TEXT_DEFAULT;
  l.specSubs = 0;
  l.waveSubs = 0;
  l.wavePoints = WAVE_DEFAULT_POINTS;
  l.seq = 0;
  l.requestId = -1;
  l.lineLen = 0;
  l.lineBuf[0] = '\0';
  l.lineReady = false;
}

bool roomForBulk(Link& l, size_t frameBytes) {
  if (!l.connected() || l.lineReady) return false;   // a waiting command goes first
  if (l.txFree() < frameBytes + cc::BULK_RESERVE) return false;
  // BLE: keep the queue short so LIVE frames and replies are not stuck
  // behind seconds of bulk data.
  if (isBle(l) && linkPending(l) > cc::BLE_BULK_LOW_WATER) return false;
  return true;
}

bool roomForStream(Link& l, size_t frameBytes) {
  // A waiting command goes first (like roomForBulk): a stream faster than the
  // link (BLE at MTU 23 drains ~1 KB/s) would otherwise keep the ring above
  // commandRoom() for good and "stream off" could never run.  The chunks
  // skipped meanwhile show up as gaps in RawHeader.seq.
  if (!l.connected() || l.lineReady) return false;
  const size_t reserve = isBle(l) ? cc::STREAM_RESERVE_BLE : cc::STREAM_RESERVE_USB;
  return l.txFree() >= frameBytes + reserve;
}

char* scratch() { return s_scratch; }
JsonWriter& scratchJson() {
  s_json.reset();
  return s_json;
}

bool printLine(Link& l, const char* text) {
  if (!text || !*text) return true;
  const size_t n = strlen(text);
  if (l.binary) return l.sendFrame(proto::F_TEXT, reinterpret_cast<const uint8_t*>(text), (uint16_t)n);
  if (l.txFree() < n) {
    ++linkState(l).framesDropped;
    return false;
  }
  l.write(reinterpret_cast<const uint8_t*>(text), n);
  return true;
}

// ========================================================= name tables =====
const char* sensorKey(uint8_t sensor) { return sensor < SENSOR_COUNT ? kSensorKeys[sensor] : "?"; }

const char* sensorKeys(uint8_t mask, char* out, size_t n) {
  if (!out || !n) return "";
  size_t k = 0;
  out[0] = '\0';
  for (uint8_t s = 0; s < SENSOR_COUNT; ++s) {
    if (!(mask & sensorBit(s))) continue;
    const int w = snprintf(out + k, n - k, "%s%s", k ? "+" : "", kSensorKeys[s]);
    if (w < 0 || (size_t)w >= n - k) break;        // full: keep what fitted
    k += (size_t)w;
  }
  return out;
}

bool sameWord(const char* a, const char* b) {
  if (!a || !b) return false;
  while (*a && *b) {
    char x = *a++, y = *b++;
    if (x >= 'A' && x <= 'Z') x = (char)(x - 'A' + 'a');
    if (y >= 'A' && y <= 'Z') y = (char)(y - 'A' + 'a');
    if (x != y) return false;
  }
  return *a == *b;
}

namespace {
int parseSmallInt(const char* s, int maxV) {         // "0".."maxV", -1 otherwise
  if (!s || !*s) return -1;
  int v = 0;
  for (; *s; ++s) {
    if (*s < '0' || *s > '9') return -1;
    v = v * 10 + (*s - '0');
    if (v > maxV) return -1;
  }
  return v;
}
} // namespace

int parseSensor(const char* s) {
  for (uint8_t i = 0; i <= SENSOR_XMIC; ++i) if (sameWord(s, kSensorKeys[i])) return i;
  if (sameWord(s, "mic") || sameWord(s, "ext")) return SENSOR_XMIC;
  return parseSmallInt(s, SENSOR_XMIC);
}

const char* slotKey(uint8_t slot) { return slot < SLOT_COUNT ? kSlotKeys[slot] : "?"; }

int parseSlot(const char* s) {
  for (uint8_t i = 0; i < SLOT_COUNT; ++i) if (sameWord(s, kSlotKeys[i])) return i;
  return parseSmallInt(s, SLOT_COUNT - 1);
}

const char* axisKey(uint8_t axis) {
  static const char* const k[3] = { "x", "y", "z" };
  return axis < 3 ? k[axis] : nullptr;
}

int parseAxis(const char* s) {
  if (sameWord(s, "x")) return AXIS_X;
  if (sameWord(s, "y")) return AXIS_Y;
  if (sameWord(s, "z")) return AXIS_Z;
  return parseSmallInt(s, 2);
}

const char* severityKey(uint8_t sev) { return sev < 4 ? kSeverityKeys[sev] : "info"; }
const char* speedSourceKey(uint8_t src) { return src < 4 ? kSpeedSrcKeys[src] : "none"; }

uint8_t waveChannel(uint8_t source, uint8_t axis) {
  switch (source) {
    case SENSOR_ADXL: return axis < 3 ? axis : 0xFF;
    case SENSOR_IMU:  return axis < 3 ? (uint8_t)(3u + axis) : 0xFF;
    case SENSOR_PDM:  return 6;
    case SENSOR_XMIC: return 7;
    default:          return 0xFF;
  }
}

void waveChannelInfo(uint8_t ch, uint8_t& source, uint8_t& axis) {
  if (ch < 3) { source = SENSOR_ADXL; axis = ch; }
  else if (ch < 6) { source = SENSOR_IMU; axis = (uint8_t)(ch - 3u); }
  else if (ch == 6) { source = SENSOR_PDM; axis = AXIS_NONE; }
  else { source = SENSOR_XMIC; axis = AXIS_NONE; }
}

uint8_t sensorChannels(uint8_t sensor) { return sensor <= SENSOR_IMU ? 3 : 1; }

float velDisplay(float mmS) { return g_settings.unitVel == 1 ? mmS / 25.4f : mmS; }
const char* velUnit() { return g_settings.unitVel == 1 ? "in/s" : "mm/s"; }
float tempDisplay(float c) { return g_settings.unitTemp == 1 ? c * 1.8f + 32.0f : c; }
const char* tempUnit() { return g_settings.unitTemp == 1 ? "F" : "C"; }

// ================================================================ jobs =====
void pumpJobs(Link& l, uint8_t maxFrames, uint32_t budgetUs) {
  if (!l.connected()) return;
  LinkState& st = linkState(l);
  if (!jobsPending(st)) return;
  const uint32_t t0 = micros();
  for (uint8_t n = 0; n < maxFrames; ++n) {
    if (n && (uint32_t)(micros() - t0) >= budgetUs) break;
    if (pumpOne(l, st) <= 0) break;
  }
}

bool waveDataValid(uint32_t captureId) {
  return captureId != 0 && !g_acq.busy() && !g_acq.streaming() && g_acq.data().captureId == captureId;
}

bool waveAvailable(uint8_t channel) {
  WaveSrc ws;
  return waveSource(channel, ws);
}

bool queueSpectrum(Link& l, uint8_t slot) {
  if (slot >= SLOT_COUNT) return false;
  const SpectrumView v = g_spectra.view(slot);
  if (!v.valid || !v.nbins || !v.cdb) return false;
  linkState(l).pendSpec |= (uint16_t)(1u << slot);
  return true;
}

uint8_t queueWave(Link& l, uint8_t channel, uint16_t maxPoints) {
  if (channel >= WAVE_CHANNELS || g_acq.streaming()) return 0;
  LinkState& st = linkState(l);
  const uint8_t bit = (uint8_t)(1u << channel);
  st.wavePts[channel] = maxPoints;
  if (g_acq.busy()) {                              // buffer being rewritten: after the next analysis
    st.deferWave |= bit;
    return 2;
  }
  if (!waveAvailable(channel)) return 0;
  st.pendWave |= bit;
  return 1;
}

uint16_t queueTrend(Link& l, uint16_t from, uint16_t count) {
  LinkState& st = linkState(l);
  const uint16_t total = storage::logCount();
  st.trendActive = false;
  st.trendLeft = 0;
  if (from >= total || !count) return 0;
  uint16_t n = (uint16_t)(total - from);
  if (n > count) n = count;
  st.trendActive = true;
  st.trendText = !l.binary;
  st.trendNext = from;
  st.trendLeft = n;
  return n;
}

void cancelJobs(Link& l) {
  LinkState& st = linkState(l);
  st.pendDiag = false;
  st.pendFeat = 0;
  st.pendSpec = 0;
  st.specSlot = 0xFF;
  st.pendWave = 0;
  st.deferWave = 0;
  st.wave.active = false;
  st.trendActive = false;
  st.trendLeft = 0;
}

// =========================================================== streaming =====
bool anyLinkStreaming() {
  for (uint8_t i = 0; i < LINK_COUNT; ++i) {
    Link* l = linkAt(i);
    if (l && (l->rawStream || l->plotMode)) return true;
  }
  return false;
}

bool linkStartStream(Link& l, uint8_t mask, uint8_t mode, char* err, size_t errLen) {
  if (mask == 0 || (mask & ~STREAM_SENSOR_MASK)) { snprintf(err, errLen, "unknown sensor"); return false; }
  for (uint8_t s = 0; s <= SENSOR_XMIC; ++s) {     // all or nothing: every sensor must be there
    if ((mask & sensorBit(s)) && !(g_state.sensorsPresent & sensorBit(s))) {
      snprintf(err, errLen, "%s not present", sensorKey(s));
      return false;
    }
  }
  for (uint8_t i = 0; i < LINK_COUNT; ++i) {      // the links share one acquisition stream:
    Link* o = linkAt(i);                           // join it only with the same set of sensors
    if (!o || o == &l || !(o->rawStream || o->plotMode)) continue;
    const uint8_t om = linkState(*o).stream.mask;
    if (om != mask) {
      char keys[24];
      snprintf(err, errLen, "stream busy (%s on %s)", sensorKeys(om, keys, sizeof keys), isBle(*o) ? "BLE" : "USB");
      return false;
    }
  }
  linkStopStream(l);                               // restart cleanly on this link
  if (g_acq.streaming() && g_acq.streamMask() != mask && !anyLinkStreaming()) {
    g_app.stopStream();                            // started elsewhere (UI) for other sensors
  }
  StreamState& ss = linkState(l).stream;
  ss.mask = mask;
  ss.count = maskCount(mask);
  ss.mode = mode;
  for (SensorStream& s : ss.sub) {                 // each sensor counts its chunks from 0
    s.configured = false;
    s.stageFrames = 0;
    s.chunkSeq = 0;
  }
  ss.dropped = 0;
  ss.startMs = millis();
  ss.seen = false;
  l.rawStream = mode != SM_PLOT;
  l.rawCsv = mode == SM_CSV;
  l.plotMode = mode == SM_PLOT;
  l.plotSensor = lowestBit(mask);
  if (!g_acq.streaming() && !g_app.startStreams(mask)) {
    snprintf(err, errLen, "%s", g_state.lastError[0] ? g_state.lastError : "stream failed");
    ss.mask = 0;
    ss.count = 0;
    l.rawStream = l.rawCsv = l.plotMode = false;
    return false;
  }
  return true;
}

void linkStreamRate(const Link& l, uint8_t sensor, float& fsIn, uint16_t& decim) {
  const StreamState& ss = linkState(l).stream;
  float fs = g_acq.streamRate(sensor);
  if (!(fs > 0.0f)) fs = 0.0f;
  fsIn = fs;
  decim = streamDecimation(l, ss.mode, fs, sensorChannels(sensor), ss.count);
}

void linkStopStream(Link& l) {
  StreamState& ss = linkState(l).stream;
  const bool was = l.rawStream || l.plotMode;
  if (was && ss.mode == SM_RAW) flushStages(l, ss);  // last partial chunks
  ss.mask = 0;
  ss.count = 0;
  for (SensorStream& s : ss.sub) {
    s.configured = false;
    s.stageFrames = 0;
  }
  l.rawStream = false;
  l.rawCsv = false;
  l.plotMode = false;
  if (was && !anyLinkStreaming() && g_acq.streaming()) g_app.stopStream();
}

// ===================================================== deferred actions ====
void schedulePowerAction(uint8_t action) {
  s_powerAction = action;
  s_powerAtMs = millis() + cc::POWER_ACTION_DELAY_MS;
}

bool runOrDeferSave(bool& deferred) {
  deferred = false;
  if (!storage::available()) return false;
  if (realtime()) {                                 // page erase would stall the FIFO service
    s_saveDeferred = true;
    deferred = true;
    return true;
  }
  if (!storage::saveSettings(g_settings)) return false;
  settingsClearDirty();
  return true;
}

bool runOrDeferLogClear(bool& deferred) {
  deferred = false;
  if (!storage::available()) return false;
  if (realtime()) {
    s_logClearDeferred = true;
    deferred = true;
    return true;
  }
  return storage::logClear();
}

void requestApplySettings(uint16_t extraFlags) {
  s_applyExtra = (uint16_t)(s_applyExtra | extraFlags);
  s_applyPending = true;
}

void emitSettingsEvent(const char* key, const Link* origin) {
  char buf[96];
  JsonWriter w(buf, sizeof buf);
  w.beginObject().kv("t", "event").kv("ev", "settings").key("keys").beginArray().str(key).endArray().endObject();
  if (!w.ok()) return;
  s_eventSkip = origin;
  g_comms.publishEvent(buf);
  s_eventSkip = nullptr;
}

// ================================================================ Comms ====
void Comms::begin(bool bleEnabled, const char* bleName) {
  commsSessionReset(usbLink());
  commsSessionReset(bleLink());
  usbLink().begin();
  bleOk_ = false;
  if (bleEnabled) bleOk_ = bleLink().begin(bleName && *bleName ? bleName : g_app.bleName());
  g_app.setEventHook(&eventHook);
  lastLiveMs_ = millis();
}

void Comms::poll() {
  const bool rt = realtime();
  usbLink().service();
  if (bleOk_) bleLink().service();

  for (uint8_t i = 0; i < LINK_COUNT; ++i) {
    Link* l = linkAt(i);
    if (!l) continue;
    LinkState& st = linkState(*l);
    if (l->lineReady) {
      // txFree() == 0: nobody can receive (no host / not subscribed) -> run
      // the command anyway, its reply is dropped.
      const size_t room = l->txFree();
      if (room == 0 || room >= commandRoom(*l)) executeLine(*l);
    }
    // stream housekeeping: flush each sensor's partly filled chunk, notice a
    // stream that ended or changed elsewhere (UI, "cancel", sensor error)
    if (l->rawStream || l->plotMode) {
      StreamState& ss = st.stream;
      for (uint8_t s = 0; s <= SENSOR_XMIC; ++s) {
        const SensorStream& sub = ss.sub[s];
        if ((ss.mask & sensorBit(s)) && sub.stageFrames && msSince(sub.stageStartMs) >= cc::STAGE_FLUSH_MS)
          flushStage(*l, ss, s);
      }
      if (g_acq.streaming() && g_acq.streamMask() == ss.mask) {
        ss.seen = true;
      } else if (ss.seen || msSince(ss.startMs) > 2000u) {
        l->rawStream = l->rawCsv = l->plotMode = false;
        ss.mask = 0;
        ss.count = 0;
        if (!l->binary) printLine(*l, "stream stopped\n");
      }
    }
    pumpJobs(*l, rt ? cc::JOBS_PER_POLL_CAPTURE : cc::JOBS_PER_POLL_IDLE,
             rt ? cc::USB_BUDGET_US_CAPTURE : cc::JOB_BUDGET_US_IDLE);
  }

  publishLive(false);

  if (!realtime()) {
    if (s_applyPending) {
      s_applyPending = false;
      const uint16_t f = (uint16_t)(settingsTakeApplyFlags() | s_applyExtra);
      s_applyExtra = 0;
      if (f) g_app.applySettings(f);
    }
    runDeferredFlash();
  }
  if (s_powerAction != PA_NONE && (int32_t)(millis() - s_powerAtMs) >= 0) runPowerAction();
}

void Comms::publishResults() {
  runDeferredFlash();                              // between captures: flash is safe now

  // sensors analysed in this round (stale results of absent sensors are skipped)
  uint32_t cid = g_state.diag.valid ? g_state.diag.captureId : 0;
  if (!cid) {
    for (uint8_t s = 0; s <= SENSOR_XMIC; ++s)
      if (resultValid(s) && resultCaptureId(s) > cid) cid = resultCaptureId(s);
  }
  uint8_t analysed = 0;
  for (uint8_t s = 0; s <= SENSOR_XMIC; ++s)
    if (resultValid(s) && resultCaptureId(s) == cid) analysed |= sensorBit(s);
  uint8_t waveAvail = 0;
  for (uint8_t ch = 0; ch < WAVE_CHANNELS; ++ch)
    if (waveAvailable(ch)) waveAvail |= (uint8_t)(1u << ch);

  for (uint8_t i = 0; i < LINK_COUNT; ++i) {
    Link* l = linkAt(i);
    if (!l || !l->connected()) continue;
    LinkState& st = linkState(*l);
    if (!l->binary) {
      if (st.measurePending) {
        printResultText(*l, msSince(st.measureStartMs));
        st.measurePending = false;
      } else if (l->subs & SUB_DIAG) {
        printSummaryText(*l);
      }
      if (st.deferWave) { st.pendWave |= (uint8_t)(st.deferWave & waveAvail); st.deferWave = 0; }
      continue;
    }
    // binary: the new results replace whatever of the old ones is still queued
    // (explicit requests - "spec", sendDiag() - that have not gone out yet
    //  stay pending and are answered with the fresh data)
    st.measurePending = false;
    st.pendDiag = (st.pendDiag || (l->subs & SUB_DIAG)) && g_state.diag.valid;
    st.pendFeat = (l->subs & SUB_FEATURES) ? analysed : 0;
    if (st.specSlot != 0xFF) st.pendSpec |= (uint16_t)(1u << st.specSlot);
    st.pendSpec |= l->specSubs;
    st.specSlot = 0xFF;
    const uint8_t subWaves = (uint8_t)(l->waveSubs & waveAvail & ~st.deferWave);
    for (uint8_t ch = 0; ch < WAVE_CHANNELS; ++ch)
      if (subWaves & (1u << ch)) st.wavePts[ch] = l->wavePoints;
    st.pendWave = (uint8_t)((l->waveSubs | st.deferWave) & waveAvail);
    st.deferWave = 0;
    st.wave.active = false;
  }

  publishLive(true);

  // USB: push now, while the capture buffers (waveforms) are intact.
  Link& u = usbLink();
  if (u.connected() && u.binary) {
    const uint32_t t0 = micros();
    for (;;) {
      pumpJobs(u, 4, 2000);
      const uint32_t el = (uint32_t)(micros() - t0);
      if (el >= cc::USB_PUBLISH_FLUSH_US) break;
      if (!jobsPending(linkState(u)) && !usbLink().txPending()) break;
      const size_t before = usbLink().txPending();
      usbLink().flushFor(2000);
      if (usbLink().txPending() == before && before) break;   // host not reading
    }
  }
  if (bleOk_) pumpJobs(bleLink(), cc::JOBS_PER_POLL_IDLE, cc::JOB_BUDGET_US_IDLE);
}

void Comms::publishLive(bool force) {
  const uint32_t now = millis();
  uint16_t period = g_settings.bleLiveMs;
  if (period < 100) period = 100;
  if (!force && (uint32_t)(now - lastLiveMs_) < period) return;
  bool any = false;
  for (uint8_t i = 0; i < LINK_COUNT; ++i) {
    Link* l = linkAt(i);
    if (l && l->connected() && l->binary && (l->subs & SUB_LIVE)) { any = true; break; }
  }
  lastLiveMs_ = now;
  if (!any) return;
  proto::LivePacket p;
  fillLive(p);
  for (uint8_t i = 0; i < LINK_COUNT; ++i) {
    Link* l = linkAt(i);
    if (l && l->connected() && l->binary && (l->subs & SUB_LIVE))
      l->sendFrame(proto::F_LIVE, reinterpret_cast<const uint8_t*>(&p), sizeof p);
  }
}

void Comms::publishEvent(const char* json) {
  if (!json || !*json) return;
  const size_t n = strlen(json);
  for (uint8_t i = 0; i < LINK_COUNT; ++i) {
    Link* l = linkAt(i);
    if (!l || l == s_eventSkip || !l->connected() || !(l->subs & SUB_EVENTS)) continue;
    if (l->binary) {
      if (n <= proto::MAX_PAYLOAD) l->sendFrame(proto::F_EVENT, reinterpret_cast<const uint8_t*>(json), (uint16_t)n);
    } else {
      printEventText(*l, json);
    }
  }
}

void Comms::publishText(const char* line) {
  if (!line || !*line) return;
  for (uint8_t i = 0; i < LINK_COUNT; ++i) {
    Link* l = linkAt(i);
    if (l && l->connected() && (l->subs & SUB_TEXTLOG)) printLine(*l, line);
  }
}

void Comms::streamSink(uint8_t sensor, const int16_t* data, uint16_t frames,
                       uint8_t channels, float fs, float scale) {
  if (!data || !frames || !channels || sensor > SENSOR_XMIC) return;
  const uint8_t ch = channels > 3 ? 3 : channels;  // x,y,z (SensorStream::acc)
  for (uint8_t i = 0; i < LINK_COUNT; ++i) {
    Link* l = linkAt(i);
    if (!l || !(l->rawStream || l->plotMode)) continue;
    StreamState& ss = linkState(*l).stream;
    if (!(ss.mask & sensorBit(sensor))) continue;
    SensorStream& s = ss.sub[sensor];
    if (!s.configured || s.fsIn != fs || s.channels != ch || s.scale != scale) {
      if (ss.mode == SM_RAW) flushStage(*l, ss, sensor);
      configureStream(*l, ss, sensor, fs, ch, scale);
    }
    feedStream(*l, ss, sensor, data, frames, channels);
  }
}

bool Comms::bleConnected() { return bleOk_ && bleLink().connected(); }
bool Comms::usbConnected() { return usbLink().connected(); }
uint16_t Comms::bleMtu() { return bleOk_ ? bleLink().mtu() : 0; }
const char* Comms::bleAddress() { return bleLink().address(); }
Link* Comms::usb() { return &usbLink(); }
Link* Comms::ble() { return &bleLink(); }

void Comms::sendHello(Link& l) {
  if (l.binary) trySendHello(l);
  else printInfoText(l);
}

void Comms::sendLive(Link& l) {
  if (!l.binary) { printStatusText(l); return; }
  proto::LivePacket p;
  fillLive(p);
  l.sendFrame(proto::F_LIVE, reinterpret_cast<const uint8_t*>(&p), sizeof p);
}

void Comms::sendSpectrum(Link& l, uint8_t slot) { queueSpectrum(l, slot); }

void Comms::sendWaveform(Link& l, uint8_t source, uint8_t axis, uint16_t maxPoints) {
  queueWave(l, waveChannel(source, axis), maxPoints);
}

void Comms::sendDiag(Link& l) {
  if (l.binary) linkState(l).pendDiag = true;
  else printSummaryText(l);
}

void Comms::sendFeatures(Link& l, uint8_t sensor) {
  if (sensor <= SENSOR_XMIC) linkState(l).pendFeat |= sensorBit(sensor);
}

void Comms::sendTrend(Link& l, uint16_t from, uint16_t count) { queueTrend(l, from, count); }

// ================================================================= logf ====
void logf(const char* fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  const int n = vsnprintf(buf, sizeof buf - 1u, fmt, ap);
  va_end(ap);
  if (n <= 0) return;
  size_t len = strlen(buf);
  if (buf[len - 1u] != '\n') { buf[len++] = '\n'; buf[len] = '\0'; }
  g_comms.publishText(buf);
}

} // namespace mm
