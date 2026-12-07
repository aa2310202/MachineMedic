// =============================================================================
//  MachineMedic - Menu.h  (private to src/ui)
//  Data model of the menu system.  Menus are const tables (MenuTree.cpp) of
//  items; a SETTING item only names a SettingId - its label, value text,
//  editor type, limits, step, options, unit and footer help all come from the
//  settings registry (core/Settings.h), so adding a setting to a menu is a
//  single table row.  ACTION items call App methods, INFO items open
//  read-only pages (InfoPages.cpp), SCREEN items jump to a live screen.
//
//  Settings flagged SF_ADVANCED are hidden from a menu's normal list and
//  collected behind an automatic "Advanced >" row (unless the menu contains
//  nothing else).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>

namespace mm {
namespace ui {

enum ItemKind : uint8_t {
  IK_SUBMENU = 0,   // sub   -> menu to open
  IK_SETTING,       // arg   -> SettingId
  IK_ACTION,        // arg   -> ActionId
  IK_INFO,          // arg   -> InfoId
  IK_SCREEN,        // arg   -> live ScreenId
  IK_DIAG,          // diagnosis findings list
  IK_SENSOR         // arg   -> SensorId: value = record state, click = sensor on / off
};

enum ItemFlag : uint8_t {
  IF_CONFIRM = 0x01   // ask "Are you sure?" before running the action
};

// Visibility conditions (evaluated every frame, see Menu.cpp itemVisible())
enum ItemCond : uint8_t {
  IC_ALWAYS = 0,
  IC_BRG_CUSTOM,      // custom bearing geometry selected
  IC_SPEED_AUTO,      // automatic speed detection (RPM tolerance only matters then)
  IC_STREAMING,       // a raw stream is running
  IC_ALARM_CUSTOM     // custom alarm thresholds selected (vel/acc limits only matter then)
};

struct Menu;

struct MenuItem {
  uint8_t kind;          // ItemKind
  uint8_t flags;         // ItemFlag bits
  uint8_t cond;          // ItemCond
  uint16_t arg;          // SettingId / ActionId / InfoId / ScreenId
  const char* label;     // nullptr -> registry label (SETTING items)
  const Menu* sub;       // IK_SUBMENU
  const char* help;      // footer text; nullptr -> registry help (SETTING items)
};

enum MenuTitle : uint8_t { MT_STATIC = 0, MT_PROFILE = 1 };

struct Menu {
  const char* title;
  const MenuItem* items;
  uint8_t count;
  uint8_t titleKind;     // MenuTitle
};

// ------------------------------------------------------------------ actions --
enum ActionId : uint16_t {
  ACT_MEASURE = 0,
  ACT_RECORD,             // start / stop recording (App MONITOR mode); label follows the state
  ACT_HOLD,
  ACT_BUMP, ACT_BASELINE, ACT_BASELINE_CLEAR, ACT_SELFTEST,
  ACT_STREAM_ADXL, ACT_STREAM_IMU, ACT_STREAM_XMIC, ACT_STREAM_PDM, ACT_STREAM_STOP,
  ACT_CAL_ADXL_FLAT, ACT_CAL_ADXL_6PT, ACT_CAL_ADXL_REF, ACT_CAL_IMU_FLAT,
  ACT_CAL_XMIC, ACT_CAL_PDM, ACT_CAL_BATT, ACT_CAL_RESET,
  ACT_LOG_NOW, ACT_LOG_CLEAR,
  ACT_ALARM_ACK,
  ACT_SLEEP, ACT_SAVE, ACT_DEFAULTS, ACT_FACTORY, ACT_REBOOT, ACT_BOOTLOADER,
  ACT_PROFILE,            // opens the profile picker
  ACT_AUTODIAG,           // start / stop Automatic Diagnostic; label follows the state
  ACT_AUTODIAG_STATUS,    // status row: value Off / Running, click explains
  ACT_COUNT
};

// --------------------------------------------------------------- info pages --
enum InfoId : uint16_t {
  INFO_ABOUT = 0, INFO_BATTERY, INFO_CAL, INFO_BEARING, INFO_LOG, INFO_LOGVIEW,
  INFO_BLE, INFO_ADXL, INFO_IMU, INFO_XMIC, INFO_PDM, INFO_ENV, INFO_ENCODER,
  INFO_NOTASSESS, INFO_BUMP, INFO_BASELINE, INFO_SELFTEST, INFO_STORAGE,
  INFO_COUNT
};

extern const Menu kMainMenu;
extern const Menu kRecordMenu;   // Record page: start / stop and the sensors it records

} // namespace ui
} // namespace mm
