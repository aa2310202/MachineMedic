// =============================================================================
//  MachineMedic - Encoder.cpp
//  KY-040 rotary encoder driver (see Encoder.h).
//
//  Rotation: both A (CLK) and B (DT) interrupt on CHANGE.  The ISR reads both
//  pins straight from the GPIO IN register and looks the transition up in a
//  Gray-code table: valid single steps count +1/-1, "impossible" double steps
//  (contact bounce, a missed edge) count 0.  Because bounce always produces
//  pairs of opposite steps it cancels out - no RC filter or delay is needed.
//  poll() turns edges into detents (edgesPerDetent), applies the direction
//  setting and an optional speed-dependent multiplier (x1 .. x10).
//
//  Button: sampled in poll() (no interrupt), 5 ms debounce, then a small
//  state machine produces DOWN / UP / CLICK / DOUBLE / LONG events.
//
//  ISR rules (docs/architecture.md): the callbacks run in interrupt context on
//  a 1 KB stack - they only read two pins and update two volatiles.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Encoder.h"
#include "../config/BoardConfig.h"
#include "nrf_gpio.h"        // nrf_gpio_pin_read(): one register read, ISR-safe

namespace mm {

Encoder* g_encoderInstance = nullptr;

namespace {

const uint32_t DEBOUNCE_MS = 5;        // button must be stable this long
const uint32_t DOUBLE_MS = 300;        // max gap between two clicks of a double-click
const uint32_t ACCEL_WINDOW_MS = 120;  // slower than this per detent = no acceleration

// nRF pin numbers (port * 32 + pin) of the encoder inputs, resolved once in
// begin() so the ISR does not have to go through the Arduino pin tables.
uint32_t s_pinA = 0, s_pinB = 0, s_pinSw = 0;

// Quadrature transition table, index = (previous AB << 2) | new AB.
// Clockwise on a KY-040 = CLK (A) leads DT (B): 11 -> 01 -> 00 -> 10 -> 11.
const int8_t kQuad[16] = {
  0, -1, +1,  0,     // from 00
  +1, 0,  0, -1,     // from 01
  -1, 0,  0, +1,     // from 10
  0, +1, -1,  0      // from 11
};

inline uint8_t readAB() {
  return (uint8_t)((nrf_gpio_pin_read(s_pinA) ? 2u : 0u) | (nrf_gpio_pin_read(s_pinB) ? 1u : 0u));
}

void encoderIsr() {
  if (g_encoderInstance) g_encoderInstance->isrAB();
}

// Detent interval -> multiplier.  Turning one detent at a time (> 120 ms
// apart) is always exact; a fast spin covers large ranges quickly.
int32_t accelFactor(uint32_t msPerDetent) {
  if (msPerDetent >= ACCEL_WINDOW_MS) return 1;
  if (msPerDetent >= 60) return 2;
  if (msPerDetent >= 35) return 4;
  if (msPerDetent >= 20) return 6;
  return 10;
}

} // namespace

// ------------------------------------------------------------------ setup ---
void Encoder::begin() {
  g_encoderInstance = this;
  // pinMode() before attachInterrupt(): otherwise CHANGE would install the
  // pin without pull.  The KY-040 has 10k pull-ups on CLK/DT (to "+" = 3V3);
  // the internal ~13k pull-ups in parallel are harmless and cover modules
  // with missing resistors.  SW usually has no pull-up at all.
  pinMode(MM_PIN_ENC_A, INPUT_PULLUP);
  pinMode(MM_PIN_ENC_B, INPUT_PULLUP);
  pinMode(MM_PIN_ENC_SW, INPUT_PULLUP);
  s_pinA = (uint32_t)digitalPinToPinName(MM_PIN_ENC_A);
  s_pinB = (uint32_t)digitalPinToPinName(MM_PIN_ENC_B);
  s_pinSw = (uint32_t)digitalPinToPinName(MM_PIN_ENC_SW);

  state_ = readAB();
  edges_ = 0;
  consumed_ = 0;
  attachInterrupt(digitalPinToInterrupt(MM_PIN_ENC_A), encoderIsr, CHANGE);
  attachInterrupt(digitalPinToInterrupt(MM_PIN_ENC_B), encoderIsr, CHANGE);

  const uint32_t now = millis();
  btnStable_ = btnLast_ = (nrf_gpio_pin_read(s_pinSw) == 0);
  // Held at boot (wake-up from System OFF, boot rescue): the press was already
  // "used", so its release must not turn into a click.
  longFired_ = btnStable_;
  btnChangeMs_ = btnDownMs_ = now;
  clickCount_ = 0;
  lastActivity_ = lastRotateMs_ = now;
  qHead_ = qTail_ = 0;
}

void Encoder::configure(bool reverse, uint8_t edgesPerDetent, bool acceleration, uint16_t longPressMs) {
  if (edgesPerDetent != 1 && edgesPerDetent != 2 && edgesPerDetent != 4) edgesPerDetent = 4;
  if (edgesPerDetent != edgesPerDetent_) {
    consumed_ = edges_;          // drop a partial detent counted with the old divisor
    edgesPerDetent_ = edgesPerDetent;
  }
  reverse_ = reverse;
  accel_ = acceleration;
  if (longPressMs < 200) longPressMs = 200;
  if (longPressMs > 5000) longPressMs = 5000;
  longMs_ = longPressMs;
}

// -------------------------------------------------------------------- ISR ---
void Encoder::isrAB() {
  const uint8_t now = readAB();
  edges_ += kQuad[((state_ & 3u) << 2) | now];
  state_ = now;
}

int32_t Encoder::rawEdges() const { return edges_; }

bool Encoder::pressed() const { return btnStable_; }

void Encoder::push(uint8_t type, int8_t delta) {
  const uint8_t next = (uint8_t)((qHead_ + 1) % (sizeof(q_) / sizeof(q_[0])));
  if (next == qTail_) return;                 // full: drop (UI polls every loop)
  q_[qHead_].type = type;
  q_[qHead_].delta = delta;
  qHead_ = next;
}

// ------------------------------------------------------------------- poll ---
bool Encoder::poll(InputEvent& ev) {
  const uint32_t now = millis();

  // ---- rotation: edges -> detents ----
  const int32_t edges = edges_;               // aligned 32-bit read is atomic on the M4
  const int32_t det = (edges - consumed_) / (int32_t)edgesPerDetent_;   // truncates toward 0
  if (det != 0) {
    consumed_ += det * (int32_t)edgesPerDetent_;
    int32_t d = reverse_ ? -det : det;
    if (accel_) {
      const int32_t n = det < 0 ? -det : det;
      const uint32_t per = (now - lastRotateMs_) / (uint32_t)n;
      d *= accelFactor(per);
    }
    if (d > 127) d = 127;
    if (d < -127) d = -127;
    lastRotateMs_ = now;
    lastActivity_ = now;
    push(IN_ROTATE, (int8_t)d);
  }

  // ---- button: debounce ----
  const bool raw = (nrf_gpio_pin_read(s_pinSw) == 0);     // active LOW
  if (raw != btnLast_) { btnLast_ = raw; btnChangeMs_ = now; }
  if (raw != btnStable_ && now - btnChangeMs_ >= DEBOUNCE_MS) {
    btnStable_ = raw;
    lastActivity_ = now;
    if (raw) {                                            // pressed
      // A pending first click that has already timed out is a click of its own.
      if (clickCount_ && now - clickPendingMs_ > DOUBLE_MS) { push(IN_CLICK); clickCount_ = 0; }
      btnDownMs_ = now;
      longFired_ = false;
      push(IN_DOWN);
    } else {                                              // released
      push(IN_UP);
      if (!longFired_) {
        if (!dblEnabled_) {
          push(IN_CLICK);
        } else if (clickCount_) {
          push(IN_DOUBLE);
          clickCount_ = 0;
        } else {
          clickCount_ = 1;                                // wait: maybe a double-click
          clickPendingMs_ = now;
        }
      }
    }
  }

  // ---- button: timers ----
  if (btnStable_ && !longFired_ && now - btnDownMs_ >= longMs_) {
    longFired_ = true;
    if (clickCount_) { push(IN_CLICK); clickCount_ = 0; }   // the click before this press
    push(IN_LONG);
  }
  if (clickCount_ && !btnStable_ && (!dblEnabled_ || now - clickPendingMs_ > DOUBLE_MS)) {
    push(IN_CLICK);
    clickCount_ = 0;
  }

  // ---- deliver one event ----
  if (qTail_ == qHead_) return false;
  ev = q_[qTail_];
  qTail_ = (uint8_t)((qTail_ + 1) % (sizeof(q_) / sizeof(q_[0])));
  return true;
}

} // namespace mm
