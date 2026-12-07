// =============================================================================
//  MachineMedic - ui_snapshots/host_fakes.cpp
//  Host stand-ins for everything the OLED UI talks to besides itself:
//  simulated time, the I2C bus and U8g2's Arduino byte/GPIO callbacks (they
//  count the bytes a frame would put on the bus), App / Acquisition / Comms /
//  Power / storage, and a scriptable Encoder.  Settings, SpectrumStore, the
//  diagnosis names, ISO and bearing tables are the real sources.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "host_fakes.h"
#include <stdarg.h>
#include <U8g2lib.h>
#include <Wire.h>
#include <SPI.h>

// ------------------------------------------------------------------ time ---
static uint32_t s_ms = 1000;
uint32_t millis() { return s_ms; }
uint32_t micros() { return s_ms * 1000u; }
void delay(uint32_t ms) { s_ms += ms; }
void delayMicroseconds(uint32_t) {}
void hostAdvanceMs(uint32_t ms) { s_ms += ms; }

// ------------------------------------------------------------- I2C + U8g2 ---
TwoWire Wire;
TwoWire Wire1;
bool g_hostOledPresent = true;   // shim/Wire.h: does an OLED acknowledge at 0x3C?

uint32_t g_hostI2cBytes = 0;     // bytes U8g2 sent to the "panel" (bus load check)

extern "C" uint8_t u8x8_byte_arduino_hw_i2c(u8x8_t*, uint8_t msg, uint8_t arg_int, void*) {
  if (msg == U8X8_MSG_BYTE_SEND) g_hostI2cBytes += arg_int;
  return 1;
}
extern "C" uint8_t u8x8_gpio_and_delay_arduino(u8x8_t*, uint8_t, uint8_t, void*) { return 1; }
void u8x8_SetPin_HW_I2C(u8x8_t*, uint8_t, uint8_t, uint8_t) {}

// --------------------------------------------------- TFT (ST7735S) model ---
// Decodes the SPI stream the way the controller does: a byte with DC low is a
// command, DC high its arguments or pixel data.  CASET / RASET set the address
// window, RAMWR fills it left to right, top to bottom.  Other commands (the
// init sequence) only count bytes; DISPON / DISPOFF / SLPIN are remembered.
SPIClass SPI;
uint16_t g_hostTftRam[162][132];
uint32_t g_hostSpiBytes = 0;
int g_hostTftBacklight = -1;     // last analogWrite() level, -1 = never
bool g_hostTftDisplayOn = false;
bool g_hostTftAsleep = false;
static int s_tftCs = HIGH, s_tftDc = HIGH;
static uint8_t s_cmd = 0, s_argN = 0, s_args[4], s_hi = 0;
static bool s_hiPending = false;
static uint16_t s_x0 = 0, s_x1 = 131, s_y0 = 0, s_y1 = 161, s_cx = 0, s_cy = 0;

void pinMode(int, int) {}
void digitalWrite(int pin, int level) {
  if (pin == MM_PIN_TFT_CS) s_tftCs = level;
  else if (pin == MM_PIN_TFT_DC) s_tftDc = level;
  else if (pin == MM_PIN_TFT_BL && level == LOW) g_hostTftBacklight = 0;
}
void analogWrite(int pin, int value) {
  if (pin == MM_PIN_TFT_BL) g_hostTftBacklight = value < 0 ? 0 : value;
}
void hostSpiByte(uint8_t b) {
  ++g_hostSpiBytes;
  if (s_tftCs != LOW) return;
  if (s_tftDc == LOW) {
    s_cmd = b;
    s_argN = 0;
    s_hiPending = false;
    if (b == 0x2C) { s_cx = s_x0; s_cy = s_y0; }
    else if (b == 0x29) g_hostTftDisplayOn = true;
    else if (b == 0x28) g_hostTftDisplayOn = false;
    else if (b == 0x10) g_hostTftAsleep = true;
    else if (b == 0x11) g_hostTftAsleep = false;
    return;
  }
  if (s_cmd == 0x2A || s_cmd == 0x2B) {
    if (s_argN < 4) s_args[s_argN++] = b;
    if (s_argN == 4) {
      const uint16_t a = (uint16_t)(s_args[0] << 8 | s_args[1]), e = (uint16_t)(s_args[2] << 8 | s_args[3]);
      if (s_cmd == 0x2A) { s_x0 = a; s_x1 = e; } else { s_y0 = a; s_y1 = e; }
    }
  } else if (s_cmd == 0x2C) {
    if (!s_hiPending) { s_hi = b; s_hiPending = true; return; }
    s_hiPending = false;
    if (s_cy < 162 && s_cx < 132) g_hostTftRam[s_cy][s_cx] = (uint16_t)(s_hi << 8 | b);
    if (++s_cx > s_x1) { s_cx = s_x0; ++s_cy; }
  }
}

namespace mm {

// ------------------------------------------------------------------ globals --
AppState g_state;
App g_app;
Acquisition g_acq;
Comms g_comms;
Display g_display;
Encoder g_encoder;
Power g_power;
HostLog g_hostLog;

void logf(const char*, ...) {}

static void note(const char* fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(g_hostLog.lastAction, sizeof g_hostLog.lastAction, fmt, ap);
  va_end(ap);
  ++g_hostLog.actions;
}

// -------------------------------------------------------------------- App ---
const char* appModeName(uint8_t m) {
  static const char* const n[] = { "idle", "monitor", "single", "stream", "bump", "baseline", "calibrate", "selftest" };
  return m < 8 ? n[m] : "?";
}
const char* calTypeKey(uint8_t t) {
  static const char* const n[] = { "adxl_flat", "adxl_6pt", "imu_flat", "xmic_spl", "pdm_spl", "battery", "adxl_ref" };
  return t < CAL_COUNT ? n[t] : "?";
}
const char* calTypeName(uint8_t t) {
  static const char* const n[] = { "Accel offset (flat)", "Accel 6-point", "IMU offset (flat)",
                                   "Ext mic level", "Onboard mic level", "Battery voltage", "Accel reference" };
  return t < CAL_COUNT ? n[t] : "?";
}

const char* diagSetupKey(uint8_t s) { return s == DIAG_SETUP_PROFILE ? "profile" : "auto"; }
int diagSetupParse(const char* s) {
  if (s && strcmp(s, "auto") == 0) return DIAG_SETUP_AUTO;
  if (s && strcmp(s, "profile") == 0) return DIAG_SETUP_PROFILE;
  return -1;
}

bool App::measureOnce() { note("measureOnce"); g_state.prevMode = g_state.mode; g_state.mode = MODE_SINGLE; return true; }
bool App::setMonitoring(bool on) {
  note("setMonitoring(%d)", on ? 1 : 0);
  g_state.mode = on ? MODE_MONITOR : MODE_IDLE;
  if (!on) g_state.autoDiag = false;       // stopping the recording stops Automatic Diagnostic
  return true;
}
bool App::startAutoDiag(int setup) {
  note("startAutoDiag(%d)", setup);
  if (g_state.mode != MODE_IDLE && g_state.mode != MODE_MONITOR) {
    snprintf(g_state.lastError, sizeof g_state.lastError, "Busy: %s", appModeName(g_state.mode));
    return false;
  }
  g_state.autoDiag = true;
  g_state.mode = MODE_MONITOR;             // it records
  return true;
}
void App::stopAutoDiag() { note("stopAutoDiag"); g_state.autoDiag = false; }
bool App::startStream(uint8_t s) { note("startStream(%u)", (unsigned)s); g_state.mode = MODE_STREAM; return true; }
void App::stopStream() { note("stopStream"); g_state.mode = MODE_IDLE; }
bool App::startBumpTest(uint8_t hits) {
  note("startBumpTest(%u)", (unsigned)hits);
  g_state.mode = MODE_BUMP; g_state.bumpTarget = hits; g_state.bumpHits = 0;
  return true;
}
bool App::startBaseline(uint8_t n) {
  note("startBaseline(%u)", (unsigned)n);
  g_state.mode = MODE_BASELINE; g_state.baselineTarget = n; g_state.baselineProgress = 0;
  return true;
}
bool App::clearBaseline() { note("clearBaseline"); g_state.baselineValid = false; return true; }
bool App::startCalibration(uint8_t t) { note("startCalibration(%u)", (unsigned)t); g_state.mode = MODE_CALIBRATE; g_state.cal.type = t; return true; }
bool App::calibrationConfirm(float v) { note("calibrationConfirm(%.2f)", (double)v); return true; }
bool App::startSelfTest() { note("startSelfTest"); g_state.mode = MODE_SELFTEST; return true; }
void App::cancelTask() { note("cancelTask"); g_state.mode = g_state.prevMode; }
void App::acknowledgeAlarm() { note("acknowledgeAlarm"); g_state.alarmLatched = false; }
void App::toggleHold() { g_state.hold = !g_state.hold; note("toggleHold -> %d", g_state.hold ? 1 : 0); }
bool App::selectProfile(uint8_t i) { note("selectProfile(%u)", (unsigned)i); g_settings.activeProfile = i; return true; }
bool App::logNow() { note("logNow"); return true; }
void App::factoryReset() { note("factoryReset"); }
void App::sleepNow() { note("sleepNow"); exit(3); }
void App::noteUserActivity() {}
void App::applySettings(uint16_t f) { note("applySettings(0x%04X)", (unsigned)f); }
const char* App::bleName() const { return g_settings.bleName[0] ? g_settings.bleName : "MachineMedic-1A2B"; }
uint16_t App::deviceShortId() const { return 0x1A2B; }

// ------------------------------------------------------------ Acquisition --
CaptureData g_hostCapture;
bool g_hostAdxlActive = false;
// The harness "starts" the acquisition to publish g_hostCapture as data().
void Acquisition::begin(ADXL345*, OnboardIMU*, PdmMic*, ExtMic*) { data_ = g_hostCapture; busy_ = false; }
bool Acquisition::fifoActive() const { return g_hostAdxlActive; }

// ------------------------------------------------------------------ Comms ---
void Comms::begin(bool bleEnabled, const char*) { bleOk_ = bleEnabled; }
bool Comms::bleConnected() { return g_hostLog.bleConnected; }
bool Comms::usbConnected() { return g_hostLog.usbConnected; }
uint16_t Comms::bleMtu() { return 185; }
const char* Comms::bleAddress() { return "C4:7A:21:9E:0B:5D"; }

// ------------------------------------------------------------------ Power ---
const char* Power::resetReasonText() const { return "power-on"; }
void Power::reboot() { exit(4); }
void Power::rebootToBootloader() { exit(5); }

// ---------------------------------------------------------------- storage ---
namespace storage {
bool available() { return true; }
uint32_t programEnd() { return 0x000B3F00UL; }
bool saveSettings(Settings&) { note("saveSettings"); return true; }
uint16_t logCount() { return 342; }
uint16_t logCapacity() { return 1536; }
bool logRead(uint16_t index, LogRecord& r) {
  memset(&r, 0, sizeof r);
  r.time = 1795600000UL + (uint32_t)index * 600UL;          // Nov 2026, 10 min apart
  r.flags = LOGF_TIME_VALID | ((index % 17) == 0 ? LOGF_ALARM : 0);
  r.profile = 0;
  r.velRms_x100 = (uint16_t)(200 + (index * 7) % 230);
  r.health = (uint8_t)(90 - (index % 30));
  r.topFault = (index % 3) ? FAULT_UNBALANCE : FAULT_NONE;
  r.topConf = 80;
  return true;
}
bool logClear() { note("logClear"); return true; }
} // namespace storage

// ---------------------------------------------------------------- Encoder ---
// poll() serves the events queued by hostInput(); isrAB() is the injection
// hook (it is a member, so it may use the private queue).
static uint8_t s_injType = 0;
static int8_t s_injDelta = 0;
void Encoder::begin() { qHead_ = qTail_ = 0; }
void Encoder::configure(bool reverse, uint8_t steps, bool acceleration, uint16_t longMs) {
  reverse_ = reverse; edgesPerDetent_ = steps; accel_ = acceleration; longMs_ = longMs;
}
void Encoder::isrAB() { push(s_injType, s_injDelta); }
int32_t Encoder::rawEdges() const { return edges_; }
bool Encoder::pressed() const { return false; }
void Encoder::push(uint8_t type, int8_t delta) {
  const uint8_t next = (uint8_t)((qHead_ + 1) % 8);
  if (next == qTail_) return;
  q_[qHead_].type = type;
  q_[qHead_].delta = delta;
  qHead_ = next;
}
bool Encoder::poll(InputEvent& ev) {
  if (qTail_ == qHead_) return false;
  ev = q_[qTail_];
  qTail_ = (uint8_t)((qTail_ + 1) % 8);
  return true;
}

void hostInput(uint8_t type, int8_t delta) {
  s_injType = type;
  s_injDelta = delta;
  g_encoder.isrAB();
}

} // namespace mm
