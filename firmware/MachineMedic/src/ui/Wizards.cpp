// =============================================================================
//  MachineMedic - Wizards.cpp
//  Task screens that appear on their own whenever g_state.mode becomes
//  SINGLE / BUMP / BASELINE / CALIBRATE / SELFTEST - no matter whether the
//  task was started from the menu, by a double-click or by the dashboard.
//  They show progress and the App's prompt, take a number when the current
//  calibration step needs one (g_state.cal.needsValue), show the result and
//  then return to wherever the user was.
//    running : long = cancel, click = confirm calibration step, rotate = value
//              (self-test: rotate = scroll; during its encoder step the knob
//              input belongs to the test - no scroll, no cancel)
//    finished: rotate = scroll, click / long = close
//  A single measurement closes by itself and lands on the live screens.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "UiInternal.h"
#include "Widgets.h"
#include "Format.h"
#include "Ui.h"
#include "../app/App.h"

namespace mm {
namespace ui {

namespace {

enum WizPhase : uint8_t { WZ_RUNNING = 0, WZ_DONE };

struct Wizard {
  uint8_t mode;              // AppMode that opened the page
  uint8_t phase;             // WizPhase
  bool fromLive;             // opened over the live screens
  bool success;
  uint8_t scroll;            // result / self-test list scroll
  uint32_t capturesAtStart;
  float value;               // calibration value being entered
  bool valueInit;
  uint8_t valueForStep;      // cal step `value` belongs to
};
Wizard s_wiz;

int pageIndex() {
  for (int i = (int)st.depth - 1; i >= 0; --i)
    if (st.stack[i].type == PG_WIZARD) return i;
  return -1;
}

void removeWizardPage() {
  const int i = pageIndex();
  if (i < 0) return;
  for (int k = i; k + 1 < (int)st.depth; ++k) st.stack[k] = st.stack[k + 1];
  --st.depth;
  selectionChanged();
  markDirty();
}

void syncCalValue() {
  const CalState& c = g_state.cal;
  if (c.needsValue && (!s_wiz.valueInit || s_wiz.valueForStep != c.step)) {
    s_wiz.value = c.valueDefault;
    s_wiz.valueInit = true;
    s_wiz.valueForStep = c.step;
  }
  if (!c.needsValue) s_wiz.valueInit = false;
}

void start(uint8_t mode) {
  memset(&s_wiz, 0, sizeof s_wiz);
  s_wiz.mode = mode;
  s_wiz.fromLive = pageTop() == nullptr;
  s_wiz.capturesAtStart = g_state.captureCount;
  st.bannerOn = false;
  pagePush(PG_WIZARD)->arg = mode;
  g_ui.wake();
}

bool evaluateSuccess() {
  switch (s_wiz.mode) {
    case MODE_SINGLE: return g_state.captureCount > s_wiz.capturesAtStart;
    case MODE_BUMP: return g_state.bump.valid && g_state.bumpHits >= g_state.bumpTarget;
    case MODE_BASELINE: return g_state.baselineValid && g_state.baselineProgress >= g_state.baselineTarget;
    case MODE_CALIBRATE: return g_state.cal.done && g_state.cal.ok;
    case MODE_SELFTEST: return g_state.selftestDone;
    default: return false;
  }
}

void finish() {
  s_wiz.success = evaluateSuccess();
  if (s_wiz.mode == MODE_SINGLE) {
    // The results live on the live screens: go there (or stay there).
    removeWizardPage();
    if (!s_wiz.fromLive) g_ui.goHome();
    if (s_wiz.success) toastMsg("Measurement done", 1200);
    else toastError("Measurement failed");
    return;
  }
  s_wiz.phase = WZ_DONE;
  s_wiz.scroll = 0;
  g_ui.wake();
  markDirty();
}

void cancel() {
  g_app.cancelTask();
  removeWizardPage();
  toastMsg("Cancelled");
}

const char* title() {
  switch (s_wiz.mode) {
    case MODE_SINGLE: return "Measure";
    case MODE_BUMP: return "Bump test";
    case MODE_BASELINE: return "Learn baseline";
    case MODE_CALIBRATE: return calTypeName(g_state.cal.type);
    case MODE_SELFTEST: return "Self-test";
    default: return "Task";
  }
}

void drawWrapped(const char* s, int16_t y0, uint8_t maxLines, int16_t pitch) {
  setFont(FONT_SMALL);
  char lines[5][WRAP_CAP];
  const uint8_t n = wrapText(s, W - 4, lines, maxLines > 5 ? 5 : maxLines);
  for (uint8_t i = 0; i < n; ++i) text(2, y0 + i * pitch, lines[i]);
}

// Up to two centred lines of the small font starting at baseline y.
void drawCentered(const char* s, int16_t y) {
  setFont(FONT_SMALL);
  char lines[2][WRAP_CAP];
  const uint8_t n = wrapText(s, W - 4, lines, 2);
  for (uint8_t i = 0; i < n; ++i) textCenter(W / 2, y + i * 8, lines[i]);
}

void drawBigCount(uint8_t a, uint8_t b, int16_t y) {
  char t[12];
  snprintf(t, sizeof t, "%u/%u", (unsigned)a, (unsigned)b);
  setFont(FONT_NUM16);
  textCenter(W / 2, y, t);
}

const char* statusText(uint8_t s) {
  switch (s) {
    case TS_RUNNING: return "...";
    case TS_PASS: return "PASS";
    case TS_FAIL: return "FAIL";
    case TS_WARN: return "WARN";
    case TS_SKIP: return "skip";
    default: return "-";
  }
}

void drawSelfTestList(uint8_t first, uint8_t rows, int16_t y0) {
  setFont(FONT_SMALL);
  const uint8_t n = g_state.selftestCount;
  for (uint8_t r = 0; r < rows && first + r < n; ++r) {
    const SelfTestItem& it = g_state.selftest[first + r];
    const int16_t y = y0 + r * 8;
    const char* s = statusText(it.status);
    if (it.status == TS_FAIL) { const int16_t w = textWidth(s) + 2; box(W - 4 - w, y - 6, w + 1, 8); gfx().setDrawColor(0); textRight(W - 4, y, s); gfx().setDrawColor(1); }
    else textRight(W - 4, y, s);
    char line[WRAP_CAP];
    snprintf(line, sizeof line, "%s %s", it.name, it.detail);
    textFit(1, y, W - 30, line);
  }
  if (n > rows) drawScrollbar(W - 2, y0 - 7, rows * 8, n, first, rows);
}

// ------------------------------------------------------------ running ---
void drawRunning() {
  char right[12] = "";
  const CalState& c = g_state.cal;
  switch (s_wiz.mode) {
    case MODE_BUMP: snprintf(right, sizeof right, "%u/%u", (unsigned)g_state.bumpHits, (unsigned)g_state.bumpTarget); break;
    case MODE_BASELINE: snprintf(right, sizeof right, "%u/%u", (unsigned)g_state.baselineProgress, (unsigned)g_state.baselineTarget); break;
    case MODE_CALIBRATE: if (c.steps > 1) snprintf(right, sizeof right, "%u/%u", (unsigned)(c.step + 1), (unsigned)c.steps); break;
    default: break;
  }
  drawTitleBar(title(), right);

  switch (s_wiz.mode) {
    case MODE_SINGLE: {
      setFont(FONT_NORMAL);
      textCenter(W / 2, 25, g_state.task[0] ? g_state.task : "Measuring...");
      drawProgress(8, 31, W - 16, 8, g_state.progress);
      drawSpinner(W / 2, 47);
      drawFooter("hold: cancel");
      break;
    }
    case MODE_BUMP: {
      drawCentered("Machine OFF: tap the structure near the sensor", 17);
      drawBigCount(g_state.bumpHits, g_state.bumpTarget, 44);
      setFont(FONT_SMALL);
      textCenter(W / 2, 53, g_state.task[0] ? g_state.task : "Waiting for a tap");
      if (((millis() / 500) & 1) == 0) { box(8, 34, 3, 3); box(W - 11, 34, 3, 3); }
      requestAnim(500);
      drawFooter("hold: cancel");
      break;
    }
    case MODE_BASELINE: {
      drawCentered("Healthy machine running at its normal load", 17);
      drawBigCount(g_state.baselineProgress, g_state.baselineTarget, 44);
      drawProgress(8, 46, W - 16, 7, g_state.progress);
      drawFooter("hold: cancel");
      break;
    }
    case MODE_CALIBRATE: {
      syncCalValue();
      const uint8_t promptLines = c.needsValue || c.busy ? 3 : 4;
      drawWrapped(c.prompt, 17, promptLines, 8);
      if (c.busy) {
        drawProgress(8, 43, W - 28, 7, g_state.progress);
        drawSpinner(W - 10, 46);
        drawFooter("Measuring - keep still   hold: cancel");
      } else if (c.needsValue) {
        setFont(FONT_SMALL);
        textFit(2, 49, 70, c.valueLabel);
        char v[16];
        fmtFixed(v, sizeof v, s_wiz.value, stepDecimals(c.valueStep));
        setFont(FONT_BOLD);
        const int16_t w = textWidth(v);
        box(W - w - 6, 39, w + 5, 13);
        gfx().setDrawColor(0);
        text(W - w - 3, 50, v);
        gfx().setDrawColor(1);
        drawFooter("turn: adjust  click: OK  hold: cancel");
      } else {
        drawFooter("click: continue   hold: cancel");
      }
      break;
    }
    case MODE_SELFTEST: {
      const uint8_t n = g_state.selftestCount;
      uint8_t running = 0;
      for (uint8_t i = 0; i < n; ++i) if (g_state.selftest[i].status == TS_RUNNING) running = i;
      uint8_t first = running > 2 ? (uint8_t)(running - 2) : 0;
      if (s_wiz.scroll) first = s_wiz.scroll;
      if (n > 5 && first > n - 5) first = (uint8_t)(n - 5);
      drawSelfTestList(first, 5, 17);
      drawProgress(1, 56, W - 2, 7, g_state.progress);
      break;
    }
    default: break;
  }
}

// ----------------------------------------------------------- finished ---
void drawDone() {
  drawTitleBar(title(), s_wiz.success ? "done" : "failed");
  char t[80];
  switch (s_wiz.mode) {
    case MODE_BUMP: {
      const BumpResult& r = g_state.bump;
      if (!s_wiz.success || !r.valid) { drawCenterMessage("No result", g_state.lastError[0] ? g_state.lastError : "Not enough taps"); break; }
      setFont(FONT_SMALL);
      if (r.count == 0) { textCenter(W / 2, 30, "No clear resonance found"); break; }
      text(1, 18, "Natural frequencies:");
      for (uint8_t i = 0; i < r.count && i < 5; ++i) {     // two columns of up to 3
        char f[16];
        fmtFreq(f, sizeof f, r.freqHz[i], NAN, true);
        snprintf(t, sizeof t, "%u: %s", (unsigned)(i + 1), f);
        text(i < 3 ? 4 : 68, 29 + (i % 3) * 9, t);
      }
      break;
    }
    case MODE_BASELINE:
      if (s_wiz.success) {
        snprintf(t, sizeof t, g_state.autoDiag ? "%u captures. Anomaly detection is active."
                                               : "%u captures. Automatic Diagnostic compares with it.",
                 (unsigned)g_state.baselineTarget);
        drawCenterMessage("Baseline learned", t);
      } else {
        drawCenterMessage("Baseline not learned", g_state.lastError[0] ? g_state.lastError : "Cancelled");
      }
      break;
    case MODE_CALIBRATE: {
      const CalState& c = g_state.cal;
      setFont(FONT_NORMAL);
      textCenter(W / 2, 22, s_wiz.success ? "Calibration saved" : "Calibration failed");
      drawWrapped(c.result[0] ? c.result : g_state.lastError, 33, 3, 8);
      break;
    }
    case MODE_SELFTEST: {
      uint8_t pass = 0, fail = 0, warn = 0, skip = 0;
      for (uint8_t i = 0; i < g_state.selftestCount; ++i) {
        switch (g_state.selftest[i].status) {
          case TS_PASS: ++pass; break;
          case TS_FAIL: ++fail; break;
          case TS_WARN: ++warn; break;
          case TS_SKIP: ++skip; break;
          default: break;
        }
      }
      // Only the non-zero counts, so the line always fits.
      size_t len = (size_t)snprintf(t, sizeof t, "%u ok", (unsigned)pass);
      if (fail && len < sizeof t) len += (size_t)snprintf(t + len, sizeof t - len, "  %u FAIL", (unsigned)fail);
      if (warn && len < sizeof t) len += (size_t)snprintf(t + len, sizeof t - len, "  %u warn", (unsigned)warn);
      if (skip && len < sizeof t) snprintf(t + len, sizeof t - len, "  %u skip", (unsigned)skip);
      setFont(FONT_SMALL);
      if (textWidth(t) > W - 2) setFont(FONT_TINY);
      textCenter(W / 2, 17, t);
      hline(0, 19, W);
      uint8_t first = s_wiz.scroll;
      const uint8_t n = g_state.selftestCount;
      if (n > 5 && first > n - 5) first = (uint8_t)(n - 5);
      if (n <= 5) first = 0;
      drawSelfTestList(first, 5, 27);
      return;                               // full screen used, no footer
    }
    default: break;
  }
  drawFooter("click: done");
}

} // namespace

// ================================================================ public ===
bool isWizardMode(uint8_t mode) {
  return mode == MODE_SINGLE || mode == MODE_BUMP || mode == MODE_BASELINE ||
         mode == MODE_CALIBRATE || mode == MODE_SELFTEST;
}

bool wizardOpen() { return pageIndex() >= 0; }

void wizardTrack() {
  const uint8_t m = g_state.mode;
  const bool open = wizardOpen();
  if (isWizardMode(m)) {
    if (!(open && s_wiz.mode == m && s_wiz.phase == WZ_RUNNING)) {
      if (open) removeWizardPage();         // a new task replaces an old result page
      start(m);
    }
    return;
  }
  if (open && s_wiz.phase == WZ_RUNNING) finish();
}

void wizardDraw(Page&) {
  if (s_wiz.phase == WZ_RUNNING) drawRunning();
  else drawDone();
}

void wizardInput(Page&, const InputEvent& ev) {
  if (s_wiz.phase == WZ_DONE) {
    if (ev.type == IN_ROTATE) {
      int s = (int)s_wiz.scroll + ev.delta;
      if (s < 0) s = 0;
      if (s > MM_SELFTEST_MAX) s = MM_SELFTEST_MAX;
      s_wiz.scroll = (uint8_t)s;
    } else if (ev.type == IN_CLICK || ev.type == IN_LONG) {
      removeWizardPage();
    }
    return;
  }
  // During the self-test's encoder step the knob IS the device under test:
  // its press (however long) and rotation belong to App (g_state.selftestKnob).
  const bool knobTest = s_wiz.mode == MODE_SELFTEST && g_state.selftestKnob;
  if (ev.type == IN_LONG && !knobTest) { cancel(); return; }
  switch (s_wiz.mode) {
    case MODE_CALIBRATE: {
      const CalState& c = g_state.cal;
      syncCalValue();
      if (ev.type == IN_ROTATE && c.needsValue && !c.busy) {
        const float step = c.valueStep > 0.0f ? c.valueStep : 0.1f;
        const float span = (c.valueMax - c.valueMin) / step;
        float v = s_wiz.value + accelSteps(ev.delta, span) * step;
        v = c.valueMin + roundf((v - c.valueMin) / step) * step;
        if (v < c.valueMin) v = c.valueMin;
        if (v > c.valueMax) v = c.valueMax;
        s_wiz.value = v;
      } else if (ev.type == IN_CLICK) {
        if (c.busy) { toastMsg("Measuring - please wait"); break; }
        if (!g_app.calibrationConfirm(c.needsValue ? s_wiz.value : NAN)) toastError("Step failed");
      }
      break;
    }
    case MODE_SELFTEST:
      if (ev.type == IN_ROTATE && !knobTest) {
        int s = (int)s_wiz.scroll + ev.delta;
        if (s < 0) s = 0;
        if (s > MM_SELFTEST_MAX) s = MM_SELFTEST_MAX;
        s_wiz.scroll = (uint8_t)s;
      }
      break;
    default:
      if (ev.type == IN_CLICK) toastMsg("Hold the knob to cancel");
      break;
  }
}

} // namespace ui
} // namespace mm
