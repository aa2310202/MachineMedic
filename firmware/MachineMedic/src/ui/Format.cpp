// =============================================================================
//  MachineMedic - Format.cpp
//  Number formatting / unit conversion for the OLED (see Format.h).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Format.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "../core/Settings.h"

namespace mm {
namespace ui {

namespace {
const float MM_PER_INCH = 25.4f;
const float G_TO_MS2 = 9.80665f;

bool isFiniteF(float v) { return !isnan(v) && !isinf(v); }

// Largest 1/2/5 x 10^k that is <= v (v > 0).
float niceFloor(float v) {
  if (!(v > 0.0f)) return 0.0f;
  float p = powf(10.0f, floorf(log10f(v)));
  float m = v / p;
  float nice = (m >= 5.0f) ? 5.0f : (m >= 2.0f) ? 2.0f : 1.0f;
  return nice * p;
}
} // namespace

// ------------------------------------------------------------------ numbers --
char* fmtFixed(char* out, size_t n, float v, int decimals) {
  if (!out || n == 0) return out;
  if (!isFiniteF(v)) { snprintf(out, n, "--"); return out; }
  if (decimals < 0) decimals = 0;
  if (decimals > 6) decimals = 6;
  // Avoid "-0.00": snap values that would round to zero.
  float half = 0.5f * powf(10.0f, (float)-decimals);
  if (fabsf(v) < half) v = 0.0f;
  snprintf(out, n, "%.*f", decimals, (double)v);
  return out;
}

int autoDecimals(float a, int maxDecimals) {
  a = fabsf(a);
  int d = (a < 1.0f) ? 3 : (a < 10.0f) ? 2 : (a < 100.0f) ? 1 : 0;
  return d > maxDecimals ? maxDecimals : d;
}

char* fmtSig(char* out, size_t n, float v, int maxDecimals) {
  return fmtFixed(out, n, v, autoDecimals(v, maxDecimals));
}

int stepDecimals(float step) {
  int d = 0;
  float s = fabsf(step);
  while (d < 4 && s > 0.0f && fabsf(s - roundf(s)) > 1e-3f * fmaxf(1.0f, s)) { s *= 10.0f; ++d; }
  return d;
}

// ----------------------------------------------------------------- velocity --
float velValue(float mms) { return g_settings.unitVel == 1 ? mms / MM_PER_INCH : mms; }
const char* velUnit() { return g_settings.unitVel == 1 ? "in/s" : "mm/s"; }

char* fmtVel(char* out, size_t n, float mms, bool withUnit) {
  float v = velValue(mms);
  char num[16];
  fmtFixed(num, sizeof num, v, autoDecimals(v, g_settings.unitVel == 1 ? 3 : 2));
  if (withUnit && isFiniteF(v)) snprintf(out, n, "%s %s", num, velUnit());
  else snprintf(out, n, "%s", num);
  return out;
}

// ------------------------------------------------------------- acceleration --
float accValue(float g) { return g_settings.unitAcc == 1 ? g * G_TO_MS2 : g; }
const char* accUnit() { return g_settings.unitAcc == 1 ? "m/s2" : "g"; }

char* fmtAcc(char* out, size_t n, float g, bool withUnit) {
  float v = accValue(g);
  char num[16];
  fmtFixed(num, sizeof num, v, autoDecimals(v, g_settings.unitAcc == 1 ? 2 : 3));
  if (withUnit && isFiniteF(v)) snprintf(out, n, "%s %s", num, accUnit());
  else snprintf(out, n, "%s", num);
  return out;
}

// ---------------------------------------------------------------- frequency --
bool freqIsOrders(float speedHz) {
  return g_settings.unitFreq == 2 && isFiniteF(speedHz) && speedHz > 0.0f;
}

const char* freqUnit(float speedHz) {
  if (g_settings.unitFreq == 1) return "CPM";
  if (freqIsOrders(speedHz)) return "X";
  return "Hz";
}

char* fmtFreq(char* out, size_t n, float hz, float speedHz, bool withUnit) {
  char num[16];
  if (g_settings.unitFreq == 1) {                    // cycles per minute
    fmtFixed(num, sizeof num, hz * 60.0f, 0);
  } else if (freqIsOrders(speedHz)) {                // multiples of 1X
    fmtFixed(num, sizeof num, hz / speedHz, 2);
  } else {
    fmtFixed(num, sizeof num, hz, fabsf(hz) < 100.0f ? 1 : 0);
  }
  if (!withUnit || !isFiniteF(hz)) { snprintf(out, n, "%s", num); return out; }
  if (freqIsOrders(speedHz)) snprintf(out, n, "%sX", num);
  else snprintf(out, n, "%s %s", num, freqUnit(speedHz));
  return out;
}

char* fmtRpm(char* out, size_t n, float hz) {
  if (!isFiniteF(hz) || hz <= 0.0f) { snprintf(out, n, "--"); return out; }
  return fmtFixed(out, n, hz * 60.0f, 0);
}

// -------------------------------------------------------------- temperature --
float tempValue(float c) { return g_settings.unitTemp == 1 ? c * 1.8f + 32.0f : c; }
char tempUnitChar() { return g_settings.unitTemp == 1 ? 'F' : 'C'; }

char* fmtTemp(char* out, size_t n, float c, bool withUnit) {
  char num[16];
  fmtFixed(num, sizeof num, tempValue(c), 1);
  if (withUnit && isFiniteF(c)) snprintf(out, n, "%s %c", num, tempUnitChar());
  else snprintf(out, n, "%s", num);
  return out;
}

// --------------------------------------------------------------------- time --
char* fmtDuration(char* out, size_t n, uint32_t s) {
  unsigned long v = s;
  if (v < 60UL) snprintf(out, n, "%lus", v);
  else if (v < 3600UL) snprintf(out, n, "%lum%02lus", v / 60UL, v % 60UL);
  else if (v < 86400UL) snprintf(out, n, "%luh%02lum", v / 3600UL, (v / 60UL) % 60UL);
  else snprintf(out, n, "%lud%02luh", v / 86400UL, (v / 3600UL) % 24UL);
  return out;
}

namespace {
// Days since 1970-01-01 -> civil date (H. Hinnant's algorithm, proleptic Gregorian).
void civilFromUnix(uint32_t t, unsigned& y, unsigned& m, unsigned& d, unsigned& hh, unsigned& mi) {
  uint32_t days = t / 86400UL, sec = t % 86400UL;
  hh = sec / 3600UL; mi = (sec / 60UL) % 60UL;
  uint32_t z = days + 719468UL;
  uint32_t era = z / 146097UL;
  uint32_t doe = z - era * 146097UL;
  uint32_t yoe = (doe - doe / 1460UL + doe / 36524UL - doe / 146096UL) / 365UL;
  uint32_t doy = doe - (365UL * yoe + yoe / 4UL - yoe / 100UL);
  uint32_t mp = (5UL * doy + 2UL) / 153UL;
  d = (unsigned)(doy - (153UL * mp + 2UL) / 5UL + 1UL);
  m = (unsigned)(mp < 10UL ? mp + 3UL : mp - 9UL);
  y = (unsigned)(yoe + era * 400UL + (m <= 2 ? 1UL : 0UL));
}
} // namespace

char* fmtDateTime(char* out, size_t n, uint32_t t) {
  if (t == 0) { snprintf(out, n, "--"); return out; }
  unsigned y, m, d, hh, mi;
  civilFromUnix(t, y, m, d, hh, mi);
  snprintf(out, n, "%04u-%02u-%02u %02u:%02u", y, m, d, hh, mi);
  return out;
}

char* fmtShortTime(char* out, size_t n, uint32_t t) {
  if (t == 0) { snprintf(out, n, "--"); return out; }
  unsigned y, m, d, hh, mi;
  civilFromUnix(t, y, m, d, hh, mi);
  snprintf(out, n, "%02u-%02u %02u:%02u", m, d, hh, mi);
  return out;
}

// ------------------------------------------------- registry unit conversion --
float settingToDisplay(const char* unit, float v, const char** displayUnit) {
  if (displayUnit) *displayUnit = unit ? unit : "";
  if (!unit) return v;
  if (strcmp(unit, "mm/s") == 0 && g_settings.unitVel == 1) {
    if (displayUnit) *displayUnit = "in/s";
    return v / MM_PER_INCH;
  }
  if (strcmp(unit, "g") == 0 && g_settings.unitAcc == 1) {
    if (displayUnit) *displayUnit = "m/s2";
    return v * G_TO_MS2;
  }
  if (strcmp(unit, "C") == 0 && g_settings.unitTemp == 1) {
    if (displayUnit) *displayUnit = "F";
    return v * 1.8f + 32.0f;
  }
  return v;
}

float displayToSetting(const char* unit, float v) {
  if (!unit) return v;
  if (strcmp(unit, "mm/s") == 0 && g_settings.unitVel == 1) return v * MM_PER_INCH;
  if (strcmp(unit, "g") == 0 && g_settings.unitAcc == 1) return v / G_TO_MS2;
  if (strcmp(unit, "C") == 0 && g_settings.unitTemp == 1) return (v - 32.0f) / 1.8f;
  return v;
}

float settingStepToDisplay(const char* unit, float step) {
  if (!unit) return step;
  float s = step;
  if (strcmp(unit, "mm/s") == 0 && g_settings.unitVel == 1) s = step / MM_PER_INCH;
  else if (strcmp(unit, "g") == 0 && g_settings.unitAcc == 1) s = step * G_TO_MS2;
  else if (strcmp(unit, "C") == 0 && g_settings.unitTemp == 1) s = step * 1.8f;
  else return step;
  float nf = niceFloor(s);
  return nf > 0.0f ? nf : step;
}

} // namespace ui
} // namespace mm
