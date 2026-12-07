// =============================================================================
//  MachineMedic - Encoder.h
//  KY-040 rotary encoder: interrupt-driven quadrature decoding (Gray-code state
//  table, immune to contact bounce), velocity acceleration, and a debounced
//  push button with click / double-click / long-press detection.
//  ISR work is minimal (state table + counter); events are produced in poll().
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>

namespace mm {

enum InputType : uint8_t {
  IN_NONE = 0,
  IN_ROTATE,      // delta = signed detents (accelerated if enabled), + = clockwise
  IN_CLICK,       // short press released (delayed ~300 ms when double-click is enabled)
  IN_DOUBLE,      // two clicks within 300 ms (only when double-click enabled)
  IN_LONG,        // held >= long-press time (fires once while held)
  IN_DOWN,        // button pressed (raw edge, debounced)
  IN_UP           // button released (raw edge, debounced)
};

struct InputEvent {
  uint8_t type;   // InputType
  int8_t delta;   // IN_ROTATE only
};

class Encoder {
public:
  void begin();   // pins from BoardConfig; A/B attachInterrupt(CHANGE); SW INPUT_PULLUP
  void configure(bool reverse, uint8_t edgesPerDetent, bool acceleration, uint16_t longPressMs);
  void setDoubleClick(bool enabled) { dblEnabled_ = enabled; }   // UI enables on live screens only
  bool poll(InputEvent& ev);          // call every loop; returns true when ev is valid
  bool pressed() const;               // debounced button state
  uint32_t lastActivityMs() const { return lastActivity_; }
  int32_t rawEdges() const;           // total signed quadrature edges (self-test)

  void isrAB();                       // internal

private:
  volatile int32_t edges_ = 0;
  volatile uint8_t state_ = 0;
  int32_t consumed_ = 0;
  bool reverse_ = false, accel_ = true, dblEnabled_ = false;
  uint8_t edgesPerDetent_ = 4;
  uint16_t longMs_ = 600;
  uint32_t lastActivity_ = 0, lastRotateMs_ = 0;
  // button state machine
  bool btnStable_ = false, btnLast_ = false, longFired_ = false;
  uint32_t btnChangeMs_ = 0, btnDownMs_ = 0, clickPendingMs_ = 0;
  uint8_t clickCount_ = 0;
  // small event queue
  InputEvent q_[8];
  uint8_t qHead_ = 0, qTail_ = 0;
  void push(uint8_t type, int8_t delta = 0);
};

extern Encoder* g_encoderInstance;    // ISR trampoline

} // namespace mm
