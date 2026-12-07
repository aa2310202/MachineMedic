// =============================================================================
//  MachineMedic - ScreensInternal.h  (private to src/ui/Screens*.cpp)
//  Shared helpers of the live screens: spectrum-to-column reduction (max
//  pooling, auto dB scale), plot drawing, and the UI-owned snapshots of the
//  last capture (waveforms, waterfall history) taken in screensOnResults().
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include "UiInternal.h"
#include "Widgets.h"
#include "Format.h"
#include "../analysis/SpectrumStore.h"

namespace mm {
namespace ui {

static const int16_t CDB_NONE = -32768;   // INT16_MIN: no data in a column
static const uint8_t COLS = 128;

// One spectrum reduced to plot columns.  Values are centi-dB (dB x 100) of the
// DISPLAY kind: acceleration (g), velocity (mm/s), envelope or sound pressure.
struct SpecCols {
  bool valid;
  bool logAxis;
  uint8_t n;               // columns
  uint8_t kind;            // SpecKind shown (SPEC_VEL is derived from SPEC_ACC)
  float df;                // bin spacing of the source
  float fLo, fHi;          // axis range (Hz)
  int16_t db[COLS];        // column maximum (CDB_NONE = empty)
  uint16_t bin[COLS];      // bin of that maximum (exact readouts / cursor)
  int16_t maxDb;
  uint8_t peakCol;
};
// Peak column of the spectrum plot drawn last (-1: none); the cursor starts
// there.  The columns themselves live on the stack while a frame is drawn.
extern int16_t g_peakCol;

bool buildCols(const SpectrumView& v, uint8_t kind, float fLo, float fHi, uint8_t ncols,
               bool logAxis, SpecCols& out);
int16_t freqToCol(const SpecCols& c, float hz);          // -1 if outside
float binFreq(const SpecCols& c, uint8_t col);           // frequency of the column's peak bin
// Auto scale: top of the plot rounded up to 5 dB.
int16_t autoTop(const SpecCols& c);
// Filled column plot (x, y, w = c.n, h); returns nothing.  rangeCdb = dB span x 100.
void drawCols(const SpecCols& c, int16_t x, int16_t y, int16_t h, int16_t topCdb, int16_t rangeCdb);
// Linear display value of the column peak (g, mm/s, Pa ...).
float colValue(const SpectrumView& v, const SpecCols& c, uint8_t col);
// Text "4.12 mm/s" / "62.3 dB" for a value of kind `kind`.
void fmtSpecValue(char* out, size_t n, float value, uint8_t kind, bool withUnit);

// Small inverted text strip at the bottom (cursor readouts).
void drawReadout(const char* s, bool inverted);
// Tick marks at harmonics k x f1 along the top of a plot.
void drawHarmonicTicks(const SpecCols& c, float f1, int16_t yTop, int16_t x0 = 0);
// Dotted cursor line + returns the column actually used (clamped).  x0 = x of column 0.
uint8_t drawCursor(const SpecCols& c, int16_t yTop, int16_t h, int16_t x0 = 0);
// Column of the peak `steps` peaks right (> 0) / left (< 0) of col (Spectrum
// cursor); col itself when there is none in that direction.
int16_t cursorToPeak(const SpecCols& c, int16_t col, int steps);

// ----------------------------------------------------- capture snapshots ---
enum WaveSrc : uint8_t { WS_ADXL_X = 0, WS_ADXL_Y, WS_ADXL_Z, WS_IMU, WS_XMIC, WS_PDM, WS_COUNT };
struct WaveSnap {
  bool valid;
  bool audio;              // peak in full-scale units instead of g
  float peak;              // max |x - mean| over the span (g or FS fraction)
  float spanS;             // seconds shown
  uint32_t captureId;
  int8_t mn[COLS], mx[COLS];   // per-column min / max scaled to +/-127 of peak
};
extern WaveSnap g_wave[WS_COUNT];
// Click order of the waveform sources: primary ADXL axis, the other two, IMU, mics.
uint8_t waveSourceAt(uint8_t pos);

static const uint8_t WF_ROWS = 32;       // history rows per source
enum WfSrc : uint8_t { WF_ACC = 0, WF_MIC = 1, WF_COUNT };
struct Waterfall {
  uint8_t rows[WF_ROWS][COLS / 8];         // 1-bit XBM rows, rows[head] = newest
  uint8_t head, count;
  int16_t refCdb;                          // slowly decaying reference level
  uint32_t lastId;
  uint8_t seq;                             // dither phase
};
extern Waterfall g_wf[WF_COUNT];

// Spectrum sources used by several screens
uint8_t primaryAxis();                     // ADXL radial axis shown by default
const VibrationResult& vib();              // ADXL result, or IMU when no ADXL
const AcousticResult* micResult(uint8_t pref);   // pref 0 = external first, 1 = onboard first
uint8_t micSlot(const AcousticResult* a, bool env);
bool waterfallSpectrum(uint8_t src, SpectrumView& v, float& fLo, float& fHi, bool& logAxis);

// Screen modules (ScreensVib.cpp / ScreensMisc.cpp)
void drawDashboard();
void drawOverview();
void drawWaveform();
void drawSpectrum();
void drawPeaks();
void drawEnvelope();
void drawOrders();
void drawBands();
void drawAxes();
void drawIso();
void drawDiagScreen();
void drawAcoustic();
void drawMicSpectrum();
void drawWaterfall();
void drawTrend();
void drawEnvironment();
void drawLevel();
void drawSystem();
void levelClick();
void noDataMessage(const char* what);   // centred "No data" hint in the content area

} // namespace ui
} // namespace mm
