// =============================================================================
//  MachineMedic - ui_snapshots/host_fakes.h
//  Hooks of the host stand-ins (host_fakes.cpp) used by the snapshot program.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "../../MachineMedic/src/app/App.h"
#include "../../MachineMedic/src/app/Acquisition.h"
#include "../../MachineMedic/src/app/Hardware.h"
#include "../../MachineMedic/src/comms/Comms.h"
#include "../../MachineMedic/src/core/Storage.h"
#include "../../MachineMedic/src/core/Log.h"

extern uint32_t g_hostI2cBytes;        // bytes U8g2 put on the simulated bus
extern bool g_hostOledPresent;         // an OLED acknowledges at 0x3C (else: the TFT fallback)
extern uint16_t g_hostTftRam[162][132];   // simulated ST7735S RAM (RGB565, address order)
extern uint32_t g_hostSpiBytes;        // bytes sent over SPI (TFT)
extern int g_hostTftBacklight;         // last backlight PWM level
extern bool g_hostTftDisplayOn, g_hostTftAsleep;

namespace mm {

struct HostLog {
  char lastAction[64];                 // last App action the UI called
  uint32_t actions;
  bool bleConnected = true;
  bool usbConnected = true;
};
extern HostLog g_hostLog;
extern CaptureData g_hostCapture;      // published by g_acq.begin(...)
extern bool g_hostAdxlActive;          // simulate an ADXL capture in progress

void hostInput(uint8_t type, int8_t delta = 0);   // queue an encoder event

} // namespace mm
