// =============================================================================
//  MachineMedic - Screens.cpp
//  Live-screen registry (titles, enable flags, click / cursor behaviour),
//  the spectrum-to-column reduction shared by all spectrum plots, and the
//  UI-owned snapshots of each capture (waveforms, waterfall history).
//
//  Spectrum plots: the stored spectrum (int16 centi-dB per bin, up to 4097
//  bins) is max-pooled into 128 columns, so a narrow peak is never lost
//  between pixels; the column remembers which bin won, so readouts and the
//  cursor report exact bin frequencies and amplitudes.  The Spectrum cursor
//  jumps from peak column to peak column (cursorToPeak); Envelope and Mic
//  spectrum move it column by column.  Velocity is derived
//  from acceleration per bin in the dB domain (+20log10(9806.65/(2 pi f))),
//  using a polynomial log2 so a 4096-bin spectrum reduces in well under 1 ms.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "ScreensInternal.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "../app/App.h"
#include "../app/Acquisition.h"

namespace mm {
namespace ui {

int16_t g_peakCol = -1;
WaveSnap g_wave[WS_COUNT];
Waterfall g_wf[WF_COUNT];

namespace {

const float PI_F = 3.14159265f;
const float VEL_PER_G_HZ = 9806.65f / (2.0f * PI_F);  // mm/s = g * this / f
const float WAVE_SPAN_S = 0.32f;                       // time shown on the waveform screen
const int16_t WF_RANGE_CDB = 4000;                     // 40 dB of waterfall dynamics

// log2(x) for x > 0: exponent from the float bits plus a cubic fit of the
// mantissa on [1, 2) (max error 7e-4, i.e. 0.004 dB in a spectrum).
inline float fastLog2(float x) {
  uint32_t i;
  memcpy(&i, &x, sizeof i);
  const int e = (int)((i >> 23) & 0xFF) - 127;
  i = (i & 0x007FFFFFu) | 0x3F800000u;
  float m;
  memcpy(&m, &i, sizeof m);
  return (float)e + ((0.15545977f * m - 1.0393462f) * m + 3.0296466f) * m - 2.1450405f;
}

inline int16_t clampCdb(float v) {
  if (v > 32767.0f) return 32767;
  if (v < -32767.0f) return -32767;
  return (int16_t)lroundf(v);
}

// Bayer 4x4 ordered-dither thresholds (0..15).
const uint8_t kBayer[4][4] = { { 0, 8, 2, 10 }, { 12, 4, 14, 6 }, { 3, 11, 1, 9 }, { 15, 7, 13, 5 } };

void snapWave(WaveSnap& w, const int16_t* data, uint32_t frames, uint8_t stride, uint8_t ch,
              float fs, float scale, bool audio, uint32_t id) {
  w.valid = false;
  if (!data || frames < 16 || !(fs > 0.0f)) return;
  uint32_t span = (uint32_t)(fs * WAVE_SPAN_S);
  if (span < COLS) span = COLS;
  if (span > frames) span = frames;
  int32_t sum = 0;
  for (uint32_t i = 0; i < span; ++i) sum += data[i * stride + ch];
  const float mean = (float)sum / (float)span;
  float pk = 0.0f;
  for (uint32_t i = 0; i < span; ++i) {
    const float a = fabsf((float)data[i * stride + ch] - mean);
    if (a > pk) pk = a;
  }
  if (pk < 1.0f) pk = 1.0f;
  const float k = 127.0f / pk;
  for (uint8_t c = 0; c < COLS; ++c) {
    uint32_t i0 = (uint32_t)c * span / COLS, i1 = (uint32_t)(c + 1) * span / COLS;
    if (i1 <= i0) i1 = i0 + 1;
    float lo = 1e9f, hi = -1e9f;
    for (uint32_t i = i0; i < i1 && i < span; ++i) {
      const float v = ((float)data[i * stride + ch] - mean) * k;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    w.mn[c] = (int8_t)lroundf(lo < -127.0f ? -127.0f : lo);
    w.mx[c] = (int8_t)lroundf(hi > 127.0f ? 127.0f : hi);
  }
  w.peak = pk * scale;
  w.spanS = (float)span / fs;
  w.audio = audio;
  w.captureId = id;
  w.valid = true;
}

void addWaterfallRow(uint8_t src) {
  SpectrumView v;
  float fLo, fHi;
  bool logAxis;
  Waterfall& wf = g_wf[src];
  if (!waterfallSpectrum(src, v, fLo, fHi, logAxis) || v.captureId == wf.lastId) return;
  SpecCols c;
  if (!buildCols(v, src == WF_ACC ? (uint8_t)SPEC_ACC : (uint8_t)SPEC_AUDIO, fLo, fHi, COLS, logAxis, c)) return;
  wf.lastId = v.captureId;
  // Reference follows the loudest column, decaying 1 dB per row, so the
  // picture keeps its contrast without jumping on every capture.
  if (!wf.count || c.maxDb > wf.refCdb) wf.refCdb = c.maxDb;
  else wf.refCdb = (int16_t)(wf.refCdb - 100);
  const int32_t floorDb = wf.refCdb - WF_RANGE_CDB;
  wf.head = (uint8_t)((wf.head + WF_ROWS - 1) % WF_ROWS);
  uint8_t* row = wf.rows[wf.head];
  memset(row, 0, COLS / 8);
  const uint8_t phase = (uint8_t)(wf.seq++ & 3);
  for (uint8_t x = 0; x < COLS; ++x) {
    if (c.db[x] == CDB_NONE) continue;
    const int32_t lvl = ((int32_t)c.db[x] - floorDb) * 16 / WF_RANGE_CDB;   // 0..16
    if (lvl > (int32_t)kBayer[phase][x & 3]) row[x >> 3] |= (uint8_t)(1u << (x & 7));
  }
  if (wf.count < WF_ROWS) ++wf.count;
}

} // namespace

// ----------------------------------------------------- spectrum columns ---
bool buildCols(const SpectrumView& v, uint8_t kind, float fLo, float fHi, uint8_t ncols,
               bool logAxis, SpecCols& c) {
  c.valid = false;
  c.n = ncols;
  c.kind = kind;
  c.logAxis = logAxis;
  c.maxDb = CDB_NONE;
  c.peakCol = 0;
  if (!v.valid || !v.cdb || v.nbins < 4 || !(v.df > 0.0f) || ncols == 0 || ncols > COLS) return false;
  const float fNyq = (float)(v.nbins - 1) * v.df;
  if (!(fHi > 0.0f) || fHi > fNyq) fHi = fNyq;
  if (fLo < 0.0f) fLo = 0.0f;
  if (logAxis && fLo < v.df) fLo = v.df;
  if (!(fHi > fLo)) return false;
  c.df = v.df;
  c.fLo = fLo;
  c.fHi = fHi;
  const bool vel = kind == SPEC_VEL && v.kind == SPEC_ACC;
  const float velOff = vel ? 2000.0f * log10f(VEL_PER_G_HZ / v.df) : 0.0f;
  int32_t kMin = 1;                                    // never the DC bin
  if (vel) {                                           // 1/f integration blows up noise below the band
    float fmin = g_settings.velLoHz;
    if (fmin < 2.0f) fmin = 2.0f;
    const int32_t k = (int32_t)ceilf(fmin / v.df);
    if (k > kMin) kMin = k;
  }
  const int32_t kMax = (int32_t)v.nbins - 1;
  const float ratio = logAxis ? powf(fHi / fLo, 1.0f / (float)ncols) : 1.0f;
  const float step = (fHi - fLo) / (float)ncols;
  float fa = fLo;
  for (uint8_t col = 0; col < ncols; ++col) {
    const float fb = logAxis ? fa * ratio : fLo + (float)(col + 1) * step;
    int32_t k0 = (int32_t)ceilf(fa / v.df);
    int32_t k1 = (int32_t)ceilf(fb / v.df) - 1;
    if (k1 < k0) k0 = k1 = (int32_t)lroundf(0.5f * (fa + fb) / v.df);   // column narrower than a bin
    fa = fb;
    if (k0 < kMin) k0 = kMin;
    if (k1 > kMax) k1 = kMax;
    int16_t best = CDB_NONE;
    uint16_t bestK = 0;
    for (int32_t k = k0; k <= k1; ++k) {
      const int16_t d = v.cdb[k];
      if (d == CDB_NONE) continue;
      const int16_t val = vel ? clampCdb((float)d + velOff - 602.05999f * fastLog2((float)k)) : d;
      if (best == CDB_NONE || val > best) { best = val; bestK = (uint16_t)k; }
    }
    c.db[col] = best;
    c.bin[col] = bestK;
    if (best != CDB_NONE && (c.maxDb == CDB_NONE || best > c.maxDb)) { c.maxDb = best; c.peakCol = col; }
  }
  c.valid = c.maxDb != CDB_NONE;
  return c.valid;
}

int16_t freqToCol(const SpecCols& c, float hz) {
  if (!c.valid || !(hz >= c.fLo) || !(hz <= c.fHi)) return -1;
  float x;
  if (c.logAxis) x = logf(hz / c.fLo) / logf(c.fHi / c.fLo) * (float)c.n;
  else x = (hz - c.fLo) / (c.fHi - c.fLo) * (float)c.n;
  int16_t col = (int16_t)x;
  if (col >= c.n) col = (int16_t)(c.n - 1);
  return col < 0 ? (int16_t)-1 : col;
}

float binFreq(const SpecCols& c, uint8_t col) {
  return col < c.n ? (float)c.bin[col] * c.df : NAN;
}

int16_t autoTop(const SpecCols& c) {
  if (!c.valid) return 0;
  const float t = ceilf((float)c.maxDb / 500.0f) * 500.0f;
  return clampCdb(t);
}

void drawCols(const SpecCols& c, int16_t x, int16_t y, int16_t h, int16_t top, int16_t range) {
  if (!c.valid || range <= 0) return;
  for (uint8_t col = 0; col < c.n; ++col) {
    if (c.db[col] == CDB_NONE) continue;
    int32_t yy = y + ((int32_t)top - c.db[col]) * h / range;
    if (yy < y) yy = y;
    if (yy > y + h - 1) yy = y + h - 1;
    vline(x + col, (int16_t)yy, (int16_t)(y + h - yy));
  }
  tint(x, y, c.n, h, RGB_CYAN);
}

float colValue(const SpectrumView& v, const SpecCols& c, uint8_t col) {
  if (!c.valid || col >= c.n || c.db[col] == CDB_NONE) return NAN;
  return SpectrumStore::valueAt(v, c.bin[col], c.kind);
}

void fmtSpecValue(char* out, size_t n, float value, uint8_t kind, bool withUnit) {
  switch (kind) {
    case SPEC_VEL: fmtVel(out, n, value, withUnit); break;
    case SPEC_AUDIO: {
      const float db = value > 0.0f ? 20.0f * log10f(value / 20e-6f) : NAN;
      char t[12];
      fmtFixed(t, sizeof t, db, 1);
      snprintf(out, n, withUnit ? "%s dB" : "%s", t);
      break;
    }
    default: fmtAcc(out, n, value, withUnit); break;
  }
}

void drawReadout(const char* s, bool inverted) {
  U8G2& g = gfx();
  setFont(FONT_SMALL);
  char t[40];
  fitCopy(t, sizeof t, s, W - 3);
  if (inverted) {
    box(0, 56, W, 8);
    g.setDrawColor(0);
    text(2, 63, t);
    g.setDrawColor(1);
    tint(0, 56, W, 8, RGB_AMBER);                    // cursor readout
  } else {
    text(0, 63, t);
  }
}

void drawHarmonicTicks(const SpecCols& c, float f1, int16_t yTop, int16_t x0) {
  if (!c.valid || !(f1 > 0.0f)) return;
  int16_t first = -1;
  for (uint8_t k = 1; k <= 20; ++k) {
    const int16_t col = freqToCol(c, f1 * k);
    if (col < 0) { if (f1 * k > c.fHi) break; continue; }
    vline(x0 + col, yTop, k == 1 ? 4 : 2);
    if (first < 0) first = x0 + col;
  }
  if (first >= 0) {
    setFont(FONT_TINY);
    const int16_t x = first + 2 + 8 <= W ? first + 2 : first - 10;
    text(x, yTop + 5, "1X");
  }
}

uint8_t drawCursor(const SpecCols& c, int16_t yTop, int16_t h, int16_t x0) {
  int16_t col = st.cursorX;
  if (col < 0) col = 0;
  if (col >= c.n) col = (int16_t)(c.n - 1);
  st.cursorX = col;                                  // narrower plots: keep the knob responsive at the edge
  const int16_t x = x0 + col;
  dottedV(x, yTop, h, 2);
  pixel(x - 1, yTop);
  pixel(x + 1, yTop);
  tint(x - 1, yTop, 3, h, RGB_AMBER);
  return (uint8_t)col;
}

// ------------------------------------------------------- data sources ---
uint8_t waveSourceAt(uint8_t pos) {
  const uint8_t p = primaryAxis();
  if (pos == 0) return (uint8_t)(WS_ADXL_X + p);
  if (pos <= 2) {                                   // the two other ADXL axes in X, Y, Z order
    uint8_t k = 0;
    for (uint8_t a = 0; a < 3; ++a) {
      if (a == p) continue;
      if (++k == pos) return (uint8_t)(WS_ADXL_X + a);
    }
  }
  return pos < WS_COUNT ? pos : (uint8_t)WS_PDM;
}

uint8_t primaryAxis() {
  const uint8_t a = g_state.adxl.valid ? g_state.adxl.primaryAxis : (uint8_t)AXIS_Z;
  return a <= AXIS_Z ? a : (uint8_t)AXIS_Z;
}

const VibrationResult& vib() {
  return (g_state.adxl.valid || !g_state.imu.valid) ? g_state.adxl : g_state.imu;
}

const AcousticResult* micResult(uint8_t pref) {
  const AcousticResult* a = pref ? &g_state.pdm : &g_state.xmic;
  const AcousticResult* b = pref ? &g_state.xmic : &g_state.pdm;
  if (a->valid) return a;
  if (b->valid) return b;
  return nullptr;
}

uint8_t micSlot(const AcousticResult* a, bool env) {
  if (!a) return SLOT_INVALID;
  if (a->source == SENSOR_XMIC) return env ? (uint8_t)SLOT_XMIC_ENV : (uint8_t)SLOT_XMIC;
  return env ? (uint8_t)SLOT_PDM_ENV : (uint8_t)SLOT_PDM;
}

bool waterfallSpectrum(uint8_t src, SpectrumView& v, float& fLo, float& fHi, bool& logAxis) {
  if (src == WF_ACC) {
    const VibrationResult& r = vib();
    const uint8_t base = r.source == SENSOR_IMU ? (uint8_t)SLOT_IMU_X : (uint8_t)SLOT_ADXL_X;
    v = g_spectra.view((uint8_t)(base + primaryAxis()));
    fLo = 0.0f;
    fHi = r.valid && r.fmaxHz > 0.0f ? r.fmaxHz : (float)v.nbins * v.df / 1.28f;
    logAxis = false;
  } else {
    const AcousticResult* a = micResult(0);
    if (!a) return false;
    v = g_spectra.view(micSlot(a, false));
    fLo = 50.0f;
    fHi = 16000.0f;
    logAxis = true;
  }
  return v.valid;
}

void noDataMessage(const char* what) {
  setFont(FONT_NORMAL);
  textCenter(W / 2, 30, "No data yet");
  if (what) {
    setFont(FONT_SMALL);
    char lines[3][WRAP_CAP];
    const uint8_t n = wrapText(what, W - 6, lines, 3);
    for (uint8_t i = 0; i < n; ++i) textCenter(W / 2, 42 + 8 * i, lines[i]);
  }
}

// ------------------------------------------------------------- registry ---
const char* screenTitle(uint8_t id) {
  static const char* const t[SCREEN_COUNT] = {
    "Dashboard", "Overview", "Waveform", "Spectrum", "Peaks", "Envelope", "Orders", "Bands", "Axes",
    "ISO 10816", "Diagnosis", "Acoustic", "Mic spectrum", "Waterfall", "Trend", "Environment", "Level", "System"
  };
  return id < SCREEN_COUNT ? t[id] : "?";
}

bool screenEnabled(uint8_t id) {
  // view.* flag (ViewId) of each screen; the Dashboard has none
  static const uint8_t kView[SCREEN_COUNT] = {
    VIEW_COUNT, VIEW_OVERVIEW, VIEW_WAVE, VIEW_SPECTRUM, VIEW_PEAKS, VIEW_ENVELOPE, VIEW_ORDERS, VIEW_BANDS,
    VIEW_AXES, VIEW_ISO, VIEW_DIAG, VIEW_ACOUSTIC, VIEW_MICSPEC, VIEW_WATERFALL, VIEW_TREND, VIEW_ENVIRON,
    VIEW_LEVEL, VIEW_SYSTEM
  };
  if (id == SCR_DASH) return true;
  if (id >= SCREEN_COUNT) return false;
  if (id == SCR_DIAG && !g_state.autoDiag) return false;   // findings only while Automatic Diagnostic runs
  return settingsViewOn(g_settings, kView[id]);
}

void screenDraw(uint8_t id) {
  switch (id) {
    case SCR_OVERVIEW: drawOverview(); break;
    case SCR_WAVE: drawWaveform(); break;
    case SCR_SPECTRUM: drawSpectrum(); break;
    case SCR_PEAKS: drawPeaks(); break;
    case SCR_ENVELOPE: drawEnvelope(); break;
    case SCR_ORDERS: drawOrders(); break;
    case SCR_BANDS: drawBands(); break;
    case SCR_AXES: drawAxes(); break;
    case SCR_ISO: drawIso(); break;
    case SCR_DIAG: drawDiagScreen(); break;
    case SCR_ACOUSTIC: drawAcoustic(); break;
    case SCR_MICSPEC: drawMicSpectrum(); break;
    case SCR_WATERFALL: drawWaterfall(); break;
    case SCR_TREND: drawTrend(); break;
    case SCR_ENVIRON: drawEnvironment(); break;
    case SCR_LEVEL: drawLevel(); break;
    case SCR_SYSTEM: drawSystem(); break;
    default: drawDashboard(); break;
  }
}

void screenClick(uint8_t id) {
  uint8_t& o = st.opt[id < SCREEN_COUNT ? id : 0];
  switch (id) {
    case SCR_DASH: menuOpen(&kRecordMenu, 0); break;      // Record page: start / stop, sensors
    case SCR_DIAG: diagListOpen(); break;
    case SCR_OVERVIEW: case SCR_ISO: o = (uint8_t)((o + 1) % 4); break;
    case SCR_WAVE:
      for (uint8_t i = 0; i < WS_COUNT; ++i) {           // next source that has data
        o = (uint8_t)((o + 1) % WS_COUNT);
        if (g_wave[waveSourceAt(o)].valid) break;
      }
      break;
    case SCR_SPECTRUM: o = (uint8_t)((o + 1) % 6); break;
    case SCR_ORDERS: case SCR_PEAKS: o = (uint8_t)((o + 1) % 3); break;   // next axis
    case SCR_BANDS: o = (uint8_t)((o + 1) % 6); break;                      // axis x (bars, band peaks)
    case SCR_ENVELOPE: case SCR_AXES: case SCR_ACOUSTIC: case SCR_MICSPEC:
    case SCR_WATERFALL: case SCR_TREND:
      o ^= 1;
      break;
    case SCR_ENVIRON: infoOpen(INFO_ENV); break;
    case SCR_LEVEL: levelClick(); break;
    case SCR_SYSTEM: infoOpen(INFO_ABOUT); break;
    default: break;
  }
  markDirty();
}

bool screenHasCursor(uint8_t id) {
  return id == SCR_SPECTRUM || id == SCR_ENVELOPE || id == SCR_MICSPEC;
}

void screenCursorEnter(uint8_t) {
  // Start on the highest peak of the plot that was drawn last.
  st.cursorX = g_peakCol >= 0 ? g_peakCol : (int16_t)(COLS / 2);
  st.cursorSteps = 0;
  markDirty();
}

void screenCursorMove(uint8_t id, int delta) {
  if (id == SCR_SPECTRUM) {
    // Spectrum: the cursor jumps from peak to peak.  The columns only exist
    // while a frame is drawn, so drawSpectrum() takes these steps.
    int s = st.cursorSteps + delta;
    if (s > 32) s = 32;
    if (s < -32) s = -32;
    st.cursorSteps = (int8_t)s;
    markDirty();
    return;
  }
  int x = st.cursorX + delta;
  if (x < 0) x = 0;
  if (x > COLS - 1) x = COLS - 1;
  st.cursorX = (int16_t)x;
  markDirty();
}

int16_t cursorToPeak(const SpecCols& c, int16_t col, int steps) {
  // A peak column is a local maximum that stands out of its neighbourhood:
  // at least 6 dB above the lowest column within +/-4 (a line, not the
  // ragged noise floor).  Steps move to the next one to the right (> 0) or
  // left (< 0); at the end it stays.
  auto isPeak = [&](int16_t k) {
    if (k < 0 || k >= c.n || c.db[k] == CDB_NONE) return false;
    const int16_t v = c.db[k];
    if (k > 0 && c.db[k - 1] != CDB_NONE && c.db[k - 1] > v) return false;
    if (k + 1 < c.n && c.db[k + 1] != CDB_NONE && c.db[k + 1] >= v) return false;
    int16_t lo = v;
    for (int16_t j = (int16_t)(k - 4); j <= k + 4; ++j)
      if (j >= 0 && j < c.n && c.db[j] != CDB_NONE && c.db[j] < lo) lo = c.db[j];
    return (int32_t)v - lo >= 600;                     // 6 dB in centi-dB
  };
  if (col < 0) col = 0;
  if (col >= c.n) col = (int16_t)(c.n - 1);
  for (; steps > 0; --steps) {
    int16_t k = (int16_t)(col + 1);
    while (k < c.n && !isPeak(k)) ++k;
    if (k >= c.n) break;
    col = k;
  }
  for (; steps < 0; ++steps) {
    int16_t k = (int16_t)(col - 1);
    while (k >= 0 && !isPeak(k)) --k;
    if (k < 0) break;
    col = k;
  }
  return col;
}

void screensOnResults() {
  if (g_state.hold) return;                  // HOLD freezes the UI's own snapshots too
  const CaptureData& d = g_acq.data();
  const uint32_t id = d.captureId;
  if ((d.sensorsMask & sensorBit(SENSOR_ADXL)) && d.adxl) {
    for (uint8_t a = 0; a < 3; ++a)
      snapWave(g_wave[WS_ADXL_X + a], d.adxl, d.adxlN, 3, a, d.adxlFs,
               d.adxlLsbG * g_settings.cal.adxlGain[a], false, id);
  }
  if ((d.sensorsMask & sensorBit(SENSOR_IMU)) && d.imu)
    snapWave(g_wave[WS_IMU], d.imu, d.imuN, 3, AXIS_Z, d.imuFs, d.imuLsbG, false, id);
  if ((d.sensorsMask & sensorBit(SENSOR_XMIC)) && d.xmic)
    snapWave(g_wave[WS_XMIC], d.xmic, d.xmicN, 1, 0, d.xmicFs, 1.0f / 32768.0f, true, id);
  if ((d.sensorsMask & sensorBit(SENSOR_PDM)) && d.pdm)
    snapWave(g_wave[WS_PDM], d.pdm, d.pdmN, 1, 0, d.pdmFs, 1.0f / 32768.0f, true, id);
  addWaterfallRow(WF_ACC);
  addWaterfallRow(WF_MIC);
}

} // namespace ui
} // namespace mm
