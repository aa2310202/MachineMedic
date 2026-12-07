// =============================================================================
//  MachineMedic - ScreensVib.cpp
//  Vibration live screens: Dashboard, Overview, Waveform, Spectrum, Peaks,
//  Envelope, Orders, Bands (six-band method), Axes and the ISO 10816 gauge.
//  Layout: status bar on rows 0-8, content from y = 10, readout line at the
//  bottom (baseline 63).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "ScreensInternal.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "../app/App.h"
#include "../analysis/Iso.h"
#include "../analysis/Bearings.h"
#include "../analysis/Diagnosis.h"

namespace mm {
namespace ui {

namespace {

const char kAxisChar[3] = { 'X', 'Y', 'Z' };

float speedHz() {
  const VibrationResult& r = vib();
  return (r.valid && r.speed.hz > 0.0f) ? r.speed.hz : NAN;
}

// Zone boundaries of the active ISO class as gauge positions 0..1.
void isoMarks(float out[3]) {
  float ab, bc, cd;
  const uint8_t cls = activeProfile().isoClass;
  isoLimits(cls, ab, bc, cd);
  out[0] = isoGaugePosition(ab, cls);
  out[1] = isoGaugePosition(bc, cls);
  out[2] = isoGaugePosition(cd, cls);
}

// Horizontal ISO "thermometer": filled up to the value, zone boundaries as
// ticks that stick out above and below (inverted where they cross the fill).
void drawIsoBar(int16_t x, int16_t y, int16_t w, float vel) {
  float m[3];
  isoMarks(m);
  frame(x, y, w, 5);
  // zone D region dotted
  const int16_t dx = x + (int16_t)lroundf(m[2] * (w - 1));
  for (int16_t i = dx + 2; i < x + w - 1; i += 2) pixel(i, y + 2);
  if (!isnan(vel)) {
    const float pos = isoGaugePosition(vel, activeProfile().isoClass);
    const int16_t px = x + (int16_t)lroundf((pos > 1.0f ? 1.0f : pos) * (w - 1));
    if (px > x + 1) box(x + 1, y + 1, px - x - 1, 3);
    if (px > x + 1) tint(x + 1, y + 1, px - x - 1, 3, zoneColor(isoZone(vel, activeProfile().isoClass)));
  }
  U8G2& g = gfx();
  for (uint8_t i = 0; i < 3; ++i) {
    const int16_t bx = x + (int16_t)lroundf(m[i] * (w - 1));
    vline(bx, y - 1, 1);
    vline(bx, y + 5, 1);
    g.setDrawColor(2);
    vline(bx, y + 1, 3);
    g.setDrawColor(1);
  }
}

const char* kindShort(uint8_t opt) { return opt < 3 ? "acc" : "vel"; }

uint8_t specAxis(uint8_t opt) {
  // option 0/3 = primary axis, then the other two in X, Y, Z order (0-2 acc, 3-5 vel)
  const uint8_t p = primaryAxis();
  const uint8_t i = opt % 3;
  if (i == 0) return p;
  uint8_t k = 0;
  for (uint8_t a = 0; a < 3; ++a) {
    if (a == p) continue;
    if (++k == i) return a;
  }
  return p;
}

} // namespace

// ============================================================ Dashboard ===
// The measurement at a glance: overall velocity + ISO zone (a reference, not
// a diagnosis), acceleration RMS / peak, crest, kurtosis and the strongest
// velocity peak of the primary axis.  While Automatic Diagnostic runs, the
// health score (top right) and the top finding (instead of the peak) join in.
void drawDashboard() {
  drawStatusBar(activeProfile().name[0] ? activeProfile().name : "Dashboard");
  const DiagnosisResult& d = g_state.diag;
  const VibrationResult& v = vib();
  const bool autoDiag = g_state.autoDiag;
  char t[40], a[16], b[16];

  // Velocity RMS + ISO zone
  setFont(FONT_TINY);
  text(1, 15, "VELOCITY RMS");
  if (autoDiag) {                                  // health score of the last diagnosis
    setFont(FONT_SMALL);
    if (d.valid) snprintf(t, sizeof t, "HEALTH %u", (unsigned)d.health);
    else snprintf(t, sizeof t, "HEALTH --");
    textRight(W - 1, 16, t);
    if (d.valid) tint(W - 1 - textWidth(t), 9, textWidth(t), 8, healthColor((float)d.health));
  }
  setFont(FONT_NUM16);
  fmtVel(t, sizeof t, v.valid ? v.overallVel : NAN, false);
  text(1, 33, t);
  const int16_t vw = textWidth(t);
  setFont(FONT_SMALL);
  text(1 + vw + 3, 33, velUnit());
  int16_t zx = 1 + vw + 3 + textWidth(velUnit()) + 6;
  if (zx < 66) zx = 66;
  if (v.valid && v.isoZone <= ZONE_D) {
    const int16_t bw = drawBadge(zx, 33, isoZoneName(v.isoZone));
    tint(zx, 26, bw, 9, zoneColor(v.isoZone));
    setFont(FONT_SMALL);
    textFit(zx + bw + 3, 33, W - (zx + bw + 3), isoZoneMeaning(v.isoZone));
  } else {
    setFont(FONT_SMALL);
    text(zx, 33, "ISO -");
  }

  // Acceleration, crest factor, kurtosis (primary axis)
  const AxisFeatures* f = v.valid ? &v.axis[v.primaryAxis <= AXIS_Z ? v.primaryAxis : (uint8_t)AXIS_Z] : nullptr;
  setFont(FONT_SMALL);
  snprintf(t, sizeof t, "acc %s  pk %s", fmtAcc(a, sizeof a, f ? f->accRms : NAN, true),
           fmtAcc(b, sizeof b, f ? f->accPeak : NAN, true));
  if (textWidth(t) > W - 2)                        // m/s2: one unit for both values
    snprintf(t, sizeof t, "acc %s  pk %s", fmtAcc(a, sizeof a, f ? f->accRms : NAN, false),
             fmtAcc(b, sizeof b, f ? f->accPeak : NAN, true));
  text(1, 41, t);
  snprintf(t, sizeof t, "crest %s  kurt %s", fmtFixed(a, sizeof a, f ? f->crest : NAN, 1),
           fmtFixed(b, sizeof b, f ? f->kurtosis : NAN, 1));
  text(1, 48, t);

  // Strongest peak, or (Automatic Diagnostic) the top finding
  const bool rec = recordingNow();
  if (!v.valid && !(autoDiag && d.valid)) {
    text(1, 56, rec ? "Waiting for results" : "Click to record");
  } else if (!autoDiag) {
    if (v.valid && (v.clipped || v.overrun)) {     // the values above are not to be trusted
      text(1, 56, v.clipped ? "CLIPPED: raise range" : "FIFO overrun: data lost");
      tint(0, 49, W, 8, RGB_AMBER);
    } else if (f && f->peakCount) {
      snprintf(t, sizeof t, "peak %s %s", fmtFreq(a, sizeof a, f->peaks[0].freqHz, speedHz(), true),
               fmtVel(b, sizeof b, f->peaks[0].amp, true));
      textFit(1, 56, W - 2, t);
    } else {
      text(1, 56, "peak --");
    }
  } else if (!d.valid) {
    text(1, 56, "Diagnosis: waiting");
  } else if (d.count == 0) {
    text(1, 56, "No faults found");
  } else {
    const FaultFinding& ff = d.findings[0];
    const char* sv = severityShort(ff.severity);
    const int16_t sw = textWidth(sv);
    if (ff.severity >= SEV_WARNING) { box(W - sw - 3, 49, sw + 3, 8); gfx().setDrawColor(0); textRight(W - 1, 56, sv); gfx().setDrawColor(1); }
    else textRight(W - 1, 56, sv);
    tint(W - sw - 3, 49, sw + 3, 8, severityColor(ff.severity));
    snprintf(t, sizeof t, "%s %u%%", faultShort(ff.fault), (unsigned)ff.confidence);
    textFit(1, 56, W - sw - 6, t);
  }

  // Bottom row: recording state, the sensors it records, speed and sound.
  //   [*REC] ACC IMU MIC PDM   1480rpm 72dB     filled chip = being recorded,
  //   IDLE   ACC IMU MIC PDM                    outlined = ready, struck = off
  U8G2& g = gfx();
  setFont(FONT_TINY);
  if (rec) {
    box(0, 57, 18, 7);
    g.setDrawColor(0);
    if (((millis() / 500) & 1) == 0) g.drawDisc(3, 60, 1);   // blinking record dot
    text(6, 63, "REC");
    g.setDrawColor(1);
    tint(0, 57, 18, 7, RGB_RED);
    requestAnim(500);
  } else {
    text(0, 63, g_state.mode == MODE_IDLE ? "IDLE" : "BUSY");
  }
  const int16_t xs = drawSensorStrip(20, 63);
  char rpm[12], db[12];
  fmtRpm(rpm, sizeof rpm, speedHz());
  const AcousticResult* mic = micResult(0);
  fmtFixed(db, sizeof db, mic ? mic->levelDbA : NAN, 0);
  setFont(FONT_TINY);
  const int16_t room = W - xs - 2;
  snprintf(t, sizeof t, "%srpm %sdBA", rpm, db);              // shortest form that fits
  if (textWidth(t) > room) snprintf(t, sizeof t, "%srpm %sdB", rpm, db);
  if (textWidth(t) > room) snprintf(t, sizeof t, "%srpm", rpm);
  if (textWidth(t) <= room) textRight(W, 63, t);
}

// ============================================================= Overview ===
void drawOverview() {
  const uint8_t opt = st.opt[SCR_OVERVIEW];
  const VibrationResult& v = vib();
  char title[20];
  if (opt == 0) snprintf(title, sizeof title, "Overview");
  else snprintf(title, sizeof title, "Overview %c", kAxisChar[opt - 1]);
  drawStatusBar(title);
  if (!v.valid) { noDataMessage("Record, or double-click to measure once"); return; }
  const uint8_t ax = opt == 0 ? (v.primaryAxis <= AXIS_Z ? v.primaryAxis : (uint8_t)AXIS_Z) : (uint8_t)(opt - 1);
  const AxisFeatures& f = v.axis[ax];
  const float vel = opt == 0 ? v.overallVel : f.velRms;
  char t[32], a[16], b[16];

  setFont(FONT_SMALL);
  text(1, 17, opt == 0 ? "Velocity RMS" : "Velocity RMS axis");
  if (opt == 0 && v.isoZone <= ZONE_D) {
    snprintf(t, sizeof t, "ISO %s", isoZoneName(v.isoZone));
    textRight(W - 1, 17, t);
    tint(W - 1 - textWidth(t), 10, textWidth(t), 8, zoneColor(v.isoZone));
  }
  setFont(FONT_NUM22);
  fmtVel(t, sizeof t, vel, false);
  text(1, 41, t);
  const int16_t w = textWidth(t);
  setFont(FONT_NORMAL);
  text(1 + w + 4, 41, velUnit());
  drawIsoBar(1, 43, W - 2, vel);

  setFont(FONT_SMALL);
  snprintf(t, sizeof t, "acc %s  pk %s", fmtAcc(a, sizeof a, f.accRms, true), fmtAcc(b, sizeof b, f.accPeak, true));
  if (textWidth(t) > W - 2)                     // m/s2: one unit for both values
    snprintf(t, sizeof t, "acc %s  pk %s", fmtAcc(a, sizeof a, f.accRms, false), fmtAcc(b, sizeof b, f.accPeak, true));
  text(1, 56, t);
  char rpm[12];
  snprintf(t, sizeof t, "crest %s kurt %s", fmtFixed(a, sizeof a, f.crest, 1), fmtFixed(b, sizeof b, f.kurtosis, 1));
  text(1, 63, t);
  fmtRpm(rpm, sizeof rpm, speedHz());
  setFont(FONT_TINY);
  char r[16];
  snprintf(r, sizeof r, "%srpm", rpm);
  textRight(W - 1, 63, r);
}

// ============================================================= Waveform ===
void drawWaveform() {
  uint8_t& opt = st.opt[SCR_WAVE];
  if (!g_wave[waveSourceAt(opt)].valid) {     // fall back to the first source with data
    for (uint8_t i = 0; i < WS_COUNT; ++i) if (g_wave[waveSourceAt(i)].valid) { opt = i; break; }
  }
  const uint8_t src = waveSourceAt(opt);
  static const char* const names[WS_COUNT] = { "Wave X", "Wave Y", "Wave Z", "Wave IMU", "Wave mic", "Wave PDM" };
  drawStatusBar(names[src]);
  const WaveSnap& w = g_wave[src];
  if (!w.valid) { noDataMessage("Measure first - click cycles X/Y/Z, IMU, mics"); return; }
  const int16_t y0 = 10, h = 45, cy = y0 + h / 2;
  dottedH(0, cy, W, 3);
  int16_t pLo = 0, pHi = 0;
  for (uint8_t x = 0; x < COLS; ++x) {
    int16_t lo = cy - (int16_t)((int32_t)w.mx[x] * (h / 2) / 127);
    int16_t hi = cy - (int16_t)((int32_t)w.mn[x] * (h / 2) / 127);
    if (x > 0) {                               // connect with the previous column
      if (pHi < lo) lo = pHi;
      if (pLo > hi) hi = pLo;
    }
    vline(x, lo, hi - lo + 1);
    pLo = cy - (int16_t)((int32_t)w.mx[x] * (h / 2) / 127);
    pHi = cy - (int16_t)((int32_t)w.mn[x] * (h / 2) / 127);
  }
  tint(0, y0, W, h, w.audio ? RGB_LIME : RGB_CYAN);
  char t[40], p[16];
  if (w.audio) snprintf(p, sizeof p, "%s%%FS", fmtFixed(t, sizeof t, w.peak * 100.0f, 1));
  else fmtAcc(p, sizeof p, w.peak, true);
  snprintf(t, sizeof t, "pk %s", p);
  setFont(FONT_SMALL);
  text(0, 63, t);
  snprintf(t, sizeof t, "%u ms", (unsigned)lroundf(w.spanS * 1000.0f));
  textRight(W, 63, t);
}

// ============================================================= Spectrum ===
namespace {

// Linear amplitude axis: mid line on a 1-2-5 step, top = 2 x mid, with ~15 %
// headroom above the highest bar for the peak marker.  Display units.
void linearScale(float maxV, float minMid, float& top, float& mid) {
  float m = maxV * 1.15f * 0.5f;
  if (!(m > minMid)) m = minMid;
  const float p = powf(10.0f, floorf(log10f(m)));
  const float r = m / p;
  mid = (r <= 1.0001f ? 1.0f : r <= 2.0001f ? 2.0f : r <= 5.0001f ? 5.0f : 10.0f) * p;
  top = 2.0f * mid;
}

void fmtAxis(char* out, size_t n, float v, float step) {
  int dec = step >= 1.0f ? 0 : (int)ceilf(-log10f(step) - 1e-4f);
  if (dec > 4) dec = 4;
  fmtFixed(out, n, v, dec);
}

// Spectrum cursor: rotating jumps to the next / previous peak (steps queued
// by screenCursorMove()); the readout gives its frequency, order and
// amplitude (RMS of the bin, display unit).
void drawSpectrumCursor(const SpectrumView& v, const SpecCols& cols, uint8_t kind, float f1,
                        int16_t y0, int16_t h, int16_t x0) {
  if (st.cursorSteps) {
    st.cursorX = cursorToPeak(cols, st.cursorX, st.cursorSteps);
    st.cursorSteps = 0;
  }
  const uint8_t c = drawCursor(cols, y0, h, x0);
  const float hz = binFreq(cols, c);
  char t[48], a[16], f[16];
  fmtSpecValue(a, sizeof a, colValue(v, cols, c), kind, true);
  fmtFreq(f, sizeof f, hz, NAN, true);
  if (f1 > 0.0f) snprintf(t, sizeof t, "%s %.2fX %s", f, (double)(hz / f1), a);
  else snprintf(t, sizeof t, "%s %s", f, a);
  drawReadout(t, true);
}

// Acceleration spectrum on a linear scale with a labelled amplitude axis
// (display unit, RMS per bin), the highest peak marked with its frequency.
void drawSpectrumLinear(const SpectrumView& v, uint8_t kind, float fHi, float f1) {
  const int16_t y0 = 12, h = 43, yb = y0 + h;        // plot rows y0 .. yb-1, baseline yb-1 (row 54)
  // First pass on the full width only to find the peak and size the labels.
  SpecCols cols;
  if (!buildCols(v, kind, 0.0f, fHi, COLS, false, cols)) {
    g_peakCol = -1;
    noDataMessage("Click: cursor, click again: next axis");
    return;
  }
  float top, mid;
  linearScale(accValue(colValue(v, cols, cols.peakCol)), accValue(0.001f), top, mid);
  char lt[12], lm[12];
  fmtAxis(lt, sizeof lt, top, mid);
  fmtAxis(lm, sizeof lm, mid, mid);
  setFont(FONT_TINY);
  int16_t lw = textWidth(lt);
  if (textWidth(lm) > lw) lw = textWidth(lm);
  const int16_t x0 = lw + 3;                         // labels, 1 px gap, axis line
  const uint8_t n = (uint8_t)(W - x0);
  buildCols(v, kind, 0.0f, fHi, n, false, cols);
  g_peakCol = cols.peakCol;

  // axis, ticks, labels, mid grid line
  vline(x0 - 1, y0, h);
  hline(x0 - 1, yb - 1, n + 1);
  const int16_t ym = y0 + h / 2;
  textRight(x0 - 2, y0 + 3, lt);                     // labels centred on their grid lines
  textRight(x0 - 2, ym + 3, lm);
  textRight(x0 - 2, yb, "0");
  dottedH(x0 + 1, ym, n - 1, 3);
  dottedH(x0 + 1, y0, n - 1, 3);

  // bars
  int16_t peakY = yb - 1;
  for (uint8_t col = 0; col < cols.n; ++col) {
    if (cols.db[col] == CDB_NONE) continue;
    const float a = accValue(colValue(v, cols, col));
    int32_t hh = (int32_t)lroundf(a / top * (float)(h - 1));
    if (hh < 0) hh = 0;
    if (hh > h - 1) hh = h - 1;
    if (hh > 0) vline(x0 + col, (int16_t)(yb - 1 - hh), (int16_t)hh);
    if (col == cols.peakCol) peakY = (int16_t)(yb - 1 - hh);
  }
  tint(x0, y0, n, h - 1, RGB_CYAN);

  // peak marker: small triangle above the highest bar + its frequency
  const int16_t px = x0 + cols.peakCol;
  int16_t ty = peakY - 2;
  if (ty < y0 + 2) ty = y0 + 2;
  hline(px - 2, ty - 2, 5);
  hline(px - 1, ty - 1, 3);
  pixel(px, ty);
  if (!(st.cursorOn && !st.lowerPanel)) {
    char f[16];
    fmtFreq(f, sizeof f, binFreq(cols, cols.peakCol), NAN, true);
    setFont(FONT_TINY);
    const int16_t fw = textWidth(f);
    int16_t fx = px + 4;
    if (fx + fw > W) fx = px - 4 - fw;
    if (fx < x0 + 1) fx = x0 + 1;
    int16_t fy = ty + 1;
    if (fy < y0 + 6) fy = y0 + 6;
    clearBox(fx - 1, fy - 6, fw + 2, 7);
    text(fx, fy, f);
    tint(fx - 1, fy - 6, fw + 2, 7, RGB_AMBER);
  }
  tint(px - 2, ty - 2, 5, 3, RGB_AMBER);

  // readout: cursor, else span + peak
  char t[48], a[16], f[16];
  if (st.cursorOn && !st.lowerPanel) {
    drawSpectrumCursor(v, cols, kind, f1, y0, h, x0);
  } else {
    fmtSpecValue(a, sizeof a, colValue(v, cols, cols.peakCol), kind, true);
    fmtFreq(f, sizeof f, binFreq(cols, cols.peakCol), NAN, true);
    snprintf(t, sizeof t, "pk %s %s rms", f, a);
    drawReadout(t, false);
  }
}

} // namespace

void drawSpectrum() {
  const uint8_t opt = st.opt[SCR_SPECTRUM];
  const uint8_t ax = specAxis(opt);
  const uint8_t kind = opt < 3 ? (uint8_t)SPEC_ACC : (uint8_t)SPEC_VEL;
  const VibrationResult& r = vib();
  char title[24];
  if (kind == SPEC_ACC)
    snprintf(title, sizeof title, "%s%c acc %s", r.source == SENSOR_IMU ? "IMU " : "", kAxisChar[ax], accUnit());
  else
    snprintf(title, sizeof title, "%s%c %s", r.source == SENSOR_IMU ? "IMU " : "", kAxisChar[ax], kindShort(opt));
  drawStatusBar(title);
  const uint8_t base = r.source == SENSOR_IMU ? (uint8_t)SLOT_IMU_X : (uint8_t)SLOT_ADXL_X;
  const SpectrumView v = g_spectra.view((uint8_t)(base + ax));
  const float fHi = r.valid && r.fmaxHz > 0.0f ? r.fmaxHz : 0.0f;
  const float f1 = v.speedHz > 0.0f ? v.speedHz : speedHz();
  if (kind == SPEC_ACC) { drawSpectrumLinear(v, kind, fHi, f1); return; }
  SpecCols cols;
  if (!buildCols(v, kind, 0.0f, fHi, COLS, false, cols)) {
    g_peakCol = -1;
    noDataMessage("Click: cursor, click again: next axis");
    return;
  }
  g_peakCol = cols.peakCol;
  const int16_t y0 = 10, h = 45;
  const int16_t top = autoTop(cols);
  drawCols(cols, 0, y0, h, top, 5000);
  for (int16_t db = 1000; db < 5000; db += 1000) {          // 10 dB scale ticks
    const int16_t y = y0 + (int16_t)((int32_t)db * h / 5000);
    hline(0, y, 2);
  }
  drawHarmonicTicks(cols, f1, y0);
  char t[48], a[16], f[16];
  if (st.cursorOn && !st.lowerPanel) {
    drawSpectrumCursor(v, cols, kind, f1, y0, h, 0);
  } else {
    const uint8_t c = cols.peakCol;
    fmtSpecValue(a, sizeof a, colValue(v, cols, c), kind, true);
    fmtFreq(f, sizeof f, binFreq(cols, c), f1, true);
    char span[16];
    fmtFreq(span, sizeof span, cols.fHi, NAN, false);
    snprintf(t, sizeof t, "0-%s  pk %s %s", span, f, a);
    setFont(FONT_SMALL);
    if (textWidth(t) > W) snprintf(t, sizeof t, "pk %s %s", f, a);
    drawReadout(t, false);
  }
}

// ============================================================= Envelope ===
void drawEnvelope() {
  const bool mic = st.opt[SCR_ENVELOPE] != 0;
  const AcousticResult* am = micResult(0);
  drawStatusBar(mic ? "Envelope mic" : "Envelope");
  const SpectrumView v = g_spectra.view(mic ? micSlot(am, true) : (uint8_t)SLOT_ADXL_ENV);
  const EnvelopeFeatures* env = mic ? (am ? &am->env : nullptr) : (g_state.adxl.valid ? &g_state.adxl.env : nullptr);
  const float sp = speedHz();
  float orders[BD_COUNT];
  const bool brg = resolveBearing(activeProfile().bearing, orders);
  // Span: three harmonics of the fastest defect line (or 10X), within the data.
  float fHi = 0.0f;
  if (brg && sp > 0.0f) fHi = 3.3f * orders[BD_BPFI] * sp;
  else if (sp > 0.0f) fHi = 10.5f * sp;
  if (fHi > 0.0f && fHi < 20.0f) fHi = 20.0f;
  const float envMax = env && env->fs > 0.0f ? env->fs / 2.56f : 0.0f;
  if (fHi <= 0.0f || (envMax > 0.0f && fHi > envMax)) fHi = envMax;
  const uint8_t kind = SPEC_ENV;
  SpecCols cols;
  if (!buildCols(v, kind, 0.0f, fHi, COLS, false, cols)) {
    g_peakCol = -1;
    noDataMessage(mic ? "No microphone envelope" : "Envelope needs an ADXL capture");
    return;
  }
  g_peakCol = cols.peakCol;
  const int16_t y0 = 10, h = 45;
  drawCols(cols, 0, y0, h, autoTop(cols), 4000);
  char t[48];
  // Bearing defect markers: O(uter) I(nner) B(all, 2xBSF) C(age)
  static const char kLetter[BD_COUNT] = { 'O', 'I', 'B', 'C' };
  if (brg && sp > 0.0f) {
    setFont(FONT_TINY);
    for (uint8_t i = 0; i < BD_COUNT; ++i) {
      const float f = orders[i] * sp * (i == BD_BSF ? 2.0f : 1.0f);
      const int16_t col = freqToCol(cols, f);
      if (col < 0) continue;
      dottedV(col, y0 + 7, h - 7, 3);
      char l[2] = { kLetter[i], 0 };
      clearBox(col - 2, y0, 5, 7);
      text(col - 1, y0 + 6, l);
    }
  } else {
    drawHarmonicTicks(cols, sp, y0);
  }
  if (st.cursorOn && !st.lowerPanel) {
    const uint8_t c = drawCursor(cols, y0, h);
    const float hz = binFreq(cols, c);
    char f[16], a[16];
    fmtFreq(f, sizeof f, hz, NAN, true);
    const float val = colValue(v, cols, c);
    if (mic) fmtSpecValue(a, sizeof a, val, SPEC_AUDIO, true);
    else fmtAcc(a, sizeof a, val, true);
    if (sp > 0.0f) snprintf(t, sizeof t, "%s %s %.2fX", f, a, (double)(hz / sp));
    else snprintf(t, sizeof t, "%s %s", f, a);
    drawReadout(t, true);
  } else if (!brg) {
    drawReadout("No bearing set: Machine>Bearing", false);
  } else if (!env || !env->valid) {
    drawReadout("Defect SNR: -", false);
  } else {
    size_t len = (size_t)snprintf(t, sizeof t, "SNR");
    for (uint8_t i = 0; i < BD_COUNT && len < sizeof t; ++i) {
      const float s = env->defectSnrDb[i];
      if (isnan(s)) len += (size_t)snprintf(t + len, sizeof t - len, " %c-", kLetter[i]);
      else len += (size_t)snprintf(t + len, sizeof t - len, " %c%d", kLetter[i], (int)lroundf(s));
    }
    if (len < sizeof t) snprintf(t + len, sizeof t - len, " dB");
    drawReadout(t, false);
  }
}

// =============================================================== Orders ===
void drawOrders() {
  const uint8_t ax = specAxis(st.opt[SCR_ORDERS]);
  const VibrationResult& v = vib();
  char title[20];
  snprintf(title, sizeof title, "Orders %c", kAxisChar[ax]);
  drawStatusBar(title);
  if (!v.valid) { noDataMessage("Measure first"); return; }
  const AxisFeatures& f = v.axis[ax];
  float mx = 0.0f;
  uint8_t mi = ORD_1X;
  for (uint8_t i = 0; i < ORDER_COUNT; ++i)
    if (!isnan(f.orders[i]) && f.orders[i] > mx) { mx = f.orders[i]; mi = i; }
  if (!(mx > 0.0f)) { noDataMessage("Shaft speed unknown: set RPM or use Auto speed"); return; }
  const int16_t yTop = 19, yBot = 56, hMax = yBot - yTop;
  const int16_t slot = 9, x0 = 3;
  setFont(FONT_TINY);
  for (uint8_t i = 0; i < ORDER_COUNT; ++i) {
    const int16_t x = x0 + i * slot;
    const float o = ORDER_VALUES[i];
    const bool half = fabsf(o - roundf(o)) > 0.1f;
    const float val = f.orders[i];
    const int16_t bw = half ? 4 : 7;
    const int16_t bx = x + (7 - bw) / 2;
    if (!isnan(val) && val > 0.0f) {
      int16_t bh = (int16_t)lroundf(val / mx * hMax);
      if (bh < 1) bh = 1;
      box(bx, yBot - bh, bw, bh);
    } else {
      hline(bx, yBot - 1, bw);
    }
    if (!half) {
      char l[4];
      snprintf(l, sizeof l, "%d", (int)lroundf(o));
      textCenter(x + 4, 63, l);
    }
  }
  hline(0, yBot, W);
  char t[32], a[16];
  fmtVel(a, sizeof a, mx, true);
  const float om = ORDER_VALUES[mi];
  if (fabsf(om - roundf(om)) > 0.1f) snprintf(t, sizeof t, "max %.1fX %s", (double)om, a);
  else snprintf(t, sizeof t, "max %dX %s", (int)lroundf(om), a);
  setFont(FONT_SMALL);
  textRight(W - 1, 17, t);
}

// ================================================================ Peaks ===
namespace {

// Frequency for a table column: Hz with 2 / 1 / 0 decimals (below 100 Hz /
// 1 kHz / above), or CPM (units.freq), without the unit.
char* fmtFreqCol(char* out, size_t n, float hz) {
  if (g_settings.unitFreq == 1) return fmtFixed(out, n, hz * 60.0f, 0);
  return fmtFixed(out, n, hz, hz < 100.0f ? 2 : (hz < 1000.0f ? 1 : 0));
}

// Band edge in orders, trailing zeros dropped: 0.2, 0.25, 10.
char* fmtEdge(char* out, size_t n, float x) {
  fmtFixed(out, n, x, 2);
  char* dot = strchr(out, '.');
  if (dot) {
    char* e = out + strlen(out) - 1;
    while (e > dot && *e == '0') *e-- = 0;
    if (e == dot) *e = 0;
  }
  return out;
}

} // namespace

// The strongest lines of one axis' velocity spectrum (the analysis' peak
// list, >= 10 dB above the local floor), strongest first: frequency, order
// of 1X, amplitude (mm/s RMS).  Click: next axis.
void drawPeaks() {
  const uint8_t ax = specAxis(st.opt[SCR_PEAKS]);
  const VibrationResult& v = vib();
  char title[20];
  snprintf(title, sizeof title, "%sPeaks %c", v.source == SENSOR_IMU ? "IMU " : "", kAxisChar[ax]);
  drawStatusBar(title);
  if (!v.valid) { noDataMessage("Measure first - click: next axis"); return; }
  const AxisFeatures& f = v.axis[ax];
  if (!f.peakCount) { noDataMessage("No clear line in the velocity band"); return; }
  const float f1 = speedHz();
  const int16_t xF = 46, xO = 84;                  // right edges of the frequency and order columns
  setFont(FONT_TINY);
  textRight(xF, 15, g_settings.unitFreq == 1 ? "CPM" : "Hz");
  textRight(xO, 15, "order");
  textRight(W - 1, 15, velUnit());
  hline(0, 16, W);
  setFont(FONT_SMALL);
  char t[16];
  for (uint8_t i = 0; i < f.peakCount && i < 6; ++i) {
    const Peak& p = f.peaks[i];
    const int16_t y = 23 + i * 8;                  // baselines 23 .. 63
    snprintf(t, sizeof t, "%u", (unsigned)(i + 1));
    text(0, y, t);
    textRight(xF, y, fmtFreqCol(t, sizeof t, p.freqHz));
    if (f1 > 0.0f) {
      char o[12];
      snprintf(t, sizeof t, "%sX", fmtFixed(o, sizeof o, p.freqHz / f1, 2));
    } else {
      snprintf(t, sizeof t, "-");
    }
    textRight(xO, y, t);
    textRight(W - 1, y, fmtVel(t, sizeof t, p.amp, false));
    if (i == 0) tint(W - 1 - textWidth(t), y - 7, textWidth(t), 8, RGB_AMBER);   // the strongest
  }
}

// ================================================================ Bands ===
// Six-band method of one axis (docs/diagnostics.md "Manual analysis"): the
// velocity RMS in each band of orders of 1X as a bar with its value; 1X
// heads the table (the status bar has no room for it next to its icons).
// Click: next axis, then (opt 3-5) each band's strongest line: frequency
// and amplitude.
void drawBands() {
  const uint8_t opt = st.opt[SCR_BANDS];
  const uint8_t ax = specAxis(opt % 3);
  const bool peakView = opt >= 3;
  const VibrationResult& v = vib();
  const float f1 = speedHz();
  char title[20], t[20], fs[24];
  snprintf(title, sizeof title, "%sBands %c", v.source == SENSOR_IMU ? "IMU " : "", kAxisChar[ax]);
  drawStatusBar(title);
  if (!v.valid) { noDataMessage("Measure first - click: next axis, band peaks"); return; }
  const BandValue* b = v.axis[ax].bands;
  float mx = 0.0f;
  uint8_t mi = 0;
  for (uint8_t i = 0; i < MM_BANDS; ++i)
    if (b[i].rms == b[i].rms && b[i].rms > mx) { mx = b[i].rms; mi = i; }
  if (!(f1 > 0.0f) || !(mx > 0.0f)) { noDataMessage("Shaft speed unknown: set RPM or use Auto speed"); return; }

  // header: 1X; rows: band edges in orders, then bars or each band's strongest line
  // (there the column heading names the unit, so 1X goes without it)
  const int16_t xBar = 38, wBar = 60;
  const bool cpm = g_settings.unitFreq == 1;
  fmtFixed(t, sizeof t, cpm ? f1 * 60.0f : f1, cpm ? 0 : 2);
  if (peakView) snprintf(fs, sizeof fs, "1X %s", t);
  else snprintf(fs, sizeof fs, "1X = %s %s", t, cpm ? "CPM" : "Hz");
  setFont(FONT_TINY);
  text(0, 15, fs);
  if (peakView) textRight(80, 15, cpm ? "peak CPM" : "peak Hz");
  textRight(W - 1, 15, velUnit());
  hline(0, 16, W);
  for (uint8_t i = 0; i < MM_BANDS; ++i) {
    const int16_t y = 23 + i * 8;                  // baselines 23 .. 63
    char lo[8], hi[8], lbl[16];
    fmtEdge(lo, sizeof lo, v.bandEdges[i]);
    if (i + 1 < MM_BANDS) snprintf(lbl, sizeof lbl, "%s-%sX", lo, fmtEdge(hi, sizeof hi, v.bandEdges[i + 1]));
    else snprintf(lbl, sizeof lbl, "%sX+", lo);
    setFont(FONT_TINY);
    text(0, y, lbl);
    setFont(FONT_SMALL);
    const BandValue& bv = b[i];
    if (peakView) {
      textRight(80, y, bv.peakHz == bv.peakHz ? fmtFreqCol(t, sizeof t, bv.peakHz) : "--");
      textRight(W - 1, y, fmtVel(t, sizeof t, bv.peakAmp, false));
      continue;
    }
    if (bv.rms == bv.rms) {
      int16_t bw = (int16_t)lroundf(bv.rms / mx * (float)wBar);
      if (bw < 1 && bv.rms > 0.0f) bw = 1;
      if (bw > 0) box(xBar, y - 5, bw, 5);
      tint(xBar, y - 5, wBar, 5, i == mi ? RGB_AMBER : RGB_CYAN);
    } else {
      dottedH(xBar, y - 2, wBar, 3);                // band outside the velocity band
    }
    textRight(W - 1, y, fmtVel(t, sizeof t, bv.rms, false));
  }
}

// ================================================================= Axes ===
void drawAxes() {
  const bool acc = st.opt[SCR_AXES] != 0;
  drawStatusBar(acc ? "Axes acc" : "Axes vel");
  const VibrationResult& v = vib();
  if (!v.valid) { noDataMessage("Measure first - click: velocity / acceleration"); return; }
  float mx = 0.0f;
  for (uint8_t a = 0; a < 3; ++a) {
    const float x = acc ? v.axis[a].accRms : v.axis[a].velRms;
    if (!isnan(x) && x > mx) mx = x;
  }
  float ab, bc, cd;
  isoLimits(activeProfile().isoClass, ab, bc, cd);
  float scale = acc ? mx : (mx > cd ? mx : cd);           // velocity bars on the ISO scale
  if (!(scale > 0.0f)) scale = 1.0f;
  for (uint8_t a = 0; a < 3; ++a) {
    const int16_t y = 11 + a * 18;
    const float x = acc ? v.axis[a].accRms : v.axis[a].velRms;
    char l[24], val[20];
    const bool axial = v.axialAxis == a;
    snprintf(l, sizeof l, "%c %s", kAxisChar[a], axial ? "axial" : "radial");
    setFont(FONT_SMALL);
    text(1, y + 6, l);
    if (acc) fmtAcc(val, sizeof val, x, true);
    else fmtVel(val, sizeof val, x, true);
    textRight(W - 1, y + 6, val);
    frame(1, y + 8, W - 2, 6);
    const int16_t fw = isnan(x) ? 0 : (int16_t)lroundf(x / scale * (W - 4));
    if (fw > 0) box(2, y + 9, fw > W - 4 ? W - 4 : fw, 4);
    if (!acc) {                                            // ISO boundary ticks
      const float b[3] = { ab, bc, cd };
      for (uint8_t i = 0; i < 3; ++i) {
        const int16_t tx = 2 + (int16_t)lroundf(b[i] / scale * (W - 4));
        if (tx < W - 2) { gfx().setDrawColor(2); vline(tx, y + 9, 4); gfx().setDrawColor(1); }
      }
    }
  }
}

// ================================================================== ISO ===
void drawIso() {
  const uint8_t opt = st.opt[SCR_ISO];
  const VibrationResult& v = vib();
  const uint8_t cls = activeProfile().isoClass;
  char title[24];
  if (opt == 0) snprintf(title, sizeof title, "ISO 10816");
  else snprintf(title, sizeof title, "ISO 10816 %c", kAxisChar[opt - 1]);
  drawStatusBar(title);
  const float vel = !v.valid ? NAN : (opt == 0 ? v.overallVel : v.axis[opt - 1].velRms);
  const uint8_t zone = isnan(vel) ? (uint8_t)ZONE_NA : isoZone(vel, cls);

  // Top line: meaning of the zone (left), machine class (right, small print).
  char t[24], c[24];
  setFont(FONT_SMALL);
  int16_t mw = 0;
  if (zone <= ZONE_D) {
    text(0, 17, isoZoneMeaning(zone));
    mw = textWidth(isoZoneMeaning(zone));
  }
  setFont(FONT_TINY);
  fitCopy(c, sizeof c, isoClassName(cls), W - mw - 6);
  textRight(W, 16, c);

  // Half-circle gauge: zones A..D left to right, D drawn as a thick band.
  U8G2& g = gfx();
  const int16_t cx = 64, cy = 62, r0 = 33, r1 = 39;
  const float PI_F = 3.14159265f;
  g.drawCircle(cx, cy, r1, U8G2_DRAW_UPPER_LEFT | U8G2_DRAW_UPPER_RIGHT);
  float m[3];
  isoMarks(m);
  for (uint8_t i = 0; i < 3; ++i) {
    const float a = PI_F * (1.0f - m[i]);
    line(cx + (int16_t)lroundf(r0 * cosf(a)), cy - (int16_t)lroundf(r0 * sinf(a)),
         cx + (int16_t)lroundf((r1 + 2) * cosf(a)), cy - (int16_t)lroundf((r1 + 2) * sinf(a)));
  }
  for (float a = 0.0f; a <= PI_F * (1.0f - m[2]); a += 0.02f)
    for (int16_t rr = r1 - 3; rr < r1; ++rr)
      pixel(cx + (int16_t)lroundf(rr * cosf(a)), cy - (int16_t)lroundf(rr * sinf(a)));
  setFont(FONT_TINY);
  static const char* const z[4] = { "A", "B", "C", "D" };
  const float edges[5] = { 0.0f, m[0], m[1], m[2], 1.0f };
  for (uint8_t i = 0; i < 4; ++i) {
    const float a = PI_F * (1.0f - 0.5f * (edges[i] + edges[i + 1]));
    const int16_t lx = cx + (int16_t)lroundf((r0 - 5) * cosf(a)) - 1;
    const int16_t ly = cy - (int16_t)lroundf((r0 - 5) * sinf(a)) + 3;
    if (ly < 58) text(lx, ly, z[i]);
  }
  if (!isnan(vel)) {
    float pos = isoGaugePosition(vel, cls);
    if (pos > 1.0f) pos = 1.0f;
    if (pos < 0.0f) pos = 0.0f;
    const float a = PI_F * (1.0f - pos);
    const int16_t xa = cx + (int16_t)lroundf(25 * cosf(a)), ya = cy - (int16_t)lroundf(25 * sinf(a));
    const int16_t xb = cx + (int16_t)lroundf((r1 - 1) * cosf(a)), yb = cy - (int16_t)lroundf((r1 - 1) * sinf(a));
    line(xa, ya, xb, yb);
    line(xa + 1, ya, xb + 1, yb);
  }
  setFont(FONT_NUM16);
  fmtVel(t, sizeof t, vel, false);
  textCenter(cx, 55, t);
  setFont(FONT_TINY);
  textCenter(cx, 63, velUnit());
}

} // namespace ui
} // namespace mm
