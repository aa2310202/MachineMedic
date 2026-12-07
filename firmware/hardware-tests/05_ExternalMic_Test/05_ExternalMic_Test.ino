// =============================================================================
//  MachineMedic - hardware test 05: external mic module (KY-037 type)
//
//  Two wirings - set MIC_DIRECT below to match yours (the firmware setting
//  Sensors > External mic > Input):
//  * MIC_DIRECT 1 (default): module "+" -> 3V3, "G" -> GND, "AO" -> A0, "DO"
//    not connected; recommended noise filter: "+" via R1 100R with C1 10uF
//    at the module, "AO" via R3 1k with C3 1nF A0 -> GND at the Nano.
//    A0 is read SINGLE-ENDED, 4 conversions averaged per sample; the range
//    (0.6 V / gain) is picked from AO's DC level like the firmware does; the
//    module is detected with the SAADC pull-down on A0 (open input -> ~0 V).
//    "white" = the share of folded wideband (electrical) noise in the RMS.
//  * MIC_DIRECT 0: through the mic circuit
//  Mic circuit (exactly as firmware/MachineMedic/src/config/BoardConfig.h):
//    3V3 -[100R]- MICVCC (10uF electrolytic/tantalum to GND) -> module "+"
//    module "G" -> GND ; module "DO" not connected
//    module "AO" = TIP -[1uF FILM]- X -[1k]- A0 ;  A0 -[100k]- MID ;  A0 -[1n C0G]- MID
//    MID: 3V3 -[47k]- MID -[47k]- GND, 10uF electrolytic/tantalum to GND; MID -> A1
//    TIP -[100k]- A2, 100nF A2 -> GND        (module sense: the AO DC level)
//
//  The signal is read like the firmware does it: SAADC registers directly
//  (no analogRead), DIFFERENTIAL A0 - A1 (AIN2 - AIN3), internal 0.6 V
//  reference, gain x4 (+/-150 mV) by default, 12 bit, 32 kHz from the SAADC's
//  own timer (HFXO started so the rate is crystal-accurate), EasyDMA into RAM.
//  Only CH[0] is ever enabled (timer mode needs exactly one channel), the
//  errata 212 power-cycle runs once at start, and the offset calibration only
//  runs while the SAADC is idle (errata 237/252).
//
//  What it shows
//    * DC check of the network: 3V3 rail, MID (A1 = VDD/2), A0 sits on MID,
//      module sense A2 (= AO DC level) -> connected or not
//    * per capture: DC offset, AC RMS, dBFS (0 dBFS = full-scale sine), a rough
//      dB SPL (-44 dBV/Pa capsule, uncalibrated), peak %, clipped samples and
//      the dominant frequency (4096-point FFT, Hann window)
//  Keys: '1' '2' '4' = SAADC gain x1/x2/x4 (circuit), 'a' = averaging on/off
//  (direct), 'd' = repeat the DC check.
//
//  PASS when (direct): AO between 0.3 and 3.25 V (about 1-1.5 V is best: the
//  trimmer may shift it), near 0 V with AO disconnected, a whistle shows its
//  pitch, speech moves the level by 20 dB or more, no clipping when quiet,
//  and in a quiet room an RMS of a few counts at most (no "electrical noise"
//  line; the DO LED fully off).
//  PASS when (circuit): MID and A0 within limits, the AO level on A2 between 0.3 and
//  3.25 V (about 1-3 V is best; the module's trimmer may shift it) and near
//  0 V with AO disconnected, a whistle shows its pitch (1-3 kHz) and speech
//  moves the level by 20 dB or more, no clipping in a quiet room.
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2, core arduino:mbed_nano
//  Usage : Serial Monitor 115200 baud.
//  Docs  : docs/bring-up.md (step 7), hardware/README.md ("Microphone front-end")
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <math.h>
#include <stdarg.h>
#include "nrf.h"
#include "nrf_gpio.h"

#define MIC_DIRECT 1                      // 1 = AO straight to A0, 0 = via the mic circuit

// ---- BoardConfig.h values ---------------------------------------------------
static const uint8_t AIN_SIG  = 2;        // MM_AIN_XMIC_SIG  (A0 = P0.04)
static const uint8_t AIN_REF  = 3;        // MM_AIN_XMIC_REF  (A1 = P0.05)
static const uint8_t AIN_BIAS = 6;        // MM_AIN_XMIC_BIAS (A2 = P0.30)
static const float PLUG_MIN_V = 0.30f;    // MM_XMIC_PLUG_MIN_V
static const float PLUG_MAX_V = 3.25f;    // MM_XMIC_PLUG_MAX_V
static const float SENS_DBV_PA = -44.0f;  // MM_XMIC_SENS_DBV_PA (typical capsule)

static const uint32_t FS_HZ = 32000;      // firmware default xmic.rate
static const int N = 4096;                // samples per capture (128 ms)
static const float kPi = 3.14159265f;

// ---- buffers (static: EasyDMA needs RAM, and no heap) ----------------------------
static int16_t g_cap[N];
static float g_re[N], g_im[N];

static uint8_t g_gain = 4;                // circuit: 1, 2 or 4
// Direct: single-ended gains (highest first) and their ranges 0.6 V / gain
static const uint32_t kSeGain[8] = { SAADC_CH_CONFIG_GAIN_Gain4, SAADC_CH_CONFIG_GAIN_Gain2,
                                     SAADC_CH_CONFIG_GAIN_Gain1, SAADC_CH_CONFIG_GAIN_Gain1_2,
                                     SAADC_CH_CONFIG_GAIN_Gain1_3, SAADC_CH_CONFIG_GAIN_Gain1_4,
                                     SAADC_CH_CONFIG_GAIN_Gain1_5, SAADC_CH_CONFIG_GAIN_Gain1_6 };
static const float kSeRange[8] = { 0.15f, 0.3f, 0.6f, 1.2f, 1.8f, 2.4f, 3.0f, 3.6f };
static uint8_t g_seIdx = 7;
// Direct: every sample = the average of 4 conversions taken back to back
// (BURST, TACQ 3 us), exactly what the firmware does at 32 kHz.  AO has no
// filter, so wideband noise on it folds into the band; averaging halves it.
// Key 'a' switches it off (one conversion, TACQ 10 us) to compare.
static bool g_avg = true;
static int g_lastPlug = -1;               // -1 unknown, 0 none, 1 mic, 2 short
static uint32_t g_muteUntil = 0;

static void say(const char* fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

// =============================================================================
//  SAADC register helpers (polled, no interrupts)
// =============================================================================
static bool waitEvent(volatile uint32_t& ev, uint32_t timeoutUs) {
  const uint32_t t0 = micros();
  while (ev == 0) {
    if (micros() - t0 > timeoutUs) return false;
  }
  ev = 0;
  return true;
}

static void saadcStop() {
  NRF_SAADC->EVENTS_STOPPED = 0;
  NRF_SAADC->TASKS_STOP = 1;
  waitEvent(NRF_SAADC->EVENTS_STOPPED, 2000);
}

// nRF52840 errata 212 workaround, done once before first use exactly like the
// firmware's ExtMic driver: power-cycle the SAADC core and restore the three
// registers Nordic's workaround preserves. Clears any state an earlier user
// (bootloader, previous sketch) may have left behind.
static void saadcPowerCycle() {
  volatile uint32_t* const keep = (volatile uint32_t*)0x40007640UL;
  volatile uint32_t* const power = (volatile uint32_t*)0x40007FFCUL;
  const uint32_t a = keep[0], b = keep[1], c = keep[2];
  *power = 0;
  (void)*power;
  *power = 1;
  keep[0] = a;
  keep[1] = b;
  keep[2] = c;
}

// The SAADC sample timer runs from HFCLK. Without BLE nothing starts the
// crystal, and the internal RC oscillator is far less accurate, so start HFXO
// (as the firmware does) to make 32 kHz - and the pitch shown - crystal-exact.
static void startHfxo() {
  const uint32_t want = (CLOCK_HFCLKSTAT_SRC_Xtal << CLOCK_HFCLKSTAT_SRC_Pos) |
                        (CLOCK_HFCLKSTAT_STATE_Running << CLOCK_HFCLKSTAT_STATE_Pos);
  const uint32_t mask = CLOCK_HFCLKSTAT_SRC_Msk | CLOCK_HFCLKSTAT_STATE_Msk;
  NRF_CLOCK->TASKS_HFCLKSTART = 1;
  const uint32_t t0 = micros();
  while ((NRF_CLOCK->HFCLKSTAT & mask) != want && micros() - t0 < 5000) {}
}

static void saadcInit() {
  NRF_SAADC->ENABLE = 0;
  saadcPowerCycle();                                // errata 212 (see above)
  NRF_SAADC->INTENCLR = 0xFFFFFFFFUL;               // polling only
  for (int i = 0; i < 8; i++) {
    NRF_SAADC->CH[i].PSELP = 0;                     // all channels off
    NRF_SAADC->CH[i].PSELN = 0;
  }
  NRF_SAADC->RESOLUTION = SAADC_RESOLUTION_VAL_12bit;
  NRF_SAADC->ENABLE = 1;
  // Offset calibration, then an explicit STOP so the next START is clean.
  NRF_SAADC->EVENTS_CALIBRATEDONE = 0;
  NRF_SAADC->TASKS_CALIBRATEOFFSET = 1;
  waitEvent(NRF_SAADC->EVENTS_CALIBRATEDONE, 20000);
  saadcStop();
}

// Runs one conversion sequence into buf (n results) and waits for it.
static bool saadcRun(int16_t* buf, uint32_t n, uint32_t timeoutUs) {
  NRF_SAADC->RESULT.PTR = (uint32_t)buf;
  NRF_SAADC->RESULT.MAXCNT = n;
  NRF_SAADC->EVENTS_END = 0;
  NRF_SAADC->EVENTS_STARTED = 0;
  NRF_SAADC->TASKS_START = 1;
  if (!waitEvent(NRF_SAADC->EVENTS_STARTED, 2000)) return false;
  NRF_SAADC->TASKS_SAMPLE = 1;                      // timer mode: starts the local timer
  const bool ok = waitEvent(NRF_SAADC->EVENTS_END, timeoutUs);
  saadcStop();
  __asm volatile("" ::: "memory");                  // buffer was written by DMA
  return ok;
}

// Single-ended voltage, 0..3.6 V: gain 1/6, internal 0.6 V reference, TACQ
// 40 us (A2 is fed through 100k), 8x oversampling in one burst.
// pselp: SAADC_CH_PSELP_PSELP_AnalogInputX (= AIN number + 1) or ..._VDD.
static float readVolts(uint32_t pselp, bool pullDown = false) {
  NRF_SAADC->CH[0].PSELP = pselp;
  NRF_SAADC->CH[0].PSELN = 0;
  NRF_SAADC->CH[0].CONFIG =
      ((pullDown ? SAADC_CH_CONFIG_RESP_Pulldown : SAADC_CH_CONFIG_RESP_Bypass) << SAADC_CH_CONFIG_RESP_Pos) |
      (SAADC_CH_CONFIG_GAIN_Gain1_6 << SAADC_CH_CONFIG_GAIN_Pos) |
      (SAADC_CH_CONFIG_REFSEL_Internal << SAADC_CH_CONFIG_REFSEL_Pos) |
      (SAADC_CH_CONFIG_TACQ_40us << SAADC_CH_CONFIG_TACQ_Pos) |
      (SAADC_CH_CONFIG_MODE_SE << SAADC_CH_CONFIG_MODE_Pos) |
      (SAADC_CH_CONFIG_BURST_Enabled << SAADC_CH_CONFIG_BURST_Pos);
  NRF_SAADC->OVERSAMPLE = SAADC_OVERSAMPLE_OVERSAMPLE_Over8x;
  NRF_SAADC->SAMPLERATE = 0;                        // task mode
  static int16_t one[2];
  if (!saadcRun(one, 1, 5000)) return NAN;
  const int16_t raw = one[0] < 0 ? 0 : one[0];     // SE results can be slightly negative
  return (float)raw * 3.6f / 4096.0f;
}

static float readAin(uint8_t ain) { return readVolts((uint32_t)ain + 1u); }

// The module's AO level: direct = A0 with the pull-down, circuit = the A2 sense node.
static float readAo() { return MIC_DIRECT ? readVolts((uint32_t)AIN_SIG + 1u, true) : readAin(AIN_BIAS); }

// Direct: single-ended A0 at the gain whose range clears AO's level by 0.3 V.
static bool captureSE(float ao) {
  g_seIdx = 7;
  for (uint8_t i = 0; i < 8; i++)
    if (kSeRange[i] >= ao * 1.1f + 0.3f) { g_seIdx = i; break; }
  NRF_SAADC->CH[0].PSELP = (uint32_t)AIN_SIG + 1u;
  NRF_SAADC->CH[0].PSELN = 0;
  // 4 x (3 us + < 2 us) = 20 us of the 31.25 us sample period
  NRF_SAADC->CH[0].CONFIG =
      (kSeGain[g_seIdx] << SAADC_CH_CONFIG_GAIN_Pos) |
      (SAADC_CH_CONFIG_REFSEL_Internal << SAADC_CH_CONFIG_REFSEL_Pos) |
      ((g_avg ? SAADC_CH_CONFIG_TACQ_3us : SAADC_CH_CONFIG_TACQ_10us) << SAADC_CH_CONFIG_TACQ_Pos) |
      (SAADC_CH_CONFIG_MODE_SE << SAADC_CH_CONFIG_MODE_Pos) |
      ((g_avg ? SAADC_CH_CONFIG_BURST_Enabled : SAADC_CH_CONFIG_BURST_Disabled) << SAADC_CH_CONFIG_BURST_Pos);
  NRF_SAADC->OVERSAMPLE = g_avg ? SAADC_OVERSAMPLE_OVERSAMPLE_Over4x : SAADC_OVERSAMPLE_OVERSAMPLE_Bypass;
  NRF_SAADC->SAMPLERATE = ((16000000UL / FS_HZ) << SAADC_SAMPLERATE_CC_Pos) |
                          (SAADC_SAMPLERATE_MODE_Timers << SAADC_SAMPLERATE_MODE_Pos);
  const bool ok = saadcRun(g_cap, N, (uint32_t)N * 1000u / (FS_HZ / 1000u) * 2u + 20000u);
  NRF_SAADC->SAMPLERATE = 0;
  NRF_SAADC->OVERSAMPLE = SAADC_OVERSAMPLE_OVERSAMPLE_Bypass;
  return ok;
}

// Differential capture A0 - A1 at FS_HZ with the chosen gain.
static bool captureDiff() {
  uint32_t gainField;
  switch (g_gain) {
    case 1:  gainField = SAADC_CH_CONFIG_GAIN_Gain1; break;
    case 2:  gainField = SAADC_CH_CONFIG_GAIN_Gain2; break;
    default: gainField = SAADC_CH_CONFIG_GAIN_Gain4; break;
  }
  NRF_SAADC->CH[0].PSELP = (uint32_t)AIN_SIG + 1u;
  NRF_SAADC->CH[0].PSELN = (uint32_t)AIN_REF + 1u;
  NRF_SAADC->CH[0].CONFIG =
      (gainField << SAADC_CH_CONFIG_GAIN_Pos) |
      (SAADC_CH_CONFIG_REFSEL_Internal << SAADC_CH_CONFIG_REFSEL_Pos) |
      (SAADC_CH_CONFIG_TACQ_10us << SAADC_CH_CONFIG_TACQ_Pos) |
      (SAADC_CH_CONFIG_MODE_Diff << SAADC_CH_CONFIG_MODE_Pos) |
      (SAADC_CH_CONFIG_BURST_Disabled << SAADC_CH_CONFIG_BURST_Pos);
  NRF_SAADC->OVERSAMPLE = SAADC_OVERSAMPLE_OVERSAMPLE_Bypass;
  NRF_SAADC->SAMPLERATE = ((16000000UL / FS_HZ) << SAADC_SAMPLERATE_CC_Pos) |
                          (SAADC_SAMPLERATE_MODE_Timers << SAADC_SAMPLERATE_MODE_Pos);
  // timeout = 2x the capture time (N / fs) + 20 ms, computed without overflow
  const bool ok = saadcRun(g_cap, N, (uint32_t)N * 1000u / (FS_HZ / 1000u) * 2u + 20000u);
  NRF_SAADC->SAMPLERATE = 0;
  return ok;
}

// =============================================================================
//  FFT (iterative radix-2, in place) for the dominant frequency
// =============================================================================
static void fft(float* re, float* im, int n) {
  for (int i = 1, j = 0; i < n; i++) {             // bit-reversal permutation
    int bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      float t = re[i]; re[i] = re[j]; re[j] = t;
      t = im[i]; im[i] = im[j]; im[j] = t;
    }
  }
  for (int len = 2; len <= n; len <<= 1) {
    const float ang = -2.0f * kPi / (float)len;
    const float wr = cosf(ang), wi = sinf(ang);
    for (int i = 0; i < n; i += len) {
      float cr = 1.0f, ci = 0.0f;
      for (int k = 0; k < len / 2; k++) {
        const int a = i + k, b = a + len / 2;
        const float tr = re[b] * cr - im[b] * ci;
        const float ti = re[b] * ci + im[b] * cr;
        re[b] = re[a] - tr;
        im[b] = im[a] - ti;
        re[a] += tr;
        im[a] += ti;
        const float nr = cr * wr - ci * wi;
        ci = cr * wi + ci * wr;
        cr = nr;
      }
    }
  }
}

static float dominantHz(float mean) {
  for (int i = 0; i < N; i++) {
    const float w = 0.5f - 0.5f * cosf(2.0f * kPi * (float)i / (float)(N - 1));   // Hann
    g_re[i] = ((float)g_cap[i] - mean) * w;
    g_im[i] = 0.0f;
  }
  fft(g_re, g_im, N);
  const int kMin = (int)(40.0f * N / FS_HZ) + 1;   // ignore < 40 Hz (handling noise)
  int best = kMin;
  float bestMag = 0.0f;
  for (int k = kMin; k < N / 2 - 1; k++) {
    const float m = g_re[k] * g_re[k] + g_im[k] * g_im[k];
    if (m > bestMag) {
      bestMag = m;
      best = k;
    }
  }
  // Parabolic interpolation between the neighbouring bins (magnitudes).
  const float a = sqrtf(g_re[best - 1] * g_re[best - 1] + g_im[best - 1] * g_im[best - 1]);
  const float b = sqrtf(bestMag);
  const float c = sqrtf(g_re[best + 1] * g_re[best + 1] + g_im[best + 1] * g_im[best + 1]);
  const float den = a - 2.0f * b + c;
  const float delta = (fabsf(den) > 1e-12f) ? 0.5f * (a - c) / den : 0.0f;
  return ((float)best + delta) * (float)FS_HZ / (float)N;
}

// =============================================================================
//  Tests
// =============================================================================
static int plugState(float bias) {
  if (isnan(bias)) return -1;
  if (bias < PLUG_MIN_V) return 0;                 // AO not connected: nothing pulls TIP up
  if (bias > PLUG_MAX_V) return 2;                 // AO at the rail: no capsule current
  return 1;
}

static void dcCheckDirect() {
  const float vdd = readVolts(SAADC_CH_PSELP_PSELP_VDD);
  const float ao = readAo();
  say("\nDC check (direct: module AO on A0, no multimeter needed)\n");
  say("  3V3 rail (VDD)           %.3f V  expect 3.20-3.35\n", vdd);
  const int st = plugState(ao);
  say("  A0 = module AO level     %.3f V  ", ao);
  if (st == 0) say("-> module NOT connected (< %.2f V): check AO -> A0, + -> 3V3, G -> GND\n", PLUG_MIN_V);
  else if (st == 1) say("-> module connected%s\n", (ao < 1.0f || ao > 3.0f) ? " (outside 1-3 V: try the trimmer)" : "");
  else say("-> AO at the rail (> %.2f V): no capsule current - capsule or module fault\n", PLUG_MAX_V);
  say("  A lower AO level gives a finer range: about 1-1.5 V is ideal.\n\n");
}

static void dcCheck() {
  if (MIC_DIRECT) { dcCheckDirect(); return; }
  const float vdd = readVolts(SAADC_CH_PSELP_PSELP_VDD);
  const float mid = readAin(AIN_REF);
  const float a0 = readAin(AIN_SIG);
  const float bias = readAin(AIN_BIAS);
  say("\nDC check of the front-end (no multimeter needed)\n");
  say("  3V3 rail (VDD)           %.3f V  expect 3.20-3.35\n", vdd);
  const bool midOk = fabsf(mid - vdd * 0.5f) < 0.05f * vdd * 0.5f;   // 5 % of VDD/2
  say("  A1 = MID (47k/47k)       %.3f V  expect %.3f +/- 5 %%      %s\n", mid, vdd * 0.5f,
      midOk ? "PASS" : "FAIL");
  if (!midOk) {
    say("       -> check both 47k resistors (3V3 -> MID -> GND), the MID 10uF\n"
        "          (polarity: + to MID) and the wire from MID to A1.\n");
  }
  const bool a0Ok = fabsf(a0 - mid) < 0.05f;
  say("  A0 = signal DC           %.3f V  expect MID +/- 0.05 V   %s\n", a0, a0Ok ? "PASS" : "FAIL");
  if (!a0Ok) {
    say("       -> A0 must sit on MID through the 100k (A0 -> MID). A0 near 0 V or\n"
        "          3.3 V: 100k missing, or the 1uF coupling / 1n cap is shorted.\n");
  }
  const int st = plugState(bias);
  say("  A2 = module AO level     %.3f V  ", bias);
  if (st == 0) {
    say("-> module NOT connected (< %.2f V): check AO -> TIP, + and G\n", PLUG_MIN_V);
  } else if (st == 1) {
    say("-> module connected%s\n", (bias < 1.0f || bias > 3.0f) ? " (outside 1-3 V: try the trimmer)" : "");
  } else {
    say("-> AO at the rail (> %.2f V): no capsule current - capsule or module fault\n", PLUG_MAX_V);
  }
  // the module draws a few mA through the 100R filter resistor
  say("  Multimeter only: MICVCC (module \"+\", after the 100R) = ~2.9-3.2 V.\n\n");
}

static void measure() {
  const float bias = readAo();
  const int st = plugState(bias);
  if (st != g_lastPlug) {
    if (g_lastPlug != -1) {
      say(st == 1 ? "\n>>> Mic module CONNECTED (%.2f V) - muting 1 s while the coupling cap settles\n"
                  : (st == 0 ? "\n>>> Mic module DISCONNECTED (%.2f V)\n" : "\n>>> AO at the rail (%.2f V)\n"),
          bias);
      g_muteUntil = millis() + 1000;
    }
    g_lastPlug = st;
  }
  if ((int32_t)(millis() - g_muteUntil) < 0) return;

  if (!(MIC_DIRECT ? captureSE(bias) : captureDiff())) {
    say("[FAIL] SAADC capture timed out.\n");
    return;
  }
  // Statistics in counts.  Circuit: 12-bit differential, +/-2048 counts =
  // +/-(0.6 V / gain).  Direct: 12-bit single-ended, 0..4095 = 0..range; the
  // mean (AO's DC) is removed, so +/-2048 counts = +/-range/2.
  double s = 0, q = 0;
  int16_t lo = 32767, hi = -32768;
  uint32_t clipped = 0;
  for (int i = 0; i < N; i++) {
    const int16_t v = g_cap[i];
    s += v;
    q += (double)v * v;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
    if (MIC_DIRECT ? (v <= 1 || v >= 4094) : (v >= 2047 || v <= -2048)) clipped++;
  }
  float mean = (float)(s / N);
  double var = q / N - (double)mean * mean;
  if (var < 0) var = 0;
  const float rmsCounts = (float)sqrt(var);
  // Lag-1 correlation: sound (and anything below a few kHz) is nearly the same
  // from one sample to the next (r1 near 1); folded wideband noise is not
  // (r1 near 0).  "white" ~ 1 - r1 = the share of the RMS power that is noise.
  double c1 = 0;
  for (int i = 1; i < N; i++) c1 += ((double)g_cap[i] - mean) * ((double)g_cap[i - 1] - mean);
  const float r1 = var > 0 ? (float)(c1 / (N - 1) / var) : 1.0f;
  const float whitePct = 100.0f * constrain(1.0f - r1, 0.0f, 1.0f);
  const float voltsPerCount = MIC_DIRECT ? kSeRange[g_seIdx] / 4096.0f : (0.6f / (float)g_gain) / 2048.0f;
  if (MIC_DIRECT) {                                  // peak relative to the DC level
    lo = (int16_t)lroundf((float)lo - mean);
    hi = (int16_t)lroundf((float)hi - mean);
  }
  const float rmsV = rmsCounts * voltsPerCount;
  const float dbfs = 20.0f * log10f((rmsCounts + 1e-3f) / (2048.0f / sqrtf(2.0f)));
  // SPL = 94 dB + 20 log10(Vrms / sensitivity);  -44 dBV/Pa -> 6.31 mV/Pa
  const float spl = 94.0f + 20.0f * log10f((rmsV + 1e-9f) / powf(10.0f, SENS_DBV_PA / 20.0f));
  const float peakPct = 100.0f * (float)max(abs((int)hi), abs((int)lo)) / 2048.0f;
  const float f = dominantHz(mean);

  char bar[26];
  int fill = (int)((dbfs + 80.0f) / 80.0f * 24.0f);  // -80..0 dBFS
  fill = fill < 0 ? 0 : (fill > 24 ? 24 : fill);
  for (int i = 0; i < 24; i++) bar[i] = i < fill ? '#' : '.';
  bar[24] = 0;

  if (MIC_DIRECT)
    say("0-%.2fV %s AO %.2f V %-4s RMS %7.3f mV %5.1f cnt  %6.1f dBFS  ~%5.1f dB SPL  white %3.0f%%  peak %3.0f%%  "
        "clip %3lu  f %6.0f Hz |%s|\n",
        kSeRange[g_seIdx], g_avg ? "avg4" : "avg1", bias, st == 1 ? "mic" : (st == 0 ? "none" : "RAIL"),
        rmsV * 1000.0f, rmsCounts, dbfs, spl, whitePct, peakPct, (unsigned long)clipped, f, bar);
  else
    say("x%u  AO %.2f V %-5s DC %+6.1f mV  RMS %7.3f mV  %6.1f dBFS  ~%5.1f dB SPL  peak %3.0f%%  "
        "clip %3lu  f %6.0f Hz |%s|\n",
        g_gain, bias, st == 1 ? "mic" : (st == 0 ? "none" : "RAIL"), mean * voltsPerCount * 1000.0f,
        rmsV * 1000.0f, dbfs, spl, peakPct, (unsigned long)clipped, f, bar);
  if (clipped > 0 && MIC_DIRECT) {
    say("     clipping: the sound is louder than AO's headroom - lower AO's DC level with the trimmer\n");
  } else if (MIC_DIRECT && rmsCounts > 6.0f && whitePct > 70.0f) {
    // A good hookup reads a few counts RMS at most in a quiet room: this is electrical.
    say("     mostly electrical noise (white): the DO LED must be fully OFF (not dim / flickering);\n"
        "     fit the noise filter (R1 100R + C1 10uF at the module, R3 1k + C3 1nF at A0: hardware/README 5.1)\n");
  } else if (clipped > 0) {
    say("     clipping: lower the gain with '2' or '1' (x4 clips at ~118 dB SPL, x2 ~124, x1 ~130)\n");
  }
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 4000) {}

  // Analog pins: input buffer disconnected, no pulls (default reset state).
  nrf_gpio_cfg_default((uint32_t)digitalPinToPinName(A0));
  nrf_gpio_cfg_default((uint32_t)digitalPinToPinName(A1));
  nrf_gpio_cfg_default((uint32_t)digitalPinToPinName(A2));
  startHfxo();
  saadcInit();

  say("\n==================== MachineMedic external mic test ====================\n");
  if (MIC_DIRECT) {
    say("Direct: SAADC single-ended A0 @ %lu Hz, %d samples per capture, range from AO's level\n",
        (unsigned long)FS_HZ, N);
    say("Keys: d = DC check, a = averaging on/off.  Whistle near the mic: f shows the pitch.\n");
    say("Quiet room: RMS a few counts at most, else the line below says why.\n");
  } else {
    say("Circuit: SAADC differential A0-A1 @ %lu Hz, %d samples per capture, gain x%u (+/-%.0f mV)\n",
        (unsigned long)FS_HZ, N, g_gain, 600.0f / g_gain);
    say("Keys: 1 / 2 / 4 = gain, d = DC check.  Whistle near the mic: f shows the pitch.\n");
  }
  dcCheck();
}

void loop() {
  while (Serial.available() > 0) {
    const char c = (char)Serial.read();
    if (!MIC_DIRECT && (c == '1' || c == '2' || c == '4')) {
      g_gain = (uint8_t)(c - '0');
      say("\n>>> gain x%u (+/-%.0f mV full scale)\n", g_gain, 600.0f / g_gain);
    } else if (c == 'd' || c == 'D') {
      dcCheck();
    } else if (MIC_DIRECT && (c == 'a' || c == 'A')) {
      g_avg = !g_avg;
      say("\n>>> %s\n", g_avg ? "averaging ON: 4 conversions per sample (as the firmware)"
                              : "averaging OFF: one conversion per sample (compare the RMS)");
    }
  }
  static uint32_t last = 0;
  if (millis() - last >= 400) {
    last = millis();
    measure();
  }
}
