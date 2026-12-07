// =============================================================================
//  MachineMedic - hardware test 03: KY-040 rotary encoder + push button
//
//  Wiring:  CLK -> D2   DT -> D3   SW -> D4   + -> 3V3 (NEVER 5 V)   GND -> GND
//  The KY-040 has 10k pull-ups on CLK/DT only (fed from its '+' pin); SW has
//  none, so this sketch (and the firmware) enables the internal pull-up on D4.
//
//  What it shows
//    * position in detents, direction and raw quadrature edges
//    * edges per detent, detected automatically (4 on most KY-040, 2 on some
//      30-detent clones -> MachineMedic setting Input > Steps/detent)
//    * contact-bounce glitches rejected by the Gray-code state table
//    * button: press, release, click, double-click, long press (600 ms)
//    * the RGB LED flashes green (clockwise), blue (counter-clockwise), red
//      (button) so you can test without a computer
//
//  PASS when: one click clockwise = +1, one click back = -1, no lost steps when
//  turning fast, every press gives exactly one 'click'.
//  Clockwise gives -1? Then your encoder has its phases the other way round:
//  set Input > Reverse in MachineMedic (or swap the CLK and DT wires). This
//  sketch and the firmware use the same decoding table, so what you see here
//  is what the menu will do.
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2, core arduino:mbed_nano
//  Docs  : docs/bring-up.md (step 5)
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <stdarg.h>
#include "nrf_gpio.h"

static const uint8_t PIN_CLK = D2;    // MM_PIN_ENC_A  (P1.11)
static const uint8_t PIN_DT  = D3;    // MM_PIN_ENC_B  (P1.12)
static const uint8_t PIN_SW  = D4;    // MM_PIN_ENC_SW (P1.15), active LOW

// Gray-code transition table, index = (previous AB << 2) | current AB.
// +1/-1 for a valid single step, 0 for "no change" or an impossible jump
// (two bits changed at once = bounce or a missed edge).
static const int8_t kStep[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};

static uint32_t g_pinA = 0, g_pinB = 0;           // nRF pin numbers for fast reads
static volatile int32_t g_edges = 0;              // signed valid quadrature edges
static volatile uint32_t g_glitches = 0;          // impossible transitions seen
static volatile uint8_t g_state = 0;              // last AB in bits 1:0

static void say(const char* fmt, ...) {
  char buf[160];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

// ISR context (attachInterrupt): only register reads and volatile counters.
static void isrAB() {
  const uint8_t ab = (uint8_t)((nrf_gpio_pin_read(g_pinA) << 1) | nrf_gpio_pin_read(g_pinB));
  const uint8_t idx = (uint8_t)(((g_state & 3u) << 2) | ab);
  const int8_t step = kStep[idx];
  if (step != 0) {
    g_edges += step;
  } else if ((g_state & 3u) != ab) {
    g_glitches++;                                  // both bits changed at once
  }
  g_state = ab;
}

// ---- RGB LED feedback (active LOW) -----------------------------------------------
static uint32_t g_ledOffAt = 0;
static void led(bool r, bool g, bool b, uint16_t ms) {
  digitalWrite(LEDR, r ? LOW : HIGH);
  digitalWrite(LEDG, g ? LOW : HIGH);
  digitalWrite(LEDB, b ? LOW : HIGH);
  g_ledOffAt = millis() + ms;
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 4000) {}

  pinMode(LEDR, OUTPUT);
  pinMode(LEDG, OUTPUT);
  pinMode(LEDB, OUTPUT);
  led(false, false, false, 0);

  // Internal pull-ups everywhere: harmless next to the module's 10k on CLK/DT,
  // required on SW. pinMode() BEFORE attachInterrupt(), otherwise CHANGE
  // interrupts configure the pin without a pull.
  pinMode(PIN_CLK, INPUT_PULLUP);
  pinMode(PIN_DT, INPUT_PULLUP);
  pinMode(PIN_SW, INPUT_PULLUP);
  g_pinA = (uint32_t)digitalPinToPinName(PIN_CLK);
  g_pinB = (uint32_t)digitalPinToPinName(PIN_DT);
  g_state = (uint8_t)((nrf_gpio_pin_read(g_pinA) << 1) | nrf_gpio_pin_read(g_pinB));
  attachInterrupt(digitalPinToInterrupt(PIN_CLK), isrAB, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_DT), isrAB, CHANGE);

  say("\n==================== MachineMedic encoder test ====================\n");
  say("Idle levels: CLK=%d DT=%d SW=%d  (expect 1 1 1 at rest; 0 0 at rest is OK\n"
      "             on half-step encoders; SW=0 means pressed or shorted)\n",
      digitalRead(PIN_CLK), digitalRead(PIN_DT), digitalRead(PIN_SW));
  if (digitalRead(PIN_SW) == LOW) {
    say("[WARN] SW reads LOW without touching the knob: check that SW goes to D4\n"
        "       and is not wired to GND.\n");
  }
  say("Turn the knob CLOCKWISE one click at a time (expect +1 per click), then back.\n"
      "Press the knob. If clockwise counts -1: Input > Reverse in MachineMedic.\n\n");
}

void loop() {
  // ---------------- rotation ----------------
  static int32_t lastEdges = 0;
  static int32_t restEdges = 0;          // edge count at the last rest position
  static uint8_t edgesPerDetent = 4;
  static bool seenRest00 = false, seenRest11 = false;
  static uint32_t lastGlitches = 0;
  static int32_t lastReportedPos = 0;

  static uint32_t lastEdgeMs = 0;
  noInterrupts();
  const int32_t edges = g_edges;
  const uint32_t glitches = g_glitches;
  const uint8_t ab = g_state;
  interrupts();

  if (edges != lastEdges) {
    led(false, edges > lastEdges, edges < lastEdges, 60);   // green CW, blue CCW
    lastEdges = edges;
    lastEdgeMs = millis();
  }

  // At rest (no edge for 250 ms): learn the detent geometry from the resting
  // AB state and from how many edges one movement produced.
  static bool atRest = true;
  if (!atRest && millis() - lastEdgeMs > 250) {
    atRest = true;
    const int32_t moved = edges - restEdges;
    if (ab == 3) seenRest11 = true;
    if (ab == 0) seenRest00 = true;
    edgesPerDetent = (seenRest00 && seenRest11) ? 2 : 4;
    const int32_t pos = edges / edgesPerDetent;
    say("pos %4ld  (%+ld detent%s, %+ld edges)  rest AB=%d%d  edges/detent=%u%s  glitches=%lu\n",
        (long)pos, (long)(pos - lastReportedPos), (pos - lastReportedPos == 1 ||
        pos - lastReportedPos == -1) ? "" : "s", (long)moved, (ab >> 1) & 1, ab & 1,
        edgesPerDetent, (seenRest00 && seenRest11) ? " (half-step type)" : "",
        (unsigned long)glitches);
    if (moved != 0 && (moved % edgesPerDetent) != 0) {
      say("[WARN] %ld edges is not a whole number of detents: a step was lost or\n"
          "       the knob rests between detents. Try 10 nF from CLK and DT to GND.\n",
          (long)moved);
    }
    if (glitches - lastGlitches > 20) {
      say("[INFO] Many bounce glitches (all rejected). Optional fix: 10 nF from\n"
          "       CLK and DT to GND.\n");
    }
    lastGlitches = glitches;
    lastReportedPos = pos;
    restEdges = edges;
  } else if (millis() - lastEdgeMs <= 250) {
    atRest = false;
  }

  // ---------------- push button ----------------
  static bool stable = false;            // true = pressed (debounced)
  static bool lastRaw = false;
  static uint32_t rawChangeMs = 0, downMs = 0, lastClickMs = 0;
  static bool longFired = false;
  static uint8_t clicks = 0;
  const bool raw = digitalRead(PIN_SW) == LOW;
  const uint32_t now = millis();
  if (raw != lastRaw) {
    lastRaw = raw;
    rawChangeMs = now;
  }
  if (raw != stable && now - rawChangeMs >= 25) {   // 25 ms debounce
    stable = raw;
    if (stable) {
      downMs = now;
      longFired = false;
      led(true, false, false, 80);
      say("button DOWN\n");
    } else {
      say("button UP (held %lu ms)\n", (unsigned long)(now - downMs));
      if (!longFired) {
        clicks++;
        lastClickMs = now;
      }
    }
  }
  if (stable && !longFired && now - downMs >= 600) {
    longFired = true;
    clicks = 0;
    led(true, false, true, 300);
    say("  -> LONG PRESS (opens the main menu in MachineMedic)\n");
  }
  if (clicks > 0 && !stable && now - lastClickMs > 300) {
    say(clicks >= 2 ? "  -> DOUBLE CLICK\n" : "  -> CLICK\n");
    clicks = 0;
  }

  if (g_ledOffAt != 0 && (int32_t)(now - g_ledOffAt) >= 0) {
    g_ledOffAt = 0;
    digitalWrite(LEDR, HIGH);
    digitalWrite(LEDG, HIGH);
    digitalWrite(LEDB, HIGH);
  }
}
