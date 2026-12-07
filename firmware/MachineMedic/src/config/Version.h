// =============================================================================
//  MachineMedic - Version.h
//  Firmware, protocol and settings-layout versions.  Keep MM_FW_VERSION in step
//  with CHANGELOG.md; MM_PROTOCOL_VERSION is the "proto" field of HELLO
//  (docs/protocol.md).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once

#define MM_PRODUCT_NAME      "MachineMedic"
#define MM_FW_VERSION        "1.4.0"
#define MM_FW_VERSION_MAJOR  1
#define MM_FW_VERSION_MINOR  4
#define MM_FW_VERSION_PATCH  0
#define MM_PROTOCOL_VERSION  1          // docs/protocol.md
// Settings records: bump MM_SETTINGS_VERSION when the meaning of a stored
// value changes, and settingsMigrate() upgrades older records
// (MM_SETTINGS_MIN_VERSION and up) instead of dropping them, so calibration
// and profiles survive a firmware update.  New fields are only ever APPENDED
// (directly before Settings::crc): a record of an older layout is read by
// copying the common prefix (core/SettingsRecord.cpp, which knows every
// layout: MM_SETTINGS_V2_SIZE).  Any other size falls back to the defaults.
//   1  firmware 1.0.0
//   2  firmware 1.1.0: mon.auto ("Auto record") defaults to off
//   3  firmware 1.4.0: layout + 28 bytes (diag.setup, view.bands, view.peaks,
//      band.e0..e5); diag.auto now means "start Automatic Diagnostic at
//      power-up" and is switched off (manual analysis first)
#define MM_SETTINGS_VERSION      3
#define MM_SETTINGS_MIN_VERSION  1
#define MM_SETTINGS_V3_VERSION   3      // first version of the current layout
#define MM_BUILD_DATE        __DATE__ " " __TIME__
