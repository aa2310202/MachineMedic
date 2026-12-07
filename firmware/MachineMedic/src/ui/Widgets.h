// =============================================================================
//  MachineMedic - Widgets.h  (private to src/ui)
//  Drawing primitives shared by all screens and pages.  Coordinates are plain
//  int16_t and are clipped here, because U8g2 takes unsigned coordinates and a
//  negative value would wrap around instead of being clipped.
//  Text functions use the font selected with setFont() and take the BASELINE y.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include "UiInternal.h"
#include "../app/Hardware.h"    // g_display (tint)

namespace mm {
namespace ui {

static const uint8_t WRAP_CAP = 40;     // max characters per wrapped line

// ------------------------------------------------------------------- text ---
int16_t textWidth(const char* s);
void text(int16_t x, int16_t y, const char* s);
void textRight(int16_t xRight, int16_t y, const char* s);      // ends at xRight (exclusive)
void textCenter(int16_t cx, int16_t y, const char* s);
int16_t textFit(int16_t x, int16_t y, int16_t maxW, const char* s);   // truncates with ".."
void fitCopy(char* out, size_t n, const char* s, int16_t maxW);       // truncated copy
uint8_t wrapText(const char* s, int16_t maxW, char (*lines)[WRAP_CAP], uint8_t maxLines);

// ----------------------------------------------------------------- colour ---
// TFT only (the OLED ignores it): lit pixels in the rectangle take the colour.
// Colours: RGB_* in drivers/Display.h.  Severity / ISO zone / health colours:
inline void tint(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t rgb565) { g_display.tint(x, y, w, h, rgb565); }
uint16_t severityColor(uint8_t sev);                   // INFO grey .. ALARM red
uint16_t zoneColor(uint8_t isoZone);                   // A green, B lime, C orange, D red
uint16_t healthColor(float health);                    // 0..100

// ------------------------------------------------------------- primitives ---
void hline(int16_t x, int16_t y, int16_t w);
void vline(int16_t x, int16_t y, int16_t h);
void box(int16_t x, int16_t y, int16_t w, int16_t h);
void frame(int16_t x, int16_t y, int16_t w, int16_t h);
void clearBox(int16_t x, int16_t y, int16_t w, int16_t h);      // draw colour 0
void invertBox(int16_t x, int16_t y, int16_t w, int16_t h);     // XOR
void dottedH(int16_t x, int16_t y, int16_t w, uint8_t gap = 2);
void dottedV(int16_t x, int16_t y, int16_t h, uint8_t gap = 2);
void pixel(int16_t x, int16_t y);
void line(int16_t x0, int16_t y0, int16_t x1, int16_t y1);
void icon(int16_t x, int16_t y, uint8_t w, uint8_t h, const uint8_t* bits);
// Full-width 1-bit rows (XBM order, 16 bytes per row) ORed straight into the
// frame buffer: ~10x faster than drawXBM for the 4 Kpixel waterfall.
void blitRows(int16_t y, const uint8_t* rows, uint8_t nRows);

// ------------------------------------------------------------- composites ---
void drawStatusBar(const char* title);                 // top 8 px of live screens (TFT lower
                                                       // panel: a header bar with the title)
void drawTitleBar(const char* title, const char* right);   // inverted bar of pages
void drawFooter(const char* help);                     // separator + (scrolling) help line
void drawScrollbar(int16_t x, int16_t y, int16_t h, uint16_t total, uint16_t first, uint16_t visible);
void drawProgress(int16_t x, int16_t y, int16_t w, int16_t h, float frac);
void drawHBar(int16_t x, int16_t y, int16_t w, int16_t h, float frac);    // filled from the left
int16_t drawBadge(int16_t x, int16_t yBase, const char* s);    // inverted small-font tag, returns width
int16_t drawSeverity(int16_t x, int16_t yBase, uint8_t severity);   // "OK"/"WATCH"/"WARN"/"ALARM"
void drawDegree(int16_t x, int16_t yTop);              // small ring used as the degree sign
void drawRadio(int16_t cx, int16_t cy, bool on);
void drawCenterMessage(const char* line1, const char* line2);   // inside the content area
void drawToastBox(const char* s);
void drawAlarmBanner(uint8_t level);
void drawGear(int16_t cx, int16_t cy, int16_t r);      // splash logo
void drawSpinner(int16_t cx, int16_t cy);              // animated busy indicator

const char* severityShort(uint8_t sev);                // "INFO" "WATCH" "WARN" "ALARM"
const char* sensorShortName(uint8_t sensor);           // "ADXL" "IMU" "PDM" "MIC" "ENV" "BATT"

// ---------------------------------------------------------- record state ---
// What Record does with each analysis sensor: the Record page rows and the
// Dashboard chips show the same states.
enum RecState : uint8_t {
  RS_OFF = 0,     // switched off (Record page click / Sensors menu)
  RS_MISSING,     // switched on but not detected at boot (wiring)
  RS_NOPLUG,      // external mic: the module is not detected (AO level, Mic detect on)
  RS_WAIT,        // external mic: just connected, settling (~1 s)
  RS_READY,       // will be recorded when recording starts
  RS_REC          // being recorded now
};
extern const uint8_t kRecordSensors[4];                // ADXL, IMU, ext mic, onboard mic
bool recordingNow();                                   // recording, measuring or streaming
uint8_t sensorRecState(uint8_t sensor);                // RecState
const char* recStateText(uint8_t state);               // "Off" "Missing" "No mic" "Wait" "On" "REC"
const char* sensorChipName(uint8_t sensor);            // "ACC" "IMU" "MIC" "PDM"
uint16_t sensorEnableSetting(uint8_t sensor);          // SID_*_EN, or NO_SETTING
// Chips of kRecordSensors from x (baseline yBase, 7 px tall): filled = being
// recorded, outlined = ready, struck through = not recorded.  Returns the x
// after the last chip.
int16_t drawSensorStrip(int16_t x, int16_t yBase);

} // namespace ui
} // namespace mm
