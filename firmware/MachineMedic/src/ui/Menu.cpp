// =============================================================================
//  MachineMedic - Menu.cpp
//  Data-driven menu engine (see Menu.h) and the App actions behind ACTION
//  items.  Rows show "label ..... value"; the value text, the editor and the
//  footer help of SETTING rows come from the settings registry, converted to
//  the display units selected under Units.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Menu.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "UiInternal.h"
#include "Widgets.h"
#include "Format.h"
#include "Icons.h"
#include "Ui.h"
#include "../app/App.h"
#include "../app/Acquisition.h"
#include "../core/Storage.h"
#include "../drivers/Power.h"
#include "../drivers/PdmMic.h"

namespace mm {
namespace ui {

namespace {

const uint8_t ROW_ADVANCED = 0xFE;     // synthetic "Advanced >" row
const uint8_t MAX_VISIBLE = 40;

struct Visible {
  uint8_t n;
  uint8_t idx[MAX_VISIBLE];            // item index, or ROW_ADVANCED
};

bool condOk(uint8_t c) {
  switch (c) {
    case IC_BRG_CUSTOM:   return activeProfile().bearing.libIndex == 1;
    case IC_SPEED_AUTO:   return activeProfile().speedMode == SPEEDMODE_AUTO;
    case IC_STREAMING:    return g_acq.streaming() || g_state.mode == MODE_STREAM;
    case IC_ALARM_CUSTOM: return activeProfile().alarmMode == ALARMMODE_CUSTOM;
    default:              return true;
  }
}

bool isAdvanced(const MenuItem& it) {
  return it.kind == IK_SETTING && it.arg < SID_COUNT && (settingDef(it.arg).flags & SF_ADVANCED);
}

void buildVisible(const Page& p, Visible& v) {
  const Menu& m = *p.menu;
  bool anyNormal = false, anyAdv = false;
  for (uint8_t i = 0; i < m.count; ++i) {
    if (!condOk(m.items[i].cond)) continue;
    if (isAdvanced(m.items[i])) anyAdv = true; else anyNormal = true;
  }
  const bool advMode = (p.flags & PF_ADVANCED) || !anyNormal;
  v.n = 0;
  for (uint8_t i = 0; i < m.count && v.n < MAX_VISIBLE - 1; ++i) {
    const MenuItem& it = m.items[i];
    if (!condOk(it.cond)) continue;
    if (advMode == isAdvanced(it)) v.idx[v.n++] = i;
  }
  if (!advMode && anyAdv) v.idx[v.n++] = ROW_ADVANCED;
}

const char* itemLabel(const MenuItem& it) {
  if (it.kind == IK_ACTION && it.arg == ACT_RECORD)
    return g_state.mode == MODE_MONITOR ? "Stop recording" : "Start recording";
  if (it.kind == IK_ACTION && it.arg == ACT_AUTODIAG) return g_state.autoDiag ? "Stop" : "Start";
  if (it.label) return it.label;
  if (it.kind == IK_SETTING && it.arg < SID_COUNT) return settingDef(it.arg).label;
  if (it.kind == IK_SCREEN) return screenTitle((uint8_t)it.arg);
  return "";
}

const char* itemHelp(const MenuItem& it) {
  if (it.help) return it.help;
  if (it.kind == IK_SETTING && it.arg < SID_COUNT) return settingDef(it.arg).help;
  return nullptr;
}

const char* sensorName(uint8_t s) {
  switch (s) {
    case SENSOR_ADXL: return "ADXL345";
    case SENSOR_IMU: return "IMU";
    case SENSOR_PDM: return "onboard mic";
    case SENSOR_XMIC: return "ext. mic";
    default: return "?";
  }
}

// Right-hand value of ACTION rows that represent a state.
bool actionValueText(uint16_t act, char* out, size_t n) {
  switch (act) {
    case ACT_HOLD:    snprintf(out, n, "%s", g_state.hold ? "On" : "Off"); return true;
    case ACT_PROFILE: snprintf(out, n, "P%u", (unsigned)(g_settings.activeProfile + 1)); return true;
    case ACT_AUTODIAG_STATUS: snprintf(out, n, "%s", g_state.autoDiag ? "Running" : "Off"); return true;
    case ACT_STREAM_STOP:                     // the streamed sensor, or how many stream (app request)
      if (g_acq.streamCount() > 1) { snprintf(out, n, "%u sensors", (unsigned)g_acq.streamCount()); return true; }
      if (g_acq.streaming()) { snprintf(out, n, "%s", sensorShortName(g_acq.streamSensor())); return true; }
      return false;
    default: return false;
  }
}

void drawRow(int16_t rowTop, const MenuItem* it, bool selected, int16_t xr) {
  U8G2& g = gfx();
  if (selected) { box(0, rowTop, xr + 2, ROW_H); g.setDrawColor(0); }
  const int16_t base = rowTop + 7;
  const char* label = it ? itemLabel(*it) : "Advanced";
  char val[28];
  val[0] = 0;
  bool arrow = !it;
  if (it) {
    switch (it->kind) {
      case IK_SUBMENU: case IK_INFO: arrow = true; break;
      case IK_SETTING: settingValueText(it->arg, val, sizeof val); break;
      case IK_ACTION: actionValueText(it->arg, val, sizeof val); break;
      case IK_DIAG:
        arrow = true;
        if (g_state.diag.valid) snprintf(val, sizeof val, "%u", (unsigned)g_state.diag.count);
        break;
      case IK_SCREEN:
        if (!screenEnabled((uint8_t)it->arg)) snprintf(val, sizeof val, "hidden");
        break;
      case IK_SENSOR:
        snprintf(val, sizeof val, "%s", recStateText(sensorRecState((uint8_t)it->arg)));
        break;
      default: break;
    }
  }
  if (selected) tint(0, rowTop, xr + 2, ROW_H, RGB_AMBER);
  int16_t right = xr;
  if (arrow) {
    right -= ICON_ARROW_W;
    icon(right, rowTop + 2, ICON_ARROW_W, ICON_ARROW_H, ICON_ARROW);
    right -= 3;
  }
  setFont(FONT_NORMAL);
  const int16_t labelW = textWidth(label);
  int16_t valW = 0;
  if (val[0]) {
    // Value in the normal font if it fits next to the label, else the small
    // font, else truncated (the editor always shows the full text).
    int16_t room = right - (2 + labelW + 5);
    if (room < 30) room = 30;
    if (textWidth(val) > room) {
      setFont(FONT_SMALL);
      if (textWidth(val) > room) { char t[28]; fitCopy(t, sizeof t, val, room); snprintf(val, sizeof val, "%s", t); }
    }
    valW = textWidth(val);
    textRight(right, base, val);
    setFont(FONT_NORMAL);
    if (!selected && it && it->kind == IK_SENSOR) {      // Record page: what happens to the sensor
      const uint8_t rs = sensorRecState((uint8_t)it->arg);
      const uint16_t c = rs == RS_REC ? RGB_RED : rs == RS_READY ? RGB_GREEN : rs == RS_OFF ? RGB_GREY
                                                                             : RGB_ORANGE;
      tint(right - valW, rowTop, valW, ROW_H, c);
    }
    if (!selected && it && it->kind == IK_ACTION && it->arg == ACT_AUTODIAG_STATUS && g_state.autoDiag)
      tint(right - valW, rowTop, valW, ROW_H, RGB_GREEN);
  }
  // A long label ("Automatic Diagnostic") takes the small font before it is cut.
  const int16_t room = right - 2 - (valW ? valW + 4 : 0);
  if (textWidth(label) > room) setFont(FONT_SMALL);
  textFit(2, base, room, label);
  g.setDrawColor(1);
}

const MenuItem* itemAt(const Page& p, const Visible& v, uint8_t row) {
  if (row >= v.n || v.idx[row] == ROW_ADVANCED) return nullptr;
  return &p.menu->items[v.idx[row]];
}

void openValuePrompt(uint16_t act) {
  switch (act) {
    case ACT_BUMP:
      numberOpenValue(ACT_BUMP, "Taps to average", 1, 10, 1, 5, 0, "",
                      "Machine OFF. Tap near the sensor with a soft mallet");
      break;
    case ACT_BASELINE:
      numberOpenValue(ACT_BASELINE, "Captures", 3, 50, 1, 10, 0, "",
                      "Machine healthy and running at normal load");
      break;
    default: break;
  }
}

// Record page sensor row: switch the sensor on or off (the same setting as
// Sensors > ... > Enabled) and say why a switched-on sensor will not record.
void toggleSensor(uint8_t sensor) {
  const uint16_t id = sensorEnableSetting(sensor);
  if (id == NO_SETTING) return;
  activateSetting(id);
  if (settingGet(id) == 0.0f) return;
  if (!(g_state.sensorsPresent & sensorBit(sensor))) toastMsg("Not detected - check the wiring", 2500);
  else if (sensor == SENSOR_XMIC && g_settings.xmicDetect && !g_state.xmicPlugged) toastMsg("Mic module not found - check AO", 2500);
}

// "Recording: ACC MIC PDM" - the sensors the capture uses, in chip order.
void recordToast() {
  char t[44];
  size_t len = (size_t)snprintf(t, sizeof t, "Recording:");
  for (uint8_t i = 0; i < 4 && len < sizeof t; ++i) {
    const uint8_t s = kRecordSensors[i];
    if (sensorRecState(s) == RS_REC) len += (size_t)snprintf(t + len, sizeof t - len, " %s", sensorChipName(s));
  }
  toastMsg(t, 2500);
}

void activateItem(Page& p, const Visible& v) {
  if (p.sel >= v.n) return;
  if (v.idx[p.sel] == ROW_ADVANCED) { menuOpen(p.menu, PF_ADVANCED); return; }
  const MenuItem& it = p.menu->items[v.idx[p.sel]];
  switch (it.kind) {
    case IK_SUBMENU: if (it.sub) menuOpen(it.sub, 0); break;
    case IK_SETTING: activateSetting(it.arg); break;
    case IK_INFO: infoOpen(it.arg); break;
    case IK_SCREEN: jumpToScreen((uint8_t)it.arg); break;
    case IK_DIAG: diagListOpen(); break;
    case IK_SENSOR: toggleSensor((uint8_t)it.arg); break;
    case IK_ACTION:
      if (it.flags & IF_CONFIRM) confirmOpen(it.arg, NAN);
      else if (it.arg == ACT_PROFILE) profileOpen();
      else if (it.arg == ACT_BUMP || it.arg == ACT_BASELINE) openValuePrompt(it.arg);
      else runAction(it.arg, NAN);
      break;
    default: break;
  }
}

void saveSettingsNow() {
  if (!storage::available()) { toastMsg("No flash storage", 2000); return; }
  if (storage::saveSettings(g_settings)) { settingsClearDirty(); toastMsg("Settings saved"); }
  else toastError("Save failed");
}

void resetCalibration() {
  for (uint16_t id = SID_CAL_AX_OX; id <= SID_CAL_BATT; ++id) settingSet(id, settingDef(id).defV);
  Calibration& c = g_settings.cal;
  for (uint8_t i = 0; i < 3; ++i) { c.imuGain[i] = 1.0f; }
  c.pdmCalGain = PDM_DEFAULT_GAIN;
  c.adxlCalType = 0;
  c.adxlCalUnix = 0;
  c.micCalUnix = 0;
  settingsNotifyChanged(SID_CAL_AX_OX);       // schedules the deferred save
  const uint16_t f = settingsTakeApplyFlags();
  if (f) g_app.applySettings(f);
}

} // namespace

// ------------------------------------------------------------ value text ---
void settingValueText(uint16_t id, char* out, size_t n) {
  if (!out || n == 0) return;
  out[0] = 0;
  if (id >= SID_COUNT) return;
  const SettingDef& d = settingDef(id);
  switch (d.type) {
    case ST_BOOL:
      snprintf(out, n, "%s", settingGet(id) != 0.0f ? "On" : "Off");
      return;
    case ST_ENUM:
    case ST_ENUM16:
      if (id == SID_M_POLES && settingGet(id) == 0.0f) { snprintf(out, n, "Unknown"); return; }
      if (!settingGetText(id, out, n)) snprintf(out, n, "?");
      return;
    case ST_STRING:
      settingGetRaw(id, out, n);
      if (!out[0]) snprintf(out, n, "%s", id == SID_BLE_NAME ? "auto" : "-");
      return;
    default: break;
  }
  const float v = settingGet(id);
  if (v == 0.0f) {
    const char* z = zeroText(id);
    if (z) { snprintf(out, n, "%s", z); return; }
  }
  const char* du = d.unit;
  const float dv = settingToDisplay(d.unit, v, &du);
  char num[16];
  fmtFixed(num, sizeof num, dv, displayDecimals(id));
  if (du && *du) snprintf(out, n, "%s %s", num, du);
  else snprintf(out, n, "%s", num);
}

const char* zeroText(uint16_t id) {
  switch (id) {
    case SID_DISP_DIM: case SID_DISP_OFF: case SID_PWR_SLEEP: return "Never";
    case SID_MON_GAP: return "None";
    case SID_M_TEETH: case SID_M_BLADES: return "None";
    default: return nullptr;
  }
}

int displayDecimals(uint16_t id) {
  const SettingDef& d = settingDef(id);
  int dec = d.decimals;
  const char* du = d.unit;
  settingToDisplay(d.unit, 1.0f, &du);
  if (d.unit && du && strcmp(d.unit, du) != 0) {
    if (strcmp(du, "in/s") == 0) dec += 1;                 // 2.8 mm/s -> 0.110 in/s
    const float stp = settingStepToDisplay(d.unit, d.step > 0.0f ? d.step : 1.0f);
    const int sd = stepDecimals(stp);
    if (sd > dec) dec = sd;
  }
  if (d.type != ST_FLOAT && dec > 0 && du == d.unit) dec = 0;
  return dec > 4 ? 4 : dec;
}

// ---------------------------------------------------------------- engine ---
void menuOpen(const Menu* m, uint8_t flags) {
  if (!m) return;
  Page* p = pagePush(PG_MENU);
  p->menu = m;
  p->flags = flags;
}

void menuDraw(Page& p) {
  Visible v;
  buildVisible(p, v);
  if (v.n == 0) { drawTitleBar(p.menu->title, nullptr); drawCenterMessage("Empty", nullptr); return; }
  if (p.sel >= v.n) p.sel = (uint8_t)(v.n - 1);
  if (p.sel < p.top) p.top = p.sel;
  if (p.sel >= p.top + LIST_ROWS) p.top = (uint8_t)(p.sel - LIST_ROWS + 1);
  if (p.top + LIST_ROWS > v.n) p.top = (uint8_t)(v.n > LIST_ROWS ? v.n - LIST_ROWS : 0);

  char title[32];
  if (p.menu->titleKind == MT_PROFILE) {
    snprintf(title, sizeof title, "P%u %s", (unsigned)(g_settings.activeProfile + 1), activeProfile().name);
  } else if (p.flags & PF_ADVANCED) {
    snprintf(title, sizeof title, "%s: advanced", p.menu->title);
  } else {
    snprintf(title, sizeof title, "%s", p.menu->title);
  }
  char pos[8] = "";
  if (v.n > LIST_ROWS) snprintf(pos, sizeof pos, "%u/%u", (unsigned)(p.sel + 1), (unsigned)v.n);
  setFont(FONT_SMALL);                            // the title bar's font: a long title keeps its
  if (pos[0] && textWidth(title) + textWidth(pos) + 8 > W) pos[0] = 0;   // words (the scrollbar shows where)
  drawTitleBar(title, pos);

  const bool scroll = v.n > LIST_ROWS;
  const int16_t xr = scroll ? W - 5 : W - 2;
  for (uint8_t r = 0; r < LIST_ROWS && p.top + r < v.n; ++r) {
    const uint8_t row = (uint8_t)(p.top + r);
    drawRow(TITLE_H + 1 + r * ROW_H, itemAt(p, v, row), row == p.sel, xr);
  }
  if (scroll) drawScrollbar(W - 2, TITLE_H + 1, LIST_ROWS * ROW_H, v.n, p.top, LIST_ROWS);
  const MenuItem* it = itemAt(p, v, p.sel);
  drawFooter(it ? itemHelp(*it) : "More settings for experts");
}

void menuInput(Page& p, const InputEvent& ev) {
  Visible v;
  buildVisible(p, v);
  switch (ev.type) {
    case IN_ROTATE: {
      int s = (int)p.sel + ev.delta;
      if (s < 0) s = 0;
      if (s >= (int)v.n) s = v.n ? v.n - 1 : 0;
      if (s != p.sel) { p.sel = (uint8_t)s; selectionChanged(); }
      break;
    }
    case IN_CLICK: activateItem(p, v); break;
    case IN_LONG: pagePop(); break;
    default: break;
  }
}

// --------------------------------------------------------------- settings --
void activateSetting(uint16_t id) {
  if (id >= SID_COUNT) return;
  const SettingDef& d = settingDef(id);
  if (d.flags & SF_READONLY) { toastMsg("Read-only"); return; }
  if (id == SID_PROFILE) { profileOpen(); return; }
  switch (d.type) {
    case ST_BOOL:
      if (settingSet(id, settingGet(id) != 0.0f ? 0.0f : 1.0f)) settingChanged(id);
      else toastError("Not allowed");
      break;
    case ST_ENUM: case ST_ENUM16: enumOpen(id); break;
    case ST_STRING: textOpen(id); break;
    default: numberOpenSetting(id); break;
  }
}

void settingChanged(uint16_t id) {
  if (id >= SID_COUNT) return;
  const SettingDef& d = settingDef(id);
  const uint16_t f = settingsTakeApplyFlags();
  if (f) g_app.applySettings(f);
  if (d.flags & SF_APPLY_DISPLAY) g_ui.applyDisplaySettings();
  if (d.flags & SF_REBOOT) toastMsg("Saved - reboot to apply", 2000);
  markDirty();
}

// ---------------------------------------------------------------- actions --
bool actionNeedsIdle(uint16_t act) {
  return act == ACT_SAVE || act == ACT_LOG_CLEAR;
}

const char* actionLabel(uint16_t act) {
  switch (act) {
    case ACT_BASELINE_CLEAR: return "Clear baseline?";
    case ACT_CAL_RESET: return "Reset calibration?";
    case ACT_LOG_CLEAR: return "Clear the log?";
    case ACT_DEFAULTS: return "Restore defaults?";
    case ACT_FACTORY: return "Factory reset?";
    case ACT_REBOOT: return "Reboot now?";
    case ACT_BOOTLOADER: return "Enter bootloader?";
    case ACT_SLEEP: return "Sleep now?";
    default: return "Are you sure?";
  }
}

const char* actionWarning(uint16_t act) {
  switch (act) {
    case ACT_BASELINE_CLEAR: return "Deletes the learned healthy fingerprint of this machine.";
    case ACT_CAL_RESET: return "Offsets, gains and mic levels go back to the defaults.";
    case ACT_LOG_CLEAR: return "Erases every stored trend record.";
    case ACT_DEFAULTS: return "All settings and profiles reset. Calibration is kept.";
    case ACT_FACTORY: return "Erases everything incl. calibration and log, then reboots.";
    case ACT_REBOOT: return "Unsaved settings are written first.";
    case ACT_BOOTLOADER: return "For firmware updates. Double-tap reset to leave.";
    case ACT_SLEEP: return "Press the knob to wake up.";
    default: return nullptr;
  }
}

void runAction(uint16_t act, float value) {
  if (actionNeedsIdle(act) && g_acq.busy()) { deferUntilIdle(act, value); return; }
  bool ok = true;
  switch (act) {
    case ACT_MEASURE: ok = g_app.measureOnce(); break;
    case ACT_RECORD: {
      const bool on = g_state.mode != MODE_MONITOR;
      if (on && !g_state.recordMask) { toastMsg("Nothing to record - switch a sensor on", 2500); break; }
      ok = g_app.setMonitoring(on);
      if (!ok) break;
      pagePopAll();                               // watch it on the live screen
      if (on) recordToast();
      else toastMsg("Recording stopped", 1500);
      break;
    }
    case ACT_HOLD:
      g_app.toggleHold();
      toastMsg(g_state.hold ? "HOLD: results frozen" : "HOLD off");
      break;
    case ACT_BUMP: ok = g_app.startBumpTest((uint8_t)(isnan(value) ? 5.0f : value)); break;
    case ACT_BASELINE: ok = g_app.startBaseline((uint8_t)(isnan(value) ? 10.0f : value)); break;
    case ACT_BASELINE_CLEAR: ok = g_app.clearBaseline(); if (ok) toastMsg("Baseline cleared"); break;
    case ACT_SELFTEST: ok = g_app.startSelfTest(); break;
    case ACT_STREAM_ADXL: case ACT_STREAM_IMU: case ACT_STREAM_XMIC: case ACT_STREAM_PDM: {
      static const uint8_t sensor[4] = { SENSOR_ADXL, SENSOR_IMU, SENSOR_XMIC, SENSOR_PDM };
      const uint8_t s = sensor[act - ACT_STREAM_ADXL];
      ok = g_app.startStream(s);
      if (ok) { char t[40]; snprintf(t, sizeof t, "Streaming %s", sensorName(s)); toastMsg(t); }
      break;
    }
    case ACT_STREAM_STOP: g_app.stopStream(); toastMsg("Stream stopped"); break;
    case ACT_CAL_ADXL_FLAT: ok = g_app.startCalibration(CAL_ADXL_FLAT); break;
    case ACT_CAL_ADXL_6PT: ok = g_app.startCalibration(CAL_ADXL_6PT); break;
    case ACT_CAL_ADXL_REF: ok = g_app.startCalibration(CAL_ADXL_REF); break;
    case ACT_CAL_IMU_FLAT: ok = g_app.startCalibration(CAL_IMU_FLAT); break;
    case ACT_CAL_XMIC: ok = g_app.startCalibration(CAL_XMIC_SPL); break;
    case ACT_CAL_PDM: ok = g_app.startCalibration(CAL_PDM_SPL); break;
    case ACT_CAL_BATT: ok = g_app.startCalibration(CAL_BATTERY); break;
    case ACT_CAL_RESET: resetCalibration(); toastMsg("Calibration reset"); break;
    case ACT_LOG_NOW: ok = g_app.logNow(); if (ok) toastMsg("Record written"); break;
    case ACT_LOG_CLEAR: ok = storage::logClear(); if (ok) toastMsg("Log cleared"); break;
    case ACT_ALARM_ACK: g_app.acknowledgeAlarm(); toastMsg("Alarm acknowledged"); break;
    case ACT_SLEEP: g_app.sleepNow(); break;        // never returns (wake = reset)
    case ACT_SAVE: saveSettingsNow(); break;
    case ACT_DEFAULTS: {
      settingsLoadDefaults(true);
      settingsValidateAll();
      settingsNotifyChanged(SID_DISP_CONTRAST);   // marks the struct dirty -> deferred save
      g_app.applySettings((uint16_t)(settingsTakeApplyFlags() | SF_APPLY_DISPLAY | SF_APPLY_ENCODER |
                          SF_APPLY_LEDPOWER | SF_APPLY_PROFILE | SF_APPLY_ANALYSIS | SF_APPLY_SENSORS));
      g_ui.applyDisplaySettings();
      pagePopAll();
      toastMsg("Defaults restored");
      break;
    }
    case ACT_FACTORY: g_app.factoryReset(); break;
    case ACT_REBOOT:
    case ACT_BOOTLOADER:
      if (settingsDirty() && storage::available()) storage::saveSettings(g_settings);
      if (act == ACT_REBOOT) Power::reboot();
      Power::rebootToBootloader();                // never returns
      break;
    case ACT_PROFILE: profileOpen(); break;
    case ACT_AUTODIAG:
      if (g_state.autoDiag) {
        g_app.stopAutoDiag();
        toastMsg("Automatic Diagnostic stopped", 2000);
        break;
      }
      if (g_state.mode == MODE_IDLE && !g_state.recordMask) { toastMsg("Nothing to record - switch a sensor on", 2500); break; }
      ok = g_app.startAutoDiag(-1);                 // records too (from idle)
      if (!ok) break;
      pagePopAll();                               // watch it on the live screens
      toastMsg(g_settings.diagSetup == DIAG_SETUP_PROFILE ? "Auto Diagnostic: machine details"
                                                          : "Auto Diagnostic started (Auto)", 2000);
      break;
    case ACT_AUTODIAG_STATUS:
      toastMsg(g_state.autoDiag ? "Running: every capture is diagnosed" : "Off: manual analysis, no alarms", 2500);
      break;
    default: break;
  }
  if (!ok) toastError("Not possible now");
  markDirty();
}

} // namespace ui
} // namespace mm
