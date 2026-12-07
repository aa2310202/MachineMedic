// =============================================================================
//  MachineMedic - Storage.h
//  Internal-flash persistence via mbed::FlashIAP in the top 64 KB of flash
//  (MM_FLASH_REGION_START .. +MM_FLASH_REGION_SIZE, 4 KB pages):
//
//    page 0  settings bank A   \  A/B with sequence number + CRC32: a power
//    page 1  settings bank B   /  loss during save never loses settings
//    page 2  baselines         4 x 1 KB slots (one per machine profile)
//    page 3  bump results      4 x 256 B slots + reserved
//    page 4..15 trend log      ring buffer of 32-byte LogRecord (12 pages,
//                              128 records/page = 1536 records)
//
//  begin() refuses to touch flash if the program image overlaps the region
//  (checked with linker symbols) - storage is then disabled (RAM only).
//  NOTE: erasing a page stalls the CPU ~85 ms.  Callers (App) must only write
//  while no capture is running.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include "Settings.h"
#include "Types.h"

namespace mm {

struct BaselineModel;   // analysis/Baseline.h

#pragma pack(push, 1)
// One trend-log entry (exactly 32 bytes).  Scaled integers; 0xFFFF / INT16_MIN
// / 0xFF mean "not available".
struct LogRecord {
  uint32_t time;          // unix seconds if (flags & LOGF_TIME_VALID) else seconds since boot
  uint8_t  profile;       // 0..3
  uint8_t  point;         // MeasurementPoint
  uint8_t  flags;         // LogFlags
  uint8_t  level;         // Severity of the diagnosis (0 without one)
  uint16_t velRms_x100;   // mm/s x100 (overall, ISO)
  uint16_t accRms_x1000;  // g x1000
  uint16_t accPeak_x1000; // g x1000
  uint16_t kurt_x100;
  uint16_t crest_x100;
  uint16_t rpm;           // RPM (0 = unknown)
  uint16_t amp1x_x100;    // mm/s x100
  uint16_t amp2x_x100;    // mm/s x100
  uint8_t  topFault;      // FaultId of top finding (0 none, or no diagnosis)
  uint8_t  topConf;       // its confidence 0..100
  uint16_t micDbA_x10;    // external (or PDM) mic dB(A) x10, 0xFFFF n/a
  int16_t  temp_x100;     // deg C x100, INT16_MIN n/a
  uint8_t  health;        // 0..100, 0xFF n/a: no diagnosis (Automatic Diagnostic off, 1.4.0)
  uint8_t  anomaly_x10;   // baseline anomaly x10 (0xFF n/a, saturates at 254)
};
#pragma pack(pop)
static_assert(sizeof(LogRecord) == 32, "LogRecord must be 32 bytes");

// Bits 6 and 7 of LogRecord::flags are used internally by Storage (commit
// marker, ring lap) and cleared by logRead(): LogFlags must stay within 0x3F.
enum LogFlags : uint8_t {
  LOGF_TIME_VALID = 0x01,
  LOGF_ALARM      = 0x02,
  LOGF_MANUAL     = 0x04,   // user-requested measurement
  LOGF_BASELINE   = 0x08,   // a baseline model existed
  LOGF_XMIC       = 0x10,   // micDbA from the external mic (else PDM)
};

namespace storage {

bool begin();                 // init FlashIAP, validate region; false -> RAM-only mode
bool available();             // true if flash persistence is active
uint32_t programEnd();        // first address after the sketch image (diagnostics)

// settings (A/B banks, newest valid wins; records of the version 1-2 layout
// are found in their own slot size and adopted, see SettingsRecord.cpp)
bool loadSettings(Settings& out);           // false -> caller should load defaults;
                                            // true -> run settingsMigrate() on it
bool saveSettings(Settings& s);             // updates seq + crc; appends to the newest bank while it
                                            // has a blank slot, else erases + writes the older bank
                                            // (the newest valid record is never erased)

// per-profile blobs
bool loadBaseline(uint8_t profile, BaselineModel& out);
bool saveBaseline(uint8_t profile, const BaselineModel& m);
bool clearBaseline(uint8_t profile);
bool loadBump(uint8_t profile, BumpResult& out);
bool saveBump(uint8_t profile, const BumpResult& r);

// trend log ring buffer
bool logAppend(const LogRecord& r);         // erases the oldest page when wrapping
uint16_t logCount();                        // records currently stored
uint16_t logCapacity();
bool logRead(uint16_t index, LogRecord& out); // 0 = oldest; false for a slot torn by a power
                                              // loss during its write -> skip that index
bool logClear();

// erase everything (factory reset)
bool eraseAll();

} // namespace storage
} // namespace mm
