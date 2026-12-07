// =============================================================================
//  MachineMedic - Bearings.h
//  Rolling-element bearing defect frequencies.
//    BPFO = n/2 * (1 - d/D cos a)        outer-race ball pass
//    BPFI = n/2 * (1 + d/D cos a)        inner-race ball pass
//    BSF  = D/(2d) * (1 - (d/D cos a)^2) ball spin (a ball defect shows at 2*BSF)
//    FTF  = 1/2 * (1 - d/D cos a)        cage (fundamental train)
//  all as multiples of shaft speed (orders).  The library only contains
//  geometries verified from published sources (see docs/diagnostics.md).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "../core/Types.h"
#include "../core/Settings.h"

namespace mm {

struct BearingGeometry {
  const char* name;      // e.g. "6205-2RS (SKF)"
  uint8_t balls;
  float ballDiaMm;
  float pitchDiaMm;
  float contactDeg;
  const char* source;    // provenance note
};

uint8_t bearingLibraryCount();
const BearingGeometry& bearingLibrary(uint8_t i);
// Settings "m.brg" option labels: [0]="None", [1]="Custom", [2+i]=library[i].name
uint8_t bearingOptionCount();
const char* bearingOptionLabel(uint8_t option);
// Orders for a geometry (out[BD_BPFO..BD_FTF]).
void bearingOrders(const BearingGeometry& g, float out[BD_COUNT]);
// Resolve the profile's bearing selection. false if none / invalid geometry.
bool resolveBearing(const BearingConfig& cfg, float out[BD_COUNT]);

} // namespace mm
