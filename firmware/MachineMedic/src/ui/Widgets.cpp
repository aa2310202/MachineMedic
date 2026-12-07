// =============================================================================
//  MachineMedic - Widgets.cpp
//  Drawing primitives shared by the screens and pages (see Widgets.h).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Widgets.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "Icons.h"
#include "../app/App.h"
#include "../app/Acquisition.h"
#include "../comms/Comms.h"
#include "../analysis/Diagnosis.h"

namespace mm {
namespace ui {

namespace {
inline u8g2_uint_t U(int16_t v) { return (u8g2_uint_t)(v < 0 ? 0 : v); }

// Clip a span [x, x+w) to [0, limit) - returns false if nothing is left.
bool clipSpan(int16_t& x, int16_t& w, int16_t limit) {
  if (w <= 0) return false;
  if (x < 0) { w += x; x = 0; }
  if (x + w > limit) w = limit - x;
  return w > 0;
}
} // namespace

void setFont(uint8_t f) {
  U8G2& g = gfx();
  switch (f) {
    case FONT_TINY:   g.setFont(u8g2_font_4x6_tr); break;
    case FONT_NORMAL: g.setFont(u8g2_font_6x10_tr); break;
    case FONT_BOLD:   g.setFont(u8g2_font_7x13B_tr); break;
    case FONT_NUM16:  g.setFont(u8g2_font_logisoso16_tn); break;
    case FONT_NUM22:  g.setFont(u8g2_font_logisoso22_tn); break;
    case FONT_SMALL:
    default:          g.setFont(u8g2_font_5x7_tr); break;
  }
}

// ------------------------------------------------------------------- text ---
int16_t textWidth(const char* s) { return s ? (int16_t)gfx().getStrWidth(s) : 0; }

void text(int16_t x, int16_t y, const char* s) {
  if (!s || !*s || y < 0 || x >= W) return;
  // U8g2 (16-bit mode) clips strings that start left of the screen correctly
  // when the coordinate wraps; only fully off-screen strings are skipped here.
  if (x < 0 && x + textWidth(s) <= 0) return;
  gfx().drawStr((u8g2_uint_t)x, (u8g2_uint_t)y, s);
}

void textRight(int16_t xRight, int16_t y, const char* s) { text(xRight - textWidth(s), y, s); }

void textCenter(int16_t cx, int16_t y, const char* s) { text(cx - textWidth(s) / 2, y, s); }

void fitCopy(char* out, size_t n, const char* s, int16_t maxW) {
  if (!out || n == 0) return;
  snprintf(out, n, "%s", s ? s : "");
  if (textWidth(out) <= maxW) return;
  size_t len = strlen(out);
  const int16_t dots = textWidth("..");
  while (len > 0) {
    out[--len] = 0;
    if (textWidth(out) + dots <= maxW) break;
  }
  if (len + 3 <= n) { out[len] = '.'; out[len + 1] = '.'; out[len + 2] = 0; }
}

int16_t textFit(int16_t x, int16_t y, int16_t maxW, const char* s) {
  char buf[48];
  fitCopy(buf, sizeof buf, s, maxW);
  text(x, y, buf);
  return textWidth(buf);
}

uint8_t wrapText(const char* s, int16_t maxW, char (*lines)[WRAP_CAP], uint8_t maxLines) {
  uint8_t n = 0;
  if (!s) return 0;
  while (*s && n < maxLines) {
    while (*s == ' ') ++s;
    if (!*s) break;
    // Grow the line word by word while it fits.
    char* L = lines[n];
    size_t len = 0;
    const char* p = s;
    const char* lastBreak = nullptr;   // position after the last word that fit
    size_t lastLen = 0;
    while (*p && len < WRAP_CAP - 1) {
      L[len] = *p; L[len + 1] = 0;
      if (textWidth(L) > maxW) break;
      ++len; ++p;
      if (*p == ' ' || *p == 0) { lastBreak = p; lastLen = len; }
    }
    if (*p == 0 || (len >= WRAP_CAP - 1 && !lastBreak)) {       // rest fits / hard limit
      L[len] = 0; s = p;
    } else if (lastBreak) {                                      // break after a whole word
      L[lastLen] = 0; s = lastBreak;
    } else {                                                     // single long word: hard break
      if (len == 0) len = 1;
      L[len] = 0; s += len;
    }
    ++n;
  }
  return n;
}

// ------------------------------------------------------------- primitives ---
void hline(int16_t x, int16_t y, int16_t w) {
  if (y < 0 || y >= H || !clipSpan(x, w, W)) return;
  gfx().drawHLine(U(x), U(y), (u8g2_uint_t)w);
}

void vline(int16_t x, int16_t y, int16_t h) {
  if (x < 0 || x >= W || !clipSpan(y, h, H)) return;
  gfx().drawVLine(U(x), U(y), (u8g2_uint_t)h);
}

void box(int16_t x, int16_t y, int16_t w, int16_t h) {
  if (!clipSpan(x, w, W) || !clipSpan(y, h, H)) return;
  gfx().drawBox(U(x), U(y), (u8g2_uint_t)w, (u8g2_uint_t)h);
}

void frame(int16_t x, int16_t y, int16_t w, int16_t h) {
  if (w <= 0 || h <= 0) return;
  hline(x, y, w); hline(x, y + h - 1, w);
  vline(x, y, h); vline(x + w - 1, y, h);
}

void clearBox(int16_t x, int16_t y, int16_t w, int16_t h) {
  U8G2& g = gfx();
  g.setDrawColor(0); box(x, y, w, h); g.setDrawColor(1);
}

void invertBox(int16_t x, int16_t y, int16_t w, int16_t h) {
  U8G2& g = gfx();
  g.setDrawColor(2); box(x, y, w, h); g.setDrawColor(1);
}

void dottedH(int16_t x, int16_t y, int16_t w, uint8_t gap) {
  for (int16_t i = 0; i < w; i += gap) pixel(x + i, y);
}

void dottedV(int16_t x, int16_t y, int16_t h, uint8_t gap) {
  for (int16_t i = 0; i < h; i += gap) pixel(x, y + i);
}

void pixel(int16_t x, int16_t y) {
  if (x < 0 || y < 0 || x >= W || y >= H) return;
  gfx().drawPixel(U(x), U(y));
}

void line(int16_t x0, int16_t y0, int16_t x1, int16_t y1) {
  // Lines used by the UI always stay on screen; clamp defensively anyway.
  auto clampTo = [](int16_t v, int16_t hi) -> int16_t { return v < 0 ? 0 : (v > hi ? hi : v); };
  x0 = clampTo(x0, W - 1);
  x1 = clampTo(x1, W - 1);
  y0 = clampTo(y0, H - 1);
  y1 = clampTo(y1, H - 1);
  gfx().drawLine(U(x0), U(y0), U(x1), U(y1));
}

void icon(int16_t x, int16_t y, uint8_t w, uint8_t h, const uint8_t* bits) {
  if (x < 0 || y < 0 || x + w > W || y + h > H) return;
  gfx().drawXBM(U(x), U(y), w, h, bits);
}

void blitRows(int16_t y, const uint8_t* rows, uint8_t nRows) {
  U8G2& g = gfx();
  const u8g2_cb_t* rot = g.getU8g2()->cb;
  if (rot != U8G2_R0 && rot != U8G2_R2) {               // not used by MachineMedic
    if (y >= 0 && y + nRows <= H) g.drawXBM(0, (u8g2_uint_t)y, W, nRows, rows);
    return;
  }
  const bool flip = rot == U8G2_R2;                     // 180 degrees: mirror x and y
  uint8_t* buf = g.getBufferPtr();
  for (uint8_t r = 0; r < nRows; ++r) {
    int16_t py = y + r;
    if (py < 0 || py >= H) continue;
    if (flip) py = H - 1 - py;
    uint8_t* col = buf + (py >> 3) * W;
    const uint8_t mask = (uint8_t)(1u << (py & 7));
    const uint8_t* src = rows + r * (W / 8);
    for (uint8_t b = 0; b < W / 8; ++b) {
      uint8_t v = src[b];
      for (uint8_t k = 0; v; ++k, v >>= 1)
        if (v & 1u) col[flip ? W - 1 - (b * 8 + k) : b * 8 + k] |= mask;
    }
  }
}

// ------------------------------------------------------------- status bar ---
void drawStatusBar(const char* title) {
  U8G2& g = gfx();
  const uint32_t now = millis();
  const AppState& s = g_state;
  if (st.lowerPanel) {                     // TFT lower panel: a header bar, the icons are above
    box(0, 0, W, 8);
    g.setDrawColor(0);
    setFont(FONT_SMALL);
    if (title) textFit(2, 7, W - 4, title);
    g.setDrawColor(1);
    tint(0, 0, W, 8, RGB_LIGHTGREY);
    return;
  }

  // Left: activity / mode icon.
  if (s.capturing) {
    if (((now / 400) & 1) == 0) g.drawDisc(2, 3, 2); else g.drawCircle(2, 3, 2);
    tint(0, 0, 5, 7, RGB_RED);
    requestAnim(400);
  } else {
    switch (s.mode) {
      case MODE_MONITOR: icon(0, 0, ICON_PLAY_W, ICON_PLAY_H, ICON_PLAY); tint(0, 0, 6, 7, RGB_GREEN); break;
      case MODE_IDLE:    box(0, 1, 5, 5); break;
      case MODE_STREAM:  icon(0, 0, ICON_STREAM_W, ICON_STREAM_H, ICON_STREAM); break;
      default:           icon(0, 0, ICON_HOURGLASS_W, ICON_HOURGLASS_H, ICON_HOURGLASS); break;
    }
  }
  // Profile number as a small inverted tag.
  box(7, 0, 7, 7);
  g.setDrawColor(0);
  setFont(FONT_TINY);
  char prof[2] = { (char)('1' + (g_settings.activeProfile % MM_MAX_PROFILES)), 0 };
  text(9, 6, prof);
  g.setDrawColor(1);
  const int16_t xl = 16;

  // Right: battery gauge (or "USB" when running without a battery).
  int16_t xr = W;
  if (s.batt.present) {
    const int16_t bx = W - 12;
    frame(bx, 0, 11, 7);
    box(bx + 11, 2, 1, 3);
    int fill = ((int)s.batt.percent * 9 + 50) / 100;
    if (s.batt.charging && !s.batt.chargeDone) {       // charging: animated fill
      fill = (int)((now / 500) % 10);
      requestAnim(500);
    }
    const bool low = s.batt.low || s.batt.percent <= 10;
    if (low) requestAnim(500);
    if (!low || ((now / 500) & 1)) box(bx + 1, 1, (int16_t)fill, 5);
    tint(bx + 1, 1, 9, 5, low ? RGB_RED : (s.batt.charging ? RGB_YELLOW : RGB_GREEN));
    char pct[6];
    snprintf(pct, sizeof pct, "%u", (unsigned)s.batt.percent);
    setFont(FONT_TINY);
    textRight(bx - 1, 6, pct);
    xr = bx - 2 - textWidth(pct);
    if (s.batt.charging) {
      xr -= ICON_BOLT_W + 1;
      icon(xr, 1, ICON_BOLT_W, ICON_BOLT_H, ICON_BOLT);
      tint(xr, 0, ICON_BOLT_W, 8, RGB_YELLOW);
    }
  } else {
    setFont(FONT_TINY);
    textRight(W, 6, "USB");
    xr = W - textWidth("USB") - 2;
  }
  xr -= 1;
  // Connection and state icons, right to left.
  if (g_comms.usbConnected()) {
    xr -= ICON_PLUG_W; icon(xr, 0, ICON_PLUG_W, ICON_PLUG_H, ICON_PLUG); xr -= 2;
  }
  if (g_comms.bleReady()) {
    xr -= 7;
    if (g_comms.bleConnected()) {                     // connected = filled
      box(xr, 0, 7, 7);
      g.setDrawColor(0);
      icon(xr + 1, 0, ICON_BLE_W, ICON_BLE_H, ICON_BLE);
      g.setDrawColor(1);
    } else {
      icon(xr + 1, 0, ICON_BLE_W, ICON_BLE_H, ICON_BLE);
    }
    tint(xr, 0, 7, 7, RGB_BLUE);
    xr -= 2;
  }
  if (s.xmicPlugged && g_settings.xmicEn) {
    xr -= ICON_MIC_W; icon(xr, 0, ICON_MIC_W, ICON_MIC_H, ICON_MIC); tint(xr, 0, ICON_MIC_W, 8, RGB_CYAN); xr -= 2;
  }
  if (s.alarmLevel >= SEV_WARNING) {
    xr -= ICON_BELL_W;
    const bool alarm = s.alarmLevel >= SEV_ALARM;
    if (!alarm || ((now / 300) & 1)) icon(xr, 0, ICON_BELL_W, ICON_BELL_H, ICON_BELL);
    tint(xr, 0, ICON_BELL_W, 8, alarm ? RGB_RED : RGB_ORANGE);
    if (alarm) requestAnim(300);
    xr -= 2;
  }
  if (s.hold) {
    xr -= ICON_PAUSE_W; icon(xr, 0, ICON_PAUSE_W, ICON_PAUSE_H, ICON_PAUSE); tint(xr, 0, ICON_PAUSE_W, 8, RGB_AMBER); xr -= 2;
  }

  // Title in whatever space is left (4x6 font when 5x7 does not fit).
  setFont(FONT_SMALL);
  if (title && textWidth(title) > xr - xl) setFont(FONT_TINY);
  if (title) textFit(xl, 6, xr - xl, title);
  dottedH(0, 8, W, 2);
}

// ------------------------------------------------------- page decorations ---
void drawTitleBar(const char* title, const char* right) {
  U8G2& g = gfx();
  box(0, 0, W, TITLE_H);
  g.setDrawColor(0);
  setFont(FONT_SMALL);
  int16_t rw = 0;
  if (right && *right) { rw = textWidth(right); textRight(W - 2, 7, right); rw += 4; }
  textFit(2, 7, W - 4 - rw, title);
  g.setDrawColor(1);
  tint(0, 0, W, TITLE_H, RGB_SKY);
}

void drawFooter(const char* help) {
  if (!help || !*help) return;
  U8G2& g = gfx();
  dottedH(0, FOOTER_Y, W, 2);
  setFont(FONT_SMALL);
  const int16_t w = textWidth(help);
  const int16_t y = 63;
  if (w <= W - 2) { text(1, y, help); return; }
  // Too long for one line: pause, then scroll left in 2-px steps and loop.
  // Only tile row 7 changes, so each step costs one partial row update.
  const uint32_t pauseMs = 1500, stepMs = 120;
  const uint32_t t = millis() - st.selChangeMs;
  int16_t off = 0;
  if (t >= pauseMs) {
    const int16_t period = w + 24;
    off = (int16_t)((((t - pauseMs) / stepMs) * 2) % (uint32_t)period);
    requestAnim(stepMs);
  } else {
    requestAnim(pauseMs - t);
  }
  g.setClipWindow(0, FOOTER_Y + 1, W, H);
  text(1 - off, y, help);
  text(1 - off + w + 24, y, help);
  g.setMaxClipWindow();
}

void drawScrollbar(int16_t x, int16_t y, int16_t h, uint16_t total, uint16_t first, uint16_t visible) {
  if (total <= visible || h < 4) return;
  dottedV(x + 1, y, h, 2);
  int16_t th = (int16_t)((int32_t)h * visible / total);
  if (th < 3) th = 3;
  const uint16_t range = total - visible;
  if (first > range) first = range;
  const int16_t ty = y + (int16_t)((int32_t)(h - th) * first / range);
  box(x, ty, 2, th);
}

void drawProgress(int16_t x, int16_t y, int16_t w, int16_t h, float frac) {
  frame(x, y, w, h);
  if (isnan(frac)) frac = 0.0f;
  if (frac < 0.0f) frac = 0.0f;
  if (frac > 1.0f) frac = 1.0f;
  const int16_t fw = (int16_t)((w - 4) * frac + 0.5f);
  if (fw > 0) box(x + 2, y + 2, fw, h - 4);
}

void drawHBar(int16_t x, int16_t y, int16_t w, int16_t h, float frac) {
  if (isnan(frac) || frac < 0.0f) frac = 0.0f;
  if (frac > 1.0f) frac = 1.0f;
  const int16_t fw = (int16_t)(w * frac + 0.5f);
  if (fw > 0) box(x, y, fw, h);
  if (fw < w) dottedH(x + fw, y + h - 1, w - fw, 2);
}

int16_t drawBadge(int16_t x, int16_t yBase, const char* s) {
  U8G2& g = gfx();
  setFont(FONT_SMALL);
  const int16_t w = textWidth(s) + 3;
  box(x, yBase - 7, w, 9);
  g.setDrawColor(0);
  text(x + 2, yBase, s);
  g.setDrawColor(1);
  return w;
}

const char* severityShort(uint8_t sev) {
  switch (sev) {
    case SEV_WATCH: return "WATCH";
    case SEV_WARNING: return "WARN";
    case SEV_ALARM: return "ALARM";
    default: return "INFO";
  }
}

int16_t drawSeverity(int16_t x, int16_t yBase, uint8_t sev) {
  int16_t w;
  if (sev >= SEV_WARNING) {
    w = drawBadge(x, yBase, severityShort(sev));
  } else {
    setFont(FONT_SMALL);
    const char* s = severityShort(sev);
    w = textWidth(s) + 3;
    frame(x, yBase - 7, w, 9);
    text(x + 2, yBase, s);
  }
  tint(x, yBase - 7, w, 9, severityColor(sev));
  return w;
}

uint16_t severityColor(uint8_t sev) {
  switch (sev) {
    case SEV_WATCH: return RGB_YELLOW;
    case SEV_WARNING: return RGB_ORANGE;
    case SEV_ALARM: return RGB_RED;
    default: return RGB_GREY;
  }
}

uint16_t zoneColor(uint8_t zone) {
  switch (zone) {
    case 0: return RGB_GREEN;      // A
    case 1: return RGB_LIME;       // B
    case 2: return RGB_ORANGE;     // C
    case 3: return RGB_RED;        // D
    default: return RGB_GREY;
  }
}

uint16_t healthColor(float h) {
  if (!(h == h)) return RGB_GREY;
  if (h >= 80.0f) return RGB_GREEN;
  if (h >= 60.0f) return RGB_YELLOW;
  if (h >= 40.0f) return RGB_ORANGE;
  return RGB_RED;
}

const char* sensorShortName(uint8_t sensor) {
  switch (sensor) {
    case SENSOR_ADXL: return "ADXL";
    case SENSOR_IMU: return "IMU";
    case SENSOR_PDM: return "PDM";
    case SENSOR_XMIC: return "MIC";
    case SENSOR_ENV: return "ENV";
    case SENSOR_BATT: return "BATT";
    default: return "?";
  }
}

// ---------------------------------------------------------- record state ---
const uint8_t kRecordSensors[4] = { SENSOR_ADXL, SENSOR_IMU, SENSOR_XMIC, SENSOR_PDM };

bool recordingNow() {
  const uint8_t m = g_state.mode;
  return m == MODE_MONITOR || m == MODE_SINGLE || m == MODE_BASELINE || m == MODE_STREAM;
}

uint16_t sensorEnableSetting(uint8_t sensor) {
  switch (sensor) {
    case SENSOR_ADXL: return SID_ADXL_EN;
    case SENSOR_IMU: return SID_IMU_EN;
    case SENSOR_XMIC: return SID_XMIC_EN;
    case SENSOR_PDM: return SID_PDM_EN;
    default: return NO_SETTING;
  }
}

uint8_t sensorRecState(uint8_t sensor) {
  const uint16_t id = sensorEnableSetting(sensor);
  if (id == NO_SETTING || settingGet(id) == 0.0f) return RS_OFF;
  const uint8_t bit = sensorBit(sensor);
  if (!(g_state.sensorsPresent & bit)) return RS_MISSING;
  const uint8_t m = g_state.mode;
  if (m == MODE_STREAM)                       // a raw stream sends the sensors it was started for
    return (g_acq.streamMask() & bit) ? RS_REC : RS_READY;
  // Only the external mic can be enabled and present yet left out of a
  // capture (App::analysisRequest); the others follow the setting at once.
  if (sensor == SENSOR_XMIC && !(g_state.recordMask & bit))
    return (g_settings.xmicDetect && !g_state.xmicPlugged) ? RS_NOPLUG : RS_WAIT;
  return (m == MODE_MONITOR || m == MODE_SINGLE || m == MODE_BASELINE) ? RS_REC : RS_READY;
}

const char* recStateText(uint8_t state) {
  switch (state) {
    case RS_MISSING: return "Missing";
    case RS_NOPLUG: return "No mic";
    case RS_WAIT: return "Wait";
    case RS_READY: return "On";
    case RS_REC: return "REC";
    default: return "Off";
  }
}

const char* sensorChipName(uint8_t sensor) {
  switch (sensor) {
    case SENSOR_ADXL: return "ACC";
    case SENSOR_IMU: return "IMU";
    case SENSOR_XMIC: return "MIC";
    case SENSOR_PDM: return "PDM";
    default: return "?";
  }
}

int16_t drawSensorStrip(int16_t x, int16_t yBase) {
  U8G2& g = gfx();
  setFont(FONT_TINY);
  for (uint8_t i = 0; i < 4; ++i) {
    const uint8_t s = kRecordSensors[i];
    const char* name = sensorChipName(s);
    const int16_t w = textWidth(name) + 1;      // 1 px margin each side (the font has one on the right)
    const uint8_t rs = sensorRecState(s);
    if (rs == RS_REC) {
      box(x, yBase - 6, w, 7);
      g.setDrawColor(0);
      text(x + 1, yBase, name);
      g.setDrawColor(1);
      tint(x, yBase - 6, w, 7, RGB_RED);
    } else if (rs == RS_READY || rs == RS_WAIT) {
      frame(x, yBase - 6, w, 7);
      text(x + 1, yBase, name);
      if (rs == RS_WAIT) tint(x, yBase - 6, w, 7, RGB_AMBER);
    } else {
      text(x + 1, yBase, name);
      hline(x, yBase - 3, w);                   // struck through: not recorded
      tint(x, yBase - 6, w, 7, RGB_GREY);
    }
    x = (int16_t)(x + w + 2);
  }
  return (int16_t)(x - 2);
}

void drawDegree(int16_t x, int16_t yTop) {
  // 3x3 ring: reads as a degree sign next to the 5x7 / 6x10 fonts
  pixel(x + 1, yTop); pixel(x, yTop + 1); pixel(x + 2, yTop + 1); pixel(x + 1, yTop + 2);
}

void drawRadio(int16_t cx, int16_t cy, bool on) {
  U8G2& g = gfx();
  g.drawCircle(U(cx), U(cy), 3);
  if (on) g.drawDisc(U(cx), U(cy), 1);
}

void drawCenterMessage(const char* line1, const char* line2) {
  setFont(FONT_NORMAL);
  if (line1) textCenter(W / 2, line2 ? 32 : 38, line1);
  if (line2) {
    setFont(FONT_SMALL);
    char lines[3][WRAP_CAP];
    const uint8_t n = wrapText(line2, W - 6, lines, 3);
    for (uint8_t i = 0; i < n; ++i) textCenter(W / 2, 44 + 8 * i, lines[i]);
  }
}

void drawToastBox(const char* s) {
  U8G2& g = gfx();
  setFont(FONT_NORMAL);
  char lines[2][WRAP_CAP];
  uint8_t n = 1;
  int16_t lh = 10;
  int16_t tw = textWidth(s);
  if (tw > W - 12) {                       // fall back to the small font, up to 2 lines
    setFont(FONT_SMALL);
    lh = 8;
    n = wrapText(s, W - 12, lines, 2);
    tw = 0;
    for (uint8_t i = 0; i < n; ++i) { int16_t w = textWidth(lines[i]); if (w > tw) tw = w; }
  } else {
    snprintf(lines[0], WRAP_CAP, "%s", s);
  }
  const int16_t w = tw + 12;
  const int16_t h = n * lh + 5;
  const int16_t x = (W - w) / 2;
  const int16_t y = H - h - 4;
  clearBox(x - 1, y - 1, w + 2, h + 2);
  g.drawRFrame(U(x), U(y), (u8g2_uint_t)w, (u8g2_uint_t)h, 3);
  for (uint8_t i = 0; i < n; ++i) textCenter(W / 2, y + lh + i * lh - (lh == 10 ? 1 : 0), lines[i]);
}

void drawAlarmBanner(uint8_t level) {
  U8G2& g = gfx();
  const int16_t x = 3, y = 11, w = W - 6, h = 42;
  clearBox(x - 1, y - 1, w + 2, h + 2);
  g.drawRBox(U(x), U(y), (u8g2_uint_t)w, (u8g2_uint_t)h, 3);
  g.setDrawColor(0);
  icon(x + 6, y + 5, ICON_BELL_W, ICON_BELL_H, ICON_BELL);
  setFont(FONT_BOLD);
  text(x + 18, y + 13, level >= SEV_ALARM ? "ALARM" : "WARNING");
  setFont(FONT_SMALL);
  const DiagnosisResult& d = g_state.diag;
  char line[40];
  if (d.valid && d.count > 0) {
    snprintf(line, sizeof line, "%s %u%%", faultShort(d.findings[0].fault),
             (unsigned)d.findings[0].confidence);
  } else {
    snprintf(line, sizeof line, "Threshold exceeded");
  }
  textFit(x + 6, y + 26, w - 10, line);
  setFont(FONT_TINY);
  text(x + 6, y + 36, "click: acknowledge");
  g.setDrawColor(1);
  tint(x - 1, y - 1, w + 2, h + 2, level >= SEV_ALARM ? RGB_RED : RGB_ORANGE);
}

void drawGear(int16_t cx, int16_t cy, int16_t r) {
  U8G2& g = gfx();
  const float R = (float)r;
  g.drawDisc(U(cx), U(cy), (u8g2_uint_t)(R * 0.72f + 0.5f));
  for (int i = 0; i < 8; ++i) {               // 8 trapezoid teeth
    const float a = (float)i * 0.785398f + 0.392699f;
    const float aw0 = 0.24f, aw1 = 0.15f;      // half-angle at root / tip
    const float r0 = R * 0.62f, r1 = R;
    int16_t x0 = cx + (int16_t)lroundf(r0 * sinf(a - aw0)), y0 = cy - (int16_t)lroundf(r0 * cosf(a - aw0));
    int16_t x1 = cx + (int16_t)lroundf(r1 * sinf(a - aw1)), y1 = cy - (int16_t)lroundf(r1 * cosf(a - aw1));
    int16_t x2 = cx + (int16_t)lroundf(r1 * sinf(a + aw1)), y2 = cy - (int16_t)lroundf(r1 * cosf(a + aw1));
    int16_t x3 = cx + (int16_t)lroundf(r0 * sinf(a + aw0)), y3 = cy - (int16_t)lroundf(r0 * cosf(a + aw0));
    g.drawTriangle(x0, y0, x1, y1, x2, y2);
    g.drawTriangle(x0, y0, x2, y2, x3, y3);
  }
  g.setDrawColor(0);
  g.drawDisc(U(cx), U(cy), (u8g2_uint_t)(R * 0.34f + 0.5f));
  g.setDrawColor(1);
}

void drawSpinner(int16_t cx, int16_t cy) {
  const uint32_t phase = (millis() / 110) % 8;
  static const int8_t kx[8] = { 0, 3, 4, 3, 0, -3, -4, -3 };
  static const int8_t ky[8] = { -4, -3, 0, 3, 4, 3, 0, -3 };
  for (uint8_t i = 0; i < 8; ++i) {
    const int16_t px = cx + kx[i], py = cy + ky[i];
    if (i == phase) box(px - 1, py - 1, 3, 3);
    else pixel(px, py);
  }
  requestAnim(110);
}

} // namespace ui
} // namespace mm
