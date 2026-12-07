// =============================================================================
//  MachineMedic - Log.h
//  Debug/info log lines to text-mode links (USB Serial Monitor, BLE terminal).
//  Implemented in comms/Comms.cpp.  Not for dsp/ or analysis/ (host-testable).
//  Never call from an interrupt handler.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once

namespace mm {
void logf(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
} // namespace mm
