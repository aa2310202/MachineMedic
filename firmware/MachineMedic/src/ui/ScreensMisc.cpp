// =============================================================================
//  MachineMedic - ScreensMisc.cpp
//  Live screens: Diagnosis, Acoustic, Mic spectrum, Waterfall, Trend,
//  Environment, Level and System.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "ScreensInternal.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "../app/App.h"
#include "../comms/Comms.h"
#include "../config/Version.h"
#include "../analysis/Iso.h"
#include "../analysis/Diagnosis.h"

namespace mm {
namespace ui {

namespace {

float s_levelRefPitch = 0.0f, s_levelRefRoll = 0.0f;
bool s_levelTared = false;

void fmtAudioFreq(char* out, size_t n, float hz) {
  if (isnan(hz)) { snprintf(out, n, "--"); return; }
  if (hz < 1000.0f) snprintf(out, n, "%dHz", (int)lroundf(hz));
  else if (hz < 10000.0f) snprintf(out, n, "%.2fkHz", (double)(hz / 1000.0f));
  else snprintf(out, n, "%.1fkHz", (double)(hz / 1000.0f));
}

const char* micName(const AcousticResult* a) {
  return (a && a->source == SENSOR_PDM) ? "PDM" : "ext";
}

// Trend ring: element i (0 = oldest) of the session history.
float histAt(const float* h, uint8_t i) {
  const uint8_t n = g_state.histCount;
  const uint16_t idx = (uint16_t)((g_state.histHead + MM_HISTORY_N - n + i) % MM_HISTORY_N);
  return h[idx];
}

} // namespace

// ============================================================ Diagnosis ===
void drawDiagScreen() {
  drawStatusBar("Diagnosis");
  const DiagnosisResult& d = g_state.diag;
  if (!g_state.autoDiag) {                         // reached through Live views or Display > Home
    drawCenterMessage("Auto Diagnostic off", "Menu > Automatic Diagnostic > Start");
    return;
  }
  if (!d.valid) { noDataMessage("Waiting for the first capture. Click: details"); return; }
  char t[32];
  setFont(FONT_SMALL);
  snprintf(t, sizeof t, "Health %u", (unsigned)d.health);
  text(1, 17, t);
  if (!isnan(d.anomaly)) {
    char a[12];
    snprintf(t, sizeof t, "anom %s", fmtFixed(a, sizeof a, d.anomaly, 1));
    textCenter(70, 17, t);
  }
  drawSeverity(W - 1 - (textWidth(severityShort(d.level)) + 3), 17, d.level);
  if (d.count == 0) {
    setFont(FONT_NORMAL);
    textCenter(W / 2, 37, "No faults found");
    if (d.notAssessable) {
      uint8_t n = 0;
      for (uint32_t m = d.notAssessable; m; m >>= 1) n += (uint8_t)(m & 1u);
      snprintf(t, sizeof t, "%u faults not assessed", (unsigned)n);
      setFont(FONT_SMALL);
      textCenter(W / 2, 50, t);
    }
    return;
  }
  for (uint8_t i = 0; i < d.count && i < 4; ++i) {
    const FaultFinding& f = d.findings[i];
    const int16_t y = 20 + i * 11;
    setFont(FONT_SMALL);
    const char* sv = severityShort(f.severity);
    const int16_t sw = textWidth(sv);
    if (f.severity >= SEV_WARNING) {
      box(W - sw - 3, y, sw + 3, 8);
      gfx().setDrawColor(0);
      text(W - sw - 1, y + 7, sv);
      gfx().setDrawColor(1);
    } else {
      text(W - sw - 1, y + 7, sv);
    }
    tint(W - sw - 3, y, sw + 3, 8, severityColor(f.severity));
    snprintf(t, sizeof t, "%u%%", (unsigned)f.confidence);
    textRight(W - sw - 6, y + 7, t);
    textFit(1, y + 7, W - sw - 30, faultShort(f.fault));
    const int16_t bw = W - sw - 30;
    hline(1, y + 9, (int16_t)(bw * f.confidence / 100));
    dottedH(1 + (int16_t)(bw * f.confidence / 100), y + 9, bw - (int16_t)(bw * f.confidence / 100), 2);
  }
}

// ============================================================= Acoustic ===
void drawAcoustic() {
  const AcousticResult* a = micResult(st.opt[SCR_ACOUSTIC]);
  drawStatusBar("Acoustic");
  if (!a) {
    noDataMessage(g_settings.xmicEn && !g_state.xmicPlugged ? "Connect the mic module or enable the onboard mic"
                                                             : "Measure first. Click: ext / onboard mic");
    return;
  }
  char t[32], b[12];
  setFont(FONT_TINY);
  text(1, 16, "SOUND LEVEL dB(A)");
  setFont(FONT_NUM22);
  fmtFixed(t, sizeof t, a->levelDbA, 1);
  text(1, 41, t);
  setFont(FONT_SMALL);
  snprintf(t, sizeof t, "SPL %s dB", fmtFixed(b, sizeof b, a->levelDbSpl, 1));
  text(1, 50, t);
  snprintf(t, sizeof t, "kurt %s", fmtFixed(b, sizeof b, a->kurtosis, 1));
  text(1, 58, t);

  // Octave bands 63 Hz .. 16 kHz (right half)
  const int16_t x0 = 66, yTop = 12, yBot = 49, bw = 6;
  float mx = -1000.0f;
  for (uint8_t i = 0; i < OCTAVE_COUNT; ++i) if (!isnan(a->octaveDb[i]) && a->octaveDb[i] > mx) mx = a->octaveDb[i];
  const float top = ceilf(mx / 10.0f) * 10.0f, range = 40.0f;
  for (uint8_t i = 0; i < OCTAVE_COUNT; ++i) {
    const int16_t x = x0 + i * (bw + 1);
    const float v = a->octaveDb[i];
    if (isnan(v)) { pixel(x + 2, yBot); continue; }
    float frac = (v - (top - range)) / range;
    if (frac < 0.0f) frac = 0.0f;
    if (frac > 1.0f) frac = 1.0f;
    const int16_t h = (int16_t)lroundf(frac * (yBot - yTop));
    if (h > 0) box(x, yBot - h, bw, h);
    else hline(x, yBot - 1, bw);
  }
  hline(x0 - 1, yBot, OCTAVE_COUNT * (bw + 1) + 1);
  setFont(FONT_TINY);
  text(x0, 56, "63");
  textCenter(x0 + 4 * (bw + 1) + 3, 56, "1k");
  textRight(W, 56, "16k");
  setFont(FONT_SMALL);
  if (a->clipped) snprintf(t, sizeof t, "CLIPPED");
  else if (a->source == SENSOR_XMIC) snprintf(t, sizeof t, "%s", a->plugged ? "ext mic" : "no mic");
  else snprintf(t, sizeof t, "onboard");
  textCenter(x0 + 31, 63, t);
}

// ========================================================= Mic spectrum ===
void drawMicSpectrum() {
  const AcousticResult* a = micResult(st.opt[SCR_MICSPEC]);
  char title[24];
  snprintf(title, sizeof title, "Mic %s", a ? micName(a) : "spectrum");
  drawStatusBar(title);
  const SpectrumView v = g_spectra.view(micSlot(a, false));
  SpecCols cols;
  if (!a || !buildCols(v, SPEC_AUDIO, 50.0f, 16000.0f, COLS, true, cols)) {
    g_peakCol = -1;
    noDataMessage("Measure first. Click: cursor, again: mic");
    return;
  }
  g_peakCol = cols.peakCol;
  const int16_t y0 = 10, h = 45;
  // decade grid
  setFont(FONT_TINY);
  static const float dec[3] = { 100.0f, 1000.0f, 10000.0f };
  static const char* const lab[3] = { "100", "1k", "10k" };
  for (uint8_t i = 0; i < 3; ++i) {
    const int16_t c = freqToCol(cols, dec[i]);
    if (c < 0) continue;
    dottedV(c, y0 + 7, h - 7, 3);
    const int16_t lw = textWidth(lab[i]);
    text(c + 2 + lw <= W ? c + 2 : c - 1 - lw, y0 + 6, lab[i]);
  }
  drawCols(cols, 0, y0, h, autoTop(cols), 6000);
  // tonal peaks found by the analysis: marker above the bar
  for (uint8_t i = 0; i < a->peakCount && i < MM_MAX_PEAKS; ++i) {
    const int16_t c = freqToCol(cols, a->peaks[i].freqHz);
    if (c < 0 || cols.db[c] == CDB_NONE) continue;
    int32_t yy = y0 + ((int32_t)autoTop(cols) - cols.db[c]) * h / 6000;
    if (yy < y0 + 11) yy = y0 + 11;           // stay below the decade labels
    gfx().drawTriangle((u8g2_uint_t)(c - 2), (u8g2_uint_t)(yy - 4), (u8g2_uint_t)(c + 2), (u8g2_uint_t)(yy - 4),
                       (u8g2_uint_t)c, (u8g2_uint_t)(yy - 2));
  }
  char t[40], f[16], val[16];
  if (st.cursorOn && !st.lowerPanel) {
    const uint8_t c = drawCursor(cols, y0, h);
    fmtAudioFreq(f, sizeof f, binFreq(cols, c));
    fmtSpecValue(val, sizeof val, colValue(v, cols, c), SPEC_AUDIO, true);
    snprintf(t, sizeof t, "%s  %s", f, val);
    drawReadout(t, true);
  } else {
    fmtAudioFreq(f, sizeof f, binFreq(cols, cols.peakCol));
    fmtSpecValue(val, sizeof val, colValue(v, cols, cols.peakCol), SPEC_AUDIO, true);
    snprintf(t, sizeof t, "pk %s  %s", f, val);
    drawReadout(t, false);
  }
}

// ============================================================ Waterfall ===
void drawWaterfall() {
  const uint8_t src = st.opt[SCR_WATERFALL] ? (uint8_t)WF_MIC : (uint8_t)WF_ACC;
  drawStatusBar(src == WF_MIC ? "Waterfall mic" : "Waterfall acc");
  const Waterfall& wf = g_wf[src];
  SpectrumView v;
  SpecCols cols;
  float fLo, fHi;
  bool logAxis;
  const bool have = waterfallSpectrum(src, v, fLo, fHi, logAxis) &&
                    buildCols(v, src == WF_ACC ? (uint8_t)SPEC_ACC : (uint8_t)SPEC_AUDIO, fLo, fHi, COLS, logAxis, cols);
  if (!have && !wf.count) { noDataMessage("Builds up while recording. Click: accel / mic"); return; }
  const int16_t yS = 10, hS = 12, yW = 23;
  if (have) drawCols(cols, 0, yS, hS, autoTop(cols), 4000);
  // History: rows[head] is the newest; draw newest at the top in <= 2 blits.
  const uint8_t first = (uint8_t)(WF_ROWS - wf.head < wf.count ? WF_ROWS - wf.head : wf.count);
  if (first) blitRows(yW, &wf.rows[wf.head][0], first);
  if (wf.count > first) blitRows((int16_t)(yW + first), &wf.rows[0][0], (uint8_t)(wf.count - first));
  char t[40], a[12], b[12];
  if (src == WF_MIC) {
    fmtAudioFreq(a, sizeof a, have ? cols.fLo : 50.0f);
    fmtAudioFreq(b, sizeof b, have ? cols.fHi : 16000.0f);
    snprintf(t, sizeof t, "%s-%s log  %u", a, b, (unsigned)wf.count);
  } else {
    fmtFreq(b, sizeof b, have ? cols.fHi : NAN, NAN, true);
    snprintf(t, sizeof t, "0-%s  %u captures", b, (unsigned)wf.count);
  }
  drawReadout(t, false);
}

// ================================================================ Trend ===
void drawTrend() {
  const bool db = st.opt[SCR_TREND] != 0;
  drawStatusBar(db ? "Trend dB(A)" : "Trend velocity");
  const float* h = db ? g_state.histDb : g_state.histVel;
  const uint8_t n = g_state.histCount;
  float lo = 1e9f, hi = -1e9f, last = NAN;
  uint8_t valid = 0;
  for (uint8_t i = 0; i < n; ++i) {
    const float x = histAt(h, i);
    if (isnan(x)) continue;
    if (x < lo) lo = x;
    if (x > hi) hi = x;
    last = x;
    ++valid;
  }
  if (valid < 2) { noDataMessage("Session history fills while recording. Click: vel / dB(A)"); return; }
  if (db) { lo = floorf(lo - 2.0f); hi = ceilf(hi + 2.0f); }
  else { lo = 0.0f; hi = hi * 1.15f; if (hi < 0.5f) hi = 0.5f; }
  const int16_t x0 = 0, y0 = 11, pw = 120, ph = 43;
  frame(x0, y0 - 1, pw + 2, ph + 2);
  if (!db) {                                             // ISO zone lines
    float ab, bc, cd;
    isoLimits(activeProfile().isoClass, ab, bc, cd);
    const float lim[3] = { ab, bc, cd };
    static const char zl[3] = { 'B', 'C', 'D' };
    setFont(FONT_TINY);
    for (uint8_t i = 0; i < 3; ++i) {
      if (lim[i] >= hi) continue;
      const int16_t y = y0 + ph - 1 - (int16_t)lroundf((lim[i] - lo) / (hi - lo) * (ph - 1));
      dottedH(x0 + 1, y, pw, 3);
      char l[2] = { zl[i], 0 };
      text(W - 4, y + 3, l);
    }
  }
  // Points spread over the plot width (one pixel per point when full).
  int16_t px = -1, py = 0;
  for (uint8_t i = 0; i < n; ++i) {
    const float x = histAt(h, i);
    if (isnan(x)) { px = -1; continue; }
    const int16_t xx = x0 + 1 + (int16_t)((int32_t)i * (pw - 1) / (MM_HISTORY_N - 1));
    int16_t yy = y0 + ph - 1 - (int16_t)lroundf((x - lo) / (hi - lo) * (ph - 1));
    if (yy < y0) yy = y0;
    if (px >= 0) line(px, py, xx, yy); else pixel(xx, yy);
    px = xx; py = yy;
  }
  char t[40], a[16], b[16];
  if (db) snprintf(t, sizeof t, "now %s  max %s dBA", fmtFixed(a, sizeof a, last, 1), fmtFixed(b, sizeof b, hi - 2.0f, 1));
  else {
    fmtVel(a, sizeof a, last, false);
    fmtVel(b, sizeof b, hi / 1.15f, true);
    snprintf(t, sizeof t, "now %s  max %s", a, b);
  }
  drawReadout(t, false);
}

// ========================================================== Environment ===
void drawEnvironment() {
  drawStatusBar("Environment");
  const EnvReading& e = g_state.env;
  const BatteryStatus& bt = g_state.batt;
  char t[20];
  struct Tile { const char* label; char value[12]; const char* unit; };
  Tile tiles[4];
  tiles[0].label = "TEMPERATURE";
  fmtTemp(tiles[0].value, sizeof tiles[0].value, e.valid ? e.tempC : NAN, false);
  tiles[0].unit = g_settings.unitTemp ? "F" : "C";
  tiles[1].label = "HUMIDITY";
  fmtFixed(tiles[1].value, sizeof tiles[1].value, e.valid ? e.humidity : NAN, 0);
  tiles[1].unit = "%RH";
  tiles[2].label = "PRESSURE";
  fmtFixed(tiles[2].value, sizeof tiles[2].value, e.valid ? e.pressureHpa : NAN, 0);
  tiles[2].unit = "hPa";
  tiles[3].label = bt.present ? "BATTERY" : "POWER";
  if (bt.present) fmtFixed(tiles[3].value, sizeof tiles[3].value, bt.volts, 2);
  else snprintf(tiles[3].value, sizeof tiles[3].value, "USB");
  tiles[3].unit = bt.present ? "V" : "";
  dottedV(63, 11, 53, 2);
  dottedH(0, 36, W, 2);
  for (uint8_t i = 0; i < 4; ++i) {
    const int16_t x = (i & 1) ? 67 : 2, y = (i & 2) ? 38 : 10;
    setFont(FONT_TINY);
    text(x, y + 6, tiles[i].label);
    setFont(FONT_BOLD);
    text(x, y + 21, tiles[i].value);
    const int16_t w = textWidth(tiles[i].value);
    setFont(FONT_SMALL);
    if (i == 0 && e.valid) { drawDegree(x + w + 2, y + 13); text(x + w + 6, y + 21, tiles[i].unit); }
    else text(x + w + 2, y + 21, tiles[i].unit);
  }
  if (bt.present) {
    snprintf(t, sizeof t, "%u%%", (unsigned)bt.percent);
    setFont(FONT_SMALL);
    textRight(W - 1, 44, t);
  }
}

// ================================================================ Level ===
void levelClick() {
  if (s_levelTared) { s_levelTared = false; toastMsg("Level: absolute"); return; }
  if (!g_state.liveAccValid) { toastMsg("No live accelerometer data"); return; }
  s_levelRefPitch = g_state.tiltPitch;
  s_levelRefRoll = g_state.tiltRoll;
  s_levelTared = true;
  toastMsg("Level: zeroed here");
}

void drawLevel() {
  drawStatusBar(s_levelTared ? "Level (zeroed)" : "Level");
  requestAnim(150);
  U8G2& g = gfx();
  const int16_t cx = 31, cy = 37, r = 25;
  g.drawCircle((u8g2_uint_t)cx, (u8g2_uint_t)cy, (u8g2_uint_t)r);
  g.drawCircle((u8g2_uint_t)cx, (u8g2_uint_t)cy, 5);
  dottedH(cx - r + 2, cy, 2 * r - 3, 3);
  dottedV(cx, cy - r + 2, 2 * r - 3, 3);
  if (!g_state.liveAccValid) {
    setFont(FONT_SMALL);
    text(62, 30, "No live data");
    text(62, 40, "(ADXL345)");
    return;
  }
  float pitch = g_state.tiltPitch, roll = g_state.tiltRoll;
  if (s_levelTared) { pitch -= s_levelRefPitch; roll -= s_levelRefRoll; }
  // +/-10 degrees across the circle; beyond that the bubble sticks to the rim
  const float fs = 10.0f, maxR = (float)(r - 5);
  float bx = roll / fs * maxR, by = -pitch / fs * maxR;
  const float d = sqrtf(bx * bx + by * by);
  if (d > maxR) { bx *= maxR / d; by *= maxR / d; }
  const int16_t px = cx + (int16_t)lroundf(bx), py = cy + (int16_t)lroundf(by);
  g.drawDisc((u8g2_uint_t)px, (u8g2_uint_t)py, 4);
  char t[16];
  setFont(FONT_SMALL);
  text(64, 18, "Pitch");
  text(64, 42, "Roll");
  setFont(FONT_BOLD);
  snprintf(t, sizeof t, "%+.1f", (double)pitch);
  text(64, 32, t);
  drawDegree(64 + textWidth(t) + 1, 22);
  snprintf(t, sizeof t, "%+.1f", (double)roll);
  text(64, 56, t);
  drawDegree(64 + textWidth(t) + 1, 46);
  if (fabsf(pitch) < 0.5f && fabsf(roll) < 0.5f) {
    drawBadge(W - 30, 63, "LEVEL");
  } else {
    setFont(FONT_TINY);
    textRight(W - 1, 63, "click: zero");
  }
}

// =============================================================== System ===
void drawSystem() {
  drawStatusBar("System");
  char t[32], v[16];
  const BatteryStatus& bt = g_state.batt;
  setFont(FONT_SMALL);
  const int16_t yb = 17, p = 9;
  text(1, yb, "Battery");
  if (bt.present) snprintf(t, sizeof t, "%s V %u%%%s", fmtFixed(v, sizeof v, bt.volts, 2), (unsigned)bt.percent,
                           bt.charging ? " chg" : "");
  else snprintf(t, sizeof t, "USB powered");
  textRight(W - 1, yb, t);
  text(1, yb + p, "BLE");
  if (!g_state.bleOk) snprintf(t, sizeof t, "%s", g_settings.bleEn ? "failed" : "off");
  else snprintf(t, sizeof t, "%s %s", g_comms.bleConnected() ? "conn." : "adv.", g_app.bleName());
  char f[30];
  fitCopy(f, sizeof f, t, W - 30);
  textRight(W - 1, yb + p, f);
  text(1, yb + 2 * p, "USB");
  textRight(W - 1, yb + 2 * p, g_comms.usbConnected() ? "connected" : "no host");
  text(1, yb + 3 * p, "Uptime");
  textRight(W - 1, yb + 3 * p, fmtDuration(t, sizeof t, millis() / 1000UL));
  text(1, yb + 4 * p, "Captures");
  snprintf(t, sizeof t, "%lu", (unsigned long)g_state.captureCount);
  textRight(W - 1, yb + 4 * p, t);
  text(1, yb + 5 * p, "Firmware");
  textRight(W - 1, yb + 5 * p, MM_FW_VERSION);
}

} // namespace ui
} // namespace mm
