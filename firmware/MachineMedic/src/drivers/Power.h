// =============================================================================
//  MachineMedic - Power.h
//  Board power helpers: power LED, onboard sensor rail, System OFF deep sleep
//  (wake on encoder button), reset reason, watchdog, unique id, reboot/DFU.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>

namespace mm {

class Power {
public:
  void begin();                         // latch reset reason, configure LED_PWR
  void setPowerLed(bool on);            // LED_PWR (P1.09)
  void setSensorRail(bool on);          // PIN_ENABLE_SENSORS_3V3 + I2C pull-ups (Wire1 devices)
  // Prepare peripherals (caller has already put OLED/sensors to sleep),
  // arm MM_PIN_ENC_SW (LOW) as wake source and enter System OFF. Never returns;
  // wake-up is a reset.
  [[noreturn]] void enterSystemOff();
  uint32_t resetReason() const { return resetReas_; }   // NRF_POWER->RESETREAS at boot
  bool wokeFromSleep() const;           // RESETREAS.OFF (wake from System OFF via GPIO)
  const char* resetReasonText() const;
  void uniqueId(uint8_t out[8]) const;  // NRF_FICR->DEVICEID
  uint16_t shortId() const;             // 16-bit id used in the default BLE name
  void enableWatchdog(uint32_t timeoutMs);
  void kickWatchdog();
  [[noreturn]] static void reboot();
  [[noreturn]] static void rebootToBootloader();   // double-tap style DFU (GPREGRET magic)
private:
  uint32_t resetReas_ = 0;
  bool wdt_ = false;
};

} // namespace mm
