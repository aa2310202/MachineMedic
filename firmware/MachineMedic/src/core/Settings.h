// =============================================================================
//  MachineMedic - Settings.h
//  Persistent configuration + a reflective settings registry.
//
//  The registry (SettingDef table, one entry per SettingId, in enum order) is
//  the single place a setting is described.  It drives:
//    * the OLED menu editors (label, range, step, enum labels, unit)
//    * serial/BLE commands  "get <key>", "set <key> <value>", "schema"
//    * the dashboard's auto-generated settings editor (via "schema" JSON)
//  Adding a setting = add a field + a SettingId + one table row.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>
#include "Types.h"

namespace mm {

static const uint8_t MM_MAX_PROFILES = 4;
static const uint8_t MM_NAME_LEN     = 16;   // incl. terminating NUL
// Six-band method (docs/diagnostics.md "Manual analysis"): band edges in
// orders of 1X (band 6 runs from the last edge to vib.hi).  MM_BANDS is in
// core/Types.h.
static constexpr float MM_BAND_EDGE_DEFAULT[MM_BANDS] = { 0.20f, 0.80f, 1.20f, 2.20f, 3.80f, 10.20f };
static const uint8_t MM_VIEW_V2_COUNT = 15;  // live views stored in Settings::view[] (layout 1-2)

// ------------------------------------------------------------- enumerations --
enum IsoClass : uint8_t {
  ISO_CLASS_I = 0,     // ISO 10816-1 Class I   (small machines, < 15 kW)
  ISO_CLASS_II,        // Class II  (medium 15-75 kW, or <= 300 kW on special foundations)
  ISO_CLASS_III,       // Class III (large, rigid foundations)
  ISO_CLASS_IV,        // Class IV  (large, soft foundations)
  ISO3_G2_RIGID,       // ISO 10816-3 Group 2 (15-300 kW), rigid foundation
  ISO3_G2_FLEX,        // Group 2, flexible foundation
  ISO3_G1_RIGID,       // Group 1 (300 kW-50 MW), rigid
  ISO3_G1_FLEX,        // Group 1, flexible
  ISO_CLASS_COUNT
};
enum MachineType : uint8_t {
  MT_GENERIC = 0, MT_MOTOR, MT_PUMP, MT_FAN, MT_COMPRESSOR, MT_GEARBOX, MT_SPINDLE, MT_COUNT
};
enum MeasurementPoint : uint8_t {
  MP_MOTOR_NDE = 0, MP_MOTOR_DE, MP_DRIVEN_DE, MP_DRIVEN_NDE, MP_GEARBOX, MP_OTHER, MP_COUNT
};
enum SpeedMode : uint8_t { SPEEDMODE_AUTO = 0, SPEEDMODE_MANUAL = 1 };
enum WindowType : uint8_t { WIN_HANN = 0, WIN_HAMMING, WIN_BLACKMAN, WIN_FLATTOP, WIN_RECT, WIN_COUNT };
enum AvgMode : uint8_t { AVG_LINEAR = 0, AVG_PEAKHOLD, AVG_EXPONENTIAL };
enum AlarmMode : uint8_t { ALARMMODE_ISO = 0, ALARMMODE_CUSTOM = 1 };
// diag.setup: what Automatic Diagnostic knows about the machine
enum DiagSetup : uint8_t {
  DIAG_SETUP_AUTO = 0,     // no machine data: tachless speed over the full range, generic machine
  DIAG_SETUP_PROFILE = 1,  // "Machine details": the active machine profile as entered
  DIAG_SETUP_COUNT
};
// disp.driver values: DisplayDriver in drivers/Display.h (OLEDs and the TFT variants)
enum HomeScreen : uint8_t { HOME_DASH = 0, HOME_OVERVIEW, HOME_SPECTRUM, HOME_DIAG, HOME_ACOUSTIC, HOME_COUNT };
// m.axial option index: 0=X 1=Y 2=Z 3=Unknown  (maps to Axis / AXIS_NONE)

// -------------------------------------------------------------- structures --
struct BearingConfig {
  uint8_t libIndex;     // 0 = none, 1 = custom geometry, >= 2 -> bearingLibrary(libIndex-2)
  uint8_t balls;        // custom: number of rolling elements
  float ballDiaMm;      // custom: rolling element diameter
  float pitchDiaMm;     // custom: pitch diameter
  float contactDeg;     // custom: contact angle
};

struct MachineProfile {
  char name[MM_NAME_LEN];
  uint8_t type;         // MachineType
  uint8_t isoClass;     // IsoClass
  uint8_t speedMode;    // SpeedMode
  uint8_t point;        // MeasurementPoint
  float rpm;            // nominal (auto hint) or exact (manual) shaft speed
  float rpmTolPct;      // auto speed search window +/- %
  uint16_t lineHz;      // mains frequency 50 / 60
  uint16_t motorPoles;  // 0 = unknown
  uint16_t gearTeeth;   // 0 = no gear
  uint8_t blades;       // fan blades / pump vanes, 0 = none
  uint8_t axialOpt;     // 0=X 1=Y 2=Z 3=Unknown  (ADXL axis along the shaft)
  BearingConfig bearing;
  uint8_t alarmMode;    // AlarmMode
  float velWarn, velAlarm;   // mm/s RMS (custom mode)
  float accWarn, accAlarm;   // g RMS
  float kurtWarn;
  float crestWarn;
  float dbWarn;              // dB(A)
  float tempWarn;            // deg C
  float anomalyWarn;         // baseline anomaly score
};

struct Calibration {
  float adxlOffset[3];  // g, subtracted from raw
  float adxlGain[3];    // multiplier applied after offset
  float imuOffset[3];
  float imuGain[3];
  float xmicDb;         // dB SPL = dBFS + xmicDb  (valid at gain x4; +6.02 dB per halving of gain)
  float pdmDb;          // dB SPL = dBFS + pdmDb   (valid at pdmCalGain)
  uint8_t pdmCalGain;   // PDM gain setting used when pdmDb was measured
  float battScale;      // divider ratio (default MM_BATT_DIVIDER)
  uint8_t adxlCalType;  // 0 none, 1 flat (1-point), 2 six-point
  uint32_t adxlCalUnix; // 0 if unknown
  uint32_t micCalUnix;
};

struct Settings {
  uint32_t magic;       // 'MMS1'
  uint16_t version;     // MM_SETTINGS_VERSION
  uint16_t size;        // sizeof(Settings)
  uint32_t seq;         // save counter (A/B page selection)

  // sensors
  uint8_t adxlEn, adxlRange;       // range code 0..3 = 2/4/8/16 g
  uint8_t adxlBus;                 // 0 auto (I2C first, then SPI), 1 I2C only, 2 SPI only
  uint16_t adxlOdr, adxlN;         // Hz, samples/axis
  uint8_t imuEn, imuOdr, imuRange, imuGyro, imuMag;
  uint16_t imuN;
  uint8_t pdmEn, pdmGain;
  uint16_t pdmRate, pdmN;
  uint8_t xmicEn, xmicGain, xmicDetect;
  uint8_t xmicInput;                // 0 Direct, 1 Circuit.  Fills what was a padding byte, so the
                                   // layout (and stored records, which hold 0 there) is unchanged
  uint16_t xmicRate, xmicN;
  uint8_t envEn;
  uint16_t envPeriodS;
  // analysis
  uint8_t fftWindow, fftAvg, fftAvgMode;
  float velLoHz, velHiHz, hfLoHz;
  float envALoHz, envAHiHz;        // accelerometer envelope band
  float envMLoHz, envMHiHz;        // microphone envelope band
  uint16_t audioFftN;
  uint8_t diagAuto, diagMinConf;   // diagAuto: start Automatic Diagnostic at power-up (version 3)
  // units
  uint8_t unitVel, unitAcc, unitFreq, unitTemp;
  // display
  uint8_t dispDriver, dispContrast, dispFlip, dispInvert, dispSplash, dispHome;
  uint16_t dispDimS, dispOffS, dispRefreshMs;
  uint8_t view[MM_VIEW_V2_COUNT];  // live screen enable flags, index = ViewId order below
                                   // (later views: viewExt[], see settingsViewFlag())
  // input
  uint8_t encReverse, encAccel;
  uint16_t encSteps, encLongMs;
  // monitoring & logging
  uint8_t monAuto, logEn, logOnAlarm;
  uint16_t monGapS, logIntervalMin;
  // alarms
  uint8_t alarmEn, alarmLed, alarmLatch, alarmBuzzer;
  // comms
  uint8_t bleEn;
  char bleName[MM_NAME_LEN];       // "" -> "MachineMedic-XXXX"
  uint16_t bleLiveMs;
  // power
  uint16_t pwrSleepMin;
  uint8_t pwrLed, pwrChgDet, ledStatus;
  float pwrCutoffV;
  // machine profiles
  uint8_t activeProfile;           // 0..MM_MAX_PROFILES-1
  MachineProfile profiles[MM_MAX_PROFILES];
  // calibration
  Calibration cal;

  // ---- appended in settings version 3 (firmware 1.4.0) --------------------
  // New fields only ever go here, directly before crc: a record of an older
  // layout is read by copying the common prefix, and settingsMigrate() fills
  // in these defaults (SettingsRecord.cpp).
  uint8_t diagSetup;               // DiagSetup
  uint8_t viewExt[3];              // live screen flags of the views added in 1.4.0 (VIEW_BANDS,
                                   // VIEW_PEAKS); [2] spare (0)
  float bandEdge[MM_BANDS];        // six-band method: band edges in orders of 1X

  uint32_t crc;                    // CRC32 of everything before this field
};

// Live screen ids (SID_VIEW_* order).  The first MM_VIEW_V2_COUNT index
// Settings::view[], the later ones Settings::viewExt[] (settingsViewFlag()).
enum ViewId : uint8_t {
  VIEW_OVERVIEW = 0, VIEW_WAVE, VIEW_SPECTRUM, VIEW_ENVELOPE, VIEW_ORDERS, VIEW_AXES,
  VIEW_ISO, VIEW_DIAG, VIEW_ACOUSTIC, VIEW_MICSPEC, VIEW_WATERFALL, VIEW_TREND,
  VIEW_ENVIRON, VIEW_LEVEL, VIEW_SYSTEM,
  VIEW_BANDS, VIEW_PEAKS,          // 1.4.0 (viewExt[0], viewExt[1])
  VIEW_COUNT
};
static_assert(VIEW_BANDS == MM_VIEW_V2_COUNT, "the first view of viewExt[] follows view[]");

// Is live view v (ViewId) switched on?  Reads view[] or viewExt[].
inline bool settingsViewOn(const Settings& s, uint8_t v) {
  if (v < MM_VIEW_V2_COUNT) return s.view[v] != 0;
  return v < VIEW_COUNT && s.viewExt[v - MM_VIEW_V2_COUNT] != 0;
}

// Size of a settings record of versions 1-2 (firmware 1.0.0 - 1.3.1): the
// current layout up to and including the old crc word.
static const uint16_t MM_SETTINGS_V2_SIZE = static_cast<uint16_t>(offsetof(Settings, diagSetup) + sizeof(uint32_t));

// ------------------------------------------------------------ setting ids ---
//  key / type / range / default  (authoritative list; Settings.cpp implements
//  exactly this table in this order)
enum SettingId : uint16_t {
  // --- Sensors ---
  SID_ADXL_EN = 0,      // "adxl.en"      bool  1
  SID_ADXL_RANGE,       // "adxl.range"   enum {"2g","4g","8g","16g"}  3
  SID_ADXL_ODR,         // "adxl.odr"     enum16 {100,200,400,800,1600,3200} Hz  800
                        //   (I2C: <= 800 recommended by ADI, 1600 experimental, 3200 clamped to 1600;
                        //    SPI 8-pin boards: up to 3200)
  SID_ADXL_N,           // "adxl.n"       enum16 {1024,2048,4096}  2048  (800 Hz x 2048 = 2.56 s, 0.39 Hz/bin)
  SID_ADXL_BUS,         // "adxl.bus"     enum {"Auto","I2C","SPI"}  0   (reboot; Auto = I2C 0x53/0x1D, then SPI)
  SID_IMU_EN,           // "imu.en"       bool  1
  SID_IMU_ODR,          // "imu.odr"      enum {"~100 Hz","~200 Hz","~400 Hz","~800 Hz"}  3
  SID_IMU_RANGE,        // "imu.range"    enum {"2g","4g","8g","16g"}  1
  SID_IMU_N,            // "imu.n"        enum16 {256,512,1024}  1024
  SID_IMU_GYRO,         // "imu.gyro"     bool  0
  SID_IMU_MAG,          // "imu.mag"      bool  0
  SID_PDM_EN,           // "pdm.en"       bool  1
  SID_PDM_RATE,         // "pdm.rate"     enum16 {16000,41667} Hz  16000
  SID_PDM_GAIN,         // "pdm.gain"     u8 0..80  (library default, see PdmMic.h)
  SID_PDM_N,            // "pdm.n"        enum16 {2048,4096,8192,12288}  4096
                        //   (with the ext mic also recording: at most 12288 - its share)
  SID_XMIC_EN,          // "xmic.en"      bool  1
  SID_XMIC_INPUT,       // "xmic.input"   enum {"Direct","Circuit"}  0 (AO straight to A0 / via the mic circuit)
  SID_XMIC_RATE,        // "xmic.rate"    enum16 {8000,16000,20000,32000,40000} Hz  32000
  SID_XMIC_GAIN,        // "xmic.gain"    enum {"x1 600mV","x2 300mV","x4 150mV"}  2 (Circuit input only)
  SID_XMIC_N,           // "xmic.n"       enum16 {2048,4096,8192,12288}  8192
                        //   (at most 8192 while the PDM mic records too; it has priority)
  SID_XMIC_DETECT,      // "xmic.detect"  bool  1 (skip capture when the mic module is not detected)
  SID_ENV_EN,           // "env.en"       bool  1
  SID_ENV_PERIOD,       // "env.period"   u16 1..600 s  5
  // --- Analysis ---
  SID_FFT_WINDOW,       // "fft.win"      enum {"Hann","Hamming","Blackman","Flat-top","Rect"}  0
  SID_FFT_AVG,          // "fft.avg"      u8 1..16  1
  SID_FFT_AVGMODE,      // "fft.avgmode"  enum {"Linear","Peak hold","Exponential"}  0
  //   All analysis bands are clamped by the analyzers to the usable bandwidth of
  //   the capture (<= 0.45 fs); e.g. at 800 Hz ODR the velocity band is 10..360 Hz.
  SID_VIB_LO,           // "vib.lo"       float 1..100 Hz  10
  SID_VIB_HI,           // "vib.hi"       float 50..1600 Hz  1000  (ISO 10816 band)
  SID_VIB_HF,           // "vib.hf"       float 50..1500 Hz  200
  SID_ENVA_LO,          // "enva.lo"      float 20..1500 Hz  150
  SID_ENVA_HI,          // "enva.hi"      float 50..1600 Hz  380
  SID_ENVM_LO,          // "envm.lo"      float 200..15000 Hz  2000
  SID_ENVM_HI,          // "envm.hi"      float 500..20000 Hz  8000
  SID_AUDIO_FFT,        // "audio.fft"    enum16 {1024,2048,4096}  4096
  // --- Analysis / Six bands (edges in orders of 1X; the analyzer sorts them) ---
  SID_BAND_E0,          // "band.e0"      float 0.05..1    0.20  (band 1 from)
  SID_BAND_E1,          // "band.e1"      float 0.3..1.5   0.80
  SID_BAND_E2,          // "band.e2"      float 0.8..2.5   1.20
  SID_BAND_E3,          // "band.e3"      float 1.5..5     2.20
  SID_BAND_E4,          // "band.e4"      float 2.5..15    3.80
  SID_BAND_E5,          // "band.e5"      float 5..50      10.20 (band 6 runs to vib.hi)
  // --- Automatic diagnostic ---
  SID_DIAG_SETUP,       // "diag.setup"   enum {"Auto","Machine details"}  0
  SID_DIAG_AUTO,        // "diag.auto"    bool  0  (start Automatic Diagnostic at power-up)
  SID_DIAG_MINCONF,     // "diag.minconf" u8 0..100 %  40
  // --- Units ---
  SID_UNIT_VEL,         // "units.vel"    enum {"mm/s","in/s"}  0
  SID_UNIT_ACC,         // "units.acc"    enum {"g","m/s2"}  0
  SID_UNIT_FREQ,        // "units.freq"   enum {"Hz","CPM","Orders"}  0
  SID_UNIT_TEMP,        // "units.temp"   enum {"C","F"}  0
  // --- Display ---
  SID_DISP_DRIVER,      // "disp.driver"  enum {"SH1106","SSD1306"}  0   (reboot)
  SID_DISP_CONTRAST,    // "disp.contrast" u8 0..255  200
  SID_DISP_FLIP,        // "disp.flip"    bool  0
  SID_DISP_INVERT,      // "disp.invert"  bool  0
  SID_DISP_DIM,         // "disp.dim"     u16 0..600 s (0=never)  30
  SID_DISP_OFF,         // "disp.off"     u16 0..3600 s (0=never)  180
  SID_DISP_REFRESH,     // "disp.refresh" u16 50..1000 ms  150
  SID_DISP_SPLASH,      // "disp.splash"  bool  1
  SID_DISP_HOME,        // "disp.home"    enum {"Dashboard","Overview","Spectrum","Diagnosis","Acoustic"}  0
  // --- Live views (carousel) ---
  SID_VIEW_FIRST,       // "view.overview" bool 1   (Settings::view[VIEW_OVERVIEW])
  SID_VIEW_LAST = SID_VIEW_FIRST + VIEW_COUNT - 1,
  //   order: overview, wave, spectrum, envelope, orders, axes, iso, diag,
  //          acoustic, micspec, waterfall, trend, environ, level, system,
  //          bands, peaks (the last two in Settings::viewExt[])
  // --- Input ---
  SID_ENC_REVERSE,      // "enc.rev"      bool  0
  SID_ENC_STEPS,        // "enc.steps"    enum16 {1,2,4} edges per detent  4
  SID_ENC_ACCEL,        // "enc.accel"    bool  1
  SID_ENC_LONGMS,       // "enc.long"     u16 300..2000 ms  600
  // --- Monitoring & logging ---
  SID_MON_AUTO,         // "mon.auto"     bool  0 (start recording at boot)
  SID_MON_GAP,          // "mon.gap"      u16 0..3600 s between captures  0
  SID_LOG_EN,           // "log.en"       bool  1
  SID_LOG_INTERVAL,     // "log.int"      u16 1..1440 min  10
  SID_LOG_ON_ALARM,     // "log.alarm"    bool  1
  // --- Alarms ---
  SID_ALARM_EN,         // "al.en"        bool  1
  SID_ALARM_LED,        // "al.led"       bool  1
  SID_ALARM_LATCH,      // "al.latch"     bool  0
  SID_ALARM_BUZZER,     // "al.buzzer"    bool  0 (optional buzzer on D5)
  // --- Comms ---
  SID_BLE_EN,           // "ble.en"       bool  1   (reboot)
  SID_BLE_NAME,         // "ble.name"     string ""  (reboot)
  SID_BLE_LIVE_MS,      // "ble.live"     u16 200..5000 ms  1000
  // --- Power ---
  SID_PWR_SLEEP,        // "pwr.sleep"    u16 0..240 min (0=never)  10
  SID_PWR_LED,          // "pwr.led"      bool  1
  SID_PWR_CUTOFF,       // "pwr.cutoff"   float 3.0..3.7 V  3.40
  SID_PWR_CHGDET,       // "pwr.chgdet"   bool  0 (TP4056 status pins wired to D6/D7)
  SID_LED_STATUS,       // "led.status"   bool  1 (RGB status LED)
  // --- Machine profile (scope = active profile unless noted) ---
  SID_PROFILE,          // "profile"      u8 1..4 (GLOBAL: activeProfile+1)
  SID_M_NAME,           // "m.name"       string "Machine N" (N = profile number; the registry
                        //   default is "" and an empty name is always replaced by "Machine N")
  SID_M_TYPE,           // "m.type"       enum {"Generic","Motor","Pump","Fan","Compressor","Gearbox","Spindle"}  1
  SID_M_ISO,            // "m.iso"        enum {"ISO I <15kW","ISO II 15-75kW","ISO III large rigid","ISO IV large soft","G2 rigid","G2 flexible","G1 rigid","G1 flexible"}  0
  SID_M_SPEEDMODE,      // "m.speed"      enum {"Auto","Manual"}  0
  SID_M_RPM,            // "m.rpm"        float 30..60000 RPM  1480
  SID_M_RPMTOL,         // "m.rpmtol"     float 1..50 %  20
  SID_M_LINE,           // "m.line"       enum16 {50,60} Hz  50
  SID_M_POLES,          // "m.poles"      enum16 {0,2,4,6,8,10,12}  0
  SID_M_TEETH,          // "m.teeth"      u16 0..500  0
  SID_M_BLADES,         // "m.blades"     u8 0..64  0
  SID_M_AXIAL,          // "m.axial"      enum {"X","Y","Z","Unknown"}  0
  SID_M_POINT,          // "m.point"      enum {"Motor NDE","Motor DE","Driven DE","Driven NDE","Gearbox","Other"}  0
  SID_M_BEARING,        // "m.brg"        enum {"None","Custom",<bearing library names>}  0
  SID_M_BRG_N,          // "m.brg.n"      u8 3..40  9
  SID_M_BRG_D,          // "m.brg.d"      float 0.5..100 mm  7.94
  SID_M_BRG_PD,         // "m.brg.pd"     float 5..500 mm  39.04
  SID_M_BRG_ANG,        // "m.brg.ang"    float 0..45 deg  0
  SID_M_ALARMMODE,      // "m.alarm"      enum {"ISO zones","Custom"}  0
  SID_M_VEL_WARN,       // "m.velw"       float 0.1..50 mm/s  2.8
  SID_M_VEL_ALARM,      // "m.vela"       float 0.1..100 mm/s  7.1
  SID_M_ACC_WARN,       // "m.accw"       float 0.05..16 g  1.0
  SID_M_ACC_ALARM,      // "m.acca"       float 0.05..16 g  3.0
  SID_M_KURT_WARN,      // "m.kurtw"      float 3..20  4.0
  SID_M_CREST_WARN,     // "m.crestw"     float 2..20  6.0
  SID_M_DB_WARN,        // "m.dbw"        float 40..130 dB(A)  85
  SID_M_TEMP_WARN,      // "m.tempw"      float 0..125 C  55
  SID_M_ANOM_WARN,      // "m.anomw"      float 1..20  3.0
  // --- Calibration (advanced; normally written by the calibration wizards) ---
  SID_CAL_AX_OX,        // "cal.ax.ox"    float -2..2 g  0
  SID_CAL_AX_OY,        // "cal.ax.oy"
  SID_CAL_AX_OZ,        // "cal.ax.oz"
  SID_CAL_AX_GX,        // "cal.ax.gx"    float 0.5..2  1
  SID_CAL_AX_GY,        // "cal.ax.gy"
  SID_CAL_AX_GZ,        // "cal.ax.gz"
  SID_CAL_IMU_OX,       // "cal.imu.ox"   float -2..2 g  0
  SID_CAL_IMU_OY,       // "cal.imu.oy"
  SID_CAL_IMU_OZ,       // "cal.imu.oz"
  SID_CAL_XMIC_DB,      // "cal.xmic.db"  float 60..160 dB  (default from -44 dBV/Pa at gain x4 = 118.5)
  SID_CAL_PDM_DB,       // "cal.pdm.db"   float 60..180 dB  130 (MP34DT05: -26 dBFS at 94 dB SPL and
                        //   0 dB gain; the default pdm.gain 20 = -10 dB; valid at Calibration::pdmCalGain)
  SID_CAL_BATT,         // "cal.batt"     float 1.5..3.0  2.0
  SID_COUNT
};

// ------------------------------------------------------------ registry -----
enum SettingType : uint8_t {
  ST_BOOL = 0,   // uint8_t 0/1
  ST_U8,         // uint8_t
  ST_U16,        // uint16_t
  ST_FLOAT,      // float
  ST_ENUM,       // uint8_t option index
  ST_ENUM16,     // uint16_t holding one of values[] (e.g. ODR in Hz)
  ST_STRING      // char[size]
};

// SettingDef::flags
enum SettingFlag : uint16_t {
  SF_PROFILE    = 0x0001, // field lives in the active MachineProfile (offset relative to it)
  SF_REBOOT     = 0x0002, // takes effect after reboot
  SF_ADVANCED   = 0x0004, // hidden from the basic OLED menu (shown under "Advanced")
  SF_READONLY   = 0x0008,
  SF_CAL        = 0x0010, // lives in Settings::cal (offset relative to Settings as usual)
  // what to re-apply after a change (App::applySettings consumes these)
  SF_APPLY_DISPLAY  = 0x0100,
  SF_APPLY_ENCODER  = 0x0200,
  SF_APPLY_LEDPOWER = 0x0400,
  SF_APPLY_PROFILE  = 0x0800, // profile switched -> reload baseline/bump data
  SF_APPLY_ANALYSIS = 0x1000, // analysis/averaging config changed -> reset averages
  SF_APPLY_SENSORS  = 0x2000, // sensor config changed -> reconfigure on next capture
  SF_APPLY_BLE      = 0x4000
};

struct SettingDef {
  uint16_t id;            // == index
  const char* key;        // protocol key, e.g. "adxl.odr"
  const char* label;      // OLED label (<= 13 chars), e.g. "ODR"
  const char* group;      // "Sensors/ADXL345", "Sensors/Onboard IMU", "Sensors/External mic",
                          // "Sensors/Onboard mic", "Sensors/Environment", "Analysis",
                          // "Analysis/Six bands", "Automatic diagnostic", "Units",
                          // "Display", "Display/Live views", "Input", "Monitor", "Alarms",
                          // "Comms", "Power", "Machine", "Machine/Bearing",
                          // "Machine/Thresholds", "Calibration"
                          // (sub-groups separated by '/'; Settings.cpp is authoritative)
  uint8_t type;           // SettingType
  uint16_t flags;         // SettingFlag bits
  uint16_t offset;        // offsetof(Settings, f) or offsetof(MachineProfile, f) if SF_PROFILE
  uint8_t size;           // bytes (string: capacity incl. NUL)
  float minV, maxV, step; // numeric limits (ENUM: 0..count-1)
  float defV;             // default (numeric types; ENUM = index; ENUM16 = value)
  const char* defS;       // default for strings
  uint8_t optionCount;
  const char* const* options;  // labels for ENUM / ENUM16 (count = optionCount)
  const uint16_t* values;      // ENUM16 values
  const char* unit;       // "Hz", "mm/s", "%", "" ...
  uint8_t decimals;       // display precision for floats
  const char* help;       // one-line help (dashboard tooltip / OLED footer)
};

extern Settings g_settings;

// registry access
uint16_t settingsCount();                         // == SID_COUNT
const SettingDef& settingDef(uint16_t id);
const SettingDef* settingFind(const char* key);   // nullptr if unknown
void* settingPtr(const SettingDef& d);            // resolves SF_PROFILE to the active profile

// typed get/set (validated + clamped; set marks dirty and records apply flags)
float settingGet(uint16_t id);                    // BOOL 0/1, ENUM index, ENUM16 value, numbers
bool  settingSet(uint16_t id, float value);       // false if out of range / invalid / read-only
int   settingOptionIndex(uint16_t id);            // ENUM/ENUM16 current option index (-1 otherwise)
bool  settingSetOptionIndex(uint16_t id, int index);
const char* settingOptionLabel(uint16_t id, int index);
bool  settingGetText(uint16_t id, char* out, size_t n);   // human text, e.g. "3200 Hz", "On", "Hann"
bool  settingGetRaw(uint16_t id, char* out, size_t n);    // protocol text: "3200", "1", "2", "Pump 1"
bool  settingSetText(uint16_t id, const char* text, char* err, size_t errLen);
                                                  // accepts numbers, enum labels or values,
                                                  // on/off/true/false/1/0, strings (truncated)
// lifecycle
void settingsLoadDefaults(bool keepCalibration);  // whole struct (profiles + optionally cal)
void profileLoadDefaults(MachineProfile& p, uint8_t index);
void settingsValidateAll();                       // clamp every field to its range
uint32_t settingsCrc(const Settings& s);

// Stored records (SettingsRecord.cpp: no Arduino dependency, host-tested)
// settingsRecordAdopt: `s` holds `recordBytes` bytes read from flash.  Accepts
// a valid record of the current layout (sizeof(Settings), version 3 and up)
// or of the version 1-2 layout (MM_SETTINGS_V2_SIZE: its prefix is kept, the
// fields appended since are zeroed for settingsMigrate()).  false = reject.
bool settingsRecordAdopt(Settings& s, uint32_t recordBytes);
bool settingsMigrate(Settings& s);                // upgrade an older record (Version.h);
                                                  // true if anything changed (save it)
MachineProfile& activeProfile();

// change tracking
bool settingsDirty();
uint32_t settingsDirtySinceMs();
void settingsClearDirty();
uint16_t settingsTakeApplyFlags();                // returns & clears accumulated SF_APPLY_* bits
void settingsNotifyChanged(uint16_t id);          // used internally by setters

// helpers for consumers
uint8_t settingAxialAxis();                       // Axis from activeProfile().axialOpt
float adxlRangeG(uint8_t rangeCode);              // 2,4,8,16
const char* settingsGroupOf(uint16_t id);

} // namespace mm
