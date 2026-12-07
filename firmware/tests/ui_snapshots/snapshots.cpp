// =============================================================================
//  MachineMedic - ui_snapshots/snapshots.cpp
//  Renders every OLED screen, menu, editor, wizard and overlay of the real UI
//  code (src/ui + drivers/Display.cpp + U8g2) into the U8g2 frame buffer on a
//  PC and writes one 128x64 PBM per scene.  make_png.py turns them into the
//  PNGs in docs/images/oled/.  Navigation uses scripted encoder events, so
//  the menu engine, editors and wizards run exactly as on the device.
//
//  Also checks the render rule: while an ADXL capture runs, no Ui::loop()
//  call may put more than one tile row on the I2C bus.
//
//  Usage: ui_snapshots <output dir>          OLED frames (PBM) + checks
//         ui_snapshots <output dir> --tft    1.44" TFT frames (PPM) + checks
//  Exit code 0 = all checks passed.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "host_fakes.h"
#include "../../MachineMedic/src/ui/Ui.h"
#include "../../MachineMedic/src/ui/UiInternal.h"
#include "../../MachineMedic/src/ui/ScreensInternal.h"
#include "../../MachineMedic/src/analysis/SpectrumStore.h"
#include "../../MachineMedic/src/analysis/Bearings.h"
#include "../../MachineMedic/src/analysis/Diagnosis.h"
#include "../../MachineMedic/src/analysis/Iso.h"
#include "../../MachineMedic/src/config/Version.h"

using namespace mm;

namespace {

const char* g_out = ".";
int g_scenes = 0, g_failures = 0;
const float PI_F = 3.14159265f;

uint32_t s_rng = 12345;
float frand() { s_rng = s_rng * 1664525u + 1013904223u; return (float)(s_rng >> 8) / 16777216.0f; }

// -------------------------------------------------------------- output ---
void writePbm(const char* name) {
  const uint8_t* buf = g_display.g().getBufferPtr();
  char path[600];
  snprintf(path, sizeof path, "%s/%s.pbm", g_out, name);
  FILE* f = fopen(path, "wb");
  if (!f) { printf("FAIL cannot write %s\n", path); ++g_failures; return; }
  fprintf(f, "P4\n128 64\n");
  for (int y = 0; y < 64; ++y) {
    uint8_t row[16] = { 0 };
    for (int x = 0; x < 128; ++x)
      if (buf[(y >> 3) * 128 + x] & (1u << (y & 7))) row[x >> 3] |= (uint8_t)(0x80u >> (x & 7));
    fwrite(row, 1, sizeof row, f);
  }
  fclose(f);
  ++g_scenes;
}

void step(uint32_t ms = 40) { hostAdvanceMs(ms); g_ui.loop(); }
void input(uint8_t type, int8_t d = 0) { hostInput(type, d); step(); }
void rotate(int n) { for (int i = 0; i < (n < 0 ? -n : n); ++i) input(IN_ROTATE, n < 0 ? -1 : 1); }
void snap(const char* name) {
  ui::markDirty();
  step(160);
  writePbm(name);
}
void reset() {
  ui::pagePopAll();
  ui::st.cursorOn = false;
  ui::st.toastOn = false;
  ui::st.bannerOn = false;
  step(400);
}
void live(uint8_t screen, const char* name) {
  reset();
  ui::jumpToScreen(screen);
  snap(name);
}
void check(bool ok, const char* what) {
  printf("%s %s\n", ok ? "PASS" : "FAIL", what);
  if (!ok) ++g_failures;
}
bool onMenu(const char* title) {
  const ui::Page* p = ui::pageTop();
  return p && p->type == ui::PG_MENU && p->menu && strcmp(p->menu->title, title) == 0;
}
// Wizard pages without the App's own toasts, so each picture shows the page.
void snapClean(const char* name) {
  ui::st.toastOn = false;
  snap(name);
}

// ------------------------------------------------------- synthetic data ---
const float F1 = 24.7f;          // 1482 RPM
const float ODR = 800.0f;
const uint16_t ADXL_N = 2048;
const float ADXL_DF = ODR / ADXL_N;

float s_amp[4097];

// Acceleration spectrum (g RMS per bin) of one axis: pink floor, a structural
// hump near 230 Hz and 1X harmonics with the given velocities (mm/s RMS).
void accSpectrum(float f1, const float* velH, int nh, float floorG, float gain) {
  const int nb = ADXL_N / 2 + 1;
  for (int k = 0; k < nb; ++k) {
    const float f = k * ADXL_DF;
    const float hump = 1.0f + 6.0f * expf(-(f - 230.0f) * (f - 230.0f) / (2.0f * 18.0f * 18.0f));
    s_amp[k] = floorG * (0.6f + 0.8f * frand()) * hump * (1.0f + 4.0f / (1.0f + f));
  }
  for (int h = 0; h < nh; ++h) {
    const float f = f1 * (h + 1);
    const float g = velH[h] * gain * 2.0f * PI_F * f / 9806.65f;
    const int k = (int)lroundf(f / ADXL_DF);
    if (k < 1 || k >= nb - 1) continue;
    s_amp[k] += g;
    s_amp[k - 1] += 0.45f * g;
    s_amp[k + 1] += 0.45f * g;
  }
}

void storeVibration(uint32_t id, float f1) {
  static const float velZ[10] = { 3.9f, 1.1f, 0.45f, 0.30f, 0.12f, 0.20f, 0.08f, 0.05f, 0.06f, 0.04f };
  const float gains[3] = { 0.45f, 0.62f, 1.0f };
  for (uint8_t a = 0; a < 3; ++a) {
    accSpectrum(f1, velZ, 10, 0.00025f, gains[a]);
    g_spectra.store((uint8_t)(SLOT_ADXL_X + a), s_amp, ADXL_N / 2 + 1, ADXL_DF, id, f1, AVG_LINEAR, 1);
  }
}

void storeEnvelope(uint32_t id, float f1, float bpfo) {
  const int nb = 1025;
  const float df = 1000.0f / 2048.0f;
  for (int k = 0; k < nb; ++k) s_amp[k] = 0.0012f * (0.6f + 0.8f * frand());
  const float lines[5] = { f1, bpfo * f1, 2.0f * bpfo * f1, 3.0f * bpfo * f1, 2.0f * f1 };
  const float a[5] = { 0.006f, 0.019f, 0.009f, 0.004f, 0.003f };
  for (int i = 0; i < 5; ++i) {
    const int k = (int)lroundf(lines[i] / df);
    if (k > 0 && k < nb - 1) { s_amp[k] += a[i]; s_amp[k - 1] += 0.4f * a[i]; s_amp[k + 1] += 0.4f * a[i]; }
  }
  g_spectra.store(SLOT_ADXL_ENV, s_amp, nb, df, id, f1, AVG_LINEAR, 1);
}

void storeMic(uint32_t id, float f1) {
  const int nb = 2049;
  const float df = 32000.0f / 4096.0f;
  for (int k = 0; k < nb; ++k) {
    const float f = (k + 0.5f) * df;
    const float pink = 0.0035f / sqrtf(1.0f + f / 300.0f);
    s_amp[k] = pink * (0.5f + frand());
  }
  const float tones[5] = { 2.0f * f1 * 2.0f, 100.0f, 6.0f * f1 * 8.33f, 2470.0f, 4940.0f };
  const float pa[5] = { 0.020f, 0.035f, 0.060f, 0.022f, 0.008f };
  for (int i = 0; i < 5; ++i) {
    const int k = (int)lroundf(tones[i] / df);
    if (k > 0 && k < nb - 1) { s_amp[k] += pa[i]; s_amp[k - 1] += 0.4f * pa[i]; s_amp[k + 1] += 0.4f * pa[i]; }
  }
  g_spectra.store(SLOT_XMIC, s_amp, nb, df, id, f1, AVG_LINEAR, 1);
}

int16_t s_adxlBuf[ADXL_N * 3];
// The ext mic record of the default configuration (xmic.n = 8192 = its share
// of the audio arena while the onboard mic also records, Limits.h).
constexpr int MIC_N = 8192;
int16_t s_micBuf[MIC_N];

void makeCapture(uint32_t id) {
  for (int i = 0; i < ADXL_N; ++i) {
    const float t = i / ODR;
    const float w = 2.0f * PI_F * F1 * t;
    const float base = 0.087f * sinf(w) + 0.024f * sinf(2.0f * w + 0.7f) + 0.008f * sinf(3.0f * w + 1.9f);
    const float imp = (fmodf(t * 3.585f * F1, 1.0f) < 0.012f) ? 0.06f : 0.0f;
    const float dc[3] = { 0.02f, -0.03f, 0.998f };
    const float gain[3] = { 0.45f, 0.62f, 1.0f };
    for (int a = 0; a < 3; ++a) {
      const float g = dc[a] + gain[a] * (base + imp) + 0.004f * (frand() - 0.5f);
      s_adxlBuf[i * 3 + a] = (int16_t)lroundf(g / 0.0039f);
    }
  }
  for (int i = 0; i < MIC_N; ++i) {
    const float t = i / 32000.0f;
    const float v = 0.08f * sinf(2.0f * PI_F * 1235.0f * t) + 0.05f * sinf(2.0f * PI_F * 100.0f * t) +
                    0.06f * (frand() - 0.5f) * (1.0f + 0.8f * sinf(2.0f * PI_F * F1 * t));
    s_micBuf[i] = (int16_t)lroundf(v * 32767.0f);
  }
  CaptureData& d = g_hostCapture;
  memset(&d, 0, sizeof d);
  d.captureId = id;
  d.sensorsMask = sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC);
  d.adxl = s_adxlBuf; d.adxlN = ADXL_N; d.adxlFs = ODR; d.adxlLsbG = 0.0039f;
  d.xmic = s_micBuf; d.xmicN = MIC_N; d.xmicFs = 32000.0f; d.xmicFullScaleV = 0.15f; d.xmicPlugged = true;
  g_acq.begin(nullptr, nullptr, nullptr, nullptr);       // publishes g_hostCapture as data()
}

void setFinding(uint8_t i, uint8_t fault, uint8_t conf, uint8_t sev, uint8_t sensors, const char* ev) {
  FaultFinding& f = g_state.diag.findings[i];
  f.fault = fault; f.confidence = conf; f.severity = sev; f.sensors = sensors;
  snprintf(f.evidence, sizeof f.evidence, "%s", ev);
}

void demoState() {
  AppState& s = g_state;
  memset(&s, 0, sizeof s);
  s.mode = MODE_MONITOR;
  s.prevMode = MODE_MONITOR;
  s.captureCount = 128;
  s.sensorsPresent = 0x3F;
  s.recordMask = (uint8_t)(sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_IMU) | sensorBit(SENSOR_PDM) |
                           sensorBit(SENSOR_XMIC));   // App::loop() sets it on the device
  s.boardRev = 2;
  snprintf(s.adxlBus, sizeof s.adxlBus, "I2C 0x53");
  snprintf(s.imuName, sizeof s.imuName, "BMI270+BMM150");
  snprintf(s.envNames, sizeof s.envNames, "HS3003+LPS22HB");
  s.displayOk = s.storageOk = s.bleOk = true;
  s.xmicPlugged = true;
  s.batt.volts = 3.92f; s.batt.percent = 78; s.batt.present = true;

  VibrationResult& v = s.adxl;
  v.valid = true; v.source = SENSOR_ADXL; v.captureId = 128; v.fs = ODR; v.df = ADXL_DF; v.n = ADXL_N;
  v.fmaxHz = ODR / 2.56f; v.axesMask = 7; v.primaryAxis = AXIS_Z; v.axialAxis = AXIS_X;
  const float vel[3] = { 1.86f, 2.41f, 4.12f }, acc[3] = { 0.096f, 0.131f, 0.214f };
  // six bands (mm/s): 1X dominant (unbalance), 2X, 3X, the 4-10X series with
  // the bearing's BPFO (88.6 Hz = 3.59X sits in band 4, below 3X), little above 10X
  const float bandV[MM_BANDS] = { 0.07f, 3.92f, 1.13f, 0.52f, 0.41f, 0.12f };
  const float bandF[MM_BANDS] = { 12.4f, 24.71f, 49.42f, 74.13f, 98.84f, 271.8f };
  const float bandP[MM_BANDS] = { 0.05f, 3.90f, 1.10f, 0.45f, 0.30f, 0.06f };
  // strongest velocity lines (Hz, mm/s at Z, prominence dB), strongest first
  const Peak pk[6] = { { 24.71f, 3.90f, 38.2f }, { 49.42f, 1.10f, 29.4f }, { 74.13f, 0.45f, 21.0f },
                       { 98.84f, 0.30f, 17.5f }, { 88.62f, 0.21f, 14.1f }, { 148.3f, 0.20f, 13.6f } };
  for (uint8_t a = 0; a < 3; ++a) {
    AxisFeatures& f = v.axis[a];
    f.dcG = a == 2 ? 0.998f : (a ? -0.03f : 0.02f);
    f.velRms = vel[a]; f.accRms = acc[a]; f.accPeak = acc[a] * 3.4f; f.crest = 3.4f; f.kurtosis = 3.3f;
    for (uint8_t o = 0; o < ORDER_COUNT; ++o) f.orders[o] = NAN;
    const float k = vel[a] / 4.12f;
    f.orders[ORD_0_5X] = 0.06f * k; f.orders[ORD_1X] = 3.9f * k; f.orders[ORD_1_5X] = 0.05f * k;
    f.orders[ORD_2X] = 1.1f * k; f.orders[ORD_2_5X] = 0.04f * k; f.orders[ORD_3X] = 0.45f * k;
    f.orders[ORD_4X] = 0.30f * k; f.orders[ORD_5X] = 0.12f * k; f.orders[ORD_6X] = 0.20f * k;
    f.orders[ORD_7X] = 0.08f * k; f.orders[ORD_8X] = 0.05f * k; f.orders[ORD_9X] = 0.06f * k;
    f.orders[ORD_10X] = 0.04f * k;
    for (uint8_t i = 0; i < MM_BANDS; ++i) f.bands[i] = { bandV[i] * k, bandF[i], bandP[i] * k };
    f.peakCount = 6;
    for (uint8_t i = 0; i < 6; ++i) { f.peaks[i] = pk[i]; f.peaks[i].amp *= k; }
  }
  v.speed.hz = F1; v.speed.confidence = 0.92f; v.speed.source = SPEED_AUTO;
  v.overallVel = 4.12f;
  for (uint8_t i = 0; i < MM_BANDS; ++i) v.bandEdges[i] = MM_BAND_EDGE_DEFAULT[i];
  v.bandHiHz = ODR * 0.45f;
  v.isoZone = isoZone(4.12f, activeProfile().isoClass);
  v.env.valid = true; v.env.fs = 1000.0f; v.env.df = 1000.0f / 2048.0f;
  v.env.defectSnrDb[BD_BPFO] = 12.4f; v.env.defectSnrDb[BD_BPFI] = NAN;
  v.env.defectSnrDb[BD_BSF] = 3.1f; v.env.defectSnrDb[BD_FTF] = NAN;

  AcousticResult& m = s.xmic;
  m.valid = true; m.source = SENSOR_XMIC; m.plugged = true; m.fs = 32000.0f; m.fftN = 4096;
  m.levelDbA = 78.3f; m.levelDbSpl = 84.1f; m.levelDbFs = -31.6f; m.peakDbSpl = 97.2f;
  m.kurtosis = 3.6f; m.crest = 4.4f;
  const float oct[OCTAVE_COUNT] = { 71.2f, 76.5f, 74.8f, 73.1f, 77.9f, 75.6f, 70.3f, 64.2f, 55.8f };
  memcpy(m.octaveDb, oct, sizeof oct);
  m.peakCount = 3;
  m.peaks[0].freqHz = 1235.0f; m.peaks[1].freqHz = 100.0f; m.peaks[2].freqHz = 2470.0f;

  DiagnosisResult& d = s.diag;
  d.valid = true; d.captureId = 128; d.count = 3; d.health = 64; d.level = SEV_WARNING; d.anomaly = 2.8f;
  d.sensorsUsed = sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC);
  d.notAssessable = (1UL << FAULT_GEAR_MESH) | (1UL << FAULT_BLADE_PASS) | (1UL << FAULT_ROTOR_BAR);
  setFinding(0, FAULT_UNBALANCE, 86, SEV_WARNING, sensorBit(SENSOR_ADXL),
             "1X 3.9mm/s = 95% of overall, radial; 2X 28%, axial low");
  setFinding(1, FAULT_BEARING_OUTER, 54, SEV_WATCH, sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_XMIC),
             "BPFO 88.6Hz in envelope +12dB, 3 harmonics; mic impacts");
  setFinding(2, FAULT_LOOSENESS, 41, SEV_INFO, sensorBit(SENSOR_ADXL), "harmonics to 6X, no half orders");

  s.env.valid = true; s.env.tempC = 24.6f; s.env.humidity = 41.0f; s.env.pressureHpa = 1012.8f; s.env.tMs = 900;
  s.liveAccG[0] = 0.021f; s.liveAccG[1] = -0.030f; s.liveAccG[2] = 0.998f; s.liveAccValid = true;
  s.tiltPitch = 1.2f; s.tiltRoll = -1.7f;
  s.autoDiag = true;                    // the demo diagnoses (Automatic Diagnostic runs)
  s.alarmLevel = SEV_WARNING;
  s.baselineValid = true;
  s.bump.valid = true; s.bump.hits = 5; s.bump.count = 3;
  s.bump.freqHz[0] = 31.5f; s.bump.freqHz[1] = 118.2f; s.bump.freqHz[2] = 246.0f;
  s.bump.dampingPct[0] = 2.1f; s.bump.dampingPct[1] = 3.4f; s.bump.dampingPct[2] = NAN;
  for (uint8_t i = 0; i < MM_HISTORY_N; ++i) {
    s.histVel[i] = 2.0f + 2.1f * i / (MM_HISTORY_N - 1) + 0.25f * (frand() - 0.5f) + (i > 90 ? 0.3f : 0.0f);
    s.histDb[i] = 76.0f + 2.0f * sinf(i * 0.13f) + 1.0f * frand();
  }
  s.histHead = 0;
  s.histCount = MM_HISTORY_N;
  struct T { const char* n; uint8_t st; const char* d; };
  static const T tests[] = {
    { "Display", TS_PASS, "SH1106 at 0x3C" }, { "ADXL345", TS_PASS, "I2C 0x53 0xE5, ST ok (z 1.27 g)" },
    { "IMU", TS_PASS, "BMI270 1.00 g" }, { "Environment", TS_PASS, "24.6C 41% 1008hPa" },
    { "PDM mic", TS_WARN, "very quiet, -78 dBFS" }, { "External mic", TS_PASS, "connected, AO 1.74 V" },
    { "Battery", TS_PASS, "3.92 V 78%" }, { "Encoder", TS_SKIP, "no rotation (timeout)" },
    { "BLE", TS_PASS, "advertising 3A:5C:91:0E:7B:D2" }, { "Flash", TS_FAIL, "not available (RAM only)" },
  };
  s.selftestCount = (uint8_t)(sizeof tests / sizeof tests[0]);
  for (uint8_t i = 0; i < s.selftestCount; ++i) {
    snprintf(s.selftest[i].name, sizeof s.selftest[i].name, "%s", tests[i].n);
    s.selftest[i].status = tests[i].st;
    snprintf(s.selftest[i].detail, sizeof s.selftest[i].detail, "%s", tests[i].d);
  }
  s.selftestDone = true;
}

void demoSettings() {
  settingsLoadDefaults(false);
  g_settings.dispDimS = 0;
  g_settings.dispOffS = 0;
  MachineProfile& p = activeProfile();
  snprintf(p.name, sizeof p.name, "Cooling pump 2");
  p.type = MT_PUMP;
  p.isoClass = ISO_CLASS_II;
  p.rpm = 1480.0f;
  if (bearingOptionCount() > 2) p.bearing.libIndex = 2;
}

void feedCaptures() {
  // 32 captures: a run-up from 15 Hz to 24.7 Hz for the waterfall, then steady.
  for (uint32_t i = 0; i < 32; ++i) {
    const uint32_t id = 97 + i;
    const float f1 = i < 20 ? 15.0f + (F1 - 15.0f) * i / 20.0f : F1;
    storeVibration(id, f1);
    storeMic(id, f1);
    float o[BD_COUNT];
    const float bpfo = resolveBearing(activeProfile().bearing, o) ? o[BD_BPFO] : 3.585f;
    storeEnvelope(id, f1, bpfo);
    if (i == 31) makeCapture(id);
    g_ui.onResults();
  }
}

// ------------------------------------------------------------- scenes ---
void liveScreens() {
  live(ui::SCR_DASH, "live_00_dashboard");
  live(ui::SCR_OVERVIEW, "live_01_overview");
  live(ui::SCR_WAVE, "live_02_waveform");
  live(ui::SCR_SPECTRUM, "live_03_spectrum");
  input(IN_CLICK);                      // cursor mode starts on the highest peak
  const int16_t c0 = ui::st.cursorX;
  rotate(1);                            // next peak to the right ...
  const int16_t c1 = ui::st.cursorX;
  rotate(-1);                           // ... and back
  check(ui::st.cursorOn && c1 > c0 && ui::st.cursorX == c0, "Spectrum cursor: rotate jumps to the next / previous peak");
  rotate(2);
  snap("live_03b_spectrum_cursor");
  live(ui::SCR_PEAKS, "live_03c_peaks");
  live(ui::SCR_ENVELOPE, "live_04_envelope");
  live(ui::SCR_ORDERS, "live_05_orders");
  live(ui::SCR_BANDS, "live_05b_bands");
  for (int i = 0; i < 3; ++i) input(IN_CLICK);   // axes Z, X, Y, then the band peaks of Z
  snap("live_05c_bands_peaks");
  ui::st.opt[ui::SCR_BANDS] = 0;
  live(ui::SCR_AXES, "live_06_axes");
  live(ui::SCR_ISO, "live_07_iso");
  live(ui::SCR_DIAG, "live_08_diagnosis");
  live(ui::SCR_ACOUSTIC, "live_09_acoustic");
  live(ui::SCR_MICSPEC, "live_10_micspec");
  live(ui::SCR_WATERFALL, "live_11_waterfall");
  live(ui::SCR_TREND, "live_12_trend");
  live(ui::SCR_ENVIRON, "live_13_environment");
  live(ui::SCR_LEVEL, "live_14_level");
  live(ui::SCR_SYSTEM, "live_15_system");
}

void overlays() {
  reset();
  ui::jumpToScreen(ui::SCR_DASH);
  step(400);
  g_ui.toast("Measurement done", 1500);
  snap("ovl_toast");
  reset();
  g_state.alarmLevel = SEV_INFO;
  step();
  g_state.alarmLevel = SEV_ALARM;
  snap("ovl_alarm_banner");
  input(IN_CLICK);                      // acknowledge
  check(strcmp(g_hostLog.lastAction, "acknowledgeAlarm") == 0, "banner click acknowledges the alarm");
  g_state.alarmLevel = SEV_WARNING;
}

void menus() {
  reset();
  input(IN_LONG);                       // live screen: long press opens the main menu
  check(ui::pageTop() && ui::pageTop()->type == ui::PG_MENU, "long press opens the main menu");
  snap("menu_main");
  input(IN_CLICK);                      // Record
  check(onMenu("Record"), "main menu row 1 opens Record");
  input(IN_LONG);
  rotate(3);                            // Machine
  input(IN_CLICK);
  check(onMenu("Machine"), "main menu row 4 opens Machine");
  snap("menu_machine");
  rotate(4);                            // ISO class
  input(IN_CLICK);
  snap("edit_enum_iso");
  input(IN_LONG);                       // cancel
  rotate(2);                            // RPM
  input(IN_CLICK);
  input(IN_ROTATE, 6);
  snap("edit_number_rpm");
  input(IN_LONG);
  rotate(-5);                           // Name
  input(IN_CLICK);
  rotate(3);
  snap("edit_text_name");
  input(IN_LONG);
  rotate(-1);                           // Profile
  input(IN_CLICK);
  snap("edit_profile");
  input(IN_LONG);
  rotate(12);                           // Bearing > (RPM tol. sits under Advanced)
  input(IN_CLICK);
  check(onMenu("Bearing"), "Machine > Bearing opens");
  snap("menu_bearing");
  input(IN_LONG);
  input(IN_LONG);                       // back to the main menu
  rotate(6);                            // Display
  input(IN_CLICK);
  check(onMenu("Display"), "main menu opens Display");
  snap("menu_display");
  input(IN_LONG);
  rotate(6);                            // System
  input(IN_CLICK);
  rotate(4);                            // Factory reset
  input(IN_CLICK);
  snap("edit_confirm_factory");
  input(IN_CLICK);                      // Cancel is the default
  check(strcmp(g_hostLog.lastAction, "factoryReset") != 0, "confirm box defaults to Cancel");
  input(IN_LONG);
  rotate(-10);                          // Sensors > ADXL345
  input(IN_CLICK);
  input(IN_CLICK);
  check(onMenu("ADXL345"), "Sensors > ADXL345 opens");
  snap("menu_sensors_adxl");
  rotate(10);
  snap("menu_sensors_adxl_end");
  // The microphones' record lengths (advanced rows): they share one audio
  // arena, the external mic first (Limits.h).
  input(IN_LONG);                       // back to Sensors
  rotate(2);                            // External mic
  input(IN_CLICK);
  check(onMenu("External mic"), "Sensors > External mic opens");
  rotate(6);                            // Advanced > (Samples, Mic detect)
  input(IN_CLICK);
  snap("menu_sensors_xmic_adv");
  input(IN_LONG);
  input(IN_LONG);                       // back to Sensors
  rotate(1);                            // Onboard mic
  input(IN_CLICK);
  check(onMenu("Onboard mic"), "Sensors > Onboard mic opens");
  rotate(4);                            // Advanced > (Sample rate, Samples)
  input(IN_CLICK);
  snap("menu_sensors_pdm_adv");
}

// The Record page (a click on the Dashboard) and the Dashboard's record state.
void recordScenes() {
  const uint8_t all = g_state.recordMask;
  // Idle after power-up (manual analysis), onboard IMU switched off, mic module not detected.
  g_state.mode = g_state.prevMode = MODE_IDLE;
  g_state.autoDiag = false;
  g_state.alarmLevel = SEV_INFO;        // no bell without Automatic Diagnostic
  reset();                              // every sensor present and switched on: the first measurement
  ui::jumpToScreen(ui::SCR_DASH);
  input(IN_CLICK);
  snap("menu_record_ready");
  reset();
  g_settings.imuEn = 0;
  g_state.xmicPlugged = false;
  g_state.recordMask = (uint8_t)(sensorBit(SENSOR_ADXL) | sensorBit(SENSOR_PDM));
  live(ui::SCR_DASH, "live_00b_dashboard_idle");
  input(IN_CLICK);
  check(onMenu("Record"), "dashboard click opens the Record page");
  snap("menu_record");
  rotate(2);                            // Onboard IMU
  input(IN_CLICK);
  check(g_settings.imuEn == 1, "Record page: a click switches the sensor on");
  input(IN_CLICK);
  check(g_settings.imuEn == 0, "Record page: a second click switches it off");
  rotate(-2);                           // Start recording
  input(IN_CLICK);
  check(strcmp(g_hostLog.lastAction, "setMonitoring(1)") == 0 && !ui::pageTop(),
        "Start recording starts and returns to the live screen");
  snap("ovl_record_toast");             // "Recording: ACC PDM"

  // Nothing left to record: Start refuses and the page stays.
  reset();
  g_state.mode = MODE_IDLE;
  g_state.recordMask = 0;
  ui::jumpToScreen(ui::SCR_DASH);
  input(IN_CLICK);
  const uint32_t actions = g_hostLog.actions;
  input(IN_CLICK);
  check(g_hostLog.actions == actions && onMenu("Record"), "Start with no sensor does not record");

  // While recording: Stop is the first row and every sensor shows REC.
  g_settings.imuEn = 1;
  g_state.xmicPlugged = true;
  g_state.recordMask = all;
  g_state.mode = g_state.prevMode = MODE_MONITOR;
  reset();
  ui::jumpToScreen(ui::SCR_DASH);
  input(IN_CLICK);
  snap("menu_record_rec");
  input(IN_CLICK);
  check(strcmp(g_hostLog.lastAction, "setMonitoring(0)") == 0, "Stop recording stops");
  g_state.mode = g_state.prevMode = MODE_MONITOR;
  g_state.autoDiag = true;
  g_state.alarmLevel = SEV_WARNING;
  reset();
}

// Manual analysis first (1.4.0): the Dashboard and the Diagnosis screen while
// Automatic Diagnostic is off, its menu (where Diagnosis and Alarms moved),
// Start / Stop, and Analysis > Six bands.
void autoDiagScenes() {
  const AppState saved = g_state;
  // Recording, Automatic Diagnostic off: measurement values only, no alarm
  g_state.autoDiag = false;
  g_state.alarmLevel = SEV_INFO;
  g_state.diag.valid = false;
  live(ui::SCR_DASH, "live_00c_dashboard_manual");
  g_state.adxl.clipped = true;                            // no "Measurement quality" finding without a diagnosis:
  live(ui::SCR_DASH, "live_00d_dashboard_clipped");       // the Dashboard warns on its peak line instead
  g_state.adxl.clipped = saved.adxl.clipped;
  check(!ui::screenEnabled(ui::SCR_DIAG), "Diagnosis screen is not in the carousel while Automatic Diagnostic is off");
  live(ui::SCR_DIAG, "live_08b_diagnosis_off");          // reached through Live views
  reset();
  ui::jumpToScreen(ui::SCR_ISO);
  input(IN_ROTATE, 1);                                    // ISO -> (Diagnosis skipped) -> Acoustic
  check(ui::st.screen == ui::SCR_ACOUSTIC, "the carousel skips Diagnosis while Automatic Diagnostic is off");

  // Main menu row 3: Automatic Diagnostic
  reset();
  input(IN_LONG);
  rotate(2);
  input(IN_CLICK);
  check(onMenu("Automatic Diagnostic"), "main menu row 3 opens Automatic Diagnostic");
  snap("menu_autodiag");                                  // Status Off, Setup Auto, ..., Start
  rotate(3);                                              // Start
  input(IN_CLICK);
  check(strcmp(g_hostLog.lastAction, "startAutoDiag(-1)") == 0 && g_state.autoDiag && !ui::pageTop(),
        "Automatic Diagnostic > Start starts it and returns to the live screens");
  g_state.diag = saved.diag;                              // the first diagnosis arrived
  check(ui::screenEnabled(ui::SCR_DIAG), "Diagnosis screen is in the carousel while Automatic Diagnostic runs");
  reset();
  input(IN_LONG);
  rotate(2);
  input(IN_CLICK);
  snap("menu_autodiag_running");                          // Status Running, Stop, Results 3
  rotate(7);                                              // Alarms (moved here)
  input(IN_CLICK);
  check(onMenu("Alarms"), "Automatic Diagnostic > Alarms opens");
  snap("menu_autodiag_alarms");
  input(IN_LONG);
  rotate(-4);                                             // Stop
  input(IN_CLICK);
  check(strcmp(g_hostLog.lastAction, "stopAutoDiag") == 0 && !g_state.autoDiag, "Automatic Diagnostic > Stop stops it");

  // Analysis > Six bands
  reset();
  input(IN_LONG);
  rotate(5);                                              // Analysis
  input(IN_CLICK);
  check(onMenu("Analysis"), "main menu row 6 opens Analysis");
  rotate(4);                                              // Six bands >
  input(IN_CLICK);
  check(onMenu("Six bands"), "Analysis > Six bands opens");
  snap("menu_analysis_bands");
  g_state = saved;
  reset();
}

void pages() {
  reset();
  ui::diagListOpen();
  snap("diag_list");
  input(IN_CLICK);
  snap("diag_detail");
  rotate(3);
  snap("diag_detail_scrolled");
  reset();
  ui::infoOpen(ui::INFO_ABOUT);
  snap("info_about");
  reset();
  ui::infoOpen(ui::INFO_BATTERY);
  snap("info_battery");
  reset();
  ui::infoOpen(ui::INFO_BEARING);
  snap("info_bearing");
  reset();
  ui::infoOpen(ui::INFO_CAL);
  snap("info_calibration");
  reset();
  ui::infoOpen(ui::INFO_LOGVIEW);
  snap("info_logview");
  reset();
  ui::infoOpen(ui::INFO_SELFTEST);
  snap("info_selftest");
  reset();
  ui::infoOpen(ui::INFO_BUMP);
  snap("info_bump");
}

void wizards() {
  reset();
  ui::jumpToScreen(ui::SCR_SPECTRUM);
  step(400);
  g_state.prevMode = MODE_MONITOR;
  g_state.mode = MODE_SINGLE;
  g_state.progress = 0.42f;
  snprintf(g_state.task, sizeof g_state.task, "Measuring");
  snap("wiz_measure");
  ++g_state.captureCount;
  g_state.mode = MODE_MONITOR;
  step();
  check(!ui::pageTop() && ui::st.screen == ui::SCR_SPECTRUM, "single measurement returns to the live screen");

  g_state.mode = MODE_BUMP;
  g_state.bumpHits = 2; g_state.bumpTarget = 5;
  snprintf(g_state.task, sizeof g_state.task, "Tap 3/5");
  snapClean("wiz_bump");
  g_state.bumpHits = 5;
  g_state.mode = MODE_MONITOR;
  snapClean("wiz_bump_done");
  input(IN_CLICK);

  CalState& c = g_state.cal;
  memset(&c, 0, sizeof c);
  c.type = CAL_XMIC_SPL; c.step = 0; c.steps = 1; c.needsValue = true;
  snprintf(c.valueLabel, sizeof c.valueLabel, "Ref level dB SPL");
  c.valueMin = 40; c.valueMax = 130; c.valueDefault = 94.0f; c.valueStep = 0.5f;
  snprintf(c.prompt, sizeof c.prompt, "Expose the ext mic to a known level, enter dB, confirm");
  g_state.mode = MODE_CALIBRATE;
  step();
  input(IN_ROTATE, 4);
  snapClean("wiz_cal_value");
  input(IN_CLICK);
  check(strncmp(g_hostLog.lastAction, "calibrationConfirm(96.00)", 25) == 0, "calibration value is confirmed");
  c.needsValue = false; c.busy = true; g_state.progress = 0.6f;
  snprintf(g_state.task, sizeof g_state.task, "Measuring");
  snapClean("wiz_cal_busy");
  c.busy = false; c.done = true; c.ok = true;
  snprintf(c.result, sizeof c.result, "Ext mic 118.5 dB (x4 ref), -24.5 dBFS");
  g_state.mode = MODE_MONITOR;
  snapClean("wiz_cal_done");
  input(IN_CLICK);

  g_state.mode = MODE_SELFTEST;
  g_state.selftest[9].status = TS_RUNNING;
  g_state.progress = 0.8f;
  snapClean("wiz_selftest");
  g_state.selftest[9].status = TS_FAIL;
  g_state.mode = MODE_MONITOR;
  snapClean("wiz_selftest_done");
  input(IN_CLICK);

  // The self-test's encoder step: the knob is the device under test, so a
  // firm (long) press counts as its press instead of cancelling the test.
  g_state.prevMode = MODE_MONITOR;
  g_state.mode = MODE_SELFTEST;
  g_state.selftestDone = false;
  g_state.selftest[7].status = TS_RUNNING;   // "Encoder"
  g_state.selftestKnob = true;
  step();
  snprintf(g_hostLog.lastAction, sizeof g_hostLog.lastAction, "-");
  input(IN_ROTATE, 2);
  input(IN_LONG);
  check(strcmp(g_hostLog.lastAction, "cancelTask") != 0 && ui::wizardOpen(),
        "self-test encoder step: long press does not cancel");
  g_state.selftestKnob = false;
  input(IN_LONG);
  check(strcmp(g_hostLog.lastAction, "cancelTask") == 0, "self-test: long press cancels outside the knob step");
  g_state.selftest[7].status = TS_PASS;
  g_state.selftestDone = true;
  step();

  g_state.mode = MODE_BASELINE;
  g_state.baselineProgress = 6; g_state.baselineTarget = 10; g_state.progress = 0.6f;
  snapClean("wiz_baseline");
  g_state.baselineProgress = 10;
  g_state.mode = MODE_MONITOR;
  snapClean("wiz_baseline_done");
  input(IN_CLICK);
}

// Imperial / alternative units and a USB-powered, disconnected status bar:
// the longest strings the screens have to fit.
void variants() {
  Settings saved = g_settings;
  g_settings.unitVel = 1;    // in/s
  g_settings.unitAcc = 1;    // m/s2
  g_settings.unitFreq = 1;   // CPM
  g_settings.unitTemp = 1;   // F
  live(ui::SCR_DASH, "var_dashboard_imperial");
  live(ui::SCR_OVERVIEW, "var_overview_imperial");
  live(ui::SCR_SPECTRUM, "var_spectrum_cpm");
  input(IN_CLICK);
  snap("var_spectrum_cpm_cursor");
  live(ui::SCR_AXES, "var_axes_inps");
  live(ui::SCR_ENVIRON, "var_environment_f");
  g_settings.unitFreq = 2;   // orders
  live(ui::SCR_SPECTRUM, "var_spectrum_orders");
  reset();
  input(IN_LONG);            // Machine > Thresholds > (custom) Vel warn in in/s
  rotate(3);
  input(IN_CLICK);
  activeProfile().alarmMode = ALARMMODE_CUSTOM;
  rotate(13);
  input(IN_CLICK);
  check(onMenu("Thresholds"), "Machine > Thresholds opens");
  rotate(1);
  input(IN_CLICK);
  snap("var_edit_velwarn_inps");
  activeProfile().alarmMode = ALARMMODE_ISO;
  g_settings = saved;
  BatteryStatus b = g_state.batt;
  g_state.batt.present = false;
  g_state.batt.usbPowered = true;
  g_hostLog.bleConnected = false;
  live(ui::SCR_SYSTEM, "var_system_usb");
  g_state.batt = b;
  g_hostLog.bleConnected = true;
}

// disp.flip rotates in software: the flipped frame must be the same picture
// turned by 180 degrees (also covers the waterfall's direct buffer blit).
void flipCheck() {
  static uint8_t a[1024];
  reset();
  ui::jumpToScreen(ui::SCR_WATERFALL);
  ui::markDirty();
  step(400);
  memcpy(a, g_display.g().getBufferPtr(), sizeof a);
  g_settings.dispFlip = 1;
  g_ui.applyDisplaySettings();
  step(400);
  const uint8_t* b = g_display.g().getBufferPtr();
  int diff = 0;
  for (int y = 0; y < 64; ++y)
    for (int x = 0; x < 128; ++x) {
      const bool pa = (a[(y >> 3) * 128 + x] >> (y & 7)) & 1;
      const int fx = 127 - x, fy = 63 - y;
      const bool pb = (b[(fy >> 3) * 128 + fx] >> (fy & 7)) & 1;
      if (pa != pb) ++diff;
    }
  g_settings.dispFlip = 0;
  g_ui.applyDisplaySettings();
  step(400);
  check(diff == 0, "flip: rotated frame matches the normal one");
}

void emptyStates() {
  AppState saved = g_state;
  g_state.adxl.valid = false;
  g_state.xmic.valid = false;
  g_state.diag.valid = false;
  g_state.mode = MODE_IDLE;
  g_state.autoDiag = false;             // idle is manual analysis: no health read-out
  g_state.alarmLevel = SEV_INFO;
  for (uint8_t s = 0; s < SLOT_COUNT; ++s) g_spectra.invalidate(s);
  live(ui::SCR_DASH, "empty_dashboard");
  live(ui::SCR_OVERVIEW, "empty_overview");
  live(ui::SCR_SPECTRUM, "empty_spectrum");
  live(ui::SCR_DIAG, "empty_diagnosis");
  g_state = saved;
}

// A settings record of firmware 1.0.0 (version 1) keeps everything except
// Auto record, which recorded at every power-up, and (1.4.0) "diag.auto",
// which now starts Automatic Diagnostic at power-up (Version.h,
// settingsMigrate(); the layout upgrade is tested by firmware/tests).
void settingsMigrationCheck() {
  check(settingDef(SID_MON_AUTO).defV == 0.0f, "settings: Auto record defaults to off");
  check(settingDef(SID_DIAG_AUTO).defV == 0.0f, "settings: Automatic Diagnostic at power-up defaults to off");
  Settings s = g_settings;
  s.version = 1;
  s.monAuto = 1;
  s.diagAuto = 1;
  s.monGapS = 30;
  s.cal.xmicDb = 101.5f;
  const bool changed = settingsMigrate(s);
  check(changed && s.version == MM_SETTINGS_VERSION && s.monAuto == 0 && s.diagAuto == 0 && s.monGapS == 30 &&
        s.cal.xmicDb == 101.5f, "settings v1 -> current: Auto record and auto diagnosis off, calibration and the rest kept");
  Settings t = g_settings;
  t.version = MM_SETTINGS_VERSION;
  t.monAuto = 1;
  check(!settingsMigrate(t) && t.monAuto == 1, "settings: Auto record switched on again stays on");
}

// While an ADXL capture runs, every Ui::loop() may send at most one tile row.
void busLoadCheck() {
  reset();
  ui::jumpToScreen(ui::SCR_SPECTRUM);
  step(400);
  g_hostAdxlActive = true;
  ui::forceFullRedraw();                 // worst case: all 8 rows changed
  uint32_t worst = 0, total = 0;
  int loops = 0, rowsSent = 0;
  for (int i = 0; i < 100; ++i) {          // 400 ms: the frame first waits for disp.refresh
    const uint32_t b0 = g_hostI2cBytes;
    hostAdvanceMs(4);
    g_ui.loop();
    const uint32_t b = g_hostI2cBytes - b0;
    if (b > worst) worst = b;
    if (b) ++rowsSent;
    total += b;
    ++loops;
  }
  g_hostAdxlActive = false;
  printf("     capture mode: %d loops, %d with a row, worst %u bytes, total %u\n", loops, rowsSent,
         (unsigned)worst, (unsigned)total);
  check(worst > 0 && worst <= 160, "capture: at most one tile row per Ui::loop()");
  check(rowsSent >= 8, "capture: the frame still completes row by row");
  step(400);                               // drain rows still pending
  const uint32_t b0 = g_hostI2cBytes;
  ui::forceFullRedraw();
  step(400);
  printf("     idle full frame: %u bytes\n", (unsigned)(g_hostI2cBytes - b0));
}


// ================================================================ TFT pass ===
// The 1.44" ST7735S colour TFT ("ui_snapshots <dir> --tft"): no OLED answers,
// so Display::begin() falls back to TFT variant A.  Frames are read back from
// the simulated controller RAM (host_fakes.cpp) and written as 128x128 PPM, so
// the pictures show exactly the pixels and colours the panel would receive.
const int TFT_COL = 2, TFT_ROW = 3;          // variant A: the glass at RAM (2,3)

uint16_t tftPixel(int x, int y) { return g_hostTftRam[TFT_ROW + y][TFT_COL + x]; }

void writePpm(const char* name) {
  char path[600];
  snprintf(path, sizeof path, "%s/%s.ppm", g_out, name);
  FILE* f = fopen(path, "wb");
  if (!f) { printf("FAIL cannot write %s\n", path); ++g_failures; return; }
  fprintf(f, "P6\n128 128\n255\n");
  for (int y = 0; y < 128; ++y)
    for (int x = 0; x < 128; ++x) {
      const uint16_t c = tftPixel(x, y);
      const uint8_t rgb[3] = { (uint8_t)(((c >> 11) & 31) * 255 / 31), (uint8_t)(((c >> 5) & 63) * 255 / 63),
                               (uint8_t)((c & 31) * 255 / 31) };
      fwrite(rgb, 1, 3, f);
    }
  fclose(f);
  ++g_scenes;
}

void snapTft(const char* name) {
  ui::markDirty();
  step(160);
  writePpm(name);
}

void liveTft(uint8_t screen, const char* name) {
  reset();
  ui::jumpToScreen(screen);
  snapTft(name);
}

void tftScenes() {
  check(g_display.isTft() && g_display.driver() == DRV_TFT_A, "TFT: used (variant A) when no OLED answers");
  check(g_hostTftDisplayOn && g_hostTftBacklight == g_settings.dispContrast,
        "TFT: display on, backlight at the brightness setting");
  liveTft(ui::SCR_DASH, "tft_00_dashboard");                 // lower panel: Spectrum
  check(tftPixel(1, 57) == RGB_RED, "TFT: the REC tag is red");
  check(tftPixel(0, 64) == RGB_LIGHTGREY, "TFT: the lower panel starts with its header bar");
  liveTft(ui::SCR_SPECTRUM, "tft_01_spectrum");              // lower panel: Dashboard
  check(tftPixel(1, 64 + 57) == RGB_RED, "TFT: the Dashboard is the lower panel under other screens");
  liveTft(ui::SCR_OVERVIEW, "tft_02_overview");
  liveTft(ui::SCR_DIAG, "tft_03_diagnosis");
  liveTft(ui::SCR_ACOUSTIC, "tft_04_acoustic");
  liveTft(ui::SCR_WAVE, "tft_05_waveform");
  reset();
  ui::jumpToScreen(ui::SCR_DASH);
  input(IN_CLICK);
  check(onMenu("Record"), "TFT: Dashboard click opens the Record page");
  snapTft("tft_06_record");
  reset();
  input(IN_LONG);
  snapTft("tft_07_menu");
  reset();
  ui::jumpToScreen(ui::SCR_DASH);
  g_state.alarmLevel = SEV_INFO;
  step();
  g_state.alarmLevel = SEV_ALARM;
  snapTft("tft_08_alarm");
  check(tftPixel(120, 20) == RGB_RED, "TFT: the alarm banner is red");
  input(IN_CLICK);
  g_state.alarmLevel = SEV_WARNING;
  reset();
  // manual analysis (Automatic Diagnostic off): measurement values, six bands, peaks
  const AppState saved = g_state;
  g_state.autoDiag = false;
  g_state.alarmLevel = SEV_INFO;
  g_state.diag.valid = false;
  liveTft(ui::SCR_DASH, "tft_09_dashboard_manual");
  liveTft(ui::SCR_BANDS, "tft_10_bands");
  liveTft(ui::SCR_PEAKS, "tft_11_peaks");
  g_state = saved;
  reset();
}

// Turned 180 degrees, the panels swap places and every pixel keeps its colour.
void tftFlipCheck() {
  static uint16_t a[128][128];
  const uint8_t mode = g_state.mode;
  g_state.mode = MODE_IDLE;                  // no blinking REC dot between the two frames
  reset();
  ui::jumpToScreen(ui::SCR_SPECTRUM);
  ui::markDirty();
  step(400);
  for (int y = 0; y < 128; ++y) for (int x = 0; x < 128; ++x) a[y][x] = tftPixel(x, y);
  g_settings.dispFlip = 1;
  g_ui.applyDisplaySettings();
  step(400);
  int diff = 0;
  for (int y = 0; y < 128; ++y)
    for (int x = 0; x < 128; ++x)
      if (a[y][x] != tftPixel(127 - x, 127 - y)) ++diff;
  g_settings.dispFlip = 0;
  g_ui.applyDisplaySettings();
  step(400);
  g_state.mode = mode;
  check(diff == 0, "TFT flip: the rotated frame matches the normal one, colours included");
}

// While a FIFO capture runs, every Ui::loop() may send at most one tile row:
// 8 pixel rows x 128 x 2 bytes plus the 11-byte address window.
void tftBusLoadCheck() {
  reset();
  ui::jumpToScreen(ui::SCR_SPECTRUM);
  step(400);
  g_hostAdxlActive = true;
  ui::forceFullRedraw();
  uint32_t worst = 0;
  int rowsSent = 0;
  for (int i = 0; i < 200; ++i) {
    const uint32_t b0 = g_hostSpiBytes;
    hostAdvanceMs(4);
    g_ui.loop();
    const uint32_t b = g_hostSpiBytes - b0;
    if (b > worst) worst = b;
    if (b) ++rowsSent;
  }
  g_hostAdxlActive = false;
  printf("     TFT capture mode: %d loops with a row, worst %u bytes\n", rowsSent, (unsigned)worst);
  check(worst > 0 && worst <= 2048 + 11, "TFT capture: at most one tile row per Ui::loop()");
  check(rowsSent >= 16, "TFT capture: the frame still completes row by row");
  step(400);
}

void tftPowerCheck() {
  g_display.setPower(false);
  check(!g_hostTftDisplayOn && g_hostTftBacklight == 0, "TFT off: display off, backlight off");
  g_display.setPower(true);
  check(g_hostTftDisplayOn && g_hostTftBacklight == g_settings.dispContrast, "TFT on: display and backlight back");
  g_display.shutdown();
  check(g_hostTftAsleep && g_hostTftBacklight == 0, "TFT before deep sleep: controller asleep, backlight pin low");
}

} // namespace

int main(int argc, char** argv) {
  if (argc > 1) g_out = argv[1];
  const bool tft = argc > 2 && strcmp(argv[2], "--tft") == 0;
  demoSettings();
  demoState();
  g_comms.begin(true, "");
  if (tft) g_hostOledPresent = false;      // the TFT is wired instead of the OLED
  g_display.begin(DRV_SH1106, false, 200);
  g_encoder.begin();
  g_ui.splash("Bluetooth...");
  if (tft) writePpm("tft_boot_splash");
  else writePbm("boot_splash");
  g_ui.begin();
  feedCaptures();
  if (tft) {
    tftScenes();
    tftFlipCheck();
    tftBusLoadCheck();
    tftPowerCheck();
    printf("%d TFT scenes written to %s, %d check(s) failed\n", g_scenes, g_out, g_failures);
    return g_failures ? 1 : 0;
  }
  liveScreens();
  overlays();
  menus();
  recordScenes();
  autoDiagScenes();
  pages();
  wizards();
  variants();
  flipCheck();
  emptyStates();
  settingsMigrationCheck();
  busLoadCheck();
  printf("%d scenes written to %s, %d check(s) failed\n", g_scenes, g_out, g_failures);
  return g_failures ? 1 : 0;
}
