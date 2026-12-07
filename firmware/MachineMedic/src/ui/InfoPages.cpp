// =============================================================================
//  MachineMedic - InfoPages.cpp
//  Read-only key/value pages: About, Battery, Calibration, Bearing orders,
//  Log status / log viewer, Bluetooth, live sensor values, encoder test,
//  bump / baseline / self-test results, storage.
//  Each page is regenerated from g_state on every frame into a small builder
//  on the stack (no static RAM), so live values simply stay current.
//  Rotate scrolls, click or long press goes back (the encoder test keeps the
//  click for itself and leaves with a long press).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "UiInternal.h"
#include "Widgets.h"
#include "Format.h"
#include "../app/App.h"
#include "../app/Acquisition.h"
#include "../app/Hardware.h"
#include "../comms/Comms.h"
#include "../core/Storage.h"
#include "../config/Version.h"
#include "../analysis/Bearings.h"
#include "../analysis/Diagnosis.h"

namespace mm {
namespace ui {

namespace {

const uint8_t INFO_ROWS = 6;
const int16_t INFO_PITCH = 9;

struct InfoLine {
  char k[12];            // key (left); empty -> v is a full-width text line
  char v[26];            // value (right-aligned) or text
};

struct InfoBuilder {
  InfoLine l[28];
  uint8_t n = 0;
  void kv(const char* key, const char* fmt, ...) __attribute__((format(printf, 3, 4))) {
    if (n >= sizeof l / sizeof l[0]) return;
    snprintf(l[n].k, sizeof l[n].k, "%s", key);
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(l[n].v, sizeof l[n].v, fmt, ap);
    va_end(ap);
    ++n;
  }
  void line(const char* s) {
    if (n >= sizeof l / sizeof l[0]) return;
    l[n].k[0] = 0;
    snprintf(l[n].v, sizeof l[n].v, "%s", s ? s : "");
    ++n;
  }
  void wrap(const char* s) {          // word-wrapped text (5x7 font)
    setFont(FONT_SMALL);
    char lines[4][WRAP_CAP];
    const uint8_t k = wrapText(s, W - 6, lines, 4);
    for (uint8_t i = 0; i < k; ++i) line(lines[i]);
  }
};

// Encoder test page state (only one info page is open at a time).
int32_t s_encEdges0 = 0;
uint16_t s_encClicks = 0, s_encDoubles = 0, s_encLongs = 0;
int32_t s_encDetents = 0;
char s_encLast[12] = "-";
uint16_t s_logOffset = 0;      // trend log viewer: records back from the newest

const char* onOff(bool b) { return b ? "On" : "Off"; }

const char* infoTitle(uint16_t id) {
  switch (id) {
    case INFO_ABOUT: return "About";
    case INFO_BATTERY: return "Battery";
    case INFO_CAL: return "Calibration";
    case INFO_BEARING: return "Bearing orders";
    case INFO_LOG: return "Log status";
    case INFO_LOGVIEW: return "Trend log";
    case INFO_BLE: return "Connectivity";
    case INFO_ADXL: return "ADXL345 live";
    case INFO_IMU: return "Onboard IMU";
    case INFO_XMIC: return "External mic";
    case INFO_PDM: return "Onboard mic";
    case INFO_ENV: return "Environment";
    case INFO_ENCODER: return "Encoder test";
    case INFO_NOTASSESS: return "Not assessed";
    case INFO_BUMP: return "Bump results";
    case INFO_BASELINE: return "Baseline";
    case INFO_SELFTEST: return "Self-test";
    case INFO_STORAGE: return "Storage";
    default: return "Info";
  }
}

void settingText(uint16_t id, char* out, size_t n) { settingValueText(id, out, n); }

void buildAbout(InfoBuilder& b) {
  char t[24];
  b.kv("Firmware", "%s", MM_FW_VERSION);
  b.kv("Built", "%s", __DATE__);
  if (g_state.boardRev) b.kv("Board", "Nano33 Rev%u", (unsigned)g_state.boardRev);
  else b.kv("Board", "unknown rev");
  b.kv("ADXL345", "%s", g_state.adxlBus[0] ? g_state.adxlBus : "none");
  b.kv("IMU", "%s", g_state.imuName[0] ? g_state.imuName : "none");
  b.kv("Env", "%s", g_state.envNames[0] ? g_state.envNames : "none");
  b.kv("Ext mic", "%s", g_state.xmicPlugged ? "connected" : "not found");
  b.kv("Storage", "%s", storage::available() ? "flash" : "RAM only");
  b.kv("BLE", "%s", g_state.bleOk ? g_app.bleName() : (g_settings.bleEn ? "failed" : "off"));
  b.kv("Uptime", "%s", fmtDuration(t, sizeof t, millis() / 1000UL));
  b.kv("Reset", "%s", g_power.resetReasonText());
  b.kv("Captures", "%lu", (unsigned long)g_state.captureCount);
  b.kv("Protocol", "v%d", MM_PROTOCOL_VERSION);
}

void buildBattery(InfoBuilder& b) {
  const BatteryStatus& bt = g_state.batt;
  char t[24];
  b.kv("Voltage", "%s V", fmtFixed(t, sizeof t, bt.volts, 2));
  if (bt.present) b.kv("Charge", "%u %%", (unsigned)bt.percent);
  else b.kv("Charge", "--");
  b.kv("Source", "%s", bt.present ? "battery" : "USB");
  if (!g_settings.pwrChgDet) b.kv("Charging", "not wired");
  else b.kv("Charging", "%s", bt.chargeDone ? "full" : bt.charging ? "yes" : "no");
  b.kv("Low", "%s", bt.low ? "YES" : "no");
  b.kv("Cut-off", "%s V", fmtFixed(t, sizeof t, g_settings.pwrCutoffV, 2));
  b.kv("Divider", "%s", fmtFixed(t, sizeof t, g_settings.cal.battScale, 3));
  settingText(SID_PWR_SLEEP, t, sizeof t);
  b.kv("Auto-sleep", "%s", t);
}

void buildCal(InfoBuilder& b) {
  const Calibration& c = g_settings.cal;
  char t[24], u[24];
  static const char* const types[3] = { "none", "flat", "6-point" };
  b.kv("Accel cal", "%s", types[c.adxlCalType < 3 ? c.adxlCalType : 0]);
  if (c.adxlCalUnix) b.kv(" date", "%s", fmtShortTime(t, sizeof t, c.adxlCalUnix));
  static const char ax[3] = { 'X', 'Y', 'Z' };
  for (uint8_t i = 0; i < 3; ++i) {
    char k[12];
    snprintf(k, sizeof k, "Offset %c", ax[i]);
    b.kv(k, "%s", fmtAcc(t, sizeof t, c.adxlOffset[i], true));
  }
  for (uint8_t i = 0; i < 3; ++i) {
    char k[12];
    snprintf(k, sizeof k, "Gain %c", ax[i]);
    b.kv(k, "%s", fmtFixed(t, sizeof t, c.adxlGain[i], 4));
  }
  for (uint8_t i = 0; i < 3; ++i) {
    char k[12];
    snprintf(k, sizeof k, "IMU off %c", ax[i]);
    b.kv(k, "%s", fmtAcc(t, sizeof t, c.imuOffset[i], true));
  }
  b.kv("Ext mic", "%s dB", fmtFixed(t, sizeof t, c.xmicDb, 1));
  b.kv("PDM mic", "%s dB g%u", fmtFixed(u, sizeof u, c.pdmDb, 1), (unsigned)c.pdmCalGain);
  if (c.micCalUnix) b.kv(" date", "%s", fmtShortTime(t, sizeof t, c.micCalUnix));
  b.kv("Battery", "x%s", fmtFixed(t, sizeof t, c.battScale, 3));
}

void buildBearing(InfoBuilder& b) {
  const MachineProfile& m = activeProfile();
  const BearingConfig& bc = m.bearing;
  if (bc.libIndex == 0) {
    b.wrap("No bearing selected. Choose a model under Machine > Bearing to enable the bearing-defect rules.");
    return;
  }
  char t[24];
  b.line(bearingOptionLabel(bc.libIndex));
  float o[BD_COUNT];
  if (!resolveBearing(bc, o)) { b.line("Invalid geometry"); return; }
  float sp = g_state.adxl.valid ? g_state.adxl.speed.hz : NAN;
  const bool measured = !isnan(sp) && sp > 0.0f;
  if (!measured) sp = m.rpm / 60.0f;
  b.kv(measured ? "Speed" : "Nominal", "%s RPM", fmtRpm(t, sizeof t, sp));
  static const char* const names[BD_COUNT] = { "BPFO", "BPFI", "BSF", "FTF" };
  for (uint8_t i = 0; i < BD_COUNT; ++i) {
    char f[16], x[12];
    fmtFixed(x, sizeof x, o[i], 3);
    fmtFreq(f, sizeof f, o[i] * sp, NAN, true);
    b.kv(names[i], "%sX %s", x, f);
  }
  if (bc.libIndex == 1) {
    b.kv("Balls", "%u", (unsigned)bc.balls);
    b.kv("Ball dia", "%s mm", fmtFixed(t, sizeof t, bc.ballDiaMm, 2));
    b.kv("Pitch dia", "%s mm", fmtFixed(t, sizeof t, bc.pitchDiaMm, 2));
    b.kv("Angle", "%s deg", fmtFixed(t, sizeof t, bc.contactDeg, 1));
  }
}

void buildLog(InfoBuilder& b) {
  char t[24];
  b.kv("Logging", "%s", onOff(g_settings.logEn));
  settingText(SID_LOG_INTERVAL, t, sizeof t);
  b.kv("Interval", "%s", t);
  b.kv("On alarm", "%s", onOff(g_settings.logOnAlarm));
  b.kv("Storage", "%s", storage::available() ? "flash" : "RAM only");
  const uint16_t n = storage::logCount();
  b.kv("Records", "%u / %u", (unsigned)n, (unsigned)storage::logCapacity());
  LogRecord r;
  if (n && storage::logRead((uint16_t)(n - 1), r)) {
    if (r.flags & LOGF_TIME_VALID) b.kv("Newest", "%s", fmtShortTime(t, sizeof t, r.time));
    else b.kv("Newest", "boot+%s", fmtDuration(t, sizeof t, r.time));
  }
}

void buildBle(InfoBuilder& b) {
  if (!g_settings.bleEn) b.kv("Bluetooth", "disabled");
  else if (!g_state.bleOk) b.kv("Bluetooth", "failed");
  else b.kv("Bluetooth", "%s", g_comms.bleConnected() ? "connected" : "advertising");
  b.kv("Name", "%s", g_app.bleName());
  if (g_state.bleOk) {
    b.kv("Address", "%s", g_comms.bleAddress());
    if (g_comms.bleConnected()) b.kv("MTU", "%u", (unsigned)g_comms.bleMtu());
  }
  char t[24];
  settingText(SID_BLE_LIVE_MS, t, sizeof t);
  b.kv("Live rate", "%s", t);
  b.kv("USB", "%s", g_comms.usbConnected() ? "connected" : "no host");
}

void buildAdxl(InfoBuilder& b) {
  char t[24];
  b.kv("Bus", "%s", g_state.adxlBus[0] ? g_state.adxlBus : "none");
  if (g_state.liveAccValid) {
    static const char* const k[3] = { "X", "Y", "Z" };
    for (uint8_t i = 0; i < 3; ++i) b.kv(k[i], "%s", fmtAcc(t, sizeof t, g_state.liveAccG[i], true));
    const float m = sqrtf(g_state.liveAccG[0] * g_state.liveAccG[0] + g_state.liveAccG[1] * g_state.liveAccG[1] +
                          g_state.liveAccG[2] * g_state.liveAccG[2]);
    b.kv("|a|", "%s", fmtAcc(t, sizeof t, m, true));
    char p[12], r[12];
    b.kv("Pitch/roll", "%s / %s", fmtFixed(p, sizeof p, g_state.tiltPitch, 1), fmtFixed(r, sizeof r, g_state.tiltRoll, 1));
  } else {
    b.line("No live samples");
  }
  settingText(SID_ADXL_ODR, t, sizeof t);
  b.kv("Rate", "%s", t);
  settingText(SID_ADXL_RANGE, t, sizeof t);
  b.kv("Range", "%s", t);
  if (g_state.adxl.valid) {
    b.kv("Last vel", "%s", fmtVel(t, sizeof t, g_state.adxl.overallVel, true));
    b.kv("Quality", "%s%s", g_state.adxl.clipped ? "CLIPPED " : "", g_state.adxl.overrun ? "OVERRUN" :
         (g_state.adxl.clipped ? "" : "ok"));
  }
  requestAnim(250);
}

void buildImu(InfoBuilder& b) {
  char t[24];
  b.kv("Chip", "%s", g_state.imuName[0] ? g_state.imuName : "none");
  settingText(SID_IMU_ODR, t, sizeof t);
  b.kv("Rate", "%s", t);
  const VibrationResult& v = g_state.imu;
  if (!v.valid) { b.line("No capture yet"); return; }
  static const char* const k[3] = { "DC X", "DC Y", "DC Z" };
  for (uint8_t i = 0; i < 3; ++i) b.kv(k[i], "%s", fmtAcc(t, sizeof t, v.axis[i].dcG, true));
  static const char* const r[3] = { "RMS X", "RMS Y", "RMS Z" };
  for (uint8_t i = 0; i < 3; ++i) b.kv(r[i], "%s", fmtAcc(t, sizeof t, v.axis[i].accRms, true));
  b.kv("Vel", "%s", fmtVel(t, sizeof t, v.overallVel, true));
  b.kv("Fs", "%s Hz", fmtFixed(t, sizeof t, v.fs, 0));
}

void buildMic(InfoBuilder& b, bool ext) {
  char t[24];
  if (ext) b.kv("Module", "%s", g_state.xmicPlugged ? "connected" : "not found");
  const AcousticResult& a = ext ? g_state.xmic : g_state.pdm;
  if (ext) { settingText(SID_XMIC_INPUT, t, sizeof t); b.kv("Input", "%s", t); }
  if (ext && g_settings.xmicInput == 0) {
    b.kv("Gain", "auto");                         // Direct: the range follows AO's DC level
  } else {
    settingText(ext ? SID_XMIC_GAIN : SID_PDM_GAIN, t, sizeof t);
    b.kv("Gain", "%s", t);
  }
  settingText(ext ? SID_XMIC_RATE : SID_PDM_RATE, t, sizeof t);
  b.kv("Rate", "%s", t);
  if (!a.valid) { b.line("No capture yet"); return; }
  b.kv("Level", "%s dB(A)", fmtFixed(t, sizeof t, a.levelDbA, 1));
  b.kv("SPL", "%s dB", fmtFixed(t, sizeof t, a.levelDbSpl, 1));
  b.kv("Full scale", "%s dBFS", fmtFixed(t, sizeof t, a.levelDbFs, 1));
  b.kv("Peak", "%s dB", fmtFixed(t, sizeof t, a.peakDbSpl, 1));
  b.kv("Kurtosis", "%s", fmtFixed(t, sizeof t, a.kurtosis, 1));
  b.kv("Clipped", "%s", a.clipped ? "YES" : "no");
}

void buildEnv(InfoBuilder& b) {
  char t[24];
  b.kv("Sensors", "%s", g_state.envNames[0] ? g_state.envNames : "none");
  const EnvReading& e = g_state.env;
  if (!e.valid) { b.line("No reading yet"); return; }
  b.kv("Temp", "%s", fmtTemp(t, sizeof t, e.tempC, true));
  b.kv("Humidity", "%s %%", fmtFixed(t, sizeof t, e.humidity, 0));
  b.kv("Pressure", "%s hPa", fmtFixed(t, sizeof t, e.pressureHpa, 1));
  b.kv("Age", "%s", fmtDuration(t, sizeof t, (millis() - e.tMs) / 1000UL));
}

void buildEncoder(InfoBuilder& b) {
  const int32_t edges = g_encoder.rawEdges() - s_encEdges0;
  b.kv("Raw edges", "%ld", (long)edges);
  b.kv("Steps/det.", "%u", (unsigned)g_settings.encSteps);
  b.kv("Detents", "%ld", (long)s_encDetents);
  b.kv("Button", "%s", g_encoder.pressed() ? "DOWN" : "up");
  b.kv("Clicks", "%u / %u dbl", (unsigned)s_encClicks, (unsigned)s_encDoubles);
  b.kv("Last", "%s", s_encLast);
  b.wrap("One click should move 1 detent; if it moves 2 or 0.5, change Steps/detent. Hold to exit.");
  requestAnim(100);
}

void buildNotAssessed(InfoBuilder& b) {
  const uint32_t m = g_state.diag.notAssessable;
  if (!g_state.diag.valid) { b.line("No diagnosis yet"); return; }
  if (!m) { b.line("Everything was assessed"); return; }
  for (uint8_t f = 1; f < FAULT_COUNT; ++f) if (m & (1UL << f)) b.line(faultName(f));
  b.wrap("Missing sensor or machine data (speed, bearing, teeth, blades, poles).");
}

void buildBump(InfoBuilder& b) {
  const BumpResult& r = g_state.bump;
  char t[24];
  if (!r.valid) { b.wrap("No bump test for this profile. Tools > Bump test, machine stopped."); return; }
  b.kv("Hits", "%u", (unsigned)r.hits);
  if (r.timeUnix) b.kv("Date", "%s", fmtShortTime(t, sizeof t, r.timeUnix));
  if (!r.count) b.line("No clear resonance found");
  for (uint8_t i = 0; i < r.count && i < 5; ++i) {
    char k[12], f[16], d[12];
    snprintf(k, sizeof k, "f%u", (unsigned)(i + 1));
    fmtFreq(f, sizeof f, r.freqHz[i], NAN, true);
    if (isnan(r.dampingPct[i])) b.kv(k, "%s", f);
    else b.kv(k, "%s z%s%%", f, fmtFixed(d, sizeof d, r.dampingPct[i], 1));
  }
}

void buildBaseline(InfoBuilder& b) {
  char t[24];
  b.kv("Profile", "P%u", (unsigned)(g_settings.activeProfile + 1));
  b.kv("Baseline", "%s", g_state.baselineValid ? "learned" : "none");
  if (g_state.mode == MODE_BASELINE)
    b.kv("Learning", "%u / %u", (unsigned)g_state.baselineProgress, (unsigned)g_state.baselineTarget);
  b.kv("Anomaly", "%s", fmtFixed(t, sizeof t, g_state.diag.valid ? g_state.diag.anomaly : NAN, 1));
  b.kv("Warn at", "%s", fmtFixed(t, sizeof t, activeProfile().anomalyWarn, 1));
  b.wrap("Score = RMS of z-scores vs. the healthy captures. 1-2 normal, >3 investigate.");
}

const char* testStatusText(uint8_t s) {
  switch (s) {
    case TS_RUNNING: return "...";
    case TS_PASS: return "PASS";
    case TS_FAIL: return "FAIL";
    case TS_WARN: return "WARN";
    case TS_SKIP: return "skip";
    default: return "-";
  }
}

void buildSelfTest(InfoBuilder& b) {
  if (!g_state.selftestCount) { b.wrap("Not run yet. Tools > Self-test."); return; }
  for (uint8_t i = 0; i < g_state.selftestCount && i < MM_SELFTEST_MAX; ++i) {
    const SelfTestItem& it = g_state.selftest[i];
    b.kv(it.name, "%s", testStatusText(it.status));
    if (it.detail[0]) { char d[WRAP_CAP]; snprintf(d, sizeof d, " %s", it.detail); b.line(d); }
  }
}

void buildStorage(InfoBuilder& b) {
  b.kv("Flash", "%s", storage::available() ? "OK" : "disabled");
  b.kv("Region", "0x%05lX", (unsigned long)MM_FLASH_REGION_START);
  b.kv("Sketch end", "0x%05lX", (unsigned long)storage::programEnd());
  b.kv("Log", "%u / %u", (unsigned)storage::logCount(), (unsigned)storage::logCapacity());
  b.kv("Settings", "%s", settingsDirty() ? "unsaved" : "saved");
  b.kv("Baseline", "%s", g_state.baselineValid ? "stored" : "none");
}

void build(uint16_t id, InfoBuilder& b) {
  switch (id) {
    case INFO_ABOUT: buildAbout(b); break;
    case INFO_BATTERY: buildBattery(b); break;
    case INFO_CAL: buildCal(b); break;
    case INFO_BEARING: buildBearing(b); break;
    case INFO_LOG: buildLog(b); break;
    case INFO_BLE: buildBle(b); break;
    case INFO_ADXL: buildAdxl(b); break;
    case INFO_IMU: buildImu(b); break;
    case INFO_XMIC: buildMic(b, true); break;
    case INFO_PDM: buildMic(b, false); break;
    case INFO_ENV: buildEnv(b); break;
    case INFO_ENCODER: buildEncoder(b); break;
    case INFO_NOTASSESS: buildNotAssessed(b); break;
    case INFO_BUMP: buildBump(b); break;
    case INFO_BASELINE: buildBaseline(b); break;
    case INFO_SELFTEST: buildSelfTest(b); break;
    case INFO_STORAGE: buildStorage(b); break;
    default: b.line("-"); break;
  }
}

void drawLines(const InfoBuilder& b, uint8_t top) {
  const bool scroll = b.n > INFO_ROWS;
  const int16_t xr = scroll ? W - 4 : W - 1;
  setFont(FONT_SMALL);
  for (uint8_t r = 0; r < INFO_ROWS && top + r < b.n; ++r) {
    const InfoLine& L = b.l[top + r];
    const int16_t y = TITLE_H + 8 + r * INFO_PITCH;
    if (!L.k[0]) { textFit(1, y, xr - 1, L.v); continue; }
    const int16_t kw = textFit(1, y, 60, L.k);
    char v[28];
    fitCopy(v, sizeof v, L.v, xr - (kw + 6));
    textRight(xr, y, v);
  }
  if (scroll) drawScrollbar(W - 2, TITLE_H + 1, INFO_ROWS * INFO_PITCH, b.n, top, INFO_ROWS);
}

// ---------------------------------------------------- trend log viewer ---
void logViewDraw(Page& p) {
  const uint16_t n = storage::logCount();
  if (n == 0) {
    drawTitleBar("Trend log", nullptr);
    drawCenterMessage("Log is empty", storage::available() ? "Records are written while recording"
                                                           : "No flash storage");
    return;
  }
  (void)p;
  if (s_logOffset >= n) s_logOffset = (uint16_t)(n - 1);
  const uint16_t first = s_logOffset;
  char pos[16];
  snprintf(pos, sizeof pos, "%u/%u", (unsigned)(first + 1), (unsigned)n);
  drawTitleBar("Trend log", pos);
  setFont(FONT_SMALL);
  for (uint8_t i = 0; i < 3 && first + i < n; ++i) {
    LogRecord r;
    const uint16_t idx = (uint16_t)(n - 1 - (first + i));
    if (!storage::logRead(idx, r)) continue;
    const int16_t y = TITLE_H + 8 + i * 18;
    char t[20], l1[40], l2[40], v[16];
    if (r.flags & LOGF_TIME_VALID) fmtShortTime(t, sizeof t, r.time);
    else { char d[12]; snprintf(t, sizeof t, "+%s", fmtDuration(d, sizeof d, r.time)); }
    snprintf(l1, sizeof l1, "%s P%u%s", t, (unsigned)(r.profile + 1), (r.flags & LOGF_ALARM) ? " ALARM" : "");
    text(1, y, l1);
    fmtVel(v, sizeof v, r.velRms_x100 == 0xFFFF ? NAN : r.velRms_x100 / 100.0f, true);
    char rpm[12];
    fmtRpm(rpm, sizeof rpm, r.rpm ? r.rpm / 60.0f : NAN);
    if (r.health > 100)                           // no diagnosis (Automatic Diagnostic off)
      snprintf(l2, sizeof l2, " %s %srpm", v, rpm);
    else if (r.topFault && r.topFault < FAULT_COUNT)
      snprintf(l2, sizeof l2, " %s H%u %s", v, (unsigned)r.health, faultShort(r.topFault));
    else
      snprintf(l2, sizeof l2, " %s H%u ok", v, (unsigned)r.health);
    textFit(1, y + 8, W - 5, l2);
  }
  drawScrollbar(W - 2, TITLE_H + 1, 54, n, first, 3);
}

} // namespace

// ================================================================ public ===
void infoOpen(uint16_t id) {
  Page* p = pagePush(PG_INFO);
  p->arg = id;
  s_logOffset = 0;
  if (id == INFO_ENCODER) {
    s_encEdges0 = g_encoder.rawEdges();
    s_encClicks = s_encDoubles = s_encLongs = 0;
    s_encDetents = 0;
    snprintf(s_encLast, sizeof s_encLast, "-");
  }
}

void infoDraw(Page& p) {
  if (p.arg == INFO_LOGVIEW) { logViewDraw(p); return; }
  InfoBuilder b;
  build(p.arg, b);
  if (b.n > INFO_ROWS && p.top > b.n - INFO_ROWS) p.top = (uint8_t)(b.n - INFO_ROWS);
  if (b.n <= INFO_ROWS) p.top = 0;
  char pos[10] = "";
  if (b.n > INFO_ROWS) snprintf(pos, sizeof pos, "%u/%u", (unsigned)(p.top + 1), (unsigned)(b.n - INFO_ROWS + 1));
  drawTitleBar(infoTitle(p.arg), pos);
  drawLines(b, p.top);
  if (p.arg == INFO_ADXL || p.arg == INFO_ENV || p.arg == INFO_BATTERY || p.arg == INFO_ABOUT ||
      p.arg == INFO_SELFTEST)
    requestAnim(500);
}

void infoInput(Page& p, const InputEvent& ev) {
  if (p.arg == INFO_ENCODER) {        // the test page shows every event instead of acting on it
    switch (ev.type) {
      case IN_ROTATE: s_encDetents += ev.delta; snprintf(s_encLast, sizeof s_encLast, "turn %+d", ev.delta); break;
      case IN_CLICK: ++s_encClicks; snprintf(s_encLast, sizeof s_encLast, "click"); break;
      case IN_DOUBLE: ++s_encDoubles; snprintf(s_encLast, sizeof s_encLast, "double"); break;
      case IN_DOWN: snprintf(s_encLast, sizeof s_encLast, "down"); break;
      case IN_UP: snprintf(s_encLast, sizeof s_encLast, "up"); break;
      case IN_LONG: pagePop(); break;
      default: break;
    }
    return;
  }
  if (ev.type == IN_ROTATE) {
    if (p.arg == INFO_LOGVIEW) {
      const long n = storage::logCount();
      long s = (long)s_logOffset + ev.delta;
      if (s > n - 1) s = n - 1;
      if (s < 0) s = 0;
      s_logOffset = (uint16_t)s;
      return;
    }
    int t = (int)p.top + ev.delta;
    if (t < 0) t = 0;
    if (t > 40) t = 40;
    p.top = (uint8_t)t;               // clamped against the content in infoDraw
  } else if (ev.type == IN_CLICK || ev.type == IN_LONG) {
    pagePop();
  }
}

} // namespace ui
} // namespace mm
