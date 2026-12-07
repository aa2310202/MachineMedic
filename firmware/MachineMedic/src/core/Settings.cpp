// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - Settings.cpp
//  The settings registry and everything built on it: typed and text access
//  with validation, factory defaults, change tracking (dirty + apply flags)
//  and the CRC that protects the struct in flash.
//
//  * kDefs[] is constexpr: it lives in flash, and the compiler proves that
//    row i describes SettingId i, that every OLED label fits in 13 characters
//    and that each enum16 has as many labels as values.
//  * Rows flagged SF_PROFILE hold offsets into MachineProfile and always act
//    on the ACTIVE profile (settingPtr).  Defaults and settingsValidateAll()
//    visit all MM_MAX_PROFILES profiles.
//  * "m.brg" is the one row whose option list is only known at run time (the
//    bearing library in analysis/Bearings.h).  settingDef() hands out a RAM
//    copy of that row whose label array is filled on first use.
//  * Nothing that arrives from flash or from a link is trusted: numbers are
//    range checked, enum indices bounded, strings terminated and limited to
//    printable ASCII (the OLED fonts contain nothing else).
// =============================================================================
#include "Settings.h"

#include <Arduino.h>                // millis()
#include <ctype.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "CorePrivate.h"
#include "../config/BoardConfig.h"  // MM_BATT_DIVIDER
#include "../config/Version.h"      // MM_SETTINGS_VERSION
#include "../drivers/PdmMic.h"      // PDM_DEFAULT_GAIN
#include "../drivers/Display.h"     // DisplayDriver (disp.driver options)
#include "../analysis/Bearings.h"   // labels of the "m.brg" options

namespace mm {

Settings g_settings;

namespace {

template <typename T, size_t N>
constexpr uint8_t countOf(const T (&)[N]) { return static_cast<uint8_t>(N); }

// ------------------------------------------------------------------ groups --
constexpr const char* kGrpAdxl  = "Sensors/ADXL345";
constexpr const char* kGrpImu   = "Sensors/Onboard IMU";
constexpr const char* kGrpXmic  = "Sensors/External mic";
constexpr const char* kGrpPdm   = "Sensors/Onboard mic";
constexpr const char* kGrpEnv   = "Sensors/Environment";
constexpr const char* kGrpAna   = "Analysis";
constexpr const char* kGrpBands = "Analysis/Six bands";
constexpr const char* kGrpDiag  = "Automatic diagnostic";
constexpr const char* kGrpUnits = "Units";
constexpr const char* kGrpDisp  = "Display";
constexpr const char* kGrpViews = "Display/Live views";
constexpr const char* kGrpInput = "Input";
constexpr const char* kGrpMon   = "Monitor";
constexpr const char* kGrpAlarm = "Alarms";
constexpr const char* kGrpComms = "Comms";
constexpr const char* kGrpPower = "Power";
constexpr const char* kGrpMach  = "Machine";
constexpr const char* kGrpBrg   = "Machine/Bearing";
constexpr const char* kGrpThr   = "Machine/Thresholds";
constexpr const char* kGrpCal   = "Calibration";

// ------------------------------------------------------------ flag shorthands
constexpr uint16_t kAdv  = SF_ADVANCED;
constexpr uint16_t kProf = SF_PROFILE;
constexpr uint16_t kBoot = SF_REBOOT;
constexpr uint16_t kCal  = SF_CAL | SF_ADVANCED;
constexpr uint16_t kSens = SF_APPLY_SENSORS;
constexpr uint16_t kCapt = SF_APPLY_SENSORS | SF_APPLY_ANALYSIS; // rate / length: spectra change shape
constexpr uint16_t kAna  = SF_APPLY_ANALYSIS;
constexpr uint16_t kDisp = SF_APPLY_DISPLAY;
constexpr uint16_t kEnc  = SF_APPLY_ENCODER;
constexpr uint16_t kLedP = SF_APPLY_LEDPOWER;
constexpr uint16_t kBle  = SF_APPLY_BLE;
constexpr uint16_t kApplyAll = SF_APPLY_DISPLAY | SF_APPLY_ENCODER | SF_APPLY_LEDPOWER |
                               SF_APPLY_PROFILE | SF_APPLY_ANALYSIS | SF_APPLY_SENSORS |
                               SF_APPLY_BLE;

// ----------------------------------------------------------- option tables --
// ENUM16 labels are what menus and the dashboard show; values[] is what is
// stored and what the protocol carries.
constexpr const char* kOptRange[]     = {"2g", "4g", "8g", "16g"};
constexpr const char* kOptAdxlOdr[]   = {"100", "200", "400", "800", "1600", "3200"};
constexpr uint16_t    kValAdxlOdr[]   = {100, 200, 400, 800, 1600, 3200};
constexpr const char* kOptAdxlN[]     = {"1024", "2048", "4096"};
constexpr uint16_t    kValAdxlN[]     = {1024, 2048, 4096};
constexpr const char* kOptBus[]       = {"Auto", "I2C", "SPI"};
constexpr const char* kOptImuOdr[]    = {"~100 Hz", "~200 Hz", "~400 Hz", "~800 Hz"};
constexpr const char* kOptImuN[]      = {"256", "512", "1024"};
constexpr uint16_t    kValImuN[]      = {256, 512, 1024};
constexpr const char* kOptPdmRate[]   = {"16000", "41667"};
constexpr uint16_t    kValPdmRate[]   = {16000, 41667};
// The microphones share one MM_AUDIO_ARENA_N (12288) sample arena: the largest
// option is exactly the arena; Acquisition clamps to each mic's share.
constexpr const char* kOptAudioN[]    = {"2048", "4096", "8192", "12288"};
constexpr uint16_t    kValAudioN[]    = {2048, 4096, 8192, 12288};
constexpr const char* kOptXmicRate[]  = {"8000", "16000", "20000", "32000", "40000"};
constexpr uint16_t    kValXmicRate[]  = {8000, 16000, 20000, 32000, 40000};
constexpr const char* kOptXmicGain[]  = {"x1 600mV", "x2 300mV", "x4 150mV"};
constexpr const char* kOptXmicInput[] = {"Direct", "Circuit"};
constexpr const char* kOptWindow[]    = {"Hann", "Hamming", "Blackman", "Flat-top", "Rect"};
constexpr const char* kOptAvgMode[]   = {"Linear", "Peak hold", "Exponential"};
constexpr const char* kOptFftN[]      = {"1024", "2048", "4096"};
constexpr uint16_t    kValFftN[]      = {1024, 2048, 4096};
constexpr const char* kOptUnitVel[]   = {"mm/s", "in/s"};
constexpr const char* kOptUnitAcc[]   = {"g", "m/s2"};
constexpr const char* kOptUnitFreq[]  = {"Hz", "CPM", "Orders"};
constexpr const char* kOptUnitTemp[]  = {"C", "F"};
constexpr const char* kOptDriver[]    = {"SH1106", "SSD1306", "TFT 1.44 A", "TFT 1.44 B", "TFT 1.44 C", "TFT 1.44 D"};
constexpr const char* kOptHome[]      = {"Dashboard", "Overview", "Spectrum", "Diagnosis", "Acoustic"};
constexpr const char* kOptEncSteps[]  = {"1", "2", "4"};
constexpr uint16_t    kValEncSteps[]  = {1, 2, 4};
constexpr const char* kOptMType[]     = {"Generic", "Motor", "Pump", "Fan", "Compressor", "Gearbox", "Spindle"};
constexpr const char* kOptIso[]       = {"ISO I <15kW", "ISO II 15-75kW", "ISO III large rigid",
                                         "ISO IV large soft", "G2 rigid", "G2 flexible",
                                         "G1 rigid", "G1 flexible"};
constexpr const char* kOptSpeedMode[] = {"Auto", "Manual"};
constexpr const char* kOptLine[]      = {"50", "60"};
constexpr uint16_t    kValLine[]      = {50, 60};
constexpr const char* kOptPoles[]     = {"Unknown", "2", "4", "6", "8", "10", "12"};
constexpr uint16_t    kValPoles[]     = {0, 2, 4, 6, 8, 10, 12};
constexpr const char* kOptAxial[]     = {"X", "Y", "Z", "Unknown"};
constexpr const char* kOptPoint[]     = {"Motor NDE", "Motor DE", "Driven DE", "Driven NDE", "Gearbox", "Other"};
constexpr const char* kOptBearing[]   = {"None", "Custom"};   // + library, see bearingRow()
constexpr const char* kOptAlarmMode[] = {"ISO zones", "Custom"};
constexpr const char* kOptDiagSetup[] = {"Auto", "Machine details"};

static_assert(countOf(kOptAdxlOdr) == countOf(kValAdxlOdr), "adxl.odr labels/values");
static_assert(countOf(kOptAdxlN) == countOf(kValAdxlN), "adxl.n labels/values");
static_assert(countOf(kOptImuN) == countOf(kValImuN), "imu.n labels/values");
static_assert(countOf(kOptPdmRate) == countOf(kValPdmRate), "pdm.rate labels/values");
static_assert(countOf(kOptAudioN) == countOf(kValAudioN), "pdm.n/xmic.n labels/values");
// xmic.input lives in what used to be padding: the layout must not move.
static_assert(offsetof(Settings, xmicInput) == offsetof(Settings, xmicDetect) + 1 &&
              offsetof(Settings, xmicRate) == offsetof(Settings, xmicInput) + 1, "xmic.input must fill the padding byte");
static_assert(kValAudioN[countOf(kValAudioN) - 1] == MM_AUDIO_ARENA_N,
              "pdm.n/xmic.n: the largest option must be the whole audio arena (Limits.h)");
static_assert(countOf(kOptXmicRate) == countOf(kValXmicRate), "xmic.rate labels/values");
static_assert(countOf(kOptFftN) == countOf(kValFftN), "audio.fft labels/values");
static_assert(countOf(kOptEncSteps) == countOf(kValEncSteps), "enc.steps labels/values");
static_assert(countOf(kOptLine) == countOf(kValLine), "m.line labels/values");
static_assert(countOf(kOptPoles) == countOf(kValPoles), "m.poles labels/values");
static_assert(countOf(kOptWindow) == WIN_COUNT, "fft.win options != WindowType");
static_assert(countOf(kOptHome) == HOME_COUNT, "disp.home options != HomeScreen");
static_assert(countOf(kOptDriver) == DRV_COUNT, "disp.driver options != DisplayDriver");
static_assert(countOf(kOptMType) == MT_COUNT, "m.type options != MachineType");
static_assert(countOf(kOptIso) == ISO_CLASS_COUNT, "m.iso options != IsoClass");
static_assert(countOf(kOptPoint) == MP_COUNT, "m.point options != MeasurementPoint");
static_assert(countOf(kOptDiagSetup) == DIAG_SETUP_COUNT, "diag.setup options != DiagSetup");
// The version 1-2 record layout (firmware 1.0.0 - 1.3.1) is the prefix of
// this one: new fields are only ever appended before crc (SettingsRecord.cpp).
static_assert(MM_SETTINGS_V2_SIZE == 616 && offsetof(Settings, cal) == 536 && offsetof(Settings, profiles) == 168,
              "the stored prefix of Settings must keep the version 1-2 layout");
static_assert(offsetof(Settings, crc) + sizeof(uint32_t) == sizeof(Settings) && sizeof(Settings) == 644,
              "crc must be the last field; a new layout needs a step in SettingsRecord.cpp and Version.h");

// -------------------------------------------------------------- row macros --
// FS / FP expand to "offset, size" of a Settings / MachineProfile member.
#define FS(f) static_cast<uint16_t>(offsetof(Settings, f)), \
              static_cast<uint8_t>(sizeof(static_cast<Settings*>(nullptr)->f))
#define FP(f) static_cast<uint16_t>(offsetof(MachineProfile, f)), \
              static_cast<uint8_t>(sizeof(static_cast<MachineProfile*>(nullptr)->f))

// Field order of SettingDef: id key label group type flags offset size
//                            min max step def defS optionCount options values
//                            unit decimals help
#define ROW_BOOL(id, key, label, grp, fl, fld, def, help)                         \
  { id, key, label, grp, ST_BOOL, static_cast<uint16_t>(fl), fld,                 \
    0.0f, 1.0f, 1.0f, static_cast<float>(def), nullptr, 0, nullptr, nullptr, "", 0, help }
#define ROW_INT(ty, id, key, label, grp, fl, fld, mn, mx, st, def, unit, help)    \
  { id, key, label, grp, ty, static_cast<uint16_t>(fl), fld,                      \
    static_cast<float>(mn), static_cast<float>(mx), static_cast<float>(st),       \
    static_cast<float>(def), nullptr, 0, nullptr, nullptr, unit, 0, help }
#define ROW_FLT(id, key, label, grp, fl, fld, mn, mx, st, def, unit, dec, help)   \
  { id, key, label, grp, ST_FLOAT, static_cast<uint16_t>(fl), fld,                \
    static_cast<float>(mn), static_cast<float>(mx), static_cast<float>(st),       \
    static_cast<float>(def), nullptr, 0, nullptr, nullptr, unit, dec, help }
#define ROW_ENUM(id, key, label, grp, fl, fld, opts, def, help)                   \
  { id, key, label, grp, ST_ENUM, static_cast<uint16_t>(fl), fld,                 \
    0.0f, static_cast<float>(countOf(opts) - 1), 1.0f, static_cast<float>(def),   \
    nullptr, countOf(opts), opts, nullptr, "", 0, help }
#define ROW_E16(id, key, label, grp, fl, fld, opts, vals, def, unit, help)        \
  { id, key, label, grp, ST_ENUM16, static_cast<uint16_t>(fl), fld,               \
    static_cast<float>(vals[0]), static_cast<float>(vals[countOf(vals) - 1]),     \
    1.0f, static_cast<float>(def), nullptr, countOf(opts), opts, vals, unit, 0, help }
#define ROW_STR(id, key, label, grp, fl, fld, def, help)                          \
  { id, key, label, grp, ST_STRING, static_cast<uint16_t>(fl), fld,               \
    0.0f, 0.0f, 0.0f, 0.0f, def, 0, nullptr, nullptr, "", 0, help }
#define ROW_VIEW(v, key, label, help)                                             \
  ROW_BOOL(static_cast<uint16_t>(SID_VIEW_FIRST + (v)), key, label, kGrpViews,    \
           kDisp, FS(view[v]), 1, help)

// =================================================================== table ==
// One row per SettingId, in enum order (checked below).  Defaults and ranges
// follow the authoritative comments in Settings.h.
constexpr SettingDef kDefs[] = {
  // ----------------------------------------------------- Sensors / ADXL345
  ROW_BOOL(SID_ADXL_EN, "adxl.en", "Enabled", kGrpAdxl, kSens, FS(adxlEn), 1,
           "Use the ADXL345 accelerometer on the mounting nut"),
  ROW_ENUM(SID_ADXL_RANGE, "adxl.range", "Range", kGrpAdxl, kSens, FS(adxlRange), kOptRange, 3,
           "Full-scale range; 16g keeps impacts from clipping"),
  ROW_E16(SID_ADXL_ODR, "adxl.odr", "Sample rate", kGrpAdxl, kCapt, FS(adxlOdr),
          kOptAdxlOdr, kValAdxlOdr, 800, "Hz",
          "I2C: 800 Hz recommended, 1600 experimental; 3200 needs an SPI board"),
  ROW_E16(SID_ADXL_N, "adxl.n", "Samples", kGrpAdxl, kCapt, FS(adxlN), kOptAdxlN, kValAdxlN, 2048, "",
          "Samples per axis per capture; resolution = rate / N (0.39 Hz at 800/2048)"),
  ROW_ENUM(SID_ADXL_BUS, "adxl.bus", "Bus", kGrpAdxl, kBoot | kAdv | kSens, FS(adxlBus), kOptBus, 0,
           "Auto tries I2C (0x53, 0x1D) and then SPI; SPI needs an 8-pin board"),
  // ------------------------------------------------- Sensors / Onboard IMU
  ROW_BOOL(SID_IMU_EN, "imu.en", "Enabled", kGrpImu, kSens, FS(imuEn), 1,
           "Use the Nano's onboard IMU as a second vibration sensor"),
  ROW_ENUM(SID_IMU_ODR, "imu.odr", "Sample rate", kGrpImu, kCapt, FS(imuOdr), kOptImuOdr, 3,
           "Nominal IMU rate (the true rate is measured on every capture)"),
  ROW_ENUM(SID_IMU_RANGE, "imu.range", "Range", kGrpImu, kSens, FS(imuRange), kOptRange, 1,
           "IMU accelerometer full-scale range"),
  ROW_E16(SID_IMU_N, "imu.n", "Samples", kGrpImu, kCapt | kAdv, FS(imuN), kOptImuN, kValImuN, 1024, "",
          "IMU samples per axis per capture"),
  ROW_BOOL(SID_IMU_GYRO, "imu.gyro", "Gyroscope", kGrpImu, kSens | kAdv, FS(imuGyro), 0,
           "Also read the gyroscope (raw values and streaming)"),
  ROW_BOOL(SID_IMU_MAG, "imu.mag", "Magnetometer", kGrpImu, kSens | kAdv, FS(imuMag), 0,
           "Also read the magnetometer (raw values and streaming)"),
  // ------------------------------------------------- Sensors / Onboard mic
  ROW_BOOL(SID_PDM_EN, "pdm.en", "Enabled", kGrpPdm, kSens, FS(pdmEn), 1,
           "Use the Nano's onboard PDM microphone"),
  ROW_E16(SID_PDM_RATE, "pdm.rate", "Sample rate", kGrpPdm, kCapt | kAdv, FS(pdmRate),
          kOptPdmRate, kValPdmRate, 16000, "Hz",
          "PDM sample rate; 41667 Hz extends the audio band to ~20 kHz"),
  ROW_INT(ST_U8, SID_PDM_GAIN, "pdm.gain", "Gain", kGrpPdm, kSens, FS(pdmGain), 0, 80, 1,
          PDM_DEFAULT_GAIN, "",
          "PDM gain register: 0 = -20 dB, 40 = 0 dB, 80 = +20 dB (0.5 dB steps)"),
  ROW_E16(SID_PDM_N, "pdm.n", "Samples", kGrpPdm, kCapt | kAdv, FS(pdmN), kOptAudioN, kValAudioN, 4096, "",
          "Samples per capture; with the ext mic on it gets what that leaves of 12288"),
  // ------------------------------------------------ Sensors / External mic
  ROW_BOOL(SID_XMIC_EN, "xmic.en", "Enabled", kGrpXmic, kSens, FS(xmicEn), 1,
           "Use the external microphone module (KY-037 type)"),
  ROW_ENUM(SID_XMIC_INPUT, "xmic.input", "Input", kGrpXmic, kSens, FS(xmicInput), kOptXmicInput, 0,
           "Direct: module AO straight to A0, range set automatically. Circuit: via the mic circuit"),
  ROW_E16(SID_XMIC_RATE, "xmic.rate", "Sample rate", kGrpXmic, kCapt, FS(xmicRate),
          kOptXmicRate, kValXmicRate, 32000, "Hz",
          "ADC sample rate (the mic circuit filters above ~14 kHz)"),
  ROW_ENUM(SID_XMIC_GAIN, "xmic.gain", "Gain", kGrpXmic, kSens, FS(xmicGain), kOptXmicGain, 2,
           "Circuit input only: x4 for quiet machines, x1 if loud sounds clip"),
  ROW_E16(SID_XMIC_N, "xmic.n", "Samples", kGrpXmic, kCapt | kAdv, FS(xmicN), kOptAudioN, kValAudioN, 8192, "",
          "Samples per capture (at most 8192 while the onboard mic is also on)"),
  ROW_BOOL(SID_XMIC_DETECT, "xmic.detect", "Mic detect", kGrpXmic, kSens | kAdv, FS(xmicDetect), 1,
           "Skip the external mic when its module is not detected (AO level on A0, or A2 with the circuit)"),
  // ------------------------------------------------- Sensors / Environment
  ROW_BOOL(SID_ENV_EN, "env.en", "Enabled", kGrpEnv, kSens, FS(envEn), 1,
           "Read the onboard temperature, humidity and pressure sensors"),
  ROW_INT(ST_U16, SID_ENV_PERIOD, "env.period", "Interval", kGrpEnv, kSens, FS(envPeriodS),
          1, 600, 1, 5, "s", "Time between environmental readings"),
  // ------------------------------------------------------------- Analysis
  ROW_ENUM(SID_FFT_WINDOW, "fft.win", "Window", kGrpAna, kAna, FS(fftWindow), kOptWindow, 0,
           "Hann for general use, Flat-top for accurate peak amplitudes"),
  ROW_INT(ST_U8, SID_FFT_AVG, "fft.avg", "Averages", kGrpAna, kAna, FS(fftAvg), 1, 16, 1, 1, "",
          "Spectra averaged into each result (1 = no averaging)"),
  ROW_ENUM(SID_FFT_AVGMODE, "fft.avgmode", "Avg mode", kGrpAna, kAna | kAdv, FS(fftAvgMode),
           kOptAvgMode, 0, "How successive spectra are combined"),
  ROW_FLT(SID_VIB_LO, "vib.lo", "Vel band lo", kGrpAna, kAna, FS(velLoHz), 1, 100, 1, 10, "Hz", 1,
          "Velocity band low edge (ISO 10816: 10 Hz; 2 Hz below 600 RPM)"),
  ROW_FLT(SID_VIB_HI, "vib.hi", "Vel band hi", kGrpAna, kAna, FS(velHiHz), 50, 1600, 10, 1000, "Hz", 0,
          "Velocity band high edge (ISO: 1000 Hz; capped at 0.45 x rate)"),
  ROW_FLT(SID_VIB_HF, "vib.hf", "HF band from", kGrpAna, kAna | kAdv, FS(hfLoHz), 50, 1500, 10, 200, "Hz", 0,
          "Start of the high-frequency band (bearing and gear energy)"),
  ROW_FLT(SID_ENVA_LO, "enva.lo", "Env band lo", kGrpAna, kAna | kAdv, FS(envALoHz), 20, 1500, 10, 150, "Hz", 0,
          "Accelerometer envelope (demodulation) band, low edge"),
  ROW_FLT(SID_ENVA_HI, "enva.hi", "Env band hi", kGrpAna, kAna | kAdv, FS(envAHiHz), 50, 1600, 10, 380, "Hz", 0,
          "Accelerometer envelope band, high edge (capped at 0.45 x rate)"),
  ROW_FLT(SID_ENVM_LO, "envm.lo", "Mic env lo", kGrpAna, kAna | kAdv, FS(envMLoHz), 200, 15000, 100, 2000, "Hz", 0,
          "Microphone envelope band, low edge"),
  ROW_FLT(SID_ENVM_HI, "envm.hi", "Mic env hi", kGrpAna, kAna | kAdv, FS(envMHiHz), 500, 20000, 100, 8000, "Hz", 0,
          "Microphone envelope band, high edge"),
  ROW_E16(SID_AUDIO_FFT, "audio.fft", "Audio FFT", kGrpAna, kAna | kAdv, FS(audioFftN), kOptFftN, kValFftN, 4096, "",
          "Audio FFT segment length (Welch averaging over the capture)"),
  // --------------------------------------------------- Analysis / Six bands
  // Edges in orders of 1X; the analyzer uses them sorted.  Band 6 runs from
  // the last edge to vib.hi.  Only the result changes: no averages restart.
  ROW_FLT(SID_BAND_E0, "band.e0", "Band 1 from", kGrpBands, 0, FS(bandEdge[0]), 0.05, 1, 0.05,
          MM_BAND_EDGE_DEFAULT[0], "X", 2, "Six-band method: start of band 1 (sub-synchronous), orders of 1X"),
  ROW_FLT(SID_BAND_E1, "band.e1", "Band 2 from", kGrpBands, 0, FS(bandEdge[1]), 0.3, 1.5, 0.05,
          MM_BAND_EDGE_DEFAULT[1], "X", 2, "Six-band method: start of band 2 (1X), orders of 1X"),
  ROW_FLT(SID_BAND_E2, "band.e2", "Band 3 from", kGrpBands, 0, FS(bandEdge[2]), 0.8, 2.5, 0.05,
          MM_BAND_EDGE_DEFAULT[2], "X", 2, "Six-band method: start of band 3 (2X), orders of 1X"),
  ROW_FLT(SID_BAND_E3, "band.e3", "Band 4 from", kGrpBands, 0, FS(bandEdge[3]), 1.5, 5, 0.05,
          MM_BAND_EDGE_DEFAULT[3], "X", 2, "Six-band method: start of band 4 (3X), orders of 1X"),
  ROW_FLT(SID_BAND_E4, "band.e4", "Band 5 from", kGrpBands, 0, FS(bandEdge[4]), 2.5, 15, 0.1,
          MM_BAND_EDGE_DEFAULT[4], "X", 2, "Six-band method: start of band 5 (4-10X), orders of 1X"),
  ROW_FLT(SID_BAND_E5, "band.e5", "Band 6 from", kGrpBands, 0, FS(bandEdge[5]), 5, 50, 0.1,
          MM_BAND_EDGE_DEFAULT[5], "X", 2, "Six-band method: start of band 6 (>10X, up to the velocity band top)"),
  // ------------------------------------------------- Automatic diagnostic
  ROW_ENUM(SID_DIAG_SETUP, "diag.setup", "Setup", kGrpDiag, 0, FS(diagSetup), kOptDiagSetup, DIAG_SETUP_AUTO,
           "Auto: no machine data needed. Machine details: the active profile as entered"),
  ROW_BOOL(SID_DIAG_AUTO, "diag.auto", "Start at boot", kGrpDiag, 0, FS(diagAuto), 0,
           "Start Automatic Diagnostic at power-up (it records and diagnoses continuously)"),
  ROW_INT(ST_U8, SID_DIAG_MINCONF, "diag.minconf", "Min confid.", kGrpDiag, kAna, FS(diagMinConf),
          0, 100, 5, 40, "%", "Findings below this confidence are not reported"),
  // ---------------------------------------------------------------- Units
  ROW_ENUM(SID_UNIT_VEL, "units.vel", "Velocity", kGrpUnits, kDisp, FS(unitVel), kOptUnitVel, 0,
           "Unit for vibration velocity"),
  ROW_ENUM(SID_UNIT_ACC, "units.acc", "Acceleration", kGrpUnits, kDisp, FS(unitAcc), kOptUnitAcc, 0,
           "Unit for acceleration"),
  ROW_ENUM(SID_UNIT_FREQ, "units.freq", "Frequency", kGrpUnits, kDisp, FS(unitFreq), kOptUnitFreq, 0,
           "Frequency axis: Hz, cycles per minute or orders of shaft speed"),
  ROW_ENUM(SID_UNIT_TEMP, "units.temp", "Temperature", kGrpUnits, kDisp, FS(unitTemp), kOptUnitTemp, 0,
           "Unit for temperature"),
  // -------------------------------------------------------------- Display
  ROW_ENUM(SID_DISP_DRIVER, "disp.driver", "Driver", kGrpDisp, kBoot, FS(dispDriver), kOptDriver, 0,
           "OLED SH1106 / SSD1306, or a 1.44\" TFT variant (TFT A is used when no OLED answers)"),
  ROW_INT(ST_U8, SID_DISP_CONTRAST, "disp.contrast", "Contrast", kGrpDisp, kDisp, FS(dispContrast),
          0, 255, 5, 200, "", "Brightness: OLED contrast or TFT backlight"),
  ROW_BOOL(SID_DISP_FLIP, "disp.flip", "Rotate 180", kGrpDisp, kDisp, FS(dispFlip), 0,
           "Turn the picture upside down"),
  ROW_BOOL(SID_DISP_INVERT, "disp.invert", "Invert", kGrpDisp, kDisp, FS(dispInvert), 0,
           "Dark text on a bright background"),
  ROW_INT(ST_U16, SID_DISP_DIM, "disp.dim", "Dim after", kGrpDisp, kDisp, FS(dispDimS),
          0, 600, 5, 30, "s", "Dim the screen after this idle time (0 = never)"),
  ROW_INT(ST_U16, SID_DISP_OFF, "disp.off", "Off after", kGrpDisp, kDisp, FS(dispOffS),
          0, 3600, 10, 180, "s", "Switch the screen off after this idle time (0 = never)"),
  ROW_INT(ST_U16, SID_DISP_REFRESH, "disp.refresh", "Refresh", kGrpDisp, kDisp | kAdv, FS(dispRefreshMs),
          50, 1000, 10, 150, "ms", "Redraw interval of the live screens"),
  ROW_BOOL(SID_DISP_SPLASH, "disp.splash", "Splash screen", kGrpDisp, kDisp, FS(dispSplash), 1,
           "Show the logo at power-up"),
  ROW_ENUM(SID_DISP_HOME, "disp.home", "Home screen", kGrpDisp, kDisp, FS(dispHome), kOptHome, 0,
           "First live screen shown after power-up"),
  // ------------------------------------------------- Display / Live views
  ROW_VIEW(VIEW_OVERVIEW,  "view.overview",  "Overview",     "Live screen: velocity, ISO zone, acceleration, RPM"),
  ROW_VIEW(VIEW_WAVE,      "view.wave",      "Waveform",     "Live screen: time signal of the selected sensor"),
  ROW_VIEW(VIEW_SPECTRUM,  "view.spectrum",  "Spectrum",     "Live screen: vibration spectrum with 1X markers"),
  ROW_VIEW(VIEW_ENVELOPE,  "view.envelope",  "Envelope",     "Live screen: envelope spectrum with bearing markers"),
  ROW_VIEW(VIEW_ORDERS,    "view.orders",    "Orders",       "Live screen: bar chart of 0.5X to 10X"),
  ROW_VIEW(VIEW_AXES,      "view.axes",      "Axes",         "Live screen: velocity per axis, radial and axial"),
  ROW_VIEW(VIEW_ISO,       "view.iso",       "ISO severity", "Live screen: ISO 10816 severity gauge"),
  ROW_VIEW(VIEW_DIAG,      "view.diag",      "Diagnosis",    "Live screen: fault findings (while Automatic Diagnostic runs)"),
  ROW_VIEW(VIEW_ACOUSTIC,  "view.acoustic",  "Acoustic",     "Live screen: sound level and octave bands"),
  ROW_VIEW(VIEW_MICSPEC,   "view.micspec",   "Mic spectrum", "Live screen: audio spectrum with peak markers"),
  ROW_VIEW(VIEW_WATERFALL, "view.waterfall", "Waterfall",    "Live screen: scrolling spectrogram"),
  ROW_VIEW(VIEW_TREND,     "view.trend",     "Trend",        "Live screen: session history of velocity and dB(A)"),
  ROW_VIEW(VIEW_ENVIRON,   "view.environ",   "Environment",  "Live screen: temperature, humidity, pressure"),
  ROW_VIEW(VIEW_LEVEL,     "view.level",     "Level",        "Live screen: bubble level for mounting the sensor"),
  ROW_VIEW(VIEW_SYSTEM,    "view.system",    "System",       "Live screen: battery, Bluetooth, uptime, firmware"),
  // views added in 1.4.0 live in Settings::viewExt[] (appended in settings version 3)
  ROW_BOOL(static_cast<uint16_t>(SID_VIEW_FIRST + VIEW_BANDS), "view.bands", "Bands", kGrpViews, kDisp,
           FS(viewExt[0]), 1, "Live screen: six-band method, velocity per band of orders"),
  ROW_BOOL(static_cast<uint16_t>(SID_VIEW_FIRST + VIEW_PEAKS), "view.peaks", "Peaks", kGrpViews, kDisp,
           FS(viewExt[1]), 1, "Live screen: strongest spectral peaks (Hz, order, mm/s)"),
  // ---------------------------------------------------------------- Input
  ROW_BOOL(SID_ENC_REVERSE, "enc.rev", "Reverse", kGrpInput, kEnc, FS(encReverse), 0,
           "Swap the knob's turning direction"),
  ROW_E16(SID_ENC_STEPS, "enc.steps", "Steps/detent", kGrpInput, kEnc | kAdv, FS(encSteps),
          kOptEncSteps, kValEncSteps, 4, "", "Quadrature edges per click (KY-040: 4)"),
  ROW_BOOL(SID_ENC_ACCEL, "enc.accel", "Acceleration", kGrpInput, kEnc, FS(encAccel), 1,
           "Bigger steps when the knob is turned quickly"),
  ROW_INT(ST_U16, SID_ENC_LONGMS, "enc.long", "Long press", kGrpInput, kEnc | kAdv, FS(encLongMs),
          300, 2000, 50, 600, "ms", "Hold time that counts as a long press"),
  // ------------------------------------------------- Monitoring & logging
  ROW_BOOL(SID_MON_AUTO, "mon.auto", "Auto record", kGrpMon, 0, FS(monAuto), 0,
           "Start recording by itself at power-up (off: wait for Record)"),
  ROW_INT(ST_U16, SID_MON_GAP, "mon.gap", "Capture gap", kGrpMon, 0, FS(monGapS),
          0, 3600, 1, 0, "s", "Pause between captures while recording (0 = back to back)"),
  ROW_BOOL(SID_LOG_EN, "log.en", "Trend log", kGrpMon, 0, FS(logEn), 1,
           "Store trend records in flash while recording"),
  ROW_INT(ST_U16, SID_LOG_INTERVAL, "log.int", "Log interval", kGrpMon, 0, FS(logIntervalMin),
          1, 1440, 1, 10, "min", "Time between trend records"),
  ROW_BOOL(SID_LOG_ON_ALARM, "log.alarm", "Log on alarm", kGrpMon, 0, FS(logOnAlarm), 1,
           "Also store a record whenever an alarm is raised"),
  // --------------------------------------------------------------- Alarms
  ROW_BOOL(SID_ALARM_EN, "al.en", "Alarms", kGrpAlarm, 0, FS(alarmEn), 1,
           "Check the alarm thresholds after every capture"),
  ROW_BOOL(SID_ALARM_LED, "al.led", "Alarm LED", kGrpAlarm, kLedP, FS(alarmLed), 1,
           "Show warnings and alarms on the RGB LED"),
  ROW_BOOL(SID_ALARM_LATCH, "al.latch", "Latch", kGrpAlarm, 0, FS(alarmLatch), 0,
           "Keep an alarm active until it is acknowledged"),
  ROW_BOOL(SID_ALARM_BUZZER, "al.buzzer", "Buzzer", kGrpAlarm, 0, FS(alarmBuzzer), 0,
           "Sound the optional buzzer on D5 on alarm"),
  // ---------------------------------------------------------------- Comms
  ROW_BOOL(SID_BLE_EN, "ble.en", "Bluetooth", kGrpComms, kBoot | kBle, FS(bleEn), 1,
           "Bluetooth LE link to the dashboard"),
  ROW_STR(SID_BLE_NAME, "ble.name", "BLE name", kGrpComms, kBoot | kBle, FS(bleName), "",
          "Advertised name (empty = MachineMedic-XXXX from the chip ID)"),
  ROW_INT(ST_U16, SID_BLE_LIVE_MS, "ble.live", "Live rate", kGrpComms, kBle | kAdv, FS(bleLiveMs),
          200, 5000, 100, 1000, "ms", "Interval of live status updates to the dashboard"),
  // ---------------------------------------------------------------- Power
  ROW_INT(ST_U16, SID_PWR_SLEEP, "pwr.sleep", "Auto sleep", kGrpPower, 0, FS(pwrSleepMin),
          0, 240, 1, 10, "min", "Deep sleep after this long without input (0 = never)"),
  ROW_BOOL(SID_PWR_LED, "pwr.led", "Power LED", kGrpPower, kLedP, FS(pwrLed), 1,
           "Green power LED on the Nano (off saves battery)"),
  ROW_FLT(SID_PWR_CUTOFF, "pwr.cutoff", "Cut-off", kGrpPower, kAdv, FS(pwrCutoffV),
          3.0, 3.7, 0.05, 3.40, "V", 2, "Battery voltage at which settings are saved and it sleeps"),
  ROW_BOOL(SID_PWR_CHGDET, "pwr.chgdet", "Charge pins", kGrpPower, kLedP | kAdv, FS(pwrChgDet), 0,
           "TP4056 CHRG/STDBY wired to D6/D7: show the charging state"),
  ROW_BOOL(SID_LED_STATUS, "led.status", "Status LED", kGrpPower, kLedP, FS(ledStatus), 1,
           "RGB LED shows health, alarms and activity"),
  // -------------------------------------------------------------- Machine
  ROW_INT(ST_U8, SID_PROFILE, "profile", "Profile", kGrpMach, SF_APPLY_PROFILE, FS(activeProfile),
          1, MM_MAX_PROFILES, 1, 1, "", "Active machine profile (own settings, baseline, bump test)"),
  ROW_STR(SID_M_NAME, "m.name", "Name", kGrpMach, kProf, FP(name), "",
          "Profile name shown on screen and in logs (empty = Machine N)"),
  ROW_ENUM(SID_M_TYPE, "m.type", "Type", kGrpMach, kProf | kAna, FP(type), kOptMType, MT_MOTOR,
           "Machine type; enables the type-specific fault rules"),
  ROW_ENUM(SID_M_ISO, "m.iso", "ISO class", kGrpMach, kProf | kAna, FP(isoClass), kOptIso, ISO_CLASS_I,
           "ISO 10816 machine class for the severity zones A-D"),
  ROW_ENUM(SID_M_SPEEDMODE, "m.speed", "Speed mode", kGrpMach, kProf | kAna, FP(speedMode),
           kOptSpeedMode, SPEEDMODE_AUTO, "Auto: find 1X near the nominal RPM; Manual: use it exactly"),
  ROW_FLT(SID_M_RPM, "m.rpm", "Shaft speed", kGrpMach, kProf | kAna, FP(rpm), 30, 60000, 5, 1480, "RPM", 0,
          "Nominal shaft speed (search hint in Auto, exact in Manual)"),
  ROW_FLT(SID_M_RPMTOL, "m.rpmtol", "RPM tolerance", kGrpMach, kProf | kAna | kAdv, FP(rpmTolPct),
          1, 50, 1, 20, "%", 0, "Auto speed search window around the nominal RPM"),
  ROW_E16(SID_M_LINE, "m.line", "Line freq", kGrpMach, kProf | kAna, FP(lineHz), kOptLine, kValLine, 50, "Hz",
          "Mains frequency (electrical faults appear at 2x line)"),
  ROW_E16(SID_M_POLES, "m.poles", "Motor poles", kGrpMach, kProf | kAna, FP(motorPoles),
          kOptPoles, kValPoles, 0, "", "Motor pole count, for rotor bar and slip checks"),
  ROW_INT(ST_U16, SID_M_TEETH, "m.teeth", "Gear teeth", kGrpMach, kProf | kAna, FP(gearTeeth),
          0, 500, 1, 0, "", "Teeth of the gear on this shaft, for gear mesh (0 = none)"),
  ROW_INT(ST_U8, SID_M_BLADES, "m.blades", "Blades/vanes", kGrpMach, kProf | kAna, FP(blades),
          0, 64, 1, 0, "", "Fan blades or pump vanes, for blade pass (0 = none)"),
  ROW_ENUM(SID_M_AXIAL, "m.axial", "Axial axis", kGrpMach, kProf | kAna, FP(axialOpt), kOptAxial, 0,
           "Sensor axis along the shaft (X when mounted as marked)"),
  ROW_ENUM(SID_M_POINT, "m.point", "Meas. point", kGrpMach, kProf | kAna, FP(point), kOptPoint, MP_MOTOR_NDE,
           "Where the sensor is mounted (stored with each trend record)"),
  // ---------------------------------------------------- Machine / Bearing
  ROW_ENUM(SID_M_BEARING, "m.brg", "Bearing", kGrpBrg, kProf | kAna, FP(bearing.libIndex), kOptBearing, 0,
           "Bearing model from the library, Custom geometry, or None"),
  ROW_INT(ST_U8, SID_M_BRG_N, "m.brg.n", "Balls", kGrpBrg, kProf | kAna, FP(bearing.balls),
          3, 40, 1, 9, "", "Custom bearing: number of rolling elements"),
  ROW_FLT(SID_M_BRG_D, "m.brg.d", "Ball dia.", kGrpBrg, kProf | kAna, FP(bearing.ballDiaMm),
          0.5, 100, 0.01, 7.94, "mm", 2, "Custom bearing: rolling element diameter"),
  ROW_FLT(SID_M_BRG_PD, "m.brg.pd", "Pitch dia.", kGrpBrg, kProf | kAna, FP(bearing.pitchDiaMm),
          5, 500, 0.1, 39.04, "mm", 2, "Custom bearing: pitch diameter (about (bore + OD) / 2)"),
  ROW_FLT(SID_M_BRG_ANG, "m.brg.ang", "Contact angle", kGrpBrg, kProf | kAna, FP(bearing.contactDeg),
          0, 45, 0.5, 0, "deg", 1, "Custom bearing: contact angle (0 for deep groove ball)"),
  // ------------------------------------------------- Machine / Thresholds
  ROW_ENUM(SID_M_ALARMMODE, "m.alarm", "Alarm mode", kGrpThr, kProf, FP(alarmMode), kOptAlarmMode,
           ALARMMODE_ISO, "Velocity alarm from the ISO zones (C/D) or the custom levels"),
  ROW_FLT(SID_M_VEL_WARN, "m.velw", "Vel warning", kGrpThr, kProf, FP(velWarn),
          0.1, 50, 0.1, 2.8, "mm/s", 2, "Custom mode: velocity RMS warning level"),
  ROW_FLT(SID_M_VEL_ALARM, "m.vela", "Vel alarm", kGrpThr, kProf, FP(velAlarm),
          0.1, 100, 0.1, 7.1, "mm/s", 2, "Custom mode: velocity RMS alarm level"),
  ROW_FLT(SID_M_ACC_WARN, "m.accw", "Acc warning", kGrpThr, kProf, FP(accWarn),
          0.05, 16, 0.05, 1.0, "g", 2, "Acceleration RMS warning level"),
  ROW_FLT(SID_M_ACC_ALARM, "m.acca", "Acc alarm", kGrpThr, kProf, FP(accAlarm),
          0.05, 16, 0.05, 3.0, "g", 2, "Acceleration RMS alarm level"),
  ROW_FLT(SID_M_KURT_WARN, "m.kurtw", "Kurtosis warn", kGrpThr, kProf | kAdv, FP(kurtWarn),
          3, 20, 0.5, 4.0, "", 1, "Kurtosis warning (3 = random vibration, more = impacts)"),
  ROW_FLT(SID_M_CREST_WARN, "m.crestw", "Crest warn", kGrpThr, kProf | kAdv, FP(crestWarn),
          2, 20, 0.5, 6.0, "", 1, "Crest factor (peak / RMS) warning level"),
  ROW_FLT(SID_M_DB_WARN, "m.dbw", "Sound warn", kGrpThr, kProf, FP(dbWarn),
          40, 130, 1, 85, "dB(A)", 0, "A-weighted sound level warning"),
  ROW_FLT(SID_M_TEMP_WARN, "m.tempw", "Temp warn", kGrpThr, kProf, FP(tempWarn),
          0, 125, 1, 55, "C", 0, "Temperature warning (onboard sensor)"),
  ROW_FLT(SID_M_ANOM_WARN, "m.anomw", "Anomaly warn", kGrpThr, kProf | kAdv, FP(anomalyWarn),
          1, 20, 0.5, 3.0, "", 1, "Anomaly score warning (RMS z-score vs the learned baseline)"),
  // ---------------------------------------------------------- Calibration
  ROW_FLT(SID_CAL_AX_OX, "cal.ax.ox", "ADXL offs X", kGrpCal, kCal | kSens, FS(cal.adxlOffset[0]),
          -2, 2, 0.001, 0, "g", 4, "ADXL345 X offset, subtracted from the readings"),
  ROW_FLT(SID_CAL_AX_OY, "cal.ax.oy", "ADXL offs Y", kGrpCal, kCal | kSens, FS(cal.adxlOffset[1]),
          -2, 2, 0.001, 0, "g", 4, "ADXL345 Y offset, subtracted from the readings"),
  ROW_FLT(SID_CAL_AX_OZ, "cal.ax.oz", "ADXL offs Z", kGrpCal, kCal | kSens, FS(cal.adxlOffset[2]),
          -2, 2, 0.001, 0, "g", 4, "ADXL345 Z offset, subtracted from the readings"),
  ROW_FLT(SID_CAL_AX_GX, "cal.ax.gx", "ADXL gain X", kGrpCal, kCal | kSens, FS(cal.adxlGain[0]),
          0.5, 2, 0.001, 1, "", 4, "ADXL345 X gain, applied after the offset"),
  ROW_FLT(SID_CAL_AX_GY, "cal.ax.gy", "ADXL gain Y", kGrpCal, kCal | kSens, FS(cal.adxlGain[1]),
          0.5, 2, 0.001, 1, "", 4, "ADXL345 Y gain, applied after the offset"),
  ROW_FLT(SID_CAL_AX_GZ, "cal.ax.gz", "ADXL gain Z", kGrpCal, kCal | kSens, FS(cal.adxlGain[2]),
          0.5, 2, 0.001, 1, "", 4, "ADXL345 Z gain, applied after the offset"),
  ROW_FLT(SID_CAL_IMU_OX, "cal.imu.ox", "IMU offs X", kGrpCal, kCal | kSens, FS(cal.imuOffset[0]),
          -2, 2, 0.001, 0, "g", 4, "Onboard IMU X offset, subtracted from the readings"),
  ROW_FLT(SID_CAL_IMU_OY, "cal.imu.oy", "IMU offs Y", kGrpCal, kCal | kSens, FS(cal.imuOffset[1]),
          -2, 2, 0.001, 0, "g", 4, "Onboard IMU Y offset, subtracted from the readings"),
  ROW_FLT(SID_CAL_IMU_OZ, "cal.imu.oz", "IMU offs Z", kGrpCal, kCal | kSens, FS(cal.imuOffset[2]),
          -2, 2, 0.001, 0, "g", 4, "Onboard IMU Z offset, subtracted from the readings"),
  // xmicDb: -44 dBV/Pa electret, gain x4 -> full-scale sine = 0.15 V/sqrt(2)
  // = -19.5 dBV, so 94 dB SPL reads -24.5 dBFS: dB SPL = dBFS + 118.5.
  ROW_FLT(SID_CAL_XMIC_DB, "cal.xmic.db", "Ext mic cal", kGrpCal, kCal | kAna, FS(cal.xmicDb),
          60, 160, 0.1, 118.5, "dB", 1, "dB SPL = dBFS + this at gain x4 (set by the SPL wizard)"),
  // pdmDb: MP34DT05 reads -26 dBFS at 94 dB SPL with 0 dB PDM gain; the
  // default gain 20 is -10 dB -> -36 dBFS at 94 dB SPL: dB SPL = dBFS + 130.
  ROW_FLT(SID_CAL_PDM_DB, "cal.pdm.db", "PDM mic cal", kGrpCal, kCal | kAna, FS(cal.pdmDb),
          60, 180, 0.1, 130.0, "dB", 1, "dB SPL = dBFS + this at the calibration gain"),
  ROW_FLT(SID_CAL_BATT, "cal.batt", "Batt divider", kGrpCal, kCal, FS(cal.battScale),
          1.5, 3.0, 0.001, MM_BATT_DIVIDER, "", 3, "Battery divider ratio; trim to match a voltmeter"),
};

#undef ROW_VIEW
#undef ROW_STR
#undef ROW_E16
#undef ROW_ENUM
#undef ROW_FLT
#undef ROW_INT
#undef ROW_BOOL
#undef FP
#undef FS

// ------------------------------------------------- compile-time table checks
constexpr size_t kRowCount = sizeof(kDefs) / sizeof(kDefs[0]);
static_assert(kRowCount == SID_COUNT, "Settings.cpp: exactly one kDefs row per SettingId");

constexpr bool rowsInIdOrder() {
  for (size_t i = 0; i < kRowCount; ++i) {
    if (kDefs[i].id != i) return false;
  }
  return true;
}
static_assert(rowsInIdOrder(), "Settings.cpp: kDefs[i] must describe SettingId i (keep enum order)");

constexpr size_t cLen(const char* s) {
  size_t n = 0;
  while (s[n] != '\0') ++n;
  return n;
}
constexpr bool labelsFitOled() {
  for (size_t i = 0; i < kRowCount; ++i) {
    if (cLen(kDefs[i].label) > 13) return false;
  }
  return true;
}
static_assert(labelsFitOled(), "Settings.cpp: OLED labels are limited to 13 characters");

// Returned for ids >= SID_COUNT so callers never dereference garbage.
const SettingDef kInvalidDef = {
  0xFFFF, "", "", "", ST_U8, SF_READONLY, 0, 0, 0.0f, 0.0f, 0.0f, 0.0f,
  nullptr, 0, nullptr, nullptr, "", 0, ""
};

// ----------------------------------------------------- run-time "m.brg" row
constexpr uint8_t kMaxBearingOptions = 64;     // optionCount is a uint8_t anyway
const char* s_brgLabels[kMaxBearingOptions];
SettingDef s_brgDef;
bool s_brgReady = false;

// Built on first use (not at static-init time: Bearings.cpp is another
// translation unit and its tables must not be touched before main()).
const SettingDef& bearingRow() {
  if (!s_brgReady) {
    s_brgDef = kDefs[SID_M_BEARING];
    uint8_t n = bearingOptionCount();
    if (n < 2) n = 2;
    if (n > kMaxBearingOptions) n = kMaxBearingOptions;
    s_brgLabels[0] = "None";
    s_brgLabels[1] = "Custom";
    for (uint8_t i = 2; i < n; ++i) {
      const char* l = bearingOptionLabel(i);
      s_brgLabels[i] = (l && l[0]) ? l : "?";
    }
    s_brgDef.optionCount = n;
    s_brgDef.options = s_brgLabels;
    s_brgDef.maxV = static_cast<float>(n - 1);
    s_brgReady = true;
  }
  return s_brgDef;
}

// ---------------------------------------------------------- change tracking
bool s_dirty = false;
uint32_t s_dirtyMs = 0;
uint16_t s_applyFlags = 0;

// ------------------------------------------------------------ field access --
uint8_t activeIndex() {
  return g_settings.activeProfile < MM_MAX_PROFILES ? g_settings.activeProfile : 0;
}

// Address of the field described by d (profile rows: in profiles[profile]).
uint8_t* fieldPtr(const SettingDef& d, uint8_t profile) {
  uint8_t* base = (d.flags & SF_PROFILE)
                      ? reinterpret_cast<uint8_t*>(&g_settings.profiles[profile])
                      : reinterpret_cast<uint8_t*>(&g_settings);
  return base + d.offset;
}

float readNum(const SettingDef& d, const void* field) {
  const uint8_t* p = static_cast<const uint8_t*>(field);
  switch (d.type) {
    case ST_BOOL: case ST_U8: case ST_ENUM:
      return static_cast<float>(*p);
    case ST_U16: case ST_ENUM16: {
      uint16_t v;
      memcpy(&v, p, sizeof v);
      return static_cast<float>(v);
    }
    case ST_FLOAT: {
      float v;
      memcpy(&v, p, sizeof v);
      return v;
    }
    default:
      return NAN;
  }
}

void writeNum(const SettingDef& d, void* field, float v) {
  uint8_t* p = static_cast<uint8_t*>(field);
  switch (d.type) {
    case ST_BOOL: case ST_U8: case ST_ENUM:
      *p = static_cast<uint8_t>(v);
      break;
    case ST_U16: case ST_ENUM16: {
      const uint16_t x = static_cast<uint16_t>(v);
      memcpy(p, &x, sizeof x);
      break;
    }
    case ST_FLOAT:
      memcpy(p, &v, sizeof v);
      break;
    default:
      break;
  }
}

float pow10i(uint8_t decimals) {
  static const float kPow[] = {1.0f, 10.0f, 100.0f, 1000.0f, 10000.0f, 100000.0f, 1000000.0f};
  return kPow[decimals < 6 ? decimals : 6];
}

// Round to the display precision so that "get" text and the stored value
// agree exactly (set(getRaw()) is then a perfect round trip).
float quantize(float v, uint8_t decimals) {
  const float s = pow10i(decimals);
  const float q = roundf(v * s) / s;
  return q == 0.0f ? 0.0f : q;          // no "-0.00"
}

bool isEnum16Value(const SettingDef& d, float v) {
  for (uint8_t i = 0; i < d.optionCount; ++i) {
    if (static_cast<float>(d.values[i]) == v) return true;
  }
  return false;
}

// Validates v for row d and produces the value to store: integers rounded,
// floats accepted up to half a display step outside the range (so a value
// that DISPLAYS as in range is accepted), then clamped and quantised.
bool normalize(const SettingDef& d, float v, float& out) {
  if (!isfinite(v)) return false;
  switch (d.type) {
    case ST_BOOL: {
      const float r = roundf(v);
      if (r != 0.0f && r != 1.0f) return false;
      out = r;
      return true;
    }
    case ST_U8: case ST_U16: {
      const float r = roundf(v);
      if (r < d.minV || r > d.maxV) return false;
      out = r;
      return true;
    }
    case ST_ENUM: {
      const float r = roundf(v);
      if (r < 0.0f || r >= static_cast<float>(d.optionCount)) return false;
      out = r;
      return true;
    }
    case ST_ENUM16: {
      const float r = roundf(v);
      if (!isEnum16Value(d, r)) return false;
      out = r;
      return true;
    }
    case ST_FLOAT: {
      const float tol = 0.5f / pow10i(d.decimals);
      if (v < d.minV - tol || v > d.maxV + tol) return false;
      float q = quantize(v, d.decimals);
      if (q < d.minV) q = d.minV;
      if (q > d.maxV) q = d.maxV;
      out = q;
      return true;
    }
    default:
      return false;
  }
}

// Clamp one stored field into its legal range (flash / RAM corruption guard).
void validateField(const SettingDef& d, uint8_t* p, uint8_t profile) {
  switch (d.type) {
    case ST_STRING: {
      char* s = reinterpret_cast<char*>(p);
      s[d.size - 1] = '\0';
      for (char* c = s; *c; ++c) {
        if (*c < 0x20 || *c > 0x7E) *c = '?';
      }
      if (d.id == SID_M_NAME && s[0] == '\0') {
        snprintf(s, d.size, "Machine %u", static_cast<unsigned>(profile + 1));
      }
      break;
    }
    case ST_BOOL:
      if (*p > 1) *p = 1;
      break;
    case ST_ENUM:
      if (*p >= d.optionCount) *p = static_cast<uint8_t>(d.defV);
      break;
    case ST_ENUM16:
      if (!isEnum16Value(d, readNum(d, p))) writeNum(d, p, d.defV);
      break;
    case ST_U8: case ST_U16: case ST_FLOAT: {
      float v = readNum(d, p);
      if (!isfinite(v)) v = d.defV;
      if (v < d.minV) v = d.minV;
      if (v > d.maxV) v = d.maxV;
      writeNum(d, p, v);
      break;
    }
    default:
      break;
  }
}

void writeDefault(const SettingDef& d, uint8_t* base) {
  uint8_t* p = base + d.offset;
  if (d.type == ST_STRING) {
    memset(p, 0, d.size);
    if (d.defS) {
      const size_t n = strlen(d.defS);
      memcpy(p, d.defS, n < d.size ? n : d.size - 1u);
    }
  } else {
    writeNum(d, p, d.defV);
  }
}

void loadCalibrationDefaults() {
  Calibration& c = g_settings.cal;
  memset(&c, 0, sizeof c);
  for (size_t i = 0; i < kRowCount; ++i) {
    if (kDefs[i].flags & SF_CAL) writeDefault(kDefs[i], reinterpret_cast<uint8_t*>(&g_settings));
  }
  // fields without a registry row (written by the calibration wizards only)
  for (uint8_t a = 0; a < 3; ++a) c.imuGain[a] = 1.0f;
  c.pdmCalGain = PDM_DEFAULT_GAIN;   // pdmDb above is the datasheet value at this gain
  c.adxlCalType = 0;
  c.adxlCalUnix = 0;
  c.micCalUnix = 0;
}

// ---------------------------------------------------------- text helpers --
#if defined(__GNUC__)
__attribute__((format(printf, 3, 4)))
#endif
bool fmt(char* out, size_t n, const char* f, ...) {
  va_list ap;
  va_start(ap, f);
  const int r = vsnprintf(out, n, f, ap);
  va_end(ap);
  return r >= 0 && static_cast<size_t>(r) < n;
}

// Appends " unit" ("%" without the space).  Fails if the buffer is too small.
bool appendUnit(char* out, size_t n, const char* unit) {
  if (!unit || !unit[0]) return true;
  const size_t len = strlen(out);
  if (len >= n) return false;
  if (strcmp(unit, "%") == 0) return fmt(out + len, n - len, "%%");
  return fmt(out + len, n - len, " %s", unit);
}

bool fmtFloat(char* out, size_t n, float v, uint8_t decimals) {
  if (!isfinite(v)) return fmt(out, n, "nan");
  return fmt(out, n, "%.*f", static_cast<int>(decimals), static_cast<double>(quantize(v, decimals)));
}

bool fail(char* err, size_t errLen, const char* msg) {
  if (err && errLen) snprintf(err, errLen, "%s", msg);
  return false;
}

// Integer settings where 0 has a special meaning; shown as a word and
// accepted back as such ("set disp.off never").
const char* zeroAlias(uint16_t id) {
  switch (id) {
    case SID_DISP_DIM: case SID_DISP_OFF: case SID_PWR_SLEEP: return "Never";
    case SID_M_TEETH: case SID_M_BLADES: return "None";
    default: return nullptr;
  }
}

bool ieq(const char* a, const char* b) {
  for (;; ++a, ++b) {
    const int ca = tolower(static_cast<unsigned char>(*a));
    const int cb = tolower(static_cast<unsigned char>(*b));
    if (ca != cb) return false;
    if (ca == 0) return true;
  }
}

// Label comparison that ignores case and everything but letters and digits,
// so "flattop" matches "Flat-top", "x4" prefixes "x4 150mV", "100hz" "~100 Hz".
const char* nextAlnum(const char* s) {
  while (*s && !isalnum(static_cast<unsigned char>(*s))) ++s;
  return s;
}
bool labelMatches(const char* label, const char* input, bool prefixOnly) {
  const char* a = nextAlnum(label);
  const char* b = nextAlnum(input);
  if (!*b) return false;                       // input had no letters/digits
  while (*b) {
    if (!*a) return false;
    if (tolower(static_cast<unsigned char>(*a)) != tolower(static_cast<unsigned char>(*b))) return false;
    a = nextAlnum(a + 1);
    b = nextAlnum(b + 1);
  }
  return prefixOnly || !*a;
}

// Exact label match, or (prefix = true) a unique prefix.  -1 if none/ambiguous.
int findOption(const SettingDef& d, const char* s, bool prefix) {
  if (!d.options) return -1;
  int found = -1;
  for (uint8_t i = 0; i < d.optionCount; ++i) {
    if (!d.options[i] || !labelMatches(d.options[i], s, prefix)) continue;
    if (!prefix) return i;
    if (found >= 0) return -1;                 // ambiguous prefix
    found = i;
  }
  return found;
}

// Number, optionally followed by the row's unit ("800 Hz", "3.4V", "40%").
bool parseNumber(const char* s, const char* unit, float& out) {
  if (!s || !*s) return false;
  char* end = nullptr;
  const float v = strtof(s, &end);
  if (end == s || !isfinite(v)) return false;
  while (*end == ' ' || *end == '\t') ++end;
  if (*end && !(unit && unit[0] && ieq(end, unit))) return false;
  out = v;
  return true;
}

bool parseBoolWord(const char* s, float& out) {
  static const char* const kTrue[]  = {"on", "true", "yes", "1"};
  static const char* const kFalse[] = {"off", "false", "no", "0"};
  for (const char* w : kTrue)  { if (ieq(s, w)) { out = 1.0f; return true; } }
  for (const char* w : kFalse) { if (ieq(s, w)) { out = 0.0f; return true; } }
  return false;
}

void trimCopy(const char* in, char* buf, size_t n) {
  while (*in == ' ' || *in == '\t' || *in == '\r' || *in == '\n') ++in;
  size_t len = strlen(in);
  while (len && (in[len - 1] == ' ' || in[len - 1] == '\t' || in[len - 1] == '\r' || in[len - 1] == '\n')) --len;
  if (len >= n) len = n - 1;
  memcpy(buf, in, len);
  buf[len] = '\0';
}

bool rangeError(const SettingDef& d, char* err, size_t errLen) {
  if (!err || !errLen) return false;
  if (d.type == ST_FLOAT) {
    snprintf(err, errLen, "out of range (%.*f..%.*f)", d.decimals, static_cast<double>(d.minV),
             d.decimals, static_cast<double>(d.maxV));
  } else {
    snprintf(err, errLen, "out of range (%u..%u)", static_cast<unsigned>(d.minV), static_cast<unsigned>(d.maxV));
  }
  return false;
}

bool setString(const SettingDef& d, const char* in, char* err, size_t errLen) {
  char clean[64];
  size_t len = strlen(in);
  if (len >= 2 && in[0] == '"' && in[len - 1] == '"') {   // `set m.name "Pump 1"`
    ++in;
    len -= 2;
  }
  size_t k = 0;
  const size_t cap = (d.size < sizeof clean ? d.size : sizeof clean) - 1u;
  for (size_t i = 0; i < len && k < cap; ++i) {
    const char c = in[i];
    if (c >= 0x20 && c <= 0x7E) clean[k++] = c;           // OLED fonts are ASCII only
  }
  clean[k] = '\0';
  char trimmed[64];
  trimCopy(clean, trimmed, sizeof trimmed);
  if (d.id == SID_M_NAME && trimmed[0] == '\0') {
    snprintf(trimmed, sizeof trimmed, "Machine %u", static_cast<unsigned>(activeIndex() + 1));
  }
  char* p = static_cast<char*>(settingPtr(d));
  if (!p) return fail(err, errLen, "unknown setting");
  if (strncmp(p, trimmed, d.size) == 0) return true;       // unchanged
  memset(p, 0, d.size);
  memcpy(p, trimmed, strlen(trimmed));
  settingsNotifyChanged(d.id);
  return true;
}

} // namespace

// ================================================================ registry ==
uint16_t settingsCount() { return SID_COUNT; }

const SettingDef& settingDef(uint16_t id) {
  if (id >= SID_COUNT) return kInvalidDef;
  if (id == SID_M_BEARING) return bearingRow();
  return kDefs[id];
}

const SettingDef* settingFind(const char* key) {
  if (!key || !*key) return nullptr;
  for (uint16_t i = 0; i < SID_COUNT; ++i) {
    if (ieq(kDefs[i].key, key)) return &settingDef(i);
  }
  return nullptr;
}

// NOTE: for "profile" this is &activeProfile (0-based); use settingGet/Set
// for the 1-based protocol value.
void* settingPtr(const SettingDef& d) {
  if (d.id >= SID_COUNT) return nullptr;
  return fieldPtr(d, activeIndex());
}

// =========================================================== typed access ==
float settingGet(uint16_t id) {
  if (id >= SID_COUNT) return NAN;
  if (id == SID_PROFILE) return static_cast<float>(activeIndex() + 1);
  const SettingDef& d = settingDef(id);
  if (d.type == ST_STRING) return NAN;
  return readNum(d, settingPtr(d));
}

bool settingSet(uint16_t id, float value) {
  if (id >= SID_COUNT) return false;
  const SettingDef& d = settingDef(id);
  if (d.flags & SF_READONLY) return false;
  float v;
  if (!normalize(d, value, v)) return false;
  if (id == SID_PROFILE) {
    const uint8_t idx = static_cast<uint8_t>(v - 1.0f);
    if (g_settings.activeProfile != idx) {
      g_settings.activeProfile = idx;
      settingsNotifyChanged(id);
    }
    return true;
  }
  void* p = settingPtr(d);
  if (readNum(d, p) == v) return true;        // unchanged: no save, no re-apply
  writeNum(d, p, v);
  settingsNotifyChanged(id);
  return true;
}

int settingOptionIndex(uint16_t id) {
  if (id >= SID_COUNT) return -1;
  const SettingDef& d = settingDef(id);
  if (d.type != ST_ENUM && d.type != ST_ENUM16) return -1;
  const float v = readNum(d, settingPtr(d));
  if (d.type == ST_ENUM) {
    return v < static_cast<float>(d.optionCount) ? static_cast<int>(v) : -1;
  }
  for (uint8_t i = 0; i < d.optionCount; ++i) {
    if (static_cast<float>(d.values[i]) == v) return i;
  }
  return -1;
}

bool settingSetOptionIndex(uint16_t id, int index) {
  if (id >= SID_COUNT) return false;
  const SettingDef& d = settingDef(id);
  if (index < 0 || index >= d.optionCount) return false;
  if (d.type == ST_ENUM) return settingSet(id, static_cast<float>(index));
  if (d.type == ST_ENUM16) return settingSet(id, static_cast<float>(d.values[index]));
  return false;
}

const char* settingOptionLabel(uint16_t id, int index) {
  if (id >= SID_COUNT) return "";
  const SettingDef& d = settingDef(id);
  if ((d.type != ST_ENUM && d.type != ST_ENUM16) || !d.options || index < 0 || index >= d.optionCount) {
    return "";
  }
  return d.options[index] ? d.options[index] : "";
}

// ============================================================ text access ==
bool settingGetText(uint16_t id, char* out, size_t n) {
  if (!out || n == 0) return false;
  out[0] = '\0';
  if (id >= SID_COUNT) return false;
  const SettingDef& d = settingDef(id);
  if (id == SID_PROFILE) return fmt(out, n, "%u", static_cast<unsigned>(activeIndex() + 1));
  if (id == SID_PDM_GAIN) {   // the register in dB: (gain - 40) / 2
    return fmt(out, n, "%+.1f dB", static_cast<double>((static_cast<float>(g_settings.pdmGain) - 40.0f) * 0.5f));
  }
  const void* p = settingPtr(d);
  switch (d.type) {
    case ST_BOOL:
      return fmt(out, n, "%s", readNum(d, p) != 0.0f ? "On" : "Off");
    case ST_ENUM: case ST_ENUM16: {
      const int i = settingOptionIndex(id);
      const bool ok = i >= 0 ? fmt(out, n, "%s", d.options[i])
                             : fmt(out, n, "%u", static_cast<unsigned>(readNum(d, p)));
      return ok && appendUnit(out, n, d.unit);
    }
    case ST_U8: case ST_U16: {
      const unsigned v = static_cast<unsigned>(readNum(d, p));
      const char* alias = zeroAlias(id);
      if (v == 0 && alias) return fmt(out, n, "%s", alias);
      return fmt(out, n, "%u", v) && appendUnit(out, n, d.unit);
    }
    case ST_FLOAT:
      return fmtFloat(out, n, readNum(d, p), d.decimals) && appendUnit(out, n, d.unit);
    case ST_STRING: {
      const char* s = static_cast<const char*>(p);
      if (id == SID_BLE_NAME && s[0] == '\0') return fmt(out, n, "Auto");
      return fmt(out, n, "%.*s", static_cast<int>(d.size - 1), s);
    }
    default:
      return false;
  }
}

bool settingGetRaw(uint16_t id, char* out, size_t n) {
  if (!out || n == 0) return false;
  out[0] = '\0';
  if (id >= SID_COUNT) return false;
  if (id == SID_PROFILE) return fmt(out, n, "%u", static_cast<unsigned>(activeIndex() + 1));
  const SettingDef& d = settingDef(id);
  const void* p = settingPtr(d);
  switch (d.type) {
    case ST_FLOAT:
      return fmtFloat(out, n, readNum(d, p), d.decimals);
    case ST_STRING:
      return fmt(out, n, "%.*s", static_cast<int>(d.size - 1), static_cast<const char*>(p));
    default:   // BOOL 0/1, ENUM index, ENUM16 value, integers
      return fmt(out, n, "%u", static_cast<unsigned>(readNum(d, p)));
  }
}

bool settingSetText(uint16_t id, const char* text, char* err, size_t errLen) {
  if (err && errLen) err[0] = '\0';
  if (id >= SID_COUNT) return fail(err, errLen, "unknown setting");
  const SettingDef& d = settingDef(id);
  if (d.flags & SF_READONLY) return fail(err, errLen, "read-only");
  char buf[64];
  trimCopy(text ? text : "", buf, sizeof buf);

  switch (d.type) {
    case ST_STRING:
      return setString(d, buf, err, errLen);

    case ST_BOOL: {
      float v = 0.0f;
      if (!parseBoolWord(buf, v) && !parseNumber(buf, "", v)) return fail(err, errLen, "expected on/off");
      return settingSet(id, v) || fail(err, errLen, "expected on/off");
    }

    case ST_ENUM: {
      int idx = findOption(d, buf, false);
      float k = -1.0f;
      if (idx < 0 && parseNumber(buf, "", k) && k >= 0.0f && k < static_cast<float>(d.optionCount) &&
          k == roundf(k)) {
        idx = static_cast<int>(k);                       // protocol form: option index
      }
      // Unique label prefix ("6205" -> "6205-2RS (SKF)", "16" -> "16g").  Only
      // reached when the text is not a valid index, so raw values keep their
      // meaning.
      if (idx < 0) idx = findOption(d, buf, true);
      if (idx < 0) {
        if (err && errLen) {
          snprintf(err, errLen, "unknown option (index 0..%u or a label)", static_cast<unsigned>(d.optionCount - 1));
        }
        return false;
      }
      return settingSetOptionIndex(id, idx) || fail(err, errLen, "invalid option");
    }

    case ST_ENUM16: {
      int idx = findOption(d, buf, false);               // "Unknown", "800"
      float v = 0.0f;
      if (idx < 0 && parseNumber(buf, d.unit, v)) {      // "800 Hz"
        for (uint8_t i = 0; i < d.optionCount; ++i) {
          if (static_cast<float>(d.values[i]) == v) idx = i;
        }
      }
      // Prefix only for words ("unk" -> "Unknown"): "16" must never mean 1600.
      if (idx < 0 && isalpha(static_cast<unsigned char>(buf[0]))) idx = findOption(d, buf, true);
      if (idx < 0) {
        if (err && errLen) {
          size_t len = static_cast<size_t>(snprintf(err, errLen, "expected one of"));
          for (uint8_t i = 0; i < d.optionCount && len < errLen; ++i) {
            len += static_cast<size_t>(snprintf(err + len, errLen - len, "%s%u", i ? "," : " ",
                                                static_cast<unsigned>(d.values[i])));
          }
        }
        return false;
      }
      return settingSetOptionIndex(id, idx) || fail(err, errLen, "invalid option");
    }

    case ST_U8: case ST_U16: case ST_FLOAT: {
      float v = 0.0f;
      bool parsed = parseNumber(buf, d.unit, v);
      if (!parsed && id == SID_PROFILE) {                // also by name: "set profile Pump 1"
        for (uint8_t p = 0; p < MM_MAX_PROFILES && !parsed; ++p) {
          if (g_settings.profiles[p].name[0] && ieq(g_settings.profiles[p].name, buf)) {
            v = static_cast<float>(p + 1);
            parsed = true;
          }
        }
      }
      if (!parsed && zeroAlias(id)) {
        float b;
        if (ieq(buf, zeroAlias(id)) || (parseBoolWord(buf, b) && b == 0.0f)) {   // "never", "off"
          v = 0.0f;
          parsed = true;
        }
      }
      if (!parsed && id == SID_PDM_GAIN && parseNumber(buf, "dB", v)) {
        v = 40.0f + 2.0f * v;                            // "-10 dB" -> register 20
        parsed = true;
      }
      if (!parsed) return fail(err, errLen, "not a number");
      return settingSet(id, v) || rangeError(d, err, errLen);
    }

    default:
      return fail(err, errLen, "unsupported type");
  }
}

// =============================================================== lifecycle ==
void profileLoadDefaults(MachineProfile& p, uint8_t index) {
  memset(&p, 0, sizeof p);
  for (size_t i = 0; i < kRowCount; ++i) {
    if (kDefs[i].flags & SF_PROFILE) writeDefault(kDefs[i], reinterpret_cast<uint8_t*>(&p));
  }
  snprintf(p.name, sizeof p.name, "Machine %u", static_cast<unsigned>(index + 1));
}

// Marks everything dirty and requests every SF_APPLY_* action, so that the
// normal machinery re-applies the defaults and saves them 3 s later.
void settingsLoadDefaults(bool keepCalibration) {
  // "Keep calibration" only makes sense if the current struct is real (it is
  // all zeros before the first load - zero gains would break every reading).
  const bool keepCal = keepCalibration && g_settings.magic == core::SETTINGS_MAGIC;
  Calibration cal;
  if (keepCal) cal = g_settings.cal;
  const uint32_t seq = g_settings.seq;

  memset(&g_settings, 0, sizeof g_settings);
  g_settings.magic = core::SETTINGS_MAGIC;
  g_settings.version = MM_SETTINGS_VERSION;
  g_settings.size = static_cast<uint16_t>(sizeof(Settings));
  g_settings.seq = seq;
  for (size_t i = 0; i < kRowCount; ++i) {
    const SettingDef& d = kDefs[i];
    if ((d.flags & (SF_PROFILE | SF_CAL)) || d.id == SID_PROFILE) continue;
    writeDefault(d, reinterpret_cast<uint8_t*>(&g_settings));
  }
  g_settings.activeProfile = 0;
  for (uint8_t p = 0; p < MM_MAX_PROFILES; ++p) profileLoadDefaults(g_settings.profiles[p], p);
  if (keepCal) {
    g_settings.cal = cal;
  } else {
    loadCalibrationDefaults();
  }
  settingsValidateAll();
  g_settings.crc = settingsCrc(g_settings);

  s_dirty = true;
  s_dirtyMs = millis();
  s_applyFlags |= kApplyAll;
}

void settingsValidateAll() {
  g_settings.magic = core::SETTINGS_MAGIC;
  g_settings.version = MM_SETTINGS_VERSION;
  g_settings.size = static_cast<uint16_t>(sizeof(Settings));
  if (g_settings.activeProfile >= MM_MAX_PROFILES) g_settings.activeProfile = 0;

  for (uint16_t id = 0; id < SID_COUNT; ++id) {
    if (id == SID_PROFILE) continue;                    // stored 0-based, checked above
    const SettingDef& d = settingDef(id);               // run-time "m.brg" row: real library size
    if (d.flags & SF_PROFILE) {
      for (uint8_t p = 0; p < MM_MAX_PROFILES; ++p) validateField(d, fieldPtr(d, p), p);
    } else {
      validateField(d, fieldPtr(d, 0), 0);
    }
  }

  Calibration& c = g_settings.cal;                      // fields without a registry row
  for (uint8_t a = 0; a < 3; ++a) {
    if (!isfinite(c.imuGain[a])) c.imuGain[a] = 1.0f;
    if (c.imuGain[a] < 0.5f) c.imuGain[a] = 0.5f;
    if (c.imuGain[a] > 2.0f) c.imuGain[a] = 2.0f;
  }
  if (c.pdmCalGain > 80) c.pdmCalGain = PDM_DEFAULT_GAIN;
  if (c.adxlCalType > 2) c.adxlCalType = 0;
}

// settingsRecordAdopt() and settingsMigrate() (older records) live in
// SettingsRecord.cpp, which the host unit tests compile.

uint32_t settingsCrc(const Settings& s) {
  return core::crc32(&s, offsetof(Settings, crc));
}

MachineProfile& activeProfile() { return g_settings.profiles[activeIndex()]; }

// ========================================================= change tracking ==
bool settingsDirty() { return s_dirty; }

// millis() of the MOST RECENT change: saving when (now - this) >= 3 s gives
// the "3 s after the last edit" debounce.
uint32_t settingsDirtySinceMs() { return s_dirtyMs; }

void settingsClearDirty() { s_dirty = false; }

uint16_t settingsTakeApplyFlags() {
  const uint16_t f = s_applyFlags;
  s_applyFlags = 0;
  return f;
}

void settingsNotifyChanged(uint16_t id) {
  s_dirty = true;
  s_dirtyMs = millis();
  if (id < SID_COUNT) s_applyFlags |= static_cast<uint16_t>(settingDef(id).flags & kApplyAll);
}

// ==================================================================== misc ==
uint8_t settingAxialAxis() {
  const uint8_t o = activeProfile().axialOpt;          // 0=X 1=Y 2=Z 3=Unknown
  return o <= AXIS_Z ? o : static_cast<uint8_t>(AXIS_NONE);
}

float adxlRangeG(uint8_t rangeCode) {
  static const float kG[4] = {2.0f, 4.0f, 8.0f, 16.0f};
  return rangeCode < 4 ? kG[rangeCode] : 16.0f;
}

const char* settingsGroupOf(uint16_t id) {
  return id < SID_COUNT ? settingDef(id).group : "";
}

} // namespace mm
