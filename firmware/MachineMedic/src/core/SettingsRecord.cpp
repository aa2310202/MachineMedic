// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - SettingsRecord.cpp
//  Settings records of older firmware: their layouts and the upgrade of what
//  they mean (Version.h).  Calibration and machine profiles must survive a
//  firmware update, so a record is never dropped just because it is old.
//
//  Layouts.  New fields are only ever appended directly before Settings::crc,
//  so every older layout is a prefix of the current one:
//    versions 1-2  (firmware 1.0.0 - 1.3.1)  MM_SETTINGS_V2_SIZE = 616 bytes
//    version  3    (firmware 1.4.0)          sizeof(Settings)     = 644 bytes
//  settingsRecordAdopt() checks a record read from flash (magic, size,
//  version, CRC) and turns an old layout into the current one in place: the
//  common prefix stays, the appended fields are zeroed, and settingsMigrate()
//  then gives them their defaults.  Storage.cpp finds old records with their
//  own slot size (Storage.h).
//
//  No Arduino dependency: the host unit tests compile this file
//  (firmware/tests/test_settings_record.cpp).
// =============================================================================
#include "Settings.h"

#include <string.h>

#include "CorePrivate.h"
#include "../config/Version.h"

namespace mm {

static_assert(MM_SETTINGS_V2_SIZE % 4 == 0 && sizeof(Settings) % 4 == 0, "records are whole flash words");
static_assert(sizeof(Settings) > MM_SETTINGS_V2_SIZE, "the current layout extends the version 1-2 one");

namespace {

uint32_t crcOf(const Settings& s, uint32_t bytes) { return core::crc32(&s, bytes); }

} // namespace

bool settingsRecordAdopt(Settings& s, uint32_t recordBytes) {
  if (s.magic != core::SETTINGS_MAGIC) return false;
  if (recordBytes == sizeof(Settings)) {
    if (s.size != sizeof(Settings) || s.version < MM_SETTINGS_V3_VERSION || s.version > MM_SETTINGS_VERSION) return false;
    return crcOf(s, offsetof(Settings, crc)) == s.crc;
  }
  if (recordBytes == MM_SETTINGS_V2_SIZE) {
    if (s.size != MM_SETTINGS_V2_SIZE || s.version < MM_SETTINGS_MIN_VERSION || s.version >= MM_SETTINGS_V3_VERSION) {
      return false;
    }
    const uint32_t body = MM_SETTINGS_V2_SIZE - sizeof(uint32_t);    // everything before the old crc
    uint32_t stored = 0;
    memcpy(&stored, reinterpret_cast<const uint8_t*>(&s) + body, sizeof stored);
    if (crcOf(s, body) != stored) return false;
    // The old crc word sits where the appended fields start: clear them all
    // (settingsMigrate() writes their defaults) and make the struct whole.
    memset(reinterpret_cast<uint8_t*>(&s) + body, 0, sizeof(Settings) - body);
    s.size = static_cast<uint16_t>(sizeof(Settings));
    s.crc = crcOf(s, offsetof(Settings, crc));
    return true;
  }
  return false;
}

// Each step upgrades the meaning of what an older firmware stored.
bool settingsMigrate(Settings& s) {
  if (s.version >= MM_SETTINGS_VERSION) return false;
  if (s.version < 2) {
    // 1.0.0 shipped with "Auto start" on, so every device began recording at
    // power-up.  Recording now waits for Record; the user can turn it back
    // on (Record > Auto record), which saves a newer record.
    s.monAuto = 0;
  }
  if (s.version < 3) {
    // 1.4.0: manual analysis first.  "diag.auto" used to mean "run the
    // diagnosis after every capture" (on by default); it now starts
    // Automatic Diagnostic at power-up and is off, like on a new device.
    // The fields appended in version 3 (zero in an adopted old record) get
    // their defaults.
    s.diagAuto = 0;
    s.diagSetup = DIAG_SETUP_AUTO;
    s.viewExt[VIEW_BANDS - MM_VIEW_V2_COUNT] = 1;
    s.viewExt[VIEW_PEAKS - MM_VIEW_V2_COUNT] = 1;
    s.viewExt[2] = 0;
    for (uint8_t i = 0; i < MM_BANDS; ++i) s.bandEdge[i] = MM_BAND_EDGE_DEFAULT[i];
  }
  s.version = MM_SETTINGS_VERSION;
  return true;
}

} // namespace mm
