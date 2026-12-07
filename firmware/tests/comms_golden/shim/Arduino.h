// =============================================================================
//  MachineMedic - tests/comms_golden/shim/Arduino.h
//  Just enough of the Arduino API to compile the comms layer (src/comms),
//  the settings registry (src/core/Settings.cpp) and the analysis tables on a
//  PC.  Time is simulated and only moves when the golden program says so
//  (hostAdvanceMs), so every generated frame is reproducible byte for byte
//  (except the build date, see README.md).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#ifdef _MSC_VER
#define __attribute__(x)          // GCC attributes (printf format checks) are optional
#endif

typedef uint8_t byte;
typedef bool boolean;

uint32_t millis();
uint32_t micros();                // advances by a few us per call: time budgets terminate
void delay(uint32_t ms);
void delayMicroseconds(uint32_t us);
void hostAdvanceMs(uint32_t ms);  // golden program: move simulated time forward
