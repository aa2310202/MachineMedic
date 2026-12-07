// =============================================================================
//  MachineMedic - StatusLed.h
//  Onboard RGB LED (LEDR/LEDG/LEDB, active LOW) - non-blocking patterns.
//  Default meaning (set by App): green slow-pulse = OK, yellow = watch/warning,
//  red blink = alarm, blue flash = BLE event / capture, cyan = calibrating.
//
//  Scoped enums on purpose: mbed's PinNames.h declares LED_RED / LED_GREEN /
//  LED_BLUE as unscoped global PinName enumerators, so plain LED_* colour
//  names become ambiguous in any file with `using namespace mm`.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>

namespace mm {

enum class LedColor : uint8_t { Off = 0, Red, Green, Blue, Yellow, Cyan, Magenta, White };
enum class LedPattern : uint8_t { Solid = 0, BlinkSlow, BlinkFast, Pulse, Heartbeat };

class StatusLed {
public:
  void begin();
  void enable(bool on);                       // master enable (Settings led.status)
  void set(LedColor c, LedPattern p);         // persistent state
  void flash(LedColor c, uint16_t ms = 60);   // one-shot overlay
  void update();                              // call every loop (software timing)
private:
  bool enabled_ = true;
  LedColor color_ = LedColor::Off;
  LedPattern pattern_ = LedPattern::Solid;
  LedColor flashColor_ = LedColor::Off;
  uint32_t flashUntil_ = 0;
  uint8_t lastMask_ = 0xFF;
  void write(uint8_t rgbMask);
};

} // namespace mm
