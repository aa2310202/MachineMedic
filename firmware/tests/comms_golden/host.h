// =============================================================================
//  MachineMedic - tests/comms_golden/host.h
//  Knobs of the host stand-ins used by the golden-frame generator:
//    * HostWire   - the two "cables" (USB CDC, BLE NUS): bytes the host sends,
//                   bytes the device wrote, connection state
//    * HostState  - fake capture buffers (waveforms) and the trend log the
//                   storage stand-in serves (with a torn slot)
//  The comms layer itself (Comms.cpp, Commands.cpp, Payloads.cpp,
//  JsonWriter.cpp, Protocol.cpp), the settings registry and the analysis
//  name tables are the REAL firmware sources.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <string>
#include <vector>
#include "src/core/Storage.h"

namespace mm {

struct HostWire {
  bool usbHost = true;               // DTR asserted by a host
  bool bleConnected = true;          // central connected
  bool bleSubscribed = true;         // TX notifications enabled
  uint16_t bleMtu = 247;             // negotiated ATT MTU
  std::string usbIn, bleIn;          // host -> device (command lines)
  std::vector<uint8_t> usbOut, bleOut;   // device -> host (everything the TX rings sent)
};
extern HostWire g_wire;

struct HostState {
  // capture buffers served by g_acq.data() (waveforms)
  std::vector<int16_t> adxl;         // interleaved x,y,z
  std::vector<int16_t> xmic;
  // trend log served by storage::logRead()
  std::vector<LogRecord> log;
  int tornIndex = -1;                // logRead() fails for this slot (power loss during its write)
  bool storageOk = true;
  uint32_t saves = 0;
  // stream started by App::startStreams() (per sensor id)
  float streamFs[4] = { 800.0f, 104.0f, 16000.0f, 32000.0f };
};
extern HostState g_host;

// Publishes the fake capture (g_host buffers + the CaptureData fields below)
// through g_acq.data(); call after filling g_host.adxl / g_host.xmic.
void hostPublishCapture(uint32_t captureId, float adxlFs, float adxlLsbG, float xmicFs);

} // namespace mm
