// =============================================================================
//  MachineMedic - Ui.h
//  OLED user interface: live-screen carousel, menu system driven by the
//  settings registry, editors (bool/enum/number/text), wizards (calibration,
//  bump test, baseline, self-test), toasts and power-saving (dim/off).
//
//  Input model (KY-040):
//    Live screens : rotate = next/prev screen, click = screen action
//                   (cursor/axis/source), double-click = HOLD toggle (or
//                   Measure when idle), long-press = main menu
//    Menus        : rotate = move, click = enter/toggle/edit, long-press = back
//    Editors      : rotate = change (accelerated), click = confirm, long = cancel
//
//  Render rule: while g_acq.fifoActive() (ADXL or onboard-IMU FIFO filling)
//  never call Display::send() (a full frame is ~25 ms and would overflow the
//  ADXL FIFO at 1600/3200 Hz, or nearly the LSM9DS1's at 952 Hz).  Render into
//  the buffer, then push ONE tile row per loop() call (Display::sendRows(r,1),
//  ~3.3 ms); start the next frame only when all 8 rows are out.  Outside
//  captures a normal send() is fine.  Each loop() call must return in < 4 ms
//  while a capture runs.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>

namespace mm {

class Ui {
public:
  void begin();                         // uses g_display + g_encoder (already begun)
  void splash(const char* status);      // boot splash with a status line (blocking, boot only)
  void loop();                          // handle input, timers, render when needed
  void onResults();                     // new analysis results available
  void toast(const char* text, uint16_t ms = 1500);
  void wake();                          // restore brightness, reset dim/off timers
  bool screenOn() const;
  void applyDisplaySettings();          // contrast / flip / invert / timers changed
  void goHome();
};

extern Ui g_ui;

} // namespace mm
