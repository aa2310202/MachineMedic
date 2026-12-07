// =============================================================================
//  MachineMedic - hardware test 06: onboard PDM microphone (MP34DT05 / MP34DT06)
//
//  No wiring: the digital mic is soldered on the Nano 33 BLE Sense (the small
//  metal can next to the RGB LED, sound port on the top side). In the case,
//  keep its port uncovered.
//
//  Uses the core's PDM library exactly like the firmware (mono, 16 kHz default,
//  41667 Hz optional, gain 20 = library default = -10 dB). The onReceive
//  callback runs in ISR context, so it only copies samples into a buffer;
//  all maths happens in loop().
//
//  What it shows per 4096-sample block: measured sample rate, DC offset, RMS
//  level in dBFS (0 dBFS = full-scale sine), peak, clipped samples and the
//  dominant frequency (FFT, Hann window).
//  Keys: '+' / '-' = PDM gain +/-5 dB (0..80, 0.5 dB steps, 40 = 0 dB),
//        'f' = toggle 16000 / 41667 Hz.
//
//  PASS when: the measured rate matches (16000 / 41667 Hz), the level is
//  lowest in a quiet room and rises by 20 dB or more when you speak or whistle,
//  a whistle shows its pitch (1-3 kHz), and blowing on the port gives a burst
//  of low frequencies (proves the port is open).
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2, core arduino:mbed_nano (PDM lib)
//  Usage : Serial Monitor 115200 baud.
//  Docs  : docs/bring-up.md (step 8)
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <PDM.h>
#include <math.h>
#include <stdarg.h>

static const int N = 4096;                 // samples per analysis block
static const float kPi = 3.14159265f;

static int16_t g_block[N];                 // filled by the ISR
static volatile int g_fill = 0;            // samples in g_block
static volatile bool g_ready = false;      // block complete, waiting for loop()
static volatile uint32_t g_total = 0;      // all samples received (rate check)
static volatile uint32_t g_skip = 0;       // samples to discard after (re)start
static int16_t g_isrTmp[512];              // > one PDM DMA buffer (512 bytes default)
static float g_re[N], g_im[N];

static int g_rate = 16000;
static int g_gain = 20;                    // PDM_DEFAULT_GAIN in the firmware
static uint32_t g_rateT0 = 0, g_rateN0 = 0;

static void say(const char* fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

// ISR context: PDM.read() is a memcpy from the library's double buffer.
// No Serial, no allocation, only copies and volatile counters.
static void onPdm() {
  int bytes = PDM.available();
  if (bytes > (int)sizeof(g_isrTmp)) bytes = (int)sizeof(g_isrTmp);
  const int got = PDM.read(g_isrTmp, bytes) / 2;
  g_total += (uint32_t)got;
  int i = 0;
  if (g_skip > 0) {                         // mic start-up + decimation filter settling
    const int s = (g_skip > (uint32_t)got) ? got : (int)g_skip;
    g_skip -= (uint32_t)s;
    i = s;
  }
  if (g_ready) return;                      // loop() has not consumed the last block yet
  int f = g_fill;
  for (; i < got && f < N; i++) g_block[f++] = g_isrTmp[i];
  g_fill = f;
  if (f >= N) g_ready = true;
}

static bool startPdm() {
  PDM.end();
  PDM.onReceive(onPdm);
  PDM.setGain(g_gain);
  g_skip = (uint32_t)g_rate / 10;           // drop the first 100 ms
  g_fill = 0;
  g_ready = false;
  if (!PDM.begin(1, g_rate)) {
    say("[FAIL] PDM.begin(1, %d) failed.\n", g_rate);
    return false;
  }
  g_rateT0 = millis();
  g_rateN0 = g_total;
  say("\n>>> PDM running: %d Hz, gain %d (%+.1f dB)\n", g_rate, g_gain, (g_gain - 40) * 0.5f);
  return true;
}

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
    g_re[i] = ((float)g_block[i] - mean) * w;
    g_im[i] = 0.0f;
  }
  fft(g_re, g_im, N);
  const int kMin = (int)(40.0f * N / g_rate) + 1;  // ignore < 40 Hz
  int best = kMin;
  float bestMag = 0.0f;
  for (int k = kMin; k < N / 2 - 1; k++) {
    const float m = g_re[k] * g_re[k] + g_im[k] * g_im[k];
    if (m > bestMag) {
      bestMag = m;
      best = k;
    }
  }
  const float a = sqrtf(g_re[best - 1] * g_re[best - 1] + g_im[best - 1] * g_im[best - 1]);
  const float b = sqrtf(bestMag);
  const float c = sqrtf(g_re[best + 1] * g_re[best + 1] + g_im[best + 1] * g_im[best + 1]);
  const float den = a - 2.0f * b + c;
  const float delta = (fabsf(den) > 1e-12f) ? 0.5f * (a - c) / den : 0.0f;
  return ((float)best + delta) * (float)g_rate / (float)N;
}

static void analyse() {
  double s = 0, q = 0;
  int16_t lo = 32767, hi = -32768;
  uint32_t clipped = 0;
  for (int i = 0; i < N; i++) {
    const int16_t v = g_block[i];
    s += v;
    q += (double)v * v;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
    if (v >= 32767 || v <= -32768) clipped++;
  }
  const float mean = (float)(s / N);
  double var = q / N - (double)mean * mean;
  if (var < 0) var = 0;
  const float rms = (float)sqrt(var);
  const float dbfs = 20.0f * log10f((rms + 1e-3f) / (32768.0f / sqrtf(2.0f)));
  const float peakPct = 100.0f * (float)max(abs((int)hi), abs((int)lo)) / 32768.0f;
  const float f = dominantHz(mean);

  const uint32_t dt = millis() - g_rateT0;
  const float rate = dt > 0 ? (float)(g_total - g_rateN0) * 1000.0f / (float)dt : 0.0f;

  char bar[26];
  int fill = (int)((dbfs + 90.0f) / 90.0f * 24.0f);  // -90..0 dBFS
  fill = fill < 0 ? 0 : (fill > 24 ? 24 : fill);
  for (int i = 0; i < 24; i++) bar[i] = i < fill ? '#' : '.';
  bar[24] = 0;
  say("%5.0f Hz  gain %2d  DC %+7.1f  RMS %7.1f  %6.1f dBFS  peak %5.1f%%  clip %3lu  f %6.0f Hz |%s|\n",
      rate, g_gain, mean, rms, dbfs, peakPct, (unsigned long)clipped, f, bar);
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 4000) {}
  say("\n==================== MachineMedic PDM mic test ====================\n");
  say("Keys: + / - = gain, f = 16000 <-> 41667 Hz. Speak, whistle, blow on the board.\n"
      "Columns: measured rate, gain, DC offset (counts), RMS (counts), level, peak,\n"
      "clipped samples, dominant frequency.\n");
  startPdm();
}

void loop() {
  while (Serial.available() > 0) {
    const char c = (char)Serial.read();
    if (c == '+' || c == '-') {
      g_gain += (c == '+') ? 10 : -10;
      g_gain = g_gain < 0 ? 0 : (g_gain > 80 ? 80 : g_gain);
      PDM.setGain(g_gain);
      say(">>> gain %d (%+.1f dB)\n", g_gain, (g_gain - 40) * 0.5f);
    } else if (c == 'f' || c == 'F') {
      g_rate = (g_rate == 16000) ? 41667 : 16000;
      startPdm();
    }
  }
  if (g_ready) {
    analyse();
    noInterrupts();
    g_fill = 0;
    g_ready = false;                        // hand the buffer back to the ISR
    interrupts();
  }
  if (millis() - g_rateT0 > 3000 && g_total == g_rateN0) {
    say("[FAIL] No PDM data at all after 3 s (mic not powered / library problem).\n");
    g_rateT0 = millis();
  }
}
