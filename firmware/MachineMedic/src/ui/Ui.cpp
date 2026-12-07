// =============================================================================
//  MachineMedic - Ui.cpp
//  Public Ui class: input dispatch, page stack, power saving (dim / off),
//  toasts, alarm banner and the render scheduler.
//
//  Render scheduler
//    A frame is rendered into the U8g2 buffer (CPU only), then each tile row
//    is hashed and compared with the hash of what the panel already shows;
//    only changed rows are transferred (a hash per row instead of a copy).
//    The OLED has 8 tile rows; the 128x128 TFT has 16: the main UI on top and
//    a lower panel (lowerScreen()) rendered into the second 64-row buffer, and
//    a row's hash includes its colours (Display::rowSalt()).  While a sensor
//    FIFO fills (32 samples) at most ONE row (OLED ~3.3 ms of I2C, TFT
//    ~2.3 ms of SPI) is sent per loop() call and rendering happens in a call
//    of its own, so g_acq.service() runs between rows.  A new frame is
//    rendered only when every row of the previous one is out.  Outside
//    captures all changed rows go out at once (a full frame is ~25 ms on the
//    OLED, ~37 ms on the TFT).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Ui.h"
#include <string.h>
#include <stdio.h>
#include "UiInternal.h"
#include "Widgets.h"
#include "ScreensInternal.h"
#include "../app/App.h"
#include "../app/Acquisition.h"
#include "../app/Hardware.h"
#include "../config/BoardConfig.h"
#include "../config/Version.h"
#include "../analysis/Diagnosis.h"

namespace mm {

Ui g_ui;

namespace ui {

UiState st;

namespace {

enum Swallow : uint8_t { SW_NONE = 0, SW_BUTTON, SW_ROTATE };

const uint32_t INPUT_FRAME_GAP_MS = 25;     // redraw latency after user input
const uint32_t CURSOR_TIMEOUT_MS = 12000;   // cursor mode ends after this idle time
const uint32_t WAKE_SWALLOW_MS = 350;       // also eat the (delayed) click of the waking press

const uint8_t MAX_ROWS = 16;  // tile rows of the TFT (the OLED has 8)
uint32_t s_rowHash[MAX_ROWS]; // hash of each tile row currently on the panel
uint32_t s_newHash[MAX_ROWS]; // hashes of the rendered frame (pending rows)
bool s_shadowValid = false;   // s_rowHash describes the panel
uint16_t s_pendingRows = 0;   // rendered rows not yet sent (bit per tile row)
bool s_lastFlip = false;
bool s_flipKnown = false;
uint16_t s_pendingAction = 0xFFFF;   // flash-writing action deferred until no capture runs
float s_pendingValue = 0.0f;

bool capturing() { return g_acq.fifoActive(); }

uint8_t dimContrast() {
  const uint8_t c = (uint8_t)(g_settings.dispContrast / 16);
  return c < 1 ? 1 : c;
}

uint8_t homeScreen() {
  static const uint8_t map[HOME_COUNT] = { SCR_DASH, SCR_OVERVIEW, SCR_SPECTRUM, SCR_DIAG, SCR_ACOUSTIC };
  const uint8_t h = g_settings.dispHome < HOME_COUNT ? g_settings.dispHome : 0;
  const uint8_t s = map[h];
  return screenEnabled(s) ? s : (uint8_t)SCR_DASH;
}

// ------------------------------------------------------------ transfer ---
// FNV-1a over one 128-byte tile row.
uint32_t rowHash(const uint8_t* p) {
  uint32_t h = 2166136261u;
  for (uint8_t i = 0; i < 128; ++i) h = (h ^ p[i]) * 16777619u;
  return h;
}

uint8_t rowCount() { return g_display.tileRows(); }

void sendRowNow(uint8_t r) {
  g_display.sendRows(r, 1);
  s_rowHash[r] = s_newHash[r];
  s_pendingRows &= (uint16_t)~(1u << r);
}

void sendAllPending() {
  if (!s_pendingRows) return;
  const uint8_t rows = rowCount();
  const uint16_t all = (uint16_t)((1u << rows) - 1u);
  if ((s_pendingRows & all) == all) {
    g_display.send();
  } else {
    uint8_t r = 0;
    while (r < rows) {                      // one transfer per run of changed rows
      if (!(s_pendingRows & (1u << r))) { ++r; continue; }
      uint8_t n = 1;
      while (r + n < rows && (s_pendingRows & (1u << (r + n)))) ++n;
      g_display.sendRows(r, n);
      r = (uint8_t)(r + n);
    }
  }
  memcpy(s_rowHash, s_newHash, sizeof s_rowHash);
  s_pendingRows = 0;
}

void computePendingRows() {
  uint16_t mask = 0;
  for (uint8_t r = 0; r < rowCount(); ++r) {
    s_newHash[r] = rowHash(g_display.tileRowPtr(r)) ^ g_display.rowSalt(r);
    if (!s_shadowValid || s_newHash[r] != s_rowHash[r]) mask |= (uint16_t)(1u << r);
    else s_newHash[r] = s_rowHash[r];
  }
  s_pendingRows = mask;
  s_shadowValid = true;   // rows not yet sent are tracked in s_pendingRows
}

// -------------------------------------------------------------- render ---
void drawLive() {
  screenDraw(st.screen);
  if (st.bannerOn) drawAlarmBanner(st.bannerLevel);
}

void drawPageContent(Page& p) {
  switch (p.type) {
    case PG_MENU: menuDraw(p); break;
    case PG_ENUM: case PG_NUMBER: case PG_TEXT: case PG_CONFIRM: case PG_PROFILE: editorDraw(p); break;
    case PG_INFO: infoDraw(p); break;
    case PG_DIAG_LIST: case PG_DIAG_DETAIL: diagDraw(p); break;
    case PG_WIZARD: wizardDraw(p); break;
    default: break;
  }
}

void beginPanel(uint8_t panel) {
  g_display.selectPanel(panel);
  U8G2& g = gfx();
  g.clearBuffer();
  g.setDrawColor(1);
  g.setFontMode(1);        // transparent text: works on inverted rows too
  g.setBitmapMode(1);      // transparent XBM: only 1-bits are drawn
  g.setFontPosBaseline();
}

// TFT lower panel: a second live screen under the main UI.  It shows the
// Dashboard, or the Spectrum (else the next useful screen) while the main UI
// is on the Dashboard itself.  The cursor and the peak column (cursor start)
// belong to the main UI only.
uint8_t lowerScreen() {
  if (pageTop() || st.screen != SCR_DASH) return SCR_DASH;
  static const uint8_t pref[] = { SCR_SPECTRUM, SCR_OVERVIEW, SCR_ACOUSTIC, SCR_DIAG, SCR_TREND };
  for (uint8_t i = 0; i < sizeof pref; ++i) if (screenEnabled(pref[i])) return pref[i];
  return SCR_SYSTEM;
}

void renderLowerPanel() {
  beginPanel(1);
  const int16_t peak = g_peakCol;
  st.lowerPanel = true;
  screenDraw(lowerScreen());
  st.lowerPanel = false;
  g_peakCol = peak;
  g_display.selectPanel(0);
}

void renderFrame() {
  g_display.clearTints();
  beginPanel(0);
  st.animAt = 0;
  Page* p = pageTop();
  if (p) drawPageContent(*p);
  else drawLive();
  if (st.toastOn) drawToastBox(st.toast);
  if (g_display.isTft()) renderLowerPanel();
}

// --------------------------------------------------------------- input ---
void stepScreen(int dir) {
  uint8_t s = st.screen;
  for (uint8_t i = 0; i < SCREEN_COUNT; ++i) {
    s = (uint8_t)((s + SCREEN_COUNT + dir) % SCREEN_COUNT);
    if (screenEnabled(s)) break;
  }
  if (s != st.screen) { st.screen = s; st.cursorOn = false; }
}

void liveInput(const InputEvent& ev) {
  const uint32_t now = millis();
  if (st.bannerOn) {                       // first input goes to the alarm banner
    if (ev.type == IN_CLICK) {
      g_app.acknowledgeAlarm();
      toastMsg("Alarm acknowledged");
    }
    if (ev.type == IN_CLICK || ev.type == IN_ROTATE || ev.type == IN_LONG || ev.type == IN_DOUBLE)
      st.bannerOn = false;
    return;
  }
  switch (ev.type) {
    case IN_ROTATE:
      if (st.cursorOn) {
        screenCursorMove(st.screen, ev.delta);
        st.cursorMs = now;
      } else {
        int n = ev.delta > 0 ? ev.delta : -ev.delta;
        if (n > 3) n = 3;
        for (int i = 0; i < n; ++i) stepScreen(ev.delta > 0 ? 1 : -1);
      }
      break;
    case IN_CLICK:
      if (st.cursorOn) {
        screenClick(st.screen);
        st.cursorMs = now;
      } else if (screenHasCursor(st.screen)) {
        screenCursorEnter(st.screen);
        st.cursorOn = true;
        st.cursorMs = now;
      } else {
        screenClick(st.screen);
      }
      break;
    case IN_DOUBLE:
      if (g_state.mode == MODE_IDLE) {
        if (!g_app.measureOnce()) toastError("Cannot measure now");
      } else {
        g_app.toggleHold();
        toastMsg(g_state.hold ? "HOLD: results frozen" : "HOLD off");
      }
      break;
    case IN_LONG:
      if (st.cursorOn) st.cursorOn = false;
      else menuOpen(&kMainMenu, 0);
      break;
    default:
      break;
  }
}

void dispatch(const InputEvent& ev) {
  Page* p = pageTop();
  if (!p) { liveInput(ev); return; }
  switch (p->type) {
    case PG_MENU: menuInput(*p, ev); break;
    case PG_ENUM: case PG_NUMBER: case PG_TEXT: case PG_CONFIRM: case PG_PROFILE: editorInput(*p, ev); break;
    case PG_INFO: infoInput(*p, ev); break;
    case PG_DIAG_LIST: case PG_DIAG_DETAIL: diagInput(*p, ev); break;
    case PG_WIZARD: wizardInput(*p, ev); break;
    default: pagePop(); break;
  }
}

// True if the event must be eaten because it belongs to the input that woke
// the screen ("first input only wakes").
bool swallowed(const InputEvent& ev, uint32_t now) {
  if (st.swallow == SW_NONE) return false;
  if (st.swallowUntil && (int32_t)(now - st.swallowUntil) >= 0) { st.swallow = SW_NONE; return false; }
  if (st.swallow == SW_BUTTON) {
    if (ev.type == IN_UP) { st.swallowUntil = now + WAKE_SWALLOW_MS; return true; }
    if (ev.type == IN_CLICK || ev.type == IN_DOUBLE || ev.type == IN_LONG) return true;
    if (ev.type == IN_ROTATE) { st.swallow = SW_NONE; return false; }
    return ev.type == IN_DOWN && !st.swallowUntil;
  }
  if (ev.type == IN_ROTATE) { st.swallowUntil = now + 250; return true; }   // still turning
  st.swallow = SW_NONE;
  return false;
}

void handleInput(uint32_t now) {
  InputEvent ev;
  for (uint8_t guard = 0; guard < 6 && g_encoder.poll(ev); ++guard) {
    g_app.noteUserActivity();
    if (st.off || st.dimmed) {             // first input only wakes the screen
      g_ui.wake();
      st.swallow = (ev.type == IN_ROTATE) ? SW_ROTATE : SW_BUTTON;
      st.swallowUntil = (ev.type == IN_ROTATE) ? now + 250 : 0;
      if (ev.type == IN_UP || ev.type == IN_CLICK) st.swallowUntil = now + WAKE_SWALLOW_MS;
      continue;
    }
    st.lastInputMs = now;
    if (swallowed(ev, now)) continue;
    if (ev.type == IN_DOWN || ev.type == IN_UP) {
      // raw edges only matter to the encoder test page
      Page* p = pageTop();
      if (!(p && p->type == PG_INFO)) continue;
    }
    dispatch(ev);
    st.inputFrame = true;
    markDirty();
  }
}

// ---------------------------------------------------- App state tracking ---
void trackApp(uint32_t now) {
  wizardTrack();

  const uint8_t lvl = g_state.alarmLevel;
  if (lvl != st.lastAlarm) {
    if (lvl >= SEV_WARNING && lvl > st.lastAlarm) {
      g_ui.wake();
      if (!pageTop()) {
        st.bannerOn = true;
        st.bannerLevel = lvl;
        st.bannerUntil = now + (lvl >= SEV_ALARM ? 60000UL : 8000UL);
      } else {
        char t[44];
        const DiagnosisResult& d = g_state.diag;
        snprintf(t, sizeof t, "%s: %s", lvl >= SEV_ALARM ? "ALARM" : "WARNING",
                 (d.valid && d.count) ? faultShort(d.findings[0].fault) : "threshold");
        toastMsg(t, 3000);
      }
    }
    if (lvl < SEV_WARNING) st.bannerOn = false;
    st.lastAlarm = lvl;
    markDirty();
  }
  if (g_state.mode != st.lastMode) {
    st.lastMode = g_state.mode;
    markDirty();
  }
}

void timers(uint32_t now) {
  if (st.toastOn && (int32_t)(now - st.toastUntil) >= 0) { st.toastOn = false; markDirty(); }
  if (st.bannerOn && (int32_t)(now - st.bannerUntil) >= 0) { st.bannerOn = false; markDirty(); }
  if (st.cursorOn && now - st.cursorMs > CURSOR_TIMEOUT_MS) { st.cursorOn = false; markDirty(); }
  if ((int32_t)(now - st.nextTickMs) >= 0) {   // 1 s clock: battery, uptime, live values
    st.nextTickMs = now + 1000;
    markDirty();
  }

  // A running task (bump test taps, calibration steps) counts as attention.
  if (wizardOpen()) st.lastInputMs = now;
  const uint32_t idle = now - st.lastInputMs;
  if (!st.off && g_settings.dispOffS && idle >= (uint32_t)g_settings.dispOffS * 1000UL) {
    st.off = true;
    st.dimmed = false;
    g_display.setPower(false);
  } else if (!st.off && !st.dimmed && g_settings.dispDimS &&
             idle >= (uint32_t)g_settings.dispDimS * 1000UL) {
    st.dimmed = true;
    g_display.setContrast(dimContrast());
  }
}

void runPendingAction() {
  if (s_pendingAction == 0xFFFF || g_acq.busy()) return;
  const uint16_t a = s_pendingAction;
  s_pendingAction = 0xFFFF;
  runAction(a, s_pendingValue);
}

} // namespace

// ------------------------------------------------------ shared helpers ---
U8G2& gfx() { return g_display.g(); }

Page* pagePush(uint8_t type) {
  if (st.depth >= MAX_DEPTH) st.depth = MAX_DEPTH - 1;   // replace the top page
  Page& p = st.stack[st.depth++];
  memset(&p, 0, sizeof p);
  p.type = type;
  st.cursorOn = false;
  selectionChanged();
  markDirty();
  return &p;
}

void pagePop() {
  if (st.depth) --st.depth;
  selectionChanged();
  markDirty();
}

void pagePopAll() {
  st.depth = 0;
  selectionChanged();
  markDirty();
}

Page* pageTop() { return st.depth ? &st.stack[st.depth - 1] : nullptr; }

void markDirty() { st.dirty = true; }

void requestAnim(uint32_t ms) {
  const uint32_t t = millis() + ms;
  if (!st.animAt || (int32_t)(t - st.animAt) < 0) st.animAt = t ? t : 1;
}

void toastMsg(const char* text, uint16_t ms) {
  snprintf(st.toast, sizeof st.toast, "%s", text ? text : "");
  st.toastUntil = millis() + ms;
  st.toastOn = st.toast[0] != 0;
  markDirty();
}

void toastError(const char* fallback) {
  toastMsg(g_state.lastError[0] ? g_state.lastError : fallback, 2500);
}

void jumpToScreen(uint8_t id) {
  pagePopAll();
  st.screen = id < SCREEN_COUNT ? id : (uint8_t)SCR_DASH;
  st.cursorOn = false;
  markDirty();
}

void selectionChanged() { st.selChangeMs = millis(); }

// Called by Menu.cpp for actions that write flash: run now or after the capture.
void deferUntilIdle(uint16_t action, float value) {
  s_pendingAction = action;
  s_pendingValue = value;
  toastMsg("Waiting for capture to end", 1500);
}

void forceFullRedraw() {
  s_shadowValid = false;
  markDirty();
}

} // namespace ui

// ============================================================ Ui (public) ===
using namespace ui;

void Ui::begin() {
  memset(&st, 0, sizeof st);
  st.begun = true;
  const uint32_t now = millis();
  st.lastInputMs = now;
  st.nextTickMs = now + 1000;
  st.lastMode = g_state.mode;
  st.lastAlarm = g_state.alarmLevel;
  st.screen = homeScreen();
  s_flipKnown = false;
  applyDisplaySettings();
  g_encoder.configure(g_settings.encReverse != 0, (uint8_t)g_settings.encSteps,
                      false, g_settings.encLongMs);
  forceFullRedraw();
}

void Ui::splash(const char* status) {
  g_display.clearTints();
  g_display.selectPanel(1);
  gfx().clearBuffer();                     // TFT: the lower half stays dark
  g_display.selectPanel(0);
  U8G2& g = gfx();
  g.clearBuffer();
  g.setDrawColor(1);
  g.setFontMode(1);
  g.setBitmapMode(1);
  g.setFontPosBaseline();
  // App only calls this while disp.splash is on (or for the boot rescue note).
  drawGear(17, 24, 15);
  tint(0, 8, 34, 33, RGB_CYAN);
  setFont(FONT_BOLD);
  text(36, 21, MM_PRODUCT_NAME);
  setFont(FONT_SMALL);
  text(36, 31, "Condition monitor");
  setFont(FONT_TINY);
  text(36, 40, "fw " MM_FW_VERSION);
  dottedH(0, 51, W, 2);
  setFont(FONT_SMALL);
  char line[40];
  fitCopy(line, sizeof line, status ? status : "", W - 4);
  textCenter(W / 2, 61, line);
  g_display.send();
  for (uint8_t r = 0; r < rowCount(); ++r) s_rowHash[r] = rowHash(g_display.tileRowPtr(r)) ^ g_display.rowSalt(r);
  s_shadowValid = true;
  s_pendingRows = 0;
}

void Ui::loop() {
  if (!st.begun) return;
  const uint32_t now = millis();

  // Encoder behaviour depends on the context: acceleration only where values
  // are edited (otherwise a fast spin would skip menu rows), double-click only
  // on live screens (elsewhere it would delay every click by 300 ms).
  Page* top = pageTop();
  const bool accelCtx = st.cursorOn ||
      (top && (top->type == PG_NUMBER || top->type == PG_TEXT || top->type == PG_WIZARD));
  g_encoder.configure(g_settings.encReverse != 0, (uint8_t)g_settings.encSteps,
                      g_settings.encAccel != 0 && accelCtx, g_settings.encLongMs);
  g_encoder.setDoubleClick(top == nullptr && !st.cursorOn && !st.bannerOn);

  trackApp(now);
  handleInput(now);
  timers(now);
  runPendingAction();

  if (st.off || !g_display.present()) { s_pendingRows = 0; st.dirty = false; return; }

  const bool cap = capturing();
  // 1) finish streaming the previous frame
  if (s_pendingRows) {
    if (!cap) { sendAllPending(); return; }
    uint8_t r = 0;
    while (!(s_pendingRows & (1u << r))) ++r;
    sendRowNow(r);                                  // one row (~3.3 ms) per call
    return;
  }
  // 2) new frame due?
  const bool animDue = st.animAt && (int32_t)(now - st.animAt) >= 0;
  if (!st.dirty && !animDue) return;
  uint32_t gap = st.inputFrame ? INPUT_FRAME_GAP_MS
                               : (g_settings.dispRefreshMs < 50 ? 50u : (uint32_t)g_settings.dispRefreshMs);
  if (cap && !st.inputFrame && gap < MM_UI_PARTIAL_MIN_MS) gap = MM_UI_PARTIAL_MIN_MS;
  if (now - st.lastFrameMs < gap) return;

  renderFrame();
  st.dirty = false;
  st.inputFrame = false;
  st.lastFrameMs = now;
  computePendingRows();
  if (!cap) sendAllPending();                       // during captures: rows follow one per call
}

void Ui::onResults() {
  ++st.resultsSeq;
  screensOnResults();
  markDirty();
}

void Ui::toast(const char* text, uint16_t ms) { toastMsg(text, ms); }

void Ui::wake() {
  st.lastInputMs = millis();
  if (st.off) {
    st.off = false;
    g_display.setPower(true);
    forceFullRedraw();
  }
  if (st.dimmed) {
    st.dimmed = false;
    g_display.setContrast(g_settings.dispContrast);
  }
}

bool Ui::screenOn() const { return !st.off; }

void Ui::applyDisplaySettings() {
  g_display.setContrast(st.dimmed ? dimContrast() : g_settings.dispContrast);
  g_display.setInvert(g_settings.dispInvert != 0);
  const bool flip = g_settings.dispFlip != 0;
  if (!s_flipKnown || flip != s_lastFlip) {
    g_display.setFlip(flip);       // software rotation: the whole frame changes
    s_lastFlip = flip;
    s_flipKnown = true;
    forceFullRedraw();
  }
  markDirty();
}

void Ui::goHome() {
  pagePopAll();
  st.screen = homeScreen();
  st.cursorOn = false;
  st.bannerOn = false;
  markDirty();
}

} // namespace mm
