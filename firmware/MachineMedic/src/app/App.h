// =============================================================================
//  MachineMedic - App.h
//  Application controller: boot sequence, operating modes, analysis pipeline,
//  alarms, trend logging, calibration wizards, self-test, sleep.
//  The command processor only reads g_state and calls App actions; so does
//  the UI, apart from its own display and encoder (Hardware.h).  Neither
//  drives a sensor, the SAADC or the flash directly.
//
//  Modes
//    IDLE      nothing running (live tilt/raw values still polled for the UI);
//              the mode after power-up unless mon.auto ("Auto record") is on
//    MONITOR   "recording" on the OLED: repeated captures -> analysis -> results
//              (gap = mon.gap seconds), started and stopped by Record
//    SINGLE    one "Measure": fft.avg captures back to back (their spectra
//              averaged), analysed, then back to the previous mode
//    STREAM    raw samples of one or several sensors to USB/BLE (Acquisition streaming)
//    BUMP      impact test (triggered captures, averaged) -> natural frequencies
//    BASELINE  learn the healthy fingerprint (K captures)
//    CALIBRATE guided calibration (g_state.cal describes the current step)
//    SELFTEST  hardware bring-up test (g_state.selftest[])
//
//  Manual analysis first.  Every analysis capture yields the measurement
//  features (levels, ISO zone, speed, orders, six bands, peaks, spectra);
//  the fault diagnosis, the baseline anomaly and the alarms (LED colours,
//  buzzer, log on alarm) run only while Automatic Diagnostic is on
//  (g_state.autoDiag).  Automatic Diagnostic records continuously: started
//  in IDLE it starts recording (and stops it again when it stops); stopping
//  the recording stops it too.  diag.setup chooses what it knows about the
//  machine (Auto / the machine profile), diag.auto starts it at power-up.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "../config/BoardConfig.h"
#include "../core/Types.h"
#include "../core/Settings.h"
#include "../analysis/Baseline.h"

namespace mm {

enum AppMode : uint8_t {
  MODE_IDLE = 0, MODE_MONITOR, MODE_SINGLE, MODE_STREAM, MODE_BUMP,
  MODE_BASELINE, MODE_CALIBRATE, MODE_SELFTEST
};
const char* appModeName(uint8_t mode);     // "idle","monitor",... (protocol)

enum CalType : uint8_t {
  CAL_ADXL_FLAT = 0,   // 1-point: device still, any face down -> offsets
  CAL_ADXL_6PT,        // 6 orientations -> offset + gain per axis
  CAL_IMU_FLAT,        // onboard IMU offsets
  CAL_XMIC_SPL,        // external mic vs a reference sound level (user enters dB)
  CAL_PDM_SPL,         // onboard mic vs a reference sound level
  CAL_BATTERY,         // user enters multimeter voltage
  CAL_ADXL_REF,        // gain trim with a reference vibration (user enters g RMS)
  CAL_COUNT
};
const char* calTypeKey(uint8_t t);         // "adxl_flat","adxl_6pt","imu_flat","xmic_spl","pdm_spl","battery","adxl_ref"
const char* calTypeName(uint8_t t);        // "Accel offset (flat)", ...
const char* diagSetupKey(uint8_t setup);   // DiagSetup -> "auto","profile" (protocol)
int diagSetupParse(const char* s);         // "auto" / "profile" -> DiagSetup, -1 if unknown

struct CalState {
  uint8_t type;          // CalType
  uint8_t step, steps;   // current step (0-based) / total
  bool needsValue;       // user must enter a number before confirming (ref dB, volts, g)
  char valueLabel[20];   // e.g. "Ref level dB"
  float valueMin, valueMax, valueDefault, valueStep;
  char prompt[64];       // instruction for this step (OLED + dashboard)
  bool busy;             // measuring - wait
  bool done, ok;
  char result[64];       // summary when done
};

enum TestStatus : uint8_t { TS_PENDING = 0, TS_RUNNING, TS_PASS, TS_FAIL, TS_WARN, TS_SKIP };
struct SelfTestItem {
  char name[14];         // "Display", "ADXL345", "Encoder", ...
  uint8_t status;        // TestStatus
  char detail[40];       // e.g. "SPI 0xE5, ST ok", "bias 1.74 V"
};
static const uint8_t MM_SELFTEST_MAX = 12;

static const uint8_t MM_HISTORY_N = 120;    // session trend ring (one point per analysis)

struct AppState {
  // --- mode / progress ---
  uint8_t mode;                  // AppMode
  uint8_t prevMode;              // mode to return to after SINGLE/BUMP/...
  bool capturing;
  float progress;                // 0..1 of current task
  char task[24];                 // "Measuring", "Tap 2/5", "Next in 12 s", ...
  uint32_t captureCount;
  uint32_t lastResultMs;
  bool hold;                     // UI freeze (results not replaced on screen)

  // --- hardware inventory ---
  uint8_t sensorsPresent;        // sensorBit() mask
  uint8_t sensorsEnabled;        // per settings (and present)
  uint8_t recordMask;            // sensorBit()s an analysis capture records now: enabled,
                                 // present, ext mic plugged and settled (Record page, chips)
  uint8_t boardRev;              // 1 / 2 / 0 unknown
  char adxlBus[12];              // "SPI", "I2C 0x53", "none"
  char imuName[16];
  char envNames[24];
  bool displayOk, storageOk, bleOk;
  bool xmicPlugged;

  // --- latest results ---
  VibrationResult adxl, imu;
  AcousticResult xmic, pdm;
  DiagnosisResult diag;
  EnvReading env;
  BatteryStatus batt;
  float liveAccG[3];             // latest calibrated ADXL sample (tilt/raw screens)
  bool liveAccValid;
  float tiltPitch, tiltRoll;     // deg, from liveAccG

  // --- Automatic Diagnostic / alarms ---
  bool autoDiag;                 // Automatic Diagnostic running: diagnosis, anomaly, alarms
                                 // (setup: g_settings.diagSetup)
  uint8_t alarmLevel;            // Severity currently signalled (SEV_INFO while autoDiag is off)
  bool alarmLatched;

  // --- baseline / bump ---
  bool baselineValid;
  uint8_t baselineProgress, baselineTarget;
  BumpResult bump;               // of the active profile
  uint8_t bumpHits, bumpTarget;

  // --- calibration / self-test ---
  CalState cal;
  SelfTestItem selftest[MM_SELFTEST_MAX];
  uint8_t selftestCount;
  bool selftestDone;
  bool selftestKnob;             // the running step tests the knob itself (rotate, press):
                                 // the UI must not read its input as scroll / cancel

  // --- clock ---
  bool timeSynced;
  uint32_t unixAtSync, msAtSync;

  // --- session history (for the trend screen) ---
  float histVel[MM_HISTORY_N];   // overall velocity RMS
  float histDb[MM_HISTORY_N];    // mic dB(A)
  uint8_t histHead, histCount;

  // --- misc ---
  char lastError[48];
  uint32_t bootMs;
};

extern AppState g_state;

class App {
public:
  void begin();                   // called from setup()
  void loop();                    // called from loop()

  // ---- actions (UI + commands). false => g_state.lastError explains why ----
  bool measureOnce();             // SINGLE: fft.avg captures, one result (returns to previous mode)
  bool setMonitoring(bool on);    // off also stops Automatic Diagnostic
  // Automatic Diagnostic.  start: from IDLE (starts recording) or MONITOR,
  // else "Busy: <mode>"; setup >= 0 also stores diag.setup (DiagSetup).
  // stop: findings cleared, alarm back to OK, recording stopped if start began it.
  bool startAutoDiag(int setup);
  void stopAutoDiag();
  bool startStream(uint8_t sensor);           // raw stream of one sensor (device menu)
  bool startStreams(uint8_t mask);            // raw stream of several sensors at once (sensorBit()
                                              // mask; Comms routes it to the links that asked)
  void stopStream();
  bool startBumpTest(uint8_t hits);           // default 5 taps
  bool startBaseline(uint8_t captures);       // default 10
  bool clearBaseline();
  bool startCalibration(uint8_t calType);
  bool calibrationConfirm(float value);       // advance current step (value used if needsValue)
  bool startSelfTest();
  void cancelTask();                          // abort SINGLE/BUMP/BASELINE/CALIBRATE/SELFTEST,
                                              // or stop a raw stream
  void acknowledgeAlarm();
  void toggleHold();
  bool selectProfile(uint8_t index);          // 0..3
  void setTime(uint32_t unixSeconds);
  uint32_t nowUnix() const;                   // 0 if never synced
  bool logNow();                              // write a trend record immediately
  void factoryReset();                        // defaults + erase storage + reboot
  [[noreturn]] void sleepNow();               // System OFF (wake = encoder button)
  void noteUserActivity();                    // resets the auto-sleep timer (the UI owns the
                                              // screen dim/off timers and the wake-up rule)

  // ---- services for UI / comms ----
  void applySettings(uint16_t applyFlags);    // consumes settingsTakeApplyFlags()
  const char* bleName() const;
  uint16_t deviceShortId() const;

  typedef void (*EventHook)(const char* json);  // Comms installs this
  void setEventHook(EventHook h) { hook_ = h; }
  void emitEvent(const char* json);           // forwards to hook (EVENT frames)

private:
  EventHook hook_ = nullptr;
  void processCapture();
  void runAnalysis(bool diagnose);  // diagnose: Automatic Diagnostic on and a result to publish
  void updateAlarms();
  void serviceCalibration();
  void serviceSelfTest();
  void serviceBump();
  void serviceBaseline();
  void servicePeriodic();
};

extern App g_app;

} // namespace mm
