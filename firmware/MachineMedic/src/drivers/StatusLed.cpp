// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - StatusLed.cpp
//  Non-blocking patterns on the onboard RGB LED (LEDR/LEDG/LEDB, active LOW).
//
//  All three channels run on hardware PWM (mbed::PwmOut at 1 kHz).  That is
//  exactly what analogWrite() does in this core (cores/arduino/
//  wiring_analog.cpp creates a PwmOut for any pin; the nRF52 PWM can be routed
//  to any GPIO), so dimming the LED pins works.  PwmOut is used directly
//  because:
//    * no heap: the three objects are placement-constructed once in begin(),
//      whereas analogWrite() does `new PwmOut` on first use of a pin;
//    * it does not depend on the global analogWriteResolution();
//    * a software duty cycle from update() would flicker whenever the loop
//      stalls (OLED transfer, analysis); the PWM keeps running regardless.
//  mbed gives every PwmOut its own PWM instance: the LED takes three of the
//  nRF52840's four (PWM0..3), one is left (tone() does not use PWM).  Never
//  digitalWrite() the LED pins: while a PWM owns a pin GPIO writes do nothing.
//  update() only computes brightness from millis(); Power::enterSystemOff()
//  stops the PWMs and parks the pins (PWM output does not survive System OFF).
// =============================================================================
#include "StatusLed.h"

#include <new>
#include "mbed.h"                    // mbed::PwmOut

namespace mm {
namespace {

constexpr int kPwmPeriodUs = 1000;   // 1 kHz: no visible flicker
constexpr uint8_t kR = 0x01, kG = 0x02, kB = 0x04;
constexpr uint8_t kUnknownMask = 0xFF;

alignas(mbed::PwmOut) uint8_t s_pwmMem[3][sizeof(mbed::PwmOut)];
mbed::PwmOut* s_pwm[3] = {nullptr, nullptr, nullptr};
uint16_t s_level[3] = {0xFFFF, 0xFFFF, 0xFFFF};   // last brightness written (0xFFFF = unknown)
uint32_t s_patternStart = 0;                      // millis() when set() changed the pattern

uint8_t colorMask(LedColor c) {
  switch (c) {
    case LedColor::Red:     return kR;
    case LedColor::Green:   return kG;
    case LedColor::Blue:    return kB;
    case LedColor::Yellow:  return kR | kG;
    case LedColor::Cyan:    return kG | kB;
    case LedColor::Magenta: return kR | kB;
    case LedColor::White:   return kR | kG | kB;
    default:                return 0;
  }
}

// Brightness 0..255 per channel.  Only changed channels are written: a write
// restarts that PWM's sequence - cheap (no wait), but pointless every loop.
void setLevels(uint8_t r, uint8_t g, uint8_t b) {
  const uint8_t lv[3] = {r, g, b};
  for (int i = 0; i < 3; ++i) {
    if (!s_pwm[i] || s_level[i] == lv[i]) continue;
    // PwmOut duty = fraction of the period the pin is HIGH = LED dark.
    s_pwm[i]->write(1.0f - static_cast<float>(lv[i]) / 255.0f);
    s_level[i] = lv[i];
  }
}

// Brightness of a pattern t ms after it was set.
uint8_t patternLevel(LedPattern p, uint32_t t) {
  switch (p) {
    case LedPattern::Solid:
      return 255;
    case LedPattern::BlinkSlow:                    // 1 Hz, 50 %
      return (t % 1000u) < 500u ? 255 : 0;
    case LedPattern::BlinkFast:                    // 4 Hz, 50 %
      return (t % 250u) < 125u ? 255 : 0;
    case LedPattern::Pulse: {                      // 2.4 s breathing
      // Triangle in 64 steps per ramp (~50 PWM writes/s), squared so the
      // ramp looks even to the eye (perceived brightness ~ sqrt of light).
      const uint32_t ph = t % 2400u;
      const uint32_t tri = ph < 1200u ? ph : 2400u - ph;          // 0..1200
      const uint32_t lin = (tri * 64u / 1200u) * 255u / 64u;      // 0..255
      return static_cast<uint8_t>((lin * lin + 254u) / 255u);
    }
    case LedPattern::Heartbeat: {                  // two short beats per 1.2 s
      const uint32_t ph = t % 1200u;
      return (ph < 80u || (ph >= 200u && ph < 280u)) ? 255 : 0;
    }
    default:
      return 0;
  }
}

} // namespace

void StatusLed::begin() {
  if (s_pwm[0]) return;
  const pin_size_t pins[3] = {LEDR, LEDG, LEDB};
  for (int i = 0; i < 3; ++i) {
    s_pwm[i] = new (s_pwmMem[i]) mbed::PwmOut(digitalPinToPinName(pins[i]));
    s_pwm[i]->period_us(kPwmPeriodUs);
    s_pwm[i]->write(1.0f);                         // HIGH = off
    s_level[i] = 0;
  }
  lastMask_ = 0;
  s_patternStart = millis();
}

void StatusLed::enable(bool on) {
  enabled_ = on;
  if (!on) write(0);
}

void StatusLed::set(LedColor c, LedPattern p) {
  if (c == color_ && p == pattern_) return;      // keep the phase (App sets this every loop)
  color_ = c;
  pattern_ = p;
  s_patternStart = millis();
}

void StatusLed::flash(LedColor c, uint16_t ms) {
  if (ms == 0) return;
  flashColor_ = c;
  flashUntil_ = millis() + ms;
  if (flashUntil_ == 0) flashUntil_ = 1;         // 0 means "no flash active"
}

void StatusLed::update() {
  if (!s_pwm[0]) return;
  if (!enabled_) {
    write(0);
    return;
  }
  const uint32_t now = millis();
  if (flashUntil_ != 0) {
    if (static_cast<int32_t>(flashUntil_ - now) > 0) {
      write(colorMask(flashColor_));
      return;
    }
    flashUntil_ = 0;
  }
  const uint8_t mask = colorMask(color_);
  const uint8_t level = patternLevel(pattern_, now - s_patternStart);
  if (level == 0 || level == 255) {
    write(level ? mask : 0);
    return;
  }
  lastMask_ = kUnknownMask;                      // dimmed: next write() must not be skipped
  setLevels((mask & kR) ? level : 0, (mask & kG) ? level : 0, (mask & kB) ? level : 0);
}

// Channels in rgbMask fully on, the others off.
void StatusLed::write(uint8_t rgbMask) {
  if (rgbMask == lastMask_) return;
  lastMask_ = rgbMask;
  setLevels((rgbMask & kR) ? 255 : 0, (rgbMask & kG) ? 255 : 0, (rgbMask & kB) ? 255 : 0);
}

} // namespace mm
