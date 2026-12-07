// =============================================================================
//  MachineMedic - tests/comms_golden/host_fakes.cpp
//  Host stand-ins for what the comms layer calls besides itself: simulated
//  time, App actions, Acquisition (capture buffers + stream state), flash
//  storage (trend log with a torn slot) and Power.  Each App action does the
//  minimum the real one does to the state the comms layer reports
//  (g_state / g_settings), so the replies carry realistic values.
//  Settings, SpectrumStore, the fault / ISO / bearing tables are the real
//  firmware sources.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include <Arduino.h>
#include <ctype.h>
#include <stdio.h>
#include "host.h"
#include "src/app/App.h"
#include "src/app/Acquisition.h"
#include "src/comms/Comms.h"
#include "src/core/Settings.h"
#include "src/core/Storage.h"
#include "src/drivers/Power.h"

// ------------------------------------------------------------------ time ---
static uint32_t s_ms = 100000;     // 100 s after boot
static uint32_t s_us = 0;
uint32_t millis() { return s_ms; }
uint32_t micros() { s_us += 3; return s_ms * 1000u + (s_us % 1000u); }
void delay(uint32_t ms) { s_ms += ms; }
void delayMicroseconds(uint32_t) {}
void hostAdvanceMs(uint32_t ms) { s_ms += ms; }

namespace mm {

AppState g_state;
App g_app;
Acquisition g_acq;
HostState g_host;

namespace {
CaptureData s_capture;             // published by Acquisition::begin()
}  // namespace

// ------------------------------------------------------------- App names ---
// Copies of the tables in App.cpp (the comms layer prints these names).
const char* appModeName(uint8_t mode) {
  static const char* const N[] = { "idle", "monitor", "single", "stream", "bump",
                                   "baseline", "calibrate", "selftest" };
  return mode < sizeof(N) / sizeof(N[0]) ? N[mode] : "unknown";
}
const char* calTypeKey(uint8_t t) {
  static const char* const K[CAL_COUNT] = { "adxl_flat", "adxl_6pt", "imu_flat", "xmic_spl",
                                            "pdm_spl", "battery", "adxl_ref" };
  return t < CAL_COUNT ? K[t] : "unknown";
}
const char* calTypeName(uint8_t t) {
  static const char* const N[CAL_COUNT] = { "Accel offset (flat)", "Accel 6-point", "IMU offset (flat)",
                                            "Ext mic level", "Onboard mic level", "Battery voltage",
                                            "Accel reference" };
  return t < CAL_COUNT ? N[t] : "Calibration";
}
const char* diagSetupKey(uint8_t setup) { return setup == DIAG_SETUP_PROFILE ? "profile" : "auto"; }
int diagSetupParse(const char* s) {
  if (!s) return -1;
  std::string t(s);
  for (char& c : t) c = (char)tolower((unsigned char)c);
  if (t == "auto") return DIAG_SETUP_AUTO;
  if (t == "profile") return DIAG_SETUP_PROFILE;
  return -1;
}

// ------------------------------------------------------------ App actions ---
namespace {
bool s_autoDiagRec = false;        // like App.cpp: Automatic Diagnostic started the recording
}  // namespace

bool App::measureOnce() { g_state.prevMode = g_state.mode; return true; }
bool App::setMonitoring(bool on) {
  g_state.mode = on ? MODE_MONITOR : MODE_IDLE;
  if (!on) { g_state.autoDiag = false; s_autoDiagRec = false; }   // stopping the recording stops it too
  return true;
}
// Like App::startAutoDiag() / stopAutoDiag() for what the replies report
// (state, setup, "Busy" text).  The real ones also clear the findings and the
// alarm and emit the "autodiag" EVENT; here the findings stay, because the
// golden DIAG frame of results_usb.bin is built from them later.
bool App::startAutoDiag(int setup) {
  const uint8_t m = g_state.mode;
  if (m != MODE_IDLE && m != MODE_MONITOR) { snprintf(g_state.lastError, sizeof g_state.lastError, "Busy: %s", appModeName(m)); return false; }
  if (setup >= 0 && !settingSet(SID_DIAG_SETUP, (float)setup)) { strcpy(g_state.lastError, "Unknown setup"); return false; }
  settingsTakeApplyFlags();
  if (!g_state.autoDiag) {
    s_autoDiagRec = m == MODE_IDLE;
    if (s_autoDiagRec) g_state.mode = MODE_MONITOR;
    g_state.autoDiag = true;
  }
  return true;
}
void App::stopAutoDiag() {
  if (!g_state.autoDiag) return;
  g_state.autoDiag = false;
  if (s_autoDiagRec) g_state.mode = MODE_IDLE;
  s_autoDiagRec = false;
}
bool App::startStreams(uint8_t mask) {
  if (!g_acq.startStreams(mask, &Comms::streamSink)) return false;
  g_state.prevMode = g_state.mode;
  g_state.mode = MODE_STREAM;
  return true;
}
void App::stopStream() {
  g_acq.stopStream();
  g_state.mode = g_state.prevMode;
}
bool App::startBumpTest(uint8_t hits) {
  g_state.mode = MODE_BUMP; g_state.bumpTarget = hits; g_state.bumpHits = 0;
  return true;
}
bool App::startBaseline(uint8_t captures) {
  g_state.prevMode = g_state.mode;
  g_state.mode = MODE_BASELINE; g_state.baselineTarget = captures; g_state.baselineProgress = 0;
  return true;
}
bool App::clearBaseline() { g_state.baselineValid = false; return true; }
// Same CalState as App::startCalibration() for the two types the golden replies use.
bool App::startCalibration(uint8_t t) {
  g_state.prevMode = g_state.mode;
  g_state.mode = MODE_CALIBRATE;
  CalState& c = g_state.cal;
  memset(&c, 0, sizeof c);
  c.type = t;
  c.steps = 1;
  if (t == CAL_XMIC_SPL) {
    c.needsValue = true;
    strcpy(c.valueLabel, "Ref level dB SPL");
    c.valueMin = 40.0f; c.valueMax = 130.0f; c.valueDefault = 94.0f; c.valueStep = 0.5f;
    strcpy(c.prompt, "Expose the ext mic to a known level, enter dB, confirm");
  } else {
    strcpy(c.prompt, "Put the sensor on a level, still surface, then confirm");
  }
  return true;
}
// Like App::calibrationConfirm(): measuring starts (busy), the result follows as an event.
bool App::calibrationConfirm(float) { g_state.cal.busy = true; return true; }
bool App::startSelfTest() { g_state.mode = MODE_SELFTEST; return true; }
void App::cancelTask() {
  if (g_state.mode == MODE_CALIBRATE) {            // App::cancelTask(): final "Cancelled" state
    CalState& c = g_state.cal;
    c.busy = false; c.done = true; c.ok = false;
    strcpy(c.result, "Cancelled");
    strcpy(c.prompt, "Cancelled");
  }
  if (g_state.mode == MODE_STREAM) { stopStream(); return; }
  g_state.mode = g_state.prevMode;
}
void App::acknowledgeAlarm() { g_state.alarmLatched = false; }
void App::toggleHold() { g_state.hold = !g_state.hold; }
bool App::selectProfile(uint8_t index) {
  if (index >= MM_MAX_PROFILES) { strcpy(g_state.lastError, "Profile must be 1-4"); return false; }
  if (index == g_settings.activeProfile) return true;
  if (!settingSet(SID_PROFILE, (float)(index + 1))) return false;
  settingsTakeApplyFlags();
  return true;
}
void App::setTime(uint32_t unixSeconds) {
  if (unixSeconds < 1000000000UL) return;
  g_state.unixAtSync = unixSeconds;
  g_state.msAtSync = millis();
  g_state.timeSynced = true;
}
uint32_t App::nowUnix() const {
  if (!g_state.timeSynced) return 0;
  return g_state.unixAtSync + (millis() - g_state.msAtSync) / 1000u;
}
bool App::logNow() { return true; }
void App::sleepNow() { exit(3); }
void App::applySettings(uint16_t) {}
const char* App::bleName() const {
  return g_settings.bleName[0] ? g_settings.bleName : "MachineMedic-1A2B";
}
uint16_t App::deviceShortId() const { return 0x1A2B; }
void App::emitEvent(const char* json) {
  if (hook_ && json) hook_(json);
}

// ------------------------------------------------------------ Acquisition --
void Acquisition::begin(ADXL345*, OnboardIMU*, PdmMic*, ExtMic*) {
  data_ = s_capture;
  busy_ = false;
  streamMask_ = 0;
}
// Like the real one: any set of the four sensors, at the rates of g_host.streamFs.
bool Acquisition::startStreams(uint8_t mask, StreamSink sink, uint8_t* failedSensor) {
  if (failedSensor) *failedSensor = 0xFF;
  if (mask == 0 || (mask & ~STREAM_SENSOR_MASK) || sink == nullptr) return false;
  for (uint8_t s = 0; s <= SENSOR_XMIC; ++s) streamFs_[s] = (mask & sensorBit(s)) ? g_host.streamFs[s] : 0.0f;
  streamMask_ = mask;
  sink_ = sink;
  return true;
}
void Acquisition::stopStream() {
  streamMask_ = 0;
  sink_ = nullptr;
}

void hostPublishCapture(uint32_t captureId, float adxlFs, float adxlLsbG, float xmicFs) {
  CaptureData& d = s_capture;
  memset(&d, 0, sizeof d);
  d.captureId = captureId;
  d.tStartMs = millis();
  d.sensorsMask = 0;
  if (!g_host.adxl.empty()) {
    d.sensorsMask |= sensorBit(SENSOR_ADXL);
    d.adxl = g_host.adxl.data();
    d.adxlN = (uint16_t)(g_host.adxl.size() / 3u);
    d.adxlFs = adxlFs;
    d.adxlLsbG = adxlLsbG;
  }
  if (!g_host.xmic.empty()) {
    d.sensorsMask |= sensorBit(SENSOR_XMIC);
    d.xmic = g_host.xmic.data();
    d.xmicN = (uint32_t)g_host.xmic.size();
    d.xmicFs = xmicFs;
    d.xmicFullScaleV = 0.15f;
    d.xmicPlugged = true;
  }
  g_acq.begin(nullptr, nullptr, nullptr, nullptr);
}

// ---------------------------------------------------------------- storage ---
namespace storage {
bool available() { return g_host.storageOk; }
uint16_t logCount() { return (uint16_t)g_host.log.size(); }
uint16_t logCapacity() { return 1536; }
bool logRead(uint16_t index, LogRecord& out) {
  if (index >= g_host.log.size() || (int)index == g_host.tornIndex) return false;
  out = g_host.log[index];
  return true;
}
bool logClear() { g_host.log.clear(); return true; }
bool saveSettings(Settings&) { ++g_host.saves; return true; }
}  // namespace storage

// ------------------------------------------------------------------ Power ---
void Power::reboot() { exit(4); }
void Power::rebootToBootloader() { exit(5); }

}  // namespace mm
