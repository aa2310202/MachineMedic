/*
 * MachineMedic - vibration & acoustic condition monitor for rotating machinery
 * -------------------------------------------------------------------------
 * Board : Arduino Nano 33 BLE Sense (Rev1 or Rev2)  -  core "Arduino Mbed OS Nano Boards"
 * Libs  : ArduinoBLE, U8g2, Arduino_BMI270_BMM150   (see firmware/README.md)
 *
 * Everything lives in src/.  Start reading at src/app/App.cpp.
 * Wiring: hardware/README.md  -  Protocol: docs/protocol.md
 *
 * SPDX-License-Identifier: MIT
 */
#include "src/app/App.h"

void setup() {
  mm::g_app.begin();
}

void loop() {
  mm::g_app.loop();
}
