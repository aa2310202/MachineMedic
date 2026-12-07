// =============================================================================
//  MachineMedic - Iso.h
//  ISO 10816-1 / ISO 10816-3 vibration severity zones (velocity RMS, mm/s,
//  10-1000 Hz).  Zone A: new machines, B: unrestricted long-term operation,
//  C: restricted operation, D: damage may occur.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>

namespace mm {

enum IsoZone : uint8_t { ZONE_A = 0, ZONE_B = 1, ZONE_C = 2, ZONE_D = 3, ZONE_NA = 255 };

// Zone boundaries for an IsoClass: ab (A/B), bc (B/C), cd (C/D) in mm/s.
void isoLimits(uint8_t isoClass, float& ab, float& bc, float& cd);
uint8_t isoZone(float velRmsMms, uint8_t isoClass);       // ZONE_NA if NAN
const char* isoZoneName(uint8_t zone);                    // "A".."D", "-"
const char* isoZoneMeaning(uint8_t zone);                 // "Good", "Acceptable", "Unsatisfactory", "Unacceptable"
const char* isoClassName(uint8_t isoClass);               // short label
// Position 0..1 across the class scale (0 at 0 mm/s, 1 at 1.5 x C/D) for gauges.
float isoGaugePosition(float velRmsMms, uint8_t isoClass);

} // namespace mm
