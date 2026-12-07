// =============================================================================
//  MachineMedic - Iso.cpp
//  ISO vibration severity zones (broadband velocity RMS, mm/s).
//
//  Tables (zone boundaries A/B, B/C, C/D):
//    ISO 10816-1:1995 Annex B (= ISO 2372 legacy classes), 10..1000 Hz
//      Class I    0.71 / 1.8 / 4.5    small machines, motors up to 15 kW
//      Class II   1.12 / 2.8 / 7.1    medium 15-75 kW (<= 300 kW on special foundations)
//      Class III  1.8  / 4.5 / 11.2   large, rigid foundations
//      Class IV   2.8  / 7.1 / 18     large, soft foundations
//    ISO 10816-3:2009 (now ISO 20816-3:2022), machines > 15 kW
//      Group 2 (15-300 kW)    rigid 1.4 / 2.8 / 4.5    flexible 2.3 / 4.5 / 7.1
//      Group 1 (300 kW-50 MW) rigid 2.3 / 4.5 / 7.1    flexible 3.5 / 7.1 / 11.0
//  ISO 10816-1 was superseded by ISO 20816-1:2016; the class table is kept as
//  the legacy guidance it still is for small machines (ISO 10816-3 does not
//  cover machines below 15 kW).  A support is "rigid" when the lowest natural
//  frequency of machine + support is >= 1.25 x the main excitation frequency.
//
//  Zone assignment: a value equal to a boundary belongs to the lower zone
//  (zone A is "up to and including" the A/B value).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Iso.h"
#include <math.h>
#include "../core/Settings.h"

namespace mm {

namespace {

struct IsoRow {
  float ab, bc, cd;
  const char* name;      // same text as the "m.iso" setting option labels
};

const IsoRow kIso[ISO_CLASS_COUNT] = {
  {0.71f, 1.8f, 4.5f,  "ISO I <15kW"},           // ISO_CLASS_I
  {1.12f, 2.8f, 7.1f,  "ISO II 15-75kW"},        // ISO_CLASS_II
  {1.8f,  4.5f, 11.2f, "ISO III large rigid"},   // ISO_CLASS_III
  {2.8f,  7.1f, 18.0f, "ISO IV large soft"},     // ISO_CLASS_IV
  {1.4f,  2.8f, 4.5f,  "G2 rigid"},              // ISO3_G2_RIGID
  {2.3f,  4.5f, 7.1f,  "G2 flexible"},           // ISO3_G2_FLEX
  {2.3f,  4.5f, 7.1f,  "G1 rigid"},              // ISO3_G1_RIGID
  {3.5f,  7.1f, 11.0f, "G1 flexible"},           // ISO3_G1_FLEX
};

} // namespace

void isoLimits(uint8_t isoClass, float& ab, float& bc, float& cd) {
  if (isoClass >= ISO_CLASS_COUNT) {               // unknown class: no limits
    ab = bc = cd = NAN;
    return;
  }
  ab = kIso[isoClass].ab;
  bc = kIso[isoClass].bc;
  cd = kIso[isoClass].cd;
}

uint8_t isoZone(float velRmsMms, uint8_t isoClass) {
  if (velRmsMms != velRmsMms || isoClass >= ISO_CLASS_COUNT) return ZONE_NA;   // NaN
  const IsoRow& r = kIso[isoClass];
  if (velRmsMms <= r.ab) return ZONE_A;
  if (velRmsMms <= r.bc) return ZONE_B;
  if (velRmsMms <= r.cd) return ZONE_C;
  return ZONE_D;
}

const char* isoZoneName(uint8_t zone) {
  static const char* const kNames[4] = {"A", "B", "C", "D"};
  return (zone < 4) ? kNames[zone] : "-";
}

const char* isoZoneMeaning(uint8_t zone) {
  static const char* const kMeaning[4] = {"Good", "Acceptable", "Unsatisfactory", "Unacceptable"};
  return (zone < 4) ? kMeaning[zone] : "-";
}

const char* isoClassName(uint8_t isoClass) {
  return (isoClass < ISO_CLASS_COUNT) ? kIso[isoClass].name : "?";
}

float isoGaugePosition(float velRmsMms, uint8_t isoClass) {
  // Linear scale so that the zone bands of a gauge can be drawn at
  // isoGaugePosition(ab/bc/cd) and the needle at isoGaugePosition(v).
  if (!(velRmsMms > 0.0f) || isoClass >= ISO_CLASS_COUNT) return 0.0f;
  const float p = velRmsMms / (1.5f * kIso[isoClass].cd);
  return (p > 1.0f) ? 1.0f : p;
}

} // namespace mm
