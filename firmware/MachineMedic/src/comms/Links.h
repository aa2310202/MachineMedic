// =============================================================================
//  MachineMedic - Links.h  (private to src/comms)
//  The two concrete transports behind mm::Link:
//
//   UsbLink  CDC serial (Serial / SerialUSB on the mbed core).  Strictly
//            non-blocking: output is queued in a ring and pushed with the
//            core's USBCDC::send_nb() one 64-byte packet at a time, only while
//            a host holds DTR.  (Serial.write() would block for every packet
//            and Serial.availableForWrite() is always 0 on this core.)
//
//   BleLink  ArduinoBLE peripheral: Nordic UART Service (RX write /
//            write-without-response, TX notify), Battery Service 0x180F and
//            Device Information 0x180A.  Output is queued in a 6 KB ring and
//            drained in service() with MTU-sized notifications, paced so that
//            ArduinoBLE's blocking writeValue() cannot starve the ADXL FIFO.
//
//  Both links report session boundaries (USB: DTR edge, BLE: connect /
//  disconnect) to Comms through commsSessionReset() so that every new host
//  starts in text mode with clean subscriptions.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "Comms.h"
#include "ByteRing.h"
#include "CommsConfig.h"

namespace mm {

class UsbLink : public Link {
public:
  UsbLink();
  void begin();
  const char* name() const override { return "usb"; }
  bool connected() override { return host_; }
  size_t txFree() const override { return host_ ? tx_.space() : 0; }
  size_t write(const uint8_t* d, size_t n) override;
  void service() override;
  uint16_t mtu() const override { return cc::USB_PACKET; }

  size_t txPending() const { return tx_.count(); }
  size_t txCapacity() const { return tx_.capacity(); }
  // Blocking drain for at most `us` microseconds (used only between captures,
  // e.g. right after an analysis, so large result sets leave quickly).
  void flushFor(uint32_t us);

private:
  ByteRing tx_;
  bool host_ = false;              // DTR asserted by a host
  bool stalled_ = false;           // host holds DTR but does not read
  uint32_t lastProgressMs_ = 0;
  void drain(uint32_t maxBytes, uint32_t maxUs);
};

class BleLink : public Link {
public:
  BleLink();
  // BLE.begin() + GATT table + advertising. false -> BLE unavailable.
  bool begin(const char* advName);
  bool ready() const { return ready_; }
  const char* name() const override { return "ble"; }
  bool connected() override { return connected_; }
  size_t txFree() const override;
  size_t write(const uint8_t* d, size_t n) override;
  void service() override;
  uint16_t mtu() const override { return attMtu_; }          // negotiated ATT MTU (23 default)

  uint16_t chunk() const;                                    // notification payload (MTU-3, <= 244)
  bool subscribed() const;                                   // central enabled TX notifications
  size_t txPending() const { return tx_.count(); }
  size_t txCapacity() const { return tx_.capacity(); }
  const char* address() const { return addr_; }              // "aa:bb:cc:dd:ee:ff"
  const char* advName() const { return advName_; }

  // ArduinoBLE event handlers (run inside BLE.poll() on the loop thread)
  void onConnectEvent() { connEvent_ = true; }
  void onDisconnectEvent() { discEvent_ = true; }
  void onRxBytes(const uint8_t* d, int n);

private:
  ByteRing tx_;
  ByteRing rx_;
  bool ready_ = false;
  bool connected_ = false;
  volatile bool connEvent_ = false, discEvent_ = false;
  bool rxOverflow_ = false;
  uint16_t handle_ = 0xFFFF;       // HCI connection handle of the central
  uint16_t attMtu_ = 23;
  bool dlePending_ = false;
  uint32_t connMs_ = 0;
  uint32_t lastNotifyMs_ = 0;
  uint16_t gapMs_ = cc::BLE_CAPTURE_GAP_MS;
  uint32_t lastBattMs_ = 0;
  int16_t lastBatt_ = -1;
  uint8_t hwRevWritten_ = 0xFF;
  char advName_[30] = {0};         // setLocalName() stores the pointer: must stay alive
  char addr_[18] = "00:00:00:00:00:00";

  void handleSessionChange();
  void findConnectionHandle();
  void requestDataLength();
  void updateBattery();
  void updateHardwareRevision();
  void drainTx();
};

UsbLink& usbLink();
BleLink& bleLink();

} // namespace mm
