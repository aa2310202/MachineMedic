// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - Power.cpp
//  Board power helpers for the Nano 33 BLE Sense (nRF52840).
//
//  * Reset reason: NRF_POWER->RESETREAS is cumulative and only cleared by
//    writing 1s, so begin() latches and clears it; mbed::ResetReason is not
//    compiled into this core.  Erratum 136: after a pin reset other bits may
//    be set too, so RESETPIN wins over everything else.
//  * Sensor rail: P0.22 (VDD_ENV) powers the onboard sensors, P1.00 their I2C
//    pull-ups.  Same order as the core's initVariant(): rail on, 10 ms, then
//    pull-ups; off in reverse, so the pull-ups never back-power a dead chip.
//  * System OFF: GPIO output levels survive it, so every LED is switched off
//    first; SENSE is disarmed on every pin (attachInterrupt() leaves it armed,
//    which would wake the chip at once); then only the encoder button is armed
//    (pull-up, SENSE low).  Waking is a full reset (RESETREAS.OFF).
//  * Watchdog: mbed::Watchdog cannot be stopped (the nRF52 WDT only stops on a
//    reset, and its timeout is locked once started) and it keeps running
//    across a soft reset - including the 1200-baud touch / rebootToBootloader()
//    path, where the bootloader does not feed it.  Pick a timeout longer than
//    an upload (>= 30 s), or double-tap reset if an upload is cut short.
//  Pins are written through the nrf_gpio HAL with their mbed PinName (which
//  is the nRF pin number): no Arduino GPIO objects are created (no heap) and
//  initVariant()'s high-drive setting on P0.22 is kept.
// =============================================================================
#include "Power.h"

#include "mbed.h"                    // mbed::Watchdog
#include "nrf_gpio.h"
#include "../config/BoardConfig.h"   // MM_PIN_ENC_SW

namespace mm {
namespace {

uint32_t nrfPin(pin_size_t arduinoPin) {
  return static_cast<uint32_t>(digitalPinToPinName(arduinoPin));
}

// Feeds every enabled reload register.  Works for a watchdog started by this
// boot and for one inherited across a soft reset (whose channels we did not
// choose); harmless when the WDT is not running.  ISR-safe.
void feedWatchdog() {
  if ((NRF_WDT->RUNSTATUS & 1u) == 0) return;
  const uint32_t enabled = NRF_WDT->RREN;
  for (uint32_t ch = 0; ch < 8; ++ch) {
    if (enabled & (1u << ch)) NRF_WDT->RR[ch] = WDT_RR_RR_Reload;
  }
}

// In System OFF a pin keeps its GPIO output level, and PWM peripherals stop -
// a PWM-driven pin falls back to its GPIO OUT value.  StatusLed drives the
// RGB LED with PWM, so the PWMs are disabled and the pins parked here.
void ledsOffForSleep() {
  NRF_PWM_Type* const pwm[] = {NRF_PWM0, NRF_PWM1, NRF_PWM2, NRF_PWM3};
  for (NRF_PWM_Type* p : pwm) p->ENABLE = 0;
  const pin_size_t rgb[] = {LEDR, LEDG, LEDB};                // active LOW
  for (pin_size_t led : rgb) {
    nrf_gpio_pin_set(nrfPin(led));
    nrf_gpio_cfg_output(nrfPin(led));
  }
  nrf_gpio_pin_clear(nrfPin(LED_PWR));                        // active HIGH
  nrf_gpio_pin_clear(nrfPin(LED_BUILTIN));                    // active HIGH, shares SCK
  nrf_gpio_cfg_output(nrfPin(LED_BUILTIN));
}

constexpr uint32_t kResetPin = POWER_RESETREAS_RESETPIN_Msk;
constexpr uint32_t kDog      = POWER_RESETREAS_DOG_Msk;
constexpr uint32_t kSreq     = POWER_RESETREAS_SREQ_Msk;
constexpr uint32_t kLockup   = POWER_RESETREAS_LOCKUP_Msk;
constexpr uint32_t kOff      = POWER_RESETREAS_OFF_Msk;
constexpr uint32_t kLpcomp   = POWER_RESETREAS_LPCOMP_Msk;
constexpr uint32_t kDif      = POWER_RESETREAS_DIF_Msk;
constexpr uint32_t kNfc      = POWER_RESETREAS_NFC_Msk;
constexpr uint32_t kVbus     = POWER_RESETREAS_VBUS_Msk;

constexpr uint32_t kReleaseDebounceMs = 50;
constexpr uint32_t kReleaseTimeoutMs  = 10000;

} // namespace

void Power::begin() {
  resetReas_ = NRF_POWER->RESETREAS;
  NRF_POWER->RESETREAS = resetReas_;     // write-1-to-clear: next boot reports only its own cause
  // initVariant() already made LED_PWR an output and switched it on; keep it
  // on until App applies "pwr.led".
  nrf_gpio_pin_set(nrfPin(LED_PWR));
  // A watchdog inherited from before a soft reset is still counting: give the
  // rest of the boot its full window.
  feedWatchdog();
}

void Power::setPowerLed(bool on) {
  nrf_gpio_pin_write(nrfPin(LED_PWR), on ? 1u : 0u);
}

// Callers end Wire1 before switching the rail off and re-run the onboard
// sensor drivers' begin() after switching it back on.
void Power::setSensorRail(bool on) {
  const uint32_t rail = nrfPin(PIN_ENABLE_SENSORS_3V3);
  const uint32_t pullups = nrfPin(PIN_ENABLE_I2C_PULLUP);
  if (on) {
    nrf_gpio_pin_set(rail);
    delay(10);                           // let VDD_ENV settle before the pull-ups
    nrf_gpio_pin_set(pullups);
  } else {
    nrf_gpio_pin_clear(pullups);         // first, or they back-power the sensors
    nrf_gpio_pin_clear(rail);
  }
}

void Power::enterSystemOff() {
  const uint32_t wake = nrfPin(MM_PIN_ENC_SW);

  // 1. Nothing may stay lit or powered (output levels are retained).
  ledsOffForSleep();
  setSensorRail(false);

  // 2. Disarm SENSE on every pin (P0.00..P0.31, P1.00..P1.15).
  for (uint32_t pin = 0; pin < NUMBER_OF_PINS; ++pin) {
    nrf_gpio_cfg_sense_set(pin, NRF_GPIO_PIN_NOSENSE);
  }

  // 3. The user is usually still holding the button that chose "Sleep": if
  //    the wake pin already sits at its SENSE level, DETECT is active and the
  //    chip would wake immediately.  Wait for a clean release.  If it never
  //    comes (button held, stuck), wake on the release instead.
  nrf_gpio_cfg_input(wake, NRF_GPIO_PIN_PULLUP);
  const uint32_t start = millis();
  uint32_t highSince = start;
  bool released = false;
  while (millis() - start < kReleaseTimeoutMs) {
    if (nrf_gpio_pin_read(wake) == 0) {
      highSince = millis();
    } else if (millis() - highSince >= kReleaseDebounceMs) {
      released = true;
      break;
    }
    kickWatchdog();
    delay(1);
  }

  // 4. Arm only the encoder button: KY-040 SW shorts to GND when pressed.
  nrf_gpio_cfg_sense_input(wake, NRF_GPIO_PIN_PULLUP,
                           released ? NRF_GPIO_PIN_SENSE_LOW : NRF_GPIO_PIN_SENSE_HIGH);

  // 5. Clear stale latches and the reset reason, then power down.  Waking is
  //    a reset; under a debugger System OFF is only emulated, hence the loop.
  __disable_irq();
  NRF_P0->LATCH = NRF_P0->LATCH;
  NRF_P1->LATCH = NRF_P1->LATCH;
  NRF_POWER->RESETREAS = 0xFFFFFFFFUL;
  __DSB();
  NRF_POWER->SYSTEMOFF = 1;
  for (;;) {
    __WFE();
  }
}

bool Power::wokeFromSleep() const {
  return (resetReas_ & kOff) != 0 && (resetReas_ & kResetPin) == 0;
}

const char* Power::resetReasonText() const {
  const uint32_t r = resetReas_;
  if (r & kResetPin) return "Reset pin";      // erratum 136: ignore the other bits
  if (r & kDog)      return "Watchdog";
  if (r & kLockup)   return "CPU lockup";
  if (r & kSreq)     return "Software";
  if (r & kOff)      return "Wake: button";
  if (r & kVbus)     return "Wake: USB";
  if (r & kLpcomp)   return "Wake: LPCOMP";
  if (r & kNfc)      return "Wake: NFC";
  if (r & kDif)      return "Debug";
  return "Power-on";                         // no bit set: power-on or brown-out
}

// 64-bit factory-programmed DEVICEID, most significant byte first, so that
// printing out[0..7] as hex reads DEVICEID[1] then DEVICEID[0].
void Power::uniqueId(uint8_t out[8]) const {
  const uint32_t hi = NRF_FICR->DEVICEID[1];
  const uint32_t lo = NRF_FICR->DEVICEID[0];
  for (int i = 0; i < 4; ++i) {
    out[i] = static_cast<uint8_t>(hi >> (24 - 8 * i));
    out[4 + i] = static_cast<uint8_t>(lo >> (24 - 8 * i));
  }
}

// The last two bytes of the BLE address (Cordio derives the public address
// from DEVICEADDR), i.e. the last 4 hex digits of BLE.address(): the default
// name "MachineMedic-XXXX" can be matched to the address the OS shows.
uint16_t Power::shortId() const {
  return static_cast<uint16_t>(NRF_FICR->DEVICEADDR[0] & 0xFFFFu);
}

// Starts the watchdog once per boot (its configuration is locked until the
// next reset, so later calls are ignored).  timeoutMs is clamped to
// 1 s .. get_max_timeout() (~36 h).
void Power::enableWatchdog(uint32_t timeoutMs) {
  if (wdt_) return;
  mbed::Watchdog& w = mbed::Watchdog::get_instance();
  const uint32_t maxMs = w.get_max_timeout();
  if (timeoutMs < 1000) timeoutMs = 1000;
  if (timeoutMs > maxMs) timeoutMs = maxMs;
  wdt_ = w.start(timeoutMs);
}

void Power::kickWatchdog() { feedWatchdog(); }

void Power::reboot() {
  NVIC_SystemReset();
  for (;;) {
  }
}

// Same as the core's 1200-baud touch handler: the stock bootloader stays in
// DFU mode when GPREGRET holds DFU_MAGIC_SERIAL_ONLY_RESET (0xB0).
void Power::rebootToBootloader() {
  __disable_irq();
  NRF_POWER->GPREGRET = DFU_MAGIC_SERIAL_ONLY_RESET;
  NVIC_SystemReset();
  for (;;) {
  }
}

} // namespace mm
