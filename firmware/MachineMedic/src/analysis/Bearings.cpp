// =============================================================================
//  MachineMedic - Bearings.cpp
//  Rolling-element bearing defect frequencies and the built-in geometry
//  library (formulas in Bearings.h).
//
//  Library policy: only geometries taken from published sources.
//   * CWRU Bearing Data Center (engineering.case.edu/bearingdatacenter):
//     SKF 6205-2RS JEM (drive end) and SKF 6203-2RS JEM (fan end).  The page
//     gives ball and pitch diameters in inches but no ball count; 9 and 8
//     balls (also the NSK counts for 6205 / 6203) reproduce the published
//     factors exactly, e.g. 6205: BPFO 3.5848, BPFI 5.4152, FTF 0.3983,
//     BSF 2.3567.  CWRU's "rolling element" factor (4.7135) is 2 x BSF - the
//     ball impact rate - which is what the envelope analysis looks for.
//   * NSK web catalogue (nsk.com/engineering/<designation>-dgbb-sr.html):
//     ball count and ball diameter of open deep-groove ball bearings with
//     pressed steel cages.  NSK does not publish the pitch diameter, so it is
//     approximated by (bore + OD)/2; for the 6203 that equals the CWRU pitch,
//     for the 6205 it is 1.4 % small (BPFO -0.36 %), far inside the +/-2-3 %
//     matching tolerance used for defect lines.  6203 and 6205 are not listed
//     twice - the exact CWRU/SKF entries cover them.
//  Other brands, sealed variants or generic bearings can differ: use the
//  "Custom" entry with the manufacturer's data when in doubt.
//
//  The "m.brg" setting stores the option index, so entries may only ever be
//  APPENDED to the table (re-ordering would change saved profiles).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Bearings.h"
#include <math.h>

namespace mm {

namespace {

const char kCwruDe[] = "CWRU Bearing Data Center, drive end: ball 0.3126 in, pitch 1.537 in; 9 balls (NSK)";
const char kCwruFe[] = "CWRU Bearing Data Center, fan end: ball 0.2656 in, pitch 1.122 in; 8 balls (NSK)";
const char kNsk[]    = "NSK catalogue: ball count + diameter; pitch approx. (bore+OD)/2";

// name (<= 13 chars, shown in the OLED menu), balls, ball dia, pitch dia, contact angle
const BearingGeometry kLib[] = {
  {"6205-2RS SKF", 9,  7.9400f, 39.040f, 0.0f, kCwruDe},   // 0.3126" / 1.537"
  {"6203-2RS SKF", 8,  6.7462f, 28.499f, 0.0f, kCwruFe},   // 0.2656" / 1.122"
  {"6000 NSK",     7,  4.762f,  18.0f,   0.0f, kNsk},      // 10 x 26 x 8
  {"6001 NSK",     8,  4.762f,  20.0f,   0.0f, kNsk},      // 12 x 28 x 8
  {"6002 NSK",     9,  4.762f,  23.5f,   0.0f, kNsk},      // 15 x 32 x 9
  {"6200 NSK",     8,  4.762f,  20.0f,   0.0f, kNsk},      // 10 x 30 x 9
  {"6201 NSK",     7,  5.953f,  22.0f,   0.0f, kNsk},      // 12 x 32 x 10
  {"6202 NSK",     8,  5.953f,  25.0f,   0.0f, kNsk},      // 15 x 35 x 11
  {"6204 NSK",     8,  7.938f,  33.5f,   0.0f, kNsk},      // 20 x 47 x 14
  {"6206 NSK",     9,  9.525f,  46.0f,   0.0f, kNsk},      // 30 x 62 x 16
  {"6207 NSK",     9,  11.112f, 53.5f,   0.0f, kNsk},      // 35 x 72 x 17
  {"6208 NSK",     9,  11.906f, 60.0f,   0.0f, kNsk},      // 40 x 80 x 18
  {"6300 NSK",     6,  7.144f,  22.5f,   0.0f, kNsk},      // 10 x 35 x 11
  {"6302 NSK",     7,  7.938f,  28.5f,   0.0f, kNsk},      // 15 x 42 x 13
  {"6303 NSK",     7,  8.731f,  32.0f,   0.0f, kNsk},      // 17 x 47 x 14
  {"6304 NSK",     7,  9.525f,  36.0f,   0.0f, kNsk},      // 20 x 52 x 15
  {"6305 NSK",     8,  10.319f, 43.5f,   0.0f, kNsk},      // 25 x 62 x 17
  {"6306 NSK",     8,  11.906f, 51.0f,   0.0f, kNsk},      // 30 x 72 x 19
};
const uint8_t kLibCount = (uint8_t)(sizeof(kLib) / sizeof(kLib[0]));

const float kDegToRad = 0.017453292519943f;

void setNan(float out[BD_COUNT]) {
  for (uint8_t i = 0; i < BD_COUNT; ++i) out[i] = NAN;
}

// Same limits as the "m.brg.*" settings, plus the physical requirement d < D.
bool plausible(uint8_t balls, float d, float D, float deg) {
  return balls >= 3 && balls <= 100 && d > 0.0f && D > d &&
         deg >= 0.0f && deg < 60.0f;                // also rejects NaN
}

void orders(uint8_t balls, float d, float D, float deg, float out[BD_COUNT]) {
  if (!plausible(balls, d, D, deg)) { setNan(out); return; }
  const float r = (d / D) * cosf(deg * kDegToRad);
  const float half = 0.5f * (float)balls;
  out[BD_BPFO] = half * (1.0f - r);
  out[BD_BPFI] = half * (1.0f + r);
  out[BD_BSF]  = (D / (2.0f * d)) * (1.0f - r * r);   // spin; the ball defect shows at 2 x BSF
  out[BD_FTF]  = 0.5f * (1.0f - r);
}

} // namespace

uint8_t bearingLibraryCount() { return kLibCount; }

const BearingGeometry& bearingLibrary(uint8_t i) {
  return kLib[(i < kLibCount) ? i : 0];
}

uint8_t bearingOptionCount() { return (uint8_t)(2u + kLibCount); }

const char* bearingOptionLabel(uint8_t option) {
  if (option == 0) return "None";
  if (option == 1) return "Custom";
  const uint8_t i = (uint8_t)(option - 2u);
  return (i < kLibCount) ? kLib[i].name : "?";
}

void bearingOrders(const BearingGeometry& g, float out[BD_COUNT]) {
  orders(g.balls, g.ballDiaMm, g.pitchDiaMm, g.contactDeg, out);
}

bool resolveBearing(const BearingConfig& cfg, float out[BD_COUNT]) {
  if (cfg.libIndex == 0) { setNan(out); return false; }
  if (cfg.libIndex == 1) {
    orders(cfg.balls, cfg.ballDiaMm, cfg.pitchDiaMm, cfg.contactDeg, out);
  } else {
    const uint8_t i = (uint8_t)(cfg.libIndex - 2u);
    if (i >= kLibCount) { setNan(out); return false; }
    bearingOrders(kLib[i], out);
  }
  return out[BD_BPFO] == out[BD_BPFO];               // false if the geometry was rejected (NaN)
}

} // namespace mm
