// =============================================================================
//  MachineMedic - UiInternal.h  (private to src/ui)
//  Shared state and helpers of the OLED user interface.
//
//  Structure
//    Ui.cpp          public Ui class: input dispatch, page stack, power saving
//                    (dim/off), toasts, alarm banner, render scheduler
//    Menu.cpp        data-driven menu engine + App actions   (MenuTree.cpp = tree)
//    Editors.cpp     enum picker, numeric editor, text editor, confirm, profiles
//    InfoPages.cpp   read-only key/value pages (About, Battery, Calibration ...)
//    DiagPages.cpp   diagnosis findings list + detail pages
//    Wizards.cpp     automatic task screens (measure, bump, baseline, cal, self-test)
//    Screens*.cpp    the 18 live screens
//    Widgets.cpp     drawing primitives (status bar, lists, bars, text wrap)
//    Format.cpp      number formatting + unit conversion
//
//  Everything is statically allocated; the only heap object of the UI is the
//  U8g2 instance created by Display::begin().
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include <U8g2lib.h>
#include "../core/Types.h"
#include "../core/Settings.h"
#include "../drivers/Encoder.h"
#include "Menu.h"

namespace mm {
namespace ui {

// ------------------------------------------------------------- geometry ----
static const int16_t W = 128, H = 64;
static const int16_t SB_H = 9;          // live-screen status bar (8 px + separator)
static const int16_t TITLE_H = 9;       // inverted title bar of menus and pages
static const int16_t ROW_H = 9;         // list row pitch
static const uint8_t LIST_ROWS = 5;     // list rows between title bar and footer
static const int16_t FOOTER_Y = 55;     // footer separator line (help text below)

// ---------------------------------------------------------------- fonts ----
// Only fonts confirmed present in U8g2 2.36.19 (see docs/architecture.md).
enum FontId : uint8_t {
  FONT_TINY = 0,   // u8g2_font_4x6_tr       axis labels, status bar digits
  FONT_SMALL,      // u8g2_font_5x7_tr       dense text, values, footers
  FONT_NORMAL,     // u8g2_font_6x10_tr      menu rows, labels
  FONT_BOLD,       // u8g2_font_7x13B_tr     titles, badges
  FONT_NUM16,      // u8g2_font_logisoso16_tn  big numbers (digits . - only)
  FONT_NUM22       // u8g2_font_logisoso22_tn  huge numbers
};
U8G2& gfx();
void setFont(uint8_t f);

// --------------------------------------------------------- live screens ----
// Screen 0 is the Dashboard (always available); every other screen has a
// view.* enable flag (screenView() maps ScreenId -> ViewId).  The carousel
// follows this order.  Diagnosis is in it only while Automatic Diagnostic runs.
enum ScreenId : uint8_t {
  SCR_DASH = 0, SCR_OVERVIEW, SCR_WAVE, SCR_SPECTRUM, SCR_PEAKS, SCR_ENVELOPE, SCR_ORDERS,
  SCR_BANDS, SCR_AXES, SCR_ISO, SCR_DIAG, SCR_ACOUSTIC, SCR_MICSPEC, SCR_WATERFALL,
  SCR_TREND, SCR_ENVIRON, SCR_LEVEL, SCR_SYSTEM, SCREEN_COUNT
};

// ---------------------------------------------------------------- pages ----
enum PageType : uint8_t {
  PG_MENU = 1, PG_ENUM, PG_NUMBER, PG_TEXT, PG_CONFIRM, PG_PROFILE,
  PG_INFO, PG_DIAG_LIST, PG_DIAG_DETAIL, PG_WIZARD
};
enum PageFlag : uint8_t { PF_ADVANCED = 0x01 };

struct Page {
  uint8_t type;         // PageType
  uint8_t flags;        // PageFlag bits
  uint8_t sel;          // selected row (visible index)
  uint8_t top;          // first visible row
  uint16_t arg;         // SettingId / InfoId / finding index / ActionId
  const Menu* menu;     // PG_MENU
};
static const uint8_t MAX_DEPTH = 8;

// Editors (only the top page can be an editor, so one instance of each suffices)
struct NumberEditor {
  uint16_t id;          // SettingId, or NO_SETTING for an action value prompt
  uint16_t action;      // ActionId run with the value (when id == NO_SETTING)
  float value, orig;    // display units
  float minV, maxV, step;
  uint8_t decimals;
  char label[22];
  char unit[8];
  const char* regUnit;  // registry unit (conversion back on confirm)
  const char* help;
  float lastStep;       // effective step of the last change (shown while turning fast)
  uint32_t lastChangeMs;
};
static const uint16_t NO_SETTING = 0xFFFF;

struct TextEditor {
  uint16_t id;
  char buf[MM_NAME_LEN];
  uint8_t len, cursor;  // insertion point 0..len
  int8_t wheel;         // index into the character wheel
};

struct ConfirmBox {
  uint16_t action;
  float value;
  uint8_t sel;          // 0 = Cancel, 1 = OK
};

// ------------------------------------------------------------- UI state ----
struct UiState {
  bool begun;
  // live screens
  uint8_t screen;                // ScreenId
  uint8_t opt[SCREEN_COUNT];     // per-screen option (source / axis / view)
  bool cursorOn;                 // cursor mode on a spectrum screen (main UI only)
  bool lowerPanel;               // drawing the TFT's lower panel (Ui.cpp renderLowerPanel)
  int8_t cursorSteps;            // Spectrum: peaks to jump on the next frame (+ right, - left)
  int16_t cursorX;               // plot column 0..W-1
  uint32_t cursorMs;             // last cursor interaction (auto-exit)
  // page stack (empty = live screens)
  Page stack[MAX_DEPTH];
  uint8_t depth;
  NumberEditor num;
  TextEditor text;
  ConfirmBox confirm;
  // overlays
  char toast[44];
  uint32_t toastUntil;
  bool toastOn;
  bool bannerOn;
  uint32_t bannerUntil;
  uint8_t bannerLevel;
  // tracking of App state
  uint8_t lastMode;
  uint8_t lastAlarm;
  uint32_t resultsSeq;           // incremented by onResults()
  // power saving
  uint32_t lastInputMs;
  bool dimmed, off;
  uint8_t swallow;               // SWALLOW_* after a wake-up input
  uint32_t swallowUntil;
  // render scheduler
  bool dirty;                    // something changed -> new frame wanted
  bool inputFrame;               // change caused by user input (shorter frame gap)
  uint32_t lastFrameMs;
  uint32_t nextTickMs;           // 1 s clock (status bar, uptime ...)
  uint32_t animAt;               // earliest animation deadline requested by the frame
  uint32_t selChangeMs;          // when the list selection changed (footer marquee)
};
extern UiState st;

// ----------------------------------------------------------- Ui.cpp core ----
Page* pagePush(uint8_t type);       // never fails (replaces the top when full)
void pagePop();
void pagePopAll();
Page* pageTop();                    // nullptr on live screens
void markDirty();
void requestAnim(uint32_t ms);      // redraw again within ms (marquee, blink, live data)
void toastMsg(const char* text, uint16_t ms = 1500);
void toastError(const char* fallback);  // g_state.lastError or fallback
void jumpToScreen(uint8_t id);
void selectionChanged();            // restarts the footer marquee
void deferUntilIdle(uint16_t action, float value);   // flash-writing action: run after the capture
void forceFullRedraw();             // next frame re-sends every row (wake, flip, invert)

// --------------------------------------------------------------- Menu.cpp ----
void menuOpen(const Menu* m, uint8_t flags);
void menuDraw(Page& p);
void menuInput(Page& p, const InputEvent& ev);
void runAction(uint16_t act, float value);       // after confirmation / value prompt
bool actionNeedsIdle(uint16_t act);              // flash writes: deferred until no capture runs
void settingValueText(uint16_t id, char* out, size_t n);
void activateSetting(uint16_t id);               // bool toggle or open the right editor
void settingChanged(uint16_t id);                // toast for reboot settings, apply display
const char* zeroText(uint16_t id);               // "Never"/"None" for settings where 0 means off
int displayDecimals(uint16_t id);                // decimals in the selected display unit
const char* actionLabel(uint16_t act);           // confirm-box question, e.g. "Factory reset?"
const char* actionWarning(uint16_t act);         // confirm-box consequence text (may be null)

// ------------------------------------------------------------ Editors.cpp ----
void enumOpen(uint16_t id);
void numberOpenSetting(uint16_t id);
void numberOpenValue(uint16_t action, const char* label, float minV, float maxV,
                     float step, float def, uint8_t decimals, const char* unit,
                     const char* help);
void textOpen(uint16_t id);
void confirmOpen(uint16_t action, float value);
void profileOpen();
void editorDraw(Page& p);
void editorInput(Page& p, const InputEvent& ev);
float accelSteps(int8_t delta, float spanSteps); // value acceleration, shared with wizards

// ---------------------------------------------------------- InfoPages.cpp ----
void infoOpen(uint16_t id);
void infoDraw(Page& p);
void infoInput(Page& p, const InputEvent& ev);

// ---------------------------------------------------------- DiagPages.cpp ----
void diagListOpen();
void diagDetailOpen(uint8_t findingIndex);
void diagDraw(Page& p);
void diagInput(Page& p, const InputEvent& ev);

// ------------------------------------------------------------ Wizards.cpp ----
bool isWizardMode(uint8_t mode);
void wizardTrack();                 // follows g_state.mode (opens / finishes wizards)
void wizardDraw(Page& p);
void wizardInput(Page& p, const InputEvent& ev);
bool wizardOpen();                  // a wizard page is on the stack

// ------------------------------------------------------------ Screens*.cpp ----
const char* screenTitle(uint8_t id);
bool screenEnabled(uint8_t id);     // in the carousel (view.* flag; Diagnosis: also Automatic Diagnostic on)
void screenDraw(uint8_t id);
void screenClick(uint8_t id);       // screen action (or cycle while in cursor mode)
bool screenHasCursor(uint8_t id);
void screenCursorEnter(uint8_t id);
void screenCursorMove(uint8_t id, int delta);
void screensOnResults();            // UI-owned snapshots (waveforms, waterfall)

} // namespace ui
} // namespace mm
