// =============================================================================
//  MachineMedic - App.cpp
//  Application controller (see App.h for the modes and the public actions).
//
//  Layout of this file
//    1. driver instances (Hardware.h), g_state, g_app, name tables
//    2. private state + small helpers (events, errors, LED, buzzer)
//    3. boot (App::begin) and the main loop (App::loop)
//    4. analysis pipeline: processCapture -> runAnalysis -> alarms -> log
//       (diagnosis and alarms only while Automatic Diagnostic runs)
//    5. modes and actions: monitor, single, Automatic Diagnostic, stream,
//       bump, baseline, hold, profiles, clock, trend log, sleep, settings apply
//    6. calibration wizards
//    7. self-test
//
//  Timing rules (docs/architecture.md, "Execution model"): while a capture
//  runs, g_acq.service() must be called every few ms, so everything that
//  touches I2C, the SAADC or flash (env sensors, battery, plug detection,
//  settings/log writes) runs only when g_acq.busy() is false - typically in
//  the short window between two captures, right after processCapture().
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "App.h"
#include <Wire.h>
#include <new>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "mbed.h"
#include "pinDefinitions.h"
#include "nrf_gpio.h"
#include "Hardware.h"
#include "Acquisition.h"
#include "../config/Version.h"
#include "../core/Storage.h"
#include "../core/Log.h"
#include "../dsp/Dsp.h"
#include "../analysis/AnalysisConfig.h"
#include "../analysis/VibrationAnalyzer.h"
#include "../analysis/AcousticAnalyzer.h"
#include "../analysis/Diagnosis.h"
#include "../analysis/BumpTest.h"
#include "../analysis/SpectrumStore.h"
#include "../analysis/Iso.h"
#include "../comms/Comms.h"
#include "../comms/JsonWriter.h"
#include "../ui/Ui.h"

namespace mm {

// =============================================================== globals ====
ADXL345    g_adxl;
OnboardIMU g_imu;
EnvSensors g_envs;
PdmMic     g_pdm;
ExtMic     g_xmic;
Battery    g_batt;
Encoder    g_encoder;
Display    g_display;
StatusLed  g_led;
Power      g_power;

AppState g_state;
App g_app;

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

const char* diagSetupKey(uint8_t setup) {
  return setup == DIAG_SETUP_PROFILE ? "profile" : "auto";
}

int diagSetupParse(const char* s) {
  if (!s) return -1;
  char b[12];
  size_t i = 0;
  for (; s[i] && i + 1 < sizeof b; ++i) b[i] = (char)((s[i] >= 'A' && s[i] <= 'Z') ? s[i] - 'A' + 'a' : s[i]);
  b[i] = 0;
  if (s[i]) return -1;                    // longer than any key
  if (strcmp(b, "auto") == 0) return DIAG_SETUP_AUTO;
  if (strcmp(b, "profile") == 0) return DIAG_SETUP_PROFILE;
  return -1;
}

namespace {

// ============================================================ constants =====
// Watchdog: a running nRF52 WDT cannot be stopped and survives the soft reset
// into the bootloader (1200-baud touch).  The stock bootloader never feeds
// it, so the timeout must outlast a complete sketch upload (~15-20 s for this
// firmware) - a shorter value makes uploads fail half-way.
const uint32_t WDT_TIMEOUT_MS      = 30000;
const uint32_t LIVE_PERIOD_MS      = 100;     // live tilt ~10 Hz
const uint32_t PLUG_PERIOD_MS      = 2000;    // external mic plug detection
const uint32_t PLUG_SETTLE_MS      = 1000;    // ignore mic data this long after a plug change
const uint32_t LOWBATT_SLEEP_MS    = 10000;   // below cut-off this long -> System OFF
const float    LOWBATT_WARN_MARGIN = 0.10f;   // V above cut-off: "battery low" toast
const uint32_t CLOCK_REANCHOR_MS   = 3600000; // keep (millis - msAtSync) far from wrap
const uint32_t TASK_TEXT_PERIOD_MS = 250;
const float    SPEED_CONF_SHARE    = 0.5f;    // ADXL speed shared with IMU/mics above this
const uint16_t BUMP_PRE_SAMPLES    = 128;
const float    BUMP_TRIGGER_G      = 0.30f;   // above the noise peak
const uint32_t BUMP_REARM_MS       = 700;     // let the structure ring down
const float    CAL_STILL_SD_G      = 0.02f;   // max std per axis for static calibrations
const uint32_t ENC_TEST_TIMEOUT_MS = 15000;
const uint32_t BUZZ_PERIOD_US      = 370;     // ~2.7 kHz, typical piezo resonance
const uint32_t BUZZ_ON_MS = 150, BUZZ_OFF_MS = 120;

// ======================================================== engine objects ====
VibrationAnalyzer s_vibAnalyzer;
AcousticAnalyzer  s_acAnalyzer;
Diagnoser         s_diagnoser;
// The bump test's spectrum average (~4 KB) lives in the audio arena, borrowed
// from Acquisition for the duration of MODE_BUMP: a bump test records the
// ADXL only (docs/architecture.md, "Memory budget": time-shared buffers).
// nullptr outside a bump test.
BumpAnalyzer*     s_bump = nullptr;
static_assert(sizeof(BumpAnalyzer) <= MM_AUDIO_ARENA_N * sizeof(int16_t) && alignof(BumpAnalyzer) <= 4,
              "the bump analyzer must fit the (word aligned) audio arena");
BaselineLearner   s_learner;
BaselineModel     s_baseline;                 // of the active profile
bool              s_baselineOk = false;

// Latest analysis.  Kept separately from g_state so that HOLD can freeze what
// the screen shows while alarms and the trend log keep using fresh data.
struct Results {
  VibrationResult adxl, imu;
  AcousticResult xmic, pdm;
  DiagnosisResult diag;
};
Results s_res;
bool s_resValid = false;
uint8_t s_combinedLevel = SEV_INFO;           // max(diag, thresholds), ignores al.en
uint8_t s_currentLevel = SEV_INFO;            // what would be signalled now (al.en applied)
bool s_newAlarm = false;                      // last analysis raised the alarm to >= WARNING

// Automatic Diagnostic (on/off: g_state.autoDiag)
bool s_autoDiagRec = false;                   // it started the recording (and stops it again)
bool s_adSentOn = false;                      // state of the last "autodiag" event: a new one
uint8_t s_adSentSetup = DIAG_SETUP_AUTO;      // goes out whenever on/off or diag.setup changes

// ================================================================= state ====
bool s_pdmOk = false, s_xmicOk = false, s_battOk = false;
char s_bleName[MM_NAME_LEN + 8];
char s_evBuf[1280];                           // event JSON (self-test list is the largest)

uint32_t s_lastCaptureEndMs = 0;
bool     s_monKick = false;                   // start the next capture without the gap
bool     s_singleStarted = false;
uint8_t  s_singleTotal = 1;                   // captures of a Measure (fft.avg)
uint8_t  s_singleDone = 0;                    // ... already analysed
uint32_t s_lastEnvMs = 0, s_lastBattMs = 0, s_lastPlugMs = 0, s_lastLiveMs = 0;
uint32_t s_lastActivityMs = 0, s_lastTaskMs = 0;
uint32_t s_xmicChangeMs = 0;
bool     s_xmicChanged = false;               // s_xmicChangeMs valid
uint32_t s_lowBattSinceMs = 0;
bool     s_lowBattWarned = false;
uint32_t s_lastLogMs = 0;
bool     s_loggedOnce = false;
bool     s_logPending = false, s_clearBaselinePending = false;
uint8_t  s_clearBaselineProfile = 0;          // profile whose flash baseline the pending clear erases
                                              // (the user may switch profiles before it runs)

// bump test
enum BumpPhase : uint8_t { BUMP_NOISE = 0, BUMP_NOISE_WAIT, BUMP_ARM, BUMP_WAIT };
uint8_t  s_bumpPhase = BUMP_NOISE;
uint8_t  s_bumpAxis = AXIS_Z;
float    s_bumpThresholdG = BUMP_TRIGGER_G;
uint32_t s_bumpRearmMs = 0;

// calibration
float   s_calValue = NAN;
bool    s_calCapturePending = false;
float   s_cal6[6];                            // index = axis*2 + (negative ? 1 : 0)
uint8_t s_cal6Mask = 0;

// self-test
enum StItem : uint8_t { ST_DISPLAY = 0, ST_ADXL, ST_IMU, ST_ENV, ST_PDM, ST_XMIC, ST_BATT,
                        ST_ENC, ST_BLE, ST_FLASH, ST_COUNT };
const char* const ST_NAMES[ST_COUNT] = { "Display", "ADXL345", "IMU", "Environment", "PDM mic",
                                         "External mic", "Battery", "Encoder", "BLE", "Flash" };
uint8_t  s_stIndex = 0, s_stPhase = 0;
bool     s_stWait = false;                    // waiting for a self-test capture
uint32_t s_stT0 = 0, s_stT1 = 0;
int32_t  s_stEdges0 = 0;

// buzzer (lazily constructed in static storage: no heap, and no PWM
// instance is claimed unless the buzzer option is actually used)
alignas(mbed::PwmOut) uint8_t s_pwmMem[sizeof(mbed::PwmOut)];
mbed::PwmOut* s_pwm = nullptr;
uint8_t  s_beepsLeft = 0;
bool     s_beepOn = false;
uint32_t s_beepT = 0;

// ============================================================== helpers =====
inline void kick() { g_power.kickWatchdog(); }

inline uint8_t clampAxis(uint8_t a) { return a <= (uint8_t)AXIS_Z ? a : (uint8_t)AXIS_Z; }

void copyStr(char* dst, size_t cap, const char* src) {
  if (!cap) return;
  strncpy(dst, src ? src : "", cap - 1);
  dst[cap - 1] = 0;
}

void setError(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
void setError(const char* fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(g_state.lastError, sizeof(g_state.lastError), fmt, ap);
  va_end(ap);
}

void setTask(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
void setTask(const char* fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(g_state.task, sizeof(g_state.task), fmt, ap);
  va_end(ap);
}

uint32_t largestPow2(uint32_t n) {
  uint32_t p = 1;
  while ((p << 1) != 0 && (p << 1) <= n) p <<= 1;
  return n ? p : 0;
}

const char* sensorShort(uint8_t s) {
  switch (s) {
    case SENSOR_ADXL: return "ADXL345";
    case SENSOR_IMU: return "IMU";
    case SENSOR_PDM: return "PDM mic";
    case SENSOR_XMIC: return "Ext mic";
    default: return "?";
  }
}

// Task text of the running raw stream: "Streaming ADXL345" for one sensor,
// "Streaming ADXL+IMU" for several, the count when the names do not fit.
void setStreamTask() {
  const uint8_t mask = g_acq.streamMask();
  if (g_acq.streamCount() <= 1) {
    setTask("Streaming %s", sensorShort(g_acq.streamSensor()));
    return;
  }
  static const char* const kKey[SENSOR_XMIC + 1] = { "ADXL", "IMU", "PDM", "XMIC" };
  char t[32];                                          // longest: "Streaming ADXL+IMU+PDM+XMIC" (27)
  int n = snprintf(t, sizeof t, "Streaming");
  for (uint8_t s = 0; s <= SENSOR_XMIC && n < (int)sizeof t; s++)
    if (mask & sensorBit(s)) n += snprintf(t + n, sizeof t - (size_t)n, "%c%s", n > 9 ? '+' : ' ', kKey[s]);
  if (n < (int)sizeof(g_state.task)) setTask("%s", t);
  else setTask("Streaming %u sensors", (unsigned)g_acq.streamCount());
}

// Console line when a raw stream starts: "raw stream ADXL345 at 800.0 Hz, IMU at 99.8 Hz".
void logStreamStart() {
  char b[128];                                         // 4 sensors take < 100 characters
  int n = snprintf(b, sizeof b, "raw stream");
  for (uint8_t s = 0; s <= SENSOR_XMIC && n < (int)sizeof b; s++) {
    if (!(g_acq.streamMask() & sensorBit(s))) continue;
    n += snprintf(b + n, sizeof b - (size_t)n, "%s %s at %.1f Hz", n > 10 ? "," : "", sensorShort(s),
                  (double)g_acq.streamRate(s));
  }
  logf("%s", b);
}

// --------------------------------------------------------------- events ----
void emitJson(JsonWriter& w) {
  w.endObject();
  if (w.ok()) g_app.emitEvent(w.c_str());
}

JsonWriter& eventHead(JsonWriter& w, const char* ev) {
  return w.beginObject().kv("t", "event").kv("ev", ev);
}

void emitSimple(const char* ev) {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, ev);
  emitJson(w);
}

void emitError(const char* text) {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "error").kv("text", text);
  emitJson(w);
  logf("error: %s", text);
}

void emitMode() {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "mode").kv("mode", appModeName(g_state.mode));
  emitJson(w);
}

void emitCal() {
  const CalState& c = g_state.cal;
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "cal")
      .kv("type", calTypeKey(c.type))
      .kv("name", calTypeName(c.type))
      .kv("step", (uint32_t)c.step)
      .kv("steps", (uint32_t)c.steps)
      .kv("prompt", c.prompt)
      .kvb("needsValue", c.needsValue);
  if (c.needsValue) {
    w.kv("valueLabel", c.valueLabel)
        .kv("valueMin", c.valueMin, 2)
        .kv("valueMax", c.valueMax, 2)
        .kv("valueDefault", c.valueDefault, 2)
        .kv("valueStep", c.valueStep, 2);
  }
  w.kvb("busy", c.busy).kvb("done", c.done).kvb("ok", c.ok).kv("result", c.result);
  emitJson(w);
}

const char* testStatusKey(uint8_t s) {
  static const char* const K[] = { "pending", "running", "pass", "fail", "warn", "skip" };
  return s < sizeof(K) / sizeof(K[0]) ? K[s] : "pending";
}

void emitSelftest() {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "selftest").key("items").beginArray();
  for (uint8_t i = 0; i < g_state.selftestCount; i++) {
    const SelfTestItem& it = g_state.selftest[i];
    w.beginObject().kv("name", it.name).kv("status", testStatusKey(it.status)).kv("detail", it.detail).endObject();
  }
  w.endArray().kvb("done", g_state.selftestDone);
  emitJson(w);
}

void emitBump(bool done, bool cancelled = false) {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "bump").kv("hits", (uint32_t)g_state.bumpHits).kv("target", (uint32_t)g_state.bumpTarget);
  w.key("freqs").beginArray();
  if (done && g_state.bump.valid)
    for (uint8_t i = 0; i < g_state.bump.count && i < 5; i++) w.num(g_state.bump.freqHz[i], 1);
  w.endArray();
  w.kvb("done", done);
  if (cancelled) w.kvb("cancelled", true);
  emitJson(w);
}

void emitBaseline(bool done, bool cancelled = false) {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "baseline")
      .kv("count", (uint32_t)g_state.baselineProgress)
      .kv("target", (uint32_t)g_state.baselineTarget)
      .kvb("done", done)
      .kvb("valid", g_state.baselineValid);
  if (cancelled) w.kvb("cancelled", true);
  emitJson(w);
}

void emitProfile() {
  // "active" is the 0-based profile index (the dashboard shows active + 1).
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "profile").kv("active", (uint32_t)g_settings.activeProfile).kv("name", activeProfile().name);
  emitJson(w);
}

void emitCapture(const char* ev, uint32_t cid, int32_t ms) {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, ev).kv("cid", cid);
  if (ms >= 0) w.kv("ms", ms);
  emitJson(w);
}

void emitAlarm(uint8_t level, uint8_t fault, const char* text) {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "alarm").kv("level", (uint32_t)level).kv("fault", faultKey(fault)).kv("text", text);
  emitJson(w);
}

void emitAutoDiag() {
  JsonWriter w(s_evBuf, sizeof(s_evBuf));
  eventHead(w, "autodiag").kvb("on", g_state.autoDiag).kv("setup", diagSetupKey(g_settings.diagSetup));
  emitJson(w);
}

void eventToComms(const char* json) { g_comms.publishEvent(json); }

// ------------------------------------------------------------------ LED ----
void refreshLed() {
  const uint8_t lvl = g_state.alarmLevel;
  const bool showAlarm = g_settings.alarmEn && g_settings.alarmLed;
  if (g_state.mode == MODE_CALIBRATE) g_led.set(LedColor::Cyan, LedPattern::BlinkSlow);
  else if (showAlarm && lvl >= SEV_ALARM) g_led.set(LedColor::Red, LedPattern::BlinkFast);
  else if (showAlarm && lvl >= SEV_WARNING) g_led.set(LedColor::Yellow, LedPattern::BlinkSlow);
  else if (showAlarm && lvl >= SEV_WATCH) g_led.set(LedColor::Yellow, LedPattern::Pulse);
  else g_led.set(LedColor::Green, LedPattern::Pulse);
}

// --------------------------------------------------------------- buzzer ----
void buzzerWrite(bool on) {
  if (s_pwm == nullptr) {
    if (!on) return;
    s_pwm = new (s_pwmMem) mbed::PwmOut(digitalPinToPinName(MM_PIN_BUZZER));
  } else if (on) {
    s_pwm->resume();
  }
  if (on) {
    s_pwm->period_us((int)BUZZ_PERIOD_US);
    s_pwm->write(0.5f);
  } else {
    s_pwm->write(0.0f);
    s_pwm->suspend();                     // releases the PWM block + deep-sleep lock
  }
}

void beep(uint8_t count) {
  if (!g_settings.alarmBuzzer || count == 0) return;
  s_beepsLeft = count;
  s_beepT = millis() - BUZZ_OFF_MS;       // first beep starts immediately
}

void serviceBuzzer() {
  if (!s_beepOn && s_beepsLeft == 0) return;
  const uint32_t now = millis();
  if (s_beepOn) {
    if (now - s_beepT >= BUZZ_ON_MS) { buzzerWrite(false); s_beepOn = false; s_beepT = now; }
  } else if (now - s_beepT >= BUZZ_OFF_MS) {
    buzzerWrite(true);
    s_beepOn = true;
    s_beepsLeft--;
    s_beepT = now;
  }
}

void buzzerStop() {
  s_beepsLeft = 0;
  if (s_beepOn) { buzzerWrite(false); s_beepOn = false; }
}

// ------------------------------------------------------- hardware state ----
void refreshInventory() {
  uint8_t present = 0;
  if (g_adxl.present()) present |= sensorBit(SENSOR_ADXL);
  if (g_imu.present()) present |= sensorBit(SENSOR_IMU);
  if (s_pdmOk) present |= sensorBit(SENSOR_PDM);
  if (s_xmicOk) present |= sensorBit(SENSOR_XMIC);
  if (g_envs.present()) present |= sensorBit(SENSOR_ENV);
  if (s_battOk) present |= sensorBit(SENSOR_BATT);
  uint8_t en = sensorBit(SENSOR_BATT);
  if (g_settings.adxlEn) en |= sensorBit(SENSOR_ADXL);
  if (g_settings.imuEn) en |= sensorBit(SENSOR_IMU);
  if (g_settings.pdmEn) en |= sensorBit(SENSOR_PDM);
  if (g_settings.xmicEn) en |= sensorBit(SENSOR_XMIC);
  if (g_settings.envEn) en |= sensorBit(SENSOR_ENV);
  g_state.sensorsPresent = present;
  g_state.sensorsEnabled = (uint8_t)(present & en);
}

// Free a stuck I2C bus before Wire.begin(): a reset in the middle of a read
// (watchdog, upload) can leave the ADXL345 holding SDA low, and the nRF TWI
// has no automatic bus clear.  Up to 9 SCL pulses + a STOP, as GPIO.
void i2cBusRecover() {
  const uint32_t sda = (uint32_t)digitalPinToPinName(PIN_WIRE_SDA);
  const uint32_t scl = (uint32_t)digitalPinToPinName(PIN_WIRE_SCL);
  nrf_gpio_cfg_input(sda, NRF_GPIO_PIN_PULLUP);
  nrf_gpio_pin_set(scl);
  nrf_gpio_cfg(scl, NRF_GPIO_PIN_DIR_OUTPUT, NRF_GPIO_PIN_INPUT_CONNECT, NRF_GPIO_PIN_PULLUP,
               NRF_GPIO_PIN_S0D1, NRF_GPIO_PIN_NOSENSE);
  delayMicroseconds(10);
  if (!nrf_gpio_pin_read(sda)) {
    for (uint8_t i = 0; i < 9 && !nrf_gpio_pin_read(sda); i++) {
      nrf_gpio_pin_clear(scl);
      delayMicroseconds(5);
      nrf_gpio_pin_set(scl);
      delayMicroseconds(5);
    }
    // STOP condition: SDA low -> high while SCL is high
    nrf_gpio_pin_clear(scl);
    nrf_gpio_pin_clear(sda);
    nrf_gpio_cfg(sda, NRF_GPIO_PIN_DIR_OUTPUT, NRF_GPIO_PIN_INPUT_CONNECT, NRF_GPIO_PIN_PULLUP,
                 NRF_GPIO_PIN_S0D1, NRF_GPIO_PIN_NOSENSE);
    delayMicroseconds(5);
    nrf_gpio_pin_set(scl);
    delayMicroseconds(5);
    nrf_gpio_pin_set(sda);
    delayMicroseconds(5);
  }
  nrf_gpio_cfg_default(sda);
  nrf_gpio_cfg_default(scl);
}

// Boot rescue: encoder button held for ~1 s at power-up picks the next display
// driver for modules that show garbage: SH1106 <-> SSD1306 while an OLED
// answers on I2C, otherwise the next TFT variant (A > B > C > D > A; an OLED
// setting without an OLED already runs as A, so it continues with B).
// Skipped after a wake from System OFF - that wake-up IS a button press.
bool bootRescue() {
  pinMode(MM_PIN_ENC_SW, INPUT_PULLUP);
  delay(5);                               // let the pull-up charge the pin
  if (g_power.wokeFromSleep() || digitalRead(MM_PIN_ENC_SW) != LOW) return false;
  const uint32_t t0 = millis();
  while (millis() - t0 < 1000) {
    if (digitalRead(MM_PIN_ENC_SW) != LOW) return false;
    delay(10);
  }
  const uint8_t d = g_settings.dispDriver;
  if (Display::oledAnswers()) g_settings.dispDriver = d == DRV_SSD1306 ? DRV_SH1106 : DRV_SSD1306;
  else if (!driverIsTft(d)) g_settings.dispDriver = DRV_TFT_B;
  else g_settings.dispDriver = d == DRV_TFT_D ? (uint8_t)DRV_TFT_A : (uint8_t)(d + 1);
  if (storage::available()) storage::saveSettings(g_settings);
  return true;
}

void loadProfileData() {
  const uint8_t p = g_settings.activeProfile;
  // A clear that is still waiting for the capture to end counts as done.
  const bool clearing = s_clearBaselinePending && s_clearBaselineProfile == p;
  s_baselineOk = !clearing && storage::loadBaseline(p, s_baseline) && baselineValid(s_baseline);
  g_state.baselineValid = s_baselineOk;
  g_state.baselineProgress = s_baselineOk ? s_baseline.count : 0;
  g_state.baselineTarget = s_baselineOk ? s_baseline.count : 0;
  BumpResult b;
  memset(&b, 0, sizeof(b));
  if (storage::loadBump(p, b) && b.valid) g_state.bump = b;
  else { memset(&g_state.bump, 0, sizeof(g_state.bump)); g_state.bump.valid = false; }
  g_state.bumpHits = g_state.bump.valid ? g_state.bump.hits : 0;
  g_state.bumpTarget = 0;
}

bool saveSettingsNow() {
  bool ok = true;
  if (storage::available()) {
    kick();
    ok = storage::saveSettings(g_settings);
    kick();
  }
  settingsClearDirty();
  if (!ok) {
    setError("Settings save failed");
    emitError(g_state.lastError);
  }
  return ok;
}

// ------------------------------------------------- Automatic Diagnostic ----
// One "autodiag" event per change of on/off or diag.setup, whoever made it
// (a link, the UI, "set diag.setup", the recording that stopped).
void syncAutoDiagEvent() {
  const uint8_t setup = g_settings.diagSetup < DIAG_SETUP_COUNT ? g_settings.diagSetup : (uint8_t)DIAG_SETUP_AUTO;
  if (g_state.autoDiag == s_adSentOn && setup == s_adSentSetup) return;
  s_adSentOn = g_state.autoDiag;
  s_adSentSetup = setup;
  emitAutoDiag();
}

// "No diagnosis": what LIVE, DIAG, the trend log and the UI read as n/a.
void clearDiagnosis(DiagnosisResult& d) {
  memset(&d, 0, sizeof d);
  d.valid = false;
  d.anomaly = NAN;
}

// Automatic Diagnostic off: findings cleared (also on a HOLD screen), alarm
// back to OK (alarm_clear if one was raised).  stopRecording: end the
// recording that starting it began.
void autoDiagOff(bool stopRecording) {
  if (!g_state.autoDiag) return;
  g_state.autoDiag = false;
  const bool rec = s_autoDiagRec;
  s_autoDiagRec = false;
  clearDiagnosis(s_res.diag);
  clearDiagnosis(g_state.diag);
  s_combinedLevel = s_currentLevel = SEV_INFO;
  s_newAlarm = false;
  const uint8_t prev = g_state.alarmLevel;
  g_state.alarmLevel = SEV_INFO;
  g_state.alarmLatched = false;
  buzzerStop();
  if (prev > SEV_INFO) emitSimple("alarm_clear");
  refreshLed();
  logf("Automatic Diagnostic stopped");
  syncAutoDiagEvent();
  if (stopRecording && rec) g_app.setMonitoring(false);   // re-enters here: already off
}

// ----------------------------------------------------------------- modes ----
void enterMode(uint8_t m) {
  if (g_state.mode == m) return;
  g_state.mode = m;
  if (m == MODE_IDLE) autoDiagOff(false);   // the recording ended: so did Automatic Diagnostic
  if (m == MODE_IDLE || m == MODE_MONITOR) {
    g_state.task[0] = 0;
    g_state.progress = 0;
  }
  emitMode();
  refreshLed();
  g_comms.publishLive(true);
}

void returnToPrev() {
  g_state.capturing = false;
  enterMode(g_state.prevMode == MODE_MONITOR ? MODE_MONITOR : MODE_IDLE);
}

// Start a task mode from IDLE or MONITOR (a monitoring capture in flight is
// dropped; monitoring resumes when the task ends).
bool takeOver(uint8_t newMode) {
  const uint8_t m = g_state.mode;
  if (m == newMode) { setError("%s already running", appModeName(m)); return false; }
  if (m != MODE_IDLE && m != MODE_MONITOR) { setError("Busy: %s", appModeName(m)); return false; }
  g_acq.abort();
  g_state.capturing = false;
  g_state.progress = 0;
  g_state.prevMode = m;
  enterMode(newMode);
  return true;
}

// Capture with temporarily different record lengths (calibration, self-test,
// bump noise).  Acquisition reads the lengths from g_settings in start(), so
// they are swapped in for exactly that call (single-threaded, no save can
// happen in between).  0 = keep the configured value.
bool startCaptureWith(const CaptureRequest& r, uint16_t adxlN, uint16_t imuN, uint16_t pdmN, uint16_t xmicN) {
  Settings& s = g_settings;
  const uint16_t a = s.adxlN, i = s.imuN, p = s.pdmN, x = s.xmicN;
  if (adxlN) s.adxlN = adxlN;
  if (imuN) s.imuN = imuN;
  if (pdmN) s.pdmN = pdmN;
  if (xmicN) s.xmicN = xmicN;
  const bool ok = g_acq.start(r);
  s.adxlN = a; s.imuN = i; s.pdmN = p; s.xmicN = x;
  return ok;
}

bool xmicSettled() {
  return !s_xmicChanged || (millis() - s_xmicChangeMs) >= PLUG_SETTLE_MS;
}

CaptureRequest analysisRequest() {
  const uint8_t en = g_state.sensorsEnabled;
  CaptureRequest r;
  r.adxl = (en & sensorBit(SENSOR_ADXL)) != 0;
  r.imu = (en & sensorBit(SENSOR_IMU)) != 0;
  r.pdm = (en & sensorBit(SENSOR_PDM)) != 0;
  r.xmic = (en & sensorBit(SENSOR_XMIC)) != 0 && (!g_settings.xmicDetect || g_state.xmicPlugged) && xmicSettled();
  return r;
}

uint8_t requestMask(const CaptureRequest& r) {
  return (uint8_t)((r.adxl ? sensorBit(SENSOR_ADXL) : 0) | (r.imu ? sensorBit(SENSOR_IMU) : 0) |
                   (r.pdm ? sensorBit(SENSOR_PDM) : 0) | (r.xmic ? sensorBit(SENSOR_XMIC) : 0));
}

bool startAnalysisCapture() {
  const CaptureRequest r = analysisRequest();
  if (!(r.adxl || r.imu || r.pdm || r.xmic)) { setError("No sensor enabled"); return false; }
  if (!g_acq.start(r)) { setError("Capture did not start"); return false; }
  g_state.capturing = true;
  g_state.progress = 0;
  setTask("Measuring");
  emitCapture("capture_start", g_acq.data().captureId, -1);
  g_led.flash(LedColor::Blue, 40);
  return true;
}

// Read the plug-detect node (SAADC single shot; only while no mic capture owns
// the SAADC).  Records the time of a change so mic data around it is skipped.
void checkPlug() {
  if (!s_xmicOk || saadcBusy()) return;
  const float v = g_xmic.biasVolts();
  if (isnan(v)) return;
  const bool p = v > MM_XMIC_PLUG_MIN_V && v < MM_XMIC_PLUG_MAX_V;
  if (p != g_state.xmicPlugged) {
    g_state.xmicPlugged = p;
    s_xmicChangeMs = millis();
    s_xmicChanged = true;
    g_ui.toast(p ? "Ext mic connected" : "Ext mic not found");
    logf("ext mic %s (AO %.2f V)", p ? "connected" : "not found", (double)v);
  }
}

const VibrationResult* primaryVib(const Results& r) {
  if (r.adxl.valid) return &r.adxl;
  if (r.imu.valid) return &r.imu;
  return nullptr;
}

const AcousticResult* primaryMic(const Results& r, bool* external) {
  if (r.xmic.valid) { if (external) *external = true; return &r.xmic; }
  if (r.pdm.valid) { if (external) *external = false; return &r.pdm; }
  return nullptr;
}

void copyResultsToState() {
  g_state.adxl = s_res.adxl;
  g_state.imu = s_res.imu;
  g_state.xmic = s_res.xmic;
  g_state.pdm = s_res.pdm;
  g_state.diag = s_res.diag;
}

// ------------------------------------------------------------ trend log ----
uint16_t scaleU16(float v, float k) {
  if (isnan(v) || v < 0) return 0xFFFF;
  const float s = v * k + 0.5f;
  return s >= 65534.0f ? (uint16_t)65534 : (uint16_t)s;
}

bool writeLog(bool manual) {
  if (!storage::available() || !s_resValid) return false;
  LogRecord rec;
  memset(&rec, 0, sizeof(rec));
  const MachineProfile& p = activeProfile();
  const uint32_t unix = g_app.nowUnix();
  uint8_t flags = 0;
  if (unix) { rec.time = unix; flags |= LOGF_TIME_VALID; }
  else rec.time = (millis() - g_state.bootMs) / 1000u;
  rec.profile = g_settings.activeProfile;
  rec.point = p.point;
  if (g_state.alarmLevel >= SEV_WARNING) flags |= LOGF_ALARM;
  if (manual) flags |= LOGF_MANUAL;
  if (s_baselineOk) flags |= LOGF_BASELINE;
  rec.level = s_combinedLevel;

  rec.velRms_x100 = rec.accRms_x1000 = rec.accPeak_x1000 = rec.kurt_x100 = rec.crest_x100 = 0xFFFF;
  rec.amp1x_x100 = rec.amp2x_x100 = 0xFFFF;
  const VibrationResult* v = primaryVib(s_res);
  if (v) {
    const AxisFeatures& a = v->axis[clampAxis(v->primaryAxis)];
    rec.velRms_x100 = scaleU16(v->overallVel, 100.0f);
    rec.accRms_x1000 = scaleU16(a.accRms, 1000.0f);
    rec.accPeak_x1000 = scaleU16(a.accPeak, 1000.0f);
    rec.kurt_x100 = scaleU16(a.kurtosis, 100.0f);
    rec.crest_x100 = scaleU16(a.crest, 100.0f);
    rec.amp1x_x100 = scaleU16(a.orders[ORD_1X], 100.0f);
    rec.amp2x_x100 = scaleU16(a.orders[ORD_2X], 100.0f);
    const float rpm = v->speed.hz * 60.0f;
    rec.rpm = (!isnan(rpm) && rpm > 0) ? (rpm >= 65535.0f ? (uint16_t)65535 : (uint16_t)(rpm + 0.5f)) : 0;
  }
  // Without a diagnosis (Automatic Diagnostic off) the record keeps the
  // measurement values: topFault 0, topConf 0, health 0xFF and anomaly 0xFF (n/a).
  const DiagnosisResult& d = s_res.diag;
  if (d.valid && d.count > 0) { rec.topFault = d.findings[0].fault; rec.topConf = d.findings[0].confidence; }
  rec.health = d.valid ? d.health : 0xFF;
  bool ext = false;
  const AcousticResult* m = primaryMic(s_res, &ext);
  rec.micDbA_x10 = m ? scaleU16(m->levelDbA, 10.0f) : 0xFFFF;
  if (m && ext) flags |= LOGF_XMIC;
  const float t = g_state.env.valid ? g_state.env.tempC : NAN;
  if (isnan(t)) rec.temp_x100 = INT16_MIN;
  else {
    float tt = t * 100.0f;
    if (tt > 32767.0f) tt = 32767.0f;
    if (tt < -32767.0f) tt = -32767.0f;
    rec.temp_x100 = (int16_t)lroundf(tt);
  }
  if (!d.valid || isnan(d.anomaly)) rec.anomaly_x10 = 0xFF;
  else {
    const float a10 = d.anomaly * 10.0f + 0.5f;
    rec.anomaly_x10 = a10 >= 254.0f ? (uint8_t)254 : (a10 < 0 ? (uint8_t)0 : (uint8_t)a10);
  }
  rec.flags = flags;

  kick();
  const bool ok = storage::logAppend(rec);   // may erase a page (~85 ms)
  kick();
  if (!ok) { setError("Log write failed"); emitError(g_state.lastError); }
  return ok;
}

void maybeLog(bool manual) {
  if (!g_settings.logEn || !storage::available()) return;
  const uint32_t now = millis();
  const uint32_t interval = (uint32_t)(g_settings.logIntervalMin ? g_settings.logIntervalMin : 1) * 60000UL;
  const bool due = manual || !s_loggedOnce || (now - s_lastLogMs) >= interval ||
                   (s_newAlarm && g_settings.logOnAlarm);
  if (!due) return;
  if (writeLog(manual)) { s_loggedOnce = true; s_lastLogMs = now; }
}

void pushHistory() {
  const VibrationResult* v = primaryVib(s_res);
  const AcousticResult* m = primaryMic(s_res, nullptr);
  g_state.histVel[g_state.histHead] = v ? v->overallVel : NAN;
  g_state.histDb[g_state.histHead] = m ? m->levelDbA : NAN;
  g_state.histHead = (uint8_t)((g_state.histHead + 1) % MM_HISTORY_N);
  if (g_state.histCount < MM_HISTORY_N) g_state.histCount++;
}

void invalidateMissingSpectra() {
  if (!s_res.adxl.valid) for (uint8_t s = SLOT_ADXL_X; s <= SLOT_ADXL_ENV; s++) g_spectra.invalidate(s);
  if (!s_res.imu.valid) for (uint8_t s = SLOT_IMU_X; s <= SLOT_IMU_Z; s++) g_spectra.invalidate(s);
  if (!s_res.pdm.valid) { g_spectra.invalidate(SLOT_PDM); g_spectra.invalidate(SLOT_PDM_ENV); }
  if (!s_res.xmic.valid) { g_spectra.invalidate(SLOT_XMIC); g_spectra.invalidate(SLOT_XMIC_ENV); }
}

// ------------------------------------------------- calibration helpers ----
void axisStats(const int16_t* xyz, uint32_t n, float lsb, float mean[3], float sd[3]) {
  for (uint8_t a = 0; a < 3; a++) {
    const dsp::TimeStats t = dsp::timeStatsI16(xyz + a, n, 3, lsb, 0.0f);
    mean[a] = t.mean;
    sd[a] = t.rms;
  }
}

void calPrompt(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
void calPrompt(const char* fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(g_state.cal.prompt, sizeof(g_state.cal.prompt), fmt, ap);
  va_end(ap);
}

void calFinish(bool ok, const char* fmt, ...) __attribute__((format(printf, 2, 3)));
void calFinish(bool ok, const char* fmt, ...) {
  CalState& c = g_state.cal;
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(c.result, sizeof(c.result), fmt, ap);
  va_end(ap);
  c.busy = false;
  c.done = true;
  c.ok = ok;
  if (ok) {
    c.step = c.steps;
    calPrompt("Done");
    saveSettingsNow();                    // acquisition is idle here
  } else {
    calPrompt("Calibration failed");
  }
  s_calCapturePending = false;
  emitCal();
  logf("cal %s: %s %s", calTypeKey(c.type), ok ? "ok" : "failed", c.result);
  g_ui.toast(ok ? "Calibration saved" : "Calibration failed", 2000);
  returnToPrev();
}

const char* orientName(uint8_t idx) {
  static const char* const N[6] = { "+X", "-X", "+Y", "-Y", "+Z", "-Z" };
  return idx < 6 ? N[idx] : "?";
}

uint8_t nextMissing6() {
  static const uint8_t ORDER[6] = { 4, 5, 0, 1, 2, 3 };   // +Z -Z +X -X +Y -Y
  for (uint8_t i = 0; i < 6; i++)
    if (!(s_cal6Mask & (1u << ORDER[i]))) return ORDER[i];
  return 0xFF;
}

uint8_t popcount8(uint8_t v) {
  uint8_t c = 0;
  while (v) { c += v & 1u; v >>= 1; }
  return c;
}

// ---------------------------------------------------- self-test helpers ----
void stDone(uint8_t status, const char* fmt, ...) __attribute__((format(printf, 2, 3)));
void stDone(uint8_t status, const char* fmt, ...) {
  SelfTestItem& it = g_state.selftest[s_stIndex];
  it.status = status;
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(it.detail, sizeof(it.detail), fmt, ap);
  va_end(ap);
  emitSelftest();
  s_stIndex++;
  s_stPhase = 0;
  s_stWait = false;
  g_state.selftestKnob = false;
}

void stDetail(const char* text) {
  copyStr(g_state.selftest[s_stIndex].detail, sizeof(g_state.selftest[0].detail), text);
  emitSelftest();
}

void scheduleAnalysisCapture();           // below App::loop()

// Drain the TX queues of both links for up to `ms` (no command execution).
void flushLinks(uint32_t ms) {
  const uint32_t t0 = millis();
  do {
    kick();
    Link* u = g_comms.usb();
    Link* b = g_comms.ble();
    if (u) u->service();
    if (b) b->service();
    delay(5);
  } while (millis() - t0 < ms);
}

// Show a toast for a moment before powering down.  Returns false if the user
// turned or pressed the knob meanwhile (auto-sleep is then cancelled).
bool sleepCountdown(const char* text, uint32_t ms, bool cancellable) {
  g_ui.toast(text, (uint16_t)(ms + 300));
  const uint32_t act0 = g_encoder.lastActivityMs();
  const uint32_t t0 = millis();
  while (millis() - t0 < ms) {
    kick();
    g_ui.loop();
    if (cancellable && g_encoder.lastActivityMs() != act0) return false;
    delay(5);
  }
  return true;
}

} // namespace

// =================================================================== boot ===
void App::begin() {
  memset(&g_state, 0, sizeof(g_state));
  g_state.bootMs = millis();
  g_state.mode = g_state.prevMode = MODE_IDLE;
  g_state.alarmLevel = SEV_INFO;
  g_state.env.tempC = g_state.env.humidity = g_state.env.pressureHpa = NAN;
  g_state.diag.anomaly = NAN;
  g_state.tiltPitch = g_state.tiltRoll = NAN;
  g_state.bump.valid = false;
  for (uint8_t i = 0; i < MM_HISTORY_N; i++) g_state.histVel[i] = g_state.histDb[i] = NAN;
  memset(&s_res, 0, sizeof(s_res));
  s_res.diag.anomaly = NAN;

  // USB CDC: never wait for a host - the device normally runs on battery.
  Serial.begin(115200);
  g_power.begin();
  g_power.setSensorRail(true);

  // Buses.  Wire.begin() re-creates the mbed I2C object at 100 kHz, so the
  // clock must be set after it (and setClock before begin is ignored).
  i2cBusRecover();
  Wire.begin();
  Wire.setClock(MM_I2C_CLOCK_HZ);
  Wire1.begin();
  Wire1.setClock(400000);

  // Settings (defaults + save when nothing valid is stored yet).
  g_state.storageOk = storage::begin();
  const bool loaded = g_state.storageOk && storage::loadSettings(g_settings);
  const uint16_t storedVersion = loaded ? g_settings.version : 0;
  bool migrated = false;
  if (!loaded) {
    settingsLoadDefaults(false);
    if (g_state.storageOk) storage::saveSettings(g_settings);
  } else {
    migrated = settingsMigrate(g_settings);  // before ValidateAll (it stamps the version)
  }
  settingsValidateAll();
  if (migrated) storage::saveSettings(g_settings);
  settingsClearDirty();
  (void)settingsTakeApplyFlags();

  const bool rescued = bootRescue();

  // Display first, so the splash can report the (slow) sensor detection.
  // The TFT shares nothing with I2C but takes the SPI pins, so it is the
  // fallback for a missing OLED only while the ADXL345 is not set to SPI.
  g_state.displayOk = g_display.begin(g_settings.dispDriver, g_settings.dispFlip != 0, g_settings.dispContrast,
                                      g_settings.adxlBus != 2);
  Wire.setClock(MM_I2C_CLOCK_HZ);         // U8g2's init calls Wire.begin() again (-> 100 kHz)
  const bool splash = g_state.displayOk && (g_settings.dispSplash || rescued);
  if (rescued) {
    char t[32];
    snprintf(t, sizeof t, "Display: %s", Display::driverName(g_display.driver()));
    g_ui.splash(t);
    const uint32_t t0 = millis();
    while (digitalRead(MM_PIN_ENC_SW) == LOW && millis() - t0 < 8000) delay(10);
  }

  if (splash) g_ui.splash("Accelerometer...");
  g_adxl.begin(g_display.isTft() ? 1 : g_settings.adxlBus);   // TFT on the SPI pins: ADXL345 on I2C only
  if (splash) g_ui.splash("Onboard IMU...");
  g_imu.begin();                          // Rev2: ~1 s BMI270 config upload
  Wire1.setClock(400000);                 // the BMI270 library re-begins Wire1 at 100 kHz
  if (splash) g_ui.splash("Sensors...");
  g_envs.begin();
  s_pdmOk = g_pdm.begin();
  s_xmicOk = g_xmic.begin();
  g_xmic.setDirect(g_settings.xmicInput == 0);   // KY-037 AO straight on A0, or via the circuit
  g_state.xmicPlugged = s_xmicOk && g_xmic.plugged();
  s_battOk = g_batt.begin();
  g_batt.setCutoff(g_settings.pwrCutoffV);
  g_batt.update(g_settings.cal.battScale, g_settings.pwrChgDet != 0);
  g_state.batt = g_batt.status();

  copyStr(g_state.adxlBus, sizeof(g_state.adxlBus), g_adxl.busName());
  copyStr(g_state.imuName, sizeof(g_state.imuName), g_imu.chipName());
  copyStr(g_state.envNames, sizeof(g_state.envNames), g_envs.names());
  g_state.boardRev = g_imu.boardRev();
  if (g_state.boardRev == 0) {           // IMU missing: the humidity sensor tells too
    if (strstr(g_envs.names(), "HS3003")) g_state.boardRev = 2;
    else if (strstr(g_envs.names(), "HTS221")) g_state.boardRev = 1;
  }
  refreshInventory();

  dsp::fftInit();

  if (splash) g_ui.splash(g_settings.bleEn ? "Bluetooth..." : "Starting...");
  g_comms.begin(g_settings.bleEn != 0, bleName());
  if (!hook_) setEventHook(&eventToComms);   // Comms normally installs its own
  g_state.bleOk = g_comms.bleReady();

  g_encoder.begin();
  g_encoder.configure(g_settings.encReverse != 0, (uint8_t)g_settings.encSteps, g_settings.encAccel != 0,
                      g_settings.encLongMs);
  g_led.begin();
  g_led.enable(g_settings.ledStatus != 0);
  g_power.setPowerLed(g_settings.pwrLed != 0);
  g_acq.begin(&g_adxl, &g_imu, &g_pdm, &g_xmic);
  g_ui.begin();

  loadProfileData();

  s_lastActivityMs = millis();
  g_power.enableWatchdog(WDT_TIMEOUT_MS);
  refreshLed();

  if (g_settings.adxlEn && !g_adxl.present()) {
    setError("ADXL345 not found");
    emitError(g_state.lastError);
  }
  if (g_settings.monAuto) {
    const CaptureRequest r = analysisRequest();
    if (r.adxl || r.imu || r.pdm || r.xmic) setMonitoring(true);
  }
  // diag.auto: Automatic Diagnostic from power-up (records too, if Auto
  // record did not start already).  Off by default: manual analysis first.
  s_adSentOn = false;
  s_adSentSetup = g_settings.diagSetup;
  if (g_settings.diagAuto) {
    const CaptureRequest r = analysisRequest();
    if (r.adxl || r.imu || r.pdm || r.xmic) {
      startAutoDiag(-1);
      g_ui.goHome();                        // disp.home may be the Diagnosis, shown only now
    }
  }

  logf("%s %s (%s) | board Rev%u | ADXL345 %s | IMU %s | env %s | display %s | flash %s | BLE %s | reset: %s",
       MM_PRODUCT_NAME, MM_FW_VERSION, MM_BUILD_DATE, (unsigned)g_state.boardRev, g_state.adxlBus,
       g_state.imuName, g_state.envNames, g_state.displayOk ? Display::driverName(g_display.driver()) : "missing",
       g_state.storageOk ? "ok" : "RAM only", g_state.bleOk ? bleName() : "off", g_power.resetReasonText());
  if (migrated)
    logf("settings upgraded from v%u to v%u (calibration and profiles kept)", (unsigned)storedVersion,
         (unsigned)MM_SETTINGS_VERSION);
}

// ============================================================== main loop ===
void App::loop() {
  kick();
  g_comms.poll();
  g_acq.service();
  if (g_acq.done()) processCapture();

  const uint32_t now = millis();
  if (g_acq.busy() && g_state.mode != MODE_STREAM) {
    g_state.capturing = true;
    if (g_state.mode == MODE_CALIBRATE) g_state.progress = g_acq.progress();
  }
  servicePeriodic();                      // gates its I/O on !g_acq.busy() itself
  applySettings(settingsTakeApplyFlags());
  g_state.recordMask = requestMask(analysisRequest());   // what Record captures (UI chips)
  syncAutoDiagEvent();                    // e.g. diag.setup changed by "set" or the menu

  switch (g_state.mode) {
    case MODE_MONITOR:
    case MODE_SINGLE: scheduleAnalysisCapture(); break;
    case MODE_BASELINE: serviceBaseline(); break;
    case MODE_BUMP: serviceBump(); break;
    case MODE_CALIBRATE: serviceCalibration(); break;
    case MODE_SELFTEST: serviceSelfTest(); break;
    case MODE_STREAM:
      if (now - s_lastTaskMs >= TASK_TEXT_PERIOD_MS) {
        s_lastTaskMs = now;
        setStreamTask();
      }
      break;
    default: break;
  }

  g_acq.service();                        // (LIVE packets: published by g_comms.poll())
  g_ui.loop();
  g_acq.service();
  g_led.update();
  serviceBuzzer();
}

// Baseline learning is a series of ordinary analysis captures (features are
// accumulated in processCapture()); only the scheduling lives here.
void App::serviceBaseline() {
  scheduleAnalysisCapture();
}

namespace {
// Capture scheduling of the analysis modes (MONITOR, SINGLE, BASELINE).
void scheduleAnalysisCapture() {
  const uint8_t m = g_state.mode;
  const uint32_t now = millis();
  if (g_acq.busy() || g_acq.done()) {
    // progress of the running capture (BASELINE: overall learning progress,
    // SINGLE with fft.avg > 1: of all its captures)
    const float p = g_acq.progress();
    if (m == MODE_BASELINE && g_state.baselineTarget)
      g_state.progress = ((float)g_state.baselineProgress + p) / (float)g_state.baselineTarget;
    else if (m == MODE_SINGLE && s_singleTotal > 1)
      g_state.progress = ((float)s_singleDone + p) / (float)s_singleTotal;
    else
      g_state.progress = p;
    return;
  }
  if (m == MODE_SINGLE) {
    if (s_singleStarted) return;
    if (startAnalysisCapture()) {
      s_singleStarted = true;
      if (s_singleTotal > 1) {               // "Measuring 2/4": fft.avg captures, averaged
        setTask("Measuring %u/%u", (unsigned)(s_singleDone + 1), (unsigned)s_singleTotal);
        g_state.progress = (float)s_singleDone / (float)s_singleTotal;
      }
    } else {
      g_ui.toast(g_state.lastError, 2000);
      emitError(g_state.lastError);
      returnToPrev();
    }
    return;
  }
  // MONITOR / BASELINE: next capture after mon.gap seconds
  const uint32_t gapMs = (uint32_t)g_settings.monGapS * 1000UL;
  const uint32_t since = now - s_lastCaptureEndMs;
  if (s_monKick || s_lastCaptureEndMs == 0 || since >= gapMs) {
    s_monKick = false;
    if (!startAnalysisCapture()) {
      g_ui.toast(g_state.lastError, 2000);
      emitError(g_state.lastError);
      if (m == MODE_BASELINE) { emitBaseline(false, true); returnToPrev(); }
      else enterMode(MODE_IDLE);
    }
  } else if (now - s_lastTaskMs >= TASK_TEXT_PERIOD_MS) {
    s_lastTaskMs = now;
    const uint32_t left = (gapMs - since + 999u) / 1000u;
    if (m == MODE_BASELINE) setTask("Baseline %u/%u", (unsigned)g_state.baselineProgress, (unsigned)g_state.baselineTarget);
    else setTask("Next in %lu s", (unsigned long)left);
    g_state.capturing = false;
    if (m == MODE_MONITOR) g_state.progress = gapMs ? (float)since / (float)gapMs : 0.0f;
  }
}
} // namespace

// ======================================================= periodic jobs =====
void App::servicePeriodic() {
  const uint32_t now = millis();
  const bool busy = g_acq.busy();

  // Live tilt: copy what the acquisition saw; poll the ADXL only when idle.
  if (now - s_lastLiveMs >= LIVE_PERIOD_MS) {
    s_lastLiveMs = now;
    if (!busy) g_acq.pollLive();
    if (g_acq.latestValid()) {
      g_acq.latestAccG(g_state.liveAccG);
      g_state.liveAccValid = true;
      const float x = g_state.liveAccG[0], y = g_state.liveAccG[1], z = g_state.liveAccG[2];
      g_state.tiltPitch = atan2f(x, sqrtf(y * y + z * z)) * 57.29578f;
      g_state.tiltRoll = atan2f(y, z) * 57.29578f;
    } else {
      g_state.liveAccValid = false;
    }
  }

  // A block capture needs the loop: nothing below may run during it.  The
  // battery (a < 1 ms SAADC read) is still watched during the open-ended
  // ones - raw streams and a bump test waiting for the next tap.
  if (busy && !g_acq.streaming() && !g_acq.waitingForTrigger()) return;

  if (now - s_lastBattMs >= MM_BATT_PERIOD_MS) {
    s_lastBattMs = now;
    g_batt.update(g_settings.cal.battScale, g_settings.pwrChgDet != 0);
    g_state.batt = g_batt.status();
    const BatteryStatus& b = g_state.batt;
    const bool onBattery = b.present && !b.usbPowered && b.volts > MM_BATT_PRESENT_MIN_V;
    if (onBattery && b.volts < g_settings.pwrCutoffV) {
      if (s_lowBattSinceMs == 0) s_lowBattSinceMs = now | 1u;
      else if (now - s_lowBattSinceMs >= LOWBATT_SLEEP_MS) {
        // Protect the cell: save, tell the user, power down.
        logf("battery %.2f V < cut-off %.2f V: sleeping", (double)b.volts, (double)g_settings.pwrCutoffV);
        g_acq.abort();
        sleepCountdown("Battery empty - sleeping", 2500, false);
        sleepNow();
      }
    } else {
      s_lowBattSinceMs = 0;
    }
    if (onBattery && b.volts < g_settings.pwrCutoffV + LOWBATT_WARN_MARGIN && !s_lowBattWarned) {
      s_lowBattWarned = true;
      g_ui.toast("Battery low", 3000);
      logf("battery low: %.2f V", (double)b.volts);
    } else if (!onBattery || b.volts > g_settings.pwrCutoffV + 2.0f * LOWBATT_WARN_MARGIN) {
      s_lowBattWarned = false;
    }
  }

  if (busy) return;

  if (g_settings.envEn && g_envs.present() &&
      (s_lastEnvMs == 0 || now - s_lastEnvMs >= (uint32_t)g_settings.envPeriodS * 1000UL)) {
    s_lastEnvMs = now | 1u;
    EnvReading e;
    if (g_envs.read(e)) g_state.env = e;   // blocking, <= ~40 ms
    kick();
  }

  if (now - s_lastPlugMs >= PLUG_PERIOD_MS) {
    s_lastPlugMs = now;
    checkPlug();
  }

  if (settingsDirty() && now - settingsDirtySinceMs() >= MM_SETTINGS_SAVE_DELAY_MS) saveSettingsNow();

  if (s_clearBaselinePending) {
    s_clearBaselinePending = false;
    kick();
    storage::clearBaseline(s_clearBaselineProfile);
    kick();
  }
  if (s_logPending) {
    s_logPending = false;
    writeLog(true);
  }

  if (g_state.timeSynced && now - g_state.msAtSync >= CLOCK_REANCHOR_MS) {
    const uint32_t secs = (now - g_state.msAtSync) / 1000u;
    g_state.unixAtSync += secs;
    g_state.msAtSync += secs * 1000u;
  }

  // Auto-sleep: idle, and nobody touched the knob or talked to us that long.
  if (g_comms.bleConnected() || g_comms.usbConnected()) s_lastActivityMs = now;
  if (g_settings.pwrSleepMin > 0 && g_state.mode == MODE_IDLE) {
    uint32_t idle = now - s_lastActivityMs;
    const uint32_t enc = now - g_encoder.lastActivityMs();
    if (enc < idle) idle = enc;
    if (idle >= (uint32_t)g_settings.pwrSleepMin * 60000UL) {
      if (sleepCountdown("Sleeping - turn knob", 2000, true)) {
        logf("auto-sleep after %u min idle", (unsigned)g_settings.pwrSleepMin);
        sleepNow();
      }
      s_lastActivityMs = millis();        // knob touched: stay awake
    }
  }
}

// ===================================================== analysis pipeline ====
void App::processCapture() {
  const CaptureData& d = g_acq.data();
  g_acq.clearDone();
  g_state.capturing = false;
  s_lastCaptureEndMs = millis();
  kick();

  // The SAADC is free again: a plug change during the capture invalidates
  // the external mic record (checked in runAnalysis via xmicSettled()).
  checkPlug();

  // IDLE / STREAM: a stale capture (the mode changed meanwhile) - dropped.
  if (g_state.mode == MODE_IDLE || g_state.mode == MODE_STREAM) return;

  // ---------------------------------------------- task captures -------------
  if (g_state.mode == MODE_BUMP) {
    if (s_bumpPhase == BUMP_NOISE_WAIT) {
      float sd = 0.0f;
      if (d.adxl && d.adxlN >= 64) {
        const dsp::TimeStats t = dsp::timeStatsI16(d.adxl + s_bumpAxis, d.adxlN, 3, d.adxlLsbG, 0.0f);
        sd = t.rms;
      }
      // trigger ~0.3 g above the noise peak (about 4 sigma)
      s_bumpThresholdG = BUMP_TRIGGER_G + 4.0f * sd;
      s_bumpPhase = BUMP_ARM;
      s_bumpRearmMs = millis();
      logf("bump: noise %.3f g -> trigger %.2f g", (double)sd, (double)s_bumpThresholdG);
      return;
    }
    if (s_bumpPhase != BUMP_WAIT || s_bump == nullptr) return;
    bool clipped = false;
    if (d.adxl) {
      const int16_t clip = d.adxlClip;
      for (uint32_t i = 0; i < (uint32_t)d.adxlN * 3u && !clipped; i++) {
        const int16_t v = d.adxl[i];
        clipped = (v >= clip) || (v <= -clip);
      }
    }
    if (!d.adxl || clipped) {
      g_ui.toast(clipped ? "Clipped - tap softer" : "No data - tap again", 1500);
      s_bumpPhase = BUMP_ARM;
      s_bumpRearmMs = millis() + BUMP_REARM_MS;
      emitBump(false);
      return;
    }
    const uint8_t ax = clampAxis(s_bumpAxis);
    s_bump->addHit(d.adxl, d.adxlN, 3, ax, d.adxlFs, d.adxlLsbG * g_settings.cal.adxlGain[ax]);
    kick();
    g_state.bumpHits = s_bump->hits();
    g_state.progress = g_state.bumpTarget ? (float)g_state.bumpHits / (float)g_state.bumpTarget : 1.0f;
    if (g_state.bumpHits >= g_state.bumpTarget) {
      BumpResult r;
      memset(&r, 0, sizeof(r));
      const bool found = s_bump->finalize(r, nowUnix()) && r.valid;
      s_bump = nullptr;                   // the arena goes back to the microphones
      if (found) {
        g_state.bump = r;
        kick();
        storage::saveBump(g_settings.activeProfile, r);
        kick();
        g_ui.toast("Bump test done", 2000);
        logf("bump: %u natural frequencies, first %.1f Hz", (unsigned)r.count, (double)(r.count ? r.freqHz[0] : 0.0f));
      } else {
        setError("No natural frequency found");
        g_ui.toast(g_state.lastError, 2000);
        emitError(g_state.lastError);
      }
      emitBump(true);
      returnToPrev();
    } else {
      emitBump(false);
      s_bumpPhase = BUMP_ARM;
      s_bumpRearmMs = millis() + BUMP_REARM_MS;
    }
    return;
  }

  if (g_state.mode == MODE_CALIBRATE) {
    CalState& c = g_state.cal;
    c.busy = false;
    const Calibration& cal = g_settings.cal;
    switch (c.type) {
      case CAL_ADXL_FLAT:
      case CAL_IMU_FLAT: {
        const bool imu = c.type == CAL_IMU_FLAT;
        const int16_t* x = imu ? d.imu : d.adxl;
        const uint32_t n = imu ? d.imuN : d.adxlN;
        const float lsb = imu ? d.imuLsbG : d.adxlLsbG;
        if (!x || n < 64) { calPrompt("No data from the sensor - confirm to retry"); break; }
        float mean[3], sd[3];
        axisStats(x, n, lsb, mean, sd);
        const float maxSd = fmaxf(sd[0], fmaxf(sd[1], sd[2]));
        if (maxSd > CAL_STILL_SD_G) { calPrompt("Moving (%.3f g). Keep it still, then confirm", (double)maxSd); break; }
        uint8_t g = 0;
        for (uint8_t a = 1; a < 3; a++) if (fabsf(mean[a]) > fabsf(mean[g])) g = a;
        if (fabsf(mean[g]) < 0.8f || fabsf(mean[g]) > 1.2f) { calPrompt("Gravity reads %.2f g - check sensor, confirm", (double)fabsf(mean[g])); break; }
        bool tilted = false;
        for (uint8_t a = 0; a < 3; a++) if (a != g && fabsf(mean[a]) > 0.3f) tilted = true;
        if (tilted) { calPrompt("Tilted - put it on a level surface, confirm"); break; }
        // keep existing gains: (raw - off) * gain must read exactly +/-1 g / 0 g
        const float* gain = imu ? cal.imuGain : cal.adxlGain;
        float off[3];
        bool okRange = true;
        for (uint8_t a = 0; a < 3; a++) {
          const float expect = (a == g) ? (mean[a] > 0 ? 1.0f : -1.0f) : 0.0f;
          const float gg = (gain[a] > 0.1f) ? gain[a] : 1.0f;
          off[a] = mean[a] - expect / gg;
          if (fabsf(off[a]) > 2.0f) okRange = false;
        }
        if (!okRange) { calFinish(false, "Offset out of range"); return; }
        for (uint8_t a = 0; a < 3; a++) {
          if (imu) g_settings.cal.imuOffset[a] = off[a];
          else g_settings.cal.adxlOffset[a] = off[a];
        }
        if (!imu) { g_settings.cal.adxlCalType = 1; g_settings.cal.adxlCalUnix = nowUnix(); }
        calFinish(true, "Offsets X%+.3f Y%+.3f Z%+.3f g", (double)off[0], (double)off[1], (double)off[2]);
        return;
      }
      case CAL_ADXL_6PT: {
        if (!d.adxl || d.adxlN < 64) { calPrompt("No data from the sensor - confirm to retry"); break; }
        float mean[3], sd[3];
        axisStats(d.adxl, d.adxlN, d.adxlLsbG, mean, sd);
        const float maxSd = fmaxf(sd[0], fmaxf(sd[1], sd[2]));
        const uint8_t want = nextMissing6();
        if (maxSd > CAL_STILL_SD_G) { calPrompt("Moving (%.3f g). Hold %s up still, confirm", (double)maxSd, orientName(want)); break; }
        uint8_t a = 0;
        for (uint8_t i = 1; i < 3; i++) if (fabsf(mean[i]) > fabsf(mean[a])) a = i;
        bool aligned = fabsf(mean[a]) > 0.7f;
        for (uint8_t i = 0; i < 3; i++) if (i != a && fabsf(mean[i]) > 0.35f) aligned = false;
        if (!aligned) { calPrompt("Not aligned: put one face flat (%s up), confirm", orientName(want)); break; }
        const uint8_t idx = (uint8_t)(a * 2 + (mean[a] < 0 ? 1 : 0));
        if (s_cal6Mask & (1u << idx)) { calPrompt("Already have %s. Place %s up, confirm", orientName(idx), orientName(want)); break; }
        s_cal6[idx] = mean[a];
        s_cal6Mask |= (uint8_t)(1u << idx);
        c.step = popcount8(s_cal6Mask);
        if (c.step < 6) {
          calPrompt("Got %s. Now place %s up, hold still, confirm", orientName(idx), orientName(nextMissing6()));
          break;
        }
        float off[3], gain[3];
        for (uint8_t i = 0; i < 3; i++) {
          const float p = s_cal6[i * 2], n = s_cal6[i * 2 + 1];
          const float span = p - n;
          if (span < 1.0f) { calFinish(false, "%c axis span %.2f g - redo", 'X' + i, (double)span); return; }
          off[i] = 0.5f * (p + n);
          gain[i] = 2.0f / span;
          if (fabsf(off[i]) > 2.0f || gain[i] < 0.5f || gain[i] > 2.0f) {
            calFinish(false, "%c axis out of range", 'X' + i);
            return;
          }
        }
        for (uint8_t i = 0; i < 3; i++) { g_settings.cal.adxlOffset[i] = off[i]; g_settings.cal.adxlGain[i] = gain[i]; }
        g_settings.cal.adxlCalType = 2;
        g_settings.cal.adxlCalUnix = nowUnix();
        calFinish(true, "Gain X%.3f Y%.3f Z%.3f", (double)gain[0], (double)gain[1], (double)gain[2]);
        return;
      }
      case CAL_XMIC_SPL:
      case CAL_PDM_SPL: {
        const bool ext = c.type == CAL_XMIC_SPL;
        const int16_t* x = ext ? d.xmic : d.pdm;
        const uint32_t n = ext ? d.xmicN : d.pdmN;
        if (!x || n < 1024) { calPrompt("No audio captured - confirm to retry"); break; }
        if (ext ? d.xmicClipped : d.pdmClipped) { calPrompt("Clipped - use a lower level, confirm"); break; }
        const dsp::TimeStats t = dsp::timeStatsI16(x, n, 1, 1.0f, 0.0f);
        if (!(t.rms > 1.0f)) { calPrompt("Signal too low - check the mic, confirm"); break; }
        const float dbfs = 20.0f * log10f(t.rms / MM_DBFS_REF_COUNTS);
        const float ref = s_calValue;
        if (ext) {
          // xmicDb is defined at a 0.15 V range: +6.02 dB per halving of the range
          const float off = ref - dbfs - (xmicDbOffset(g_settings, d.xmicFullScaleV) - g_settings.cal.xmicDb);
          if (off < 60.0f || off > 160.0f) { calFinish(false, "Offset %.1f dB out of range", (double)off); return; }
          g_settings.cal.xmicDb = off;
          g_settings.cal.micCalUnix = nowUnix();
          calFinish(true, "Ext mic %.1f dB (x4 ref), %.1f dBFS", (double)off, (double)dbfs);
        } else {
          const float off = ref - dbfs;
          if (off < 60.0f || off > 180.0f) { calFinish(false, "Offset %.1f dB out of range", (double)off); return; }
          g_settings.cal.pdmDb = off;
          g_settings.cal.pdmCalGain = g_settings.pdmGain;
          g_settings.cal.micCalUnix = nowUnix();
          calFinish(true, "PDM mic %.1f dB at gain %u, %.1f dBFS", (double)off, (unsigned)g_settings.pdmGain, (double)dbfs);
        }
        return;
      }
      case CAL_ADXL_REF: {
        if (!d.adxl || d.adxlN < 256) { calPrompt("No data from the sensor - confirm to retry"); break; }
        uint32_t n = largestPow2(d.adxlN);
        if (n > MM_FFT_MAX_N) n = MM_FFT_MAX_N;
        const float fs = d.adxlFs;
        const float df = fs / (float)n;
        const uint32_t nb = n / 2 + 1;
        float bestRms = 0.0f, bestHz = NAN;
        uint8_t bestAxis = AXIS_Z;
        float* w = dsp::workA();
        // The excited axis is the one with the strongest tone; flat-top window
        // for an amplitude-true reading.
        for (uint8_t a = 0; a < 3; a++) {
          const float gg = cal.adxlGain[a];
          const dsp::WindowInfo wi = dsp::loadWindowedI16(d.adxl + a, 3, n, d.adxlLsbG * gg, -cal.adxlOffset[a] * gg,
                                                          WIN_FLATTOP, w, nullptr);
          dsp::rfft(w, (uint16_t)n);
          dsp::rmsAmplitudeInPlace(w, (uint16_t)n, wi.sum);
          uint32_t k0 = (uint32_t)ceilf(5.0f / df);
          if (k0 < 1) k0 = 1;
          uint32_t k1 = (uint32_t)(0.45f * fs / df);
          if (k1 > nb - 1) k1 = nb - 1;
          uint32_t kMax = k0;
          for (uint32_t k = k0; k <= k1; k++) if (w[k] > w[kMax]) kMax = k;
          float fHz = NAN;
          const float r = dsp::toneRms(w, nb, df, (float)kMax * df, 2.0f * df, wi.enbwBins, &fHz);
          if (r > bestRms) { bestRms = r; bestHz = fHz; bestAxis = a; }
          kick();
        }
        if (!(bestRms > 0.02f)) { calPrompt("No vibration found - check the shaker, confirm"); break; }
        const float oldGain = cal.adxlGain[bestAxis];
        const float newGain = oldGain * s_calValue / bestRms;
        if (newGain < 0.5f || newGain > 2.0f) {
          calFinish(false, "Gain %.3f out of range (read %.3f g)", (double)newGain, (double)bestRms);
          return;
        }
        g_settings.cal.adxlGain[bestAxis] = newGain;
        g_settings.cal.adxlCalUnix = nowUnix();
        calFinish(true, "%c gain %.3f -> %.3f (%.1f Hz)", 'X' + bestAxis, (double)oldGain, (double)newGain, (double)bestHz);
        return;
      }
      default:
        break;
    }
    emitCal();                            // retry prompt
    return;
  }

  if (g_state.mode == MODE_SELFTEST) {
    s_stWait = false;
    if (s_stIndex == ST_IMU) {
      if (!d.imu || d.imuN < 32) { stDone(TS_FAIL, "%s: no samples", g_state.imuName); return; }
      float mean[3], sd[3];
      axisStats(d.imu, d.imuN, d.imuLsbG, mean, sd);
      const float mag = sqrtf(mean[0] * mean[0] + mean[1] * mean[1] + mean[2] * mean[2]);
      if (mag > 0.85f && mag < 1.15f) stDone(TS_PASS, "%s %.2f g", g_state.imuName, (double)mag);
      else stDone(mag > 0.5f && mag < 1.5f ? TS_WARN : TS_FAIL, "%s |a| %.2f g", g_state.imuName, (double)mag);
    } else if (s_stIndex == ST_PDM) {
      if (!d.pdm || d.pdmN < 1024) { stDone(TS_FAIL, "no samples"); return; }
      const dsp::TimeStats t = dsp::timeStatsI16(d.pdm, d.pdmN, 1, 1.0f, 0.0f);
      const float dbfs = t.rms > 0 ? 20.0f * log10f(t.rms / MM_DBFS_REF_COUNTS) : -200.0f;
      if (t.rms < 0.05f) stDone(TS_FAIL, "no signal");
      else if (t.rms < 0.5f) stDone(TS_WARN, "very quiet, %.0f dBFS", (double)dbfs);
      else stDone(TS_PASS, "%.0f dBFS at gain %u", (double)dbfs, (unsigned)g_settings.pdmGain);
    }
    return;
  }

  // ---------------------------------------------- analysis captures ---------
  // A Measure of fft.avg captures: the earlier ones only feed the spectrum
  // averages (SpectrumStore combines them with fft.avgmode, as when
  // recording); the last one is analysed into the published result.
  if (g_state.mode == MODE_SINGLE && s_singleDone + 1u < s_singleTotal) {
    runAnalysis(false);
    kick();
    ++s_singleDone;
    s_singleStarted = false;              // scheduleAnalysisCapture() starts the next one
    emitCapture("capture_done", d.captureId, (int32_t)(millis() - d.tStartMs));
    return;
  }
  runAnalysis(g_state.autoDiag);
  kick();
  s_resValid = true;
  g_state.captureCount++;
  g_state.lastResultMs = millis();

  updateAlarms();
  pushHistory();
  if (!g_state.hold) {
    copyResultsToState();
    invalidateMissingSpectra();
  }

  if (g_state.mode == MODE_BASELINE) {
    float f[BASELINE_FEATURES];
    const uint32_t mask = baselineFeatures(s_res.adxl.valid ? &s_res.adxl : nullptr,
                                           s_res.xmic.valid ? &s_res.xmic : nullptr,
                                           s_res.pdm.valid ? &s_res.pdm : nullptr, f);
    if (mask) s_learner.add(f, mask);
    g_state.baselineProgress = s_learner.count();
    g_state.progress = g_state.baselineTarget ? (float)g_state.baselineProgress / (float)g_state.baselineTarget : 1.0f;
    if (s_learner.complete()) {
      BaselineModel m;
      if (s_learner.finalize(m, nowUnix()) && baselineValid(m)) {
        kick();
        const bool saved = storage::saveBaseline(g_settings.activeProfile, m);
        kick();
        s_baseline = m;
        s_baselineOk = true;
        g_state.baselineValid = true;
        g_ui.toast(saved ? "Baseline learned" : "Baseline (RAM only)", 2000);
        logf("baseline learned from %u captures", (unsigned)m.count);
      } else {
        setError("Baseline: not enough valid data");
        g_ui.toast(g_state.lastError, 2000);
        emitError(g_state.lastError);
      }
      emitBaseline(true);
      returnToPrev();
    } else {
      emitBaseline(false);
      setTask("Baseline %u/%u", (unsigned)g_state.baselineProgress, (unsigned)g_state.baselineTarget);
    }
  }

  const bool manual = g_state.mode == MODE_SINGLE;
  maybeLog(manual);

  if (!g_state.hold) {
    g_comms.publishResults();
    g_ui.onResults();
  }
  emitCapture("capture_done", d.captureId, (int32_t)(millis() - d.tStartMs));

  if (g_state.mode == MODE_SINGLE) {
    s_singleStarted = false;
    returnToPrev();
  }
}

void App::runAnalysis(bool diagnose) {
  const CaptureData& d = g_acq.data();
  const uint32_t cid = d.captureId;
  const uint32_t ts = d.tStartMs;
  Results& r = s_res;
  r.adxl.valid = r.imu.valid = r.xmic.valid = r.pdm.valid = r.diag.valid = false;
  // Automatic Diagnostic with the Auto setup assumes nothing about the
  // machine, and the features it diagnoses are computed that way too
  // (tachless speed over the full band, no bearing / gear / blade data).
  const bool autoSetup = g_state.autoDiag && g_settings.diagSetup == DIAG_SETUP_AUTO;

  // --- vibration: ADXL first (it owns the speed estimate), then the IMU ---
  AnalysisConfig cfgA = makeAnalysisConfig(g_settings, SENSOR_ADXL);
  if (autoSetup) applyAutoDiagSetup(cfgA);
  float speedHz = NAN;
  if ((d.sensorsMask & sensorBit(SENSOR_ADXL)) && d.adxl) {
    if (s_vibAnalyzer.analyze(SENSOR_ADXL, d.adxl, d.adxlN, 0x07, d.adxlFs, d.adxlLsbG, d.adxlClip,
                              cfgA, cid, ts, r.adxl)) {
      r.adxl.overrun = r.adxl.overrun || d.adxlOverrun;
      if (!isnan(r.adxl.speed.hz) && r.adxl.speed.confidence >= SPEED_CONF_SHARE) speedHz = r.adxl.speed.hz;
    } else {
      r.adxl.valid = false;
    }
    kick();
  }
  AnalysisConfig cfgI = makeAnalysisConfig(g_settings, SENSOR_IMU);
  if (autoSetup) applyAutoDiagSetup(cfgI);
  if ((d.sensorsMask & sensorBit(SENSOR_IMU)) && d.imu) {
    if (!isnan(speedHz)) {                // the nut sensor knows the speed better
      cfgI.speedMode = SPEEDMODE_MANUAL;
      cfgI.rpmNominal = speedHz * 60.0f;
    }
    if (s_vibAnalyzer.analyze(SENSOR_IMU, d.imu, d.imuN, 0x07, d.imuFs, d.imuLsbG, d.imuClip,
                              cfgI, cid, ts, r.imu)) {
      r.imu.overrun = r.imu.overrun || d.imuOverrun;
      if (isnan(speedHz) && !isnan(r.imu.speed.hz) && r.imu.speed.confidence >= SPEED_CONF_SHARE) speedHz = r.imu.speed.hz;
    } else {
      r.imu.valid = false;
    }
    kick();
  }
  if (isnan(speedHz) && !autoSetup && activeProfile().speedMode == SPEEDMODE_MANUAL && activeProfile().rpm > 0)
    speedHz = activeProfile().rpm / 60.0f;

  // --- acoustics ---
  if ((d.sensorsMask & sensorBit(SENSOR_XMIC)) && d.xmic && xmicSettled() &&
      (!g_settings.xmicDetect || g_state.xmicPlugged)) {
    AnalysisConfig cfgX = makeAnalysisConfig(g_settings, SENSOR_XMIC);
    if (autoSetup) applyAutoDiagSetup(cfgX);
    cfgX.micDbOffset = xmicDbOffset(g_settings, d.xmicFullScaleV);   // the record's own range
    if (s_acAnalyzer.analyze(SENSOR_XMIC, d.xmic, d.xmicN, d.xmicFs, cfgX, speedHz, cid, ts,
                             g_state.xmicPlugged, r.xmic)) {
      r.xmic.clipped = r.xmic.clipped || d.xmicClipped;
    } else {
      r.xmic.valid = false;
    }
    kick();
  }
  if ((d.sensorsMask & sensorBit(SENSOR_PDM)) && d.pdm) {
    AnalysisConfig cfgP = makeAnalysisConfig(g_settings, SENSOR_PDM);
    if (autoSetup) applyAutoDiagSetup(cfgP);
    if (s_acAnalyzer.analyze(SENSOR_PDM, d.pdm, d.pdmN, d.pdmFs, cfgP, speedHz, cid, ts, false, r.pdm)) {
      r.pdm.clipped = r.pdm.clipped || d.pdmClipped;
    } else {
      r.pdm.valid = false;
    }
    kick();
  }

  // --- diagnosis (fusion): only while Automatic Diagnostic runs ---
  if (!diagnose) {
    clearDiagnosis(r.diag);
    return;
  }
  DiagnosisInputs in;
  in.adxl = r.adxl.valid ? &r.adxl : nullptr;
  in.imu = r.imu.valid ? &r.imu : nullptr;
  in.xmic = r.xmic.valid ? &r.xmic : nullptr;
  in.pdm = r.pdm.valid ? &r.pdm : nullptr;
  // while a new baseline is being learned the old one would only add noise
  in.baseline = (s_baselineOk && g_state.mode != MODE_BASELINE) ? &s_baseline : nullptr;
  in.bump = g_state.bump.valid ? &g_state.bump : nullptr;
  in.env = (g_settings.envEn && g_state.env.valid) ? &g_state.env : nullptr;
  in.profile = &activeProfile();
  const AnalysisConfig& cfgD = (!r.adxl.valid && r.imu.valid) ? cfgI : cfgA;
  s_diagnoser.diagnose(in, cfgD, cid, ts, r.diag);
  kick();
}

void App::updateAlarms() {
  if (!g_state.autoDiag) {                // manual analysis: no alarms (autoDiagOff() cleared any)
    s_combinedLevel = s_currentLevel = SEV_INFO;
    s_newAlarm = false;
    return;
  }
  const MachineProfile& p = activeProfile();
  uint8_t level = SEV_INFO;
  uint8_t fault = FAULT_NONE;
  char text[64] = "";

  const DiagnosisResult& dg = s_res.diag;
  if (dg.valid) {
    level = dg.level;
    if (dg.count > 0) {
      fault = dg.findings[0].fault;
      snprintf(text, sizeof(text), "%s %u%%", faultName(fault), (unsigned)dg.findings[0].confidence);
    }
  }
  // Fixed thresholds on top of the diagnosis.  Velocity follows the profile's
  // alarm mode (ISO zones or custom limits); the other limits always apply.
  auto raise = [&](uint8_t lvl, const char* fmt, double v, double lim) {
    if (lvl <= level) return;
    level = lvl;
    fault = FAULT_NONE;
    snprintf(text, sizeof(text), fmt, v, lim);
  };
  const VibrationResult* v = primaryVib(s_res);
  if (v) {
    const float vel = v->overallVel;
    if (!isnan(vel)) {
      if (p.alarmMode == ALARMMODE_CUSTOM) {
        if (vel >= p.velAlarm) raise(SEV_ALARM, "Velocity %.1f mm/s > %.1f", vel, p.velAlarm);
        else if (vel >= p.velWarn) raise(SEV_WARNING, "Velocity %.1f mm/s > %.1f", vel, p.velWarn);
      } else {
        float ab, bc, cd;
        isoLimits(p.isoClass, ab, bc, cd);
        if (v->isoZone == ZONE_D) raise(SEV_ALARM, "ISO zone D: %.1f mm/s > %.1f", vel, cd);
        else if (v->isoZone == ZONE_C) raise(SEV_WARNING, "ISO zone C: %.1f mm/s > %.1f", vel, bc);
      }
    }
    const AxisFeatures& a = v->axis[clampAxis(v->primaryAxis)];
    if (!isnan(a.accRms)) {
      if (a.accRms >= p.accAlarm) raise(SEV_ALARM, "Accel %.2f g > %.2f", a.accRms, p.accAlarm);
      else if (a.accRms >= p.accWarn) raise(SEV_WARNING, "Accel %.2f g > %.2f", a.accRms, p.accWarn);
    }
    if (!isnan(a.kurtosis) && a.kurtosis >= p.kurtWarn) raise(SEV_WATCH, "Kurtosis %.1f > %.1f", a.kurtosis, p.kurtWarn);
    if (!isnan(a.crest) && a.crest >= p.crestWarn) raise(SEV_WATCH, "Crest %.1f > %.1f", a.crest, p.crestWarn);
  }
  const AcousticResult* m = primaryMic(s_res, nullptr);
  if (m && !isnan(m->levelDbA) && m->levelDbA >= p.dbWarn)
    raise(SEV_WARNING, "Sound %.0f dB(A) > %.0f", m->levelDbA, p.dbWarn);
  if (g_state.env.valid && !isnan(g_state.env.tempC) && g_state.env.tempC >= p.tempWarn)
    raise(SEV_WARNING, "Temperature %.1f C > %.1f", g_state.env.tempC, p.tempWarn);
  if (dg.valid && !isnan(dg.anomaly) && dg.anomaly >= p.anomalyWarn)
    raise(SEV_WARNING, "Anomaly %.1f > %.1f", dg.anomaly, p.anomalyWarn);

  s_combinedLevel = level;
  s_currentLevel = g_settings.alarmEn ? level : (uint8_t)SEV_INFO;

  const uint8_t prev = g_state.alarmLevel;
  uint8_t sig = s_currentLevel;
  if (g_settings.alarmLatch && prev > sig) {
    sig = prev;                           // held until acknowledged
    g_state.alarmLatched = true;
  } else {
    g_state.alarmLatched = false;
  }
  s_newAlarm = false;
  if (sig > prev && sig >= SEV_WATCH) {
    emitAlarm(sig, fault, text[0] ? text : severityName(sig));
    if (sig >= SEV_WARNING) {
      s_newAlarm = true;
      beep(sig >= SEV_ALARM ? 3 : 1);
      logf("ALARM %s: %s", severityName(sig), text);
    }
  } else if (sig == SEV_INFO && prev > SEV_INFO) {
    emitSimple("alarm_clear");
  }
  g_state.alarmLevel = sig;
  if (sig != prev) refreshLed();
}

// ================================================================ modes =====
bool App::measureOnce() {
  const uint8_t m = g_state.mode;
  if (m == MODE_SINGLE) return true;      // already measuring
  if (m != MODE_IDLE && m != MODE_MONITOR) { setError("Busy: %s", appModeName(m)); return false; }
  const CaptureRequest r = analysisRequest();
  if (!(r.adxl || r.imu || r.pdm || r.xmic)) { setError("No sensor enabled"); return false; }
  g_acq.abort();                          // a fresh, user-timed capture
  g_state.prevMode = m;
  s_singleStarted = false;
  s_singleDone = 0;
  s_singleTotal = (g_settings.fftAvg >= 1 && g_settings.fftAvg <= 16) ? g_settings.fftAvg : (uint8_t)1;
  if (s_singleTotal > 1) g_spectra.resetAverages();   // its captures form one fresh average
  enterMode(MODE_SINGLE);
  noteUserActivity();
  return true;
}

bool App::setMonitoring(bool on) {
  const uint8_t m = g_state.mode;
  if (on) {
    if (m == MODE_MONITOR) return true;
    if (m == MODE_SINGLE) { g_state.prevMode = MODE_MONITOR; return true; }
    if (m != MODE_IDLE) { setError("Busy: %s", appModeName(m)); return false; }
    const CaptureRequest r = analysisRequest();
    if (!(r.adxl || r.imu || r.pdm || r.xmic)) { setError("No sensor enabled"); return false; }
    s_monKick = true;
    enterMode(MODE_MONITOR);
    return true;
  }
  if (m == MODE_MONITOR) {
    g_acq.abort();
    g_state.capturing = false;
    enterMode(MODE_IDLE);                 // also stops Automatic Diagnostic
  } else if (g_state.prevMode == MODE_MONITOR) {
    g_state.prevMode = MODE_IDLE;         // finish the running task, then stay idle
    autoDiagOff(false);                   // no recording to come back to
  }
  return true;
}

bool App::startAutoDiag(int setup) {
  const uint8_t m = g_state.mode;
  if (m != MODE_IDLE && m != MODE_MONITOR) { setError("Busy: %s", appModeName(m)); return false; }
  if (setup >= DIAG_SETUP_COUNT) { setError("Unknown setup"); return false; }
  const bool startRec = !g_state.autoDiag && m == MODE_IDLE;
  if (startRec) {                         // all or nothing: refuse before the setup is stored
    const CaptureRequest r = analysisRequest();
    if (!(r.adxl || r.imu || r.pdm || r.xmic)) { setError("No sensor enabled"); return false; }
  }
  if (setup >= 0 && !settingSet(SID_DIAG_SETUP, (float)setup)) { setError("Unknown setup"); return false; }
  if (!g_state.autoDiag) {
    if (startRec && !setMonitoring(true)) return false;   // lastError (checked above)
    g_state.autoDiag = true;
    s_autoDiagRec = startRec;
    logf("Automatic Diagnostic started (setup %s)", diagSetupKey(g_settings.diagSetup));
  }
  syncAutoDiagEvent();                    // on, or a new setup while it runs
  return true;
}

void App::stopAutoDiag() { autoDiagOff(true); }

bool App::startStream(uint8_t sensor) {
  if (sensor > SENSOR_XMIC) {
    setError("Stream: adxl, imu, pdm or xmic");
    return false;
  }
  return startStreams(sensorBit(sensor));
}

bool App::startStreams(uint8_t mask) {
  if (mask == 0 || (mask & ~STREAM_SENSOR_MASK)) {
    setError("Stream: adxl, imu, pdm or xmic");
    return false;
  }
  for (uint8_t s = 0; s <= SENSOR_XMIC; s++) {
    if ((mask & sensorBit(s)) && !(g_state.sensorsPresent & sensorBit(s))) {
      setError("%s not available", sensorShort(s));
      return false;
    }
  }
  const uint8_t m = g_state.mode;
  if (m != MODE_IDLE && m != MODE_MONITOR && m != MODE_STREAM) { setError("Busy: %s", appModeName(m)); return false; }
  if (m == MODE_STREAM) g_acq.stopStream();
  else { g_acq.abort(); g_state.prevMode = m; }
  g_state.capturing = false;
  uint8_t failed = 0xFF;
  if (!g_acq.startStreams(mask, &Comms::streamSink, &failed)) {   // all or nothing
    setError("%s stream failed", sensorShort(failed));
    if (m == MODE_STREAM) returnToPrev();
    return false;
  }
  enterMode(MODE_STREAM);
  setStreamTask();
  logStreamStart();
  return true;
}

void App::stopStream() {
  if (g_state.mode != MODE_STREAM) return;
  g_acq.stopStream();
  returnToPrev();
}

bool App::startBumpTest(uint8_t hits) {
  if (!g_adxl.present()) { setError("ADXL345 not found"); return false; }
  if (hits == 0) hits = 5;
  if (hits > 20) hits = 20;
  if (!takeOver(MODE_BUMP)) return false;
  // takeOver() aborted every capture, so the arena is free (cannot fail).
  void* mem = g_acq.borrowAudioArena(sizeof(BumpAnalyzer));
  if (mem == nullptr) {
    setError("Audio buffer busy");
    returnToPrev();
    return false;
  }
  s_bump = new (mem) BumpAnalyzer();
  s_bump->reset();
  g_state.bumpHits = 0;
  g_state.bumpTarget = hits;
  const uint8_t ax = makeAnalysisConfig(g_settings, SENSOR_ADXL).primaryAxis;
  s_bumpAxis = clampAxis(ax);
  s_bumpPhase = BUMP_NOISE;
  s_bumpThresholdG = BUMP_TRIGGER_G;
  setTask("Measuring noise");
  emitBump(false);
  return true;
}

void App::serviceBump() {
  const uint32_t now = millis();
  if (g_acq.busy() || g_acq.done()) {
    if (s_bumpPhase == BUMP_WAIT && g_acq.waitingForTrigger() && now - s_lastTaskMs >= TASK_TEXT_PERIOD_MS) {
      s_lastTaskMs = now;
      setTask("Tap %u/%u", (unsigned)(g_state.bumpHits + 1), (unsigned)g_state.bumpTarget);
    }
    return;
  }
  if (s_bumpPhase == BUMP_NOISE) {
    // machine off, nobody touching it: ~0.6 s to learn the noise level
    CaptureRequest r = {};
    r.adxl = true;
    if (startCaptureWith(r, 512, 0, 0, 0)) {
      s_bumpPhase = BUMP_NOISE_WAIT;
      setTask("Measuring noise");
    } else {
      setError("ADXL345 did not start");
      emitError(g_state.lastError);
      emitBump(false, true);
      s_bump = nullptr;
      returnToPrev();
    }
    return;
  }
  if (s_bumpPhase == BUMP_ARM && (int32_t)(now - s_bumpRearmMs) >= 0) {
    if (g_acq.startTriggered(s_bumpAxis, s_bumpThresholdG, BUMP_PRE_SAMPLES, BUMP_N)) {
      s_bumpPhase = BUMP_WAIT;
      setTask("Tap %u/%u", (unsigned)(g_state.bumpHits + 1), (unsigned)g_state.bumpTarget);
    } else {
      setError("Trigger did not start");
      emitError(g_state.lastError);
      emitBump(false, true);
      s_bump = nullptr;
      returnToPrev();
    }
  }
}

bool App::startBaseline(uint8_t captures) {
  if (captures == 0) captures = 10;
  if (captures < 3) captures = 3;
  if (captures > 60) captures = 60;
  const CaptureRequest r = analysisRequest();
  if (!(r.adxl || r.pdm || r.xmic)) { setError("Needs the ADXL345 or a mic"); return false; }
  if (!takeOver(MODE_BASELINE)) return false;
  s_learner.begin(g_settings.activeProfile, captures);
  g_state.baselineProgress = 0;
  g_state.baselineTarget = captures;
  s_monKick = true;
  setTask("Baseline 0/%u", (unsigned)captures);
  emitBaseline(false);
  return true;
}

bool App::clearBaseline() {
  if (g_state.mode == MODE_BASELINE) { setError("Baseline learning running"); return false; }
  s_baselineOk = false;
  memset(&s_baseline, 0, sizeof(s_baseline));
  g_state.baselineValid = false;
  g_state.baselineProgress = 0;
  g_state.baselineTarget = 0;
  if (g_acq.busy()) {                     // flash writes only between captures
    s_clearBaselinePending = true;
    s_clearBaselineProfile = g_settings.activeProfile;
  } else {
    kick();
    storage::clearBaseline(g_settings.activeProfile);
    kick();
  }
  emitBaseline(false);
  return true;
}

void App::cancelTask() {
  const uint8_t m = g_state.mode;
  if (m == MODE_STREAM) { stopStream(); return; }
  if (m != MODE_SINGLE && m != MODE_BUMP && m != MODE_BASELINE && m != MODE_CALIBRATE && m != MODE_SELFTEST) return;
  g_acq.abort();
  g_state.capturing = false;
  s_calCapturePending = false;
  s_stWait = false;
  s_singleStarted = false;
  s_singleDone = 0;
  switch (m) {
    case MODE_CALIBRATE: {
      CalState& c = g_state.cal;
      c.busy = false;
      c.done = true;
      c.ok = false;
      copyStr(c.result, sizeof(c.result), "Cancelled");
      calPrompt("Cancelled");
      emitCal();
      break;
    }
    case MODE_SELFTEST:
      for (uint8_t i = 0; i < g_state.selftestCount; i++) {
        SelfTestItem& it = g_state.selftest[i];
        if (it.status == TS_PENDING || it.status == TS_RUNNING) {
          it.status = TS_SKIP;
          copyStr(it.detail, sizeof(it.detail), "cancelled");
        }
      }
      g_state.selftestDone = true;
      g_state.selftestKnob = false;
      emitSelftest();
      break;
    case MODE_BUMP: s_bump = nullptr; emitBump(false, true); break;
    case MODE_BASELINE: emitBaseline(false, true); break;
    default: break;
  }
  g_state.task[0] = 0;
  returnToPrev();
}

void App::acknowledgeAlarm() {
  const uint8_t prev = g_state.alarmLevel;
  g_state.alarmLatched = false;
  g_state.alarmLevel = s_currentLevel;
  buzzerStop();
  if (g_state.alarmLevel == SEV_INFO && prev > SEV_INFO) emitSimple("alarm_clear");
  if (g_state.alarmLevel != prev) refreshLed();
}

void App::toggleHold() {
  g_state.hold = !g_state.hold;
  if (!g_state.hold && s_resValid) {     // catch up with what was measured meanwhile
    copyResultsToState();
    invalidateMissingSpectra();
    g_comms.publishResults();
    g_ui.onResults();
  }
}

bool App::selectProfile(uint8_t index) {
  if (index >= MM_MAX_PROFILES) { setError("Profile must be 1-4"); return false; }
  const uint8_t m = g_state.mode;
  if (m == MODE_BUMP || m == MODE_BASELINE || m == MODE_CALIBRATE) { setError("Finish the running task first"); return false; }
  if (index == g_settings.activeProfile) return true;
  if (!settingSet(SID_PROFILE, (float)(index + 1))) { setError("Profile change refused"); return false; }
  applySettings(settingsTakeApplyFlags());
  return true;
}

void App::setTime(uint32_t unixSeconds) {
  if (unixSeconds < 1000000000UL) return;   // before 2001: not a real clock
  g_state.unixAtSync = unixSeconds;
  g_state.msAtSync = millis();
  g_state.timeSynced = true;
}

uint32_t App::nowUnix() const {
  if (!g_state.timeSynced) return 0;
  return g_state.unixAtSync + (millis() - g_state.msAtSync) / 1000u;
}

bool App::logNow() {
  if (!s_resValid) { setError("No measurement yet"); return false; }
  if (!storage::available()) { setError("Flash storage unavailable"); return false; }
  if (g_acq.busy()) { s_logPending = true; return true; }   // written between captures
  return writeLog(true);
}

void App::factoryReset() {
  logf("factory reset");
  g_acq.abort();
  settingsLoadDefaults(false);
  if (storage::available()) {
    kick();
    storage::eraseAll();                  // ~16 page erases
    kick();
    storage::saveSettings(g_settings);
  }
  settingsClearDirty();
  delay(50);
  Power::reboot();
}

void App::sleepNow() {
  logf("entering deep sleep (wake: encoder button)");
  g_acq.abort();
  g_pdm.stop();
  g_xmic.abort();
  g_xmic.stopStream();
  if (g_adxl.present()) g_adxl.stop();
  if (g_imu.present()) g_imu.stop();
  buzzerStop();
  if (settingsDirty()) saveSettingsNow();
  // Let USB/BLE send what is queued (log line, command reply).  Only the
  // links are serviced, never g_comms.poll(): sleepNow() may itself run from
  // a command handler, and polling would execute that command again.
  flushLinks(100);
  g_display.shutdown();                   // TFT: controller asleep, backlight pin held low
  g_led.set(LedColor::Off, LedPattern::Solid);
  g_led.update();
  g_led.enable(false);
  g_power.setPowerLed(false);
  // A held button would wake the chip immediately: wait for the release.
  const uint32_t t0 = millis();
  while (digitalRead(MM_PIN_ENC_SW) == LOW && millis() - t0 < 5000) { kick(); delay(10); }
  delay(30);                              // contact bounce
  g_power.setSensorRail(false);
  g_power.enterSystemOff();
}

// Auto-sleep timer only.  The screen dim/off timers belong to the UI, which
// calls this from its input handler *before* deciding whether the input merely
// wakes the screen - so this must not wake the screen itself.
void App::noteUserActivity() {
  s_lastActivityMs = millis();
}

// ================================================================ settings ===
void App::applySettings(uint16_t f) {
  if (!f) return;
  if (f & SF_APPLY_DISPLAY) g_ui.applyDisplaySettings();
  if (f & SF_APPLY_ENCODER)
    g_encoder.configure(g_settings.encReverse != 0, (uint8_t)g_settings.encSteps, g_settings.encAccel != 0,
                        g_settings.encLongMs);
  if (f & SF_APPLY_LEDPOWER) {
    g_power.setPowerLed(g_settings.pwrLed != 0);
    g_led.enable(g_settings.ledStatus != 0);
    g_batt.setCutoff(g_settings.pwrCutoffV);
    refreshLed();
  }
  if (f & SF_APPLY_PROFILE) {
    // A different machine: its own baseline/bump data, fresh averages, no
    // alarm carried over from the previous one.
    const uint8_t m = g_state.mode;
    if (m == MODE_BUMP || m == MODE_BASELINE || m == MODE_CALIBRATE) cancelTask();
    loadProfileData();
    g_spectra.resetAverages();
    const uint8_t prev = g_state.alarmLevel;
    g_state.alarmLevel = s_currentLevel = SEV_INFO;
    g_state.alarmLatched = false;
    if (prev > SEV_INFO) { emitSimple("alarm_clear"); refreshLed(); }
    emitProfile();
    logf("profile %u: %s", (unsigned)(g_settings.activeProfile + 1), activeProfile().name);
  }
  if (f & SF_APPLY_ANALYSIS) g_spectra.resetAverages();
  if (f & SF_APPLY_SENSORS) {
    g_xmic.setDirect(g_settings.xmicInput == 0);  // the next sense / capture uses the new input
    refreshInventory();
    g_spectra.resetAverages();
    switch (g_state.mode) {
      case MODE_STREAM: {                 // restart the same sensors with the new configuration
        const uint8_t mask = g_acq.streamMask();
        g_acq.stopStream();
        uint8_t failed = 0xFF;
        if (!g_acq.startStreams(mask, &Comms::streamSink, &failed)) {
          setError("%s stream failed", sensorShort(failed));
          emitError(g_state.lastError);
          returnToPrev();
        }
        break;
      }
      case MODE_MONITOR:
      case MODE_BASELINE:
        if (g_acq.busy()) { g_acq.abort(); g_state.capturing = false; s_monKick = true; }
        break;
      case MODE_SINGLE:
        if (g_acq.busy()) { g_acq.abort(); g_state.capturing = false; s_singleStarted = false; }
        break;
      case MODE_BUMP:
        if (g_acq.busy()) {
          g_acq.abort();
          if (s_bumpPhase == BUMP_WAIT) s_bumpPhase = BUMP_ARM;
          else if (s_bumpPhase == BUMP_NOISE_WAIT) s_bumpPhase = BUMP_NOISE;
          s_bumpRearmMs = millis();
        }
        break;
      case MODE_CALIBRATE:
        if (g_state.cal.busy) {
          g_acq.abort();
          g_state.cal.busy = false;
          s_calCapturePending = false;
          calPrompt("Settings changed - confirm to measure again");
          emitCal();
        }
        break;
      default:
        break;
    }
  }
}

const char* App::bleName() const {
  if (g_settings.bleName[0]) return g_settings.bleName;
  snprintf(s_bleName, sizeof(s_bleName), "%s-%04X", MM_PRODUCT_NAME, (unsigned)g_power.shortId());
  return s_bleName;
}

uint16_t App::deviceShortId() const { return g_power.shortId(); }

void App::emitEvent(const char* json) {
  if (hook_ && json) hook_(json);
}

// ============================================================ calibration ===
bool App::startCalibration(uint8_t calType) {
  if (calType >= CAL_COUNT) { setError("Unknown calibration"); return false; }
  switch (calType) {
    case CAL_ADXL_FLAT:
    case CAL_ADXL_6PT:
    case CAL_ADXL_REF:
      if (!g_adxl.present()) { setError("ADXL345 not found"); return false; }
      break;
    case CAL_IMU_FLAT:
      if (!g_imu.present()) { setError("Onboard IMU not found"); return false; }
      break;
    case CAL_XMIC_SPL:
      if (!s_xmicOk) { setError("External mic input not available"); return false; }
      if (!g_acq.busy()) checkPlug();
      if (!g_state.xmicPlugged) { setError("Connect the ext mic module"); return false; }
      break;
    case CAL_PDM_SPL:
      if (!s_pdmOk) { setError("Onboard mic not available"); return false; }
      break;
    case CAL_BATTERY:
      if (!(g_state.batt.volts > MM_BATT_PRESENT_MIN_V)) { setError("No battery voltage (switch it on)"); return false; }
      break;
    default:
      break;
  }
  if (!takeOver(MODE_CALIBRATE)) return false;

  CalState& c = g_state.cal;
  memset(&c, 0, sizeof(c));
  c.type = calType;
  c.step = 0;
  c.steps = 1;
  s_calValue = NAN;
  s_calCapturePending = false;
  s_cal6Mask = 0;
  switch (calType) {
    case CAL_ADXL_FLAT:
      calPrompt("Put the sensor on a level, still surface, then confirm");
      break;
    case CAL_ADXL_6PT:
      c.steps = 6;
      calPrompt("Place +Z up (any face order), hold still, confirm");
      break;
    case CAL_IMU_FLAT:
      calPrompt("Put the device flat and still, then confirm");
      break;
    case CAL_XMIC_SPL:
    case CAL_PDM_SPL:
      c.needsValue = true;
      copyStr(c.valueLabel, sizeof(c.valueLabel), "Ref level dB SPL");
      c.valueMin = 40.0f; c.valueMax = 130.0f; c.valueDefault = 94.0f; c.valueStep = 0.5f;
      calPrompt(calType == CAL_XMIC_SPL ? "Expose the ext mic to a known level, enter dB, confirm"
                                        : "Expose the onboard mic to a known level, enter dB, confirm");
      break;
    case CAL_BATTERY: {
      c.needsValue = true;
      copyStr(c.valueLabel, sizeof(c.valueLabel), "Battery volts");
      c.valueMin = 3.0f; c.valueMax = 4.3f; c.valueStep = 0.01f;
      float v = roundf(g_state.batt.volts * 100.0f) / 100.0f;
      if (v < c.valueMin) v = c.valueMin;
      if (v > c.valueMax) v = c.valueMax;
      c.valueDefault = v;
      calPrompt("Measure the battery with a meter, enter volts, confirm");
      break;
    }
    case CAL_ADXL_REF:
      c.needsValue = true;
      copyStr(c.valueLabel, sizeof(c.valueLabel), "Ref level g RMS");
      c.valueMin = 0.05f; c.valueMax = 10.0f; c.valueDefault = 1.0f; c.valueStep = 0.01f;
      calPrompt("Mount on a reference shaker, enter its level, confirm");
      break;
    default:
      break;
  }
  setTask("%s", calTypeName(calType));
  emitCal();
  refreshLed();
  return true;
}

bool App::calibrationConfirm(float value) {
  CalState& c = g_state.cal;
  if (g_state.mode != MODE_CALIBRATE) {
    if (c.done) return true;              // final screen acknowledged
    setError("No calibration running");
    return false;
  }
  if (c.busy || s_calCapturePending) { setError("Measuring - please wait"); return false; }
  if (c.needsValue) {
    if (isnan(value) || value < c.valueMin || value > c.valueMax) {
      setError("Value must be %.2f..%.2f", (double)c.valueMin, (double)c.valueMax);
      return false;
    }
    s_calValue = value;
  }
  if (c.type == CAL_BATTERY) {
    // On failure lastError carries the reason: callers report it (a stale
    // lastError from an unrelated earlier action would be misleading).
    const float meas = g_state.batt.volts;  // with the current divider scale
    if (!(meas > MM_BATT_PRESENT_MIN_V)) {
      calFinish(false, "No battery reading");
      setError("%s", g_state.cal.result);
      return false;
    }
    const float oldScale = g_settings.cal.battScale;
    const float scale = oldScale * value / meas;
    if (scale < 1.5f || scale > 3.0f) {
      calFinish(false, "Scale %.3f out of range", (double)scale);
      setError("%s", g_state.cal.result);
      return false;
    }
    g_settings.cal.battScale = scale;
    g_batt.update(scale, g_settings.pwrChgDet != 0);
    g_state.batt = g_batt.status();
    calFinish(true, "Divider %.4f -> %.4f (%.2f V)", (double)oldScale, (double)scale, (double)value);
    return true;
  }
  c.busy = true;
  s_calCapturePending = true;             // started by serviceCalibration()
  setTask("Measuring");
  emitCal();
  return true;
}

void App::serviceCalibration() {
  if (!s_calCapturePending || g_acq.busy() || g_acq.done()) return;
  s_calCapturePending = false;
  CalState& c = g_state.cal;
  CaptureRequest r = {};
  uint16_t aN = 0, iN = 0, pN = 0, xN = 0;
  switch (c.type) {
    case CAL_ADXL_FLAT:
    case CAL_ADXL_6PT: r.adxl = true; aN = 1024; break;           // ~1.3 s at 800 Hz
    case CAL_ADXL_REF: r.adxl = true; aN = 2048; break;           // fine resolution for the tone
    case CAL_IMU_FLAT: r.imu = true; iN = 256; break;
    // one mic alone may fill the whole arena: 0.38 s at 32 kHz / 0.77 s at 16 kHz
    case CAL_XMIC_SPL: r.xmic = true; xN = MM_AUDIO_ARENA_N; break;
    case CAL_PDM_SPL: r.pdm = true; pN = MM_AUDIO_ARENA_N; break;
    default: break;
  }
  if (!startCaptureWith(r, aN, iN, pN, xN)) {
    c.busy = false;
    calPrompt("Sensor did not start - confirm to retry");
    emitCal();
  }
}

// ============================================================== self-test ===
bool App::startSelfTest() {
  if (!takeOver(MODE_SELFTEST)) return false;
  g_state.selftestCount = ST_COUNT;
  g_state.selftestDone = false;
  g_state.selftestKnob = false;
  for (uint8_t i = 0; i < ST_COUNT; i++) {
    SelfTestItem& it = g_state.selftest[i];
    copyStr(it.name, sizeof(it.name), ST_NAMES[i]);
    it.status = TS_PENDING;
    it.detail[0] = 0;
  }
  s_stIndex = 0;
  s_stPhase = 0;
  s_stWait = false;
  setTask("Self-test");
  emitSelftest();
  return true;
}

void App::serviceSelfTest() {
  if (g_state.selftestDone || s_stWait) return;
  const uint32_t now = millis();
  if (s_stIndex >= ST_COUNT) {
    uint8_t fails = 0, warns = 0;
    for (uint8_t i = 0; i < g_state.selftestCount; i++) {
      if (g_state.selftest[i].status == TS_FAIL) fails++;
      if (g_state.selftest[i].status == TS_WARN) warns++;
    }
    g_state.selftestDone = true;
    g_state.progress = 1.0f;
    emitSelftest();
    char msg[32];
    if (fails) snprintf(msg, sizeof(msg), "Self-test: %u failed", (unsigned)fails);
    else if (warns) snprintf(msg, sizeof(msg), "Self-test: %u warnings", (unsigned)warns);
    else snprintf(msg, sizeof(msg), "Self-test passed");
    g_ui.toast(msg, 2500);
    logf("%s", msg);
    returnToPrev();
    return;
  }
  SelfTestItem& it = g_state.selftest[s_stIndex];
  g_state.progress = (float)s_stIndex / (float)ST_COUNT;
  if (it.status == TS_PENDING) {
    // Publish "running" first; the test itself runs on the next iteration.
    it.status = TS_RUNNING;
    s_stT0 = now;
    s_stPhase = 0;
    // The encoder step needs the knob itself: the UI must neither scroll on
    // its rotation nor take a long press as "cancel" (a firm press would
    // otherwise abort the whole self-test, and the stuck-button check below
    // could never be reached).  Cleared by stDone() / cancelTask().
    g_state.selftestKnob = (s_stIndex == ST_ENC);
    setTask("Self-test %u/%u", (unsigned)(s_stIndex + 1), (unsigned)ST_COUNT);
    emitSelftest();
    return;
  }
  kick();
  switch (s_stIndex) {
    case ST_DISPLAY:
      // The TFT is write-only: the picture itself is the test.
      if (g_display.isTft()) stDone(TS_PASS, "%s on SPI", Display::driverName(g_display.driver()));
      else if (g_display.present()) stDone(TS_PASS, "%s at 0x%02X", Display::driverName(g_display.driver()), MM_OLED_I2C_ADDR);
      else stDone(TS_FAIL, "no reply at 0x%02X", MM_OLED_I2C_ADDR);
      break;
    case ST_ADXL: {
      if (!g_adxl.present()) { stDone(g_settings.adxlEn ? TS_FAIL : TS_SKIP, "not found"); break; }
      g_acq.abort();                      // live mode off: the self-test reconfigures the chip
      float dg[3] = { 0, 0, 0 };
      bool pass = false;
      const bool ok = g_adxl.selfTest(dg, pass);
      kick();
      if (!ok) stDone(TS_FAIL, "%s, self-test error", g_adxl.busName());
      else stDone(pass ? TS_PASS : TS_FAIL, "%s 0xE5, ST %s (z %.2f g)", g_adxl.busName(), pass ? "ok" : "too small",
                  (double)dg[2]);
      break;
    }
    case ST_IMU: {
      if (!g_imu.present()) { stDone(g_settings.imuEn ? TS_FAIL : TS_SKIP, "not found"); break; }
      CaptureRequest r = {};
      r.imu = true;
      if (startCaptureWith(r, 0, 128, 0, 0)) s_stWait = true;
      else stDone(TS_FAIL, "%s: FIFO did not start", g_state.imuName);
      break;
    }
    case ST_ENV: {
      if (!g_envs.present()) { stDone(g_settings.envEn ? TS_FAIL : TS_SKIP, "not found"); break; }
      EnvReading e;
      if (!g_envs.read(e) || !e.valid) { stDone(TS_FAIL, "%s: read error", g_envs.names()); break; }
      g_state.env = e;
      const bool plausible = !isnan(e.tempC) && e.tempC > -40.0f && e.tempC < 85.0f;
      char hum[12] = "", pr[12] = "";
      if (!isnan(e.humidity)) snprintf(hum, sizeof(hum), " %.0f%%", (double)e.humidity);
      if (!isnan(e.pressureHpa)) snprintf(pr, sizeof(pr), " %.0fhPa", (double)e.pressureHpa);
      stDone(plausible ? TS_PASS : TS_WARN, "%.1fC%s%s", (double)e.tempC, hum, pr);
      break;
    }
    case ST_PDM: {
      if (!s_pdmOk) { stDone(TS_FAIL, "not available"); break; }
      CaptureRequest r = {};
      r.pdm = true;
      if (startCaptureWith(r, 0, 0, 4096, 0)) s_stWait = true;   // ~0.25 s at 16 kHz
      else stDone(TS_FAIL, "did not start");
      break;
    }
    case ST_XMIC: {
      if (!s_xmicOk) { stDone(TS_FAIL, "SAADC not available"); break; }
      if (saadcBusy()) break;             // retry next loop
      const float v = g_xmic.biasVolts();
      if (isnan(v)) break;
      if (v <= MM_XMIC_PLUG_MIN_V) stDone(TS_WARN, "not connected (AO %.2f V)", (double)v);
      else if (v >= MM_XMIC_PLUG_MAX_V) stDone(TS_FAIL, "AO %.2f V: no capsule current?", (double)v);
      else stDone(TS_PASS, "connected, AO %.2f V", (double)v);
      break;
    }
    case ST_BATT: {
      g_batt.update(g_settings.cal.battScale, g_settings.pwrChgDet != 0);
      g_state.batt = g_batt.status();
      const BatteryStatus& b = g_state.batt;
      if (!b.present) stDone(TS_WARN, "no battery (USB power)");
      else if (b.low) stDone(TS_WARN, "low: %.2f V %u%%", (double)b.volts, (unsigned)b.percent);
      else stDone(TS_PASS, "%.2f V %u%%%s", (double)b.volts, (unsigned)b.percent, b.charging ? " charging" : "");
      break;
    }
    case ST_ENC: {
      // Interactive: rotate, then press.  The step completes only ~300 ms
      // after the release, so the UI has consumed that click while the test
      // is still running (a click on the final result page closes it).
      const bool down = g_encoder.pressed() || digitalRead(MM_PIN_ENC_SW) == LOW;
      if (s_stPhase == 0) {
        s_stEdges0 = g_encoder.rawEdges();
        s_stPhase = 1;
        setTask("Rotate the knob");
        stDetail("rotate the knob");
      } else if (s_stPhase == 1) {
        const int32_t moved = g_encoder.rawEdges() - s_stEdges0;
        if (moved >= 2 || moved <= -2) {
          s_stPhase = 2;
          setTask("Press the knob");
          stDetail("rotation ok - now press the knob");
        }
      } else if (s_stPhase == 2) {
        if (down) { s_stPhase = 3; s_stT1 = now; }
      } else if (s_stPhase == 3) {
        if (!down) { s_stPhase = 4; s_stT1 = now; }
        else if (now - s_stT1 >= 5000) { stDone(TS_WARN, "button held >5 s (stuck?)"); break; }
      } else if (now - s_stT1 >= 300) {
        stDone(TS_PASS, "rotation and button ok");
        break;
      }
      if ((s_stPhase == 1 || s_stPhase == 2) && now - s_stT0 >= ENC_TEST_TIMEOUT_MS)
        stDone(TS_SKIP, s_stPhase == 1 ? "no rotation (timeout)" : "no press (timeout)");
      break;
    }
    case ST_BLE:
      if (!g_settings.bleEn) stDone(TS_SKIP, "disabled");
      else if (g_comms.bleReady()) {
        const char* addr = g_comms.bleAddress();
        stDone(TS_PASS, "%s %s", g_comms.bleConnected() ? "connected" : "advertising", addr ? addr : "");
      }
      else stDone(TS_FAIL, "radio init failed");
      break;
    case ST_FLASH: {
      if (!storage::available()) { stDone(TS_FAIL, "not available (RAM only)"); break; }
      Settings tmp;
      kick();
      const bool ok = storage::loadSettings(tmp);
      stDone(ok ? TS_PASS : TS_FAIL, ok ? "settings ok, log %u/%u" : "settings unreadable, log %u/%u",
             (unsigned)storage::logCount(), (unsigned)storage::logCapacity());
      break;
    }
    default:
      stDone(TS_SKIP, "-");
      break;
  }
}

} // namespace mm
