// =============================================================================
//  MachineMedic - MenuTree.cpp
//  The complete OLED menu tree (docs/architecture.md "Main menu tree") as
//  const tables.  SETTING rows only name a SettingId: label, value, editor,
//  limits, unit and footer help come from the settings registry, so a new
//  setting appears in a menu by adding one SET() line.  Settings flagged
//  SF_ADVANCED are moved behind an automatic "Advanced" row by the engine.
//  Tables are defined leaves first so no forward declarations are needed.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Menu.h"
#include "UiInternal.h"

namespace mm {
namespace ui {

#define SET(id)                 { IK_SETTING, 0, IC_ALWAYS, (uint16_t)(id), nullptr, nullptr, nullptr }
#define SETC(id, cond)          { IK_SETTING, 0, cond, (uint16_t)(id), nullptr, nullptr, nullptr }
#define SETL(id, label)         { IK_SETTING, 0, IC_ALWAYS, (uint16_t)(id), label, nullptr, nullptr }
#define SUB(label, menu, help)  { IK_SUBMENU, 0, IC_ALWAYS, 0, label, &menu, help }
#define ACT(act, label, help)   { IK_ACTION, 0, IC_ALWAYS, act, label, nullptr, help }
#define ACTC(act, label, help)  { IK_ACTION, IF_CONFIRM, IC_ALWAYS, act, label, nullptr, help }
#define ACTIF(act, label, cond, help) { IK_ACTION, 0, cond, act, label, nullptr, help }
#define INFO(id, label, help)   { IK_INFO, 0, IC_ALWAYS, id, label, nullptr, help }
#define SCREEN(id)              { IK_SCREEN, 0, IC_ALWAYS, id, nullptr, nullptr, nullptr }
#define SCREENL(id, label, help) { IK_SCREEN, 0, IC_ALWAYS, id, label, nullptr, help }
#define SENSOR(s, label, help)  { IK_SENSOR, 0, IC_ALWAYS, s, label, nullptr, help }
#define COUNT(a)                ((uint8_t)(sizeof(a) / sizeof((a)[0])))

namespace {

// ------------------------------------------------------------ Live views ---
const MenuItem kLiveJumpItems[] = {
  SCREEN(SCR_DASH), SCREEN(SCR_OVERVIEW), SCREEN(SCR_WAVE), SCREEN(SCR_SPECTRUM),
  SCREEN(SCR_PEAKS), SCREEN(SCR_ENVELOPE), SCREEN(SCR_ORDERS), SCREEN(SCR_BANDS),
  SCREEN(SCR_AXES), SCREEN(SCR_ISO), SCREEN(SCR_DIAG), SCREEN(SCR_ACOUSTIC),
  SCREEN(SCR_MICSPEC), SCREEN(SCR_WATERFALL), SCREEN(SCR_TREND), SCREEN(SCR_ENVIRON),
  SCREEN(SCR_LEVEL), SCREEN(SCR_SYSTEM),
};
const Menu kLiveJump = { "Live views", kLiveJumpItems, COUNT(kLiveJumpItems), MT_STATIC };

// --------------------------------------------------------------- Machine ---
const MenuItem kBearingItems[] = {
  SET(SID_M_BEARING),
  SETC(SID_M_BRG_N, IC_BRG_CUSTOM),
  SETC(SID_M_BRG_D, IC_BRG_CUSTOM),
  SETC(SID_M_BRG_PD, IC_BRG_CUSTOM),
  SETC(SID_M_BRG_ANG, IC_BRG_CUSTOM),
  INFO(INFO_BEARING, "Defect orders", "BPFO, BPFI, BSF, FTF of the selected bearing"),
};
const Menu kBearing = { "Bearing", kBearingItems, COUNT(kBearingItems), MT_STATIC };

const MenuItem kThresholdItems[] = {
  SET(SID_M_ALARMMODE),
  SETC(SID_M_VEL_WARN, IC_ALARM_CUSTOM),
  SETC(SID_M_VEL_ALARM, IC_ALARM_CUSTOM),
  SETC(SID_M_ACC_WARN, IC_ALARM_CUSTOM),
  SETC(SID_M_ACC_ALARM, IC_ALARM_CUSTOM),
  SET(SID_M_KURT_WARN),
  SET(SID_M_CREST_WARN),
  SET(SID_M_DB_WARN),
  SET(SID_M_TEMP_WARN),
  SET(SID_M_ANOM_WARN),
};
const Menu kThresholds = { "Thresholds", kThresholdItems, COUNT(kThresholdItems), MT_STATIC };

const MenuItem kMachineItems[] = {
  ACT(ACT_PROFILE, "Profile", "Four machines with their own settings and baseline"),
  SET(SID_M_NAME),
  SET(SID_M_TYPE),
  SET(SID_M_POINT),
  SET(SID_M_ISO),
  SET(SID_M_SPEEDMODE),
  SET(SID_M_RPM),
  SETC(SID_M_RPMTOL, IC_SPEED_AUTO),
  SET(SID_M_LINE),
  SET(SID_M_POLES),
  SET(SID_M_TEETH),
  SET(SID_M_BLADES),
  SET(SID_M_AXIAL),
  SUB("Bearing", kBearing, "Bearing model or geometry for defect frequencies"),
  SUB("Thresholds", kThresholds, "Warning and alarm limits of this machine"),
};
const Menu kMachine = { "Machine", kMachineItems, COUNT(kMachineItems), MT_PROFILE };

// --------------------------------------------------------------- Sensors ---
const MenuItem kAdxlItems[] = {
  SET(SID_ADXL_EN), SET(SID_ADXL_RANGE), SET(SID_ADXL_ODR), SET(SID_ADXL_N), SET(SID_ADXL_BUS),
  INFO(INFO_ADXL, "Live values", "Acceleration X/Y/Z, tilt and bus"),
  ACT(ACT_SELFTEST, "Self-test", "Test all sensors and the wiring"),
};
const Menu kAdxl = { "ADXL345", kAdxlItems, COUNT(kAdxlItems), MT_STATIC };

const MenuItem kImuItems[] = {
  SET(SID_IMU_EN), SET(SID_IMU_ODR), SET(SID_IMU_RANGE), SET(SID_IMU_N),
  SET(SID_IMU_GYRO), SET(SID_IMU_MAG),
  INFO(INFO_IMU, "Live values", "Last capture of the onboard IMU"),
  ACT(ACT_SELFTEST, "Self-test", "Test all sensors and the wiring"),
};
const Menu kImu = { "Onboard IMU", kImuItems, COUNT(kImuItems), MT_STATIC };

const MenuItem kXmicItems[] = {
  SET(SID_XMIC_EN), SET(SID_XMIC_INPUT), SET(SID_XMIC_RATE), SET(SID_XMIC_GAIN), SET(SID_XMIC_N),
  SET(SID_XMIC_DETECT),
  INFO(INFO_XMIC, "Live values", "Module state and the last sound levels"),
  ACT(ACT_SELFTEST, "Self-test", "Test all sensors and the wiring"),
};
const Menu kXmic = { "External mic", kXmicItems, COUNT(kXmicItems), MT_STATIC };

const MenuItem kPdmItems[] = {
  SET(SID_PDM_EN), SET(SID_PDM_RATE), SET(SID_PDM_GAIN), SET(SID_PDM_N),
  INFO(INFO_PDM, "Live values", "Last sound levels of the onboard mic"),
  ACT(ACT_SELFTEST, "Self-test", "Test all sensors and the wiring"),
};
const Menu kPdm = { "Onboard mic", kPdmItems, COUNT(kPdmItems), MT_STATIC };

const MenuItem kEnvItems[] = {
  SET(SID_ENV_EN), SET(SID_ENV_PERIOD),
  INFO(INFO_ENV, "Live values", "Temperature, humidity and pressure"),
};
const Menu kEnv = { "Environment", kEnvItems, COUNT(kEnvItems), MT_STATIC };

const MenuItem kSensorItems[] = {
  SUB("ADXL345", kAdxl, "External accelerometer on the mounting nut"),
  SUB("Onboard IMU", kImu, "LSM9DS1 (Rev1) / BMI270 (Rev2) on the Nano"),
  SUB("External mic", kXmic, "KY-037 microphone module (AO into the mic circuit)"),
  SUB("Onboard mic", kPdm, "PDM microphone on the Nano"),
  SUB("Environment", kEnv, "Temperature / humidity / pressure sensors"),
};
const Menu kSensors = { "Sensors", kSensorItems, COUNT(kSensorItems), MT_STATIC };

// -------------------------------------------------------------- Analysis ---
const MenuItem kBandItems[] = {
  SET(SID_BAND_E0), SET(SID_BAND_E1), SET(SID_BAND_E2), SET(SID_BAND_E3), SET(SID_BAND_E4), SET(SID_BAND_E5),
  SCREENL(SCR_BANDS, "Show bands", "The Bands live screen: velocity per band, 1X in the title"),
};
const Menu kBands = { "Six bands", kBandItems, COUNT(kBandItems), MT_STATIC };

const MenuItem kAnalysisItems[] = {
  SET(SID_FFT_WINDOW), SET(SID_FFT_AVG), SET(SID_FFT_AVGMODE),
  SET(SID_VIB_LO), SET(SID_VIB_HI), SET(SID_VIB_HF),
  SET(SID_ENVA_LO), SET(SID_ENVA_HI), SET(SID_ENVM_LO), SET(SID_ENVM_HI),
  SET(SID_AUDIO_FFT),
  SUB("Six bands", kBands, "Band edges of the six-band method, in orders of 1X"),
};
const Menu kAnalysis = { "Analysis", kAnalysisItems, COUNT(kAnalysisItems), MT_STATIC };

// ----------------------------------------------------------------- Tools ---
const MenuItem kStreamItems[] = {
  ACT(ACT_STREAM_ADXL, "ADXL345", "Raw X/Y/Z samples to the connected app"),
  ACT(ACT_STREAM_IMU, "Onboard IMU", "Raw X/Y/Z samples to the connected app"),
  ACT(ACT_STREAM_XMIC, "External mic", "Raw audio samples to the connected app"),
  ACT(ACT_STREAM_PDM, "Onboard mic", "Raw audio samples to the connected app"),
  ACTIF(ACT_STREAM_STOP, "Stop stream", IC_STREAMING, "End the raw stream"),
};
const Menu kStream = { "Raw stream", kStreamItems, COUNT(kStreamItems), MT_STATIC };

const MenuItem kToolItems[] = {
  ACT(ACT_BUMP, "Bump test", "Natural frequencies: machine off, tap the structure"),
  INFO(INFO_BUMP, "Bump results", "Natural frequencies found by the last bump test"),
  ACT(ACT_BASELINE, "Learn baseline", "Record the healthy fingerprint of this machine"),
  ACTC(ACT_BASELINE_CLEAR, "Clear baseline", "Delete the learned baseline of this profile"),
  INFO(INFO_BASELINE, "Baseline info", "State of the learned baseline"),
  ACT(ACT_SELFTEST, "Self-test", "Check every sensor, the display and storage"),
  INFO(INFO_SELFTEST, "Test results", "Results of the last self-test"),
  SCREENL(SCR_LEVEL, "Level", "Bubble level for mounting the sensor"),
  SUB("Raw stream", kStream, "Send raw samples over USB / Bluetooth"),
  ACT(ACT_HOLD, "Hold", "Freeze the results on screen (double-click)"),
};
const Menu kTools = { "Tools", kToolItems, COUNT(kToolItems), MT_STATIC };

// ----------------------------------------------------------- Calibration ---
const MenuItem kCalItems[] = {
  ACT(ACT_CAL_ADXL_FLAT, "Accel flat", "Offsets: device still, any face down"),
  ACT(ACT_CAL_ADXL_6PT, "Accel 6-point", "Offsets and gains: six orientations"),
  ACT(ACT_CAL_ADXL_REF, "Accel reference", "Gain trim with a reference vibration"),
  ACT(ACT_CAL_IMU_FLAT, "IMU flat", "Offsets of the onboard IMU"),
  ACT(ACT_CAL_XMIC, "Ext mic SPL", "Level against a sound calibrator / meter"),
  ACT(ACT_CAL_PDM, "Onboard mic SPL", "Level against a sound calibrator / meter"),
  ACT(ACT_CAL_BATT, "Battery", "Enter the voltage measured with a multimeter"),
  INFO(INFO_CAL, "View values", "Current calibration constants"),
  ACTC(ACT_CAL_RESET, "Reset calib.", "Back to the default calibration"),
  SET(SID_CAL_AX_OX), SET(SID_CAL_AX_OY), SET(SID_CAL_AX_OZ),
  SET(SID_CAL_AX_GX), SET(SID_CAL_AX_GY), SET(SID_CAL_AX_GZ),
  SET(SID_CAL_IMU_OX), SET(SID_CAL_IMU_OY), SET(SID_CAL_IMU_OZ),
  SET(SID_CAL_XMIC_DB), SET(SID_CAL_PDM_DB), SET(SID_CAL_BATT),
};
const Menu kCalibration = { "Calibration", kCalItems, COUNT(kCalItems), MT_STATIC };

// -------------------------------------------------------------- Data log ---
const MenuItem kLogItems[] = {
  SET(SID_LOG_EN), SET(SID_LOG_INTERVAL), SET(SID_LOG_ON_ALARM),
  ACT(ACT_LOG_NOW, "Log now", "Write a trend record with the latest results"),
  INFO(INFO_LOGVIEW, "View log", "Stored records, newest first"),
  INFO(INFO_LOG, "Log status", "Record count, capacity and storage state"),
  ACTC(ACT_LOG_CLEAR, "Clear log", "Erase all stored trend records"),
};
const Menu kDataLog = { "Data log", kLogItems, COUNT(kLogItems), MT_STATIC };

// --------------------------------------------------------------- Display ---
const MenuItem kViewItems[] = {
  SET(SID_VIEW_FIRST + VIEW_OVERVIEW), SET(SID_VIEW_FIRST + VIEW_WAVE),
  SET(SID_VIEW_FIRST + VIEW_SPECTRUM), SET(SID_VIEW_FIRST + VIEW_PEAKS),
  SET(SID_VIEW_FIRST + VIEW_ENVELOPE), SET(SID_VIEW_FIRST + VIEW_ORDERS),
  SET(SID_VIEW_FIRST + VIEW_BANDS), SET(SID_VIEW_FIRST + VIEW_AXES),
  SET(SID_VIEW_FIRST + VIEW_ISO), SET(SID_VIEW_FIRST + VIEW_DIAG),
  SET(SID_VIEW_FIRST + VIEW_ACOUSTIC), SET(SID_VIEW_FIRST + VIEW_MICSPEC),
  SET(SID_VIEW_FIRST + VIEW_WATERFALL), SET(SID_VIEW_FIRST + VIEW_TREND),
  SET(SID_VIEW_FIRST + VIEW_ENVIRON), SET(SID_VIEW_FIRST + VIEW_LEVEL),
  SET(SID_VIEW_FIRST + VIEW_SYSTEM),
};
const Menu kViews = { "Live views", kViewItems, COUNT(kViewItems), MT_STATIC };

const MenuItem kDisplayItems[] = {
  SET(SID_DISP_DRIVER), SET(SID_DISP_CONTRAST), SET(SID_DISP_FLIP), SET(SID_DISP_INVERT),
  SET(SID_DISP_DIM), SET(SID_DISP_OFF), SET(SID_DISP_REFRESH), SET(SID_DISP_SPLASH),
  SET(SID_DISP_HOME),
  SUB("Live views", kViews, "Choose the screens of the live carousel"),
};
const Menu kDisplay = { "Display", kDisplayItems, COUNT(kDisplayItems), MT_STATIC };

// ------------------------------------------------------ Units, input ... ---
const MenuItem kUnitItems[] = {
  SET(SID_UNIT_VEL), SET(SID_UNIT_ACC), SET(SID_UNIT_FREQ), SET(SID_UNIT_TEMP),
};
const Menu kUnits = { "Units", kUnitItems, COUNT(kUnitItems), MT_STATIC };

const MenuItem kInputItems[] = {
  SET(SID_ENC_REVERSE), SET(SID_ENC_STEPS), SET(SID_ENC_ACCEL), SET(SID_ENC_LONGMS),
  INFO(INFO_ENCODER, "Encoder test", "Shows raw steps and clicks (hold to exit)"),
};
const Menu kInput = { "Input", kInputItems, COUNT(kInputItems), MT_STATIC };

const MenuItem kAlarmItems[] = {
  SET(SID_ALARM_EN), SET(SID_ALARM_LED), SET(SID_ALARM_LATCH), SET(SID_ALARM_BUZZER),
  SUB("Thresholds", kThresholds, "Warning and alarm limits of the active machine profile"),
  ACT(ACT_ALARM_ACK, "Acknowledge", "Clear a latched alarm"),
};
const Menu kAlarms = { "Alarms", kAlarmItems, COUNT(kAlarmItems), MT_STATIC };

// -------------------------------------------------- Automatic Diagnostic ---
// Manual analysis needs none of this.  The fault diagnosis, baseline anomaly
// and alarms run only while Automatic Diagnostic runs (it also records).
const MenuItem kAutoDiagItems[] = {
  ACT(ACT_AUTODIAG_STATUS, "Status", "Running: every capture is diagnosed; Off: manual analysis"),
  SET(SID_DIAG_SETUP),
  SUB("Machine details", kMachine, "The machine profile the Machine details setup uses"),
  ACT(ACT_AUTODIAG, nullptr, "Start: record and diagnose continuously. Stop: back to manual"),
  { IK_DIAG, 0, IC_ALWAYS, 0, "Results", nullptr, "Findings with evidence and advice" },
  ACT(ACT_BASELINE, "Learn baseline", "Record the healthy fingerprint of this machine"),
  ACTC(ACT_BASELINE_CLEAR, "Clear baseline", "Delete the learned baseline of this profile"),
  SUB("Alarms", kAlarms, "Alarm enable, LED, latch, buzzer, thresholds"),
  SET(SID_DIAG_AUTO),
  SET(SID_DIAG_MINCONF),
};
const Menu kAutoDiag = { "Automatic Diagnostic", kAutoDiagItems, COUNT(kAutoDiagItems), MT_STATIC };

const MenuItem kConnItems[] = {
  SET(SID_BLE_EN), SET(SID_BLE_NAME), SET(SID_BLE_LIVE_MS),
  INFO(INFO_BLE, "Status", "Bluetooth and USB connection state"),
};
const Menu kConnectivity = { "Connectivity", kConnItems, COUNT(kConnItems), MT_STATIC };

const MenuItem kPowerItems[] = {
  SET(SID_PWR_SLEEP), SET(SID_PWR_LED), SET(SID_LED_STATUS), SET(SID_PWR_CUTOFF), SET(SID_PWR_CHGDET),
  INFO(INFO_BATTERY, "Battery info", "Voltage, charge and power source"),
  ACT(ACT_SLEEP, "Sleep now", "Deep sleep; press the knob to wake up"),
};
const Menu kPower = { "Power", kPowerItems, COUNT(kPowerItems), MT_STATIC };

const MenuItem kSystemItems[] = {
  INFO(INFO_ABOUT, "About", "Firmware, board, sensors, uptime"),
  INFO(INFO_STORAGE, "Storage", "Flash region and record counts"),
  ACT(ACT_SAVE, "Save now", "Write the settings to flash immediately"),
  ACTC(ACT_DEFAULTS, "Defaults", "Restore default settings, keep calibration"),
  ACTC(ACT_FACTORY, "Factory reset", "Erase everything and reboot"),
  ACTC(ACT_REBOOT, "Reboot", "Restart the device"),
  ACTC(ACT_BOOTLOADER, "Bootloader", "Enter the USB bootloader for updates"),
};
const Menu kSystem = { "System", kSystemItems, COUNT(kSystemItems), MT_STATIC };

// ---------------------------------------------------------------- Record ---
// Opened by a click on the Dashboard and from the main menu.  The four sensor
// rows sit right under Start so the first screen shows what will be recorded.
const MenuItem kRecordItems[] = {
  ACT(ACT_RECORD, nullptr, "Continuous captures and trend log (manual analysis)"),
  SENSOR(SENSOR_ADXL, "Accelerometer", "ADXL345 on the mounting nut. Click: on / off"),
  SENSOR(SENSOR_IMU, "Onboard IMU", "Accelerometer inside the Nano. Click: on / off"),
  SENSOR(SENSOR_XMIC, "External mic", "KY-037 mic module on leads. Click: on / off"),
  SENSOR(SENSOR_PDM, "Onboard mic", "Microphone on the Nano. Click: on / off"),
  ACT(ACT_MEASURE, "Measure once", "One measurement of these sensors (Averages: captures averaged)"),
  SET(SID_MON_GAP),
  SET(SID_MON_AUTO),
};

// ------------------------------------------------------------- Main menu ---
const MenuItem kMainItems[] = {
  SUB("Record", kRecordMenu, "Start / stop recording, choose the sensors"),
  SUB("Live views", kLiveJump, "Jump to any live screen"),
  SUB("Automatic Diagnostic", kAutoDiag, "Optional fault diagnosis, alarms and baseline"),
  SUB("Machine", kMachine, "Profile, speed, bearing, thresholds"),
  SUB("Sensors", kSensors, "ADXL345, IMU, microphones, environment"),
  SUB("Analysis", kAnalysis, "FFT window, averaging, frequency bands, six bands"),
  SUB("Tools", kTools, "Bump test, baseline, self-test, level, stream"),
  SUB("Calibration", kCalibration, "Accelerometer, microphones, battery"),
  SUB("Data log", kDataLog, "Trend records in flash"),
  SUB("Display", kDisplay, "Driver, contrast, timeouts, live views"),
  SUB("Units", kUnits, "Velocity, acceleration, frequency, temperature"),
  SUB("Input", kInput, "Encoder direction, steps, long-press"),
  SUB("Connectivity", kConnectivity, "Bluetooth name, live rate, status"),
  SUB("Power", kPower, "Auto-sleep, LEDs, battery cut-off"),
  SUB("System", kSystem, "About, save, defaults, reboot"),
};

} // namespace

const Menu kRecordMenu = { "Record", kRecordItems, COUNT(kRecordItems), MT_STATIC };
const Menu kMainMenu = { "Main menu", kMainItems, COUNT(kMainItems), MT_STATIC };

} // namespace ui
} // namespace mm
