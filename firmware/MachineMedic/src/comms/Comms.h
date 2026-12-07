// =============================================================================
//  MachineMedic - Comms.h
//  Two links (USB serial, BLE NUS) with identical command sets.  Each link has
//  its own output mode (text/binary), subscriptions and line assembler.
//  TX is buffered and drained incrementally in poll() so the main loop never
//  blocks for long (important while the ADXL FIFO is being serviced).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "Protocol.h"

namespace mm {

// Subscription bits (Link::subs)
enum SubBits : uint32_t {
  SUB_LIVE     = 1u << 0,   // LivePacket every ble.live ms
  SUB_DIAG     = 1u << 1,   // DIAG JSON after each analysis
  SUB_FEATURES = 1u << 2,   // FEATURES JSON (per sensor) after each analysis
  SUB_EVENTS   = 1u << 3,   // EVENT JSON
  SUB_TEXTLOG  = 1u << 4,   // human log lines (text mode)
};

class Link {
public:
  virtual ~Link() {}
  virtual const char* name() const = 0;          // "usb" / "ble"
  virtual bool connected() = 0;
  virtual size_t txFree() const = 0;             // bytes free in the TX buffer
  virtual size_t write(const uint8_t* d, size_t n) = 0;   // queue bytes (returns queued)
  virtual void service() = 0;                    // drain TX, read RX into lineBuf
  virtual uint16_t mtu() const { return 64; }

  // --- protocol state (managed by Comms/Commands) ---
  bool binary = false;
  uint32_t subs = 0;
  uint16_t specSubs = 0;                         // bit per SpecSlot
  uint8_t waveSubs = 0;                          // bit per (ADXL X,Y,Z, IMU X,Y,Z, PDM, XMIC)
  uint16_t wavePoints = 1024;                    // decimate waveforms to <= this
  uint8_t seq = 0;
  bool plotMode = false;                         // Serial-Plotter text stream
  uint8_t plotSensor = 0;
  bool rawStream = false;                        // this link receives the raw stream
  bool rawCsv = false;
  int32_t requestId = -1;                        // "#<id>" of the command being executed

  // --- output helpers ---
  bool sendFrame(uint8_t type, const uint8_t* payload, uint16_t len); // false if no room
  bool sendFrame2(uint8_t type, const uint8_t* hdr, uint16_t hlen, const uint8_t* body, uint16_t blen);
  void print(const char* s);                     // text; wrapped in F_TEXT in binary mode
  void printf(const char* fmt, ...);
  void sendJson(uint8_t type, const char* json); // binary: frame; text: prints the JSON line
  // line input
  char lineBuf[192];
  uint8_t lineLen = 0;
  bool lineReady = false;
  void feed(uint8_t c);                          // assemble '\n'-terminated lines
};

class Comms {
public:
  void begin(bool bleEnabled, const char* bleName);
  void poll();                    // service links, execute complete command lines
  // publishing (called by App)
  void publishResults();          // after an analysis: DIAG/FEATURES/spectra/waveforms per subs
  void publishLive(bool force);   // LivePacket (rate-limited by ble.live unless force)
  void publishEvent(const char* json);
  void publishText(const char* line);   // to links subscribed to SUB_TEXTLOG / text mode
  // raw stream sink (Acquisition) -> routed to links with rawStream = true
  static void streamSink(uint8_t sensor, const int16_t* data, uint16_t frames,
                         uint8_t channels, float fs, float scale);
  bool bleConnected();
  bool usbConnected();
  bool bleReady() const { return bleOk_; }
  uint16_t bleMtu();
  const char* bleAddress();
  Link* usb();
  Link* ble();
  // helpers used by Commands
  void sendHello(Link& l);
  void sendLive(Link& l);
  void sendSpectrum(Link& l, uint8_t slot);
  void sendWaveform(Link& l, uint8_t source, uint8_t axis, uint16_t maxPoints);
  void sendDiag(Link& l);
  void sendFeatures(Link& l, uint8_t sensor);
  void sendTrend(Link& l, uint16_t from, uint16_t count);
private:
  bool bleOk_ = false;
  uint32_t lastLiveMs_ = 0;
};

extern Comms g_comms;

// Commands.cpp
void executeCommand(Link& link, char* line);   // parses + runs one command line

} // namespace mm
