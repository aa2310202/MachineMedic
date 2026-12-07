// =============================================================================
//  MachineMedic - Hardware.h
//  Global driver instances (defined in App.cpp).  Only App, Acquisition and
//  the UI (display/encoder) touch drivers directly.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include "../drivers/ADXL345.h"
#include "../drivers/OnboardIMU.h"
#include "../drivers/EnvSensors.h"
#include "../drivers/PdmMic.h"
#include "../drivers/ExtMic.h"
#include "../drivers/Encoder.h"
#include "../drivers/Display.h"
#include "../drivers/StatusLed.h"
#include "../drivers/Power.h"

namespace mm {
extern ADXL345    g_adxl;
extern OnboardIMU g_imu;
extern EnvSensors g_envs;
extern PdmMic     g_pdm;
extern ExtMic     g_xmic;
extern Battery    g_batt;
extern Encoder    g_encoder;
extern Display    g_display;
extern StatusLed  g_led;
extern Power      g_power;
} // namespace mm
