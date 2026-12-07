// =============================================================================
//  MachineMedic - DiagPages.cpp
//  Diagnosis findings list and the detail page of one finding (severity,
//  confidence, contributing sensors, evidence, recommended action).
//    List   : rotate = select, click = details, long = back
//    Detail : rotate = scroll, click = next finding, long = back
//  A final "Not assessed" row explains which faults could not be evaluated.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include <stdio.h>
#include <string.h>
#include "UiInternal.h"
#include "Widgets.h"
#include "Format.h"
#include "../app/App.h"
#include "../analysis/Diagnosis.h"

namespace mm {
namespace ui {

namespace {

const uint8_t DETAIL_ROWS = 6;

uint8_t listRows() {
  const DiagnosisResult& d = g_state.diag;
  if (!d.valid) return 0;
  return (uint8_t)(d.count + (d.notAssessable ? 1 : 0));
}

uint8_t countBits(uint32_t m) { uint8_t n = 0; while (m) { n += (uint8_t)(m & 1u); m >>= 1; } return n; }

void sensorsText(uint8_t mask, char* out, size_t n) {
  out[0] = 0;
  size_t len = 0;
  for (uint8_t s = 0; s < SENSOR_COUNT; ++s) {
    if (!(mask & sensorBit(s))) continue;
    len += (size_t)snprintf(out + len, len < n ? n - len : 0, "%s%s", len ? " " : "", sensorShortName(s));
    if (len >= n) break;
  }
  if (!out[0]) snprintf(out, n, "-");
}

void listDraw(Page& p) {
  const DiagnosisResult& d = g_state.diag;
  char right[12] = "";
  if (d.valid) snprintf(right, sizeof right, "health %u", (unsigned)d.health);
  drawTitleBar("Diagnosis", right);
  if (!d.valid) {
    if (!g_state.autoDiag) drawCenterMessage("Auto Diagnostic off", "Manual analysis has no findings: Start it first");
    else drawCenterMessage("No diagnosis yet", "Automatic Diagnostic runs: waiting for the first capture");
    return;
  }
  const uint8_t n = listRows();
  if (d.count == 0) {
    setFont(FONT_NORMAL);
    textCenter(W / 2, 24, "No faults found");
    setFont(FONT_SMALL);
    char t[32];
    snprintf(t, sizeof t, "Health %u / 100", (unsigned)d.health);
    textCenter(W / 2, 34, t);
  }
  if (p.sel >= n) p.sel = n ? (uint8_t)(n - 1) : 0;
  if (p.sel < p.top) p.top = p.sel;
  if (p.sel >= p.top + LIST_ROWS) p.top = (uint8_t)(p.sel - LIST_ROWS + 1);
  const bool scroll = n > LIST_ROWS;
  const int16_t xr = scroll ? W - 5 : W - 2;
  U8G2& g = gfx();
  const uint8_t firstRow = d.count == 0 ? 3 : 0;     // "Not assessed" below the message
  for (uint8_t r = 0; r + firstRow < LIST_ROWS && p.top + r < n; ++r) {
    const uint8_t i = (uint8_t)(p.top + r);
    const int16_t y = TITLE_H + 1 + (r + firstRow) * ROW_H;
    const bool sel = i == p.sel;
    if (sel) { box(0, y, xr + 2, ROW_H); g.setDrawColor(0); tint(0, y, xr + 2, ROW_H, RGB_AMBER); }
    if (i < d.count) {
      const FaultFinding& f = d.findings[i];
      setFont(FONT_SMALL);
      const char* sv = severityShort(f.severity);
      const int16_t sw = textWidth(sv);
      text(xr - sw, y + 7, sv);
      if (!sel) tint(xr - sw, y, sw, ROW_H, severityColor(f.severity));
      char c[8];
      snprintf(c, sizeof c, "%u%%", (unsigned)f.confidence);
      textRight(xr - sw - 5, y + 7, c);
      setFont(FONT_NORMAL);
      textFit(2, y + 7, xr - sw - 30, faultShort(f.fault));
    } else {
      setFont(FONT_NORMAL);
      char t[24];
      snprintf(t, sizeof t, "Not assessed (%u)", (unsigned)countBits(d.notAssessable));
      textFit(2, y + 7, xr - 4, t);
    }
    g.setDrawColor(1);
  }
  if (scroll) drawScrollbar(W - 2, TITLE_H + 1, LIST_ROWS * ROW_H, n, p.top, LIST_ROWS);
  if (p.sel < d.count) drawFooter(d.findings[p.sel].evidence);
  else drawFooter("Faults that need a missing sensor or setting");
}

void listInput(Page& p, const InputEvent& ev) {
  const uint8_t n = listRows();
  if (ev.type == IN_ROTATE) {
    int s = (int)p.sel + ev.delta;
    if (s < 0) s = 0;
    if (s >= (int)n) s = n ? n - 1 : 0;
    if (s != p.sel) { p.sel = (uint8_t)s; selectionChanged(); }
  } else if (ev.type == IN_CLICK) {
    if (p.sel < g_state.diag.count) diagDetailOpen(p.sel);
    else if (n) infoOpen(INFO_NOTASSESS);
  } else if (ev.type == IN_LONG) {
    pagePop();
  }
}

// Detail page content: lines of the 5x7 font below a fixed header.
struct DetailLines {
  char l[16][WRAP_CAP];
  uint8_t n = 0;
  void add(const char* s) { if (n < 16) snprintf(l[n++], WRAP_CAP, "%s", s); }
  void wrap(const char* s) {
    char tmp[6][WRAP_CAP];
    const uint8_t k = wrapText(s, W - 12, tmp, 6);   // indented by 5, scrollbar at the right
    for (uint8_t i = 0; i < k; ++i) add(tmp[i]);
  }
};

void detailDraw(Page& p) {
  const DiagnosisResult& d = g_state.diag;
  if (!d.valid || d.count == 0) {               // new results without findings
    drawTitleBar("Diagnosis", nullptr);
    drawCenterMessage("No findings", "The latest analysis found nothing to report");
    return;
  }
  if (p.arg >= d.count) p.arg = (uint16_t)(d.count - 1);
  const FaultFinding& f = d.findings[p.arg];
  char pos[12];
  snprintf(pos, sizeof pos, "%u/%u", (unsigned)(p.arg + 1), (unsigned)d.count);
  drawTitleBar(faultName(f.fault), pos);

  // Header: severity badge, confidence bar, value.
  const int16_t hy = TITLE_H + 9;
  const int16_t bw = drawSeverity(1, hy, f.severity);
  setFont(FONT_SMALL);
  char c[8];
  snprintf(c, sizeof c, "%u%%", (unsigned)f.confidence);
  textRight(W - 1, hy, c);
  const int16_t barX = bw + 5, barW = W - 1 - textWidth(c) - 4 - barX;
  frame(barX, hy - 6, barW, 6);
  box(barX + 1, hy - 5, (int16_t)((barW - 2) * f.confidence / 100), 4);

  // Scrollable body.
  setFont(FONT_SMALL);
  DetailLines b;
  char s[WRAP_CAP];
  char sens[24];
  sensorsText(f.sensors, sens, sizeof sens);
  snprintf(s, sizeof s, "Sensors: %s", sens);
  b.add(s);
  b.add("Evidence:");
  b.wrap(f.evidence);
  b.add("Action:");
  b.wrap(faultAdvice(f.fault));
  const uint8_t rows = DETAIL_ROWS - 1;
  if (b.n > rows && p.top > b.n - rows) p.top = (uint8_t)(b.n - rows);
  if (b.n <= rows) p.top = 0;
  for (uint8_t r = 0; r < rows && p.top + r < b.n; ++r) {
    const char* L = b.l[p.top + r];
    const bool head = (strcmp(L, "Evidence:") == 0 || strcmp(L, "Action:") == 0);
    const int16_t y = hy + 9 + r * 9;
    text(head ? 1 : 5, y, L);
    if (head) hline(1, y + 1, textWidth(L));
  }
  if (b.n > rows) drawScrollbar(W - 2, hy + 2, rows * 9, b.n, p.top, rows);
}

void detailInput(Page& p, const InputEvent& ev) {
  const uint8_t n = g_state.diag.count;
  if (ev.type == IN_ROTATE) {
    int t = (int)p.top + ev.delta;
    if (t < 0) t = 0;
    if (t > 16) t = 16;
    p.top = (uint8_t)t;
  } else if (ev.type == IN_CLICK) {
    if (n) { p.arg = (uint16_t)((p.arg + 1) % n); p.top = 0; }
  } else if (ev.type == IN_LONG) {
    pagePop();
  }
}

} // namespace

void diagListOpen() { pagePush(PG_DIAG_LIST); }

void diagDetailOpen(uint8_t findingIndex) {
  Page* p = pagePush(PG_DIAG_DETAIL);
  p->arg = findingIndex;
}

void diagDraw(Page& p) {
  if (p.type == PG_DIAG_LIST) listDraw(p);
  else detailDraw(p);
}

void diagInput(Page& p, const InputEvent& ev) {
  if (p.type == PG_DIAG_LIST) listInput(p, ev);
  else detailInput(p, ev);
}

} // namespace ui
} // namespace mm
