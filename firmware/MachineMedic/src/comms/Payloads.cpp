// =============================================================================
//  MachineMedic - Payloads.cpp
//  Everything that turns g_state into protocol payloads:
//    * LivePacket mapping (docs/protocol.md 3.1)
//    * HELLO / DIAG / FEATURES JSON documents (4.1, 4.3, 4.4)
//    * the human-readable text-mode renderings of the same data
//      ("info", "status", "measure" results, one-line summaries, events)
//
//  Numbers go through JsonWriter / TextLine, which use the integer based
//  formatter of NumFormat.h (no double-precision printf, NaN -> null / "-").
//  Decimals are chosen per field so that a FEATURES document of a 3-axis
//  sensor stays below about 3 KB (typically 2.2 KB with the six bands of
//  1.4.0; 4 KB frame limit) without losing precision
//  that matters: fmtFloat always keeps >= 3 significant digits for small
//  values, so 0.000312 g does not collapse to "0".
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "CommsInternal.h"
#include "Links.h"
#include "Protocol.h"
#include "../config/Version.h"
#include "../core/Settings.h"
#include "../core/Storage.h"
#include "../app/App.h"
#include "../app/Acquisition.h"
#include "../analysis/Diagnosis.h"
#include "../analysis/Iso.h"
#include "../analysis/SpectrumStore.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

namespace mm {

namespace {

const char* const kDefectKeys[BD_COUNT] = { "bpfo", "bpfi", "bsf", "ftf" };

// Bounded copy of a fixed-size char field that may lack its NUL.
template <size_t N>
const char* boundedStr(char (&dst)[N], const char* src, size_t srcCap) {
  size_t i = 0;
  if (src) {
    while (i < srcCap && i + 1 < N && src[i]) { dst[i] = src[i]; ++i; }
  }
  dst[i] = '\0';
  return dst;
}

inline float rpmOf(const SpeedEstimate& s) { return s.hz > 0.0f ? s.hz * 60.0f : NAN; }

void upperCopy(char* dst, size_t n, const char* src) {
  size_t i = 0;
  for (; src && src[i] && i + 1 < n; ++i) {
    const char c = src[i];
    dst[i] = (c >= 'a' && c <= 'z') ? (char)(c - 'a' + 'A') : c;
  }
  if (n) dst[i] = '\0';
}

void writePeaks(JsonWriter& w, const Peak* p, uint8_t count, uint8_t maxCount, uint8_t ampDec) {
  w.key("peaks").beginArray();
  if (count > maxCount) count = maxCount;
  for (uint8_t i = 0; i < count; ++i) {
    w.beginArray().num(p[i].freqHz, 2).num(p[i].amp, ampDec).num(p[i].prominenceDb, 1).endArray();
  }
  w.endArray();
}

void writeEnvelope(JsonWriter& w, const EnvelopeFeatures& e) {
  if (!e.valid) { w.null(); return; }
  w.beginObject();
  w.key("band").beginArray().num(e.bandLoHz, 1).num(e.bandHiHz, 1).endArray();
  w.kv("fs", e.fs, 1).kv("df", e.df, 4).kv("rms", e.rms, 5).kv("kurt", e.bandKurtosis, 2);
  w.key("defects").beginObject();
  for (uint8_t d = 0; d < BD_COUNT; ++d) {
    w.key(kDefectKeys[d]).beginArray().num(e.defectSnrDb[d], 1).num((int32_t)e.defectHarmonics[d]).endArray();
  }
  w.endObject();
  w.kv("innerSb", e.innerSidebandDb, 1).kv("sync", e.syncSnrDb, 1);
  writePeaks(w, e.peaks, e.peakCount, 4, 5);
  w.endObject();
}

// Six-band method of one axis: [[rms, peakHz, peakAmp] x 6] in mm/s and Hz,
// null without a speed (then every band is NAN); a band without bins is
// [null, null, null].
void writeBands(JsonWriter& w, const VibrationResult& r, const AxisFeatures& a) {
  w.key("bands");
  bool any = false;
  for (uint8_t i = 0; i < MM_BANDS; ++i) any = any || a.bands[i].rms == a.bands[i].rms;
  if (!(r.speed.hz > 0.0f) || !any) { w.null(); return; }
  w.beginArray();
  for (uint8_t i = 0; i < MM_BANDS; ++i) {
    const BandValue& b = a.bands[i];
    w.beginArray().num(b.rms, 3).num(b.peakHz, 2).num(b.peakAmp, 3).endArray();
  }
  w.endArray();
}

void writeAxis(JsonWriter& w, const VibrationResult& r, const AxisFeatures& a) {
  w.beginObject();
  w.kv("dc", a.dcG, 4).kv("accRms", a.accRms, 4).kv("accPeak", a.accPeak, 4).kv("p2p", a.accP2P, 4);
  w.kv("crest", a.crest, 2).kv("kurt", a.kurtosis, 2).kv("skew", a.skewness, 3);
  w.kv("velRms", a.velRms, 3).kv("accBand", a.accBandRms, 4).kv("hfRms", a.hfRms, 4);
  w.kv("dispP2P", a.dispP2P, 2).kv("floor", a.noiseFloorVel, 4);
  w.key("orders").beginArray();
  for (uint8_t k = 0; k < ORDER_COUNT; ++k) w.num(a.orders[k], 3);
  w.endArray();
  w.kv("subSync", a.subSyncVel, 3).kv("line2x", a.line2xVel, 3).kv("nonSync", a.nonSyncVel, 3);
  w.kv("harm", (int32_t)a.harmonicCount).kv("half", (int32_t)a.halfHarmonicCount);
  writePeaks(w, a.peaks, a.peakCount, MM_MAX_PEAKS, 3);
  writeBands(w, r, a);
  w.endObject();
}

bool buildVibrationFeatures(JsonWriter& w, const VibrationResult& r) {
  w.beginObject();
  w.kv("t", "features").kv("src", sensorKey(r.source)).kv("cid", r.captureId);
  w.kv("fs", r.fs, 1).kv("n", (uint32_t)r.n).kv("df", r.df, 4).kv("fmax", r.fmaxHz, 1);
  w.kv("primary", axisKey(r.primaryAxis)).kv("axial", axisKey(r.axialAxis));
  w.kv("zone", r.isoZone <= ZONE_D ? isoZoneName(r.isoZone) : nullptr).kv("overall", r.overallVel, 3);
  w.key("speed").beginObject().kv("hz", r.speed.hz, 3).kv("rpm", rpmOf(r.speed), 1)
   .kv("conf", r.speed.confidence, 2).kv("src", speedSourceKey(r.speed.source)).endObject();
  w.key("tilt").beginObject().kv("pitch", r.tiltPitchDeg, 1).kv("roll", r.tiltRollDeg, 1).endObject();
  w.kvb("clipped", r.clipped).kvb("overrun", r.overrun);
  // six-band method: edges (orders of 1X), top of band 6, the 1X used (1.4.0)
  w.key("bands").beginObject().key("edges").beginArray();
  for (uint8_t i = 0; i < MM_BANDS; ++i) w.num(r.bandEdges[i], 2);
  w.endArray().kv("hiHz", r.bandHiHz, 1).kv("f1", r.speed.hz > 0.0f ? r.speed.hz : NAN, 3).kv("unit", "mm/s").endObject();
  w.key("axes").beginObject();
  for (uint8_t ax = 0; ax < 3; ++ax) {
    if (!(r.axesMask & (1u << ax))) continue;
    w.key(axisKey(ax));
    writeAxis(w, r, r.axis[ax]);
  }
  w.endObject();
  w.key("env");
  writeEnvelope(w, r.env);
  w.endObject();
  return w.ok();
}

bool buildAcousticFeatures(JsonWriter& w, const AcousticResult& r) {
  w.beginObject();
  w.kv("t", "features").kv("src", sensorKey(r.source)).kv("cid", r.captureId);
  w.kv("fs", r.fs, 1).kv("n", r.n).kv("df", r.df, 3).kv("fftN", (uint32_t)r.fftN).kv("seg", (uint32_t)r.segments);
  if (r.source == SENSOR_XMIC) w.kvb("plugged", r.plugged);
  w.kvb("clipped", r.clipped);
  w.kv("dbfs", r.levelDbFs, 1).kv("dbspl", r.levelDbSpl, 1).kv("dba", r.levelDbA, 1).kv("peakdb", r.peakDbSpl, 1);
  w.kv("crest", r.crest, 2).kv("kurt", r.kurtosis, 2);
  w.key("octaves").beginArray();
  for (uint8_t k = 0; k < OCTAVE_COUNT; ++k) w.num(r.octaveDb[k], 1);
  w.endArray();
  w.kv("centroid", r.centroidHz, 0).kv("flatness", r.flatness, 3).kv("rolloff", r.rolloffHz, 0);
  w.kv("hfRatio", r.hfRatioDb, 1).kv("hum", r.humDb, 1).kv("tonality", r.tonalityDb, 1);
  w.kv("cavitation", r.cavitationIndex, 3).kv("squeal", r.squealIndex, 3);
  writePeaks(w, r.peaks, r.peakCount, MM_MAX_PEAKS, 1);
  w.key("env");
  writeEnvelope(w, r.env);
  w.endObject();
  return w.ok();
}

void sensorObject(JsonWriter& w, const char* key, uint8_t sensor) {
  w.key(key).beginObject()
   .kvb("present", (g_state.sensorsPresent & sensorBit(sensor)) != 0)
   .kvb("enabled", (g_state.sensorsEnabled & sensorBit(sensor)) != 0);
}

// Find the value that follows "key": in a flat JSON object.
const char* jsonValue(const char* json, const char* key) {
  if (!json || !key) return nullptr;
  const size_t kl = strlen(key);
  for (const char* p = strchr(json, '"'); p; p = strchr(p + 1, '"')) {
    if (strncmp(p + 1, key, kl) == 0 && p[1 + kl] == '"') {
      const char* q = p + 2 + kl;
      while (*q == ' ') ++q;
      if (*q == ':') {                             // a key, not a string value
        ++q;
        while (*q == ' ') ++q;
        return q;
      }
    }
  }
  return nullptr;
}

void printSpeed(TextLine& t, const VibrationResult* v) {
  if (v && v->speed.hz > 0.0f) {
    t.s("1X ").f(v->speed.hz, 1).s(" Hz (").f(v->speed.hz * 60.0f, 0).s(" RPM)");
  } else {
    t.s("1X unknown");
  }
}

void printVel(TextLine& t, const VibrationResult* v) {
  t.s("vel ").f(velDisplay(v->overallVel), g_settings.unitVel == 1 ? 3 : 2).c(' ').s(velUnit());
  if (v->isoZone <= ZONE_D) t.s(" [").s(isoZoneName(v->isoZone)).c(']');
}

const AcousticResult* primaryAcoustic() {
  if (g_state.xmic.valid) return &g_state.xmic;
  if (g_state.pdm.valid) return &g_state.pdm;
  return nullptr;
}

} // namespace

// =================================================================== data ==
bool resultValid(uint8_t sensor) {
  switch (sensor) {
    case SENSOR_ADXL: return g_state.adxl.valid;
    case SENSOR_IMU:  return g_state.imu.valid;
    case SENSOR_PDM:  return g_state.pdm.valid;
    case SENSOR_XMIC: return g_state.xmic.valid;
    default:          return false;
  }
}

uint32_t resultCaptureId(uint8_t sensor) {
  switch (sensor) {
    case SENSOR_ADXL: return g_state.adxl.captureId;
    case SENSOR_IMU:  return g_state.imu.captureId;
    case SENSOR_PDM:  return g_state.pdm.captureId;
    case SENSOR_XMIC: return g_state.xmic.captureId;
    default:          return 0;
  }
}

const VibrationResult* primaryVibration() {
  if (g_state.adxl.valid) return &g_state.adxl;
  if (g_state.imu.valid) return &g_state.imu;
  return nullptr;
}

void fillLive(proto::LivePacket& p) {
  memset(&p, 0, sizeof p);
  p.version = 1;
  p.mode = g_state.mode;
  uint8_t f = 0;
  if (g_state.capturing || g_acq.busy()) f |= proto::LIVE_CAPTURING;
  if (g_state.hold) f |= proto::LIVE_HOLD;
  if (g_state.alarmLatched) f |= proto::LIVE_ALARM_LATCHED;
  if (g_state.baselineValid) f |= proto::LIVE_BASELINE;
  if (g_state.batt.usbPowered) f |= proto::LIVE_USB_POWER;
  if (g_state.xmicPlugged) f |= proto::LIVE_XMIC_PLUGGED;
  if (g_state.timeSynced) f |= proto::LIVE_TIME_SYNCED;
  if (g_acq.streaming()) f |= proto::LIVE_STREAMING;
  p.flags = f;
  p.alarmLevel = g_state.alarmLevel;
  p.uptimeS = millis() / 1000u;
  p.captureCount = g_state.captureCount;

  const VibrationResult* v = primaryVibration();
  if (v) {
    const AxisFeatures& a = v->axis[v->primaryAxis < 3 ? v->primaryAxis : (uint8_t)AXIS_Z];
    p.velRms = v->overallVel;
    p.accRms = a.accRms;
    p.accPeak = a.accPeak;
    p.crest = a.crest;
    p.kurtosis = a.kurtosis;
    p.rpm = rpmOf(v->speed);
    p.speedConf = v->speed.confidence;
    p.amp1x = a.orders[ORD_1X];
    p.amp2x = a.orders[ORD_2X];
    p.hfRms = a.hfRms;
    p.isoZone = v->isoZone <= ZONE_D ? v->isoZone : (uint8_t)ZONE_NA;
  } else {
    p.velRms = p.accRms = p.accPeak = p.crest = p.kurtosis = NAN;
    p.rpm = p.speedConf = p.amp1x = p.amp2x = p.hfRms = NAN;
    p.isoZone = ZONE_NA;
  }
  p.xmicDbA = g_state.xmic.valid ? g_state.xmic.levelDbA : NAN;
  p.pdmDbA = g_state.pdm.valid ? g_state.pdm.levelDbA : NAN;
  p.tempC = g_state.env.valid ? g_state.env.tempC : NAN;
  p.humidity = g_state.env.valid ? g_state.env.humidity : NAN;
  p.pressureHpa = g_state.env.valid ? g_state.env.pressureHpa : NAN;
  p.battV = g_state.batt.volts;
  p.battPct = g_state.batt.percent;
  const DiagnosisResult& d = g_state.diag;
  if (d.valid) {
    p.health = d.health;
    if (d.count) {
      p.topFault = d.findings[0].fault;
      p.topConf = d.findings[0].confidence;
    }
    p.anomaly = d.anomaly;
  } else {
    p.anomaly = NAN;
  }
  p.sensorsPresent = g_state.sensorsPresent;
  p.sensorsEnabled = g_state.sensorsEnabled;
  p.activeProfile = g_settings.activeProfile;
  p.progress = g_state.progress;
  p.tiltPitch = g_state.tiltPitch;
  p.tiltRoll = g_state.tiltRoll;
}

// ================================================================ builders ==
bool buildHello(JsonWriter& w, Link& l) {
  char id[8];
  snprintf(id, sizeof id, "%04X", (unsigned)g_app.deviceShortId());
  w.beginObject();
  w.kv("t", "hello").kv("proto", (int32_t)MM_PROTOCOL_VERSION).kv("fw", MM_FW_VERSION).kv("build", MM_BUILD_DATE);
  w.kv("name", g_app.bleName()).kv("id", id).kv("board", "Nano 33 BLE Sense").kv("rev", (int32_t)g_state.boardRev);
  w.kv("link", l.name()).kv("mtu", (int32_t)l.mtu()).kvb("storage", storage::available());
  w.kv("mode", appModeName(g_state.mode)).kv("time", g_app.nowUnix());
  w.key("sensors").beginObject();
  sensorObject(w, "adxl", SENSOR_ADXL);
  w.kv("bus", g_state.adxlBus).endObject();
  sensorObject(w, "imu", SENSOR_IMU);
  w.kv("chip", g_state.imuName).endObject();
  sensorObject(w, "pdm", SENSOR_PDM);
  w.endObject();
  sensorObject(w, "xmic", SENSOR_XMIC);
  w.kvb("plugged", g_state.xmicPlugged).endObject();
  sensorObject(w, "env", SENSOR_ENV);
  w.kv("chips", g_state.envNames).endObject();
  w.key("batt").beginObject().kvb("present", g_state.batt.present).endObject();
  w.endObject();
  w.key("profiles").beginArray();
  for (uint8_t i = 0; i < MM_MAX_PROFILES; ++i) {
    char n[MM_NAME_LEN + 1];
    w.str(boundedStr(n, g_settings.profiles[i].name, MM_NAME_LEN));
  }
  w.endArray();
  w.kv("active", (int32_t)g_settings.activeProfile);
  w.key("faults").beginArray();
  for (uint8_t f = 0; f < FAULT_COUNT; ++f) w.str(faultKey(f));
  w.endArray();
  w.key("slots").beginArray();
  for (uint8_t s = 0; s < SLOT_COUNT; ++s) w.str(slotKey(s));
  w.endArray();
  // extensions (not in the v1 table; hosts ignore unknown keys)
  w.kv("addr", g_comms.bleAddress()).kv("uptime", (uint32_t)(millis() / 1000u));
  w.kv("settings", (uint32_t)settingsCount()).kv("logCap", (uint32_t)storage::logCapacity());
  w.kv("streamMax", (uint32_t)STREAM_MAX_SENSORS);   // sensors one "stream" may name (1.3.0; absent = 1)
  // Automatic Diagnostic state (1.4.0; absent = older firmware that always diagnoses)
  w.key("autodiag").beginObject().kvb("on", g_state.autoDiag).kv("setup", diagSetupKey(g_settings.diagSetup)).endObject();
  w.endObject();
  return w.ok();
}

bool buildDiag(JsonWriter& w, uint8_t maxFindings, bool withAdvice) {
  const DiagnosisResult& d = g_state.diag;
  w.beginObject();
  w.kv("t", "diag").kv("cid", d.captureId).kv("ms", d.timestampMs);
  w.kv("health", (int32_t)d.health).kv("level", (int32_t)d.level).kv("levelName", severityKey(d.level));
  w.kv("anomaly", d.anomaly, 2);
  w.key("sensors").beginArray();
  for (uint8_t s = 0; s < SENSOR_COUNT; ++s) if (d.sensorsUsed & sensorBit(s)) w.str(sensorKey(s));
  w.endArray();
  const VibrationResult* v = primaryVibration();
  w.key("iso");
  if (v) {
    w.beginObject().kv("zone", v->isoZone <= ZONE_D ? isoZoneName(v->isoZone) : nullptr)
     .kv("vel", v->overallVel, 3).kv("class", isoClassName(activeProfile().isoClass))
     .kv("src", sensorKey(v->source)).endObject();
  } else {
    w.null();
  }
  w.key("speed");
  if (v) {
    w.beginObject().kv("rpm", rpmOf(v->speed), 1).kv("conf", v->speed.confidence, 2)
     .kv("src", speedSourceKey(v->speed.source)).kv("hz", v->speed.hz, 3).endObject();
  } else {
    w.null();
  }
  w.key("findings").beginArray();
  const uint8_t n = d.count < maxFindings ? d.count : maxFindings;
  for (uint8_t i = 0; i < n && i < MM_MAX_FINDINGS; ++i) {
    const FaultFinding& f = d.findings[i];
    w.beginObject().kv("f", faultKey(f.fault)).kv("name", faultName(f.fault));
    w.kv("c", (int32_t)f.confidence).kv("s", (int32_t)f.severity).kv("sev", severityKey(f.severity));
    w.key("sens").beginArray();
    for (uint8_t s = 0; s < SENSOR_COUNT; ++s) if (f.sensors & sensorBit(s)) w.str(sensorKey(s));
    w.endArray();
    char ev[sizeof f.evidence + 1];
    w.kv("ev", boundedStr(ev, f.evidence, sizeof f.evidence));
    if (withAdvice) w.kv("advice", faultAdvice(f.fault));
    w.endObject();
  }
  w.endArray();
  w.key("na").beginArray();
  for (uint8_t f = 1; f < FAULT_COUNT && f < 32; ++f) if (d.notAssessable & (1u << f)) w.str(faultKey(f));
  w.endArray();
  w.endObject();
  return w.ok();
}

bool buildFeatures(JsonWriter& w, uint8_t sensor) {
  switch (sensor) {
    case SENSOR_ADXL: return g_state.adxl.valid && buildVibrationFeatures(w, g_state.adxl);
    case SENSOR_IMU:  return g_state.imu.valid && buildVibrationFeatures(w, g_state.imu);
    case SENSOR_PDM:  return g_state.pdm.valid && buildAcousticFeatures(w, g_state.pdm);
    case SENSOR_XMIC: return g_state.xmic.valid && buildAcousticFeatures(w, g_state.xmic);
    default:          return false;
  }
}

// ================================================================== send ===
bool sendJsonFrame(Link& l, uint8_t type, const JsonWriter& w) {
  if (!w.ok() || w.length() > proto::MAX_PAYLOAD) return false;
  return l.sendFrame(type, reinterpret_cast<const uint8_t*>(w.c_str()), (uint16_t)w.length());
}

bool trySendHello(Link& l) {
  JsonWriter& w = scratchJson();
  if (!buildHello(w, l)) return true;              // cannot happen with 4 KB; never block
  return sendJsonFrame(l, proto::F_HELLO, w);
}

bool trySendDiag(Link& l) {
  if (!g_state.diag.valid) return true;
  if (!roomForBulk(l, 2400)) return false;         // typical DIAG is 0.5-2 KB: skip the build when full
  JsonWriter& w = scratchJson();
  bool ok = buildDiag(w, MM_MAX_FINDINGS, true);
  if (!ok) { w.reset(); ok = buildDiag(w, 4, false); }
  if (!ok) return true;
  if (!roomForBulk(l, w.length() + 8u)) return false;
  sendJsonFrame(l, proto::F_DIAG, w);
  return true;
}

bool trySendFeatures(Link& l, uint8_t sensor) {
  if (!resultValid(sensor)) return true;
  if (!roomForBulk(l, sensor <= SENSOR_IMU ? 3200u : 1600u)) return false;
  JsonWriter& w = scratchJson();
  if (!buildFeatures(w, sensor)) return true;      // > 4 KB: dropped (never seen in practice)
  if (!roomForBulk(l, w.length() + 8u)) return false;
  sendJsonFrame(l, proto::F_FEATURES, w);
  return true;
}

// ============================================================ text output ==
void printInfoText(Link& l) {
  char id[8];
  snprintf(id, sizeof id, "%04X", (unsigned)g_app.deviceShortId());
  TextLine t;
  t.s(MM_PRODUCT_NAME " " MM_FW_VERSION "  protocol ").u(MM_PROTOCOL_VERSION).s("  built " MM_BUILD_DATE).nl();
  printLine(l, t.str());
  t.clear();
  t.s("name ").s(g_app.bleName()).s("  id ").s(id).s("  board Nano 33 BLE Sense");
  if (g_state.boardRev) t.s(" Rev").u(g_state.boardRev);
  t.nl();
  printLine(l, t.str());
  t.clear();
  char pname[MM_NAME_LEN + 1];
  t.s("mode ").s(appModeName(g_state.mode)).s("  profile ").u(g_settings.activeProfile + 1u)
   .s(" \"").s(boundedStr(pname, activeProfile().name, MM_NAME_LEN)).s("\"  storage ")
   .s(storage::available() ? "ok" : "off").s("  clock ");
  if (g_state.timeSynced) t.u(g_app.nowUnix()); else t.s("not set");
  t.s("  autodiag ").s(g_state.autoDiag ? "on" : "off").s(" (").s(diagSetupKey(g_settings.diagSetup)).c(')');
  t.nl();
  printLine(l, t.str());
  t.clear();
  const uint8_t pr = g_state.sensorsPresent, en = g_state.sensorsEnabled;
  auto state = [&](uint8_t s) { return (pr & sensorBit(s)) ? ((en & sensorBit(s)) ? " on" : " off") : " missing"; };
  t.s("ADXL345 ").s(g_state.adxlBus).s(state(SENSOR_ADXL)).s(" | IMU ").s(g_state.imuName).s(state(SENSOR_IMU))
   .s(" | PDM").s(state(SENSOR_PDM)).s(" | XMIC ").s(g_state.xmicPlugged ? "connected" : "not found").s(state(SENSOR_XMIC)).nl();
  printLine(l, t.str());
  t.clear();
  t.s("ENV ").s(g_state.envNames).s(state(SENSOR_ENV)).s(" | BATT ");
  if (g_state.batt.present) t.f(g_state.batt.volts, 2).s(" V ").u(g_state.batt.percent).c('%');
  else t.s("none");
  if (g_state.batt.usbPowered) t.s(" (USB powered)");
  t.nl();
  printLine(l, t.str());
  t.clear();
  t.s("USB ").s(usbLink().connected() ? "host" : "-").s(" | BLE ");
  if (!g_comms.bleReady()) t.s("off");
  else {
    t.s(bleLink().advName()).c(' ').s(bleLink().address());
    if (bleLink().connected()) t.s(" connected, mtu ").u(bleLink().mtu());
  }
  t.s(" | log ").u(storage::logCount()).c('/').u(storage::logCapacity()).nl();
  printLine(l, t.str());
}

void printStatusText(Link& l) {
  TextLine t;
  t.s(appModeName(g_state.mode));
  if (g_state.capturing) t.s(" (capturing)");
  if (g_state.hold) t.s(" HOLD");
  t.s("  #").u(g_state.captureCount);
  const VibrationResult* v = primaryVibration();
  if (v) {
    t.s("  ");
    printVel(t, v);
    const AxisFeatures& a = v->axis[v->primaryAxis < 3 ? v->primaryAxis : (uint8_t)AXIS_Z];
    t.s("  acc ").f(a.accRms, 3).s(" g  ");
    printSpeed(t, v);
  }
  const AcousticResult* m = primaryAcoustic();
  if (m) t.s("  ").f(m->levelDbA, 1).s(" dB(A)");
  if (g_state.diag.valid) {
    char sev[12];
    upperCopy(sev, sizeof sev, severityKey(g_state.diag.level));
    t.s("  health ").u(g_state.diag.health).c(' ').s(sev);
  }
  if (g_state.batt.present) t.s("  batt ").u(g_state.batt.percent).c('%');
  t.nl();
  printLine(l, t.str());
}

void printResultText(Link& l, uint32_t elapsedMs) {
  TextLine t;
  t.s("done (").f(elapsedMs / 1000.0f, 1).s(" s)");
  const VibrationResult* v = primaryVibration();
  if (v) {
    t.s("  ");
    printVel(t, v);
    t.s("  ");
    printSpeed(t, v);
  }
  const AcousticResult* m = primaryAcoustic();
  if (m) t.s("  ").f(m->levelDbA, 1).s(" dB(A)");
  t.nl();
  printLine(l, t.str());
  if (v && v->speed.hz > 0.0f) {                   // six-band method of the primary axis
    const AxisFeatures& a = v->axis[v->primaryAxis < 3 ? v->primaryAxis : (uint8_t)AXIS_Z];
    t.clear();
    t.s("  bands ").s(velUnit()).c(':');
    for (uint8_t i = 0; i < MM_BANDS; ++i) t.c(' ').f(velDisplay(a.bands[i].rms), g_settings.unitVel == 1 ? 3 : 2);
    t.s("  (from");
    for (uint8_t i = 0; i < MM_BANDS; ++i) t.c(' ').g(v->bandEdges[i], 2);
    t.s(" X)").nl();
    printLine(l, t.str());
  }
  const DiagnosisResult& d = g_state.diag;
  if (!d.valid) return;
  if (!d.count) {
    t.clear();
    t.s("  no fault found - health ").u(d.health).nl();
    printLine(l, t.str());
    return;
  }
  for (uint8_t i = 0; i < d.count && i < MM_MAX_FINDINGS; ++i) {
    const FaultFinding& f = d.findings[i];
    char sev[12], ev[sizeof f.evidence + 1];
    upperCopy(sev, sizeof sev, severityKey(f.severity));
    t.clear();
    t.s("  ").u(i + 1u).s(". ").s(faultName(f.fault)).pad(26).u(f.confidence).c('%').pad(32).s(sev).pad(41)
     .s(boundedStr(ev, f.evidence, sizeof f.evidence)).nl();
    printLine(l, t.str());
  }
}

void printSummaryText(Link& l) {
  TextLine t;
  t.c('#').u(g_state.diag.valid ? g_state.diag.captureId : g_state.captureCount);
  const VibrationResult* v = primaryVibration();
  if (v) {
    t.s("  ");
    printVel(t, v);
    t.s("  ");
    printSpeed(t, v);
  }
  const AcousticResult* m = primaryAcoustic();
  if (m) t.s("  ").f(m->levelDbA, 1).s(" dB(A)");
  const DiagnosisResult& d = g_state.diag;
  if (d.valid) {
    char sev[12];
    upperCopy(sev, sizeof sev, severityKey(d.level));
    t.s("  health ").u(d.health).c(' ').s(sev);
    if (d.count) t.s("  ").s(faultName(d.findings[0].fault)).c(' ').u(d.findings[0].confidence).c('%');
  }
  t.nl();
  printLine(l, t.str());
}

void printEventText(Link& l, const char* json) {
  char ev[24];
  if (!jsonGetStr(json, "ev", ev, sizeof ev)) return;
  TextLine t;
  char s1[72];
  if (sameWord(ev, "capture_start") || sameWord(ev, "capture_done") || sameWord(ev, "settings")) {
    return;                                        // routine: would flood a terminal
  } else if (sameWord(ev, "alarm")) {
    float lv = 3.0f;
    jsonGetNum(json, "level", lv);
    char sev[12];
    upperCopy(sev, sizeof sev, severityKey((uint8_t)lv));
    t.s("! ").s(sev);
    if (jsonGetStr(json, "text", s1, sizeof s1)) t.s(": ").s(s1);
  } else if (sameWord(ev, "alarm_clear")) {
    t.s("alarm cleared");
  } else if (sameWord(ev, "autodiag")) {
    bool on = false;
    jsonGetBool(json, "on", on);
    t.s("Automatic Diagnostic ").s(on ? "on" : "off");
    if (jsonGetStr(json, "setup", s1, sizeof s1)) t.s(" (setup ").s(s1).c(')');
  } else if (sameWord(ev, "mode")) {
    if (jsonGetStr(json, "mode", s1, sizeof s1)) t.s("mode ").s(s1);
  } else if (sameWord(ev, "cal")) {
    const CalState& c = g_state.cal;
    t.s("cal ").s(calTypeKey(c.type));
    if (c.done) {
      t.s(c.ok ? ": done - " : ": FAILED - ").s(c.result);
    } else if (c.busy) {
      t.s(": measuring...");
    } else {
      t.s(" step ").u(c.step + 1u).c('/').u(c.steps).s(": ").s(c.prompt);
      if (c.needsValue) t.s("  -> cal confirm <").s(c.valueLabel).c('>');
      else t.s("  -> cal confirm");
    }
  } else if (sameWord(ev, "selftest")) {
    bool done = false;
    jsonGetBool(json, "done", done);
    if (!done) return;                             // print the table once, at the end
    static const char* const kSt[] = { "PENDING", "RUNNING", "PASS", "FAIL", "WARN", "SKIP" };
    printLine(l, "self-test:\n");
    for (uint8_t i = 0; i < g_state.selftestCount && i < MM_SELFTEST_MAX; ++i) {
      const SelfTestItem& it = g_state.selftest[i];
      char nm[sizeof it.name + 1], dt[sizeof it.detail + 1];
      t.clear();
      t.s("  ").s(boundedStr(nm, it.name, sizeof it.name)).pad(16)
       .s(it.status < 6 ? kSt[it.status] : "?").pad(25).s(boundedStr(dt, it.detail, sizeof it.detail)).nl();
      printLine(l, t.str());
    }
    return;
  } else if (sameWord(ev, "bump")) {
    const BumpResult& b = g_state.bump;
    if (g_state.mode != MODE_BUMP && b.valid && b.count) {
      t.s("bump: natural frequencies");
      for (uint8_t i = 0; i < b.count && i < 5; ++i) t.s(i ? ", " : " ").f(b.freqHz[i], 1).s(" Hz");
    } else {
      t.s("bump: hit ").u(g_state.bumpHits).c('/').u(g_state.bumpTarget);
    }
  } else if (sameWord(ev, "baseline")) {
    bool done = false;
    jsonGetBool(json, "done", done);
    t.s("baseline: ").u(g_state.baselineProgress).c('/').u(g_state.baselineTarget);
    if (done) t.s(g_state.baselineValid ? " learned" : " failed");
  } else if (sameWord(ev, "profile")) {
    char pname[MM_NAME_LEN + 1];
    t.s("profile ").u(g_settings.activeProfile + 1u).s(": ").s(boundedStr(pname, activeProfile().name, MM_NAME_LEN));
  } else if (sameWord(ev, "error")) {
    t.s("ERROR");
    if (jsonGetStr(json, "text", s1, sizeof s1)) t.s(": ").s(s1);
  } else {
    t.s(json);                                     // unknown event: show it raw
  }
  if (!t.len()) return;
  t.nl();
  printLine(l, t.str());
}

// ======================================================= tiny JSON reader ==
bool jsonGetStr(const char* json, const char* key, char* out, size_t n) {
  const char* v = jsonValue(json, key);
  if (!v || *v != '"' || !n) return false;
  ++v;
  size_t i = 0;
  while (*v && *v != '"') {
    char c = *v++;
    if (c == '\\' && *v) {
      c = *v++;
      if (c == 'n') c = ' ';
      else if (c == 't') c = ' ';
      else if (c == 'u') {                         // \u00XX: keep a placeholder
        for (int k = 0; k < 4 && *v; ++k) ++v;
        c = '?';
      }
    }
    if (i + 1 < n) out[i++] = c;
  }
  out[i] = '\0';
  return true;
}

bool jsonGetNum(const char* json, const char* key, float& out) {
  const char* v = jsonValue(json, key);
  if (!v) return false;
  char* end = nullptr;
  const float f = strtof(v, &end);
  if (end == v) return false;
  out = f;
  return true;
}

bool jsonGetBool(const char* json, const char* key, bool& out) {
  const char* v = jsonValue(json, key);
  if (!v) return false;
  if (strncmp(v, "true", 4) == 0) { out = true; return true; }
  if (strncmp(v, "false", 5) == 0) { out = false; return true; }
  return false;
}

} // namespace mm
