// =============================================================================
//  MachineMedic - tests/comms_golden/host_links.cpp
//  Host implementation of the two transports declared in src/comms/Links.h
//  (the real Links.cpp drives USBCDC and ArduinoBLE).  Same ring sizes as the
//  firmware (CommsConfig.h), same session-reset rules; the "host" reads every
//  byte the device queues, so frame content and order are exactly what the
//  firmware's comms layer produces - only the pacing is idealised.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "src/comms/Links.h"
#include "src/comms/CommsInternal.h"
#include "host.h"

namespace mm {

HostWire g_wire;

namespace {
uint8_t s_usbTx[cc::USB_TX_BYTES];
uint8_t s_bleTx[cc::BLE_TX_BYTES];
uint8_t s_bleRx[cc::BLE_RX_BYTES];
}  // namespace

UsbLink& usbLink() {
  static UsbLink s;
  return s;
}
BleLink& bleLink() {
  static BleLink s;
  return s;
}

// ================================================================= USB ======
UsbLink::UsbLink() : tx_(s_usbTx, sizeof s_usbTx) {}

void UsbLink::begin() {
  host_ = false;
  stalled_ = false;
  tx_.clear();
  lastProgressMs_ = millis();
}

size_t UsbLink::write(const uint8_t* d, size_t n) {
  if (!host_ || !d) return 0;
  return tx_.write(d, n);
}

void UsbLink::drain(uint32_t, uint32_t) {
  while (!tx_.empty()) g_wire.usbOut.push_back((uint8_t)tx_.pop());
  lastProgressMs_ = millis();
}

void UsbLink::flushFor(uint32_t us) { drain(0xFFFFFFFFu, us); }

void UsbLink::service() {
  if (g_wire.usbHost != host_) {                   // DTR edge: new session (text mode)
    host_ = g_wire.usbHost;
    tx_.clear();
    commsSessionReset(*this);
  }
  size_t used = 0;
  while (!lineReady && used < g_wire.usbIn.size()) feed((uint8_t)g_wire.usbIn[used++]);
  g_wire.usbIn.erase(0, used);
  if (host_) drain(0, 0);
}

// ================================================================= BLE ======
BleLink::BleLink() : tx_(s_bleTx, sizeof s_bleTx), rx_(s_bleRx, sizeof s_bleRx) {}

bool BleLink::begin(const char* advName) {
  size_t n = 0;
  if (advName) while (advName[n] && n < 20 && n + 1 < sizeof advName_) { advName_[n] = advName[n]; ++n; }
  advName_[n] = '\0';
  strcpy(addr_, "c4:7a:21:9e:0b:5d");             // fixed: golden frames must not depend on the PC
  ready_ = true;
  return true;
}

size_t BleLink::txFree() const {
  return (ready_ && connected_ && g_wire.bleSubscribed) ? tx_.space() : 0;
}

size_t BleLink::write(const uint8_t* d, size_t n) {
  if (!d || !txFree()) return 0;
  return tx_.write(d, n);
}

uint16_t BleLink::chunk() const {
  uint16_t c = attMtu_ > 3 ? (uint16_t)(attMtu_ - 3u) : cc::BLE_MIN_CHUNK;
  if (c < cc::BLE_MIN_CHUNK) c = cc::BLE_MIN_CHUNK;
  if (c > cc::BLE_MAX_CHUNK) c = cc::BLE_MAX_CHUNK;
  return c;
}

bool BleLink::subscribed() const { return g_wire.bleSubscribed; }

void BleLink::onRxBytes(const uint8_t* d, int n) {
  if (d && n > 0) rx_.write(d, (size_t)n);
}

void BleLink::service() {
  if (!ready_) return;
  if (g_wire.bleConnected != connected_) {         // connect / disconnect: new session
    connected_ = g_wire.bleConnected;
    tx_.clear();
    rx_.clear();
    attMtu_ = 23;
    commsSessionReset(*this);
  }
  if (connected_) attMtu_ = g_wire.bleMtu;         // Exchange MTU done
  // RX: the central writes command bytes (<= MTU-3 per write; the ring takes them all here)
  if (!g_wire.bleIn.empty()) {
    onRxBytes(reinterpret_cast<const uint8_t*>(g_wire.bleIn.data()), (int)g_wire.bleIn.size());
    g_wire.bleIn.clear();
  }
  // TX: the central receives every queued byte
  if (connected_ && g_wire.bleSubscribed) {
    while (!tx_.empty()) g_wire.bleOut.push_back((uint8_t)tx_.pop());
  }
  while (!lineReady && !rx_.empty()) feed((uint8_t)rx_.pop());
}

}  // namespace mm
