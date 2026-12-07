// =============================================================================
//  MachineMedic - Editors.cpp
//  Value editors opened from the menus:
//    PG_ENUM     option list with radio marks (rotate, click = select)
//    PG_NUMBER   numeric editor with acceleration, range bar, unit conversion
//    PG_TEXT     character-wheel text editor (machine name, BLE name)
//    PG_CONFIRM  "Are you sure?" box for destructive actions
//    PG_PROFILE  machine profile picker
//  Everywhere: long press = cancel without changing anything.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "UiInternal.h"
#include "Widgets.h"
#include "Format.h"
#include "../app/App.h"
#include "../app/Hardware.h"
#include "Ui.h"

namespace mm {
namespace ui {

namespace {

// Character wheel of the text editor: four commands, then the characters.
enum WheelCmd : int8_t { WH_OK = 0, WH_DEL, WH_LEFT, WH_RIGHT, WH_CMDS };
const char kWheelChars[] =
    " ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.#/+()&";
const int8_t WHEEL_N = (int8_t)(WH_CMDS + sizeof(kWheelChars) - 1);
const char* const kWheelCmdText[WH_CMDS] = { "OK", "DEL", "<", ">" };

uint32_t s_fastSince = 0;     // start of a sustained fast spin (numeric acceleration)
uint32_t s_lastTurnMs = 0;    // previous rotate event (a pause ends the spin)

void clampList(Page& p, uint8_t n, uint8_t rows) {
  if (n == 0) { p.sel = 0; p.top = 0; return; }
  if (p.sel >= n) p.sel = (uint8_t)(n - 1);
  if (p.sel < p.top) p.top = p.sel;
  if (p.sel >= p.top + rows) p.top = (uint8_t)(p.sel - rows + 1);
  if (p.top + rows > n) p.top = (uint8_t)(n > rows ? n - rows : 0);
}

bool isContrast() { return st.num.id == SID_DISP_CONTRAST; }

// ------------------------------------------------------------- enum list ---
void enumDraw(Page& p) {
  const SettingDef& d = settingDef(p.arg);
  const uint8_t n = d.optionCount;
  clampList(p, n, LIST_ROWS);
  const int cur = settingOptionIndex(p.arg);
  char pos[8] = "";
  if (n > LIST_ROWS) snprintf(pos, sizeof pos, "%u/%u", (unsigned)(p.sel + 1), (unsigned)n);
  drawTitleBar(d.label, pos);
  const bool scroll = n > LIST_ROWS;
  const int16_t xr = scroll ? W - 5 : W - 2;
  U8G2& g = gfx();
  for (uint8_t r = 0; r < LIST_ROWS && p.top + r < n; ++r) {
    const uint8_t i = (uint8_t)(p.top + r);
    const int16_t y = TITLE_H + 1 + r * ROW_H;
    const bool sel = i == p.sel;
    if (sel) { box(0, y, xr + 2, ROW_H); g.setDrawColor(0); }
    drawRadio(5, y + 4, i == cur);
    setFont(FONT_NORMAL);
    const char* label = settingOptionLabel(p.arg, i);
    if (!label) label = "?";
    if (textWidth(label) > xr - 12) setFont(FONT_SMALL);
    textFit(12, y + 7, xr - 12, label);
    g.setDrawColor(1);
  }
  if (scroll) drawScrollbar(W - 2, TITLE_H + 1, LIST_ROWS * ROW_H, n, p.top, LIST_ROWS);
  drawFooter(d.help);
}

void enumInput(Page& p, const InputEvent& ev) {
  const uint8_t n = settingDef(p.arg).optionCount;
  if (ev.type == IN_ROTATE) {
    int s = (int)p.sel + ev.delta;
    if (s < 0) s = 0;
    if (s >= (int)n) s = n ? n - 1 : 0;
    if (s != p.sel) { p.sel = (uint8_t)s; selectionChanged(); }
  } else if (ev.type == IN_CLICK) {
    const uint16_t id = p.arg;
    const uint8_t sel = p.sel;
    pagePop();
    if (sel != settingOptionIndex(id)) {
      if (settingSetOptionIndex(id, sel)) settingChanged(id);
      else toastError("Not allowed");
    }
  } else if (ev.type == IN_LONG) {
    pagePop();
  }
}

// --------------------------------------------------------------- number ---
void numberApplyPreview() {
  if (isContrast()) g_display.setContrast((uint8_t)lroundf(st.num.value));   // live preview
}

void numberDraw(Page&) {
  NumberEditor& e = st.num;
  drawTitleBar(e.label, nullptr);
  char num[20];
  const char* z = (e.id != NO_SETTING && e.value == 0.0f) ? zeroText(e.id) : nullptr;
  setFont(FONT_NUM16);
  fmtFixed(num, sizeof num, e.value, e.decimals);
  int16_t numW = z ? 0 : textWidth(num);
  setFont(FONT_NORMAL);
  const int16_t unitW = (!z && e.unit[0]) ? textWidth(e.unit) + 3 : 0;
  if (z) {
    setFont(FONT_BOLD);
    textCenter(W / 2, 33, z);
  } else {
    if (numW + unitW > W - 4) {                   // very long numbers: normal font
      setFont(FONT_BOLD);
      numW = textWidth(num);
    } else {
      setFont(FONT_NUM16);
    }
    const int16_t x = (W - numW - unitW) / 2;
    text(x, 34, num);
    if (unitW) { setFont(FONT_NORMAL); text(x + numW + 3, 34, e.unit); }
  }
  // Range bar with min / max and the effective step while turning fast.
  const float span = e.maxV - e.minV;
  const float frac = span > 0.0f ? (e.value - e.minV) / span : 0.0f;
  frame(4, 39, W - 8, 5);
  const int16_t mx = 5 + (int16_t)lroundf(frac * (W - 11));
  box(5, 40, mx - 5 + 1, 3);
  setFont(FONT_TINY);
  char lo[12], hi[12];
  fmtFixed(lo, sizeof lo, e.minV, e.decimals);
  fmtFixed(hi, sizeof hi, e.maxV, e.decimals);
  text(4, 51, lo);
  textRight(W - 4, 51, hi);
  if (millis() - e.lastChangeMs < 900 && fabsf(e.lastStep) > e.step * 1.5f) {
    char s[16], t[20];
    fmtFixed(s, sizeof s, fabsf(e.lastStep), e.decimals);
    snprintf(t, sizeof t, "+/-%s", s);
    textCenter(W / 2, 51, t);
    requestAnim(950);
  }
  drawFooter(e.help && *e.help ? e.help : "click: set   hold: cancel");
}

void numberInput(Page&, const InputEvent& ev) {
  NumberEditor& e = st.num;
  if (ev.type == IN_ROTATE) {
    const float spanSteps = e.step > 0.0f ? (e.maxV - e.minV) / e.step : 0.0f;
    const float steps = accelSteps(ev.delta, spanSteps);
    float v = e.value + steps * e.step;
    if (e.step > 0.0f) v = e.minV + roundf((v - e.minV) / e.step) * e.step;   // stay on the grid
    if (v < e.minV) v = e.minV;
    if (v > e.maxV) v = e.maxV;
    e.lastStep = steps * e.step;
    e.lastChangeMs = millis();
    e.value = v;
    numberApplyPreview();
  } else if (ev.type == IN_CLICK) {
    const uint16_t id = e.id;
    const float value = e.value;
    pagePop();
    if (id == NO_SETTING) {
      runAction(e.action, value);
    } else if (settingSet(id, displayToSetting(e.regUnit, value))) {
      settingChanged(id);
    } else {
      toastError("Value not accepted");
      if (isContrast()) g_ui.applyDisplaySettings();
    }
  } else if (ev.type == IN_LONG) {
    if (isContrast()) { e.value = e.orig; numberApplyPreview(); }
    pagePop();
  }
}

// ----------------------------------------------------------------- text ---
int8_t wheelIndexOf(char c) {
  const char* p = strchr(kWheelChars, c);
  return (c && p) ? (int8_t)(WH_CMDS + (p - kWheelChars)) : (int8_t)(WH_CMDS + 1);   // default 'A'
}

void wheelLabel(int8_t i, char* out, size_t n) {
  if (i < WH_CMDS) snprintf(out, n, "%s", kWheelCmdText[i]);
  else if (kWheelChars[i - WH_CMDS] == ' ') snprintf(out, n, "_");
  else snprintf(out, n, "%c", kWheelChars[i - WH_CMDS]);
}

void textDraw(Page& p) {
  TextEditor& t = st.text;
  drawTitleBar(settingDef(p.arg).label, nullptr);
  U8G2& g = gfx();
  // Text line with an insertion cursor (blinking bar).
  setFont(FONT_NORMAL);
  const int16_t tx = 4, ty = 24;
  frame(1, 13, W - 2, 15);
  char shown[MM_NAME_LEN];
  memcpy(shown, t.buf, sizeof shown);
  shown[t.len] = 0;
  if (t.len == 0) {
    setFont(FONT_SMALL);
    text(tx, ty, p.arg == SID_BLE_NAME ? "(empty = automatic)" : "(empty)");
  } else {
    text(tx, ty, shown);
  }
  setFont(FONT_NORMAL);
  char head[MM_NAME_LEN];
  memcpy(head, t.buf, t.cursor);
  head[t.cursor] = 0;
  const int16_t cx = tx + textWidth(head) - (t.cursor ? 0 : 1);
  if ((millis() / 400) & 1) vline(cx, 15, 11);
  requestAnim(400);
  setFont(FONT_TINY);
  char cnt[8];
  snprintf(cnt, sizeof cnt, "%u/%u", (unsigned)t.len, (unsigned)(MM_NAME_LEN - 1));
  textRight(W - 3, 35, cnt);

  // Character wheel: the selected entry in the middle, neighbours to the sides.
  const int16_t wy = 38, wh = 13;
  hline(0, wy - 1, W);
  hline(0, wy + wh, W);
  setFont(FONT_NORMAL);
  char lab[6];
  wheelLabel(t.wheel, lab, sizeof lab);
  const int16_t selW = textWidth(lab) + 6;
  const int16_t sx = (W - selW) / 2;
  box(sx, wy, selW, wh);
  g.setDrawColor(0);
  text(sx + 3, wy + 10, lab);
  g.setDrawColor(1);
  // neighbours, fading out to the edges
  int16_t xl = sx - 3, xr = sx + selW + 3;
  for (int8_t k = 1; k < 12; ++k) {
    const int8_t il = (int8_t)((t.wheel - k + WHEEL_N * 4) % WHEEL_N);
    const int8_t ir = (int8_t)((t.wheel + k) % WHEEL_N);
    wheelLabel(il, lab, sizeof lab);
    const int16_t wl = textWidth(lab);
    if (xl - wl >= 0) { text(xl - wl, wy + 10, lab); xl -= wl + 4; }
    wheelLabel(ir, lab, sizeof lab);
    const int16_t wr = textWidth(lab);
    if (xr + wr <= W) { text(xr, wy + 10, lab); xr += wr + 4; }
  }
  drawFooter("click: apply   hold: cancel");
}

void textInput(Page& p, const InputEvent& ev) {
  TextEditor& t = st.text;
  if (ev.type == IN_ROTATE) {
    int w = (t.wheel + ev.delta) % WHEEL_N;
    if (w < 0) w += WHEEL_N;
    t.wheel = (int8_t)w;
  } else if (ev.type == IN_CLICK) {
    switch (t.wheel) {
      case WH_OK: {
        char err[40] = "";
        const uint16_t id = p.arg;
        t.buf[t.len] = 0;
        pagePop();
        if (settingSetText(id, t.buf, err, sizeof err)) settingChanged(id);
        else toastMsg(err[0] ? err : "Not accepted", 2000);
        break;
      }
      case WH_DEL:
        if (t.cursor > 0) {
          memmove(t.buf + t.cursor - 1, t.buf + t.cursor, (size_t)(t.len - t.cursor + 1));
          --t.cursor; --t.len;
        }
        break;
      case WH_LEFT: if (t.cursor > 0) --t.cursor; break;
      case WH_RIGHT: if (t.cursor < t.len) ++t.cursor; break;
      default:
        if (t.len < MM_NAME_LEN - 1) {
          memmove(t.buf + t.cursor + 1, t.buf + t.cursor, (size_t)(t.len - t.cursor + 1));
          t.buf[t.cursor] = kWheelChars[t.wheel - WH_CMDS];
          ++t.cursor; ++t.len;
        } else {
          toastMsg("Name is full");
        }
        break;
    }
  } else if (ev.type == IN_LONG) {
    pagePop();
  }
}

// -------------------------------------------------------------- confirm ---
void confirmDraw(Page&) {
  const ConfirmBox& c = st.confirm;
  drawTitleBar("Confirm", nullptr);
  setFont(FONT_NORMAL);
  textCenter(W / 2, 21, actionLabel(c.action));
  const char* warn = actionWarning(c.action);
  if (warn) {
    setFont(FONT_SMALL);
    char lines[3][WRAP_CAP];
    const uint8_t n = wrapText(warn, W - 6, lines, 3);
    for (uint8_t i = 0; i < n; ++i) textCenter(W / 2, 31 + 8 * i, lines[i]);
  }
  // Two buttons: Cancel (default) and OK.
  U8G2& g = gfx();
  const int16_t by = 52, bh = 11, bw = 50;
  const int16_t x0 = 8, x1 = W - 8 - bw;
  for (uint8_t i = 0; i < 2; ++i) {
    const int16_t x = i ? x1 : x0;
    if (c.sel == i) { g.drawRBox((u8g2_uint_t)x, by, bw, bh, 2); g.setDrawColor(0); }
    else g.drawRFrame((u8g2_uint_t)x, by, bw, bh, 2);
    setFont(FONT_NORMAL);
    textCenter(x + bw / 2, by + 9, i ? "OK" : "Cancel");
    g.setDrawColor(1);
  }
}

void confirmInput(Page&, const InputEvent& ev) {
  ConfirmBox& c = st.confirm;
  if (ev.type == IN_ROTATE) {
    c.sel = ev.delta > 0 ? 1 : 0;
  } else if (ev.type == IN_CLICK) {
    const uint16_t a = c.action;
    const float v = c.value;
    const bool ok = c.sel == 1;
    pagePop();
    if (ok) runAction(a, v);
  } else if (ev.type == IN_LONG) {
    pagePop();
  }
}

// -------------------------------------------------------------- profile ---
void profileDraw(Page& p) {
  clampList(p, MM_MAX_PROFILES, LIST_ROWS);
  drawTitleBar("Machine profile", nullptr);
  U8G2& g = gfx();
  for (uint8_t i = 0; i < MM_MAX_PROFILES; ++i) {
    const int16_t y = TITLE_H + 1 + i * ROW_H;
    const bool sel = i == p.sel;
    if (sel) { box(0, y, W, ROW_H); g.setDrawColor(0); }
    drawRadio(5, y + 4, i == g_settings.activeProfile);
    char line[24];
    snprintf(line, sizeof line, "%u %s", (unsigned)(i + 1), g_settings.profiles[i].name);
    setFont(FONT_NORMAL);
    textFit(12, y + 7, W - 14, line);
    g.setDrawColor(1);
  }
  drawFooter("Each profile keeps its own baseline");
}

void profileInput(Page& p, const InputEvent& ev) {
  if (ev.type == IN_ROTATE) {
    int s = (int)p.sel + ev.delta;
    if (s < 0) s = 0;
    if (s >= MM_MAX_PROFILES) s = MM_MAX_PROFILES - 1;
    if (s != p.sel) { p.sel = (uint8_t)s; selectionChanged(); }
  } else if (ev.type == IN_CLICK) {
    const uint8_t i = p.sel;
    pagePop();
    if (i != g_settings.activeProfile) {
      if (g_app.selectProfile(i)) {
        char t[40];
        snprintf(t, sizeof t, "Profile %u: %s", (unsigned)(i + 1), g_settings.profiles[i].name);
        toastMsg(t);
      } else {
        toastError("Cannot switch now");
      }
    }
  } else if (ev.type == IN_LONG) {
    pagePop();
  }
}

} // namespace

// =============================================================== openers ===
void enumOpen(uint16_t id) {
  Page* p = pagePush(PG_ENUM);
  p->arg = id;
  const int cur = settingOptionIndex(id);
  p->sel = (uint8_t)(cur < 0 ? 0 : cur);
}

void numberOpenSetting(uint16_t id) {
  const SettingDef& d = settingDef(id);
  NumberEditor& e = st.num;
  memset(&e, 0, sizeof e);
  e.id = id;
  e.regUnit = d.unit;
  const char* du = d.unit;
  e.value = settingToDisplay(d.unit, settingGet(id), &du);
  e.minV = settingToDisplay(d.unit, d.minV, nullptr);
  e.maxV = settingToDisplay(d.unit, d.maxV, nullptr);
  if (e.minV > e.maxV) { const float t = e.minV; e.minV = e.maxV; e.maxV = t; }
  e.step = settingStepToDisplay(d.unit, d.step > 0.0f ? d.step : 1.0f);
  int dec = displayDecimals(id);
  const int sd = stepDecimals(e.step);
  e.decimals = (uint8_t)(sd > dec ? sd : dec);
  e.orig = e.value;
  snprintf(e.label, sizeof e.label, "%s", d.label ? d.label : "");
  snprintf(e.unit, sizeof e.unit, "%s", du ? du : "");
  e.help = d.help;
  pagePush(PG_NUMBER)->arg = id;
}

void numberOpenValue(uint16_t action, const char* label, float minV, float maxV,
                     float step, float def, uint8_t decimals, const char* unit,
                     const char* help) {
  NumberEditor& e = st.num;
  memset(&e, 0, sizeof e);
  e.id = NO_SETTING;
  e.action = action;
  e.value = e.orig = def;
  e.minV = minV;
  e.maxV = maxV;
  e.step = step > 0.0f ? step : 1.0f;
  e.decimals = decimals;
  snprintf(e.label, sizeof e.label, "%s", label ? label : "");
  snprintf(e.unit, sizeof e.unit, "%s", unit ? unit : "");
  e.help = help;
  pagePush(PG_NUMBER)->arg = NO_SETTING;
}

void textOpen(uint16_t id) {
  TextEditor& t = st.text;
  memset(&t, 0, sizeof t);
  t.id = id;
  settingGetRaw(id, t.buf, sizeof t.buf);
  t.buf[MM_NAME_LEN - 1] = 0;
  t.len = (uint8_t)strlen(t.buf);
  t.cursor = t.len;
  t.wheel = wheelIndexOf(t.len ? t.buf[t.len - 1] : 'A');
  pagePush(PG_TEXT)->arg = id;
}

void confirmOpen(uint16_t action, float value) {
  st.confirm.action = action;
  st.confirm.value = value;
  st.confirm.sel = 0;                  // Cancel is the default
  pagePush(PG_CONFIRM)->arg = action;
}

void profileOpen() {
  pagePush(PG_PROFILE)->sel = g_settings.activeProfile;
}

void editorDraw(Page& p) {
  switch (p.type) {
    case PG_ENUM: enumDraw(p); break;
    case PG_NUMBER: numberDraw(p); break;
    case PG_TEXT: textDraw(p); break;
    case PG_CONFIRM: confirmDraw(p); break;
    case PG_PROFILE: profileDraw(p); break;
    default: break;
  }
}

void editorInput(Page& p, const InputEvent& ev) {
  switch (p.type) {
    case PG_ENUM: enumInput(p, ev); break;
    case PG_NUMBER: numberInput(p, ev); break;
    case PG_TEXT: textInput(p, ev); break;
    case PG_CONFIRM: confirmInput(p, ev); break;
    case PG_PROFILE: profileInput(p, ev); break;
    default: break;
  }
}

// The encoder already multiplies fast turns by up to x10.  Ranges with
// thousands of steps (RPM 30..60000 in 10s) additionally speed up while the
// fast spin is sustained, capped at 1/20 of the range per event, so a full
// sweep takes a couple of turns instead of thirty.
float accelSteps(int8_t delta, float spanSteps) {
  const uint32_t now = millis();
  const int ad = delta < 0 ? -delta : delta;
  if (now - s_lastTurnMs > 250) s_fastSince = 0;
  s_lastTurnMs = now;
  if (ad >= 4) { if (!s_fastSince) s_fastSince = now; }
  else s_fastSince = 0;
  float steps = (float)delta;
  if (s_fastSince && spanSteps > 400.0f) {
    const uint32_t held = now - s_fastSince;
    const float extra = held > 1500 ? 10.0f : held > 600 ? 4.0f : 1.0f;
    steps *= extra;
    const float cap = spanSteps / 20.0f;
    if (steps > cap) steps = cap;
    if (steps < -cap) steps = -cap;
  }
  return roundf(steps);
}

} // namespace ui
} // namespace mm
