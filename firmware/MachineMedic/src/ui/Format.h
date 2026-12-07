// =============================================================================
//  MachineMedic - Format.h  (private to src/ui)
//  Number formatting and unit conversion for the OLED.  Internal units follow
//  core/Types.h (mm/s, g, Hz, deg C); the display units come from the
//  "units.*" settings:
//    velocity     mm/s | in/s            acceleration  g | m/s2
//    frequency    Hz | CPM | Orders      temperature   C | F
//  "Orders" means f / 1X and falls back to Hz whenever the shaft speed is
//  unknown, so a frequency is never shown without a meaningful unit.
//  All functions write a NUL-terminated string (never more than n bytes) and
//  return `out` so they can be used inline.  Unavailable values (NAN) print
//  as "--".
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace mm {
namespace ui {

// ---- plain numbers ----
char* fmtFixed(char* out, size_t n, float v, int decimals);
int   autoDecimals(float absValue, int maxDecimals);     // ~3 significant digits
char* fmtSig(char* out, size_t n, float v, int maxDecimals);
int   stepDecimals(float step);                          // decimals that show multiples of step

// ---- velocity (mm/s internal) ----
float velValue(float mms);
const char* velUnit();                                   // "mm/s" | "in/s"
char* fmtVel(char* out, size_t n, float mms, bool withUnit);

// ---- acceleration (g internal) ----
float accValue(float g);
const char* accUnit();                                   // "g" | "m/s2"
char* fmtAcc(char* out, size_t n, float g, bool withUnit);

// ---- frequency (Hz internal) ----
bool  freqIsOrders(float speedHz);                       // Orders selected AND speed known
const char* freqUnit(float speedHz);                     // "Hz" | "CPM" | "X"
char* fmtFreq(char* out, size_t n, float hz, float speedHz, bool withUnit);
char* fmtRpm(char* out, size_t n, float hz);             // shaft speed in RPM ("--" if unknown)

// ---- temperature (deg C internal) ----
float tempValue(float c);
char  tempUnitChar();                                    // 'C' | 'F'
char* fmtTemp(char* out, size_t n, float c, bool withUnit);   // "23.4 C"

// ---- time ----
char* fmtDuration(char* out, size_t n, uint32_t seconds);     // "12s" "4m05s" "3h12m" "2d04h"
char* fmtDateTime(char* out, size_t n, uint32_t unixSeconds); // "2026-11-28 14:05"
char* fmtShortTime(char* out, size_t n, uint32_t unixSeconds);// "11-28 14:05"

// ---- unit conversion of registry values (settings editors) ----
// Converts a setting value with registry unit `unit` ("mm/s", "g", "C") into the
// display unit selected in units.*; other units pass through unchanged.
// displayUnit receives the unit text to show (may be `unit` itself).
float settingToDisplay(const char* unit, float v, const char** displayUnit);
float displayToSetting(const char* unit, float v);
float settingStepToDisplay(const char* unit, float step);      // nice-rounded step

} // namespace ui
} // namespace mm
