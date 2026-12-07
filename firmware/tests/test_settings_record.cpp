// =============================================================================
//  MachineMedic - test_settings_record.cpp
//  Settings records of older firmware (core/SettingsRecord.cpp): a record of
//  settings version 2 (firmware 1.1.0 - 1.3.1) is built with the OLD struct
//  layout (SettingsV2 below, the 1.3.1 Settings.h verbatim), stored as its
//  616 bytes like Storage did, then read the way Storage::loadSettings()
//  reads it now: settingsRecordAdopt() on the raw bytes, settingsMigrate().
//  Calibration and machine profiles - everything the user entered - must
//  come through byte for byte; the version-3 fields get their defaults and
//  diag.auto is switched off.  Damaged and mismatched records are refused.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include <cmath>
#include <cstddef>
#include <cstring>
#include "src/config/Version.h"
#include "src/core/Settings.h"
#include "src/core/CorePrivate.h"

using namespace mm;

namespace {

// The settings struct of firmware 1.1.0 - 1.3.1 (settings versions 1 and 2),
// copied from that Settings.h.  MachineProfile and Calibration did not change.
struct SettingsV2 {
  uint32_t magic;
  uint16_t version;
  uint16_t size;
  uint32_t seq;
  uint8_t adxlEn, adxlRange;
  uint8_t adxlBus;
  uint16_t adxlOdr, adxlN;
  uint8_t imuEn, imuOdr, imuRange, imuGyro, imuMag;
  uint16_t imuN;
  uint8_t pdmEn, pdmGain;
  uint16_t pdmRate, pdmN;
  uint8_t xmicEn, xmicGain, xmicDetect;
  uint8_t xmicInput;
  uint16_t xmicRate, xmicN;
  uint8_t envEn;
  uint16_t envPeriodS;
  uint8_t fftWindow, fftAvg, fftAvgMode;
  float velLoHz, velHiHz, hfLoHz;
  float envALoHz, envAHiHz;
  float envMLoHz, envMHiHz;
  uint16_t audioFftN;
  uint8_t diagAuto, diagMinConf;
  uint8_t unitVel, unitAcc, unitFreq, unitTemp;
  uint8_t dispDriver, dispContrast, dispFlip, dispInvert, dispSplash, dispHome;
  uint16_t dispDimS, dispOffS, dispRefreshMs;
  uint8_t view[15];
  uint8_t encReverse, encAccel;
  uint16_t encSteps, encLongMs;
  uint8_t monAuto, logEn, logOnAlarm;
  uint16_t monGapS, logIntervalMin;
  uint8_t alarmEn, alarmLed, alarmLatch, alarmBuzzer;
  uint8_t bleEn;
  char bleName[MM_NAME_LEN];
  uint16_t bleLiveMs;
  uint16_t pwrSleepMin;
  uint8_t pwrLed, pwrChgDet, ledStatus;
  float pwrCutoffV;
  uint8_t activeProfile;
  MachineProfile profiles[MM_MAX_PROFILES];
  Calibration cal;
  uint32_t crc;
};
static_assert(sizeof(SettingsV2) == 616, "the 1.3.1 record was 616 bytes");
static_assert(sizeof(SettingsV2) == MM_SETTINGS_V2_SIZE, "SettingsRecord.cpp knows the old size");
static_assert(offsetof(SettingsV2, cal) == offsetof(Settings, cal) &&
              offsetof(SettingsV2, profiles) == offsetof(Settings, profiles) &&
              offsetof(SettingsV2, monAuto) == offsetof(Settings, monAuto) &&
              offsetof(SettingsV2, view) == offsetof(Settings, view) &&
              offsetof(SettingsV2, diagAuto) == offsetof(Settings, diagAuto) &&
              offsetof(SettingsV2, bleName) == offsetof(Settings, bleName) &&
              offsetof(SettingsV2, crc) == offsetof(Settings, diagSetup),
              "today's Settings starts with the old layout; the old crc sits where the new fields begin");

// A version-2 record as a 1.3.x device wrote it: user data everywhere.
SettingsV2 oldRecord(uint16_t version) {
  SettingsV2 o;
  std::memset(&o, 0, sizeof o);
  o.magic = core::SETTINGS_MAGIC;
  o.version = version;
  o.size = (uint16_t)sizeof(SettingsV2);
  o.seq = 4711;
  o.adxlEn = 1; o.adxlRange = 2; o.adxlOdr = 1600; o.adxlN = 4096;
  o.imuEn = 1; o.imuN = 512; o.pdmEn = 1; o.pdmGain = 26; o.pdmRate = 16000; o.pdmN = 4096;
  o.xmicEn = 1; o.xmicGain = 1; o.xmicDetect = 1; o.xmicInput = 1; o.xmicRate = 32000; o.xmicN = 8192;
  o.envEn = 1; o.envPeriodS = 7;
  o.fftWindow = 3; o.fftAvg = 4; o.fftAvgMode = 1;
  o.velLoHz = 2.0f; o.velHiHz = 900.0f; o.hfLoHz = 300.0f;
  o.envALoHz = 160.0f; o.envAHiHz = 370.0f; o.envMLoHz = 2500.0f; o.envMHiHz = 7000.0f;
  o.audioFftN = 2048; o.diagAuto = 1; o.diagMinConf = 55;
  o.dispDriver = 2; o.dispContrast = 180; o.dispHome = 2; o.dispDimS = 45; o.dispOffS = 240; o.dispRefreshMs = 120;
  for (int i = 0; i < 15; ++i) o.view[i] = (uint8_t)(i % 4 != 1);       // some screens switched off
  o.encSteps = 4; o.encLongMs = 700;
  o.monAuto = 1; o.logEn = 1; o.logOnAlarm = 0; o.monGapS = 30; o.logIntervalMin = 15;
  o.alarmEn = 1; o.alarmLed = 1; o.alarmLatch = 1;
  o.bleEn = 1;
  std::strcpy(o.bleName, "Shop floor 3");
  o.bleLiveMs = 800; o.pwrSleepMin = 20; o.pwrLed = 1; o.ledStatus = 1; o.pwrCutoffV = 3.45f;
  o.activeProfile = 2;
  const char* names[MM_MAX_PROFILES] = { "Pump 1", "Fan North", "Compressor 3", "Gearbox 4" };
  for (uint8_t p = 0; p < MM_MAX_PROFILES; ++p) {
    MachineProfile& m = o.profiles[p];
    std::strcpy(m.name, names[p]);
    m.type = (uint8_t)(1 + p); m.isoClass = p; m.speedMode = (uint8_t)(p & 1); m.point = p;
    m.rpm = 1480.0f + 500.0f * p; m.rpmTolPct = 15.0f; m.lineHz = p == 1 ? 60 : 50; m.motorPoles = 4;
    m.gearTeeth = (uint16_t)(p == 3 ? 23 : 0); m.blades = (uint8_t)(p == 1 ? 6 : 0); m.axialOpt = (uint8_t)(p % 4);
    m.bearing.libIndex = (uint8_t)(2 + p); m.bearing.balls = 9; m.bearing.ballDiaMm = 7.94f;
    m.bearing.pitchDiaMm = 39.04f; m.bearing.contactDeg = 0.0f;
    m.alarmMode = (uint8_t)(p & 1); m.velWarn = 2.8f + p; m.velAlarm = 7.1f + p; m.accWarn = 1.0f; m.accAlarm = 3.0f;
    m.kurtWarn = 4.5f; m.crestWarn = 6.5f; m.dbWarn = 88.0f; m.tempWarn = 60.0f; m.anomalyWarn = 3.5f;
  }
  Calibration& c = o.cal;
  c.adxlOffset[0] = 0.0123f; c.adxlOffset[1] = -0.0345f; c.adxlOffset[2] = 0.0517f;
  c.adxlGain[0] = 1.0112f; c.adxlGain[1] = 0.9934f; c.adxlGain[2] = 1.0207f;
  c.imuOffset[0] = -0.002f; c.imuOffset[1] = 0.004f; c.imuOffset[2] = 0.011f;
  c.imuGain[0] = c.imuGain[1] = c.imuGain[2] = 1.0f;
  c.xmicDb = 112.3f; c.pdmDb = 127.7f; c.pdmCalGain = 24; c.battScale = 2.041f;
  c.adxlCalType = 2; c.adxlCalUnix = 1795000000u; c.micCalUnix = 1795100000u;
  o.crc = core::crc32(&o, offsetof(SettingsV2, crc));
  return o;
}

// Storage::loadSettings(): the record's bytes into a Settings whose tail is
// whatever the stack held (here: a pattern that must not survive).
Settings readBack(const void* record, size_t bytes) {
  Settings s;
  std::memset(&s, 0xA5, sizeof s);
  std::memcpy(&s, record, bytes);
  return s;
}

bool userDataKept(const Settings& s, const SettingsV2& o) {
  return std::memcmp(&s.cal, &o.cal, sizeof o.cal) == 0 &&
         std::memcmp(s.profiles, o.profiles, sizeof o.profiles) == 0 &&
         s.activeProfile == o.activeProfile && std::strcmp(s.bleName, o.bleName) == 0 &&
         std::memcmp(s.view, o.view, sizeof o.view) == 0 && s.adxlOdr == o.adxlOdr && s.fftAvg == o.fftAvg &&
         s.velLoHz == o.velLoHz && s.diagMinConf == o.diagMinConf && s.monGapS == o.monGapS &&
         s.dispDriver == o.dispDriver && s.pwrCutoffV == o.pwrCutoffV && s.xmicInput == o.xmicInput;
}

} // namespace

MM_TEST(settings_v2_record_upgrades_with_calibration_and_profiles) {
  const SettingsV2 o = oldRecord(2);
  Settings s = readBack(&o, sizeof o);
  CHECK(settingsRecordAdopt(s, sizeof o));
  CHECK(userDataKept(s, o));
  CHECK(s.version == 2 && s.seq == o.seq);
  CHECK(s.size == sizeof(Settings));               // the struct is whole again ...
  CHECK(s.crc == core::crc32(&s, offsetof(Settings, crc)));
  CHECK(s.diagSetup == 0 && s.viewExt[0] == 0 && s.viewExt[1] == 0 && s.viewExt[2] == 0);   // ... the new tail zeroed
  for (uint8_t i = 0; i < MM_BANDS; ++i) CHECK(s.bandEdge[i] == 0.0f);

  CHECK(settingsMigrate(s));
  CHECK(s.version == MM_SETTINGS_VERSION);
  CHECK(userDataKept(s, o));                       // nothing the user entered changed
  CHECK(s.diagAuto == 0);                          // "Start at power-up": off (was "auto diagnose": on)
  CHECK(s.monAuto == 1);                           // set on 1.1.0 or later: kept
  CHECK(s.diagSetup == DIAG_SETUP_AUTO);
  CHECK(settingsViewOn(s, VIEW_BANDS) && settingsViewOn(s, VIEW_PEAKS) && s.viewExt[2] == 0);
  for (uint8_t i = 0; i < MM_BANDS; ++i) CHECK(s.bandEdge[i] == MM_BAND_EDGE_DEFAULT[i]);
  CHECK(!settingsMigrate(s));                      // once is enough
  mmtest::note("v2 record %u bytes -> current %u bytes, calibration and %u profiles kept",
               (unsigned)sizeof o, (unsigned)sizeof(Settings), (unsigned)MM_MAX_PROFILES);
}

MM_TEST(settings_v1_record_also_switches_auto_record_off) {
  const SettingsV2 o = oldRecord(1);               // firmware 1.0.0: same layout, version 1
  Settings s = readBack(&o, sizeof o);
  CHECK(settingsRecordAdopt(s, sizeof o));
  CHECK(settingsMigrate(s));
  CHECK(s.version == MM_SETTINGS_VERSION && s.monAuto == 0 && s.diagAuto == 0);
  CHECK(std::memcmp(&s.cal, &o.cal, sizeof o.cal) == 0);
  CHECK(std::memcmp(s.profiles, o.profiles, sizeof o.profiles) == 0);
}

MM_TEST(settings_damaged_or_mismatched_records_are_refused) {
  SettingsV2 o = oldRecord(2);
  {  // one flipped calibration byte: CRC mismatch
    SettingsV2 bad = o;
    reinterpret_cast<uint8_t*>(&bad.cal)[5] ^= 0x10;
    Settings s = readBack(&bad, sizeof bad);
    CHECK(!settingsRecordAdopt(s, sizeof bad));
  }
  {  // wrong magic
    SettingsV2 bad = o;
    bad.magic ^= 1u;
    bad.crc = core::crc32(&bad, offsetof(SettingsV2, crc));
    Settings s = readBack(&bad, sizeof bad);
    CHECK(!settingsRecordAdopt(s, sizeof bad));
  }
  {  // an old-size record that claims version 3, and one from the future
    for (uint16_t v : { (uint16_t)3, (uint16_t)9, (uint16_t)0 }) {
      SettingsV2 bad = o;
      bad.version = v;
      bad.crc = core::crc32(&bad, offsetof(SettingsV2, crc));
      Settings s = readBack(&bad, sizeof bad);
      CHECK(!settingsRecordAdopt(s, sizeof bad));
    }
  }
  {  // a size field that does not match the slot it was read from
    Settings s = readBack(&o, sizeof o);
    CHECK(!settingsRecordAdopt(s, sizeof(Settings)));
    CHECK(!settingsRecordAdopt(s, 600));
  }
}

MM_TEST(settings_current_record_round_trip) {
  // A version-3 record (what 1.4.0 writes) is taken as it is.
  const SettingsV2 o = oldRecord(2);
  Settings cur = readBack(&o, sizeof o);
  CHECK(settingsRecordAdopt(cur, sizeof o));
  CHECK(settingsMigrate(cur));
  cur.bandEdge[3] = 2.5f;                          // a user edit after the upgrade
  cur.crc = core::crc32(&cur, offsetof(Settings, crc));
  Settings s = readBack(&cur, sizeof cur);
  CHECK(settingsRecordAdopt(s, sizeof cur));
  CHECK(std::memcmp(&s, &cur, sizeof cur) == 0);
  CHECK(!settingsMigrate(s));
  cur.version = 2;                                 // version 2 in the new layout: never written
  cur.crc = core::crc32(&cur, offsetof(Settings, crc));
  Settings t = readBack(&cur, sizeof cur);
  CHECK(!settingsRecordAdopt(t, sizeof cur));
}
